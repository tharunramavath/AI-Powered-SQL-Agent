# AI SQL Agent — Architecture

This document describes the system design, module boundaries, data flow, and
how each layer can be replaced without touching the rest of the codebase.

## High-level view

The agent answers natural-language questions with results from SQL databases.
The core is a **LangGraph workflow** that loads the schema, plans the query,
generates and validates SQL, executes it read-only, and formats an answer with
optional charts. Everything is built behind **interface contracts** so the LLM,
database, cache, and memory can be swapped independently.

```
                      ┌──────────────────────────────┐
  Streamlit UI (chat) │         FastAPI API           │
  ───────────────────►│  /query · /query/stream (SSE) │
      (HTTP + SSE)    │  /query/approve · /datasources│
                      └──────────────┬───────────────┘
                                     │ QueryService (domain)
                                     ▼
                 ┌─────────────────────────────────────┐
                 │            Container (DI)            │
                 │  picks concrete adapters per env      │
                 └───────┬──────────┬──────────────────┘
                         │          │
            ┌────────────▼───┐ ┌────▼──────┐
            │ LangGraph agent │ │  Redis   │
            │  (SQLAgent)     │ │  cache   │
            └───────┬─────────┘ └──────────┘
                    │
        guardrails_in ─► load_schema ─► understand ─► generate_sql ─► validate
            (blocked) ───────────────► fail
           (retry) ◄──────────────── invalid ◄──────────┘
        execute ─► analyze ─► generate_response ─► guardrails_out ─► finalize
```

## Module boundaries (`backend/`)

| Module          | Responsibility                                              | Reusable/portable |
|-----------------|-------------------------------------------------------------|-------------------|
| `models/`       | Framework-agnostic Pydantic DTOs (the contract between layers) | Yes               |
| `interfaces/`   | `Protocol` definitions: `LLMProvider`, `DatabaseDialect`, `CacheBackend`, `MemoryBackend`, `PromptRenderer` | Yes |
| `providers/`    | Concrete adapters implementing the interfaces (Groq, SQLAlchemy, Redis, in-memory) | Yes |
| `database/`     | Dialect registry, schema reflection, read-only executor, optimizer | Yes |
| `prompts/`      | Prompt builders + Jinja templates + rules + semantic layer | Yes |
| `cache/`        | `ResultCache` facade (normalized SQL keys, TTL)             | Yes |
| `memory/`       | `ConversationMemory` facade over a `MemoryBackend`          | Yes |
| `agents/`       | LangGraph nodes, graph, validator, chart recommender        | Core |
| `core/`         | Config, DI container, logging, telemetry, security          | App-specific |
| `domain/`       | `QueryService` used by the API layer                        | App-specific |
| `app.py`/`api.py`| FastAPI factory + routes                                    | App-specific |

Every module imports interfaces, never other modules' internals, so a new LLM,
database, or cache is a new provider class registered in the
container.

## Agent graph

Built in `backend/agents/sql_agent.py` with `StateGraph`:

1. **InputGuardrailNode** — runs before any work. A regex pass blocks clear
   prompt-injection / system-prompt-exfiltration requests; an LLM verdict is
   only consulted for ambiguous input. Optional PII blocking is off by default.
2. **SchemaLoaderNode** — reflects the datasource schema.
3. **PlannerNode** — asks the LLM to structure the question (intent, tables,
   metrics, filters, joins) into a `SQLPlan`.
4. **SqlGeneratorNode** — generates SQL from the plan + schema + semantic layer.
   Increments the `attempts` counter.
5. **SqlValidator** — enforces read-only safety: SELECT-only, rejects DML/DDL,
   rejects unknown tables and columns, strips markdown fences. Invalid SQL or
   execution errors trigger regeneration up to `max_sql_retries`.
6. **ExecutorNode** — executes with a row cap, timeout, and an optional
   human-approval interrupt for expensive queries (estimated rows ≥ threshold).
7. **FormatterNode** — picks a chart (bar/line/pie/table) and produces a
   natural-language summary.
8. **OutputGuardrailNode** — LLM-judge verifies the summary is faithful to the
   returned rows; an unfaithful summary is regenerated once, then flagged.

A checkpointer (in-memory by default, Postgres optional) supports the approval
interrupt; a `thread_id` is auto-generated when absent.

## Data flow for one query

```
user question ─► QueryRequest (models) ─► QueryService.run()
  ─► agent.invoke(state) ─► nodes ─► AgentResult
     .sql, .columns, .rows, .charts, .summary, .execution_stats
```

Streaming uses `/query/stream` which yields SSE frames of graph state snapshots
and a final `result` event with the complete `AgentResult`.

## Security model

- **Read-only SQL**: the validator rejects any non-`SELECT`/`WITH` statement
  and any reference to unknown tables/columns (defends against prompt injection).
- **Input guardrails**: prompt-injection and system-prompt-exfiltration requests
  are blocked before schema reflection or LLM planning (`guardrails_in`).
- **Output guardrails**: summaries that contradict or invent data beyond the
  returned rows are regenerated, then flagged (`guardrails_out`).
- **Read-only execution**: transactions are never committed; Postgres also
  marks them `READ ONLY`, and the Compose stack connects with a SELECT-only role.
- **Row caps & timeouts**: `MAX_ROWS` bounds every result.
  `QUERY_TIMEOUT_SECONDS` is enforced on SQLite, Postgres and MySQL.
- **Not included**: rate limiting and per-user permissions.
- **Human approval**: queries estimated to scan over
  `EXPENSIVE_QUERY_THRESHOLD` rows interrupt for approval.
- **API auth**: optional bearer tokens checked in constant time (`core/security.py`).
- **Secrets**: connection strings may reference env vars (`url_env`) and are
  never returned by `/datasources`.

## Configuration & DI

`core/config.py` uses pydantic-settings (defaults → `.env` → environment).
`core/container.py` maps settings to adapters, e.g.:

| Setting               | Chooses                                              |
|-----------------------|------------------------------------------------------|
| `GROQ_API_KEY`        | `GroqLLMProvider` via `providers/llms/factory.py`    |
| `REDIS_URL`+`CACHE_ENABLED` | `RedisCache`, else `InMemoryCache`           |
| `DATASOURCE_URL`      | default datasource merged into the YAML registry     |
| `LANGFUSE_ENABLED`    | `TracedLLMProvider` wrapper + `sql-agent-run` traces |
| `INPUT/OUTPUT_GUARDRAILS_ENABLED` | guardrail nodes in the graph            |

## Observability

- `core/observability.py` initializes the LangFuse client and a `TracingService`.
  `SQLAgent.invoke` records a `sql-agent-run` trace (session = thread_id) with
  LLM generations (via `TracedLLMProvider`), SQL, retries, execution stats, and
  the final result. All guardrail-enabled code degrades to no-ops when
  `LANGFUSE_ENABLED=false`.
- `core/telemetry.py` configures OpenTelemetry + Prometheus metrics
  (query counters, latency, cache hits) with lazy, guarded init.
- `docker/otel/otel-collector.yaml` provides a local OTLP collector.

## Evaluation

`tests/eval/run_eval.py` asks 50 questions (`tests/eval/cases.py`) against a
fresh demo database. An answer is correct when the agent's rows hold the same
values as the reference query's rows. A second model judges faithfulness, and
latency, retries and tokens are recorded in `evals/results.json`. With LangFuse
enabled, each case is also a `sql-agent-eval` trace with scores.

```bash
python -m tests.eval.run_eval --pace 20
```

## Follow-ups and the semantic layer

Each answer and its SQL are kept in per-thread memory and passed to the planner
and SQL generator, so "only the US ones" can build on the previous query. A
datasource may name a `semantic_layer_file` whose metrics and glossary are added
to the generation prompt.

## Hosted demo

`demo/` runs the same graph in one Streamlit process. For sample questions a
`ReplayLLM` returns recorded model output; everything else runs live.

## Testing strategy

| Layer     | What it covers                                              |
|-----------|-------------------------------------------------------------|
| unit      | validator, chart recommender, cache, memory, database, optimizer, guardrails, tracing |
| contract  | proves each adapter satisfies its `Protocol`               |
| integration| full agent flow with a `FakeLLM`, API (auth, SSE, approve) |
| eval      | `tests/eval/evaluator.py` measures SQL accuracy, execution accuracy, semantic match, faithfulness, latency, retries |

The `FakeLLM` in `tests/integration/test_agent_flow.py` stands in for Groq so
the whole pipeline runs without API keys.
