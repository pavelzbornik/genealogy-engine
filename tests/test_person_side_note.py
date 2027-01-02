"""Correct the text of a SIDE card (`side_notes`) and its copies on relatives (`side_text`) in one logged edit."""
from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core import edits
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import edit_side_note
from engine.core.history import current_logs
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.database.logs import INTERNAL_LOG_KINDS

TEXT = "Dorothy married the son of Thomas Millar (?) of Oakham."
FIXED = "Dorothy married the son of Thomas Walker (?) of Oakham."
REASON = "Reread the marriage record"


@pytest.fixture
def root(tmp_path):
    ws = str(tmp_path / "ws")
    init_workspace(ws, project_id="ws", name="WS", locale="en", root_name="John Example", root_sex="M",
                   root_birth_year=1890)
    card = {"name": "The Example family", "text": TEXT, "st": "doc", "kind": "children", "records": ["rec_1"]}
    other = {"name": "Uncle", "text": "Thomas Millar (?) again.", "st": "doc", "kind": "person", "records": []}
    _put(ws, "I1", side_notes=[dict(card, linked=["I2", "I3"]), dict(other, linked=[])])
    for pid in ("I2", "I3"):
        _put(ws, pid, side_text=[dict(card, anchor_id="I1")])
    return ws


def _put(root, pid, **fields):
    path = CanonicalStore(root).person_shard_path(pid)
    persons = read_json(path, {})
    persons.setdefault(pid, {"id": pid, "full_name": "Person " + pid, "given_name": "Person", "surname": pid, "sex": "U",
                             "slug": "person-" + pid.lower()}).update(fields)
    write_json_atomic(path, persons)


def _person(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid]


def _texts(root):
    return [_person(root, "I1")["side_notes"][0]["text"]] + [_person(root, p)["side_text"][0]["text"] for p in ("I2", "I3")]


@pytest.mark.parametrize("pid", ["I1", "I3"])
def test_the_card_and_every_copy_change_together(root, pid):
    """From the card's own person, or from a relative who shows a copy."""
    res = edit_side_note(root, pid, "Thomas Millar (?) of", "Thomas Walker (?) of", REASON)
    assert _texts(root) == [FIXED] * 3
    assert (res["anchor_id"], res["card"], res["persons"]) == ("I1", "The Example family", ["I1", "I2", "I3"])
    assert _person(root, "I1")["side_notes"][1]["text"] == "Thomas Millar (?) again."
    entry = next(e for _, e in current_logs(root) if e["id"] == res["log_id"])
    assert entry["kind"] == "side_note_correction" and entry["record_ids"] == ["rec_1"]
    assert [p["id"] for p in entry["persons"]] == ["I1", "I2", "I3"]
    assert all(part in entry["text"] for part in ("Thomas Millar (?) of", "Thomas Walker (?) of", REASON))


def test_an_ambiguous_card_needs_its_name(root):
    with pytest.raises(ValueError, match="The Example family.*Uncle"):
        edit_side_note(root, "I1", "Thomas Millar", "Thomas Walker", REASON)
    edit_side_note(root, "I1", "Thomas Millar", "Thomas Walker", REASON, card="The Example family")
    assert _texts(root) == [FIXED] * 3


@pytest.mark.parametrize("pid,old,new,reason,message", [
    ("I9", "Millar", "Walker", REASON, "Unknown person"),
    ("I2", "Smith", "Walker", REASON, "No SIDE card"),
    ("I2", "o", "Walker", REASON, "times"),
    ("I2", " ", "Walker", REASON, "old"),
    ("I2", "Millar", "Millar", REASON, "same"),
    ("I2", "Millar", None, REASON, "new"),
    ("I2", TEXT, "", REASON, "empty"),
    ("I2", "Millar", "Walker", " ", "reason"),
])
def test_bad_edits_change_nothing(root, pid, old, new, reason, message):
    with pytest.raises(ValueError, match=message):
        edit_side_note(root, pid, old, new, reason)
    assert _texts(root) == [TEXT] * 3


def test_a_copy_that_reads_differently_is_reported(root):
    copy = dict(_person(root, "I3")["side_text"][0], text="An older wording.")
    _put(root, "I3", side_text=[copy])
    res = edit_side_note(root, "I1", "Millar (?) of", "Walker (?) of", REASON)
    assert _texts(root) == [FIXED, FIXED, "An older wording."]
    assert res["persons"] == ["I1", "I2"] and "I3" in res["warnings"][0]


def test_two_cards_of_one_name_are_refused(root):
    """Copies name their card only by its holder and title, so an edit could reach the wrong card's copies."""
    first = _person(root, "I1")["side_notes"][0]
    _put(root, "I1", side_notes=[first, dict(first, text="Thomas Millar (?) of Oakham too.", linked=[])])
    with pytest.raises(ValueError, match="two or more cards"):
        edit_side_note(root, "I2", "Millar (?) of", "Walker (?) of", REASON)
    assert _texts(root) == [TEXT] * 3


def test_cli_dry_run_then_write_then_batch(root, capsys):
    argv = ["--root", root, "person", "side-note", "I1", "--old", "Millar (?) of", "--new", "Walker (?) of",
            "--reason", REASON]
    assert main(argv + ["--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    assert _texts(root) == [TEXT] * 3 and not [e for _, e in current_logs(root) if e.get("kind") == "side_note_correction"]
    assert main(argv) == 0
    assert _texts(root) == [FIXED] * 3
    res = run_manifest(root, {"steps": [{"op": "person side-note", "person_id": "I2", "old": "Walker", "new": "Millar",
                                         "reason": "Back"}]})
    assert res["ok"], res
    assert _texts(root) == [TEXT] * 3


def _titles(root):
    return [_person(root, "I1")["side_notes"][0]["name"]] + [_person(root, p)["side_text"][0]["name"] for p in ("I2", "I3")]


OLD_TITLE, NEW_TITLE = "The Example family", "The Sample family"


@pytest.mark.parametrize("pid", ["I1", "I3"])
def test_a_rename_reaches_the_card_and_every_copy(root, pid):
    res = edit_side_note(root, pid, reason=REASON, card=OLD_TITLE, rename=f" {NEW_TITLE} ")
    assert _titles(root) == [NEW_TITLE] * 3 and _texts(root) == [TEXT] * 3
    assert _person(root, "I1")["side_notes"][1]["name"] == "Uncle"
    assert (res["anchor_id"], res["card"], res["rename"], res["persons"]) == ("I1", OLD_TITLE, NEW_TITLE, ["I1", "I2", "I3"])
    entry = next(e for _, e in current_logs(root) if e["id"] == res["log_id"])
    assert entry["kind"] == "side_note_correction" and entry["record_ids"] == ["rec_1"]
    assert [p["id"] for p in entry["persons"]] == ["I1", "I2", "I3"]
    assert f"title '{OLD_TITLE}' -> '{NEW_TITLE}'" in entry["text"] and REASON in entry["text"]


def test_text_and_title_change_in_one_edit(root):
    """A copy that reads differently keeps its text, but not the old title: that would cut it off from its card."""
    _put(root, "I3", side_text=[dict(_person(root, "I3")["side_text"][0], text="An older wording.")])
    res = edit_side_note(root, "I1", "Millar (?) of", "Walker (?) of", REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert _titles(root) == [NEW_TITLE] * 3 and _texts(root) == [FIXED, FIXED, "An older wording."]
    assert res["persons"] == ["I1", "I2", "I3"] and "I3" in res["warnings"][0]
    assert len([e for _, e in current_logs(root) if e.get("kind") == "side_note_correction"]) == 1


@pytest.mark.parametrize("fields,message", [
    ({"card": OLD_TITLE, "rename": "Uncle "}, "already holds a card named 'Uncle'"),
    ({"card": OLD_TITLE, "rename": OLD_TITLE}, "same"),
    ({"card": OLD_TITLE, "rename": " "}, "title is required"),
    ({"card": "Aunt", "rename": NEW_TITLE}, "No SIDE card of I1 is named 'Aunt'"),
    ({"rename": NEW_TITLE}, "--card"),
    ({"card": OLD_TITLE, "rename": NEW_TITLE, "old": "Millar (?) of"}, "new text"),
    ({"card": OLD_TITLE}, "--rename"),
    ({"old": "Example", "new": "Sample"}, "only in the title.*The Example family.*--rename"),
    ({"old": "Example", "new": "Sample", "card": "Uncle"}, "No SIDE card of I1 holds that text"),
])
def test_bad_renames_change_nothing(root, fields, message):
    with pytest.raises(ValueError, match=message):
        edit_side_note(root, "I1", reason=REASON, **fields)
    assert _titles(root) == [OLD_TITLE] * 3 and _texts(root) == [TEXT] * 3


def test_a_rename_is_refused_when_the_holder_has_no_such_card(root):
    """Somebody renamed the original by hand; the copies alone can't be renamed."""
    _put(root, "I1", side_notes=[dict(_person(root, "I1")["side_notes"][0], name="By hand")])
    with pytest.raises(ValueError, match="I1 holds no card named"):
        edit_side_note(root, "I2", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    edit_side_note(root, "I1", reason=REASON, card="By hand", rename=OLD_TITLE)   # joins them again
    edit_side_note(root, "I2", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert _titles(root) == [NEW_TITLE] * 3


def test_a_copy_that_already_has_the_new_title_is_reported(root):
    _put(root, "I3", side_text=[dict(_person(root, "I3")["side_text"][0], name=NEW_TITLE)])
    res = edit_side_note(root, "I1", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert res["persons"] == ["I1", "I2"] and "I3" in res["warnings"][0]


def test_cards_of_one_title_held_by_several_people(root):
    """The person's own card comes first; for a copy, the message names the holders to choose from."""
    copy = _person(root, "I2")["side_text"][0]
    _put(root, "I4", side_notes=[dict(copy, text="Another family.", linked=["I1", "I2"])])
    _put(root, "I1", side_text=[dict(copy, text="Another family.", anchor_id="I4")])
    _put(root, "I2", side_text=[copy, dict(copy, text="Another family.", anchor_id="I4")])
    with pytest.raises(ValueError, match="I1, I4"):
        edit_side_note(root, "I2", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    with pytest.raises(ValueError, match="No SIDE card of I1 holds that text"):   # only the copy from I4 does
        edit_side_note(root, "I1", "Another", "One", REASON, card=OLD_TITLE, rename=NEW_TITLE)
    edit_side_note(root, "I1", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert _titles(root) == [NEW_TITLE] * 3
    assert _person(root, "I4")["side_notes"][0]["name"] == _person(root, "I1")["side_text"][0]["name"] == OLD_TITLE


def _claim(root, **items):
    """Research items whose `extra.side_cards` keep cards off the site; each value is (person IDs, titles)."""
    path = str(Path(root, "data", "research", "items.json"))
    write_json_atomic(path, {key: {"id": key, "title": key, "person_ids": people, "extra": {"side_cards": titles}}
                             for key, (people, titles) in items.items()})
    return path


def _claims(path):
    return {key: item["extra"]["side_cards"] for key, item in read_json(path, {}).items()}


def test_a_rename_keeps_a_card_behind_its_research_question(root):
    """The site hides a card that a research item names, for the persons of that item. The old title stays claimed, so
    the card is hidden at every moment of the write."""
    path = _claim(root, holder=(["I1"], ["Uncle", OLD_TITLE]), relative=(["I3"], [OLD_TITLE]),
                  stranger=(["I5"], [OLD_TITLE]), done=(["I1"], [NEW_TITLE, OLD_TITLE]), other=(["I1"], ["Uncle"]))
    before = _claims(path)
    res = edit_side_note(root, "I1", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE, dry_run=True)
    assert res["research_items"] == ["holder", "relative"] and _claims(path) == before
    edit_side_note(root, "I1", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert _claims(path) == dict(before, holder=["Uncle", OLD_TITLE, NEW_TITLE], relative=[OLD_TITLE, NEW_TITLE])


@pytest.mark.parametrize("earlier_log", [True, False])
@pytest.mark.parametrize("failing", ["items.json", "persons", "log"])
def test_a_failed_write_puts_every_file_back(root, monkeypatch, failing, earlier_log):
    path = _claim(root, holder=(["I1"], [OLD_TITLE]))
    if earlier_log:
        edit_side_note(root, "I1", "again", "twice", REASON)
    logged = [entry for _, entry in current_logs(root)]
    write, calls = edits.write_json_atomic, []

    def broken(target, data):
        calls.append(target)
        shards = [c for c in calls if "persons" in Path(c).parts]
        if (failing == "items.json" and target == path) or (failing == "persons" and len(shards) == 2 and target == shards[1]):
            raise OSError("disk full")
        write(target, data)

    def half_a_line(target, _row):
        with open(target, "a", encoding="utf-8") as log:
            log.write('{"id": "log_half')
        raise OSError("disk full")

    monkeypatch.setattr(edits, "write_json_atomic", broken)
    if failing == "log":
        monkeypatch.setattr(edits, "append_jsonl", half_a_line)
    with pytest.raises(OSError, match="disk full"):
        edit_side_note(root, "I1", "Millar (?) of", "Walker (?) of", REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert _titles(root) == [OLD_TITLE] * 3 and _texts(root) == [TEXT] * 3
    assert _claims(path) == {"holder": [OLD_TITLE]} and [entry for _, entry in current_logs(root)] == logged
    assert calls[0] == path   # the claim on the new title comes before any card shows it


def test_a_log_that_cannot_be_written_leaves_no_claim_behind(root, monkeypatch):
    path = _claim(root, holder=(["I1"], [OLD_TITLE]))
    edit_side_note(root, "I1", "again", "twice", REASON)

    def denied(*_args):
        raise PermissionError("read-only")

    monkeypatch.setattr(edits, "append_jsonl", denied)
    monkeypatch.setattr(edits.os, "truncate", denied)
    with pytest.raises(PermissionError) as raised:
        edit_side_note(root, "I1", reason=REASON, card=OLD_TITLE, rename=NEW_TITLE)
    assert _titles(root) == [OLD_TITLE] * 3 and _claims(path) == {"holder": [OLD_TITLE]}
    assert not getattr(raised.value, "__notes__", None)   # nothing was written, so nothing had to be cut off


def test_a_correction_is_logged_for_the_family_only(root):
    """Its line quotes the card, and the card may be one that the site hides."""
    res = edit_side_note(root, "I1", reason=REASON, card=OLD_TITLE, rename="The Quillfeather family")
    with contextlib.closing(connect_db(default_db_path(root))) as con:
        assert con.execute("SELECT kind FROM search_log WHERE id = ?", (res["log_id"],)).fetchone()[0] in INTERNAL_LOG_KINDS
        found = {table: con.execute(f"SELECT count(*) FROM {table} WHERE entity_type = 'log' AND body LIKE '%Quillfeather%'")
                 .fetchone()[0] for table in ("search_fts", "visitor_fts")}
        assert found == {"search_fts": 1, "visitor_fts": 0}
        # A database from before this rule has the line in the visitors' search; the next sync takes it out.
        con.execute("INSERT INTO visitor_fts SELECT entity_type, entity_id, title, body, original, title_terms "
                    "FROM search_fts WHERE entity_type = 'log' AND body LIKE '%Quillfeather%'")
        con.execute("UPDATE _meta SET value = '1.3.44' WHERE key = 'schema_version'")
        con.commit()
    sync_db(root)
    with contextlib.closing(connect_db(default_db_path(root))) as con:
        assert con.execute("SELECT count(*) FROM visitor_fts WHERE body LIKE '%Quillfeather%'").fetchone()[0] == 0


def test_cli_rename_dry_run_then_write_then_batch(root, capsys):
    argv = ["--root", root, "person", "side-note", "I2", "--card", OLD_TITLE, "--rename", NEW_TITLE, "--reason", REASON]
    assert main(argv + ["--dry-run"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["dry_run"] is True and shown["persons"] == ["I1", "I2", "I3"]
    assert _titles(root) == [OLD_TITLE] * 3
    assert not [e for _, e in current_logs(root) if e.get("kind") == "side_note_correction"]
    assert main(argv) == 0
    assert _titles(root) == [NEW_TITLE] * 3
    res = run_manifest(root, {"steps": [{"op": "person side-note", "person_id": "I3", "card": NEW_TITLE,
                                         "rename": OLD_TITLE, "reason": "Back"}]})
    assert res["ok"], res
    assert _titles(root) == [OLD_TITLE] * 3
