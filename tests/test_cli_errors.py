"""Error messages and narrow edits for commands that research threads had to retry."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.edits import correct_person_event, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import ValidationError, append_search_log, apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    return str(ws)


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


# ---- log add ----

def test_log_outcome_without_searched_person_says_how_to_fix(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        append_search_log(root, {"text": "x", "outcome": "found",
                                 "persons": [{"id": "I1", "role": "mentioned", "how": "id"}]})
    msg = str(exc.value)
    assert "outcome 'found'" in msg and "--person I1:searched" in msg


def test_log_searched_person_without_outcome_lists_outcomes(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        append_search_log(root, {"text": "x", "persons": [{"id": "I1", "role": "searched", "how": "id"}]})
    msg = str(exc.value)
    assert "--outcome" in msg and "not_found" in msg


def test_log_bad_role_names_person_and_allowed_roles(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        append_search_log(root, {"text": "x", "outcome": "found",
                                 "persons": [{"id": "I1", "role": "searched", "how": "id"},
                                             {"id": "I1", "role": "witness", "how": "id"}]})
    msg = str(exc.value)
    assert "I1" in msg and "witness" in msg and "searched" in msg and "mentioned" in msg


def test_log_person_with_role_typo_hints_at_role(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        append_search_log(root, {"text": "x", "outcome": "found",
                                 "persons": [{"id": "I1:serched", "role": "searched", "how": "id"}]})
    assert "':searched' or ':mentioned'" in str(exc.value)


# ---- record apply / correct-event ----

def _seed_record(root):
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1890-03-02",
                   "title": "Baptême", "summary": "Baptême de Jean.", "transcription": {"orig": "Le deux mars"}},
        "events": [{"id": "ev_b", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I1", "role": "principal"}]}],
    })


def test_record_apply_without_record_points_to_correct_event(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, {"events": [{"id": "ev_b", "status": "disputed"}]})
    assert "person correct-event" in str(exc.value)


def test_record_apply_refuses_partial_copy_of_existing_record(tmp_path):
    root = _workspace(tmp_path)
    _seed_record(root)
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, {
            "record": {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1890-03-02"},
            "events": [{"id": "ev_b", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x", "status": "disputed",
                        "participants": [{"person_id": "I1", "role": "principal"}]}],
        })
    msg = str(exc.value)
    assert "record_fields_dropped" in msg and "summary" in msg and "transcription" in msg
    assert "person correct-event" in msg


def test_correct_event_sets_status_note_and_detail(tmp_path):
    root = _workspace(tmp_path)
    _seed_record(root)
    correct_person_event(root, "I1", "ev_b", {"status": "disputed", "conflict_note": "Le décès donne 1889.",
                                              "detail": "Date lue en marge."})
    ev = _event(root, "ev_b")
    assert ev["status"] == "disputed" and ev["conflict_note"] == "Le décès donne 1889."
    assert ev["detail"] == "Date lue en marge."
    correct_person_event(root, "I1", "ev_b", {"status": "accepted", "conflict_note": None})
    ev = _event(root, "ev_b")
    assert ev["status"] == "accepted" and "conflict_note" not in ev


def test_correct_event_rejects_unknown_status_and_keys_with_allowed_list(tmp_path):
    root = _workspace(tmp_path)
    _seed_record(root)
    with pytest.raises(ValueError, match="superseded"):
        correct_person_event(root, "I1", "ev_b", {"status": "wrong"})
    with pytest.raises(ValueError) as exc:
        correct_person_event(root, "I1", "ev_b", {"participants": []})
    msg = str(exc.value)
    assert "participants" in msg and "conflict_note" in msg and "record apply" in msg


# ---- review round 1 ----

def _reapply(root, **record_overrides):
    rec = {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1890-03-02",
           "title": "Baptême", "summary": "Baptême de Jean.", "transcription": {"orig": "Le deux mars"}}
    rec.update(record_overrides)
    rec = {k: v for k, v in rec.items() if v is not ...}
    return apply_record_bundle(root, {"record": rec, "events": [{
        "id": "ev_b", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
        "participants": [{"person_id": "I1", "role": "principal"}]}]})


def test_explicit_null_clears_a_protected_record_field(tmp_path):
    root = _workspace(tmp_path)
    _seed_record(root)
    _reapply(root, transcription=None)
    recs = read_json(os.path.join(root, "data", "records", "vol_x.json"), {})
    assert recs["rec_b"].get("transcription") in (None, {})
    _reapply(root, transcription=..., summary="Corrigé.")  # nothing stored left to protect


def test_empty_stored_transcription_is_not_protected(tmp_path):
    root = _workspace(tmp_path)
    _seed_record(root)
    _reapply(root, transcription={"orig": "", "translation": ""})
    _reapply(root, transcription=...)


def test_full_reapply_still_works(tmp_path):
    root = _workspace(tmp_path)
    _seed_record(root)
    assert _reapply(root)["record_id"] == "rec_b"


def test_correct_event_reads_statuses_from_the_ontology(tmp_path, monkeypatch):
    from engine.core import edits
    root = _workspace(tmp_path)
    _seed_record(root)
    real = edits.load_ontology

    def with_extra(*a, **k):
        ont = real(*a, **k)
        ont.core = dict(ont.core, event_statuses=list(ont.core["event_statuses"]) + ["provisional"])
        return ont

    monkeypatch.setattr(edits, "load_ontology", with_extra)
    correct_person_event(root, "I1", "ev_b", {"status": "provisional"})
    assert _event(root, "ev_b")["status"] == "provisional"


def test_colon_in_real_id_gets_no_role_hint(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        append_search_log(root, {"text": "x", "outcome": "found",
                                 "persons": [{"id": "fs:ABCD-123", "role": "searched", "how": "id"}]})
    assert "':searched'" not in str(exc.value)


def test_role_hint_only_when_the_base_id_is_a_person(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        append_search_log(root, {"text": "x", "outcome": "found",
                                 "persons": [{"id": "geneanet:searcher", "role": "searched", "how": "id"}]})
    assert "':searched'" not in str(exc.value)
