"""Unlinked events that copy a record's reading: warnings on reading changes, the audit check, inline JSON args."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core import audit as audit_mod
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import set_reading_status, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle

OLD = "Anna Muster, Hofn (?) 12, gestorben 1945."
NEW = "Anna Muster, Hof 12, gestorben 1945."


def _bundle(text, summary="Death of Anna."):
    return {
        "record": {"id": "rec_d", "volume_id": "vol_x", "kind": "death", "date": "1945-03-02",
                   "title": "Death", "summary": summary, "transcription": {"orig": text}},
        "events": [{"id": "ev_d", "kind": "death", "date": "1945-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I1", "role": "principal"}]}],
    }


def _write_unlinked(root, event):
    store = CanonicalStore(root)
    path = store.event_shard_path(event)
    data = read_json(path, {}) or {}
    data[event["id"]] = event
    write_json_atomic(path, data)
    sync_db(root, db_path=default_db_path(root))


def _migrated_event(eid="ev_mig_1", detail="Wohnhaft Hofn (?) 12", person="I1", year=1945):
    return {"id": eid, "kind": "residence", "date": {"iso": str(year), "year": year, "precision": "year"}, "status": "accepted", "detail": detail,
            "participants": [{"person_id": person, "role": "principal"}],
            "evidence": [{"record_id": None, "confidence": "fam", "note": "migrated from notes"}]}


def _workspace(tmp_path, text=OLD):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Anna Muster",
                   root_sex="F", root_birth_year=1870)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "AT", "jurisdictions": []})
    apply_record_bundle(root, _bundle(text))
    return root


def _stale(warnings):
    return [w for w in warnings if "cites no record" in w]


def test_reapply_with_changed_reading_warns_about_unlinked_copy(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    res = apply_record_bundle(root, _bundle(NEW))
    stale = _stale(res["warnings"])
    assert len(stale) == 1
    assert "ev_mig_1" in stale[0] and "Hofn" in stale[0]
    assert "person correct-event I1 ev_mig_1" in stale[0]
    assert "person add-evidence I1 ev_mig_1" in stale[0]


def test_removed_word_alone_triggers_the_warning(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event(detail="Wohnhaft Hofn 12"))
    stale = _stale(apply_record_bundle(root, _bundle(NEW))["warnings"])
    assert len(stale) == 1 and "Hofn" in stale[0]


def test_conflict_note_with_question_mark_is_listed(tmp_path):
    root = _workspace(tmp_path)
    ev = _migrated_event(detail="")
    ev["conflict_note"] = "Hausnummer 7?? (?)"
    _write_unlinked(root, ev)
    assert len(_stale(apply_record_bundle(root, _bundle(NEW))["warnings"])) == 1


def test_no_warning_when_reading_unchanged_or_event_linked_or_text_unrelated(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event(eid="ev_mig_other", detail="Wohnhaft Wien"))
    linked = _migrated_event(eid="ev_mig_linked")
    linked["evidence"] = [{"record_id": "rec_d", "confidence": "doc", "note": ""}]
    store = CanonicalStore(root)
    path = store.event_shard_path(linked, {"rec_d": "vol_x"})
    data = read_json(path, {}) or {}
    data[linked["id"]] = linked
    write_json_atomic(path, data)
    sync_db(root, db_path=default_db_path(root))
    # Same reading: nothing changed, so nothing to warn about.
    assert _stale(apply_record_bundle(root, _bundle(OLD))["warnings"]) == []
    # Changed reading: the linked event and the unrelated text stay quiet.
    assert _stale(apply_record_bundle(root, _bundle(NEW))["warnings"]) == []


def test_other_people_are_not_listed(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, {
        "record": {"id": "rec_o", "volume_id": "vol_x", "kind": "birth", "date": "1900",
                   "title": "B", "summary": "B", "transcription": {"orig": "x"}},
        "new_persons": [{"id": "I9", "full_name": "Other Person", "sex": "M"}],
        "events": [{"id": "ev_o", "kind": "birth", "date": "1900", "place_id": "pl_x",
                    "participants": [{"person_id": "I9", "role": "principal"}]}],
    })
    _write_unlinked(root, _migrated_event(person="I9"))
    assert _stale(apply_record_bundle(root, _bundle(NEW))["warnings"]) == []


def test_summary_change_counts_as_reading_change(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event(detail="Death recorded"))
    stale = _stale(apply_record_bundle(root, _bundle(OLD, summary="Tod in Musterdorf."))["warnings"])
    assert len(stale) == 1 and "Death" in stale[0]


def test_batch_record_apply_reports_the_warning(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    res = run_manifest(root, {"steps": [{"op": "record apply", "bundle": _bundle(NEW)}]})
    assert res["ok"] is True
    assert len(_stale(res["steps"][0]["result"]["warnings"])) == 1


def test_record_reading_lists_unlinked_question_marks(tmp_path, capsys):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    res = set_reading_status(root, "rec_d", review="reviewed", db_path=default_db_path(root))
    assert len(_stale(res["warnings"])) == 1
    assert main(["--root", root, "record", "reading", "rec_d", "--confidence", "clear"]) == 0
    assert "ev_mig_1" in capsys.readouterr().err


def test_record_reading_clear_does_not_warn(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    res = set_reading_status(root, "rec_d", clear=True, db_path=default_db_path(root))
    assert _stale(res.get("warnings") or []) == []


def _audit(root):
    db = default_db_path(root)
    sync_db(root, db_path=db)
    con = connect_db(db, read_only=True)
    try:
        return [f for f in audit_mod.run_audit(con, root, sections=["extraction"])["findings"]
                if f["code"] == "unlinked_event_uncertain_reading"]
    finally:
        con.close()


def test_audit_flags_unlinked_question_mark_when_same_year_record_is_reviewed(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    assert _audit(root) == []  # record not reviewed yet
    set_reading_status(root, "rec_d", review="reviewed", db_path=default_db_path(root))
    found = _audit(root)
    assert len(found) == 1
    assert found[0]["entity_ids"] == ["ev_mig_1", "I1", "rec_d"]
    assert "person correct-event I1 ev_mig_1" in found[0]["message"]


def test_audit_skips_other_years_and_events_without_question_mark(tmp_path):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event(eid="ev_mig_y", year=1930))
    _write_unlinked(root, _migrated_event(eid="ev_mig_n", detail="Wohnhaft Hof 12"))
    set_reading_status(root, "rec_d", review="reviewed", db_path=default_db_path(root))
    assert _audit(root) == []


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


def test_correct_event_accepts_inline_json(tmp_path, capsys):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    assert main(["--root", root, "person", "correct-event", "I1", "ev_mig_1",
                 '{"detail": "Wohnhaft Hof 12"}']) == 0
    assert _event(root, "ev_mig_1")["detail"] == "Wohnhaft Hof 12"


def test_add_evidence_accepts_inline_json_and_file(tmp_path, capsys):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    assert main(["--root", root, "person", "add-evidence", "I1", "ev_mig_1",
                 '{"record_id": "rec_d", "confidence": "doc"}']) == 0
    assert "rec_d" in [e["record_id"] for e in _event(root, "ev_mig_1")["evidence"]]
    entry = Path(root) / "work" / "fix.json"
    entry.write_text(json.dumps({"detail": "Wohnhaft Hof 12"}), encoding="utf-8")
    assert main(["--root", root, "person", "correct-event", "I1", "ev_mig_1", str(entry)]) == 0
    assert _event(root, "ev_mig_1")["detail"] == "Wohnhaft Hof 12"


def test_missing_entry_file_says_so(tmp_path, capsys):
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    assert main(["--root", root, "person", "correct-event", "I1", "ev_mig_1", "work/missing.json"]) == 2
    err = capsys.readouterr().err
    assert "work/missing.json" in err and "Expected an object" not in err


def test_invalid_inline_json_says_so(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "correct-event", "I1", "ev_mig_1", '{"detail": }']) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_unlinked_events_handles_more_people_than_sqlite_variables(tmp_path):
    from engine.core.stale_copies import unlinked_events
    root = _workspace(tmp_path)
    _write_unlinked(root, _migrated_event())
    con = connect_db(default_db_path(root), read_only=True)
    try:
        many = [f"P{i}" for i in range(40000)] + ["I1"]
        assert [e["event_id"] for e in unlinked_events(con, many)] == ["ev_mig_1"]
    finally:
        con.close()
