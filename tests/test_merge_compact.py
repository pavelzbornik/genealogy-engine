"""Old merge records in invented Git histories."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from test_engine_merge import make_workspace
from test_merge_undo import _data, _edit
from test_place_merge import _workspace
from engine.__main__ import main
from engine.core import merge_compact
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
    assert dry["unexplained_entries"] == 1
    assert {r["merge_id"]: r["unexplained_entries"] for r in dry["records"]} == {first.stem: 1, second.stem: 0}
    assert (first.read_bytes(), second.read_bytes()) == old and _data(tmp_path) == after
    result = run(tmp_path, capsys, "--apply")
    assert result["converted"] == 2 and _data(tmp_path) == after
    assert result["unexplained_entries"] == 1
    saved = sum(map(len, old)) - first.stat().st_size - second.stat().st_size
    assert saved == dry["bytes_saved"] == result["bytes_saved"] and saved > 10000
    assert all(r["state"] == "can be undone" and r["converted"] for r in list_merges(tmp_path))
    assert "Other entry" not in first.read_text()
    assert read_json(first)["reason"] == "Duplicate"
    assert run(tmp_path, capsys, "--apply")["converted"] == 0
    undo_merge(str(tmp_path), first.stem)
    undo_merge(str(tmp_path), second.stem)
    start["data/log/1900-01.jsonl"] += after["data/log/1900-01.jsonl"][2:]
    assert _data(tmp_path) == start


@pytest.mark.parametrize("kind", ["rename", "rename into empty shard", "place", "address"])
def test_other_record_kinds(tmp_path, capsys, kind):
    store = _workspace(tmp_path)
    if kind == "address":
        _edit(store.addresses_path(), lambda d: d.update(addr_keep={"id": "addr_keep", "place_id": "pl_hilltown-dup"}))
    start = _data(tmp_path)
    if kind.startswith("rename"):
        shard = Path(store.person_shard_path("P2"))
        if kind == "rename into empty shard":
            write_json_atomic(shard, {})
        commit(tmp_path)
        path = old_merge(tmp_path, rename_person, "P1", "P2")
    elif kind == "place":
        path = old_merge(tmp_path, merge_place, "pl_hilltown", "pl_hilltown-dup")
    else:
        path = old_merge(tmp_path, merge_address, "addr_keep", "addr_dup_4")
    commit(tmp_path)
    assert run(tmp_path, capsys, "--apply")["converted"] == 1
    undo_merge(str(tmp_path), path.stem)
    assert {k: v for k, v in _data(tmp_path).items() if not k.startswith("data/log/")} == start
    if kind.startswith("rename"):
        assert shard.exists() == (kind == "rename into empty shard")


@pytest.mark.parametrize("error", [ValueError, KeyError, OSError, RuntimeError])
def test_replay_refusal_does_not_disclose_data(tmp_path, capsys, monkeypatch, error):
    make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    old_merge(tmp_path, merge_person, "keep", "drop")
    commit(tmp_path)

    def refuse(root, keep, drop, **kwargs):
        raise error(f"Ivo Leaf {keep} {drop} at {root}/invented.json")

    monkeypatch.setattr(merge_compact, "merge_person", refuse)
    report = run(tmp_path, capsys)
    assert report["skipped"] == 1
    assert all(word not in json.dumps(report) for word in ("Ivo", "Leaf", "keep", "drop", "invented.json"))
    assert report["records"][0]["reason"] == "Replay failed"


@pytest.mark.parametrize("extra", [{"person_ids": ["keep"]}, {"text": "Old link to [drop]"}])
def test_skip_unexplained_merge_entry(tmp_path, capsys, extra):
    store = make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    log = store.log_month_path("1900-01")
    append_jsonl(log, {"id": "l1", "person_ids": ["drop"]})
    path = old_merge(tmp_path, merge_person, "keep", "drop")
    append_jsonl(log, {"id": "l2", **extra})
    commit(tmp_path)
    raw = path.read_bytes()
    report = run(tmp_path, capsys, "--apply")
    assert report["skipped"] == 1 and path.read_bytes() == raw
    assert report["records"][0]["unexplained_entries"] == 1
    assert report["unexplained_entries"] == 0


def test_replay_defers_checks_and_undo_explains_missing_exemptions(tmp_path, capsys, monkeypatch):
    make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    path = old_merge(tmp_path, merge_person, "keep", "drop")
    commit(tmp_path)

    def refuse(*args):
        raise ValueError("New finding")

    monkeypatch.setattr("engine.core.write_checks._findings", refuse)
    assert run(tmp_path, capsys, "--apply")["converted"] == 1
    with pytest.raises(ValueError, match="New finding.*converted.*exemptions"):
        undo_merge(str(tmp_path), path.stem, dry_run=True)


def test_deep_record_and_cleanup_error_do_not_stop_conversion(tmp_path, capsys, monkeypatch):
    make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    path = old_merge(tmp_path, merge_person, "keep", "drop")
    path.with_name("000-deep.json").write_bytes(b"[" * 10000 + b"]" * 10000)
    commit(tmp_path)
    rmdir = os.rmdir

    def locked(directory, *args, **kwargs):
        rmdir(directory, *args, **kwargs)
        if Path(directory).name.startswith("engine_check_"):
            raise PermissionError("Temporary directory locked")

    monkeypatch.setattr(os, "rmdir", locked)
    report = run(tmp_path, capsys, "--apply")
    assert report["skipped"] == report["converted"] == 1
    assert read_json(path)["converted"]


def test_check_history_depth_once(tmp_path, capsys, monkeypatch):
    make_workspace(tmp_path, {"keep": "M", "drop": "M", "other": "F", "twin": "F"})
    old_merge(tmp_path, merge_person, "keep", "drop")
    old_merge(tmp_path, merge_person, "other", "twin")
    commit(tmp_path)
    calls = []

    def shallow(root, *args):
        calls.append(args)
        return b"true"

    monkeypatch.setattr(merge_compact, "_git", shallow)
    assert run(tmp_path, capsys)["skipped"] == 2
    assert calls == [("rev-parse", "--is-shallow-repository")]


@pytest.mark.parametrize("problem", ["uncommitted", "edited", "disagrees", "unsafe", "unknown", "bad round trip"])
def test_unproven_record_is_untouched(tmp_path, capsys, monkeypatch, problem):
    store = make_workspace(tmp_path, {"keep": "M", "drop": "M"})
    path = old_merge(tmp_path, merge_person, "keep", "drop")
    if problem == "disagrees":
        _edit(store.person_shard_path("keep"), lambda d: d["keep"].update(notes="Edited in same commit"))
    if problem == "unsafe":
        _edit(path, lambda d: d["before"].update({"../outside.json": {}}))
        _edit(path, lambda d: d["files"].append("../outside.json"))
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
    if problem == "unsafe":
        assert result["records"][0]["reason"] == "Cannot verify the original record"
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
