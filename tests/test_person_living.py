"""Mark a person living or dead by hand when no dates support the computed rule."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.db import default_db_path
from engine.core.edits import set_person_living, upsert_registry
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
    # A census without ages gives no birth year, so the date rule cannot see that I2 is alive.
    apply_record_bundle(root, {
        "record": {"id": "rec_c", "volume_id": "vol_x", "kind": "census", "date": "2021-01-21",
                   "title": "Recensement", "summary": "Ménage Dupont.", "transcription": {"orig": "Dupont"}},
        "new_persons": [{"id": "I2", "full_name": "Lucie Dupont", "sex": "F"}],
        "events": [{"id": "ev_c", "kind": "census", "date": "2021-01-21", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "resident"}]}],
    })
    return root


def _override(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid].get("living_override")


def _is_living(root, pid):
    con = sqlite3.connect(default_db_path(root))
    try:
        return con.execute("SELECT is_living FROM person_computed WHERE person_id=?", (pid,)).fetchone()[0]
    finally:
        con.close()


def test_undated_person_counts_as_dead_until_marked_living(tmp_path):
    root = _workspace(tmp_path)
    assert _is_living(root, "I2") == 0
    res = set_person_living(root, "I2", True)
    assert res["living_override"] is True and res["previous"] is None
    assert _override(root, "I2") is True
    assert _is_living(root, "I2") == 1


def test_false_and_auto(tmp_path):
    root = _workspace(tmp_path)
    set_person_living(root, "I2", True)
    res = set_person_living(root, "I2", False)
    assert res["previous"] is True and _override(root, "I2") is False
    assert _is_living(root, "I2") == 0
    res = set_person_living(root, "I2", None)
    assert res["previous"] is False and res["living_override"] is None
    assert _override(root, "I2") is None
    assert _is_living(root, "I2") == 0


def test_rejects_unknown_person_and_bad_value(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown person"):
        set_person_living(root, "NOBODY", True)
    with pytest.raises(ValueError, match="true, false or null"):
        set_person_living(root, "I2", "yes")
    for number in (0, 1, 1.0):
        with pytest.raises(ValueError, match="true, false or null"):
            set_person_living(root, "I2", number)
    assert _override(root, "I2") is None


def test_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "living", "I2", "true"]) == 0
    assert json.loads(capsys.readouterr().out)["living_override"] is True
    assert _is_living(root, "I2") == 1
    assert main(["--root", root, "person", "living", "I2", "auto"]) == 0
    assert json.loads(capsys.readouterr().out)["living_override"] is None
    assert _override(root, "I2") is None
    res = run_manifest(root, {"steps": [{"op": "person living", "person_id": "I2", "living": False}]})
    assert res["ok"] is True, res
    assert _override(root, "I2") is False
