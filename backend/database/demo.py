"""Create the bundled SQLite demo database."""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

SEED_FILE = Path(__file__).resolve().parents[2] / "docker" / "sqlite" / "init.sql"


def build_demo_database(path: Path | None = None, *, seed_file: Path = SEED_FILE) -> Path:
    """Create a fresh demo database, replacing any file at ``path``.

    Args:
        path: Where to write the database. Defaults to a new temp directory.
        seed_file: SQL script that creates and fills the tables.

    Returns:
        The database path.
    """
    path = path or Path(tempfile.mkdtemp(prefix="sql-agent-")) / "demo.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(seed_file.read_text(encoding="utf-8"))
        connection.commit()
    finally:
        connection.close()
    return path


def read_only_url(path: Path) -> str:
    """Return a SQLAlchemy URL that opens the SQLite file read-only."""
    return f"sqlite:///file:{path.resolve().as_posix()}?mode=ro&uri=true"


def main() -> None:
    """Write ``./data.db`` for local development."""
    print(f"Created {build_demo_database(Path('data.db'))}")


if __name__ == "__main__":
    main()
