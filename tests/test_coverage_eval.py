"""record verify marks hand-checked records; extraction eval measures the coverage checks on them."""
from __future__ import annotations

import copy
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.storage import CanonicalStore, read_json, read_jsonl
from engine.core.writer import apply_record_bundle

from test_coverage_warnings import ORIG, _bundle, _workspace


def _record(root, rid):
    return read_json(CanonicalStore(root).record_shard_path("vol_x"), {}).get(rid)


def _apply(root, rid, state="complete", orig=None):
    bundle = copy.deepcopy(_bundle(father={"occupation": "cultivateur", "age_text": "30"},
                                   godfather={"occupation": "tisserand"}, state=state))
    bundle["record"]["id"] = rid
    if orig:
        bundle["record"]["transcription"]["orig"] = orig
    bundle["events"][0]["id"] = f"ev_{rid}"
    if rid != "rec_1":
        bundle["new_persons"] = []
    apply_record_bundle(root, bundle)


def _log_rows(root):
    store = CanonicalStore(root)
    return [r for r in read_jsonl(store.log_month_path(datetime.date.today().isoformat()[:7]))
            if r.get("kind") == "verification"]


def test_verify_sets_and_clears_the_mark_and_logs_both(tmp_path, capsys):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    assert main(["--root", root, "record", "verify", "rec_1"]) == 0
    assert _record(root, "rec_1")["extraction_verified"] == datetime.date.today().isoformat()
    assert main(["--root", root, "record", "verify", "rec_1", "--clear"]) == 0
    assert "extraction_verified" not in _record(root, "rec_1")
    rows = _log_rows(root)
    assert [r["record_ids"] for r in rows] == [["rec_1"], ["rec_1"]]
    assert "verified" in rows[0]["text"] and "Cleared" in rows[1]["text"]


def test_verify_refuses_unknown_and_partial_records(tmp_path, capsys):
    root = _workspace(tmp_path)
    _apply(root, "rec_1", state="partial")
    assert main(["--root", root, "record", "verify", "nope"]) == 2
    assert "Unknown record: nope" in capsys.readouterr().err
    assert main(["--root", root, "record", "verify", "rec_1"]) == 2
    assert "complete" in capsys.readouterr().err
    assert "extraction_verified" not in _record(root, "rec_1")


def test_eval_without_verified_records_exits_2(tmp_path, capsys):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    assert main(["--root", root, "extraction", "eval"]) == 2
    assert "No verified records. Mark some with record verify <id>." in capsys.readouterr().err


def test_eval_reports_false_positives_and_recall(tmp_path, capsys):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    # The same act with the age in a phrasing the patterns do not read: the age check cannot catch its removal.
    _apply(root, "rec_2", orig=ORIG.replace("âgé de trente ans", "ayant trente années"))
    # The godfather is a weaver in the bundle, but the text gives no occupation for him.
    _apply(root, "rec_3", orig=ORIG.replace(", tisserand.", "."))
    for rid in ("rec_1", "rec_2", "rec_3"):
        assert main(["--root", root, "record", "verify", rid]) == 0
    capsys.readouterr()
    assert main(["--root", root, "extraction", "eval", "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["verified_records"] == 3
    checks = res["checks"]
    assert checks["age"] == {"false_positives": 0, "records_with_false_positives": 0, "removals": 3, "caught": 2,
                             "not_found_in_text": 1, "recall": 0.667}
    assert (checks["occupation"]["removals"], checks["occupation"]["caught"],
            checks["occupation"]["not_found_in_text"]) == (6, 5, 1)
    # Every participant counts for the name check: four per record.
    assert checks["name"] == {"false_positives": 0, "records_with_false_positives": 0, "removals": 12, "caught": 12,
                              "not_found_in_text": 0, "recall": 1.0}
    assert main(["--root", root, "extraction", "eval"]) == 0
    out = capsys.readouterr().out
    assert "age" in out and "recall" in out


def test_eval_list(tmp_path, capsys):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    _apply(root, "rec_2")
    main(["--root", root, "record", "verify", "rec_2"])
    capsys.readouterr()
    assert main(["--root", root, "extraction", "eval", "--list"]) == 0
    out = capsys.readouterr().out
    assert "rec_2" in out and "rec_1" not in out and "baptism" in out


def test_reapply_clears_the_mark_with_a_warning(tmp_path):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    main(["--root", root, "record", "verify", "rec_1"])
    bundle = _bundle(father={"occupation": "cultivateur", "age_text": "30"}, godfather={"occupation": "tisserand"})
    bundle["new_persons"] = []
    res = apply_record_bundle(root, bundle)
    assert "extraction_verified" not in _record(root, "rec_1")
    assert any("was marked verified" in w and "record verify rec_1" in w for w in res["warnings"]), res["warnings"]


def test_relocation_keeps_the_mark(tmp_path):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    main(["--root", root, "record", "verify", "rec_1"])
    stored = _record(root, "rec_1")
    bundle = _bundle(father={"occupation": "cultivateur", "age_text": "30"}, godfather={"occupation": "tisserand"})
    bundle["new_persons"] = []
    bundle["record"] = {k: v for k, v in stored.items() if k != "extraction_verified"}
    events = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}), {})
    bundle["events"] = [events["ev_rec_1"]]
    res = apply_record_bundle(root, bundle, relocate_events=True)
    assert _record(root, "rec_1")["extraction_verified"] == stored["extraction_verified"]
    assert not any("was marked verified" in w for w in res["warnings"])


def test_a_mark_in_the_bundle_is_ignored(tmp_path):
    root = _workspace(tmp_path)
    _apply(root, "rec_1")
    main(["--root", root, "record", "verify", "rec_1"])
    bundle = _bundle(father={"occupation": "cultivateur", "age_text": "31"}, godfather={"occupation": "tisserand"})
    bundle["new_persons"] = []
    bundle["record"]["extraction_verified"] = "2000-01-01"
    res = apply_record_bundle(root, bundle)
    assert "extraction_verified" not in _record(root, "rec_1")
    assert any("was marked verified" in w for w in res["warnings"])
