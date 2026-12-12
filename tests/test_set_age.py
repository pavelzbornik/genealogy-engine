"""person set-age sets, replaces or clears one participant's stated age (age_text)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.edits import set_participant_age, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1780)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_m", "volume_id": "vol_x", "kind": "marriage", "date": "1803-02-01",
                   "title": "Mariage", "summary": "Mariage de Jean et Marie.",
                   "transcription": {"orig": "Jean Dupont âgé de vingt-trois ans et Marie Roux âgée de vingt ans"}},
        "new_persons": [{"id": "P_bride", "full_name": "Marie Roux", "sex": "F"},
                        {"id": "P_wit", "full_name": "Pierre Roux", "sex": "M"}],
        "events": [
            {"id": "ev_m", "kind": "marriage", "date": "1803-02-01", "place_id": "pl_x",
             "participants": [{"person_id": "I1", "role": "groom"},
                              {"person_id": "P_bride", "role": "bride"},
                              {"person_id": "P_wit", "role": "witness"},
                              {"person_id": "P_wit", "role": "mentioned"}]},
        ],
    })
    return root


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


def _part(root, person_id, role=None):
    return next(p for p in _event(root, "ev_m")["participants"]
                if p["person_id"] == person_id and (role is None or p["role"] == role))


def test_set_age_sets_replaces_and_clears(tmp_path):
    root = _workspace(tmp_path)
    res = set_participant_age(root, "ev_m", "I1", "23")
    assert res["age_text"] == "23" and "sync" in res
    assert _part(root, "I1")["age_text"] == "23"
    set_participant_age(root, "ev_m", "I1", "24")
    assert _part(root, "I1")["age_text"] == "24"
    set_participant_age(root, "ev_m", "I1", None)
    assert "age_text" not in _part(root, "I1")
    assert _part(root, "P_bride") == {"person_id": "P_bride", "role": "bride"}


def test_set_age_refuses_bad_input_and_writes_nothing(tmp_path):
    root = _workspace(tmp_path)
    before = _event(root, "ev_m")
    with pytest.raises(ValueError, match="Unknown event"):
        set_participant_age(root, "ev_missing", "I1", "23")
    with pytest.raises(ValueError, match="not a participant"):
        set_participant_age(root, "ev_m", "P_nobody", "23")
    with pytest.raises(ValueError, match="age_text"):
        set_participant_age(root, "ev_m", "I1", "  ")
    with pytest.raises(ValueError, match="--role"):
        set_participant_age(root, "ev_m", "P_wit", "40")
    with pytest.raises(ValueError, match="not a participant"):
        set_participant_age(root, "ev_m", "I1", "23", role="witness")
    assert _event(root, "ev_m") == before


def test_set_age_picks_a_role_when_the_person_appears_twice(tmp_path):
    root = _workspace(tmp_path)
    set_participant_age(root, "ev_m", "P_wit", "40", role="witness")
    assert _part(root, "P_wit", "witness")["age_text"] == "40"
    assert "age_text" not in _part(root, "P_wit", "mentioned")


def test_set_age_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "set-age", "ev_m", "I1", "23"]) == 0
    assert _part(root, "I1")["age_text"] == "23"
    assert main(["--root", root, "person", "set-age", "ev_m", "I1", "--clear"]) == 0
    assert "age_text" not in _part(root, "I1")
    capsys.readouterr()
    assert main(["--root", root, "person", "set-age", "ev_m", "P_nobody", "23"]) == 2
    assert "not a participant" in capsys.readouterr().err
    assert main(["--root", root, "person", "set-age", "ev_m", "I1"]) == 2
    assert "Give an age_text, or --clear" in capsys.readouterr().err
    assert main(["--root", root, "person", "set-age", "ev_m", "I1", "23", "--clear"]) == 2
    assert "not both" in capsys.readouterr().err
    res = run_manifest(root, {"steps": [{"op": "person set-age", "event_id": "ev_m", "person_id": "P_bride",
                                          "age_text": "20"}]})
    assert res["ok"], res
    assert _part(root, "P_bride")["age_text"] == "20"
    res = run_manifest(root, {"steps": [{"op": "person set-age", "event_id": "ev_m", "person_id": "P_bride",
                                          "age_text": None}]})
    assert res["ok"], res
    assert "age_text" not in _part(root, "P_bride")
