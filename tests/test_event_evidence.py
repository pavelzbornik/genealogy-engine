"""Add, update and remove one citation on an existing event without re-applying its record bundle."""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.batch import run_manifest
from engine.core.db import default_db_path
from engine.core.edits import add_event_evidence, correct_person_event, remove_event_evidence, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "volumes", "vol_fam", {"archive": "Family", "portal": "family",
                                                 "title": "Paul (family testimony)", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1890-03-02",
                   "title": "Baptême", "summary": "Baptême de Jean.", "transcription": {"orig": "Le deux mars"}},
        "events": [{"id": "ev_b", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I1", "role": "principal"}]}],
    })
    apply_record_bundle(root, {
        "record": {"id": "rec_fam", "volume_id": "vol_fam", "kind": "interview", "date": "2026-11-01",
                   "title": "Paul on Jean", "summary": "Paul remembers Jean's baptism.",
                   "transcription": {"orig": "He was baptised in X."}},
        "new_persons": [{"id": "I2", "full_name": "Paul Dupont", "sex": "M"}],
        "events": [{"id": "ev_p_birth", "kind": "birth", "date": "1950", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "principal"}],
                    "evidence": [{"record_id": "rec_fam", "confidence": "fam"}]}],
    })
    return root


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


def _person_records(root, person_id):
    con = sqlite3.connect(default_db_path(root))
    try:
        return {r[0]: r[1] for r in con.execute(
            "SELECT record_id, confidence FROM person_records WHERE person_id=?", (person_id,))}
    finally:
        con.close()


def test_add_evidence_writes_the_event_shard_and_syncs_person_records(tmp_path):
    root = _workspace(tmp_path)
    assert "rec_fam" not in _person_records(root, "I1")
    res = add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_fam", "confidence": "fam",
                                                  "note": "Paul, interview 2026"})
    assert "sync_error" not in res
    evidence = _event(root, "ev_b")["evidence"]
    assert {"record_id": "rec_fam", "confidence": "fam", "note": "Paul, interview 2026"} in evidence
    assert [e["record_id"] for e in evidence] == ["rec_b", "rec_fam"]
    assert _person_records(root, "I1")["rec_fam"] == "fam"


def test_add_evidence_defaults_note_to_empty(tmp_path):
    root = _workspace(tmp_path)
    add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_fam", "confidence": "fam"})
    assert {"record_id": "rec_fam", "confidence": "fam", "note": ""} in _event(root, "ev_b")["evidence"]


def test_add_evidence_rejects_unknown_record(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown record: rec_nope"):
        add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_nope", "confidence": "doc"})


def test_add_evidence_rejects_duplicate_citation(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_b", "confidence": "prob"})
    msg = str(exc.value)
    assert "already cites rec_b" in msg and '"replace": true' in msg
    assert [e["record_id"] for e in _event(root, "ev_b")["evidence"]] == ["rec_b"]


def test_add_evidence_replace_updates_confidence_and_note_in_place(tmp_path):
    root = _workspace(tmp_path)
    add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_fam", "confidence": "fam"})
    add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_fam", "confidence": "mh", "note": "hearsay",
                                            "replace": True})
    evidence = _event(root, "ev_b")["evidence"]
    assert [e["record_id"] for e in evidence] == ["rec_b", "rec_fam"]
    assert evidence[1] == {"record_id": "rec_fam", "confidence": "mh", "note": "hearsay"}
    assert _person_records(root, "I1")["rec_fam"] == "mh"


def test_replace_without_existing_citation_is_refused(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="does not cite rec_fam"):
        add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_fam", "confidence": "fam", "replace": True})


@pytest.mark.parametrize("entry, needle", [
    ({"record_id": "rec_fam", "confidence": "unk"}, "doc, prob, fam, mh"),
    ({"record_id": "rec_fam"}, "confidence"),
    ({"confidence": "doc"}, "record_id"),
    ({"record_id": "rec_fam", "confidence": "doc", "note": 3}, "note must be text"),
    ({"record_id": "rec_fam", "confidence": "doc", "role": "x"}, "role"),
    ("rec_fam", "object"),
])
def test_add_evidence_rejects_bad_entries(tmp_path, entry, needle):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match=needle):
        add_event_evidence(root, "I1", "ev_b", entry)


def test_add_evidence_requires_the_person_to_take_part(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown person: I_nobody"):
        add_event_evidence(root, "I_nobody", "ev_b", {"record_id": "rec_fam", "confidence": "fam"})
    with pytest.raises(ValueError, match="Unknown event for person: ev_b"):
        add_event_evidence(root, "I2", "ev_b", {"record_id": "rec_fam", "confidence": "fam"})
    with pytest.raises(ValueError, match="Unknown event for person: ev_b"):
        remove_event_evidence(root, "I2", "ev_b", "rec_b")
    with pytest.raises(ValueError, match="Unknown event for person: ev_missing"):
        add_event_evidence(root, "I1", "ev_missing", {"record_id": "rec_fam", "confidence": "fam"})


def _derived_status(root, person_id):
    con = sqlite3.connect(default_db_path(root))
    try:
        return con.execute("SELECT derived_status FROM person_computed WHERE person_id=?", (person_id,)).fetchone()[0]
    finally:
        con.close()


def test_derived_status_follows_added_replaced_and_removed_citations(tmp_path):
    root = _workspace(tmp_path)
    assert _derived_status(root, "I2") == "fam"
    add_event_evidence(root, "I2", "ev_p_birth", {"record_id": "rec_fam", "confidence": "mh", "replace": True})
    assert _derived_status(root, "I2") == "mh"
    add_event_evidence(root, "I2", "ev_p_birth", {"record_id": "rec_b", "confidence": "doc"})
    assert _derived_status(root, "I2") == "doc"
    remove_event_evidence(root, "I2", "ev_p_birth", "rec_b")
    assert _derived_status(root, "I2") == "mh"


def test_remove_evidence_drops_citation_and_person_record(tmp_path):
    root = _workspace(tmp_path)
    add_event_evidence(root, "I1", "ev_b", {"record_id": "rec_fam", "confidence": "fam"})
    res = remove_event_evidence(root, "I1", "ev_b", "rec_fam")
    assert "sync_error" not in res
    assert [e["record_id"] for e in _event(root, "ev_b")["evidence"]] == ["rec_b"]
    assert "rec_fam" not in _person_records(root, "I1")


def test_remove_evidence_refuses_missing_and_last_citation(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="does not cite rec_fam"):
        remove_event_evidence(root, "I1", "ev_b", "rec_fam")
    with pytest.raises(ValueError) as exc:
        remove_event_evidence(root, "I1", "ev_b", "rec_b")
    assert "only citation" in str(exc.value) and "superseded" in str(exc.value)
    assert [e["record_id"] for e in _event(root, "ev_b")["evidence"]] == ["rec_b"]


def test_correct_event_points_to_the_evidence_commands(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        correct_person_event(root, "I1", "ev_b", {"evidence": []})
    msg = str(exc.value)
    assert "person add-evidence" in msg and "person remove-evidence" in msg


def test_batch_add_and_remove_evidence_ops(tmp_path):
    root = _workspace(tmp_path)
    res = run_manifest(root, {"steps": [
        {"op": "person add-evidence", "person_id": "I1", "event_id": "ev_b",
         "entry": {"record_id": "rec_fam", "confidence": "fam", "note": "Paul"}},
    ]})
    assert res["ok"] is True, res
    assert "rec_fam" in [e["record_id"] for e in _event(root, "ev_b")["evidence"]]
    res = run_manifest(root, {"steps": [
        {"op": "person remove-evidence", "person_id": "I1", "event_id": "ev_b", "record_id": "rec_fam"},
    ]})
    assert res["ok"] is True, res
    assert [e["record_id"] for e in _event(root, "ev_b")["evidence"]] == ["rec_b"]


def test_batch_duplicate_citation_fails_in_rehearsal(tmp_path):
    root = _workspace(tmp_path)
    res = run_manifest(root, {"steps": [
        {"op": "person add-evidence", "person_id": "I1", "event_id": "ev_b",
         "entry": {"record_id": "rec_b", "confidence": "doc"}},
    ]})
    assert res["ok"] is False and "already cites rec_b" in res["steps"][0]["error"]


def test_cli_add_and_remove_evidence(tmp_path, capsys):
    from engine.__main__ import main
    root = _workspace(tmp_path)
    entry = Path(root) / "pracovni" / "evidence.json"
    entry.write_text('{"record_id": "rec_fam", "confidence": "fam", "note": "Paul"}', encoding="utf-8")
    assert main(["--root", root, "person", "add-evidence", "I1", "ev_b", str(entry)]) == 0
    capsys.readouterr()
    assert main(["--root", root, "person", "add-evidence", "I1", "ev_b", str(entry)]) == 2
    assert "already cites rec_fam" in capsys.readouterr().err
    assert main(["--root", root, "person", "remove-evidence", "I1", "ev_b", "rec_fam"]) == 0
    assert [e["record_id"] for e in _event(root, "ev_b")["evidence"]] == ["rec_b"]
