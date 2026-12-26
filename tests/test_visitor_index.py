"""A sync writes only the changed rows of the visitors' search index, and the index is the same as after a rebuild."""
from __future__ import annotations

import json
import random
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import connect_db, sync_db
from engine.core.edits import remove_record
from engine.core.merge import merge_person, rename_person
from engine.core.merge_undo import undo_merge
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

COLUMNS = "entity_type, entity_id, title, body, original, title_terms"


def _date(year):
    return {"iso": str(year), "year": year, "month": None, "day": None, "precision": "year",
            "orig_calendar": "gregorian", "orig_text": str(year)}


def _workspace(root, records=12):
    store = CanonicalStore(str(root))
    store.save_project({"schema_version": 1, "id": "test", "locale": "en",
                        "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100}})
    write_json_atomic(store.volumes_path(), {"vol": {"archive": "Archive", "title": "Hilltown"}})
    write_json_atomic(store.organizations_path(), {
        "org_club": {"id": "org_club", "name": "Hill club", "kind": "association", "sensitive_category": "party"},
        "org_mill": {"id": "org_mill", "name": "Mill", "kind": "company"}})
    people, events, rows = {}, {}, {}
    for n in range(records):
        pid, rid = f"P{n}", f"rec_{n}"
        people.setdefault(store.person_shard_path(pid), {})[pid] = {"id": pid, "full_name": f"Ada Moss {n}", "sex": "F"}
        rows[rid] = {"id": rid, "volume_id": "vol", "kind": "other", "title": f"Entry {n}", "summary": f"Říční word{n}.",
                     "date": _date(1950), "transcription": {"orig": f"Text {n}"},
                     **({"extra": {"election_party": {"list_name": f"List {n}", "party": f"Party {n}"}}} if n % 3 == 0 else {})}
        events[f"b{n}"] = {"id": f"b{n}", "kind": "birth", "date": _date(1850 if n % 2 else 1990), "status": "accepted",
                           "participants": [{"person_id": pid, "role": "principal"}], "evidence": []}
        events[f"e{n}"] = {"id": f"e{n}", "kind": "other", "date": _date(1950), "status": "accepted",
                           "organization_id": "org_club" if n % 3 == 0 else "org_mill",
                           "participants": [{"person_id": pid, "role": "principal"}],
                           "evidence": [{"record_id": rid, "confidence": "doc"}]}
    for path, items in people.items():
        write_json_atomic(path, items)
    write_json_atomic(store.record_shard_path("vol"), rows)
    write_json_atomic(store.event_shard_path({"volume_id": "vol"}), events)
    news = Path(store.data_dir) / "news.md"
    news.write_text("# News\n\n- [Entry 0](/record/rec_0/)\n- [Entry 1](/record/rec_1/)\n", encoding="utf-8")
    return store


def _index(path):
    con = sqlite3.connect(path)
    try:
        return sorted(con.execute(f"SELECT {COLUMNS} FROM visitor_fts").fetchall(), key=repr)
    finally:
        con.close()


def _rowids(path):
    con = sqlite3.connect(path)
    try:
        return {(kind, key): rowid for rowid, kind, key in
                con.execute("SELECT rowid, entity_type, entity_id FROM visitor_fts")}
    finally:
        con.close()


def _edit(path, change):
    data = read_json(path, {})
    change(data)
    write_json_atomic(path, data)


def test_one_changed_record_rewrites_one_row(tmp_path):
    store = _workspace(tmp_path)
    path = str(tmp_path / "live.sqlite")
    sync_db(store.root, db_path=path)
    before = _rowids(path)
    assert ("record", "rec_5") in before and ("story", "data/news.md") in before
    _edit(store.record_shard_path("vol"), lambda d: d["rec_5"].update(summary="Quite new"))
    sync_db(store.root, db_path=path)
    after = _rowids(path)
    assert before.keys() == after.keys()
    assert [key for key in before if before[key] != after[key]] == [("record", "rec_5")]
    con = sqlite3.connect(path)
    assert con.execute("SELECT entity_id FROM visitor_fts WHERE visitor_fts MATCH 'quite'").fetchall() == [("rec_5",)]
    assert con.execute("SELECT entity_id FROM visitor_fts WHERE visitor_fts MATCH 'word5'").fetchall() == []
    con.close()


def test_the_index_equals_a_rebuild_after_any_change(tmp_path):
    store = _workspace(tmp_path)
    path, fresh = str(tmp_path / "live.sqlite"), str(tmp_path / "fresh.sqlite")
    sync_db(store.root, db_path=path)
    records, events = store.record_shard_path("vol"), store.event_shard_path({"volume_id": "vol"})
    rng = random.Random(7)
    policy = {"show_on_web": True, "presumed_dead_after_years": 100}

    def project(**changes):
        policy.update(changes)
        store.save_project(dict(store.load_project(), living_policy=dict(policy)))

    def person(change):
        pid = f"P{rng.randrange(12)}"
        _edit(store.person_shard_path(pid), lambda d: d[pid].update(change))

    steps = [
        lambda n: _edit(records, lambda d: d[f"rec_{n % 12}"].update(summary=f"Changed {n}")),
        lambda n: _edit(records, lambda d: d[f"rec_{n % 12}"].update(private=bool(n % 2))),
        lambda n: _edit(records, lambda d: d.update({f"new_{n}": dict(d["rec_1"], id=f"new_{n}")})),
        lambda n: _edit(records, lambda d: d.pop(next((k for k in d if k.startswith("new_")), ""), None)),
        lambda n: _edit(events, lambda d: d[f"b{n % 12}"].update(date=_date(1850 if n % 2 else 1990))),
        lambda n: _edit(events, lambda d: d[f"e{n % 12}"].update(status="superseded" if n % 2 else "accepted")),
        lambda n: person({"living_override": bool(n % 2)}),
        lambda n: person({"privacy": "restricted" if n % 2 else "default"}),
        lambda n: project(show_on_web=bool(n % 2)),
        lambda n: project(sensitive_organizations={"party": "show" if n % 2 else "hide"}),
        lambda n: _edit(store.organizations_path(), lambda d: d["org_mill"].update(name=f"Mill {n}")),
    ]
    for n in range(45):
        rng.choice(steps)(n)
        sync_db(store.root, db_path=path)
        sync_db(store.root, db_path=fresh, force=True)
        assert _index(path) == _index(fresh), n
    con = connect_db(path, read_only=True)
    assert con.execute("SELECT count(*) FROM sqlite_temp_master").fetchone()[0] == 0
    con.close()


def _hidden_with_a_living_member(store):
    """rec_0 stands for a party membership of P0 alone, so it is shown only once P0 counts as dead."""
    policy = {"show_on_web": True, "presumed_dead_after_years": 100, "sensitive_organizations": {"party": "hide"}}
    store.save_project(dict(store.load_project(), living_policy=policy))
    _edit(store.record_shard_path("vol"), lambda d: d["rec_0"].pop("extra"))


def _shown(path, key="rec_0"):
    return any(row[1] == key for row in _index(path))


def _check(store, path):
    sync_db(store.root, db_path=path)
    fresh = path + ".fresh"
    sync_db(store.root, db_path=fresh, force=True)
    assert _index(path) == _index(fresh)
    return _shown(path)


def test_rows_follow_causes_outside_the_changed_file(tmp_path):
    store = _workspace(tmp_path)
    path = str(tmp_path / "live.sqlite")
    _hidden_with_a_living_member(store)
    events = store.event_shard_path({"volume_id": "vol"})
    # P0 has no dates at all: the family decides.
    _edit(events, lambda d: (d.pop("b0"), d["e0"].pop("date")))
    assert _check(store, path)
    link = {"id": "r1", "kind": "parent_child", "from_person_id": "P2", "to_person_id": "P0", "role": "mother",
            "status": "accepted", "evidence": []}
    links = store.relationship_shard_path("r1")
    write_json_atomic(links, {"r1": link})   # the mother was born in 1990
    assert not _check(store, path)
    _edit(events, lambda d: d["b2"].update(date=_date(1700)))   # only the mother's birth changes
    assert _check(store, path)
    _edit(events, lambda d: d["b2"].update(date=_date(1990)))
    assert not _check(store, path)
    project = store.load_project()   # a shorter period moves the cutoff, as the calendar does
    store.save_project(dict(project, living_policy=dict(project["living_policy"], presumed_dead_after_years=1)))
    assert _check(store, path)
    store.save_project(project)
    assert not _check(store, path)


def test_rows_follow_a_private_volume_merges_and_removals(tmp_path):
    store = _workspace(tmp_path)
    path = str(tmp_path / "live.sqlite")
    _check(store, path)
    assert _shown(path, "rec_1")
    _edit(store.volumes_path(), lambda d: d["vol"].update(private=True))
    _check(store, path)
    assert not _shown(path, "rec_1")
    _edit(store.volumes_path(), lambda d: d["vol"].pop("private"))
    _check(store, path)
    assert _shown(path, "rec_1")
    merged = merge_person(store.root, "P1", "P3", "Same", db_path=path, allow_soft=True)
    _check(store, path)
    assert not _shown(path, "P3")
    undo_merge(store.root, merged["merge_id"], db_path=path, allow_soft=True)
    _check(store, path)
    assert _shown(path, "P3")
    rename_person(store.root, "P5", "Moss-5", db_path=path)
    _check(store, path)
    assert _shown(path, "Moss-5") and not _shown(path, "P5")
    remove_record(store.root, "rec_7", cascade=True, keep_media=True, db_path=path)
    _check(store, path)
    assert not _shown(path, "rec_7")


def test_a_damaged_index_and_one_of_another_engine_are_put_right(tmp_path):
    store = _workspace(tmp_path)
    path = str(tmp_path / "live.sqlite")
    sync_db(store.root, db_path=path)
    con = sqlite3.connect(path)
    with con:
        con.execute("INSERT INTO visitor_fts VALUES ('record', 'gone', 'Gone', 'secret', NULL, 'gone')")
        con.execute("INSERT INTO visitor_fts SELECT * FROM visitor_fts WHERE entity_id = 'rec_4'")
        con.execute("DELETE FROM visitor_fts WHERE entity_id = 'rec_2'")
    con.close()
    _edit(store.record_shard_path("vol"), lambda d: d["rec_5"].update(summary="New"))
    _check(store, path)
    assert not _shown(path, "gone") and _shown(path, "rec_2")
    con = sqlite3.connect(path)
    with con:
        con.execute("UPDATE _meta SET value = '1.0.0' WHERE key = 'schema_version'")
        con.execute("INSERT INTO visitor_fts VALUES ('record', 'gone', 'Gone', 'secret', NULL, 'gone')")
    con.close()
    _check(store, path)   # no file changed
    assert not _shown(path, "gone")


def test_a_failure_leaves_the_old_index(tmp_path, monkeypatch):
    from engine.core import db
    import pytest

    store = _workspace(tmp_path)
    path = str(tmp_path / "live.sqlite")
    sync_db(store.root, db_path=path)
    before = _index(path)
    _edit(store.record_shard_path("vol"), lambda d: d["rec_5"].update(summary="Quite new"))
    monkeypatch.setattr(db, "_build_visitor_search", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        sync_db(store.root, db_path=path)
    assert _index(path) == before
    monkeypatch.undo()
    sync_db(store.root, db_path=path)
    assert any("quite new" in json.dumps(row).lower() for row in _index(path))
