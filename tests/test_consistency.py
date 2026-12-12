"""Cross-record consistency: names and facts recorded per participant, compared across one person's records."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.db import default_db_path
from engine.core.edits import add_event_participant, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import ValidationError, apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    return root


def _bundle(rec_id, ev_id, orig, recorded=None, person="I1", kind="baptism", date="1890-03-02"):
    part = {"person_id": person, "role": "principal"}
    if recorded is not None:
        part["recorded"] = recorded
    return {
        "record": {"id": rec_id, "volume_id": "vol_x", "kind": kind, "date": date,
                   "title": "Record", "summary": "A record.", "transcription": {"orig": orig}},
        "events": [{"id": ev_id, "kind": kind, "date": date, "place_id": "pl_x", "participants": [part]}],
    }


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


def _db_recorded(root, event_id, person_id):
    con = sqlite3.connect(default_db_path(root))
    try:
        row = con.execute("SELECT recorded_json FROM event_participants WHERE event_id=? AND person_id=?",
                          (event_id, person_id)).fetchone()
    finally:
        con.close()
    return json.loads(row[0]) if row and row[0] else None


# --- Task 1: data model -------------------------------------------------------------------------


def test_bundle_participant_keeps_recorded_and_db_loads_it(tmp_path):
    root = _workspace(tmp_path)
    rec = {"given": "Joannes", "surname": "Bramwell", "origin": "Ashby", "house": "7"}
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell ex Ashby No 7", rec))
    assert _event(root, "ev_a")["participants"][0]["recorded"] == rec
    assert _db_recorded(root, "ev_a", "I1") == rec


@pytest.mark.parametrize("recorded", [{"nickname": "Jo"}, {"given": 3}, "Joannes"])
def test_bundle_rejects_bad_recorded(tmp_path, recorded):
    root = _workspace(tmp_path)
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes", recorded))
    assert any(e["code"] == "invalid_recorded" for e in exc.value.errors)


def test_add_participant_accepts_recorded(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell, patrinus Petrus Roux"))
    res = add_event_participant(root, "ev_a", {
        "new_person": {"id": "P_gp", "full_name": "Pierre Roux", "sex": "M"}, "role": "godparent",
        "recorded": {"given": "Petrus", "surname": "Roux"}})
    assert res["participant"]["recorded"] == {"given": "Petrus", "surname": "Roux"}
    assert _db_recorded(root, "ev_a", "P_gp") == {"given": "Petrus", "surname": "Roux"}
    with pytest.raises(ValueError, match="recorded"):
        add_event_participant(root, "ev_a", {"person_id": "I1", "role": "godparent", "recorded": {"x": "y"}})


def test_person_set_recorded_replaces_and_clears(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell", {"given": "Joannes"}))
    assert main(["--root", root, "person", "set-recorded", "ev_a", "I1",
                 json.dumps({"surname": "Bramwell"})]) == 0
    assert _event(root, "ev_a")["participants"][0]["recorded"] == {"surname": "Bramwell"}
    assert _db_recorded(root, "ev_a", "I1") == {"surname": "Bramwell"}
    assert main(["--root", root, "person", "set-recorded", "ev_a", "I1", "{}"]) == 0
    assert "recorded" not in _event(root, "ev_a")["participants"][0]
    assert main(["--root", root, "person", "set-recorded", "ev_a", "I1", '{"bogus": "x"}']) != 0
    assert main(["--root", root, "person", "set-recorded", "ev_a", "P_none", '{"given": "x"}']) != 0
