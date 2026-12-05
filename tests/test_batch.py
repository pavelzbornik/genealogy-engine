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


# ---- review round 1 ----

def test_research_event_and_correct_event_steps(tmp_path):
    from engine.core.storage import write_json_atomic
    root = _workspace(tmp_path)
    _write_bundle(root)
    write_json_atomic(os.path.join(root, "data", "research", "items.json"),
                      {"q1": {"id": "q1", "title": "Baptism of Jean", "status": "k_provereni", "person_ids": ["I1"],
                              "public": False, "extra": {}}})
    for name in ("requests.json", "sources.json"):  # init scaffolds these as lists; research.py expects objects
        write_json_atomic(os.path.join(root, "data", "research", name), {})
    steps = _steps()[:3] + [
        {"op": "person correct-event", "person_id": "I1", "event_id": "ev_b_1890",
         "changes": {"place_id": "pl_x"}},
        {"op": "research event", "entry": {"kind": "dalsi_krok", "item_ids": ["q1"], "next_step": "Read the 1890 register."}},
    ]
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is True, res
    rows = open(os.path.join(root, "data", "research", "events.jsonl"), encoding="utf-8").read()
    assert "Read the 1890 register." in rows


def test_removed_ops_are_rejected(tmp_path):
    root = _workspace(tmp_path)
    for op in ("person link-record", "research add", "research fix"):
        with pytest.raises(ManifestError, match="unknown op"):
            run_manifest(root, {"steps": [{"op": op}]})


def test_unhashable_op_and_wrong_file_type_are_manifest_errors(tmp_path):
    root = _workspace(tmp_path)
    (Path(root) / "pracovni" / "boxes.json").write_text("[[0.1, 0.2, 0.5, 0.4]]", encoding="utf-8")
    with pytest.raises(ManifestError) as exc:
        run_manifest(root, {"steps": [{"op": ["log add"]},
                                      {"op": "record boxes", "record_id": "r", "entry": "pracovni/boxes.json"}]})
    assert "step 1" in str(exc.value) and "step 2" in str(exc.value)


@pytest.mark.skipif(not (__import__("shutil").which("magick") or __import__("shutil").which("convert")),
                    reason="ImageMagick not installed")
def test_record_media_step_writes_images_only_on_real_run(tmp_path):
    import subprocess
    root = _workspace(tmp_path)
    _write_bundle(root)
    img = Path(root) / "pracovni" / "scan.jpg"
    magick = __import__("shutil").which("magick") or __import__("shutil").which("convert")
    subprocess.run([magick, "-size", "40x30", "xc:white", str(img)], check=True)
    steps = _steps()[:3] + [{"op": "record media", "src": "pracovni/scan.jpg", "record_id": "rec_b_1890",
                             "crop": "0.1,0.1,0.9,0.9"}]
    res = run_manifest(root, {"steps": steps}, dry_run=True)
    assert res["ok"] and not (Path(root) / "zdroje" / "rec_b_1890.jpg").exists()
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] and (Path(root) / "zdroje" / "rec_b_1890.jpg").exists()
    assert (Path(root) / "vyrezy" / "rec_b_1890.jpg").exists()


def test_unexpected_error_in_real_run_still_reports(tmp_path, monkeypatch):
    import sqlite3
    from engine.core import batch
    root = _workspace(tmp_path)
    _write_bundle(root)
    real = batch._run_step

    def flaky(where, db_path, step):
        if where == os.path.abspath(root) and step["op"] == "person name-variant":
            raise sqlite3.OperationalError("database is locked")
        return real(where, db_path, step)

    monkeypatch.setattr(batch, "_run_step", flaky)
    res = run_manifest(root, {"steps": _steps()})
    assert res["ok"] is False
    assert [s["status"] for s in res["steps"]] == ["applied"] * 4 + ["failed", "not run"]
    assert "database is locked" in res["steps"][4]["error"]
    assert "Steps 1-4 were written" in res["message"]


def test_rehearsal_sync_warning_does_not_leak_into_real_report(tmp_path, monkeypatch):
    from engine.core import batch
    root = _workspace(tmp_path)
    _write_bundle(root)
    real = batch._run_step

    def scratch_sync_fails(where, db_path, step):
        result = real(where, db_path, step)
        if where != os.path.abspath(root) and isinstance(result, dict):
            result = dict(result, sync_error="scratch only")
        return result

    monkeypatch.setattr(batch, "_run_step", scratch_sync_fails)
    dry = run_manifest(root, {"steps": _steps()[:2]}, dry_run=True)
    assert all("scratch only" in s.get("warning", "") for s in dry["steps"])
    res = run_manifest(root, {"steps": _steps()[:2]})
    assert res["ok"] and all("warning" not in s for s in res["steps"])


def test_bare_system_exit_has_a_readable_error(tmp_path, monkeypatch):
    from engine.core import batch
    root = _workspace(tmp_path)

    def exits(where, db_path, step):
        raise SystemExit()

    monkeypatch.setattr(batch, "_run_step", exits)
    res = run_manifest(root, {"steps": [{"op": "person name-variant", "person_id": "I1", "name": "X"}]})
    assert res["steps"][0]["error"] == "SystemExit"
