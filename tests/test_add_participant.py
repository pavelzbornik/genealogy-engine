"""person add-participant adds one person to an existing event; record apply reports events it replaces."""
from __future__ import annotations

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
from engine.core.edits import add_event_participant, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1890-03-02",
                   "title": "Baptême", "summary": "Baptême de Jean.",
                   "transcription": {"orig": "Le deux mars, parrain Pierre Roux"}},
        "new_persons": [{"id": "P_gp", "full_name": "Pierre Roux", "sex": "M"}],
        "events": [
            {"id": "ev_b", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
             "participants": [{"person_id": "I1", "role": "principal"}]},
            {"id": "ev_res", "kind": "residence", "date": "1890-03-02", "place_id": "pl_x",
             "detail": "hameau de Ruche", "participants": [{"person_id": "I1", "role": "principal"}]},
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


def test_add_participant_appends_one_person_and_leaves_the_rest(tmp_path):
    root = _workspace(tmp_path)
    before = _event(root, "ev_b")
    res = add_event_participant(root, "ev_b", {"person_id": "P_gp", "role": "godparent", "occupation": "laboureur",
                                               "age_text": "30"})
    assert res["id"] == "ev_b" and "sync" in res
    after = _event(root, "ev_b")
    assert after["participants"] == before["participants"] + [
        {"person_id": "P_gp", "role": "godparent", "occupation": "laboureur", "age_text": "30"}]
    assert {k: v for k, v in after.items() if k != "participants"} == {
        k: v for k, v in before.items() if k != "participants"}


def test_add_participant_creates_a_new_person(tmp_path):
    root = _workspace(tmp_path)
    add_event_participant(root, "ev_b", {"role": "godparent",
                                         "new_person": {"id": "P_mar", "full_name": "Marie Guerraz", "sex": "F"}})
    assert _event(root, "ev_b")["participants"][-1] == {"person_id": "P_mar", "role": "godparent"}
    person = read_json(CanonicalStore(root).person_shard_path("P_mar"))["P_mar"]
    assert person["full_name"] == "Marie Guerraz" and person["slug"] == "marie-guerraz"


@pytest.mark.parametrize("entry, needle", [
    ({"person_id": "P_gp", "role": "groom"}, "not allowed"),
    ({"person_id": "nobody", "role": "godparent"}, "Unknown person"),
    ({"person_id": "I1", "role": "principal"}, "already"),
    ({"person_id": "P_gp", "role": "godparent", "colour": "red"}, "Unknown key"),
    ({"role": "godparent", "new_person": {"id": "P_é", "full_name": "X"}}, "ASCII"),
    ({"role": "godparent", "new_person": {"id": "P_gp", "full_name": "X"}}, "already exists"),
    ({"person_id": "P_a", "role": "godparent", "new_person": {"id": "P_b", "full_name": "X"}}, "person_id"),
])
def test_add_participant_rejects_bad_entries(tmp_path, entry, needle):
    root = _workspace(tmp_path)
    before = _event(root, "ev_b")
    with pytest.raises(ValueError, match=needle):
        add_event_participant(root, "ev_b", entry)
    assert _event(root, "ev_b") == before


def test_add_participant_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    entry = tmp_path / "p.json"
    entry.write_text(json.dumps({"person_id": "P_gp", "role": "godparent"}), encoding="utf-8")
    assert main(["--root", root, "person", "add-participant", "ev_b", str(entry)]) == 0
    capsys.readouterr()
    assert main(["--root", root, "person", "add-participant", "ev_missing", str(entry)]) == 2
    assert "Unknown event" in capsys.readouterr().err
    res = run_manifest(root, {"steps": [{"op": "person add-participant", "event_id": "ev_res",
                                          "entry": {"person_id": "P_gp", "role": "mentioned"}}]})
    assert res["ok"], res
    assert _event(root, "ev_res")["participants"][-1] == {"person_id": "P_gp", "role": "mentioned"}


def test_record_apply_reports_existing_events_it_changes(tmp_path):
    root = _workspace(tmp_path)
    # A rebuilt bundle that forgot the residence detail and changed its date.
    res = apply_record_bundle(root, {
        "record": {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1890-03-02",
                   "title": "Baptême", "summary": "Baptême de Jean.",
                   "transcription": {"orig": "Le deux mars, parrain Pierre Roux"}},
        "events": [
            {"id": "ev_b", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
             "participants": [{"person_id": "I1", "role": "principal"}]},
            {"id": "ev_res", "kind": "residence", "date": "1890", "place_id": "pl_x",
             "participants": [{"person_id": "I1", "role": "principal"}]},
        ],
    })
    assert res["replaced_events"] == [{"id": "ev_res", "changed": ["date"], "kept": ["detail"]}]
    assert any("ev_res" in w and "detail" in w for w in res["warnings"])


@pytest.mark.parametrize("new_person, needle", [
    ({"id": "P_x", "sex": "F"}, "name"),
    ({"id": "P_x", "full_name": "Anne", "sex": "W"}, "sex"),
    ({"id": "P_x", "full_name": "Anne", "slug": "anne é"}, "Slug"),
])
def test_add_participant_validates_the_new_person(tmp_path, new_person, needle):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match=needle):
        add_event_participant(root, "ev_b", {"role": "godparent", "new_person": new_person})


def test_add_participant_does_not_reuse_a_legacy_slug(tmp_path):
    root = _workspace(tmp_path)
    store = CanonicalStore(root)
    store.upsert_sharded_dict(store.person_shard_path("P_gp"), {"P_gp": dict(
        read_json(store.person_shard_path("P_gp"))["P_gp"], legacy_ids=["marie-guerraz"])})
    add_event_participant(root, "ev_b", {"role": "godparent",
                                         "new_person": {"id": "P_mar", "full_name": "Marie Guerraz", "sex": "F"}})
    assert read_json(store.person_shard_path("P_mar"))["P_mar"]["slug"] == "marie-guerraz-2"
    with pytest.raises(ValueError, match="already used"):
        add_event_participant(root, "ev_res", {"role": "mentioned", "new_person": {
            "id": "P_y", "full_name": "Y", "slug": "marie-guerraz"}})


def test_new_person_with_one_name_is_fine_and_a_self_id_slug_still_collides(tmp_path):
    root = _workspace(tmp_path)
    # Old registers often give one name only ("Nicolas"); that is enough.
    add_event_participant(root, "ev_b", {"role": "godparent", "new_person": {"id": "P_nic", "given_name": "Nicolas"}})
    store = CanonicalStore(root)
    store.upsert_sharded_dict(store.person_shard_path("P_gp"), {"P_gp": dict(
        read_json(store.person_shard_path("P_gp"))["P_gp"], legacy_ids=["P2"])})
    with pytest.raises(ValueError, match="already used"):
        add_event_participant(root, "ev_res", {"role": "mentioned", "new_person": {
            "id": "P2", "full_name": "Y", "slug": "P2"}})
