"""Inspect and patch one canonical record without replacing its evidence."""
import json
import sqlite3
from pathlib import Path

from test_record_apply_checks import _baptism, _workspace

from engine.__main__ import main
from engine.core.db import default_db_path
from engine.core.edits import upsert_registry
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle


def _seed(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Anne Bourne", "sex": "F"},
                      reading_confidence="uncertain", reading_review="reviewed", url="https://example.org",
                      transcription={"orig": "Le deux mars", "translation": "March 2", "orig_lang": "fr"})
    apply_record_bundle(root, bundle)
    return root, Path(CanonicalStore(root).record_shard_path("vol_x"))


def _files(root):
    return {p: p.read_bytes() for p in (Path(root) / "data").rglob("*") if p.is_file()}


def test_record_show_update_roundtrip(tmp_path, capsys):
    root, path = _seed(tmp_path)
    rec = read_json(path)["rec_1"]
    cmd = ["--root", root, "record"]
    assert main(cmd + ["show", "rec_1"]) == 0
    assert json.loads(capsys.readouterr().out) == rec
    before = _files(root)
    update = cmd + ["update", "rec_1"]
    patch = '{"summary":"Corrected reading"}'
    assert main(update + [patch, "--dry-run"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["changed"] == ["summary"] and preview["dry_run"]
    assert preview["file"] == "data/records/vol_x.json" and "Corrected reading" not in str(preview)
    assert _files(root) == before
    assert main(update + [patch]) == 0
    assert "Corrected reading" not in capsys.readouterr().out
    assert read_json(path)["rec_1"] == dict(rec, summary="Corrected reading")
    assert _files(root) == {**before, path: path.read_bytes()}
    with sqlite3.connect(default_db_path(root)) as con:
        assert con.execute("SELECT summary, reading_confidence, reading_review FROM records WHERE id='rec_1'"
                           ).fetchone() == ("Corrected reading", "uncertain", "reviewed")
        assert con.execute("SELECT event_id FROM event_evidence WHERE record_id='rec_1'").fetchall() == [("ev_rec_1",)]
    changes = tmp_path / "patch.json"
    write_json_atomic(str(changes), {"url": None, "scan": "17", "date": "1772-03-03", "transcription": "Trois"})
    assert main(update + [str(changes)]) == 0
    edited = read_json(path)["rec_1"]
    assert "url" not in edited and edited["scan"] == "17" and edited["date"]["iso"] == "1772-03-03"
    assert edited["transcription"] == dict(rec["transcription"], orig="Trois")
    assert main(update + ['{"transcription":{"translation":null}}']) == 0
    assert read_json(path)["rec_1"]["transcription"] == {"orig": "Trois", "orig_lang": "fr"}


def test_record_patch_refusals(tmp_path, capsys):
    root, path = _seed(tmp_path)
    upsert_registry(root, "volumes", "vol_y", {"title": "Y"})
    cmd = ["--root", root, "record"]
    before = _files(root)
    for patch in ([], {}, {"id": "other"}, {"unknown": 1}, {"kind": None}, {"kind": "bogus"},
                  {"date": "1772-02-31"}, {"date": "1800-01-01"}, {"title": []}, {"volume_id": "missing"},
                  {"transcription": {"typo": "x"}}, {"transcription": {"orig": 42}},
                  {"summary": "Private text", "volume_id": "vol_y"}):
        assert main(cmd + ["update", "rec_1", json.dumps(patch)]) == 2
        err = capsys.readouterr().err
        assert err and "Private text" not in err
        if isinstance(patch, dict) and patch.get("volume_id") == "vol_y":
            assert "ev_rec_1" in err and "vol_x.json" in err
    assert _files(root) == before
    assert main(cmd + ["show", "missing"]) == 2
    write_json_atomic(CanonicalStore(root).record_shard_path("vol_y"), read_json(path))
    before = _files(root)
    for args in (["show", "rec_1"], ["update", "rec_1", '{"title":"X"}']):
        assert main(cmd + args) == 2
        assert "ambiguous" in capsys.readouterr().err.lower()
    assert _files(root) == before


def test_transcription_correction_invalidates_verification(tmp_path, capsys):
    root, path = _seed(tmp_path)
    cmd = ["--root", root, "record"]
    assert main(cmd + ["verify", "rec_1"]) == 0
    assert main(cmd + ["update", "rec_1", '{"summary":"New summary"}']) == 0
    assert read_json(path)["rec_1"]["extraction_verified"]
    capsys.readouterr()
    assert main(cmd + ["update", "rec_1", '{"transcription":null}']) == 0
    assert "extraction_verified" in json.loads(capsys.readouterr().out)["changed"]
    rec = read_json(path)["rec_1"]
    assert "extraction_verified" not in rec and "transcription" not in rec
