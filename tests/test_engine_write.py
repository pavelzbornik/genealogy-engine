"""Write operations against isolated canonical workspaces."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import engine.__main__ as cli
from engine.core import edits
from engine.core.calendars import parse_date
from engine.core.storage import CanonicalStore, append_jsonl, read_json, read_jsonl, workspace_lock, write_json_atomic

CLI = os.path.join(ROOT, "cli.py")


def _store(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test"})
    return store


def _run_cli(store, *args):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", CLI, "--root", store.root, *args],
                          capture_output=True, text=True, encoding="utf-8")


def test_registry_upsert_and_box_validation(tmp_path):
    store = _store(tmp_path)
    edits.upsert_registry(store.root, "volumes", "v1", {"title": "Book"})
    edits.upsert_registry(store.root, "volumes", "v1", {"archive": "Archive"})
    # Upserts merge fields, and registry entries carry their own ID.
    assert read_json(store.volumes_path())["v1"] == {"id": "v1", "title": "Book", "archive": "Archive"}
    edits.upsert_registry(store.root, "documents", "d1", {"caption": "Photo"})
    assert read_json(store.documents_path())["d1"]["id"] == "d1"
    write_json_atomic(store.record_shard_path("v1"), {"r1": {"id": "r1", "volume_id": "v1"}})
    edits.set_boxes(store.root, "r1", [[0.1, 0.2, 0.8, 0.9]], "note")
    assert read_json(store.record_shard_path("v1"))["r1"]["boxes"] == [[0.1, 0.2, 0.8, 0.9]]
    with pytest.raises(ValueError):
        edits.set_boxes(store.root, "r1", [[0, 0, 2, 1]])


def test_concurrent_registry_writers_and_cli(tmp_path):
    store = _store(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda key: edits.upsert_registry(store.root, "places", key, {"name": key}), ["a", "b"]))
    assert set(read_json(store.places_path())) == {"a", "b"}
    payload = tmp_path / "entry.json"
    payload.write_text(json.dumps({"title": "Book"}), encoding="utf-8")
    result = _run_cli(store, "registry", "upsert", "volumes", "v1", str(payload))
    assert result.returncode == 0, result.stderr
    assert read_json(store.volumes_path())["v1"]["title"] == "Book"


def test_person_fs_id_and_record_link(tmp_path):
    store = _store(tmp_path)
    write_json_atomic(store.person_shard_path("P1"), {"P1": {"id": "P1", "external_ids": {}}})
    write_json_atomic(store.record_shard_path("v1"), {"r1": {"id": "r1", "volume_id": "v1"}})
    edits.set_fs_id(store.root, "P1", "ABCD-123")
    assert read_json(store.person_shard_path("P1"))["P1"]["external_ids"]["familysearch"] == "ABCD-123"
    edits.link_person_record(store.root, "P1", "r1")
    edits.link_person_record(store.root, "P1", "r1")
    assert len(read_json(store.legacy_record_links_path())) == 1
    edits.set_fs_id(store.root, "P1", None)
    assert "familysearch" not in read_json(store.person_shard_path("P1"))["P1"]["external_ids"]
    with pytest.raises(ValueError):
        edits.link_person_record(store.root, "P1", "missing")
    result = _run_cli(store, "person", "fs-id", "P1", "ABCD-123")
    assert result.returncode == 0, result.stderr
    # 4-char FamilySearch suffixes (e.g. X3HG-XSLD) are accepted consistently by edits and fs_bridge.
    edits.set_fs_id(store.root, "P1", None)
    write_json_atomic(store.event_shard_path({"id": "e_p1_b", "kind": "birth"}), {
        "e_p1_b": {"id": "e_p1_b", "kind": "birth", "date": parse_date("1850-01-01"),
                   "participants": [{"person_id": "P1", "role": "principal"}]}
    })
    from engine.core.fs_bridge import write_mappings_to_engine
    write_mappings_to_engine(store.root, [{"local": "P1", "fs": "X3HG-XSLD"}])
    assert read_json(store.person_shard_path("P1"))["P1"]["external_ids"]["familysearch"] == "X3HG-XSLD"


def test_correct_person_event_date_and_place(tmp_path):
    store = _store(tmp_path)
    write_json_atomic(store.person_shard_path("P1"), {"P1": {"id": "P1"}})
    write_json_atomic(store.places_path(), {"p1": {"name": "Horní Lhota"}})
    event = {"id": "e1", "kind": "birth", "participants": [{"person_id": "P1", "role": "principal"}]}
    path = store.event_shard_path(event)
    write_json_atomic(path, {"e1": event})
    edits.correct_person_event(store.root, "P1", "e1", {"date": "ABT 1850", "place_id": "p1"})
    updated = read_json(path)["e1"]
    assert updated["date"]["precision"] == "approx"
    assert updated["place_id"] == "p1"
    with pytest.raises(ValueError):
        edits.correct_person_event(store.root, "P1", "e1", {"place_id": "missing"})


def test_correct_person_event_clears_a_date_with_null(tmp_path):
    store = _store(tmp_path)
    write_json_atomic(store.person_shard_path("P1"), {"P1": {"id": "P1"}})
    event = {"id": "e1", "kind": "residence", "date": parse_date("1801"),
             "participants": [{"person_id": "P1", "role": "principal"}]}
    path = store.event_shard_path(event)
    write_json_atomic(path, {"e1": event})
    edits.correct_person_event(store.root, "P1", "e1", {"date": None})
    assert "date" not in read_json(path)["e1"]
    with pytest.raises(ValueError, match="Unrecognized date"):
        edits.correct_person_event(store.root, "P1", "e1", {"date": "sometime"})


def test_correct_event_rejects_new_hard_reasoner_violation(tmp_path):
    store = _store(tmp_path)
    write_json_atomic(store.person_shard_path("P1"), {"P1": {"id": "P1"}})
    path = os.path.join(store.data_dir, "events", "unlinked", "0.json")
    events = {kind: {"id": kind, "kind": kind, "status": "accepted", "date": parse_date(date),
                     "participants": [{"person_id": "P1", "role": "principal"}],
                     "evidence": [{"confidence": "doc"}]}
              for kind, date in [("birth", "1850"), ("death", "1900")]}
    write_json_atomic(path, events)
    with pytest.raises(ValueError):
        edits.correct_person_event(store.root, "P1", "death", {"date": "1800"})
    assert read_json(path) == events


def test_append_jsonl_adds_missing_newline(tmp_path):
    path = str(tmp_path / "log.jsonl")
    with open(path, "w", encoding="utf-8") as stream:
        stream.write('{"id": "first"}')
    append_jsonl(path, {"id": "second"})
    assert [row["id"] for row in read_jsonl(path)] == ["first", "second"]


def test_lock_retries_permission_error(tmp_path, monkeypatch):
    real_open = os.open
    attempts = []

    def open_once_blocked(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise PermissionError("busy")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(os, "open", open_once_blocked)
    with workspace_lock(str(tmp_path), timeout_s=1):
        pass
    assert len(attempts) >= 2


def test_documents_keep_list_format_and_boxes_validate_after_rounding(tmp_path):
    store = _store(tmp_path)
    write_json_atomic(store.documents_path(), [{"id": "d", "caption": "old"}])
    edits.upsert_registry(store.root, "documents", "d", {"caption": "new"})
    assert read_json(store.documents_path()) == [{"id": "d", "caption": "new"}]
    write_json_atomic(store.record_shard_path("v"), {"r": {"id": "r", "volume_id": "v"}})
    with pytest.raises(ValueError):
        edits.set_boxes(store.root, "r", [[0.1001, 0, 0.1002, 1]])
    edits.set_boxes(store.root, "r", [[-0.0001, 0, 0.5, 1]])
    assert read_json(store.record_shard_path("v"))["r"]["boxes"][0][0] == 0


def test_fs_id_handles_null_and_rejects_duplicates(tmp_path):
    store = _store(tmp_path)
    for pid, external in [("P1", None), ("P2", {"familysearch": "ABCD-123"})]:
        path = store.person_shard_path(pid)
        people = read_json(path, {})
        people[pid] = {"id": pid, "external_ids": external}
        write_json_atomic(path, people)
    with pytest.raises(ValueError):
        edits.set_fs_id(store.root, "P1", "ABCD-123")
    edits.set_fs_id(store.root, "P1", "WXYZ-123")
    assert read_json(store.person_shard_path("P1"))["P1"]["external_ids"]["familysearch"] == "WXYZ-123"
    edits.set_fs_id(store.root, "P1", "X3HG-XSLD")
    assert read_json(store.person_shard_path("P1"))["P1"]["external_ids"]["familysearch"] == "X3HG-XSLD"
    with pytest.raises(ValueError, match="Invalid FamilySearch ID"):
        edits.set_fs_id(store.root, "P1", "bad-id")


@pytest.mark.parametrize("error", [TimeoutError("busy"), KeyError("missing")])
def test_cli_reports_operational_errors_without_traceback(tmp_path, monkeypatch, capsys, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(cli, "research_status", fail)
    assert cli.main(["--root", str(tmp_path), "research", "status"]) == 2
    output = capsys.readouterr().err
    assert "Traceback" not in output and str(error) in output
    if isinstance(error, KeyError):
        assert "KeyError" in output


def test_registry_reports_sync_failure_after_write(tmp_path, monkeypatch):
    store = _store(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("database locked")

    monkeypatch.setattr(edits, "sync_db", fail)
    result = edits.upsert_registry(store.root, "places", "p", {"name": "Horní Lhota"})
    assert "database locked" in result["sync_error"]
    assert read_json(store.places_path())["p"]["name"] == "Horní Lhota"


def test_bulk_person_fs_id_pairs_and_batch_syncs_once(tmp_path, monkeypatch, capsys):
    store = _store(tmp_path)
    for pid in ("P1", "P2", "P3"):
        path = store.person_shard_path(pid)
        people = read_json(path, {})
        people[pid] = {"id": pid, "full_name": f"Person {pid}", "external_ids": {}}
        write_json_atomic(path, people)

    sync_calls = []
    real_sync = edits.sync_db

    def counting_sync(*args, **kwargs):
        sync_calls.append(1)
        return real_sync(*args, **kwargs)

    monkeypatch.setattr(edits, "sync_db", counting_sync)

    rc = cli.main(["--root", store.root, "person", "fs-id", "P1=ABCD-123", "P2=EFGH-456"])
    assert rc == 0
    res = json.loads(capsys.readouterr().out)
    assert res["count"] == 2
    assert len(sync_calls) == 1
    assert read_json(store.person_shard_path("P1"))["P1"]["external_ids"]["familysearch"] == "ABCD-123"
    assert read_json(store.person_shard_path("P2"))["P2"]["external_ids"]["familysearch"] == "EFGH-456"

    batch_file = tmp_path / "fs_batch.json"
    batch_file.write_text(json.dumps({"P1": None, "P3": "ABCD-123"}), encoding="utf-8")
    rc2 = cli.main(["--root", store.root, "person", "fs-id", "--batch", str(batch_file)])
    assert rc2 == 0
    res2 = json.loads(capsys.readouterr().out)
    assert res2["count"] == 2
    assert len(sync_calls) == 2
    assert "familysearch" not in read_json(store.person_shard_path("P1"))["P1"]["external_ids"]
    assert read_json(store.person_shard_path("P3"))["P3"]["external_ids"]["familysearch"] == "ABCD-123"

    # Rejects duplicate within batch without partial writes
    with pytest.raises(ValueError, match="Duplicate FamilySearch ID"):
        edits.set_fs_ids(store.root, [("P1", "WXYZ-999"), ("P2", "WXYZ-999")])
    assert "familysearch" not in read_json(store.person_shard_path("P1"))["P1"]["external_ids"]

    # Rejects malformed --batch object missing explicit fs_id key (must not silently clear)
    bad_batch = tmp_path / "bad_batch.json"
    bad_batch.write_text(json.dumps([{"id": "P2", "familysearch": "WXYZ-999"}]), encoding="utf-8")
    rc_bad = cli.main(["--root", store.root, "person", "fs-id", "--batch", str(bad_batch)])
    assert rc_bad == 2
    assert "fs_id" in capsys.readouterr().err
    assert read_json(store.person_shard_path("P2"))["P2"]["external_ids"]["familysearch"] == "EFGH-456"


def test_person_fs_id_batch_missing_file_and_invalid_person_id(tmp_path, capsys):
    store = _store(tmp_path)
    write_json_atomic(store.person_shard_path("P1"), {"P1": {"id": "P1", "external_ids": {}}})

    missing = tmp_path / "does_not_exist.json"
    rc_missing = cli.main(["--root", store.root, "person", "fs-id", "--batch", str(missing)])
    assert rc_missing == 2
    err_missing = capsys.readouterr().err
    assert "not found" in err_missing.lower()
    assert "must be an object" not in err_missing

    with pytest.raises(ValueError, match="person_id"):
        edits.set_fs_ids(store.root, [(1, "ABCD-123")])
    with pytest.raises(ValueError, match="person_id"):
        edits.set_fs_ids(store.root, [("", "ABCD-123")])

    bad_pid_batch = tmp_path / "bad_pid.json"
    bad_pid_batch.write_text(json.dumps([[1, "ABCD-123"]]), encoding="utf-8")
    rc_bad_pid = cli.main(["--root", store.root, "person", "fs-id", "--batch", str(bad_pid_batch)])
    assert rc_bad_pid == 2
    err_bad_pid = capsys.readouterr().err
    assert "person_id" in err_bad_pid
    assert "Traceback" not in err_bad_pid
