"""Contracts between sync and the SQLite implementation."""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core import db


def test_schema_uses_the_callers_transaction():
    from engine.database import schema

    assert db.SCHEMA_SQL == schema.SCHEMA_SQL
    assert db.SCHEMA_VERSION == schema.SCHEMA_VERSION
    assert db._init_schema is schema.init_schema
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute("CREATE TABLE legacy(id)")
        con.execute("BEGIN")
        schema.rebuild_schema(con)
        assert schema.read_manifest(con) == {}
        assert con.in_transaction
        con.rollback()
        assert con.execute("SELECT * FROM legacy").fetchall() == []
        assert schema.read_manifest(con) is None
