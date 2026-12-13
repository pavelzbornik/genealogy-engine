"""relationship retarget and relationship remove fix a relationship that names the wrong person or should not exist."""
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
from engine.core.edits import remove_relationship, retarget_relationship, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    """Oliver (P_kid) with a mother relationship to the wrong woman (P_mar); the baptism names Ruth (P_ruth)."""
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_old", "volume_id": "vol_x", "kind": "burial", "date": "1790-01-01", "title": "R",
                   "summary": "R.", "transcription": {"orig": "text"}},
        "new_persons": [{"id": "P_kid", "full_name": "Oliver Archer", "sex": "M"},
                        {"id": "P_mar", "full_name": "Martha Fowler", "sex": "F"},
                        {"id": "P_ruth", "full_name": "Ruth Archer", "sex": "F"},
                        {"id": "P_hen", "full_name": "Henry Archer", "sex": "M"},
                        {"id": "P_tom", "full_name": "Tom Fowler", "sex": "M"}],
        "events": [{"id": "ev_old", "kind": "burial", "date": "1790-01-01", "place_id": "pl_x",
                    "participants": [{"person_id": "P_hen", "role": "principal"}]}],
        "relationships": [
            {"id": "rel_mar_kid", "kind": "parent_child", "from_person_id": "P_mar", "to_person_id": "P_kid",
             "role": "mother", "evidence": [{"record_id": None, "confidence": "fam", "note": "migrated"}]},
            {"id": "rel_hen_kid", "kind": "parent_child", "from_person_id": "P_hen", "to_person_id": "P_kid",
             "role": "father"},
        ],
    })
    apply_record_bundle(root, {
        "record": {"id": "rec_bap", "volume_id": "vol_x", "kind": "baptism", "date": "1756-03-01", "title": "R",
                   "summary": "R.", "transcription": {"orig": "Henricus ux. Ruth"}},
        "events": [{"id": "ev_bap", "kind": "baptism", "date": "1756-03-01", "place_id": "pl_x",
                    "participants": [{"person_id": "P_kid", "role": "principal"},
                                     {"person_id": "P_ruth", "role": "mentioned"}]}],
    })
    return root


def _rels(root):
    out = {}
    for path in glob.glob(os.path.join(root, "data", "relationships", "*.json")):
        out.update(read_json(path, {}))
    return out


def _log_rows(root):
    rows = []
    for path in sorted(glob.glob(os.path.join(root, "data", "log", "*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return rows


# --- retarget ------------------------------------------------------------------------------------------


def test_retarget_moves_the_parent_and_replaces_the_evidence(tmp_path):
    root = _workspace(tmp_path)
    res = retarget_relationship(root, "rel_mar_kid", from_person="P_ruth", reason="the baptism names Ruth",
                                evidence={"record_id": "rec_bap", "confidence": "doc"})
    assert res["previous"] == {"from_person_id": "P_mar", "to_person_id": "P_kid"}
    rel = _rels(root)["rel_mar_kid"]
    assert rel["from_person_id"] == "P_ruth" and rel["to_person_id"] == "P_kid" and rel["role"] == "mother"
    assert rel["evidence"] == [{"record_id": "rec_bap", "confidence": "doc", "note": ""}]
    row = _log_rows(root)[-1]
    assert row["kind"] == "relationship_correction" and row["record_ids"] == ["rec_bap"]
    assert {p["id"] for p in row["persons"]} == {"P_mar", "P_ruth", "P_kid"}
    assert all(s in row["text"] for s in ("rel_mar_kid", "P_mar", "P_ruth", "the baptism names Ruth", "fam"))
    # the replaced citation goes to the log whole, note included, so its provenance is not lost
    assert '"note": "migrated"' in row["text"]
    assert res["log_id"] == row["id"] and res["warnings"] == []


def test_retarget_without_evidence_keeps_it_and_warns(tmp_path):
    root = _workspace(tmp_path)
    res = retarget_relationship(root, "rel_mar_kid", from_person="P_ruth", reason="x")
    assert _rels(root)["rel_mar_kid"]["evidence"] == [{"record_id": None, "confidence": "fam", "note": "migrated"}]
    assert any("evidence" in w for w in res["warnings"])


def test_retarget_the_child(tmp_path):
    root = _workspace(tmp_path)
    retarget_relationship(root, "rel_hen_kid", to_person="P_ruth", reason="his daughter, not his son")
    assert _rels(root)["rel_hen_kid"]["to_person_id"] == "P_ruth"


@pytest.mark.parametrize("kwargs, needle", [
    ({"from_person": "P_ruth", "reason": ""}, "--reason"),
    ({"reason": "x"}, "--from or --to"),
    ({"from_person": "P_nobody", "reason": "x"}, "Unknown person"),
    ({"from_person": "P_mar", "reason": "x"}, "already"),
    ({"from_person": "P_kid", "reason": "x"}, "itself"),
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"record_id": "rec_none", "confidence": "doc"}},
     "Unknown record"),
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"record_id": "rec_bap", "confidence": "sure"}},
     "confidence"),
    ({"from_person": "P_tom", "reason": "x"}, "sex"),  # a man as mother: the reasoner refuses it
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"confidence": "doc"}}, "record_id"),
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"record_id": " ", "confidence": "doc"}}, "record_id"),
])
def test_retarget_rejects_bad_requests(tmp_path, kwargs, needle):
    root = _workspace(tmp_path)
    before, rows = _rels(root), len(_log_rows(root))
    with pytest.raises(ValueError, match=needle):
        retarget_relationship(root, "rel_mar_kid", **kwargs)
    assert _rels(root) == before and len(_log_rows(root)) == rows


def test_retarget_refuses_a_duplicate_and_an_unknown_relationship(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="rel_hen_kid"):
        retarget_relationship(root, "rel_mar_kid", from_person="P_hen", reason="x")
    with pytest.raises(ValueError, match="Unknown relationship"):
        retarget_relationship(root, "rel_none", from_person="P_ruth", reason="x")


# --- remove --------------------------------------------------------------------------------------------


def test_remove_drops_the_relationship_and_logs_why(tmp_path):
    root = _workspace(tmp_path)
    res = remove_relationship(root, "rel_mar_kid", reason="no source names her as his mother")
    assert res["removed"]["from_person_id"] == "P_mar" and "rel_mar_kid" not in _rels(root)
    assert "rel_hen_kid" in _rels(root)
    row = _log_rows(root)[-1]
    assert row["kind"] == "relationship_correction" and {p["id"] for p in row["persons"]} == {"P_mar", "P_kid"}
    assert "rel_mar_kid" in row["text"] and "no source names her" in row["text"]


def test_remove_deletes_a_shard_left_empty(tmp_path):
    root = _workspace(tmp_path)
    remove_relationship(root, "rel_mar_kid", reason="x")
    remove_relationship(root, "rel_hen_kid", reason="x")
    assert all(read_json(p, {}) for p in glob.glob(os.path.join(root, "data", "relationships", "*.json")))


@pytest.mark.parametrize("rel_id, reason, needle", [
    ("rel_mar_kid", " ", "--reason"),
    ("rel_none", "x", "Unknown relationship"),
])
def test_remove_rejects_bad_requests(tmp_path, rel_id, reason, needle):
    root = _workspace(tmp_path)
    before = _rels(root)
    with pytest.raises(ValueError, match=needle):
        remove_relationship(root, rel_id, reason=reason)
    assert _rels(root) == before


# --- CLI and batch -------------------------------------------------------------------------------------


def test_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "relationship", "retarget", "rel_mar_kid", "--from", "P_ruth",
                 "--evidence", "rec_bap", "--confidence", "doc", "--reason", "baptism"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "rel_mar_kid"
    assert _rels(root)["rel_mar_kid"]["evidence"][0]["record_id"] == "rec_bap"
    assert main(["--root", root, "relationship", "retarget", "rel_mar_kid", "--from", "P_ruth",
                 "--evidence", "rec_bap", "--reason", "x"]) == 2
    assert "--confidence" in capsys.readouterr().err
    assert main(["--root", root, "relationship", "remove", "rel_hen_kid"]) == 2
    assert "--reason" in capsys.readouterr().err
    assert main(["--root", root, "relationship", "remove", "rel_hen_kid", "--reason", "x"]) == 0
    capsys.readouterr()
    assert "rel_hen_kid" not in _rels(root)

    root = _workspace(tmp_path / "b")
    res = run_manifest(root, {"steps": [
        {"op": "relationship retarget", "rel_id": "rel_mar_kid", "from_person_id": "P_ruth", "reason": "baptism",
         "evidence": {"record_id": "rec_bap", "confidence": "doc"}},
        {"op": "relationship remove", "rel_id": "rel_hen_kid", "reason": "x"},
    ]})
    assert res["ok"], res
    assert _rels(root)["rel_mar_kid"]["from_person_id"] == "P_ruth" and "rel_hen_kid" not in _rels(root)
