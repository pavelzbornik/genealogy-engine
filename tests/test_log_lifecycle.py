"""Append-only corrections preserve evidence and change only the selected attempt."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.__main__ import main
from engine.core import writer
from engine.core.db import connect_db, fts_search, sync_db
from engine.core.history import log_coverage
from engine.core.reports import log_report
from engine.core.storage import append_jsonl
from test_engine_bridges import _seed_family


def test_log_lifecycle(tmp_path, capsys):
    root, db = _seed_family(tmp_path)

    def cli(*args):
        assert main(["--root", root, "--db", db, "log", *args]) == 0
        return json.loads(capsys.readouterr().out)

    entry = tmp_path / "entry.json"
    entry.write_text(json.dumps({"id": "first", "text": "oldword", "date": "2000-02-01",
                                 "coverage": [{"repository": "Hill", "checked": "index", "access": "browser"}]}))
    original = tmp_path / cli("add", str(entry), "--person", "I2:searched", "--outcome", "not_found")["file"]
    before = original.read_bytes()
    entry.write_text('{"id":"second","text":"separate"}')
    cli("add", str(entry), "--same-attempt", "first")
    entry.write_text(json.dumps({"text": "newword", "outcome": "limited",
                                 "persons": [{"id": "I3", "role": "searched", "how": "id"}]}))
    args = ("fix", "first", str(entry), "--reason", "Wrong index")
    preview = cli(*args, "--dry-run")
    assert preview["id"] == "first" and preview["files"] and "newword" not in str(preview)
    assert cli("show", "first")["history"] == []
    cli(*args)
    entry.write_text('{"date":"2000-04-01","text":"finalword"}')
    cli(*args)
    shown = cli("show", "first")
    assert shown["original"]["text"] == "oldword" and shown["current"]["outcome"] == "limited"
    assert shown["history"][0]["reason"] == "Wrong index"
    assert log_coverage(root, person_id="I3")[0]["outcome"] == "limited"
    assert not log_coverage(root, person_id="I2")

    def check(cancelled):
        for force in (False, True):
            sync_db(root, db, force=force)
            con = connect_db(db, read_only=True)
            try:
                assert not fts_search(con, "oldword", "log") and not fts_search(con, "newword", "log")
                assert log_report(con, ["second"])[0]["same_attempt"] == "first"
                rows = log_report(con, ["first"])
                hits = fts_search(con, "finalword", "log")
                links = con.execute("SELECT person_id FROM search_log_persons WHERE log_id='first'").fetchall()
                if cancelled:
                    assert not rows and not hits and not links and not log_coverage(root)
                else:
                    assert rows[0]["log_date"] == "2000-04-01" and rows[0]["text"] == "finalword"
                    assert [r["entity_id"] for r in hits] == ["first"]
                    assert [r[0] for r in links] == ["I3"]
            finally:
                con.close()

    check(False)
    cancel = ("cancel", "first", "--reason", "Duplicate")
    cli(*cancel, "--dry-run")
    assert cli("show", "first") == shown
    cli(*cancel)
    check(True)
    shown = cli("show", "first")
    assert shown["current"] is None and len(shown["history"]) == 3
    assert original.read_bytes() == before
    with pytest.raises(ValueError, match="already exists"):
        writer.append_search_log(root, {"id": "first"}, db)
    with pytest.raises(ValueError, match="cancel"):
        writer.change_search_log(root, "first", {"text": "again"}, reason="Duplicate", db_path=db)


def test_log_refusals(tmp_path):
    root, db = _seed_family(tmp_path)
    path = tmp_path / writer.append_search_log(root, {"id": "item", "text": "note"}, db)["file"]
    append_jsonl(str(path), {"id": "audit", "kind": "removal", "text": "Kept"})
    before = path.read_bytes()
    for patch in ({"id": "other"}, {"unknown": 1}, {"outcome": "found"}, {"volume_id": "missing"},
                  {"record_ids": ["unknown"]}, {"persons": [{}]}, {"text": []}, {"same_attempt": "item"},
                  {"census": {"year": 1900, "place_id": "missing"}}, {}):
        with pytest.raises(ValueError):
            writer.change_search_log(root, "item", patch, reason="Correction", db_path=db)
    for target, reason in (("item", " "), ("missing", "Invalid"), ("audit", "Mistake")):
        with pytest.raises(ValueError):
            writer.change_search_log(root, target, None, reason=reason, db_path=db)
    assert before == path.read_bytes()
    writer.change_search_log(root, "item", {"text": None}, reason="Remove note", db_path=db)
    assert "text" not in writer.show_search_log(root, "item")["current"]
    append_jsonl(str(path), {"id": "item"})
    with pytest.raises(ValueError, match="ambiguous"):
        writer.change_search_log(root, "item", None, reason="Duplicate", db_path=db)


def test_nested_census_patch(tmp_path):
    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "houses", "census": {"place_id": "pl_lhota", "year": 1900,
                                                                "houses": ["8"]}}, db)
    writer.change_search_log(root, "houses", {"census": {"houses": None}}, reason="Whole village", db_path=db)
    assert writer.show_search_log(root, "houses")["current"]["census"] == {"place_id": "pl_lhota", "year": 1900}
    with pytest.raises(ValueError):
        writer.change_search_log(root, "houses", {"census": {"typo": None, "year": 1890}},
                                 reason="Wrong year", db_path=db)


@pytest.mark.parametrize("patch", [{"persons": 42}, {"coverage": [{"repository": "Hill", "checked": [],
                                                                 "access": "browser"}]},
                                   {"persons": [{"id": [], "role": "mentioned", "how": "id"}]},
                                   {"persons": [{"id": "I2", "role": "mentioned", "how": "id", "typo": 1}]}])
def test_bad_patch_leaves_note_intact(tmp_path, patch):
    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "note"}, db)
    with pytest.raises(ValueError):
        writer.change_search_log(root, "note", patch, reason="Correction", db_path=db)
    assert not writer.show_search_log(root, "note")["history"]


@pytest.mark.parametrize("audit_id", ["fs_sync_abc", "fs_profile_search_I3_0123456789abcdef01234567"])
def test_cannot_cancel_sync_audit(tmp_path, audit_id):
    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": audit_id, "text": "Sync complete"}, db)
    with pytest.raises(ValueError, match="audit"):
        writer.change_search_log(root, audit_id, None, reason="Error", db_path=db)


def test_fix_legacy_entry_with_null_volume(tmp_path):
    root, db = _seed_family(tmp_path)
    path = tmp_path / "data/log/legacy.jsonl"
    append_jsonl(str(path), {"id": "rlog_1", "volume_id": None, "text": "old"})
    writer.change_search_log(root, "rlog_1", {"text": "corrected"}, reason="Typo", db_path=db)
    assert writer.show_search_log(root, "rlog_1")["current"]["text"] == "corrected"


def test_inline_patch_and_cancel_negative_census(tmp_path):
    from engine.core.coverage import census_searches

    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "future", "date": "2099-11-02", "outcome": "limited",
                                    "persons": [{"id": "I2", "role": "searched", "how": "id"}],
                                    "census": {"year": 1900}}, db)
    cmd = ["--root", root, "--db", db, "log"]
    assert main(cmd + ["fix", "future", '{"outcome":"not_found"}', "--reason", "Read index"]) == 0
    for cancelled in (False, True):
        if cancelled:
            assert main(cmd + ["cancel", "future", "--reason", "Wrong village"]) == 0
        for force in (False, True):
            sync_db(root, db, force=force)
            con = connect_db(db, read_only=True)
            try:
                assert ("I2" in census_searches(con)) != cancelled
            finally:
                con.close()


def test_unrelated_duplicate_does_not_block_sync(tmp_path):
    root, db = _seed_family(tmp_path)
    path = tmp_path / "data/log/legacy.jsonl"
    append_jsonl(str(path), {"id": "old"})
    append_jsonl(str(path), {"id": "old", "text": "later"})
    sync_db(root, db)
    with pytest.raises(ValueError, match="ambiguous"):
        writer.show_search_log(root, "old")


@pytest.mark.parametrize("change", [{}, {"revision": 1}, {"revision": 1, "kind": "log_fix"}])
def test_malformed_log_revision(tmp_path, change):
    root, db = _seed_family(tmp_path)
    path = tmp_path / writer.append_search_log(root, {"id": "note"}, db)["file"]
    append_jsonl(str(path), dict(change, id="change", log_target="note"))
    with pytest.raises(ValueError, match="invalid log revision"):
        sync_db(root, db)


def test_an_old_entry_can_say_that_only_others_notes_were_read(tmp_path, capsys):
    """Entries from before `compiled` stand as `register`. The whole coverage list is given again, with a fitting outcome."""
    root, db = _seed_family(tmp_path)
    path = tmp_path / "data/log/legacy.jsonl"
    item = {"repository": "Hill archive", "collection": "Pedigree of a neighbour", "years": "1700-1750", "checked": "register", "access": "browser"}
    append_jsonl(str(path), {"id": "old", "date": "2000-01-01", "text": "Read the pedigree", "outcome": "not_found", "volume_id": None,
                             "persons": [{"id": "I2", "role": "searched", "how": "id"}], "coverage": [item]})
    before = path.read_bytes()
    fix = lambda patch, *more: main(["--root", root, "--db", db, "log", "fix", "old", json.dumps(patch), "--reason", "Only notes read", *more])
    compiled = {"coverage": [dict(item, checked="compiled", purpose=["birth"])]}
    assert fix(compiled) == 2 and "not_found" in capsys.readouterr().err, "nobody searched the records themselves"
    assert fix(dict(compiled, outcome="limited"), "--dry-run") == 0 and fix(dict(compiled, outcome="limited")) == 0
    assert path.read_bytes() == before, "the old line stays as it was"
    row = log_coverage(root, person_id="I2")[0]
    assert (row["checked"], row["outcome"]) == ("compiled", "limited")
    con = connect_db(db)
    try:
        stored, outcome = con.execute("SELECT coverage_json, outcome FROM search_log WHERE id='old'").fetchone()
    finally:
        con.close()
    assert json.loads(stored)[0]["checked"] == "compiled" and outcome == "limited"
