"""Inspect and patch one canonical record without replacing its evidence."""
import json
import sqlite3
from pathlib import Path

import pytest

from test_record_apply_checks import _baptism, _workspace

from engine.__main__ import build_parser, main
from engine.core.db import default_db_path
from engine.core.edits import upsert_registry
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle


@pytest.fixture(autouse=True)
def _record_parser(monkeypatch):
    """Build once per test. Each main() call still parses its own arguments."""
    parser = build_parser()
    monkeypatch.setattr("engine.__main__.build_parser", lambda: parser)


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


def test_summary_edit_with_secondary_citation(tmp_path):
    root, path = _seed(tmp_path)
    apply_record_bundle(root, _baptism("rec_2", {"id": "P2", "full_name": "Jean Roux", "sex": "M"}, year="1800"))
    cmd = ["--root", root]
    assert main(cmd + ["person", "add-evidence", "P2", "ev_rec_2", '{"record_id":"rec_1","confidence":"doc"}']) == 0
    update = cmd + ["record", "update", "rec_1"]
    assert main(update + ['{"summary":"Corrected"}']) == 0
    assert read_json(path)["rec_1"]["summary"] == "Corrected"
    assert main(update + ['{"date":"1772-03-03"}']) == 0
    assert main(update + ['{"date":"1800-03-02"}']) == 2


def test_legacy_transcription_noop_and_clear(tmp_path):
    root, path = _seed(tmp_path)
    records = read_json(path)
    records["rec_1"].update(transcription="Legacy", extraction_verified="2026-01-01")
    write_json_atomic(path, records)
    update = ["--root", root, "record", "update", "rec_1"]
    assert main(update + ['{"transcription":"Legacy"}']) == 0
    assert read_json(path) == records
    assert main(update + ['{"transcription":{"orig":null}}']) == 0
    assert "transcription" not in read_json(path)["rec_1"]


def test_clear_boxes_and_remove_media(tmp_path, capsys):
    from test_remove import _git_commit

    root, path = _seed(tmp_path)
    cmd = ["--root", root, "record"]
    rec = read_json(path)["rec_1"]
    boxes = cmd + ["boxes", "rec_1"]
    assert main(boxes + ['{"boxes":[[0,0,1,1]],"note":"margin"}']) == 0
    before = _files(root)
    assert main(boxes + ["--clear", "--dry-run"]) == 0 and _files(root) == before
    assert main(boxes + ["--clear", "{}"]) == 2 and _files(root) == before
    assert main(boxes + ["--clear", "--reason", "wrong page"]) == 0
    assert read_json(path)["rec_1"] == rec

    scan, crop, other = [Path(root, rel) for rel in ("sources/rec_1.jpg", "vyrezy/rec_1.jpg", "sources/rec_10.jpg")]
    for item in (scan, crop, other):
        item.parent.mkdir(exist_ok=True)
        item.write_bytes(b"scan")
    _git_commit(root)
    media = cmd + ["media", "rec_1"]
    remove = media + ["--remove", "--reason", "wrong scan"]
    capsys.readouterr()
    assert main(cmd + ["show", "rec_1", "--media"]) == 0
    assert sorted(json.loads(capsys.readouterr().out)["media"]) == ["sources/rec_1.jpg", "vyrezy/rec_1.jpg"]
    before = _files(root)
    scan.write_bytes(b"new")
    assert main(remove + ["--dry-run"]) == 0
    assert "sources/rec_1.jpg" in str(json.loads(capsys.readouterr().out)["blockers"])
    assert main(remove) == 2
    assert scan.read_bytes() == b"new" and crop.exists() and _files(root) == before
    scan.write_bytes(b"scan")
    assert main(remove + ["--dry-run"]) == 0 and scan.exists() and crop.exists() and _files(root) == before
    assert main(remove) == 0
    assert not scan.exists() and not crop.exists() and other.read_bytes() == b"scan"
    assert read_json(path)["rec_1"] == rec


def test_media_refuses_untracked_and_symlink(tmp_path):
    root, _ = _seed(tmp_path)
    scan = Path(root, "sources/rec_1.jpg")
    scan.parent.mkdir(exist_ok=True)
    scan.write_bytes(b"original")
    cmd = ["--root", root, "record", "media", "--remove", "rec_1", "--reason", "mistake"]
    assert main(cmd) == 2 and scan.read_bytes() == b"original"
    other = scan.rename(tmp_path / "other.jpg")
    scan.symlink_to(other)
    assert main(cmd) == 2 and scan.is_symlink() and other.read_bytes() == b"original"


def test_media_hidden_git_change_and_log_failure(tmp_path, monkeypatch):
    import subprocess
    from test_remove import _git_commit

    root, _ = _seed(tmp_path)
    scan = Path(root, "sources/rec_1.jpg")
    scan.parent.mkdir(exist_ok=True)
    scan.write_bytes(b"original")
    _git_commit(root)
    subprocess.run(["git", "-C", root, "update-index", "--assume-unchanged", "sources/rec_1.jpg"], check=True)
    cmd = ["--root", root, "record", "media", "--remove", "rec_1"]
    scan.write_bytes(b"modified")
    assert main(cmd) == 2 and scan.read_bytes() == b"modified"

    def fail(*args):
        raise OSError("log unavailable")

    monkeypatch.setattr("engine.core.edits.append_jsonl", fail)
    scan.write_bytes(b"original")
    assert main(cmd) == 2 and scan.read_bytes() == b"original"


def test_exception_roundtrip(tmp_path, capsys):
    root, _ = _seed(tmp_path)
    path = CanonicalStore(root).exceptions_path()
    entry = {"id": "exc_one", "rule_id": "age_not_extracted", "entity_ids": ["rec_1", "23"],
             "record_id": "rec_1", "reason": "margin", "approved_at": "2020-03-01"}
    conflict = {"id": "exc_two", "rule_id": "cross_record_name", "entity_ids": ["P1", "forms:abc"]}
    write_json_atomic(path, {"exc_one": entry, "exc_two": conflict})
    cmd = ["--root", root, "exception"]
    assert main(cmd + ["list"]) == 0
    assert {row["id"] for row in json.loads(capsys.readouterr().out)} == {"exc_one", "exc_two"}
    assert main(cmd + ["show", "exc_one"]) == 0
    assert json.loads(capsys.readouterr().out) == entry
    before = _files(root)
    update = cmd + ["update", "exc_one"]
    for patch in ({"reason": ""}, {"record_id": "bad"}, {"entity_ids": ["P1"]},
                  {"rule_id": "cross_record_name"}, {"id": "another"}, {"reason": None}):
        assert main(update + [json.dumps(patch)]) == 2
    assert main(cmd + ["update", "exc_two", '{"reason":"test"}']) == 2
    assert main(cmd + ["remove", "exc_two", "--reason", "test"]) == 2
    assert "accept-conflict" in capsys.readouterr().err
    patch = '{"reason":"private correction","record_id":null}'
    assert main(update + [patch, "--dry-run"]) == 0
    assert "private correction" not in capsys.readouterr().out
    assert _files(root) == before
    assert main(update + [patch]) == 0
    entry.pop("record_id")
    assert read_json(path) == {"exc_one": dict(entry, reason="private correction"), "exc_two": conflict}
    remove = cmd + ["remove", "exc_one", "--reason", "corrected"]
    before = _files(root)
    assert main(remove + ["--dry-run"]) == 0 and _files(root) == before
    assert main(remove) == 0 and read_json(path) == {"exc_two": conflict}
    write_json_atomic(path, [entry, entry])
    before = _files(root)
    assert main(remove) == 2 and _files(root) == before


def test_exception_removal_rechecks_soft_rule(tmp_path):
    from engine.core.calendars import parse_date

    root, _ = _seed(tmp_path)
    store = CanonicalStore(root)
    path = next(p for p in Path(root, "data/events").glob("*/*.json") if "ev_rec_1" in read_json(p))
    events = read_json(path)
    events["ev_birth"] = dict(events["ev_rec_1"], id="ev_birth", kind="birth", date=parse_date("1772-03-03"))
    write_json_atomic(str(path), events)
    write_json_atomic(store.exceptions_path(), [{"id": "exc_birth", "rule_id": "baptism_before_birth",
                                                 "entity_ids": ["P1", "ev_birth", "ev_rec_1"], "reason": "digits"}])
    cmd = ["--root", root, "exception", "remove", "exc_birth", "--reason", "recheck"]
    before = _files(root)
    assert main(cmd) == 2 and _files(root) == before
    assert main(cmd + ["--allow-soft"]) == 0 and read_json(store.exceptions_path()) == []
    with sqlite3.connect(default_db_path(root)) as con:
        assert con.execute("SELECT exception_id FROM reasoner_findings WHERE rule_id='baptism_before_birth'"
                           ).fetchall() == [(None,)]


def test_media_save_keeps_contrast_argument_order(tmp_path, monkeypatch):
    from unittest.mock import Mock

    root, _ = _seed(tmp_path)
    save = Mock(return_value={})
    monkeypatch.setattr("engine.adapters.common.crop.save_record_media", save)
    for args in (["scan.jpg", "--contrast", "rec_1"], ["scan.jpg", "rec_1", "--contrast"],
                 ["--kontrast", "scan.jpg", "rec_1"]):
        assert main(["--root", root, "record", "media", *args]) == 0
        save.assert_called_once_with(root, "scan.jpg", "rec_1", crop=None, contrast=True)
        save.reset_mock()


def test_exception_refuses_malformed_rule(tmp_path, capsys):
    root, _ = _seed(tmp_path)
    for entry in ({"id": "exc"}, {"id": "exc", "rule_id": 42}):
        write_json_atomic(CanonicalStore(root).exceptions_path(), [entry])
        before = _files(root)
        assert main(["--root", root, "exception", "remove", "exc", "--reason", "wrong"]) == 2
        assert "Invalid rule" in capsys.readouterr().err and _files(root) == before
