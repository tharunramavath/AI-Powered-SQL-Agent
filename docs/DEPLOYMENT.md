# AI SQL Agent — Deployment

## Public demo on Streamlit Community Cloud (free)

`demo/streamlit_app.py` is a single-process app made for hosting. It needs **no
secrets**: sample questions replay model output recorded by the eval run, while
guardrails, SQL validation, the query and charts run live. Visitors who want to
ask their own questions, about the sample store or their own CSV or SQLite
upload, paste their own Groq key, which is kept only for their session. Uploads
are limited to 20 MB (`.streamlit/config.toml`) and 200,000 rows per CSV.

1. Push the repository to GitHub.
2. Go to <https://share.streamlit.io>, sign in with GitHub and click
   **Create app**.
3. Choose this repository, branch `main`, main file path
   `demo/streamlit_app.py`.
4. Pick a subdomain (**App URL**). Under **Advanced settings** keep Python 3.12
   and leave **Secrets** empty.
5. Click **Deploy**, then put the resulting `https://<name>.streamlit.app` link
   at the top of the README.

Community Cloud installs `demo/requirements.txt` (the file next to the app takes
precedence over the root lock file). Free apps sleep when idle, so the first
visit after a quiet spell takes a little longer.

**Do not add `GROQ_API_KEY` as a secret.** The demo never reads one, and keeping
it out means visitors cannot spend your quota.

## Credentials and databases

**Groq API key.** Create one at <https://console.groq.com/keys> and put it in
`.env` as `GROQ_API_KEY`. `.env` is ignored by git; never commit it.

**Database.** Set `DATASOURCE_URL` to any one of:

| Option | URL |
|--------|-----|
| SQLite demo data, no server | `sqlite:///./data.db` (create it with `uv run python -m backend.database.demo`) |
| Postgres from Compose (`docker compose up -d postgres`) | `postgresql+psycopg://agent_ro:agent_ro@localhost:5432/agent` |
| Your own or a hosted Postgres | `postgresql+psycopg://USER:PASSWORD@host:5432/dbname` |

Postgres needs the driver: `uv sync --extra db-postgres`. Use a role that can
only read. For your own data, remove `semantic_layer_file` from
`backend/config/datasources.yaml` or write your own definitions.

**LangFuse (optional).** Create a project at <https://cloud.langfuse.com> and set
`LANGFUSE_ENABLED=true`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.

## Local development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev --extra ui
cp .env.example .env                  # add GROQ_API_KEY
uv run python -m backend.database.demo   # creates ./data.db
# set DATASOURCE_URL=sqlite:///./data.db in .env
uv run ai-sql-agent                   # API on :8000
uv run streamlit run streamlit_app.py # UI on :8501, in a second terminal
```

## Docker Compose

```bash
cp .env.example .env        # set GROQ_API_KEY
docker compose up --build
```

| Service          | Purpose                             | Port (localhost) |
|------------------|-------------------------------------|------------------|
| `ui`             | Streamlit chat UI                   | 8501             |
| `app`            | FastAPI backend                     | 8000             |
| `postgres`       | seeded demo database                | 5432             |
| `redis`          | query-result cache                  | —                |
| `otel-collector` | OTLP traces (`--profile extras`)    | —                |

Open <http://localhost:8501>. The agent connects to Postgres as `agent_ro`,
which can only `SELECT`. Postgres seeds itself on first start; after the seed
data changes, run `docker compose down -v` once.

## Single container

The image runs the API by default and includes the SQLite demo data:

```bash
docker build -t ai-sql-agent .
docker run -p 8000:8000 -e GROQ_API_KEY=your-key ai-sql-agent
```

## Before exposing the API to others

The API is not hardened for anonymous public traffic:

- Set `API_KEYS`. With none set, anyone who can reach it can spend your LLM
  quota.
- There is **no rate limiting**; put a gateway or proxy that provides it in
  front.
- Keys are all equal: there are no per-user roles or per-datasource permissions.
- Connect with a database role that can only read.
- Terminate TLS in front of it.

## Environment reference

See `.env.example` for the full list.

| Variable                      | Purpose                                  |
|-------------------------------|------------------------------------------|
| `GROQ_API_KEY`                | LLM provider key                         |
| `GROQ_MODEL`                  | model id (default `openai/gpt-oss-120b`) |
| `DATASOURCE_URL`              | SQLAlchemy URL of the database           |
| `API_KEYS`                    | bearer tokens accepted by the API        |
| `CACHE_ENABLED` / `REDIS_URL` | Redis result cache (in-memory otherwise) |
| `REQUIRE_APPROVAL`            | pause expensive queries for approval     |
| `EXPENSIVE_QUERY_THRESHOLD`   | estimated rows that count as expensive   |
| `QUERY_TIMEOUT_SECONDS`       | enforced on SQLite, Postgres and MySQL   |
| `INPUT_GUARDRAILS_ENABLED`    | block prompt injection                   |
| `OUTPUT_GUARDRAILS_ENABLED`   | verify the summary against the rows      |
| `OTEL_ENABLED`                | OpenTelemetry export                     |
| `LANGFUSE_ENABLED` and keys   | LangFuse tracing and eval scores         |
