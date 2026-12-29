"""What sync stores for the site about parent links and line ends. All people are invented."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from engine.core import writer
from engine.core.db import sync_db
from engine.core.edits import set_person_privacy
from engine.core.reports import chart_steps, line_end_reasons
from engine.core.storage import CanonicalStore, read_json, write_json_atomic


@pytest.fixture
def ws(tmp_path):
    """Nora (living) - Dan - Walt - Josiah; the last link is only probable."""
    store = CanonicalStore(str(tmp_path))
    write_json_atomic(store.project_path, {"schema_version": 1, "id": "t", "name": "T", "locale": "en", "root_person_id": "nora",
                                           "adapters": ["cz"], "living_policy": {"show_on_web": False}})
    people = {"nora": True, "dan": False, "walt": False, "josi": False}
    for pid, living in people.items():
        path = store.person_shard_path(pid)
        write_json_atomic(path, dict(read_json(path, {}), **{pid: {"id": pid, "full_name": pid.title() + " Fenn", "sex": "U", "living_override": living}}))
    rels = {f"r_{c}": {"id": f"r_{c}", "kind": "parent_child", "from_person_id": p, "to_person_id": c, "role": "father", "status": "accepted",
                       "evidence": [{"confidence": conf}]} for c, p, conf in (("nora", "dan", "fam"), ("dan", "walt", "doc"), ("walt", "josi", "prob"))}
    folder = tmp_path / "data" / "relationships"
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomic(str(folder / "parent_child.json"), rels)
    db = str(tmp_path / "work" / "engine.sqlite")
    sync_db(str(tmp_path), db_path=db)
    return str(tmp_path), db


def read(db, table):
    with sqlite3.connect(db) as con:
        return sorted(con.execute(f"SELECT * FROM {table}").fetchall())


def test_pedigree_shared_with_the_website(tmp_path):
    from engine.web.scripts.fixtures.pedigree import sync_family

    db = sync_family(tmp_path)
    expected = read_json(Path(__file__).parent / "fixtures" / "pedigree.json")
    for table in ("parent_steps", "line_ends"):
        assert read(db, table) == sorted(map(tuple, expected[table]))
    with sqlite3.connect(db) as con:
        # A private chart can explain a search or question that the site cannot.
        reasons = line_end_reasons(con, str(tmp_path))
        assert reasons["cara"]["code"] == "in_progress"
        assert reasons["faye"] == {"missing": ["father", "mother"], "code": "not_found", "years": "1821"}
        assert reasons["jill"]["code"] is None and not reasons["jill"]["years"]
        assert "iris" not in reasons


def search(root, db, lid, *people, years="1838-1846", outcome="not_found"):
    writer.append_search_log(root, {"id": lid, "date": "2026-11-01", "text": "Looked", "outcome": outcome,
                                    "persons": [{"id": p, "role": "searched", "how": "id"} for p in people],
                                    "coverage": [{"repository": "Milltown", "checked": "register", "access": "browser", "years": years}]}, db)


def test_sync_stores_the_steps_and_ends_of_the_direct_line(ws):
    root, db = ws
    assert read(db, "parent_steps") == [("dan", "walt", "doc"), ("nora", "dan", "known"), ("walt", "josi", "prob")]
    assert read(db, "line_ends") == [("dan", "mother", "no_search", ""), ("josi", "father,mother", "no_search", ""), ("walt", "mother", "no_search", "")]
    with sqlite3.connect(db) as con:
        assert dict(((c, p), s) for c, p, s in read(db, "parent_steps")) == chart_steps(con, "nora")["links"]
        assert {pid for pid, *_ in read(db, "line_ends")} == set(line_end_reasons(con, root))


@pytest.mark.parametrize("more,reason", [
    ({"public": True, "public_title": "Who were Josiah's parents?"}, ("in_progress", "")),
    ({}, ("not_found", "1838\u20131846")), ({"public": False, "public_title": "Who?"}, ("not_found", "1838\u20131846")),
    ({"public": True, "public_title": " "}, ("not_found", "1838\u20131846"))])
def test_a_new_search_or_published_item_changes_the_reason_at_the_next_sync(ws, more, reason):
    root, db = ws
    search(root, db, "l1", "josi")
    assert ("josi", "father,mother", "not_found", "1838\u20131846") in read(db, "line_ends")
    folder = Path(root) / "data" / "research"
    folder.mkdir(exist_ok=True)
    write_json_atomic(str(folder / "items.json"), {"Q": {"id": "Q", "title": "x", "status": "probiha", "person_ids": ["josi"], **more}})
    sync_db(root, db_path=db)
    assert ("josi", "father,mother", *reason) in read(db, "line_ends")


def test_a_search_that_visitors_must_not_see_gives_no_reason(ws):
    root, db = ws
    search(root, db, "l1", "josi", "nora")      # Nora is living, so the log line is hidden
    assert ("josi", "father,mother", "", "") in read(db, "line_ends")
    search(root, db, "l2", "josi", years="1850")
    assert ("josi", "father,mother", "not_found", "1850") in read(db, "line_ends")


def test_a_restricted_person_has_no_line_end(ws):
    root, db = ws
    set_person_privacy(root, "josi", "restricted", db_path=db)
    assert "josi" not in {pid for pid, *_ in read(db, "line_ends")}


def test_a_workspace_without_a_root_stores_nothing(ws):
    root, db = ws
    store = CanonicalStore(root)
    write_json_atomic(store.project_path, dict(store.load_project(), root_person_id=None))
    sync_db(root, db_path=db)
    assert read(db, "parent_steps") == read(db, "line_ends") == []
