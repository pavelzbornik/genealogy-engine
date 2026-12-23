"""The derived branch tables, `report branches` and the audit warning. All people and places are invented."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.core import reports  # noqa: E402
from engine.core.audit import run_audit  # noqa: E402
from engine.core.db import connect_db, sync_db  # noqa: E402
from engine.core.storage import CanonicalStore, write_json_atomic  # noqa: E402
from test_incremental_sync import _same_as_rebuild  # noqa: E402

LINE = {"slug": "vole", "name": "Volek", "legacy_k": 1, "forms": ["Volek", "Volková"]}


def save_person(root, pid, surname="Volek", year=None, **kw):
    store = CanonicalStore(root)
    person = dict({"id": pid, "slug": pid.lower(), "given_name": pid, "surname": surname,
                   "full_name": f"{pid} {surname}", "sex": "M", "living_override": False}, **kw)
    store.upsert_sharded_dict(store.person_shard_path(pid), {pid: person})
    if year:
        path = os.path.join(store.data_dir, "events", "by-volume", "none.json")
        try:
            with open(path, encoding="utf-8") as fh:
                events = json.load(fh)
        except OSError:
            events = {}
        events["b" + pid] = {"id": "b" + pid, "kind": "birth", "status": "accepted", "place_id": "pl_lhota",
                             "date": {"iso": str(year), "year": year, "precision": "year"},
                             "participants": [{"person_id": pid, "role": "principal"}],
                             "evidence": [{"confidence": "doc"}]}
        write_json_atomic(path, events)


def save_parent(root, parent, child, conf="doc", rid=None, **kw):
    store = CanonicalStore(root)
    rid = rid or f"r_{parent}_{child}"
    store.upsert_sharded_dict(store.relationship_shard_path(rid), {rid: dict(
        {"id": rid, "kind": "parent_child", "from_person_id": parent, "to_person_id": child, "role": "father",
         "status": "accepted", "evidence": [{"confidence": conf}]}, **kw)})


def save_entries(root, **entries):
    write_json_atomic(CanonicalStore(root).branches_path(), {
        key: dict({"id": key, "line_slug": "vole", "slug": key, "name": key.title(), "founder_ids": [],
                   "relation_type": "collateral", "description": ""}, **row) for key, row in entries.items()})


@pytest.fixture
def family(tmp_path):
    """L3 > L2 > L1 with the branches A (A, A1) and B (B, B1); B hangs on a probable link."""
    root = str(tmp_path)
    store = CanonicalStore(root)
    store.save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "Test", "root_person_id": "L1",
                        "adapters": ["cz"], "lineages": [LINE]})
    write_json_atomic(store.places_path(), {"pl_lhota": {"name": "Lhota", "country": "CZ"}})
    write_json_atomic(store.exceptions_path(), [])
    for pid, year in (("L3", 1700), ("L2", 1730), ("L1", 1760), ("A", 1735), ("A1", 1765), ("B", 1762), ("B1", 1790)):
        save_person(root, pid, year=year)
    for parent, child, conf in (("L3", "L2", "doc"), ("L2", "L1", "doc"), ("L3", "A", "doc"), ("A", "A1", "doc"),
                                ("L2", "B", "prob"), ("B", "B1", "doc")):
        save_parent(root, parent, child, conf)
    save_entries(root, volkovi={"founder_ids": ["A"], "relation_type": "unlinked"})
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    return root, db


def rows(db, sql, *args):
    con = connect_db(db, read_only=True)
    try:
        return [tuple(r) for r in con.execute(sql, args)]
    finally:
        con.close()


BRANCHES = "SELECT slug, kind, root_person_id, people, probable, name, entry_id FROM derived_branches ORDER BY position"


def test_sync_fills_the_tables(family):
    _, db = family
    assert rows(db, BRANCHES) == [("volkovi", "side", "A", 2, 0, "Volkovi", "volkovi"),
                                  ("b-b", "side", "B", 2, 1, "B Volek 1762, Lhota", None)]
    assert rows(db, "SELECT person_id, parent_id, part, branch_slug, probable, year, estimated "
                    "FROM derived_branch_members WHERE person_id IN ('L2','B') ORDER BY person_id") == [
        ("B", "L2", "side", "b-b", 1, 1762, 0), ("L2", "L3", "line", "", 0, 1730, 0)]


def test_a_new_child_shows_up_without_a_change_in_the_entries(family):
    root, db = family
    save_person(root, "A2", year=1768)
    save_parent(root, "A", "A2")
    _same_as_rebuild(root, db)
    assert rows(db, BRANCHES)[0][3] == 3


def test_editing_only_entries_or_only_surnames_rebuilds_the_tables(family):
    root, db = family
    save_entries(root, jini={"founder_ids": ["B1"]})
    _same_as_rebuild(root, db)
    assert [r[0] for r in rows(db, BRANCHES)] == ["b-a", "jini"]
    save_person(root, "Z", surname="Wolek", year=1800)
    sync_db(root, db)
    count = "SELECT count(*) FROM derived_branch_members"
    assert rows(db, count) == [(7,)]
    write_json_atomic(CanonicalStore(root).surnames_path(), {"vole": {"names": {"Volek": 7, "Wolek": 1}}})
    _same_as_rebuild(root, db)
    assert rows(db, count) == [(8,)]


def test_a_restricted_birth_does_not_leave_its_year_in_the_tables(family):
    root, db = family
    save_person(root, "A1", year=1777, restricted_events=["birth"])
    save_person(root, "B1", year=1799, privacy="restricted")
    sync_db(root, db)
    assert rows(db, "SELECT person_id, year, estimated FROM derived_branch_members "
                    "WHERE person_id IN ('A1','B1') ORDER BY 1") == [("A1", 1765, 1), ("B1", 1792, 1)]
    assert rows(db, "SELECT year_from, year_to FROM derived_branches ORDER BY position") == [(1735, 1735), (1762, 1762)]


def test_a_restricted_baptism_or_burial_hides_the_birth_or_death_as_well(family):
    from engine.core.branches import load_inputs

    root, db = family
    save_person(root, "A1", year=1777, restricted_events=["baptism"])
    save_person(root, "B1", year=1799, restricted_events=["burial"])
    sync_db(root, db)
    assert rows(db, "SELECT person_id, year, estimated FROM derived_branch_members "
                    "WHERE person_id IN ('A1','B1') ORDER BY 1") == [("A1", 1765, 1), ("B1", 1799, 0)]
    with sqlite3.connect(db) as con:
        people = load_inputs(con).people
    assert people["A1"].hidden_events == {"baptism", "birth"} and people["B1"].hidden_events == {"burial", "death"}


def test_report_branches_names_each_branch_and_each_problem(family):
    root, db = family
    save_parent(root, "A", "B1", rid="odd", kind="parent")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        report, = reports.branches_report(con)
        assert reports.branches_report(con, "vole") == [report]
        with pytest.raises(ValueError):
            reports.branches_report(con, "nobody")
    finally:
        con.close()
    assert (report["lineage"], report["people"], report["on_the_line"]) == ("vole", 7, 3)
    assert [(b["slug"], b["people"], b["link"], b["entry"]) for b in report["branches"]] == [
        ("volkovi", 2, "documented", "volkovi"), ("b-b", 2, "probable", None)]
    assert [(p["code"], p["ids"]) for p in report["problems"]] == [
        ("status_conflict", ["volkovi"]), ("skipped_relationship", ["odd"])]
    text = reports.format_branches([report])
    assert "Volek (vole): 7 people with the name, 3 on the direct line" in text
    assert "volkovi: 2 people, 1735–1765, documented link, Volkovi" in text
    assert "no entry" in text and "odd" in text


def test_the_command_prints_json(family):
    root, _ = family
    done = subprocess.run([sys.executable, "-m", "engine", "--root", root, "report", "branches", "vole", "--json"],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)[0]["branches"][1]["slug"] == "b-b"


def test_audit_counts_the_problems_in_one_warning(family):
    root, db = family
    con = connect_db(db, read_only=True)
    try:
        found = [f for f in run_audit(con, root, ["content"])["findings"] if f["code"] == "branches_to_review"]
        links = run_audit(con, root, ["links"])["findings"]
    finally:
        con.close()
    assert [(f["severity"], f["entity_ids"]) for f in found] == [("warning", ["vole"])]
    assert "1 " in found[0]["message"] and "report branches" in found[0]["message"]
    assert [f for f in links if "branch" in f["message"]] == []


def test_a_link_to_an_automatic_branch_page_is_valid(family):
    root, db = family
    os.makedirs(os.path.join(root, "data", "stories"), exist_ok=True)
    with open(os.path.join(root, "data", "stories", "s.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# S\n\n[one](/rod/vole/b-b/) [old](/rod/vole/b-a/) [none](/rod/vole/b-zz/)\n")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        bad = [f["message"] for f in run_audit(con, root, ["links"])["findings"]]
    finally:
        con.close()
    assert len(bad) == 1 and "b-zz" in bad[0]


def test_the_drawing_is_stored_for_a_lineage_that_shows_its_branches(family):
    root, db = family
    (data,), = rows(db, "SELECT data_json FROM branch_drawings WHERE line_slug = 'vole'")
    drawing = json.loads(data)
    assert {d[0] for d in drawing["wide"]["dots"]} == {"L1", "L2", "L3", "A", "A1", "B", "B1"}
    assert [g["key"] for g in drawing["groups"]] == ["line", "small"]
    assert drawing["groups"][1]["branches"] == ["volkovi", "b-b"]


def test_every_lineage_with_people_stores_a_drawing(family):
    root, db = family
    store = CanonicalStore(root)
    store.save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "Test", "root_person_id": "L1", "adapters": ["cz"],
                        "lineages": [LINE, {"slug": "sova", "name": "Sova", "legacy_k": 3, "forms": ["Sova"]},
                                     {"slug": "nikdo", "name": "Nikdo", "legacy_k": 2, "forms": ["Nikdo"]}]})
    save_person(root, "S1", "Sova", 1732)
    save_parent(root, "S1", "L1", role="mother")
    sync_db(root, db)
    stored = dict(rows(db, "SELECT line_slug, data_json FROM branch_drawings"))
    assert set(stored) == {"vole", "sova"}                       # nobody is named Nikdo
    assert [d[0] for d in json.loads(stored["sova"])["wide"]["dots"]] == ["S1"]


def test_the_wide_drawing_names_the_line_and_the_people_the_family_branches_from(family):
    root, db = family
    save_person(root, "A2", year=1768)
    save_parent(root, "A", "A2")
    sync_db(root, db)
    (data,), = rows(db, "SELECT data_json FROM branch_drawings WHERE line_slug = 'vole'")
    drawing = json.loads(data)
    names = {n[0]: n for n in drawing["wide"]["names"]}
    assert {pid: n[5] for pid, n in names.items()} == {"L3": "L3 1700", "L2": "L2 1730", "A": "A 1735"}
    assert "names" not in drawing["narrow"]             # L1 has the large label at the top of the trunk
    dots = {d[0]: d for d in drawing["wide"]["dots"]}
    x, y, w, h = drawing["wide"]["box"]
    for pid, (_, group, nx, ny, anchor, *_rest) in names.items():
        assert group == dots[pid][4] and x <= nx <= x + w and y <= ny <= y + h
        assert {"start": nx > dots[pid][1], "end": nx < dots[pid][1], "middle": True}[anchor]


def test_a_protected_birth_year_is_not_in_a_name_on_the_website(family):
    root, db = family
    save_person(root, "L2", year=1730, privacy="restricted")
    sync_db(root, db)
    (data,), = rows(db, "SELECT data_json FROM branch_drawings WHERE line_slug = 'vole'")
    assert "L2" in [n[5] for n in json.loads(data)["wide"]["names"]]
