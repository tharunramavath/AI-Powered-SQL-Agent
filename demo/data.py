"""Turn a visitor's CSV or SQLite upload into a private, read-only database."""

from __future__ import annotations

import csv
import io
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pandas as pd

from backend.database.connection import SqlAlchemyDialect
from backend.database.demo import read_only_url
from backend.models.datasource import DatasourceConfig
from backend.prompts.sql_rules import DANGEROUS_KEYWORDS

MAX_TABLES = 20
MAX_COLUMNS = 100
MAX_ROWS_PER_TABLE = 200_000
SQLITE_HEADER = b"SQLite format 3\x00"
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}

# Names that would need quoting, or that the validator treats as write keywords.
_RESERVED = {k.lower() for k in DANGEROUS_KEYWORDS} | {
    "all", "and", "as", "between", "by", "case", "check", "default", "distinct", "else",
    "from", "group", "having", "in", "index", "is", "join", "limit", "not", "null", "on",
    "or", "order", "primary", "references", "select", "set", "table", "to", "union",
    "unique", "values", "when", "where", "with",
}


class UploadError(ValueError):
    """The upload can't be used; the message is safe to show."""


def safe_name(raw: str, taken: set[str], fallback: str) -> str:
    """Return a unique snake_case SQL identifier for a file or column name."""
    name = re.sub(r"[^0-9a-z]+", "_", str(raw).lower()).strip("_") or fallback
    if name[0].isdigit():
        name = f"n_{name}"
    if name in _RESERVED or name.startswith(("sqlite_", "pg_")):
        name = f"{name}_value"
    candidate, number = name, 2
    while candidate in taken:
        candidate, number = f"{name}_{number}", number + 1
    taken.add(candidate)
    return candidate


def _read_csv(name: str, content: bytes) -> pd.DataFrame:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    try:
        delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    try:
        frame = pd.read_csv(io.StringIO(text), sep=delimiter, nrows=MAX_ROWS_PER_TABLE + 1)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise UploadError(f"'{name}' could not be read as CSV.") from exc
    if len(frame) > MAX_ROWS_PER_TABLE:
        raise UploadError(f"'{name}' has more than {MAX_ROWS_PER_TABLE:,} rows.")
    if len(frame.columns) > MAX_COLUMNS:
        raise UploadError(f"'{name}' has more than {MAX_COLUMNS} columns.")
    if frame.empty:
        raise UploadError(f"'{name}' has no data rows.")
    taken: set[str] = set()
    frame.columns = [safe_name(c, taken, f"column_{i}") for i, c in enumerate(frame.columns, 1)]
    return frame


def _write_csvs(files: list[tuple[str, bytes]], path: Path) -> None:
    if len(files) > MAX_TABLES:
        raise UploadError(f"Upload at most {MAX_TABLES} files.")
    taken: set[str] = set()
    connection = sqlite3.connect(path)
    try:
        for name, content in files:
            table = safe_name(Path(name).stem, taken, "data")
            _read_csv(name, content).to_sql(table, connection, index=False)
        connection.commit()
    finally:
        connection.close()


def _write_sqlite(content: bytes, path: Path) -> None:
    if not content.startswith(SQLITE_HEADER):
        raise UploadError("That file is not a SQLite database.")
    path.write_bytes(content)
    try:
        connection = sqlite3.connect(path)
        try:
            tables = connection.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0]
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise UploadError("That database file is damaged or encrypted.") from exc
    if not tables:
        raise UploadError("That database has no tables.")


def open_upload(files: list[tuple[str, bytes]]) -> SqlAlchemyDialect:
    """Build a read-only database from uploaded ``(filename, content)`` pairs.

    Accepts either one SQLite file or one or more CSV files (one table each).

    Args:
        files: The uploaded files.

    Returns:
        A dialect over a new temporary database.

    Raises:
        UploadError: If the files can't be used.
    """
    if not files:
        raise UploadError("No files were uploaded.")
    suffixes = [Path(name).suffix.lower() for name, _ in files]
    if any(s in SQLITE_SUFFIXES for s in suffixes) and len(files) > 1:
        raise UploadError("Upload one SQLite file, or only CSV files.")
    if any(s not in SQLITE_SUFFIXES | {".csv", ".tsv", ".txt"} for s in suffixes):
        raise UploadError("Only CSV and SQLite files are supported.")

    folder = Path(tempfile.mkdtemp(prefix="upload-"))
    path = folder / "upload.db"
    try:
        if suffixes[0] in SQLITE_SUFFIXES:
            _write_sqlite(files[0][1], path)
        else:
            _write_csvs(files, path)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return SqlAlchemyDialect(DatasourceConfig(id="upload", url=read_only_url(path)))
