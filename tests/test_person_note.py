"""Replace, append to or clear one person's notes without editing data/persons by hand."""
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
from engine.core.edits import set_person_note
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    return str(ws)


def _notes(root, person_id):
    path = CanonicalStore(root).person_shard_path(person_id)
    return read_json(path, {})[person_id].get("notes")


def _db_notes(root, person_id):
    con = sqlite3.connect(default_db_path(root))
    try:
        return con.execute("SELECT notes FROM persons WHERE id = ?", (person_id,)).fetchone()[0]
    finally:
        con.close()


def test_replace_note_and_sync(tmp_path):
    root = _workspace(tmp_path)
    res = set_person_note(root, "I1", "Peut-être le père de Paul : à vérifier.")
    assert res["notes"] == "Peut-être le père de Paul : à vérifier."
    assert _notes(root, "I1") == "Peut-être le père de Paul : à vérifier."
    assert _db_notes(root, "I1") == "Peut-être le père de Paul : à vérifier."
    set_person_note(root, "I1", "Pas le père de Paul : son acte de décès nomme Louis.")
    assert _notes(root, "I1") == "Pas le père de Paul : son acte de décès nomme Louis."


def test_append_adds_a_paragraph(tmp_path):
    root = _workspace(tmp_path)
    set_person_note(root, "I1", "Meunier.")
    set_person_note(root, "I1", "Mort en 1950.", append=True)
    assert _notes(root, "I1") == "Meunier.\n\nMort en 1950."


def test_append_to_empty_note(tmp_path):
    root = _workspace(tmp_path)
    set_person_note(root, "I1", "Meunier.", append=True)
    assert _notes(root, "I1") == "Meunier."


def test_clear_note(tmp_path):
    root = _workspace(tmp_path)
    set_person_note(root, "I1", "Meunier.")
    set_person_note(root, "I1", None)
    assert _notes(root, "I1") == ""


def test_rejects_unknown_person_and_empty_text(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown person"):
        set_person_note(root, "NOBODY", "x")
    with pytest.raises(ValueError, match="text"):
        set_person_note(root, "I1", "   ")


def test_cli_set_append_clear(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "note", "I1", "Meunier."]) == 0
    assert json.loads(capsys.readouterr().out)["notes"] == "Meunier."
    assert main(["--root", root, "person", "note", "I1", "Mort en 1950.", "--append"]) == 0
    capsys.readouterr()
    assert _notes(root, "I1") == "Meunier.\n\nMort en 1950."
    assert main(["--root", root, "person", "note", "I1", "--clear"]) == 0
    capsys.readouterr()
    assert _notes(root, "I1") == ""
    assert main(["--root", root, "person", "note", "I1"]) == 2
    assert main(["--root", root, "person", "note", "NOBODY", "x"]) == 2


def test_batch_step(tmp_path):
    root = _workspace(tmp_path)
    res = run_manifest(root, {"steps": [
        {"op": "person note", "person_id": "I1", "text": "Meunier."},
        {"op": "person note", "person_id": "I1", "text": "Mort en 1950.", "append": True},
    ]})
    assert res["ok"] is True, res
    assert _notes(root, "I1") == "Meunier.\n\nMort en 1950."
