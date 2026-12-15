"""Registry edits preserve the other entries and reject dangling references."""
import json
import sqlite3
from pathlib import Path

import pytest

from test_place_merge import _snapshot, _workspace
from engine.__main__ import main
from engine.core.db import default_db_path
from engine.core.storage import read_json, write_json_atomic


def _run(store, capsys, *args, error=None):
    code = main(["--root", store.root, "registry", *args])
    output = capsys.readouterr()
    if error:
        assert code == 2 and error in output.err
    else:
        assert code == 0, output.err
        return json.loads(output.out)


@pytest.mark.parametrize("kind,fields", [
    ("volumes", {"title": "Hilltown"}),
    ("places", {"parent_place_id": "pl_county", "jurisdictions": [{"volume_ids": ["vol_parish"]}]}),
    ("addresses", {"place_id": "pl_county"}),
    ("documents", {"person_ids": ["P1"]}),
    ("documents", {"caption": "Portrait"}),
])
def test_registry_roundtrip(tmp_path, capsys, kind, fields):
    store = _workspace(tmp_path)
    as_list = "caption" in fields
    if kind == "documents":
        other = {"id": "other", "caption": "Garden"}
        write_json_atomic(store.documents_path(), [other] if as_list else {"other": other})
    fields["extra"] = {"source": "private", "nested": {"keep": 1, "old": 2}}
    cmd = ["upsert", kind, "entry"]
    assert "sync" in _run(store, capsys, *cmd, json.dumps(fields))
    before = _snapshot(store.root)
    patch = ['{"extra":{"nested":{"new":null}}}', "--unset", "extra.nested.old"]
    preview = _run(store, capsys, *cmd, *patch, "--dry-run")
    assert preview["dry_run"] and preview["changed"] == ["extra.nested.new", "extra.nested.old"]
    assert "private" not in str(preview) and _snapshot(store.root) == before
    _run(store, capsys, *cmd, *patch)
    fields["extra"]["nested"] = {"keep": 1, "new": None}
    entry = dict(fields, id="entry")
    assert _run(store, capsys, "show", kind, "entry") == entry
    assert entry in _run(store, capsys, "list", kind)
    before = _snapshot(store.root)
    for args in (["{}", "--unset", "id"], ["{}", "--unset", "extra.missing"], ['{"id":"other"}']):
        _run(store, capsys, *cmd, *args, error="ID" if "missing" not in str(args) else "missing")
    assert _snapshot(store.root) == before
    if kind == "documents":
        assert read_json(store.documents_path()) == ([other, entry] if as_list else {"other": other, "entry": entry})


@pytest.mark.parametrize("kind,entry,patch", [
    ("places", "pl_county", {"parent_place_id": "missing"}),
    ("places", "pl_hilltown-dup", {"parent_place_id": "pl_mill"}),
    ("places", "pl_county", {"jurisdictions": [{"volume_ids": ["missing"]}]}),
    ("addresses", "addr_dup_4", {"place_id": "pl_county"}),
    ("addresses", "new", {"place_id": "missing"}),
    ("documents", "new", {"person_ids": ["missing"]}),
    ("volumes", "new", {"place_id": "missing"}),
    ("documents", "new", {"address_id": "missing"}),
    ("volumes", "new", {"title": ["invalid"]}),
])
def test_invalid_registry_links(tmp_path, capsys, kind, entry, patch):
    store = _workspace(tmp_path)
    before = _snapshot(store.root)
    _run(store, capsys, "upsert", kind, entry, json.dumps(patch), error="missing" if "missing" in str(patch)
         else {"places": "cycle", "addresses": "ev_birth", "volumes": "Invalid"}[kind])
    assert _snapshot(store.root) == before


def test_ambiguous_documents(tmp_path, capsys):
    store = _workspace(tmp_path)
    write_json_atomic(store.documents_path(), [{"id": "dup"}, {"id": "dup"}])
    before = _snapshot(store.root)
    for action in (["show", "documents", "dup"], ["upsert", "documents", "dup", "{}"]):
        _run(store, capsys, *action, error="Ambiguous")
    assert _snapshot(store.root) == before


@pytest.mark.parametrize("kind,key,as_list", [
    ("documents", "doc_old", False), ("documents", "doc_old", True),
    ("addresses", "addr_old", False), ("places", "pl_county", False), ("volumes", "vol_old", False),
])
def test_registry_removal(tmp_path, capsys, kind, key, as_list):
    store = _workspace(tmp_path)
    path = getattr(store, kind + "_path")()
    if as_list:
        write_json_atomic(path, [{"id": "other"}])
    original = read_json(path, {})
    if kind != "places":
        _run(store, capsys, "upsert", kind, key, "{}")
    project = store.load_project()
    store.save_project(dict(project, settings={"entity_ids": [key]}))
    cmd = ["remove", kind, key]
    before = _snapshot(store.root)
    for flags in ([], ["--dry-run"]):
        _run(store, capsys, *cmd, *flags, error="project.json")
    assert _snapshot(store.root) == before
    store.save_project(project)
    before = _snapshot(store.root)
    assert f"data/{kind}.json" in _run(store, capsys, *cmd, "--dry-run")["files"]
    assert _snapshot(store.root) == before
    result = _run(store, capsys, *cmd, "--reason", "Duplicate")
    assert result["log_id"] and "sync" in result
    if kind == "places":
        del original[key]
    assert read_json(path) == original
    _run(store, capsys, "show", kind, key, error="Unknown")


def test_registry_removal_blocks_nested_and_event_links(tmp_path, capsys):
    store = _workspace(tmp_path)
    write_json_atomic(store.documents_path(), [{"id": "d1"}, {"id": "d2", "links": [{"document_id": "d1"}]}])
    before = _snapshot(store.root)
    _run(store, capsys, "remove", "addresses", "addr_dup_4", error="ev_birth")
    _run(store, capsys, "remove", "documents", "d1", error="document_id")
    assert _snapshot(store.root) == before
