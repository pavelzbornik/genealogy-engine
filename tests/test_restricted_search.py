"""A person's own restriction keeps them, and what names them, out of the visitors' search index."""
from __future__ import annotations

import itertools
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import sync_db  # noqa: E402
from engine.core.restricted import Restricted, hidden_ids  # noqa: E402
from engine.core.storage import CanonicalStore, append_jsonl, write_json_atomic  # noqa: E402


class Workspace:
    """Zork is born (r_birth), marries Bea (r_wedding) and works at two companies. r_bea names only Bea."""

    def __init__(self, root: Path, show_on_web: bool):
        self.store = store = CanonicalStore(str(root))
        self.db = str(root / "work" / "engine.sqlite")
        store.save_project({"schema_version": 1, "id": "t", "locale": "en", "root_person_id": "Bea",
                            "living_policy": {"show_on_web": show_on_web, "presumed_dead_after_years": 100}})
        write_json_atomic(store.volumes_path(), {"v": {"title": "Register", "archive": "Archive"}})
        write_json_atomic(store.organizations_path(), {
            "org_z": {"id": "org_z", "name": "Quillworks", "kind": "company"},
            "org_both": {"id": "org_both", "name": "Mossmill", "kind": "company"}})
        write_json_atomic(store.record_shard_path("v"), {
            rid: {"id": rid, "volume_id": "v", "kind": "other", "title": title, "summary": f"Registerword {title}"}
            for rid, title in (("r_birth", "Zork baptism"), ("r_wedding", "Wedding of Zork"), ("r_bea", "Bea alone"))})

        def event(eid, kind, people, record=None, org=None):
            return {eid: {"id": eid, "kind": kind, "status": "accepted", **({"organization_id": org} if org else {}),
                          "date": {"iso": "1850", "year": 1850, "precision": "year"},
                          "participants": [{"person_id": p, "role": r} for p, r in people],
                          "evidence": [{"record_id": record, "confidence": "doc"}] if record else []}}
        write_json_atomic(store.event_shard_path({"volume_id": "v"}), {
            **event("birth_z", "birth", [("Zork", "principal")], "r_birth"),
            **event("wed", "marriage", [("Zork", "groom"), ("Bea", "bride")], "r_wedding"),
            **event("birth_b", "birth", [("Bea", "principal")], "r_bea"),
            **event("home_z", "residence", [("Zork", "principal")], "r_birth"),
            **event("work_z", "occupation", [("Zork", "principal")], org="org_z"),
            **event("work_z2", "occupation", [("Zork", "principal")], org="org_both"),
            **event("work_b", "occupation", [("Bea", "principal")], org="org_both")})
        write_json_atomic(str(Path(store.research_dir()) / "items.json"), {
            "q_z": {"id": "q_z", "title": "x", "public": True, "public_title": "Questionword Zork", "person_ids": ["Zork"]},
            "q_b": {"id": "q_b", "title": "x", "public": True, "public_title": "Questionword Bea", "person_ids": ["Bea"]}})
        log = store.log_month_path("2026-01")
        for lid, people, records in (("l_z", ["Zork"], []), ("l_r", [], ["r_birth"]), ("l_b", ["Bea"], [])):
            append_jsonl(log, {"id": lid, "date": "2026-01-01", "text": f"Logword {lid}", "person_ids": people, "record_ids": records})
        self.save()

    def save(self, **marks):
        for pid in ("Zork", "Bea"):
            write_json_atomic(self.store.person_shard_path(pid), {})
        for pid in ("Zork", "Bea"):
            path = self.store.person_shard_path(pid)
            shard = json.loads(Path(path).read_text(encoding="utf-8"))
            shard[pid] = {"id": pid, "full_name": f"{pid} Quill", "sex": "U", "living_override": False, **marks.get(pid, {})}
            write_json_atomic(path, shard)
        sync_db(str(self.store.root), db_path=self.db)

    def found(self, word):
        with closing(sqlite3.connect(self.db)) as con:
            return sorted(r[0] for r in con.execute("SELECT entity_id FROM visitor_fts WHERE visitor_fts MATCH ?", (word,)))

    def index(self):
        with closing(sqlite3.connect(self.db)) as con:
            return sorted(tuple(map(str, r)) for r in con.execute("SELECT * FROM visitor_fts"))


@pytest.fixture(params=[True, False], ids=["living shown", "living hidden"])
def ws(tmp_path, request):
    return Workspace(tmp_path, request.param)


def test_a_marked_person_and_what_names_them_leave_the_index_and_come_back(ws):
    before = ws.index()
    assert ws.found("quill") == ["Bea", "Zork"] and ws.found("registerword") == ["r_bea", "r_birth", "r_wedding"]
    assert ws.found("logword") == ["l_b", "l_r", "l_z"] and ws.found("questionword") == ["q_b", "q_z"]
    assert ws.found("quillworks") == ["org_z"]
    ws.save(Zork={"privacy": "restricted"})
    assert ws.found("zork") == []
    assert ws.found("quill") == ["Bea"]
    assert ws.found("registerword") == ["r_bea"]
    assert ws.found("logword") == ["l_b"]
    assert ws.found("questionword") == ["q_b"]
    assert ws.found("quillworks") == [] and ws.found("mossmill") == ["org_both"]
    ws.save()
    assert ws.index() == before


def test_the_index_after_a_mark_is_the_one_a_rebuild_makes(ws):
    ws.save(Zork={"privacy": "restricted"})
    marked = ws.index()
    sync_db(str(ws.store.root), db_path=ws.db, force=True)
    assert ws.index() == marked


def test_a_restricted_event_takes_its_record_out_and_leaves_the_person(ws):
    ws.save(Zork={"restricted_events": ["birth"]})
    assert ws.found("quill") == ["Bea", "Zork"]
    assert ws.found("registerword") == ["r_bea", "r_wedding"]


def test_a_log_line_that_only_spells_the_person_out_leaves_too(ws):
    log = ws.store.log_month_path("2026-03")
    for lid, text in (("t_id", "Logword Zork"), ("t_old", "Logword @I9@ checked"), ("t_name", "Logword Zork Quill"), ("t_other", "Logword Zorkville @I99@"), ("t_word", "Logword blossom")):
        append_jsonl(log, {"id": lid, "date": "2026-03-01", "text": text})
    ws.save(Zork={"privacy": "restricted", "legacy_ids": ["@I9@", "blossom"]})
    assert ws.found("logword") == ["l_b", "t_other", "t_word"]


SPELLINGS = json.loads((ROOT / "tests/fixtures/name_spellings.json").read_text(encoding="utf-8"))


def test_every_spelling_of_a_name_takes_the_log_entry_out(ws):
    """The same list as in engine/web/scripts/restricted.test.mjs."""
    for person in SPELLINGS["people"]:
        path = ws.store.person_shard_path(person["id"])
        shard = json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else {}
        write_json_atomic(path, {**shard, person["id"]: {**person, "sex": "U", "living_override": False, "privacy": "restricted"}})
    log = ws.store.log_month_path("2026-05")
    for group in ("hidden", "shown"):
        for i, (_, text) in enumerate(SPELLINGS[group]):
            append_jsonl(log, {"id": f"{group}_{i}", "date": "2026-05-01", "text": text, "matches_complete": True})
            append_jsonl(log, {"id": f"{group}_c{i}", "date": "2026-05-01", "text": "Read", "coverage": [{"collection": text, "pages": "1"}]})
    sync_db(str(ws.store.root), db_path=ws.db)
    with closing(sqlite3.connect(ws.db)) as con:
        con.row_factory = sqlite3.Row
        gone = hidden_ids(con).search_log
    wrong = [f"{group}, {what}, in the {'coverage' if c else 'text'}" for group in ("hidden", "shown")
             for i, (what, _) in enumerate(SPELLINGS[group]) for c in ("", "c") if (f"{group}_{c}{i}" in gone) != (group == "hidden")]
    assert wrong == []


def test_names_are_found_like_one_pattern_of_all_names_would():
    from engine.core.restricted import _Names
    names = ["Zork", "Zork Quill", "@I9@", "a-b", "zork.quill", "Éva Quill", "I7", "²x", "-dash"]
    pattern = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(map(re.escape, names)))
    parts = [*names, " ", "-", ".", "@", "_", "x", "7", "Quill", "é", "e\u0301", "\n", "²"]
    for text in ("".join(p) for size in (1, 2, 3) for p in itertools.product(parts, repeat=size)):
        assert _Names(names).search(text) == bool(pattern.search(text)), repr(text)


def test_the_index_holds_no_notes_with_a_restricted_year(ws):
    ws.save(Zork={"restricted_events": ["marriage"], "notes": "Noteword from 1850"}, Bea={"notes": "Noteword from 1850"})
    assert ws.found("noteword") == ["Bea"] and "Zork" in ws.found("zork")
    ws.save(Zork={"restricted_events": ["marriage"], "notes": "Noteword about bees"})
    assert ws.found("noteword") == ["Zork"]


def test_a_private_record_counts_as_naming_the_person(ws):
    path = ws.store.record_shard_path("v")
    records = json.loads(Path(path).read_text(encoding="utf-8"))
    records["r_birth"]["private"] = True
    write_json_atomic(path, records)
    ws.save(Zork={"privacy": "restricted"})
    assert "l_r" not in ws.found("logword")


@pytest.mark.parametrize("value", [0, "x", {"a": 1}])
def test_an_unreadable_mark_keeps_the_year_out_of_the_branches(value):
    from engine.core.branches import _hidden_events
    assert "birth" in _hidden_events(json.dumps({"restricted_events": value}))
    assert "birth" in _hidden_events('{"restricted_events": broken')
    assert _hidden_events("{}") == _hidden_events('{"restricted_events": []}') == frozenset()


def test_a_new_log_line_about_a_marked_person_stays_out(ws):
    ws.save(Zork={"privacy": "restricted"})
    append_jsonl(ws.store.log_month_path("2026-02"), {"id": "l_new", "date": "2026-02-01", "text": "Logword new", "person_ids": ["Zork"]})
    sync_db(str(ws.store.root), db_path=ws.db)
    assert ws.found("logword") == ["l_b"]


def show_living(ws, value):
    project = ws.store.load_project()
    project["living_policy"]["show_on_web"] = value
    ws.store.save_project(project)
    sync_db(str(ws.store.root), db_path=ws.db)


def test_living_people_and_what_names_them_leave_the_index_with_the_setting(tmp_path):
    ws = Workspace(tmp_path, True)
    ws.save(Zork={"living_override": True})
    before = ws.index()
    assert ws.found("quill") == ["Bea", "Zork"] and ws.found("registerword") == ["r_bea", "r_birth", "r_wedding"]
    show_living(ws, False)
    assert ws.found("zork") == [] and ws.found("quill") == ["Bea"]
    assert ws.found("registerword") == ["r_bea"] and ws.found("logword") == ["l_b"] and ws.found("questionword") == ["q_b"]
    assert ws.found("quillworks") == [] and ws.found("mossmill") == ["org_both"]
    hidden = ws.index()
    sync_db(str(ws.store.root), db_path=ws.db, force=True)
    assert ws.index() == hidden
    show_living(ws, True)
    assert ws.index() == before


def test_a_log_entry_that_names_a_living_person_in_any_field_leaves_the_index(tmp_path):
    ws = Workspace(tmp_path, True)
    log = ws.store.log_month_path("2026-04")
    fields = [{"coverage": [{"collection": "Estate of Zork Quill", "pages": "1-4"}]}, {"coverage": [{"control": {"query": "Zork Quill", "found": True}}]},
              {"coverage": [{"query": "Zork Quill"}]}, {"coverage": [{"gaps": "Zork Quill torn"}]}, {"result": "Found Zork Quill"}, {"scans": "Zork Quill, 3"},
              {"volume_id": "papers"}, {"volume_id": "zork-quill"}, {"id": "zork-quill"}]
    write_json_atomic(ws.store.volumes_path(), {"v": {"title": "Register"}, "papers": {"title": "Papers of Zork Quill"}, "zork-quill": {"title": "Papers"}})
    for i, more in enumerate([*fields, {"coverage": [{"collection": "Zorkville", "pages": "1"}], "result": "Bea Quill"}]):
        append_jsonl(log, {"id": f"n{i}", "date": "2026-04-01", "text": "Fieldword", **more})
    ws.save(Zork={"living_override": True, "slug": "zork-quill"})
    other = f"n{len(fields)}"
    everything = [*(f"n{i}" for i in range(len(fields) - 1)), other, "zork-quill"]  # the last field is the id itself
    assert ws.found("fieldword") == everything
    show_living(ws, False)
    assert ws.found("fieldword") == [other]
    show_living(ws, True)
    assert ws.found("fieldword") == everything


def test_someone_who_starts_to_count_as_living_leaves_the_index(tmp_path):
    ws = Workspace(tmp_path, False)
    assert ws.found("quill") == ["Bea", "Zork"]
    ws.save(Zork={"living_override": True})
    assert ws.found("quill") == ["Bea"]
    ws.save()
    assert ws.found("quill") == ["Bea", "Zork"]


def test_a_lineage_drawing_places_living_people_without_their_year(tmp_path):
    ws = Workspace(tmp_path, True)
    write_json_atomic(ws.store.relationship_shard_path("r"), {"r": {
        "id": "r", "kind": "parent_child", "from_person_id": "Bea", "to_person_id": "Zork", "role": "mother", "status": "accepted"}})
    path = ws.store.event_shard_path({"volume_id": "v"})
    events = json.loads(Path(path).read_text(encoding="utf-8"))
    events["birth_z"]["date"] = {"iso": "1893", "year": 1893, "precision": "year"}
    write_json_atomic(path, events)
    project = ws.store.load_project()
    project["lineages"] = [{"slug": "q", "name": "Quill", "anchor_person_id": "Zork", "forms": ["Quill"]}]
    ws.store.save_project(project)
    ws.save(Zork={"surname": "Quill", "living_override": True}, Bea={"surname": "Quill"})

    def years():
        with closing(sqlite3.connect(ws.db)) as con:
            return dict((pid, (year, estimated)) for pid, year, estimated in con.execute("SELECT person_id, year, estimated FROM derived_branch_members"))
    assert years() == {"Bea": (1850, 0), "Zork": (1893, 0)}
    show_living(ws, False)
    assert years() == {"Bea": (1850, 0), "Zork": (1880, 1)}


def test_only_a_clear_yes_shows_living_people(tmp_path):
    ws = Workspace(tmp_path, True)
    ws.save(Zork={"living_override": True})
    for value in (None, "true", 1, False):
        show_living(ws, value)
        assert ws.found("quill") == ["Bea"], value


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("mark", [
    {"living_override": True}, {"living_override": True, "privacy": "restricted"}, {"living_override": True, "restricted_events": ["birth"]},
    {"privacy": "restricted"}, {"privacy": "Whatever"}, {"restricted_events": ["baptism"]}, {"restricted_events": ["marriage"]},
    {"privacy": "restricted", "restricted_events": ["marriage"]},
    {"restricted_events": []}, {"restricted_events": None}, {"restricted_events": ""}, {"restricted_events": {}}, {"restricted_events": 0}])
def test_the_site_hides_the_same_records_events_and_organisations(ws, mark):
    ws.save(Zork=mark)
    with closing(sqlite3.connect(ws.db)) as con:
        con.row_factory = sqlite3.Row
        ours = hidden_ids(con) or Restricted(*[frozenset()] * len(Restricted._fields))
        every = {t: {r[0] for r in con.execute(f"SELECT id FROM {t}")} for t in ("records", "events", "organizations", "research_items", "search_log")}
    code = """const { withDb } = await import(process.argv[1]); console.log(JSON.stringify(withDb((db) => Object.fromEntries(
      ['records', 'events', 'organizations', 'research_items', 'search_log'].map((t) => [t, db.prepare(`SELECT id FROM ${t}`).all().map((r) => r.id)])), process.argv[2])));"""
    res = subprocess.run(["node", "--input-type=module", "-e", code, (ROOT / "engine/web/src/lib/db.ts").as_uri(), ws.db],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    site = json.loads(res.stdout)
    for table, ids in every.items():
        assert ids - set(site[table]) == set(getattr(ours, table)), table


def test_notes_with_only_the_end_of_a_restricted_range_leave_search(ws):
    path = ws.store.event_shard_path({"volume_id": "v"})
    events = json.loads(Path(path).read_text(encoding="utf-8"))
    events["birth_z"]["date"].update(precision="range", year_end=1856)
    write_json_atomic(path, events)
    ws.save(Zork={"restricted_events": ["birth"], "notes": "Noteword by 1856"})
    assert not ws.found("noteword")
