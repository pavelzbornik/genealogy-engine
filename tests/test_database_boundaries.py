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


def test_derived_rows_roll_back_with_the_caller(tmp_path):
    from engine.database import derived
    from test_engine_bridges import _seed_family

    assert db._recompute_derived is derived.recompute_derived
    _, path = _seed_family(tmp_path)
    with closing(db.connect_db(path)) as con:
        con.execute("BEGIN")
        con.execute("DELETE FROM person_computed")
        con.execute("SAVEPOINT before_computation")
        derived.recompute_derived(con, db.load_ontology(["cz"]))
        assert con.execute("SELECT count(*) FROM person_computed").fetchone()[0] == 4
        con.execute("ROLLBACK TO before_computation")
        assert con.execute("SELECT count(*) FROM person_computed").fetchone()[0] == 0


def test_file_projection_uses_the_same_connection_as_search(tmp_path):
    from engine.database import projection
    from engine.core.storage import write_json_atomic

    assert db._load_file_into_db is projection.load_file_into_db
    assert db._delete_for_file is projection.delete_for_file
    path = tmp_path / "people.json"
    write_json_atomic(str(path), {"P1": {"full_name": "Adèle Weiß", "slug": "adele"}})
    with closing(sqlite3.connect(":memory:")) as con:
        con.row_factory = sqlite3.Row
        db._init_schema(con)
        con.execute("SAVEPOINT before_load")
        projection.load_file_into_db(con, path.name, str(path), "persons")
        hits = db.fts_search(con, "weiss", "person")
        assert [h["entity_id"] for h in hits] == ["P1"]
        assert "[Weiß]" in hits[0]["snippet"]
        con.execute("ROLLBACK TO before_load")
        assert not db.fts_search(con, "weiss")
        assert not con.execute("SELECT id FROM persons").fetchall()
