"""person set-role and person remove-participant fix a participant attached with the wrong role or to the wrong event."""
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
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import (accept_conflict, add_event_participant, remove_event_participant,
                               set_participant_role, upsert_registry)
from engine.core.reasoner import run_reasoner
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    return root


def _apply(root, rec_id, kind, date, parts, new_persons=()):
    apply_record_bundle(root, {
        "record": {"id": rec_id, "volume_id": "vol_x", "kind": kind, "date": date, "title": "R",
                   "summary": "R.", "transcription": {"orig": "text"}},
        "new_persons": list(new_persons),
        "events": [{"id": "ev_" + rec_id, "kind": kind, "date": date, "place_id": "pl_x", "participants": parts}],
    })


def _baptism_ws(tmp_path):
    """A baptism of Jean (I1) where Agnes, his mother, sits as `mentioned` and a stray Ned is mentioned too."""
    root = _workspace(tmp_path)
    _apply(root, "b", "baptism", "1890-03-02", [
        {"person_id": "I1", "role": "principal"},
        {"person_id": "P_ag", "role": "mentioned", "occupation": "spinner", "age_text": "24",
         "recorded": {"given": "Agnes"}},
        {"person_id": "P_ned", "role": "mentioned"},
    ], new_persons=[{"id": "P_ag", "full_name": "Agnes Bramwell", "sex": "F"},
                    {"id": "P_ned", "full_name": "Ned Stranger", "sex": "M"}])
    return root


def _marriage_ws(tmp_path):
    """A marriage where the bride's parents sit as groom and bride; the real groom is only mentioned."""
    root = _workspace(tmp_path)
    _apply(root, "m", "marriage", "1886-02-01", [
        {"person_id": "P_fa", "role": "groom"},
        {"person_id": "P_mo", "role": "bride"},
        {"person_id": "P_gr", "role": "mentioned"},
    ], new_persons=[{"id": "P_fa", "full_name": "Adam Bramwell", "sex": "M"},
                    {"id": "P_mo", "full_name": "Eve Bramwell", "sex": "F"},
                    {"id": "P_gr", "full_name": "Tom Archer", "sex": "M"},
                    {"id": "P_br", "full_name": "Ann Bramwell", "sex": "F"}])
    return root


def _event(root, event_id):
    for path in glob.glob(os.path.join(root, "data", "events", "*", "*.json")):
        data = read_json(path, {})
        if event_id in data:
            return data[event_id]
    return None


def _roles(root, event_id):
    return [(p["person_id"], p["role"]) for p in _event(root, event_id)["participants"]]


def _log_rows(root):
    rows = []
    for path in sorted(glob.glob(os.path.join(root, "data", "log", "*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return rows


# --- set-role ----------------------------------------------------------------------------------------


def test_set_role_changes_the_role_and_keeps_the_rest(tmp_path):
    root = _baptism_ws(tmp_path)
    res = set_participant_role(root, "ev_b", "P_ag", "mother", reason="the act names her as the mother")
    assert res["id"] == "ev_b" and res["role"] == "mother" and res["previous"] == "mentioned"
    part = next(p for p in _event(root, "ev_b")["participants"] if p["person_id"] == "P_ag")
    assert part == {"person_id": "P_ag", "role": "mother", "occupation": "spinner", "age_text": "24",
                    "recorded": {"given": "Agnes"}}
    row = _log_rows(root)[-1]
    assert row["kind"] == "participant_correction" and row["record_ids"] == ["b"]
    assert row["persons"] == [{"id": "P_ag", "role": "mentioned", "how": "id"}]
    assert "P_ag" in row["text"] and "mentioned" in row["text"] and "mother" in row["text"]
    assert "the act names her as the mother" in row["text"] and res["log_id"] == row["id"]


@pytest.mark.parametrize("args, needle", [
    (("ev_b", "P_ag", "groom"), "not allowed"),
    (("ev_b", "P_ag", "mentioned"), "already"),
    (("ev_b", "P_nobody", "mother"), "not a participant"),
    (("ev_missing", "P_ag", "mother"), "Unknown event"),
    (("ev_b", "P_ag", "principal"), "already has 1 principal"),
])
def test_set_role_rejects_bad_changes(tmp_path, args, needle):
    root = _baptism_ws(tmp_path)
    before = _event(root, "ev_b")
    rows = len(_log_rows(root))
    with pytest.raises(ValueError, match=needle):
        set_participant_role(root, *args)
    assert _event(root, "ev_b") == before and len(_log_rows(root)) == rows


def test_set_role_needs_from_role_when_the_person_takes_part_twice(tmp_path):
    root = _baptism_ws(tmp_path)
    add_event_participant(root, "ev_b", {"person_id": "P_ag", "role": "godparent"})
    with pytest.raises(ValueError, match="--from-role"):
        set_participant_role(root, "ev_b", "P_ag", "mother")
    set_participant_role(root, "ev_b", "P_ag", "mother", from_role="mentioned")
    assert ("P_ag", "mother") in _roles(root, "ev_b") and ("P_ag", "godparent") in _roles(root, "ev_b")
    with pytest.raises(ValueError, match="already a godparent"):
        set_participant_role(root, "ev_b", "P_ag", "godparent", from_role="mother")


def test_marriage_with_the_brides_parents_as_couple_is_fixed_step_by_step(tmp_path):
    root = _marriage_ws(tmp_path)
    with pytest.raises(ValueError, match="already has 1 groom"):
        set_participant_role(root, "ev_m", "P_gr", "groom")
    res = set_participant_role(root, "ev_m", "P_fa", "father")
    assert any("no groom" in w for w in res["warnings"])
    set_participant_role(root, "ev_m", "P_mo", "mother")
    add_event_participant(root, "ev_m", {"person_id": "P_br", "role": "bride"})
    res = set_participant_role(root, "ev_m", "P_gr", "groom")
    assert res["warnings"] == []
    assert sorted(_roles(root, "ev_m")) == [("P_br", "bride"), ("P_fa", "father"), ("P_gr", "groom"),
                                            ("P_mo", "mother")]


@pytest.mark.parametrize("change", [
    lambda root: set_participant_role(root, "ev_b", "P_ag", "mother"),
    lambda root: remove_event_participant(root, "ev_b", "P_ned", reason="stray"),
])
def test_a_reasoner_refusal_writes_nothing(tmp_path, monkeypatch, change):
    root = _baptism_ws(tmp_path)
    before, rows = _event(root, "ev_b"), len(_log_rows(root))

    def refuse(*args, **kwargs):
        raise ValueError("New hard violations: test")

    monkeypatch.setattr("engine.core.edits.check_changes", refuse)
    with pytest.raises(ValueError, match="New hard violations"):
        change(root)
    assert _event(root, "ev_b") == before and len(_log_rows(root)) == rows


# --- remove-participant ------------------------------------------------------------------------------


def test_remove_participant_drops_one_person_and_logs_why(tmp_path):
    root = _baptism_ws(tmp_path)
    before = _event(root, "ev_b")
    res = remove_event_participant(root, "ev_b", "P_ned", reason="not in the act; attached by mistake")
    assert res["removed"] == {"person_id": "P_ned", "role": "mentioned"}
    after = _event(root, "ev_b")
    assert after["participants"] == [p for p in before["participants"] if p["person_id"] != "P_ned"]
    assert {k: v for k, v in after.items() if k != "participants"} == {
        k: v for k, v in before.items() if k != "participants"}
    assert any("P_ned" in w and "no other event" in w for w in res["warnings"])
    row = _log_rows(root)[-1]
    assert row["kind"] == "participant_correction" and row["record_ids"] == ["b"]
    assert "P_ned" in row["text"] and "attached by mistake" in row["text"]


@pytest.mark.parametrize("args, kwargs, needle", [
    (("ev_b", "P_ned"), {"reason": ""}, "--reason"),
    (("ev_b", "P_nobody"), {"reason": "x"}, "not a participant"),
    (("ev_missing", "P_ned"), {"reason": "x"}, "Unknown event"),
    (("ev_b", "P_ned"), {"reason": "x", "role": "godparent"}, "not a participant"),
])
def test_remove_participant_rejects_bad_requests(tmp_path, args, kwargs, needle):
    root = _baptism_ws(tmp_path)
    before = _event(root, "ev_b")
    with pytest.raises(ValueError, match=needle):
        remove_event_participant(root, *args, **kwargs)
    assert _event(root, "ev_b") == before


def test_remove_participant_keeps_the_last_participant(tmp_path):
    root = _workspace(tmp_path)
    _apply(root, "d", "burial", "1950-01-01", [{"person_id": "I1", "role": "principal"}])
    with pytest.raises(ValueError, match="only participant"):
        remove_event_participant(root, "ev_d", "I1", reason="x")


def test_remove_participant_warns_about_a_missing_required_role(tmp_path):
    root = _marriage_ws(tmp_path)
    res = remove_event_participant(root, "ev_m", "P_mo", reason="she is the bride's mother")
    assert any("no bride" in w for w in res["warnings"])
    assert ("P_mo", "bride") not in _roles(root, "ev_m")


# --- accepted conflicts --------------------------------------------------------------------------------


def _four_readings(tmp_path):
    """Agnes's birth surname read four ways across four records, accepted after a look at the scans."""
    root = _workspace(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [{"person_id": "P_a", "role": "principal",
                                                  "recorded": {"given": "Agnes", "surname": "Bramwellová"}}],
           new_persons=[{"id": "P_a", "full_name": "Agnes Bramwell", "sex": "F"}])
    for rec, year, name in (("c1", 1841, "Brunnerová"), ("c2", 1843, "Kesslerová"), ("c3", 1845, "Wagnerová")):
        _apply(root, rec, "baptism", f"{year}-05-01", [
            {"person_id": "X_" + rec, "role": "principal"},
            {"person_id": "P_a", "role": "mentioned", "recorded": {"birth_surname": name}}],
            new_persons=[{"id": "X_" + rec, "full_name": "Child " + rec.upper(), "sex": "M"}])
    accept_conflict(root, "P_a", "birth_surname", reason="checked on the scans")
    return root


def _info(root, rule_id):
    sync_db(root)
    con = connect_db(default_db_path(root))
    try:
        return [f for f in run_reasoner(con)["info"] if f["rule_id"] == rule_id]
    finally:
        con.close()


def _xrec_exceptions(root):
    return [e for e in read_json(os.path.join(root, "data", "exceptions.json"), [])
            if e["rule_id"].startswith("cross_record_")]


def test_remove_participant_reopens_an_accepted_conflict_it_changes(tmp_path):
    root = _four_readings(tmp_path)
    accepted = [e["id"] for e in _xrec_exceptions(root)]
    assert len(accepted) == 1 and not _info(root, "cross_record_birth_surname")
    res = remove_event_participant(root, "ev_c3", "P_a", reason="that act names another Agnes")
    assert res["reopened"] == accepted
    assert _xrec_exceptions(root) == []
    assert _info(root, "cross_record_birth_surname")  # three readings left: shown again for a new look
    assert accepted[0] in _log_rows(root)[-1]["text"]


def test_set_role_keeps_an_accepted_conflict_it_does_not_change(tmp_path):
    root = _four_readings(tmp_path)
    accepted = _xrec_exceptions(root)
    res = set_participant_role(root, "ev_c1", "P_a", "mother")
    assert res["reopened"] == []
    assert _xrec_exceptions(root) == accepted and not _info(root, "cross_record_birth_surname")


# --- CLI and batch -------------------------------------------------------------------------------------


def test_cli_and_batch(tmp_path, capsys):
    root = _baptism_ws(tmp_path)
    assert main(["--root", root, "person", "set-role", "ev_b", "P_ag", "mother", "--reason", "scan"]) == 0
    assert json.loads(capsys.readouterr().out)["role"] == "mother"
    assert main(["--root", root, "person", "set-role", "ev_b", "P_ag", "groom"]) == 2
    assert "not allowed" in capsys.readouterr().err
    assert main(["--root", root, "person", "remove-participant", "ev_b", "P_ned"]) == 2
    assert "--reason" in capsys.readouterr().err
    assert main(["--root", root, "person", "remove-participant", "ev_b", "P_ned", "--reason", "stray"]) == 0
    assert "person merge" in capsys.readouterr().err
    assert ("P_ned", "mentioned") not in _roles(root, "ev_b")
    assert main(["--root", root, "person", "remove", "P_ned", "--reason", "stray"]) == 2
    assert "data/log/" in capsys.readouterr().err

    root = _marriage_ws(tmp_path / "m")
    res = run_manifest(root, {"steps": [
        {"op": "person set-role", "event_id": "ev_m", "person_id": "P_fa", "role": "father"},
        {"op": "person set-role", "event_id": "ev_m", "person_id": "P_mo", "role": "mother"},
        {"op": "person add-participant", "event_id": "ev_m", "entry": {"person_id": "P_br", "role": "bride"}},
        {"op": "person set-role", "event_id": "ev_m", "person_id": "P_gr", "role": "groom", "from_role": "mentioned"},
        {"op": "person remove-participant", "event_id": "ev_m", "person_id": "P_mo", "reason": "not in the act"},
    ]})
    assert res["ok"], res
    assert sorted(_roles(root, "ev_m")) == [("P_br", "bride"), ("P_fa", "father"), ("P_gr", "groom")]
