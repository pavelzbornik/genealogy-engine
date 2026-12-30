"""Contracts between sync and the SQLite implementation."""
import ast
import json
import sqlite3
import sys
from contextlib import closing
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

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


def test_cli_search_keeps_the_facade_and_person_metadata(tmp_path, capsys):
    from engine.__main__ import main
    from engine.database import search
    from test_engine_bridges import _seed_family

    assert db.fts_search is search.fts_search
    root, path = _seed_family(tmp_path)
    assert main(["--root", root, "--db", path, "search", "Jan Novak", "--type", "person"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert [(h["entity_id"], h["familysearch_id"]) for h in hits] == [("I2", "FS-222")]
    with closing(db.connect_db(path, read_only=True)) as con:
        con.execute("BEGIN")
        assert hits == search.fts_search(con, "Jan Novak", "person")
        assert con.in_transaction


def _imports(path):
    package = ".".join(path.parent.relative_to(ROOT).parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            yield from (base + "." + alias.name for alias in node.names)


def test_database_dependency_direction():
    # Cover local imports inside functions as well as startup imports.
    allowed = {
        "__init__": set(),
        "schema": set(),
        "search": set(),
        "indexing": {"search"},
        "logs": {"indexing"},
        "projection": {"indexing"},
        "derived": set(),
    }
    folder = ROOT / "engine" / "database"
    assert {p.stem for p in folder.glob("*.py")} == allowed.keys()
    for path in folder.glob("*.py"):
        for name in _imports(path):
            if name.startswith("engine.database."):
                assert name.split(".")[2] in allowed[path.stem], (path, name)
            elif name.startswith("engine."):
                assert path.stem not in {"schema", "search"}, (path, name)
                assert name.startswith("engine.core."), (path, name)
                assert name.split(".")[2] not in {"db", "reports"}, (path, name)
