"""Tests for `batch`: run a JSON manifest of engine write steps, rehearsed on a scratch copy before any write."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.batch import ManifestError, run_manifest
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    return str(ws)


def _data_digest(root):
    h = hashlib.sha1()
    for dirpath, _, files in sorted(os.walk(os.path.join(root, "data"))):
        for name in sorted(files):
            p = os.path.join(dirpath, name)
            h.update(p.encode())
            h.update(open(p, "rb").read())
    return h.hexdigest()


BUNDLE = {
    "record": {"id": "rec_b_1890", "volume_id": "vol_x_1890", "kind": "baptism", "date": "1890-03-02",
               "title": "Baptême de Jean", "summary": "Baptême de Jean Dupont, 2 mars 1890."},
    "events": [{"id": "ev_b_1890", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
                "participants": [{"person_id": "I1", "role": "principal"}]}],
}


def _steps():
    return [
        {"op": "registry upsert", "kind": "volumes", "id": "vol_x_1890",
         "entry": {"archive": "AD38", "portal": "iiif", "title": "X BMS 1890", "url": ""}},
        {"op": "registry upsert", "kind": "places", "id": "pl_x",
         "entry": {"name": "X", "country": "FR", "jurisdictions": []}},
        {"op": "record apply", "bundle": "pracovni/bundle.json"},
        {"op": "record boxes", "record_id": "rec_b_1890", "boxes": [[0.1, 0.2, 0.5, 0.4]], "note": "acte 3"},
        {"op": "person name-variant", "person_id": "I1", "name": "Jehan Dupond", "record_id": "rec_b_1890"},
        {"op": "log add", "entry": {"date": "2026-12-05", "text": "Baptême trouvé, registre X 1890."},
         "persons": ["I1:searched"], "outcome": "found"},
    ]


def _write_bundle(root):
    with open(os.path.join(root, "pracovni", "bundle.json"), "w", encoding="utf-8") as f:
        json.dump(BUNDLE, f)


def _records(root):
    out = {}
    for name in os.listdir(os.path.join(root, "data", "records")):
        out.update(read_json(os.path.join(root, "data", "records", name), {}))
    return out


def test_manifest_applies_every_step_in_order(tmp_path):
    root = _workspace(tmp_path)
    _write_bundle(root)
    res = run_manifest(root, {"steps": _steps()})
    assert res["ok"] is True
    assert [s["status"] for s in res["steps"]] == ["applied"] * 6
    rec = _records(root)["rec_b_1890"]
    assert rec["boxes"] == [[0.1, 0.2, 0.5, 0.4]]
    person = next(iter(read_json(os.path.join(root, "data", "persons", f), {}).get("I1")
                       for f in os.listdir(os.path.join(root, "data", "persons"))
                       if "I1" in read_json(os.path.join(root, "data", "persons", f), {})))
    assert any("Jehan Dupond" in json.dumps(v, ensure_ascii=False) for v in person.get("name_variants", []))
    log_text = "".join(open(os.path.join(root, "data", "log", f), encoding="utf-8").read()
                       for f in os.listdir(os.path.join(root, "data", "log")))
    assert "Baptême trouvé" in log_text


def test_failing_step_writes_nothing_and_reports_per_step(tmp_path):
    root = _workspace(tmp_path)
    _write_bundle(root)
    steps = _steps()
    steps.insert(5, {"op": "person name-variant", "person_id": "NOBODY", "name": "X"})
    before = _data_digest(root)
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is False
    assert _data_digest(root) == before
    statuses = [s["status"] for s in res["steps"]]
    assert statuses == ["rehearsed"] * 5 + ["failed", "not run"]
    assert "NOBODY" in res["steps"][5]["error"]
    assert "Nothing was written" in res["message"]


def test_dry_run_rehearses_without_writing(tmp_path):
    root = _workspace(tmp_path)
    _write_bundle(root)
    before = _data_digest(root)
    res = run_manifest(root, {"steps": _steps()}, dry_run=True)
    assert res["ok"] is True
    assert [s["status"] for s in res["steps"]] == ["rehearsed"] * 6
    assert _data_digest(root) == before


def test_structure_errors_are_reported_before_anything_runs(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ManifestError) as exc:
        run_manifest(root, {"steps": [
            {"op": "record media", "record_id": "r"},
            {"op": "person rename", "person_id": "I1"},
            {"op": "log add", "entry": {}, "persns": ["I1"]},
        ]})
    msg = str(exc.value)
    assert "step 1" in msg and "src" in msg
    assert "step 2" in msg and "person rename" in msg
    assert "step 3" in msg and "persns" in msg


def test_media_for_unknown_record_fails_rehearsal(tmp_path):
    root = _workspace(tmp_path)
    img = Path(root) / "pracovni" / "scan.jpg"
    img.write_bytes(b"\xff\xd8\xff\xd9")
    res = run_manifest(root, {"steps": [{"op": "record media", "src": "pracovni/scan.jpg", "record_id": "rec_none"}]})
    assert res["ok"] is False
    assert "rec_none" in res["steps"][0]["error"]
    assert not (Path(root) / "zdroje" / "rec_none.jpg").exists()


def test_cli_batch_reports_and_exit_codes(tmp_path, capsys):
    from engine.__main__ import main
    root = _workspace(tmp_path)
    _write_bundle(root)
    manifest = Path(root) / "pracovni" / "manifest.json"
    manifest.write_text(json.dumps({"steps": _steps()}), encoding="utf-8")
    assert main(["--root", root, "batch", str(manifest), "--dry-run"]) == 0
    assert '"rehearsed"' in capsys.readouterr().out
    bad = Path(root) / "pracovni" / "bad.json"
    bad.write_text(json.dumps([{"op": "person name-variant", "person_id": "NOBODY", "name": "X"}]), encoding="utf-8")
    assert main(["--root", root, "batch", str(bad)]) == 2
