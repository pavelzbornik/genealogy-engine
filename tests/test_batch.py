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
        {"op": "record apply", "bundle": "work/bundle.json"},
        {"op": "record boxes", "record_id": "rec_b_1890", "boxes": [[0.1, 0.2, 0.5, 0.4]], "note": "acte 3"},
        {"op": "person name-variant", "person_id": "I1", "name": "Jehan Dupond", "record_id": "rec_b_1890"},
        {"op": "log add", "entry": {"date": "2026-12-05", "text": "Baptême trouvé, registre X 1890."},
         "persons": ["I1:searched"], "outcome": "found"},
    ]


def _write_bundle(root):
    with open(os.path.join(root, "work", "bundle.json"), "w", encoding="utf-8") as f:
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
    img = Path(root) / "work" / "scan.jpg"
    img.write_bytes(b"\xff\xd8\xff\xd9")
    res = run_manifest(root, {"steps": [{"op": "record media", "src": "work/scan.jpg", "record_id": "rec_none"}]})
    assert res["ok"] is False
    assert "rec_none" in res["steps"][0]["error"]
    assert not (Path(root) / "sources" / "rec_none.jpg").exists()


def test_cli_batch_reports_and_exit_codes(tmp_path, capsys):
    from engine.__main__ import main
    root = _workspace(tmp_path)
    _write_bundle(root)
    manifest = Path(root) / "work" / "manifest.json"
    manifest.write_text(json.dumps({"steps": _steps()}), encoding="utf-8")
    assert main(["--root", root, "batch", str(manifest), "--dry-run"]) == 0
    assert '"rehearsed"' in capsys.readouterr().out
    bad = Path(root) / "work" / "bad.json"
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
    steps = _steps()[:3] + [
        {"op": "person correct-event", "person_id": "I1", "event_id": "ev_b_1890",
         "changes": {"place_id": "pl_x"}},
        {"op": "research event", "entry": {"kind": "dalsi_krok", "item_ids": ["q1"], "next_step": "Read the 1890 register."}},
    ]
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is True, res
    rows = open(os.path.join(root, "data", "research", "events.jsonl"), encoding="utf-8").read()
    assert "Read the 1890 register." in rows



def test_unhashable_op_and_wrong_file_type_are_manifest_errors(tmp_path):
    root = _workspace(tmp_path)
    (Path(root) / "work" / "boxes.json").write_text("[[0.1, 0.2, 0.5, 0.4]]", encoding="utf-8")
    with pytest.raises(ManifestError) as exc:
        run_manifest(root, {"steps": [{"op": ["log add"]},
                                      {"op": "record boxes", "record_id": "r", "entry": "work/boxes.json"}]})
    assert "step 1" in str(exc.value) and "step 2" in str(exc.value)


@pytest.mark.skipif(not (__import__("shutil").which("magick") or __import__("shutil").which("convert")),
                    reason="ImageMagick not installed")
def test_record_media_step_writes_images_only_on_real_run(tmp_path):
    import subprocess
    root = _workspace(tmp_path)
    _write_bundle(root)
    img = Path(root) / "work" / "scan.jpg"
    magick = __import__("shutil").which("magick") or __import__("shutil").which("convert")
    subprocess.run([magick, "-size", "40x30", "xc:white", str(img)], check=True)
    steps = _steps()[:3] + [{"op": "record media", "src": "work/scan.jpg", "record_id": "rec_b_1890",
                             "crop": "0.1,0.1,0.9,0.9"}]
    res = run_manifest(root, {"steps": steps}, dry_run=True)
    assert res["ok"] and not (Path(root) / "sources" / "rec_b_1890.jpg").exists()
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] and (Path(root) / "sources" / "rec_b_1890.jpg").exists()
    assert (Path(root) / "crops" / "rec_b_1890.jpg").exists()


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


def test_batch_cli_parity(tmp_path, capsys):
    from engine.__main__ import main
    from engine.core.writer import show_search_log

    root = _workspace(tmp_path)
    _write_bundle(root)
    steps = _steps()[:4] + [
        {"op": "record update", "record_id": "rec_b_1890", "patch": {"summary": "New reading"}},
        {"op": "record boxes", "record_id": "rec_b_1890", "clear": True},
        {"op": "person link-record", "person_id": "I1", "record_id": "rec_b_1890"},
        {"op": "event update", "event_id": "ev_b_1890", "entry": {"detail": "Index"}},
        {"op": "person set-occupation", "event_id": "ev_b_1890", "person_id": "I1", "occupation": "Weaver"},
        {"op": "log add", "entry": {"id": "search1", "text": "First"}},
        {"op": "log fix", "log_id": "search1", "patch": {"text": "Second"}, "reason": "Correction"},
        {"op": "case new", "case_id": "C", "subject": "Index"},
        {"op": "case candidate", "case_id": "C", "candidate_id": "pair"},
        {"op": "case task", "case_id": "C", "candidate_id": "pair", "layer": 1, "description": "Check"},
        {"op": "case done", "case_id": "C", "task_id": "t1"},
        {"op": "research source set", "id": "S", "entry": {"name": "Hall"}},
        {"op": "research add", "entry": {"id": "Q", "title": "Index"}},
        {"op": "research request set", "id": "R", "entry": {"source_id": "S", "item_ids": ["Q"]}},
        {"op": "research item archive", "id": "Q"},
        {"op": "research item reopen", "id": "Q"},
    ]
    before = _data_digest(root)
    preview = run_manifest(root, steps, dry_run=True)
    assert preview["ok"], preview["steps"][-1]
    assert before == _data_digest(root)
    result = run_manifest(root, steps)
    assert result["ok"], result
    assert "boxes" not in _records(root)["rec_b_1890"]
    assert _records(root)["rec_b_1890"]["summary"] == "New reading"
    assert show_search_log(root, "search1")["current"]["text"] == "Second"
    assert main(["--root", root, "case", "show", "C"]) == 0
    assert json.loads(capsys.readouterr().out)["tasks"][0]["done"]
    assert main(["--root", root, "event", "show", "ev_b_1890"]) == 0
    event = json.loads(capsys.readouterr().out)
    assert event["detail"] == "Index" and event["participants"][0]["occupation"] == "Weaver"
    target = result["steps"][-1]["result"]["id"]
    fix = {"op": "research fix", "event_id": target, "entry": {"cancel": True}}
    assert run_manifest(root, [fix])["steps"][0]["result"]["corrects"] == target


@pytest.mark.parametrize("bad, error", [
    ({"op": "person remove", "person_id": "I1", "reason": "Duplicate"}, "root"),
    ({"op": "registry remove", "kind": "places", "id": "pl_x"}, "ev_b_1890"),
    ({"op": "record update", "record_id": "rec_b_1890", "patch": {"unknown": 1}}, "record patch"),
    ({"op": "research add", "entry": {"id": "Q", "title": "a@example.org", "public": True}}, "sensitive"),
    ({"op": "case task", "case_id": "C", "candidate_id": "missing", "layer": 1, "description": "Check"}, "missing"),
])
def test_rejected_lifecycle_batch_preserves_workspace(tmp_path, bad, error):
    root = _workspace(tmp_path)
    _write_bundle(root)
    before = _data_digest(root), (Path(root) / "project.json").read_bytes()
    steps = _steps() + [{"op": "case new", "case_id": "C", "subject": "Index"}, bad]
    report = run_manifest(root, steps)
    assert not report["ok"] and error in report["steps"][-1]["error"].lower()
    assert before == (_data_digest(root), (Path(root) / "project.json").read_bytes())


@pytest.mark.parametrize("step", [
    {"op": "invites add", "name": "A"}, {"op": "invites renew", "id": "p1"},
    {"op": "record media", "record_id": "r", "remove": True},
    {"op": "record remove", "record_id": "r", "keep_media": False},
    {"op": "record remove", "record_id": "r", "keep_media": True, "cascade": "false"},
    {"op": "record boxes", "record_id": "r", "clear": True, "boxes": []},
    {"op": "log fix", "log_id": "l", "patch": None, "reason": "bad"},
    {"op": "research fix", "event_id": "", "entry": {"kind": "zalozeni"}},
    {"op": "registry upsert", "kind": "places", "id": "p", "entry": {}, "unset": "name"},
])
def test_unsafe_manifest_options(tmp_path, step):
    with pytest.raises(ManifestError):
        run_manifest(_workspace(tmp_path), [step])


def test_rehearse_removals_and_invite_privacy(tmp_path):
    from engine.core import invites
    root = _workspace(tmp_path)
    _write_bundle(root)
    invite, _ = invites.add(root, "Mae", "2026-01-01")
    scan = Path(root) / "sources" / "rec_b_1890.jpg"
    scan.parent.mkdir(exist_ok=True)
    scan.write_bytes(b"original")
    steps = _steps()[:3] + [
        {"op": "invites rename", "id": invite["id"], "name": "May"},
        {"op": "invites revoke", "id": invite["id"]},
        {"op": "record remove", "record_id": "rec_b_1890", "keep_media": True, "reason": "Duplicate"},
    ]
    before = _data_digest(root)
    assert not run_manifest(root, steps)["ok"]
    assert before == _data_digest(root)
    steps[-1]["cascade"] = True
    result = run_manifest(root, steps)
    assert result["ok"], result
    assert invite["hash"] not in json.dumps(result) and not invites.load(root)
    assert scan.read_bytes() == b"original" and "rec_b_1890" not in _records(root)


def test_batch_relationship_safeguards(tmp_path):
    from engine.core.edits import show_relationship
    root = _workspace(tmp_path)
    bundle = dict(BUNDLE, new_persons=[{"id": "I2", "full_name": "Mary May", "sex": "F"}])
    steps = _steps()[:2] + [
        {"op": "record apply", "bundle": bundle},
        {"op": "person fs-id", "assignments": {"I1": "ABCD-123", "I2": "ABCD-124"}},
        {"op": "person fs-id", "assignments": {"I1": "ABCD-124", "I2": "ABCD-123"}},
        {"op": "relationship add", "entry": {"id": "pair", "from_person_id": "I1", "to_person_id": "I2",
         "kind": "couple", "role": "marriage", "evidence": [{"record_id": "rec_b_1890", "confidence": "prob"}]}},
        {"op": "relationship add-evidence", "rel_id": "pair", "reason": "Checked original",
         "entry": {"record_id": "rec_b_1890", "replace": True, "confidence": "doc"}},
    ]
    before = _data_digest(root)
    report = run_manifest(root, steps + [{"op": "relationship remove-evidence", "rel_id": "pair",
                                          "record_id": "rec_b_1890", "reason": "Duplicate"}])
    assert report["steps"][-1]["status"] == "failed", report
    assert _data_digest(root) == before
    result = run_manifest(root, steps)
    assert result["ok"], result
    assert show_relationship(root, "pair")["evidence"][0]["confidence"] == "doc"


@pytest.mark.parametrize("step", [
    {"op": "case new", "case_id": "C", "subject": ["bad"]},
    {"op": "case candidate", "case_id": "C", "candidate_id": "c", "label": 3},
    {"op": "case detach", "case_id": "C", "target": "anchor", "record_id": "r", "occurrence": True},
    {"op": "person set-name", "person_id": "I1", "surname": "May", "keep_variant": "false"},
    {"op": "surname names", "line": "a", "names": "May"},
    {"op": "surname origin", "line": "a", "text": "Spring", "sources": [1]},
    {"op": "surname import fr-insee", "dep": "d", "nat": "n", "lines": []},
    {"op": "surname import cz-mvcr", "obec": 1, "dnar": "d"},
    {"op": "surname remove", "line": 1},
])
def test_manifest_matches_cli_scalar_types(tmp_path, step):
    with pytest.raises(ManifestError):
        run_manifest(_workspace(tmp_path), [step])


def test_person_report_after_batch(tmp_path, capsys):
    from engine.__main__ import main

    root = _workspace(tmp_path)
    _write_bundle(root)
    steps = _steps()[:3] + [
        {"op": "person link-record", "person_id": "I1", "record_id": "rec_b_1890"},
        {"op": "person living", "person_id": "I1", "living": False},
        {"op": "person unnamed-parent", "person_id": "I1", "record_id": "rec_b_1890", "role": "mother"},
    ]
    assert run_manifest(root, steps)["ok"]
    assert main(["--root", root, "report", "person", "I1", "--json"]) == 0
    person = json.loads(capsys.readouterr().out)[0]
    assert person["living_override"] == 0
    assert json.loads(person["extra_json"])["unnamed_parents"]["mother"]["record_id"] == "rec_b_1890"
    assert "rec_b_1890" in {r["id"] for r in person["records"]}
    assert read_json(os.path.join(root, "data", "legacy_record_links.json"))[0]["person_id"] == "I1"


def test_batch_syncs_once_per_deferred_run(tmp_path, monkeypatch):
    from engine.core import db as db_mod, edits, research, surnames, write_checks
    from engine.core.db import connect_db, default_db_path

    root = _workspace(tmp_path)
    _write_bundle(root)
    calls = []
    real_sync = db_mod.sync_db

    def counted(ws_root, *args, **kwargs):
        calls.append(ws_root)
        return real_sync(ws_root, *args, **kwargs)

    for mod in (db_mod, edits, research, surnames, write_checks):
        monkeypatch.setattr(mod, "sync_db", counted, raising=False)

    steps = [
        {"op": "registry upsert", "kind": "volumes", "id": "vol_x_1890",
         "entry": {"archive": "AD38", "portal": "iiif", "title": "X BMS 1890", "url": ""}},
        {"op": "registry upsert", "kind": "places", "id": "pl_x",
         "entry": {"name": "X", "country": "FR", "jurisdictions": []}},
        {"op": "registry upsert", "kind": "places", "id": "pl_y",
         "entry": {"name": "Y", "country": "FR", "jurisdictions": []}},
        {"op": "registry upsert", "kind": "places", "id": "pl_z",
         "entry": {"name": "Z", "country": "FR", "jurisdictions": []}},
        {"op": "registry upsert", "kind": "places", "id": "pl_w",
         "entry": {"name": "W", "country": "FR", "jurisdictions": []}},
        {"op": "record apply", "bundle": "work/bundle.json"},
        {"op": "record boxes", "record_id": "rec_b_1890", "boxes": [[0.1, 0.2, 0.5, 0.4]], "note": "acte 3"},
        {"op": "person name-variant", "person_id": "I1", "name": "Jehan Dupond", "record_id": "rec_b_1890"},
        {"op": "person name-variant", "person_id": "I1", "name": "Jean Dupond", "record_id": "rec_b_1890"},
        {"op": "research add", "entry": {"id": "q1", "title": "Check index 1"}},
        {"op": "research add", "entry": {"id": "q2", "title": "Check index 2"}},
    ]
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is True, res
    # On real apply: 1 flush for the 5 registry upserts + 1 flush for the 5 trailing steps
    # (record apply syncs itself directly, which isn't monkeypatched in writer.py).
    real_calls = [c for c in calls if c == os.path.abspath(root)]
    scratch_calls = [c for c in calls if c != os.path.abspath(root)]
    assert len(real_calls) == 2, f"expected 2 real-run flushes, got {len(real_calls)}"
    assert len(scratch_calls) <= 3, f"expected <=3 scratch syncs, got {len(scratch_calls)}"

    con = connect_db(default_db_path(root), read_only=True)
    try:
        places = {r[0] for r in con.execute("SELECT id FROM places")}
        assert {"pl_x", "pl_y", "pl_z", "pl_w"}.issubset(places)
        items = {r[0] for r in con.execute("SELECT id FROM research_items")}
        assert {"q1", "q2"}.issubset(items)
    finally:
        con.close()


def test_batch_deferred_run_rejects_bad_registry_field_type_in_rehearsal(tmp_path):
    root = _workspace(tmp_path)
    before = _data_digest(root)
    steps = [
        {"op": "registry upsert", "kind": "places", "id": "pl_good",
         "entry": {"name": "Good", "country": "FR", "jurisdictions": []}},
        {"op": "registry upsert", "kind": "places", "id": "pl_bad",
         "entry": {"name": "Bad", "country": "FR", "lat": {"not": "a number"}, "jurisdictions": []}},
        {"op": "registry upsert", "kind": "places", "id": "pl_after",
         "entry": {"name": "After", "country": "FR", "jurisdictions": []}},
    ]
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is False
    assert _data_digest(root) == before
    assert [s["status"] for s in res["steps"]] == ["rehearsed", "failed", "not run"]
    assert "Invalid field type" in res["steps"][1]["error"]


def test_batch_deferred_run_flushes_written_steps_when_real_run_fails_mid_run(tmp_path, monkeypatch):
    from engine.core import batch
    from engine.core.db import connect_db, default_db_path

    root = _workspace(tmp_path)
    steps = [
        {"op": "registry upsert", "kind": "places", "id": f"pl_{i}",
         "entry": {"name": f"Place {i}", "country": "FR", "jurisdictions": []}}
        for i in range(4)
    ]
    real_step = batch._run_step

    def fail_third(where, db_path, step):
        if where == os.path.abspath(root) and step["id"] == "pl_2":
            raise RuntimeError("disk hiccup")
        return real_step(where, db_path, step)

    monkeypatch.setattr(batch, "_run_step", fail_third)
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is False
    assert [s["status"] for s in res["steps"]] == ["applied", "applied", "failed", "not run"]
    assert "Steps 1-2 were written" in res["message"]
    con = connect_db(default_db_path(root), read_only=True)
    try:
        places = {r[0] for r in con.execute("SELECT id FROM places")}
        assert {"pl_0", "pl_1"}.issubset(places)
        assert "pl_2" not in places
    finally:
        con.close()


def test_batch_deferred_run_reports_sync_warning_on_real_flush_error(tmp_path, monkeypatch):
    from engine.core import db as db_mod

    root = _workspace(tmp_path)
    steps = [
        {"op": "registry upsert", "kind": "places", "id": f"pl_{i}",
         "entry": {"name": f"Place {i}", "country": "FR", "jurisdictions": []}}
        for i in range(3)
    ]
    real_sync = db_mod.sync_db

    def fail_real_sync(ws_root, *args, **kwargs):
        if ws_root == os.path.abspath(root):
            raise RuntimeError("sqlite busy")
        return real_sync(ws_root, *args, **kwargs)

    monkeypatch.setattr(db_mod, "sync_db", fail_real_sync)
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is True
    assert "sqlite busy" in res["steps"][-1].get("warning", "")
    assert set(read_json(os.path.join(root, "data", "places.json"), {})) >= {"pl_0", "pl_1", "pl_2"}


def test_batch_strict_soft_before_hard_only_and_unchecked_keeps_boundaries(tmp_path):
    from engine.core.edits import upsert_registry

    root = _workspace(tmp_path)
    _write_bundle(root)
    assert run_manifest(root, {"steps": _steps()[:3]})["ok"]
    upsert_registry(root, "volumes", "vol_other", {"archive": "AD38", "portal": "iiif", "title": "Other BMS 1890"})

    # Step 1 (strict-soft, harmless) followed by Step 2 (hard-only registry upsert introducing a soft mismatch):
    # registry upsert allows soft findings, so the batch must succeed.
    ok_steps = [
        {"op": "record update", "record_id": "rec_b_1890", "patch": {"summary": "Updated summary."}},
        {"op": "registry upsert", "kind": "places", "id": "pl_x",
         "entry": {"jurisdictions": [{"kind": "parish", "name": "Other Parish", "volume_ids": ["vol_other"]}]}},
    ]
    res = run_manifest(root, {"steps": ok_steps})
    assert res["ok"] is True, res

    # Now add a database record on vol_x_1890; switching its kind to "baptism" creates a NEW soft mismatch.
    db_bundle = {
        "record": {"id": "rec_db_1890", "volume_id": "vol_x_1890", "kind": "database", "date": "1890-03-02",
                   "title": "Database extract", "summary": "Extract."},
        "events": [{"id": "ev_db_1890", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I1", "role": "principal"}]}],
    }
    assert run_manifest(root, {"steps": [{"op": "record apply", "bundle": db_bundle}]})["ok"]

    # Step 1 (strict-soft, introduces soft violation) followed by Step 2 (unchecked name-variant):
    # failure must be reported on Step 1 (index 0), not the innocent Step 2.
    bad_steps = [
        {"op": "record update", "record_id": "rec_db_1890", "patch": {"kind": "baptism"}},
        {"op": "person name-variant", "person_id": "I1", "name": "Jehan"},
    ]
    bad = run_manifest(root, {"steps": bad_steps})
    assert bad["ok"] is False
    assert [s["status"] for s in bad["steps"]] == ["failed", "not run"]
    assert "New soft violations" in bad["steps"][0]["error"]


def test_batch_deferred_allow_soft_does_not_bypass_record_update_soft_check(tmp_path):
    from engine.core.edits import upsert_registry

    root = _workspace(tmp_path)
    upsert_registry(root, "volumes", "vol_x_1890", {"archive": "AD38", "portal": "iiif", "title": "X BMS 1890"})
    upsert_registry(root, "volumes", "vol_other", {"archive": "AD38", "portal": "iiif", "title": "Other BMS 1890"})
    upsert_registry(root, "places", "pl_x", {
        "name": "X", "country": "FR",
        "jurisdictions": [{"kind": "parish", "name": "Other Parish", "volume_ids": ["vol_other"]}],
    })
    db_bundle = {
        "record": {"id": "rec_db_1890", "volume_id": "vol_x_1890", "kind": "database", "date": "1890-03-02",
                   "title": "Database extract", "summary": "Extract."},
        "events": [{"id": "ev_db_1890", "kind": "baptism", "date": "1890-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I1", "role": "principal"}]}],
    }
    assert run_manifest(root, {"steps": [{"op": "record apply", "bundle": db_bundle}]})["ok"]

    steps = [
        {"op": "person correct-event", "person_id": "I1", "event_id": "ev_db_1890",
         "changes": {"detail": "Checked"}, "allow_soft": True},
        {"op": "record update", "record_id": "rec_db_1890", "patch": {"kind": "baptism"}},
    ]
    res = run_manifest(root, {"steps": steps})
    assert res["ok"] is False
    assert res["steps"][1]["status"] == "failed"
    assert "New soft violations" in res["steps"][1]["error"]


def test_upsert_registry_non_list_jurisdictions_raises_value_error(tmp_path):
    from engine.core.edits import upsert_registry

    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="jurisdictions must be a list"):
        upsert_registry(root, "places", "pl_bad_jur", {"name": "Bad", "country": "FR", "jurisdictions": 42})



