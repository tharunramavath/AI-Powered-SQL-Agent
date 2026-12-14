# AI SQL Agent

[![CI](https://github.com/tharunramavath/AI-Powered-SQL-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/tharunramavath/AI-Powered-SQL-Agent/actions/workflows/ci.yml)

Ask a question in plain English and get an answer from a SQL database. A
LangGraph agent plans the query, writes the SQL, validates that it is read-only,
runs it, and checks its written answer against the rows that came back.

<!-- After deploying, add: **Live demo:** https://YOUR-APP.streamlit.app -->

![AI SQL Agent answering a revenue question with charts](docs/screenshot.jpg)

## Try the demo

| What you can do | API key needed |
|-----------------|----------------|
| Run sample questions (recorded model output, query and charts run live) | No |
| Try to get unsafe SQL past the validator | No |
| Browse the evaluation results | No |
| Ask your own questions about the sample store | Your own Groq key |
| Upload CSV files or a SQLite database and ask about them | Your own Groq key |

The hosted app holds no API key. Uploads go into a temporary read-only database
for that session. When you ask a question, table and column names and up to 20
result rows are sent to Groq, so don't upload confidential data.

## Results

50 questions, `openai/gpt-oss-120b`, run on 2026-12-14
([raw results](evals/results.json)).

| Category | Correct |
|----------|---------|
| Lookups | 12 / 12 |
| Aggregates | 10 / 10 |
| Joins | 11 / 12 |
| Time-based | 8 / 8 |
| Advanced | 8 / 8 |
| **Total** | **49 / 50** |

- **Faithfulness:** 50 / 50 answers judged consistent with their rows.
- **Latency:** 3.7 s median, 6.2 s at the 90th percentile, for the whole agent.
- **Cost:** about 2,500 tokens per question.

An answer is correct when its rows hold the same values as a hand-written
reference query. Faithfulness is judged by a second model
(`openai/gpt-oss-20b`). The one miss excluded cancelled orders from a count that
should have included them.

The dataset is small and synthetic (3 tables: 30 products, 80 customers, 900
orders), so this is a regression check, not a benchmark against other systems.

## How it works

```mermaid
flowchart LR
  Q[Question] --> G[Input guardrail] --> S[Read schema] --> P[Plan] --> W[Write SQL] --> V[Validate]
  V -->|invalid: retry| W
  V --> E[Execute] --> C[Chart] --> A[Explain] --> F[Check answer]
  E -->|error: retry| W
```

- **Layered safety.** A prompt-injection filter runs first. SQL is parsed with
  SQLGlot and must be a single read-only query over tables and columns that
  exist. The database connection is read-only, with row caps and timeouts.
- **Self-correction.** Validation and execution errors are fed back to the model.
- **Human approval.** The API pauses expensive queries until they are approved.
- **Semantic layer.** Business definitions, such as what counts as revenue, are
  given to the model ([semantic_layer.yaml](backend/config/semantic_layer.yaml)).
- **Faithfulness check.** An answer that doesn't match its rows is rewritten.

**Stack:** Python, LangGraph, Groq, SQLGlot, SQLAlchemy, FastAPI (with
server-sent events), Streamlit, SQLite, PostgreSQL, Redis, Docker, GitHub
Actions. LangFuse tracing, OpenTelemetry and Prometheus metrics are optional.

## Run it locally

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev --extra ui
uv run streamlit run demo/streamlit_app.py     # the demo, http://localhost:8501
```

For the full API and chat UI:

```bash
cp .env.example .env                           # set GROQ_API_KEY
uv run python -m backend.database.demo         # create the sample data.db
uv run ai-sql-agent                            # API on :8000
uv run streamlit run streamlit_app.py          # UI, in a second terminal
```

Or with Docker, which adds PostgreSQL and Redis:

```bash
docker compose up --build
```

PostgreSQL and SQLite are the databases this project is set up for. Other
SQLAlchemy databases may work but are untested.

## Tests and evaluation

```bash
uv run pytest                        # no API key needed
uv run ruff check .
uv run python -m tests.eval.run_eval # live eval, uses your Groq key
```

The tests use a fake model and cover the validator against a set of unsafe
queries, the agent's retry and approval paths, the API, uploads and the demo.
Add `--resume` to the eval if a rate limit stops it.

## Layout

```
backend/           FastAPI app and LangGraph agent
demo/              hosted demo (sample replays, safety lab, uploads)
streamlit_app.py   chat UI for the API
tests/             unit, contract, integration, eval harness and cases
evals/             latest eval results
docker/            database seeds and OpenTelemetry collector config
docs/              architecture and deployment
```

## Limitations

- The evaluation data is small and synthetic.
- API keys are the only authentication. There are no per-user permissions.
- The SQL validator is defence in depth. Against a real database, also connect
  with a role that can only read.
- The hosted demo is for trying the project, not for sensitive data.

## More

- [Architecture](docs/ARCHITECTURE.md)
- [Deployment](docs/DEPLOYMENT.md), including Streamlit Community Cloud
- [Testing guide](TESTING.md)

## License

[MIT](LICENSE)
