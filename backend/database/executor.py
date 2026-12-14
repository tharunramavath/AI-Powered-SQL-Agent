"""Read-only SQL execution with row caps and timing.

Executes validated SELECT statements against a SQLAlchemy engine, enforces a
hard row limit, measures execution time, and returns dict rows.
"""

from __future__ import annotations

import contextlib
import sqlite3
import time
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from backend.core.logging import get_logger
from backend.models.schemas import ExecutionStats

logger = get_logger(__name__)


def execute_read_only(
    engine: Engine,
    sql: str,
    *,
    max_rows: int,
    timeout_seconds: int,
) -> tuple[list[str], list[dict[str, Any]], ExecutionStats]:
    """Run a SELECT statement and return columns, rows, and stats.

    At most ``max_rows`` rows are fetched and the transaction is never
    committed. Postgres also marks it READ ONLY. For defense in depth the URL
    should belong to a role with SELECT-only privileges.

    The timeout is enforced on SQLite, PostgreSQL and MySQL. Other databases
    rely on their own server-side limits.

    Args:
        engine: SQLAlchemy engine.
        sql: The SELECT statement to execute.
        max_rows: Hard cap on returned rows.
        timeout_seconds: Statement timeout.

    Returns:
        Tuple of (column names, rows, execution stats).

    Raises:
        RuntimeError: On database errors, with the DB error message attached.
    """
    start = time.perf_counter()
    try:
        with engine.connect() as conn, _statement_limits(conn, timeout_seconds):
            result = conn.execute(text(sql))
            columns = list(result.keys())
            rows: list[dict[str, Any]] = []
            truncated = False
            for idx, row in enumerate(result.mappings()):
                if idx >= max_rows:
                    truncated = True
                    break
                rows.append(_sanitize_row(dict(row)))
    except Exception as exc:
        logger.warning("query_execution_failed", error=str(exc))
        raise RuntimeError(f"Query execution failed: {exc}") from exc

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    stats = ExecutionStats(
        execution_time_ms=round(elapsed_ms, 2),
        rows_returned=len(rows),
        truncated=truncated,
    )
    return columns, rows, stats


@contextlib.contextmanager
def _statement_limits(conn: Connection, timeout_seconds: int) -> Iterator[None]:
    """Apply a statement timeout (and read-only mode) to one connection.

    Args:
        conn: The connection about to run the query.
        timeout_seconds: Maximum run time.

    Yields:
        None, while the limits are in force.
    """
    dialect = conn.dialect.name
    millis = int(timeout_seconds * 1000)
    if dialect == "sqlite":
        raw = conn.connection.dbapi_connection
        raw.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        deadline = time.monotonic() + timeout_seconds
        # A non-zero return from the progress handler aborts the statement.
        raw.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
        try:
            yield
        finally:
            raw.set_progress_handler(None, 0)
        return
    if dialect == "postgresql":
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql(f"SET LOCAL statement_timeout = {millis}")
    elif dialect == "mysql":
        conn.exec_driver_sql(f"SET SESSION max_execution_time = {millis}")
    yield


def _sanitize_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert non-JSON-serializable values (dates, decimals, bytes) to JSON-safe types.

    Args:
        row: A raw row dict from the driver.

    Returns:
        A row dict whose values are JSON-serializable.
    """
    cleaned: dict[str, Any] = {}
    for key, value in row.items():
        if value is None:
            cleaned[key] = None
        elif isinstance(value, (str, int, float, bool)):
            cleaned[key] = value
        elif isinstance(value, Decimal):
            # Postgres NUMERIC/SUM values must stay numbers for charts.
            cleaned[key] = float(value)
        elif hasattr(value, "isoformat"):
            try:
                cleaned[key] = value.isoformat()
            except Exception:
                cleaned[key] = str(value)
        elif isinstance(value, (bytes, bytearray)):
            cleaned[key] = value.hex()
        else:
            cleaned[key] = str(value)
    return cleaned
