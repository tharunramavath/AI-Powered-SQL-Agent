# ============================================================
# AI SQL Agent image: runs the API (default) or the Streamlit UI.
#   docker build -t ai-sql-agent .
#   docker run -p 8000:8000 -e GROQ_API_KEY=... ai-sql-agent
# Without DATASOURCE_URL it queries the bundled SQLite demo data.
# ============================================================

FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# The virtualenv is built at the same path it runs from.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project \
    --extra ui --extra db-postgres --extra cache-redis --extra otel

# ------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH=/app/.venv/bin:$PATH \
    HOME=/tmp

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY backend ./backend
COPY .streamlit ./.streamlit
COPY demo ./demo
COPY evals ./evals
COPY docker/sqlite/init.sql ./docker/sqlite/init.sql
COPY streamlit_app.py ./

# Bundled demo database; override DATASOURCE_URL to use your own.
RUN mkdir -p /app/data \
    && python -c "from pathlib import Path; from backend.database.demo import build_demo_database as build; build(Path('/app/data/demo.db'))"
ENV DATASOURCE_URL=sqlite:////app/data/demo.db

USER 65534:65534
EXPOSE 8000 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health', timeout=4)"

CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
