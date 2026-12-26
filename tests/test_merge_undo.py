"""Merge records hold only the changed entries, and `merge undo` puts exactly those back."""
from __future__ import annotations

import copy
import json
import os
import random
from pathlib import Path

import pytest

from test_engine_merge import make_workspace
from test_place_merge import _snapshot, _workspace
from engine.__main__ import main
from engine.core.merge import merge_person, rename_person
from engine.core.merge_records import entry_changes, revert_changes
from engine.core.merge_undo import list_merges, undo_merge
from engine.core.place_merge import merge_address, merge_place
from engine.core.storage import CanonicalStore, append_jsonl, read_json, read_jsonl, write_json_atomic


def _data(root):
    """Every canonical data file by content; the merge records and empty files don't count."""
    out = {}
    for path in Path(root, "data").rglob("*.json*"):
        rel = path.relative_to(root).as_posix()
        value = read_jsonl(str(path)) if path.suffix == ".jsonl" else read_json(str(path))
        if value and not rel.startswith("data/merges/"):
            out[rel] = value
    out["project.json"] = read_json(os.path.join(str(root), "project.json"))
    return out


def _records(root):
    return sorted(Path(root, "data", "merges").glob("*.json"))


def _edit(path, change):
    data = read_json(path, {})
    change(data)
    write_json_atomic(path, data)


def _people(root):
    """keep and drop are both recorded as the child's father, so the merge drops one of the two links."""
    store = make_workspace(root, {"keep": "M", "drop": "M", "child": "U", "other": "F"}, [
        ("parent_child", "keep", "child", "father"), ("parent_child", "drop", "child", "father"),
        ("couple", "drop", "other", "")])
    _edit(store.person_shard_path("drop"), lambda d: d["drop"].update(full_name="Jan Test", slug="jan-test"))
    event = {"id": "e1", "kind": "birth", "participants": [{"person_id": "drop", "role": "principal"}]}
    write_json_atomic(store.event_shard_path(event), {"e1": event, "e2": {"id": "e2", "kind": "death"}})
    write_json_atomic(store.legacy_record_links_path(), [
        {"person_id": "drop", "record_id": "r1"}, {"person_id": "child", "record_id": "r1"},
        {"person_id": "keep", "record_id": "r1"}, {"person_id": "drop", "record_id": "r2"}])
    write_json_atomic(os.path.join(store.research_dir(), "items.json"), {"i": {"id": "i", "person_ids": ["drop"]}})
    log = store.log_month_path("1900-01")
    append_jsonl(log, {"id": "log_1", "date": "1900-01-01", "text": "One", "person_ids": ["drop"]})
    append_jsonl(log, {"id": "log_2", "date": "1900-01-02", "text": "Two", "person_ids": ["child"]})
    return store


def _merge(root, **kwargs):
    return merge_person(str(root), "keep", "drop", "Same man", **kwargs)


def test_undo_gives_back_the_start_and_keeps_unrelated_changes(tmp_path):
    store = _people(tmp_path)
    start = _data(tmp_path)
    merge_id = _merge(tmp_path)["merge_id"]
    assert sum(len(v) for k, v in _data(tmp_path).items() if "/relationships/" in k) == 2
    shard, log = store.event_shard_path({"id": "e1"}), store.log_month_path("1900-01")
    _edit(shard, lambda d: d["e2"].update(detail="Later"))
    append_jsonl(log, {"id": "log_3", "date": "1900-01-03", "text": "Three", "person_ids": ["keep"]})
    _edit(store.legacy_record_links_path(), lambda d: d.append({"person_id": "other", "record_id": "r3"}))

    before = _snapshot(tmp_path)
    plan = undo_merge(str(tmp_path), merge_id, dry_run=True)
    assert plan["dry_run"] and _snapshot(tmp_path) == before
    result = undo_merge(str(tmp_path), merge_id, "Two men after all")
    assert "sync" in result and result["files"] == plan["files"]

    expected = copy.deepcopy(start)
    expected[os.path.relpath(shard, tmp_path).replace("\\", "/")]["e2"]["detail"] = "Later"
    expected["data/log/1900-01.jsonl"].append(
        {"id": "log_3", "date": "1900-01-03", "text": "Three", "person_ids": ["keep"]})
    expected["data/legacy_record_links.json"].append({"person_id": "other", "record_id": "r3"})
    assert _data(tmp_path) == expected
    record = read_json(str(_records(tmp_path)[0]))
    assert record["undone"]["reason"] == "Two men after all" and record["undone"]["timestamp"]


@pytest.mark.parametrize("old_id,new_id", [("drop", "renamed"), ("drop", "drop2")])
def test_undo_a_rename(tmp_path, old_id, new_id):
    store = _people(tmp_path)
    start = _data(tmp_path)
    files = {p for p in (tmp_path / "data" / "persons").iterdir()}
    merge_id = rename_person(str(tmp_path), old_id, new_id)["merge_id"]
    _edit(store.person_shard_path("child"), lambda d: d["child"].update(notes="Later"))
    undo_merge(str(tmp_path), merge_id)
    start[f"data/persons/{os.path.basename(store.person_shard_path('child'))}"]["child"]["notes"] = "Later"
    assert _data(tmp_path) == start
    assert {p for p in (tmp_path / "data" / "persons").iterdir()} == files


def test_undo_of_a_rename_stops_when_something_new_uses_the_new_id(tmp_path):
    store = _people(tmp_path)
    merge_id = rename_person(str(tmp_path), "drop", "renamed")["merge_id"]
    append_jsonl(store.log_month_path("1900-02"), {"id": "log_9", "date": "1900-02-01", "person_ids": ["renamed"]})
    before = _snapshot(tmp_path)
    with pytest.raises(ValueError, match="renamed.*data/log/1900-02.jsonl"):
        undo_merge(str(tmp_path), merge_id)
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("kind", ["place", "address"])
def test_undo_a_place_or_address(tmp_path, kind):
    store = _workspace(tmp_path)
    _edit(store.addresses_path(), lambda d: d.update(
        addr_keep={"id": "addr_keep", "place_id": "pl_hilltown-dup", "label": "Mill house"}))
    if kind == "address":
        _edit(store.addresses_path(), lambda d: d["addr_dup_4"].pop("label"))
    append_jsonl(store.log_month_path("1900-01"), {"id": "log_1", "date": "1900-01-01", "text": "One",
                                                   "place_id": "pl_hilltown-dup"})
    start = _data(tmp_path)
    if kind == "place":
        merge_id = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup")["merge_id"]
    else:
        merge_id = merge_address(store.root, "addr_keep", "addr_dup_4")["merge_id"]
    _edit(store.places_path(), lambda d: d["pl_county"].update(notes="Later"))
    undo_merge(store.root, merge_id, "Two after all")
    start["data/places.json"]["pl_county"]["notes"] = "Later"
    after = _data(tmp_path)
    month = max(k for k in after if k.startswith("data/log/"))
    log = after.pop(month)
    assert after == start
    assert [row["kind"] for row in log] == ["merge", "merge"] and log[1]["text"].startswith(f"Undid the merge of {kind}")
    assert "Two after all" not in log[1]["text"]   # merge log lines are public


@pytest.mark.parametrize("where", ["person", "event", "log", "link", "restored"])
def test_an_entry_changed_after_the_merge_stops_the_undo(tmp_path, where):
    store = _people(tmp_path)
    merge_id = _merge(tmp_path)["merge_id"]
    log = store.log_month_path("1900-01")
    if where == "person":
        _edit(store.person_shard_path("keep"), lambda d: d["keep"].update(notes="Later"))
    elif where == "event":
        _edit(store.event_shard_path({"id": "e1"}), lambda d: d["e1"].update(detail="Later"))
    elif where == "log":
        rows = read_jsonl(log)
        rows[0]["text"] = "Later"
        Path(log).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    elif where == "link":
        _edit(store.legacy_record_links_path(), lambda d: [r.update(note="Later") for r in d])
    else:
        _edit(store.person_shard_path("drop"), lambda d: d.update(drop={"id": "drop", "sex": "F"}))
    named = {"person": "keep", "event": "e1", "log": "log_1", "link": "legacy_record_links", "restored": "drop"}[where]
    before = _snapshot(tmp_path)
    for dry_run in (True, False):
        with pytest.raises(ValueError, match="changed after the merge.*" + named):
            undo_merge(str(tmp_path), merge_id, dry_run=dry_run)
    assert _snapshot(tmp_path) == before


def test_undo_stops_when_it_would_point_at_a_person_renamed_since(tmp_path):
    store = _people(tmp_path)
    for rid in ("r0", "r1"):   # complete links, so the merge leaves the kept one as it is
        _edit(store.relationship_shard_path(rid), lambda d: d[rid].update(evidence=[]))
    write_json_atomic(store.legacy_record_links_path(), [])
    merge_id = _merge(tmp_path)["merge_id"]
    rename_person(str(tmp_path), "child", "child2")
    before = _snapshot(tmp_path)
    with pytest.raises(ValueError, match="child"):
        undo_merge(str(tmp_path), merge_id)
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("last", [False, True])
def test_undo_stops_when_it_would_point_at_a_record_removed_since(tmp_path, last):
    store = _people(tmp_path)
    write_json_atomic(store.record_shard_path("v1"), {"r1": {"id": "r1"}, "r2": {"id": "r2"}})
    write_json_atomic(store.legacy_record_links_path(), [
        {"person_id": "keep", "record_id": "r1"}, {"person_id": "drop", "record_id": "r1"}])
    merge_id = _merge(tmp_path)["merge_id"]
    if last:   # removing the last record and its volume removes the file too
        os.unlink(store.record_shard_path("v1"))
    else:
        _edit(store.record_shard_path("v1"), lambda d: d.pop("r1"))
    write_json_atomic(store.legacy_record_links_path(), [])
    before = _snapshot(tmp_path)
    with pytest.raises(ValueError, match="missing record r1"):
        undo_merge(str(tmp_path), merge_id)
    assert _snapshot(tmp_path) == before


def test_an_edited_row_is_not_mistaken_for_an_equal_one(tmp_path):
    """After the merge both rows are equal. One is edited, so nothing says which of the two is left."""
    old = [{"id": "x", "p": "drop"}, {"id": "x", "p": "keep"}]
    new = [{"id": "x", "p": "keep"}, {"id": "x", "p": "keep"}]
    change = entry_changes(old, new)
    assert revert_changes(new, change) == (old, [])
    current = [{"id": "x", "p": "keep", "note": "Later"}, new[1]]
    assert revert_changes(current, change)[1]


def test_undo_stops_when_a_new_event_would_disagree_with_its_address(tmp_path):
    store = _workspace(tmp_path)
    merge_id = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup")["merge_id"]
    event = {"id": "ev_new", "kind": "residence", "place_id": "pl_hilltown", "address_id": "addr_dup_4",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    _edit(store.event_shard_path(event), lambda d: d.update(ev_new=event))
    before = _snapshot(tmp_path)
    with pytest.raises(ValueError, match="ev_new"):
        undo_merge(store.root, merge_id)
    assert _snapshot(tmp_path) == before


def test_undo_runs_the_consistency_rules(tmp_path, monkeypatch):
    import engine.core.merge_undo as module
    _people(tmp_path)
    merge_id = _merge(tmp_path)["merge_id"]
    before = _snapshot(tmp_path)

    def refuse(*args, **kwargs):
        raise ValueError("New hard violations: test")
    monkeypatch.setattr(module, "check_changes", refuse)
    with pytest.raises(ValueError, match="New hard violations"):
        undo_merge(str(tmp_path), merge_id)
    assert _snapshot(tmp_path) == before


def test_second_undo_and_old_records_are_refused(tmp_path):
    _people(tmp_path)
    merge_id = _merge(tmp_path)["merge_id"]
    undo_merge(str(tmp_path), merge_id)
    old = tmp_path / "data" / "merges" / "0ld.json"
    write_json_atomic(str(old), {"keep_id": "keep", "drop_id": "drop", "reason": "", "files": [], "before": {}})
    write_json_atomic(str(old.with_name("future.json")), {"version": 99, "changes": {}})
    before = _snapshot(tmp_path)
    for name, message in ((merge_id, "already undone"), ("0ld", "older engine"), ("future", "version 99"),
                          ("missing", "Unknown merge"), ("../project", "Unknown merge")):
        with pytest.raises(ValueError, match=message):
            undo_merge(str(tmp_path), name)
    assert _snapshot(tmp_path) == before
    states = {row["merge_id"]: row["state"] for row in list_merges(str(tmp_path))}
    assert states == {merge_id: "undone", "0ld": "old format", "future": "unknown format"}
    _merge(tmp_path)   # the same two people can be merged again
    assert [row["state"] for row in list_merges(str(tmp_path), "drop")].count("can be undone") == 1


@pytest.mark.parametrize("fail_at", [1, 2, 4])
def test_undo_restores_every_file_when_a_write_fails(tmp_path, monkeypatch, fail_at):
    _people(tmp_path)
    merge_id = _merge(tmp_path)["merge_id"]
    before = _snapshot(tmp_path)
    replace, writes = os.replace, []

    def fail(source, destination):
        if str(destination).startswith(str(tmp_path / "data")):
            writes.append(destination)
            if len(writes) == fail_at:
                raise PermissionError("file locked")
        replace(source, destination)
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PermissionError):
        undo_merge(str(tmp_path), merge_id)
    assert _snapshot(tmp_path) == before


def test_undo_rolls_back_when_the_record_cannot_be_marked(tmp_path, monkeypatch):
    _people(tmp_path)
    merge_id = rename_person(str(tmp_path), "drop", "renamed")["merge_id"]
    before = _snapshot(tmp_path)
    replace = os.replace

    def fail(source, destination):
        if "merges" in str(destination):
            raise PermissionError("file locked")
        replace(source, destination)
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PermissionError):
        undo_merge(str(tmp_path), merge_id)
    assert _snapshot(tmp_path) == before


def test_the_record_stays_small_with_a_large_log(tmp_path):
    store = _people(tmp_path)
    log = store.log_month_path("1900-01")
    with open(log, "a", encoding="utf-8") as stream:
        for n in range(5000):
            stream.write(json.dumps({"id": f"log_x{n}", "date": "1900-01-04", "text": "Read a page. " * 20}) + "\n")
    merge_id = _merge(tmp_path)["merge_id"]
    record = _records(tmp_path)[0]
    assert os.path.getsize(log) > 1_000_000 and record.stat().st_size < 10_000
    data = read_json(str(record))
    assert data["version"] == 2 and "before" not in data and record.stem == merge_id
    assert [e["id"] for e in data["changes"]["data/log/1900-01.jsonl"]["entries"]] == ["log_1"]


def test_changes_revert_exactly_for_any_list(tmp_path):
    """Rows without ids, equal rows and dropped rows: the old list comes back in its old order."""
    rng = random.Random(7)
    for _ in range(3000):
        old = [{"p": rng.choice("abcd"), "n": rng.randint(0, 1)} for _ in range(rng.randint(0, 8))]
        new = [dict(row, p="a") if row["p"] == "b" else row for row in old]
        if rng.random() < .5:
            new = [row for i, row in enumerate(new) if row not in new[:i]]
        change = entry_changes(old, new)
        tail = [{"p": "z", "n": 9}]
        reverted, conflicts = revert_changes(new + tail, json.loads(json.dumps(change)))
        assert not conflicts and reverted == old + tail


def test_command_line(tmp_path, capsys):
    store = _people(tmp_path)
    start = _data(tmp_path)

    def run(*args, code=0):
        assert main(["--root", store.root, *args]) == code
        out = capsys.readouterr()
        return out.err if code else json.loads(out.out)
    merge_id = run("person", "merge", "keep", "drop")["merge_id"]
    assert [row["merge_id"] for row in run("merge", "list", "drop")] == [merge_id]
    assert run("merge", "list", "child") == []
    assert run("merge", "undo", merge_id, "--dry-run")["dry_run"] is True
    assert run("merge", "undo", merge_id, "--reason", "Two men")["merge_id"] == merge_id
    assert _data(tmp_path) == start
    assert "already undone" in run("merge", "undo", merge_id, code=2)


def test_merge_records_reach_neither_the_database_nor_the_rehearsal(tmp_path):
    from engine.core.batch import _scratch_copy
    from engine.core.db import default_db_path
    store = _people(tmp_path / "project")
    _merge(store.root)
    db = default_db_path(store.root)
    record = _records(store.root)[0]
    assert not any("merges" in rel for rel, _, _ in store.iter_canonical_files())
    assert record.stem.encode() not in Path(db).read_bytes()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    _scratch_copy(store.root, db, str(scratch))
    assert (scratch / "data" / "persons").is_dir() and not (scratch / "data" / "merges").exists()
    assert CanonicalStore(str(scratch)).load_project() == store.load_project()


def test_undo_a_merge_of_two_different_names(tmp_path):
    store = _people(tmp_path)
    _edit(store.person_shard_path("keep"), lambda d: d["keep"].update(given_name="Jan", surname="Moss"))
    start = _data(tmp_path)
    merge_id = _merge(tmp_path)["merge_id"]
    kept = read_json(store.person_shard_path("keep"))["keep"]
    assert "full_name" not in kept and kept["name_variants"] == [{"name": "Jan Test"}]
    undo_merge(str(tmp_path), merge_id)
    assert _data(tmp_path) == start
