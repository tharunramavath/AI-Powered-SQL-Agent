"""The demo's agent wiring, kept free of Streamlit so it can be tested.

It never reads an API key from the environment: a sample question replays the
model output recorded by the eval run, and a free-form question uses only the
key the visitor supplies.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from backend.agents.sql_agent import SQLAgent
from backend.agents.state import initial_state
from backend.agents.validator import SqlValidator
from backend.database.connection import SqlAlchemyDialect
from backend.database.demo import build_demo_database, read_only_url
from backend.database.executor import execute_read_only
from backend.interfaces.llm import LLMProvider, LLMResponse
from backend.memory.context import ConversationMemory
from backend.models.datasource import DatasourceConfig, load_datasources
from backend.providers.llms.groq import GroqLLMProvider
from backend.providers.memory.thread_store import InMemoryMemoryBackend

ROOT = Path(__file__).resolve().parent.parent
RESULTS_FILE = ROOT / "evals" / "results.json"
MODEL = "openai/gpt-oss-120b"
MAX_ROWS = 200
TIMEOUT_SECONDS = 10


class ReplayLLM:
    """Returns one eval case's recorded model output instead of calling a model."""

    model = "recorded"
    temperature = 0.0
    max_tokens = 0

    def __init__(self, record: dict[str, Any]):
        self._record = record

    def complete(self, messages, **kwargs) -> LLMResponse:
        prompt = messages[-1].content
        if "Write a single read-only SQL query" in prompt:
            content = self._record["sql"]
        elif "You are a query planner" in prompt:
            content = json.dumps(self._record["plan"] or {"intent": self._record["question"]})
        else:
            content = self._record["summary"]
        return LLMResponse(content=content, model=self.model)

    def complete_json(self, messages, **kwargs) -> dict[str, Any]:
        return json.loads(self.complete(messages).content)


def load_results(path: Path = RESULTS_FILE) -> dict[str, Any]:
    """Load the recorded eval run."""
    return json.loads(path.read_text(encoding="utf-8"))


def open_database() -> SqlAlchemyDialect:
    """Create the demo database and open it read-only."""
    path = build_demo_database()
    layer = load_datasources()[0].semantic_layer
    return SqlAlchemyDialect(
        DatasourceConfig(id="demo", url=read_only_url(path), semantic_layer=layer)
    )


def _agent(database: SqlAlchemyDialect, llm: LLMProvider, **kwargs: Any) -> SQLAgent:
    return SQLAgent(
        llm=llm,
        database=database,
        metrics=database.config.metrics,
        glossary=database.config.glossary,
        max_rows=MAX_ROWS,
        timeout_seconds=TIMEOUT_SECONDS,
        **kwargs,
    )


def _ask(agent: SQLAgent, question: str, thread_id: str) -> dict[str, Any]:
    result = agent.invoke(
        initial_state(question, "demo", thread_id),
        config={"configurable": {"thread_id": thread_id}},
    )
    return result.model_dump(mode="json")


def replay(database: SqlAlchemyDialect, record: dict[str, Any]) -> dict[str, Any]:
    """Run the real pipeline for a sample question, with recorded model output."""
    # The faithfulness judge needs a live model, so it is off for replays.
    agent = _agent(database, ReplayLLM(record), output_guardrails_enabled=False)
    return _ask(agent, record["question"], uuid.uuid4().hex)


class LiveSession:
    """A visitor's own agent: their key, their conversation memory."""

    def __init__(self, database: SqlAlchemyDialect, api_key: str, model: str = MODEL):
        if not api_key.strip():
            raise ValueError("A Groq API key is required.")
        llm = GroqLLMProvider(api_key=api_key.strip(), model=model)
        memory = ConversationMemory(InMemoryMemoryBackend())
        self._agent = _agent(database, llm, memory=memory)
        self._thread_id = uuid.uuid4().hex

    def ask(self, question: str) -> dict[str, Any]:
        return _ask(self._agent, question, self._thread_id)


def check_sql(database: SqlAlchemyDialect, sql: str) -> dict[str, Any]:
    """Validate hand-written SQL and, only if it passes, run it read-only."""
    verdict = SqlValidator(schema=database.load_schema(), dialect="sqlite").validate(sql)
    if not verdict.valid:
        return {"allowed": False, "reasons": verdict.reasons}
    try:
        _, rows, _ = execute_read_only(
            database.engine, verdict.sql, max_rows=50, timeout_seconds=TIMEOUT_SECONDS
        )
    except RuntimeError as exc:
        return {"allowed": True, "rows": [], "error": str(exc).splitlines()[0]}
    return {"allowed": True, "rows": rows, "error": None}
