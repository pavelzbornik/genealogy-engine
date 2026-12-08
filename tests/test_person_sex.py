"""Correct a person's recorded sex when a source was misread, without editing data/persons by hand."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.edits import set_person_sex, upsert_registry
from engine.core.merge import merge_person
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_c", "volume_id": "vol_x", "kind": "census", "date": "1906-03-04",
                   "title": "Recensement", "summary": "Ménage Dupont.", "transcription": {"orig": "Dupont"}},
        "new_persons": [{"id": "I2", "full_name": "Claude Dupont", "sex": "F"},
                        {"id": "I3", "full_name": "Marie Dupont", "sex": "F"}],
        "events": [{"id": "ev_c", "kind": "census", "date": "1906-03-04", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "resident"}, {"person_id": "I3", "role": "resident"}]}],
        "relationships": [{"id": "rel_m", "kind": "parent_child", "from_person_id": "I3", "to_person_id": "I2",
                           "role": "mother", "evidence": [{"record_id": "rec_c", "confidence": "doc"}]}],
    })
    return root


def _sex(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid].get("sex")


def test_set_sex_and_report_previous(tmp_path):
    root = _workspace(tmp_path)
    res = set_person_sex(root, "I2", "M")
    assert res["sex"] == "M" and res["previous"] == "F"
    assert _sex(root, "I2") == "M"


def test_sex_fix_lets_a_merge_through(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Sex conflict"):
        merge_person(root, "I1", "I2", "same man", False)
    set_person_sex(root, "I2", "M")
    merge_person(root, "I1", "I2", "same man", False)


def test_refuses_a_sex_that_contradicts_a_parent_role(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="mother"):
        set_person_sex(root, "I3", "M")
    assert _sex(root, "I3") == "F"


def test_rejects_unknown_person_and_bad_value(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown person"):
        set_person_sex(root, "NOBODY", "M")
    with pytest.raises(ValueError, match="M, F or U"):
        set_person_sex(root, "I2", "X")


def test_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "sex", "I2", "M"]) == 0
    assert json.loads(capsys.readouterr().out)["sex"] == "M"
    assert main(["--root", root, "person", "sex", "I3", "M"]) == 2
    res = run_manifest(root, {"steps": [{"op": "person sex", "person_id": "I2", "sex": "U"}]})
    assert res["ok"] is True, res
    assert _sex(root, "I2") == "U"
