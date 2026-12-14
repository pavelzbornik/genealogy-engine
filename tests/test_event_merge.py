"""person merge-events folds an event recorded twice (two sources of one wedding) into one event."""
from __future__ import annotations

import glob
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.edits import merge_events, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json, write_json_atomic
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    for vol in ("vol_a", "vol_b"):
        upsert_registry(root, "volumes", vol, {"archive": "AD38", "portal": "iiif", "title": vol, "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    upsert_registry(root, "places", "pl_y", {"name": "Barton", "country": "FR", "jurisdictions": []})
    return root


PEOPLE = [{"id": "P_gr", "full_name": "Tom Archer", "sex": "M"},
          {"id": "P_br", "full_name": "Ann Bramwell", "sex": "F"},
          {"id": "P_wa", "full_name": "Will Archer", "sex": "M"},
          {"id": "P_ma", "full_name": "Mary Bramwell", "sex": "F"}]


def _apply(root, rec_id, vol, date, parts, place="pl_x", detail=None, new_persons=()):
    ev = {"id": "ev_" + rec_id, "kind": "marriage", "date": date, "place_id": place, "participants": parts}
    if detail:
        ev["detail"] = detail
    apply_record_bundle(root, {
        "record": {"id": rec_id, "volume_id": vol, "kind": "marriage", "date": date, "title": "R",
                   "summary": "R.", "transcription": {"orig": "text"}},
        "new_persons": list(new_persons), "events": [ev],
    })


def _two_reports(tmp_path, drop_date="1918-02-10", drop_place="pl_x"):
    """Two newspaper reports of one wedding, each a record with its own marriage event."""
    root = _workspace(tmp_path)
    _apply(root, "a", "vol_a", "1918-02-10", [
        {"person_id": "P_gr", "role": "groom", "age_text": "24"},
        {"person_id": "P_br", "role": "bride"},
        {"person_id": "P_ma", "role": "mentioned"},
    ], new_persons=PEOPLE)
    _apply(root, "b", "vol_b", drop_date, [
        {"person_id": "P_gr", "role": "groom", "occupation": "farmer"},
        {"person_id": "P_br", "role": "bride", "age_text": "19"},
        {"person_id": "P_wa", "role": "mentioned"},
    ], place=drop_place, detail="church wedding")
    return root


def _event(root, event_id):
    for path in glob.glob(os.path.join(root, "data", "events", "*", "*.json")):
        data = read_json(path, {})
        if event_id in data:
            return data[event_id]
    return None


def _event_files(root):
    return sorted(os.path.relpath(p, root) for p in glob.glob(os.path.join(root, "data", "events", "*", "*.json")))


def _log_rows(root):
    rows = []
    for path in sorted(glob.glob(os.path.join(root, "data", "log", "*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return rows


def test_merge_folds_the_second_event_into_the_first(tmp_path):
    root = _two_reports(tmp_path)
    res = merge_events(root, "ev_a", "ev_b", reason="two reports of one wedding")
    assert res["id"] == "ev_a" and res["merged"] == "ev_b"
    assert _event(root, "ev_b") is None
    ev = _event(root, "ev_a")
    assert [e["record_id"] for e in ev["evidence"]] == ["a", "b"]
    assert ev["detail"] == "church wedding" and ev["date"]["iso"] == "1918-02-10" and ev["place_id"] == "pl_x"
    parts = {(p["person_id"], p["role"]): p for p in ev["participants"]}
    assert sorted(parts) == [("P_br", "bride"), ("P_gr", "groom"), ("P_ma", "mentioned"), ("P_wa", "mentioned")]
    assert parts[("P_gr", "groom")].get("age_text") == "24" and parts[("P_gr", "groom")]["occupation"] == "farmer"
    assert parts[("P_br", "bride")]["age_text"] == "19"
    assert res["added_participants"] == [{"person_id": "P_wa", "role": "mentioned"}]
    # The shard that held only the dropped event is gone.
    assert not any("vol_b" in f for f in _event_files(root))
    row = _log_rows(root)[-1]
    assert row["kind"] == "event_merge" and row["record_ids"] == ["a", "b"]
    assert "ev_b" in row["text"] and "ev_a" in row["text"] and "two reports of one wedding" in row["text"]
    assert res["log_id"] == row["id"]


def test_dry_run_reports_the_plan_and_writes_nothing(tmp_path):
    root = _two_reports(tmp_path)
    files, rows = _event_files(root), len(_log_rows(root))
    res = merge_events(root, "ev_a", "ev_b", reason="x", dry_run=True)
    assert res["dry_run"] is True and res["event"]["evidence"][-1]["record_id"] == "b"
    assert _event_files(root) == files and _event(root, "ev_b") is not None and len(_log_rows(root)) == rows


def test_dates_with_the_same_day_agree(tmp_path):
    root = _two_reports(tmp_path)
    ev_path = next(p for p in glob.glob(os.path.join(root, "data", "events", "*", "*.json")) if "ev_b" in read_json(p, {}))
    data = read_json(ev_path, {})
    data["ev_b"]["date"]["orig"] = "10 Feb. 1918"
    write_json_atomic(ev_path, data)
    merge_events(root, "ev_a", "ev_b", reason="x")
    assert _event(root, "ev_a")["date"]["iso"] == "1918-02-10"


@pytest.mark.parametrize("kwargs, needle", [
    ({"drop_date": "1918-03-01"}, "date"),
    ({"drop_place": "pl_y"}, "place"),
])
def test_merge_refuses_events_that_disagree(tmp_path, kwargs, needle):
    root = _two_reports(tmp_path, **kwargs)
    before = _event(root, "ev_a")
    with pytest.raises(ValueError, match=needle):
        merge_events(root, "ev_a", "ev_b", reason="x")
    assert _event(root, "ev_a") == before and _event(root, "ev_b") is not None


def test_merge_refuses_a_participant_value_that_disagrees(tmp_path):
    root = _two_reports(tmp_path)
    ev_path = next(p for p in glob.glob(os.path.join(root, "data", "events", "*", "*.json")) if "ev_b" in read_json(p, {}))
    data = read_json(ev_path, {})
    data["ev_b"]["participants"][0]["age_text"] = "25"
    write_json_atomic(ev_path, data)
    with pytest.raises(ValueError, match="P_gr.*age_text.*set-age"):
        merge_events(root, "ev_a", "ev_b", reason="x")


@pytest.mark.parametrize("args, kwargs, needle", [
    (("ev_a", "ev_a"), {"reason": "x"}, "itself"),
    (("ev_a", "ev_missing"), {"reason": "x"}, "Unknown event"),
    (("ev_a", "ev_b"), {"reason": " "}, "--reason"),
])
def test_merge_rejects_bad_requests(tmp_path, args, kwargs, needle):
    root = _two_reports(tmp_path)
    with pytest.raises(ValueError, match=needle):
        merge_events(root, *args, **kwargs)


def test_merge_refuses_different_kinds(tmp_path):
    root = _two_reports(tmp_path)
    apply_record_bundle(root, {
        "record": {"id": "c", "volume_id": "vol_a", "kind": "burial", "date": "1918-02-10", "title": "R",
                   "summary": "R.", "transcription": {"orig": "text"}},
        "events": [{"id": "ev_c", "kind": "burial", "date": "1918-02-10", "place_id": "pl_x",
                    "participants": [{"person_id": "P_wa", "role": "principal"}]}],
    })
    with pytest.raises(ValueError, match="kind"):
        merge_events(root, "ev_a", "ev_c", reason="x")


def test_merge_repoints_exceptions_to_the_kept_event(tmp_path):
    root = _two_reports(tmp_path)
    exc_path = os.path.join(root, "data", "exceptions.json")
    if not os.path.isfile(exc_path):
        exc_path = next(iter(glob.glob(os.path.join(root, "data", "**", "exceptions*.json"), recursive=True)), exc_path)
    items = read_json(exc_path, [])
    items = list(items.values()) if isinstance(items, dict) else list(items)
    items.append({"id": "exc_t", "rule_id": "some_rule", "entity_ids": ["ev_b", "P_gr"], "reason": "r"})
    write_json_atomic(exc_path, items)
    merge_events(root, "ev_a", "ev_b", reason="x")
    ex = next(e for e in read_json(exc_path, []) if e.get("id") == "exc_t")
    assert ex["entity_ids"] == ["ev_a", "P_gr"]


def test_cli_and_batch_run_the_merge(tmp_path, capsys):
    root = _two_reports(tmp_path)
    assert main(["--root", root, "person", "merge-events", "ev_a", "ev_b", "--reason", "same wedding"]) in (0, None)
    assert _event(root, "ev_b") is None
    root2 = _two_reports(tmp_path / "second")
    report = run_manifest(root2, {"steps": [
        {"op": "person merge-events", "keep_event_id": "ev_a", "drop_event_id": "ev_b", "reason": "same wedding"}]})
    assert _event(root2, "ev_b") is None, report


def _set_date(root, event_id, text):
    from engine.core.calendars import parse_date
    path = next(p for p in glob.glob(os.path.join(root, "data", "events", "*", "*.json")) if event_id in read_json(p, {}))
    data = read_json(path, {})
    data[event_id]["date"] = parse_date(text)
    write_json_atomic(path, data)


def test_an_unknown_date_takes_the_other_events_date(tmp_path):
    root = _two_reports(tmp_path)
    _set_date(root, "ev_a", "")
    merge_events(root, "ev_a", "ev_b", reason="x")
    assert _event(root, "ev_a")["date"]["iso"] == "1918-02-10"


def test_qualified_dates_with_the_same_year_but_another_meaning_differ(tmp_path):
    root = _two_reports(tmp_path)
    _set_date(root, "ev_a", "BEF 1918")
    _set_date(root, "ev_b", "AFT 1918")
    with pytest.raises(ValueError, match="date"):
        merge_events(root, "ev_a", "ev_b", reason="x")


def test_a_failed_log_write_restores_both_events(tmp_path, monkeypatch):
    root = _two_reports(tmp_path)
    keep, drop, files = _event(root, "ev_a"), _event(root, "ev_b"), _event_files(root)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("engine.core.edits.append_jsonl", fail)
    with pytest.raises(OSError):
        merge_events(root, "ev_a", "ev_b", reason="x")
    assert _event(root, "ev_a") == keep and _event(root, "ev_b") == drop and _event_files(root) == files


def test_a_failed_rollback_still_loses_no_event(tmp_path, monkeypatch):
    root = _two_reports(tmp_path)
    drop = _event(root, "ev_b")
    real_write, calls = write_json_atomic, []

    def write_once(path, data):
        calls.append(path)
        if len(calls) > 1:
            raise OSError("disk full")
        return real_write(path, data)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("engine.core.edits.write_json_atomic", write_once)
    monkeypatch.setattr("engine.core.edits.append_jsonl", fail)
    with pytest.raises(OSError):
        merge_events(root, "ev_a", "ev_b", reason="x")
    assert _event(root, "ev_b") == drop


def test_a_failed_shard_write_tries_every_restore(tmp_path, monkeypatch):
    root = _two_reports(tmp_path)
    drop = _event(root, "ev_b")
    real_write, real_remove = write_json_atomic, os.remove
    keep_path = next(p for p in glob.glob(os.path.join(root, "data", "events", "*", "*.json")) if "vol_a" in p)
    state = {"removed": False}

    def write(path, data):
        if state["removed"] and path == keep_path:
            raise OSError("disk full")
        return real_write(path, data)

    def remove(path):
        state["removed"] = True
        real_remove(path)
        raise OSError("disk full")

    monkeypatch.setattr("engine.core.edits.write_json_atomic", write)
    monkeypatch.setattr("engine.core.edits.os.remove", remove)
    with pytest.raises(OSError):
        merge_events(root, "ev_a", "ev_b", reason="x")
    assert _event(root, "ev_b") == drop
    assert json.dumps(drop, ensure_ascii=False, sort_keys=True) in _log_rows(root)[-1]["text"]


def test_the_reasoner_check_sees_repointed_exceptions_and_runs_on_dry_run(tmp_path, monkeypatch):
    root = _two_reports(tmp_path)
    exc_path = os.path.join(root, "data", "exceptions.json")
    items = read_json(exc_path, [])
    items = list(items.values()) if isinstance(items, dict) else list(items)
    items.append({"id": "exc_t", "rule_id": "some_rule", "entity_ids": ["ev_b"], "reason": "r"})
    write_json_atomic(exc_path, items)
    seen = []
    monkeypatch.setattr("engine.core.edits.check_changes", lambda root, changes, **kw: seen.append(changes))
    merge_events(root, "ev_a", "ev_b", reason="x", dry_run=True)
    assert seen and any(e.get("entity_ids") == ["ev_a"] for e in seen[0][exc_path])
    assert read_json(exc_path, [])[-1]["entity_ids"] == ["ev_b"]
