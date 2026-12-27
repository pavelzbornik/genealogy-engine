"""Old merge records in invented Git histories."""
import json
import subprocess

import pytest

from test_engine_merge import make_workspace
from test_merge_undo import _data, _edit
from test_place_merge import _workspace
from engine.__main__ import main
from engine.core.merge import merge_person, rename_person
from engine.core.merge_undo import list_merges, undo_merge
from engine.core.place_merge import merge_address, merge_place
from engine.core.storage import append_jsonl, read_json, write_json_atomic


def commit(root):
    def git(*args):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    git("init", "-q")
    git("add", "data", "project.json")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Synthetic merge")


def old_merge(root, operation, *args):
    before = _data(root)
    result = operation(str(root), *args, reason="Duplicate")
    path = root / "data/merges" / (result["merge_id"] + ".json")
    record = read_json(path)
    for field in ("version", "changes", "resolved"):
        del record[field]
    if record["kind"] == "person":
        del record["kind"]
    record["before"] = {name: before.get(name, {}) for name in record["files"]}
    write_json_atomic(path, record)
    return path


def run(root, capsys, *args):
    assert main(["--root", str(root), "merge", "compact", *args]) == 0
    return json.loads(capsys.readouterr().out)


def test_dry_run_then_convert_only_proven_entries(tmp_path, capsys):
    store = make_workspace(tmp_path, {"keep": "M", "drop": "M", "other": "F", "twin": "F"})
    log = store.log_month_path("1900-01")
    append_jsonl(log, {"id": "l1", "person_ids": ["drop"]})
    append_jsonl(log, {"id": "l2", "text": "Other entry " * 1000})
    start = _data(tmp_path)
    first = old_merge(tmp_path, merge_person, "keep", "drop")
    second = old_merge(tmp_path, merge_person, "other", "twin")
    append_jsonl(log, {"id": "l3", "text": "In the same commit"})
    commit(tmp_path)
    append_jsonl(log, {"id": "l4", "text": "Later"})
    old = first.read_bytes(), second.read_bytes()
    after = _data(tmp_path)
    dry = run(tmp_path, capsys)
    assert dry["dry_run"] and dry["proven"] == 2 and dry["skipped"] == 0
    assert (first.read_bytes(), second.read_bytes()) == old and _data(tmp_path) == after
    result = run(tmp_path, capsys, "--apply")
    assert result["converted"] == 2 and _data(tmp_path) == after
    saved = sum(map(len, old)) - first.stat().st_size - second.stat().st_size
    assert saved == dry["bytes_saved"] == result["bytes_saved"] and saved > 10000
    assert all(r["state"] == "can be undone" for r in list_merges(tmp_path))
    assert "Other entry" not in first.read_text()
    assert read_json(first)["reason"] == "Duplicate"
    assert run(tmp_path, capsys, "--apply")["converted"] == 0
    undo_merge(str(tmp_path), first.stem)
    undo_merge(str(tmp_path), second.stem)
    start["data/log/1900-01.jsonl"] += after["data/log/1900-01.jsonl"][2:]
    assert _data(tmp_path) == start


@pytest.mark.parametrize("kind", ["rename", "place", "address"])
def test_other_record_kinds(tmp_path, capsys, kind):
    store = _workspace(tmp_path)
    if kind == "address":
        _edit(store.addresses_path(), lambda d: d.update(addr_keep={"id": "addr_keep", "place_id": "pl_hilltown-dup"}))
    start = _data(tmp_path)
    if kind == "rename":
        path = old_merge(tmp_path, rename_person, "P1", "P2")
    elif kind == "place":
        path = old_merge(tmp_path, merge_place, "pl_hilltown", "pl_hilltown-dup")
    else:
        path = old_merge(tmp_path, merge_address, "addr_keep", "addr_dup_4")
    commit(tmp_path)
    assert run(tmp_path, capsys, "--apply")["converted"] == 1
    undo_merge(str(tmp_path), path.stem)
    assert {k: v for k, v in _data(tmp_path).items() if not k.startswith("data/log/")} == start


@pytest.mark.parametrize("problem", ["uncommitted", "edited", "disagrees", "unsafe", "unknown", "bad round trip"])
def test_unproven_record_is_untouched(tmp_path, capsys, monkeypatch, problem):
    store = make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    path = old_merge(tmp_path, merge_person, "keep", "drop")
    if problem == "disagrees":
        _edit(store.person_shard_path("keep"), lambda d: d["keep"].update(notes="Edited in same commit"))
    if problem == "unsafe":
        _edit(path, lambda d: d["before"].update({"../outside.json": {}}))
    if problem == "unknown":
        _edit(path, lambda d: d.update(kind="unknown"))
    if problem == "bad round trip":
        monkeypatch.setattr("engine.core.merge_records.revert_changes", lambda *_: ({}, []))
    if problem != "uncommitted":
        commit(tmp_path)
    if problem == "edited":
        _edit(path, lambda d: d.update(reason="Uncommitted change"))
    raw = path.read_bytes()
    result = run(tmp_path, capsys, "--apply")
    assert result["skipped"] == 1 and result["records"][0]["reason"]
    assert path.read_bytes() == raw


def test_a_removed_row_must_be_missing_from_the_commit(tmp_path, capsys):
    store = make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    links = [{"person_id": pid, "record_id": "r"} for pid in ("keep", "drop")]
    write_json_atomic(store.legacy_record_links_path(), links)
    path = old_merge(tmp_path, merge_person, "keep", "drop")
    write_json_atomic(store.legacy_record_links_path(), links)
    commit(tmp_path)
    raw = path.read_bytes()
    assert run(tmp_path, capsys, "--apply")["skipped"] == 1
    assert path.read_bytes() == raw
