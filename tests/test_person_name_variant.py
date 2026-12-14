"""Remove a name variant recorded by mistake."""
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
from engine.core.edits import add_name_variant, remove_name_variant
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Marcel Lavigne",
                   root_sex="M", root_birth_year=1890)
    return str(ws)


def _root_id(root):
    for f in Path(root, "data", "persons").glob("*.json"):
        for pid in read_json(str(f), {}):
            return pid
    raise AssertionError("no person")


def _variants(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid].get("name_variants")


def _set_variants(root, pid, variants):
    path = CanonicalStore(root).person_shard_path(pid)
    persons = read_json(path, {})
    persons[pid]["name_variants"] = variants
    write_json_atomic(path, persons)


def _db_variants(root, pid):
    con = sqlite3.connect(default_db_path(root))
    try:
        return json.loads(con.execute("SELECT name_variants_json FROM persons WHERE id=?", (pid,)).fetchone()[0])
    finally:
        con.close()


def test_removes_dict_and_string_entries(tmp_path):
    root = _workspace(tmp_path)
    pid = _root_id(root)
    _set_variants(root, pid, [{"name": "Marcelin Lavigne", "record_id": "rec_a"}, "Marcelin Lavigne",
                              {"name": "Marcel Lavignes"}])
    res = remove_name_variant(root, pid, "Marcelin Lavigne")
    assert res["removed"] == 2
    assert _variants(root, pid) == [{"name": "Marcel Lavignes"}]
    assert _db_variants(root, pid) == [{"name": "Marcel Lavignes"}]


def test_record_narrows_the_match(tmp_path):
    root = _workspace(tmp_path)
    pid = _root_id(root)
    add_name_variant(root, pid, "Marcelin Lavigne", record_id="rec_a")
    add_name_variant(root, pid, "Marcelin Lavigne", record_id="rec_b")
    res = remove_name_variant(root, pid, "Marcelin Lavigne", record_id="rec_a")
    assert res["removed"] == 1
    assert _variants(root, pid) == [{"name": "Marcelin Lavigne", "record_id": "rec_b"}]


def test_errors_when_nothing_matches(tmp_path):
    root = _workspace(tmp_path)
    pid = _root_id(root)
    add_name_variant(root, pid, "Marcelin Lavigne", record_id="rec_a")
    with pytest.raises(ValueError, match="No name variant"):
        remove_name_variant(root, pid, "Marceline Lavigne")
    with pytest.raises(ValueError, match="No name variant"):
        remove_name_variant(root, pid, "Marcelin Lavigne", record_id="rec_z")
    with pytest.raises(ValueError, match="Unknown person"):
        remove_name_variant(root, "NOBODY", "Marcelin Lavigne")
    assert _variants(root, pid) == [{"name": "Marcelin Lavigne", "record_id": "rec_a"}]


def test_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    pid = _root_id(root)
    add_name_variant(root, pid, "Marcelin Lavigne")
    add_name_variant(root, pid, "Marcel Lavignes")
    assert main(["--root", root, "person", "name-variant", pid, "Marcelin Lavigne", "--remove"]) == 0
    assert json.loads(capsys.readouterr().out)["removed"] == 1
    assert _variants(root, pid) == [{"name": "Marcel Lavignes"}]
    assert main(["--root", root, "person", "name-variant", pid, "Marcelin Lavigne", "--remove"]) != 0
    capsys.readouterr()
    res = run_manifest(root, {"steps": [{"op": "person name-variant", "person_id": pid, "name": "Marcel Lavignes",
                                         "remove": True}]})
    assert res["ok"] is True, res
    assert _variants(root, pid) == []
