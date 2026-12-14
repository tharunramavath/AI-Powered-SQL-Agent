"""Regression tests for multi-turn retries, approval, validation and T-SQL."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from backend.agents.state import initial_state
from backend.agents.validator import SqlValidator
from backend.cache.result_cache import ResultCache
from backend.database.connection import SqlAlchemyDialect
from backend.database.dialects import normalize_sql_for_dialect
from backend.models.datasource import DatasourceConfig
from tests.integration.test_agent_flow import _make_agent

GOOD = "SELECT name FROM products LIMIT 5"


def _ask(agent, thread_id="t"):
    state = initial_state("List products", "test", thread_id)
    return agent.invoke(state, config={"configurable": {"thread_id": thread_id}})


class TestMultiTurnThread:
    """Per-question bookkeeping must not carry over on a reused thread."""

    def test_retry_budget_resets_each_question(self, dialect, schema):
        sqls = [GOOD] * 4 + ["SELECT nope FROM products", GOOD]
        agent, _ = _make_agent(dialect, schema, sql_responses=sqls)
        assert [_ask(agent).retries for _ in range(4)] == [0, 0, 0, 0]

        result = _ask(agent)
        assert result.error is None
        assert result.retries == 1

    def test_cached_flag_resets_each_question(self, dialect, schema, result_cache):
        sqls = [GOOD, GOOD, "SELECT price FROM products"]
        agent, _ = _make_agent(dialect, schema, result_cache=result_cache, sql_responses=sqls)
        assert [_ask(agent).cached for _ in range(3)] == [False, True, False]


def _approval_agent(dialect, schema):
    agent, _ = _make_agent(dialect, schema, require_approval=True, expensive_threshold=0)
    return agent


CONFIG = {"configurable": {"thread_id": "a"}}


class TestApproval:
    """Expensive queries pause, then run or stop according to the decision."""

    def test_pause_then_approve(self, dialect, schema):
        agent = _approval_agent(dialect, schema)
        pending = _ask(agent, "a")
        assert pending.error is None
        assert pending.approval_required and pending.needs_approval
        assert pending.thread_id == "a"
        assert pending.sql.upper().startswith("SELECT")
        assert pending.rows == []

        done = agent.resume(config=CONFIG, resume_value=True)
        assert done.error is None
        assert done.row_count == 3
        assert done.approval_required is False

    def test_pause_then_reject(self, dialect, schema):
        agent = _approval_agent(dialect, schema)
        _ask(agent, "a")
        done = agent.resume(config=CONFIG, resume_value=False)
        assert "not approved" in done.error
        assert done.rows == []

    async def test_stream_reports_pending_approval(self, schema, tmp_path):
        # Streaming runs nodes on worker threads, which can't see :memory:.
        url = f"sqlite:///{(tmp_path / 'stream.db').as_posix()}"
        database = SqlAlchemyDialect(DatasourceConfig(id="test", url=url))
        with database.engine.begin() as conn:
            conn.execute(text("CREATE TABLE products (name TEXT)"))
            conn.execute(text("INSERT INTO products VALUES ('Laptop')"))
        agent = _approval_agent(database, schema)
        state = initial_state("List products", "test", "a")
        snapshots = [s async for s in agent.astream(state, config=CONFIG)]
        results = [s["result"] for s in snapshots if s.get("result")]
        assert results and results[-1].approval_required
        assert agent.resume(config=CONFIG, resume_value=True).row_count == 1
        database.close()


class TestColumnAndKeywordChecks:
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT nope FROM products",
            "SELECT p.nope FROM products p",
            "SELECT name FROM products WHERE nope = 1",
            "SELECT p.total_price FROM products p JOIN orders o ON o.product_id = p.id",
            "WITH t AS (SELECT name FROM products) SELECT price FROM t",
        ],
    )
    def test_unknown_column_rejected(self, schema, sql):
        result = SqlValidator(schema=schema, dialect="sqlite").validate(sql)
        assert not result.valid
        assert "unknown tables/columns" in result.reasons[0]

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT NAME, Price FROM Products",
            "SELECT main.products.name FROM main.products",
            "SELECT name AS n, COUNT(*) AS c FROM products GROUP BY n HAVING c > 0 ORDER BY c",
            "SELECT name FROM (SELECT name FROM products) AS s",
            "SELECT name FROM products p WHERE EXISTS "
            "(SELECT 1 FROM orders o WHERE o.product_id = p.id)",
            "SELECT name FROM products UNION SELECT name FROM customers",
            "SELECT name FROM products WHERE name = 'Update Kit'",
            "SELECT REPLACE(name, 'a', 'delete') FROM products",
            'SELECT name AS "update" FROM products',
        ],
    )
    def test_safe_query_allowed(self, schema, sql):
        result = SqlValidator(schema=schema, dialect="sqlite").validate(sql)
        assert result.valid, result.reasons

    @pytest.mark.parametrize(
        "sql",
        [
            "WITH d AS (DELETE FROM products RETURNING *) SELECT * FROM d",
            "SELECT 1 /*! DROP TABLE products */",
            "SELECT name FROM products FOR UPDATE",
        ],
    )
    def test_write_keywords_still_rejected(self, schema, sql):
        assert not SqlValidator(schema=schema, dialect="postgresql").validate(sql).valid


class TestSqlServer:
    def test_limit_becomes_top(self, schema):
        result = SqlValidator(schema=schema, dialect="mssql").validate(
            "SELECT name FROM products ORDER BY name LIMIT 5"
        )
        assert result.valid, result.reasons
        assert result.sql == "SELECT TOP 5 name FROM products ORDER BY name"

    def test_top_and_brackets_accepted(self, schema):
        validator = SqlValidator(schema=schema, dialect="mssql")
        assert validator.validate("SELECT TOP 5 [name] FROM [products]").valid
        assert not validator.validate("SELECT TOP 5 [nope] FROM [products]").valid

    def test_postgres_sql_is_unchanged(self):
        sql = "select name from products order by name desc nulls last"
        assert normalize_sql_for_dialect(sql, "postgresql") == sql

    def test_different_top_values_get_different_cache_keys(self):
        cache = ResultCache(None)
        keys = {
            cache.cache_key(sql, datasource_id="d", max_rows=500)
            for sql in (
                "SELECT TOP 5 name FROM products",
                "SELECT TOP 10 name FROM products",
                "SELECT TOP 5 * FROM products",
                "SELECT TOP 10 * FROM products",
            )
        }
        assert len(keys) == 4
