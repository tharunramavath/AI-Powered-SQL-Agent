"""The eval dataset itself must be sound, checked without an LLM."""

from __future__ import annotations

import sqlite3

import pytest

from backend.database.demo import build_demo_database
from tests.eval.cases import load_default_cases
from tests.eval.evaluator import rows_match

CASES = load_default_cases()


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    path = build_demo_database(tmp_path_factory.mktemp("cases") / "demo.db")
    connection = sqlite3.connect(path)
    yield connection
    connection.close()


def test_case_ids_and_questions_are_unique():
    assert len({c.id for c in CASES}) == len(CASES) >= 50
    assert len({c.question for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_reference_query_returns_data(demo, case):
    rows = demo.execute(case.expected_sql).fetchall()
    assert rows and rows[0][0] is not None


@pytest.mark.parametrize("case", [c for c in CASES if " LIMIT " in c.expected_sql], ids=lambda c: c.id)
def test_top_n_has_no_tie_at_the_cutoff(demo, case):
    sql, limit = case.expected_sql.rsplit(" LIMIT ", 1)
    order_by = sql.rsplit(" ORDER BY ", 1)[1].removesuffix(" DESC")
    score = sql.rsplit(" ORDER BY ", 1)[0]
    score = score.replace("SELECT ", f"SELECT {order_by} AS score, ", 1) if len(order_by) > 2 else score
    rows = demo.execute(f"{score} ORDER BY {order_by} DESC").fetchall()
    n = int(limit)
    column = 0 if len(order_by) > 2 else -1
    assert rows[n - 1][column] != rows[n][column]


def test_rows_match_allows_extra_columns_but_not_wrong_values():
    expected = [("a", 1.0), ("b", 2.0)]
    assert rows_match(expected, [{"id": 9, "n": "b", "v": 2}, {"id": 8, "n": "a", "v": 1}])
    assert not rows_match(expected, [{"n": "a", "v": 1}, {"n": "b", "v": 3}])
    assert not rows_match(expected, [{"n": "a", "v": 1}])
    assert not rows_match(expected, [{"n": "b", "v": 2}, {"n": "a", "v": 1}], ordered=True)
