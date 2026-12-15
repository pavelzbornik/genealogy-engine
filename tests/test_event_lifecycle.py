"""CLI edits to event details and individual participations."""
import json
from pathlib import Path

from test_event_merge import _two_reports
from test_participant_role import _baptism_ws, _event
from test_record_lifecycle import _files, _seed

from engine.__main__ import main
from engine.core.edits import upsert_registry
from engine.core.storage import read_json, write_json_atomic


def test_event_patch_preserves_participants(tmp_path, capsys):
    root, _ = _seed(tmp_path)
    upsert_registry(root, "addresses", "addr_one", {"place_id": "pl_x"})
    upsert_registry(root, "places", "pl_y", {"name": "Barton"})
    cmd = ["--root", root, "event", "update", "ev_rec_1"]
    old = _event(root, "ev_rec_1")
    before = _files(root)
    patch = {"kind": "birth", "address_id": "addr_one", "occupation": "weaver",
             "detail": "private", "status": "disputed", "conflict_note": "check"}
    assert main(cmd + [json.dumps(patch), "--dry-run"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["changed"] == sorted(patch) and "private" not in str(preview)
    for bad in ({"kind": "marriage"}, {"kind": "unknown"}, {"address_id": "missing"},
                {"place_id": []}, {"date": "1772-02-31"}, {"occupation": " "}, {"evidence": []}):
        assert main(cmd + [json.dumps(dict(patch, **bad))]) == 2
    assert _files(root) == before
    assert main(cmd + [json.dumps(patch)]) == 0
    before = _files(root)
    assert main(cmd + ['{"place_id":"pl_y"}']) == 2 and _files(root) == before
    assert _event(root, "ev_rec_1") == dict(old, **patch)
    assert main(cmd + ['{"address_id":null,"occupation":null,"date":"1772-03-01"}']) == 0
    ev = _event(root, "ev_rec_1")
    assert "occupation" not in ev and "address_id" not in ev and ev["date"]["iso"] == "1772-03-01"
    path = next(p for p in Path(root, "data/events").glob("*/*.json") if "ev_rec_1" in read_json(p))
    write_json_atomic(str(path.with_name("duplicate.json")), read_json(path))
    before = _files(root)
    assert main(cmd + ['{"detail":null}']) == 2
    assert _files(root) == before


def test_participant_occupation_by_role(tmp_path):
    root = _baptism_ws(tmp_path)
    path = next(p for p in Path(root, "data/events").glob("*/*.json") if "ev_b" in read_json(p))
    rows = read_json(path)
    parts = rows["ev_b"]["participants"]
    parts.append({"person_id": "P_ag", "role": "mother"})
    write_json_atomic(str(path), rows)
    cmd = ["--root", root, "person", "set-occupation", "ev_b", "P_ag"]
    before = _files(root)
    for args in (["weaver"], ["--clear"], ["--role", "mother", " "], ["--role", "mother", "weaver", "--clear"]):
        assert main(cmd + args) == 2
    assert main(cmd + ["--role", "mother", "weaver", "--dry-run"]) == 0
    assert _files(root) == before
    assert main(cmd + ["--role", "mother", "weaver"]) == 0
    assert _event(root, "ev_b")["participants"] == parts[:-1] + [dict(parts[-1], occupation="weaver")]
    assert main(cmd + ["--role", "mother", "--clear"]) == 0
    assert _event(root, "ev_b") == rows["ev_b"]


def test_event_merge_alias(tmp_path):
    root = _two_reports(tmp_path)
    cmd = ["--root", root, "event", "merge", "ev_a", "ev_b", "--reason", "same wedding"]
    before = _files(root)
    assert main(cmd + ["--dry-run"]) == 0 and _files(root) == before
    assert main(cmd) == 0
    assert _event(root, "ev_b") is None and len(_event(root, "ev_a")["evidence"]) == 2


def test_event_rejects_incompatible_metadata(tmp_path):
    root, _ = _seed(tmp_path)
    cmd = ["--root", root, "event", "update", "ev_rec_1"]
    path = next(p for p in Path(root, "data/events").glob("*/*.json") if "ev_rec_1" in read_json(p))
    events = read_json(path)
    for field in ("cadastral", "estate"):
        events["ev_rec_1"] = dict(events["ev_rec_1"], kind="property", **{field: {}})
        write_json_atomic(str(path), events)
        before = _files(root)
        assert main(cmd + ['{"kind":"birth"}']) == 2
        assert _files(root) == before
        del events["ev_rec_1"][field]


def test_person_event_invalid_date_components(tmp_path):
    root, _ = _seed(tmp_path)
    before = _files(root)
    cmd = ["--root", root, "person", "correct-event", "P1", "ev_rec_1"]
    for month in ("3", True, 10**30):
        assert main(cmd + [json.dumps({"date": {"year": 1772, "month": month}})]) == 2
        assert _files(root) == before
