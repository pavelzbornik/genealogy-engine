"""Correct the text of a SIDE card (`side_notes`) and its copies on relatives (`side_text`) in one logged edit."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.edits import edit_side_note
from engine.core.history import current_logs
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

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
