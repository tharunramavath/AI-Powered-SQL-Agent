"""Visitor uploads become private read-only databases."""

from __future__ import annotations

import sqlite3

import pytest

from demo import engine
from demo.data import UploadError, open_upload

SALES = b"Order ID,Region,Sales ($),Order,Update\n1,North,10.5,a,x\n2,South,20,b,y\n"


def test_csv_columns_become_queryable_identifiers():
    database = open_upload([("2026 Sales.csv", SALES)])
    table = database.load_schema().tables[0]
    assert table.name == "n_2026_sales"
    assert [c.name for c in table.columns] == [
        "order_id", "region", "sales", "order_value", "update_value",
    ]
    outcome = engine.check_sql(
        database, "SELECT region, SUM(sales) AS total, MAX(update_value) AS u "
        "FROM n_2026_sales GROUP BY region",
    )
    assert outcome["allowed"] and len(outcome["rows"]) == 2


def test_several_csvs_become_several_tables():
    database = open_upload([("a.csv", b"x\n1\n"), ("b.csv", b"y;z\n1;2\n")])
    assert sorted(t.name for t in database.load_schema().tables) == ["a", "b"]


def test_sqlite_upload_is_read_only(tmp_path):
    path = tmp_path / "shop.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE items (name TEXT)")
    connection.execute("INSERT INTO items VALUES ('pen')")
    connection.commit()
    connection.close()

    database = open_upload([("shop.db", path.read_bytes())])
    assert engine.check_sql(database, "SELECT name FROM items")["rows"] == [{"name": "pen"}]
    assert not engine.check_sql(database, "DELETE FROM items")["allowed"]


@pytest.mark.parametrize(
    "files",
    [
        [],
        [("x.exe", b"abc")],
        [("x.db", b"not a database")],
        [("x.csv", b"")],
        [("x.csv", b"only_header\n")],
        [("x.db", b"SQLite format 3\x00"), ("y.csv", b"a\n1\n")],
    ],
)
def test_bad_uploads_are_refused(files):
    with pytest.raises(UploadError):
        open_upload(files)
