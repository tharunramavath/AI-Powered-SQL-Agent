"""The hosted demo must work with no API key at all."""

from __future__ import annotations

import pytest

from demo import engine

RECORD = {
    "question": "How many products are there?",
    "sql": "SELECT COUNT(*) AS total FROM products",
    "plan": {"intent": "count products", "tables": ["products"]},
    "summary": "There are 30 products.",
}


@pytest.fixture(scope="module")
def database():
    db = engine.open_database()
    yield db
    db.close()


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)


def test_replay_runs_the_query_live(database):
    result = engine.replay(database, RECORD)
    assert result["error"] is None
    assert result["rows"] == [{"total": 30}]
    assert result["summary"] == "There are 30 products."


def test_semantic_layer_is_loaded(database):
    assert "revenue" in [m.name for m in database.config.metrics]


def test_live_session_requires_the_visitors_own_key(database, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "owner-key-must-not-be-used")
    with pytest.raises(ValueError):
        engine.LiveSession(database, "   ")


def test_sql_playground_blocks_writes_and_runs_reads(database):
    assert engine.check_sql(database, "DROP TABLE products")["allowed"] is False
    outcome = engine.check_sql(database, "SELECT COUNT(*) AS n FROM customers")
    assert outcome["rows"] == [{"n": 80}]


def test_huge_values_are_refused(database):
    outcome = engine.check_sql(database, "SELECT zeroblob(100000000) AS x")
    assert outcome["error"] and outcome["rows"] == []
