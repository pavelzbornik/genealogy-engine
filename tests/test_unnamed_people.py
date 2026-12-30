"""Names are optional. A claim about naming or birth needs its own evidence."""
import json
from pathlib import Path

import pytest

from test_unnamed_parent import _workspace, _person
from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import add_event_participant, set_person_name, update_event
from engine.core.reports import person_summary, show_event
from engine.core.writer import ValidationError, apply_record_bundle

UNKNOWN = {"kind": "unknown"}
NEVER = {"kind": "never_named", "record_id": "rec_twins"}
STILL = {"kind": "stillborn", "record_id": "rec_twins"}
LIVE = {"kind": "live_birth", "record_id": "rec_twins"}


def snapshot(root):
    return {p: p.read_bytes() for p in (Path(root) / "data").rglob("*") if p.is_file()}


def parent(a, b, role="father"):
    return {"id": f"rel_{a}_{b}", "kind": "parent_child", "from_person_id": a, "to_person_id": b,
            "role": role, "evidence": [{"record_id": "rec_twins", "confidence": "doc"}]}


def bundle():
    return {
        "record": {"id": "rec_twins", "volume_id": "vol_x", "kind": "birth", "date": "1870-05-04",
                   "title": "Twins", "summary": "One child was stillborn and never named.",
                   "transcription": {"orig": "Twins, children of Thomas Reed."}},
        "new_persons": [{"id": "a", "surname": "Reed", "name_status": NEVER, "sex": "M"},
                        {"id": "b", "surname": "Reed", "name_status": UNKNOWN, "sex": "F"},
                        {"id": "pa", "name_status": UNKNOWN, "sex": "M"},
                        {"id": "gran", "full_name": "Ann Hill", "sex": "F"}],
        "events": [{"id": "birth_" + pid, "kind": "birth", "date": "1870-05-04", "place_id": "pl_x",
                    "birth_outcome": outcome, "participants": [{"person_id": pid, "role": "principal"},
                                                               {"person_id": "pa", "role": "father"}]}
                   for pid, outcome in (("a", STILL), ("b", LIVE))],
        "relationships": [parent("pa", "a"), parent("pa", "b"), parent("I4", "pa"), parent("gran", "pa", "mother")],
    }


@pytest.fixture
def family(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, bundle())
    return root


def summary(root, pid):
    with connect_db(default_db_path(root)) as con:
        return person_summary(con, pid)[0]


def test_identity(family, capsys):
    before = summary(family, "pa")
    assert before["name_status"] == UNKNOWN and not before["full_name"]
    assert main(["--root", family, "person", "set-name", "pa", "--given", "Thomas", "--surname", "Reed"]) == 0
    assert json.loads(capsys.readouterr().out)["previous"]["name_status"] == UNKNOWN
    assert "name_status" not in _person(family, "pa")
    assert summary(family, "pa")["profile_url"] == before["profile_url"]
    with connect_db(default_db_path(family)) as con:
        assert {r[0] for r in con.execute("""SELECT g.from_person_id FROM relationships p
          JOIN relationships g ON g.to_person_id=p.from_person_id
          WHERE p.to_person_id='a' AND p.from_person_id='pa'""")} == {"I4", "gran"}
    set_person_name(family, "pa", given_name="", surname="", name_status="unknown", keep_variant=True)
    assert not _person(family, "pa").get("name_variants")
    with pytest.raises(ValueError):
        set_person_name(family, "pa", name_status="clear")


def test_children(family):
    assert summary(family, "a")["name_status"] == NEVER
    assert summary(family, "a")["birth_outcome"] == "stillborn"
    assert summary(family, "b")["birth_outcome"] == "live_birth"
    assert summary(family, "b")["slug"] != summary(family, "a")["slug"]
    with pytest.raises(ValueError, match="clear"):
        set_person_name(family, "a", given_name="Will")
    set_person_name(family, "a", name_status="clear", given_name="Will")
    assert _person(family, "a")["full_name"] == "Will Reed"
    update_event(family, "birth_a", {"birth_outcome": None})
    assert "birth_outcome" not in show_event(family, "birth_a")
    update_event(family, "birth_a", {"birth_outcome": LIVE})
    assert show_event(family, "birth_a")["birth_outcome"] == LIVE
    add_event_participant(family, "ev_b", {"new_person": {"id": "extra", "name_status": UNKNOWN}, "role": "mentioned"})
    assert _person(family, "extra")["name_status"] == UNKNOWN


@pytest.mark.parametrize("changes", [
    {"name_status": NEVER, "given_name": "Will"}, {"name_status": {"kind": "never_named"}},
    {"name_status": dict(NEVER, record_id="rec_b")}, {"name_status": "unknown"},
    {"name_status": UNKNOWN, "full_name": "Child Reed"}, {"name_status": {"kind": "maybe"}},
])
def test_invalid_claims(tmp_path, changes):
    root = _workspace(tmp_path)
    data = bundle()
    data["new_persons"][0].update(changes)
    before = snapshot(root)
    with pytest.raises(ValidationError, match="name_status"):
        apply_record_bundle(root, data)
    assert before == snapshot(root)


def test_batch_and_citations(family):
    before = snapshot(family)
    result = run_manifest(family, [{"op": "person set-name", "person_id": "a", "name_status": "unknown"},
                                   {"op": "person set-name", "person_id": "b", "name_status": "never_named",
                                    "record_id": "rec_b"}])
    assert not result["ok"] and before == snapshot(family)
    set_person_name(family, "b", name_status="never_named", record_id="rec_twins")
    assert _person(family, "b")["name_status"] == NEVER
    for value in (dict(LIVE, record_id="rec_b"), {}, "stillborn", dict(LIVE, kind="born")):
        with pytest.raises(ValueError, match="birth_outcome"):
            update_event(family, "birth_a", {"birth_outcome": value})


def test_claim_removal(family):
    from engine.core.edits import add_event_evidence, remove_event_evidence, remove_record, set_participant_role
    add_event_evidence(family, "a", "birth_a", {"record_id": "rec_b", "confidence": "doc"})
    before = snapshot(family)
    with pytest.raises(ValueError, match="birth_outcome"):
        remove_event_evidence(family, "a", "birth_a", "rec_twins")
    with pytest.raises(ValueError, match="birth_outcome"):
        set_participant_role(family, "birth_a", "a", "mentioned")
    with pytest.raises(ValueError, match="name_status"):
        remove_record(family, "rec_twins")
    plan = remove_record(family, "rec_twins", dry_run=True, cascade=True)
    assert plan["cleared_birth_outcomes"] == ["birth_a", "birth_b"]
    assert plan["cleared_name_statuses"] == ["a"]
    assert snapshot(family) == before
    remove_record(family, "rec_twins", cascade=True)
    assert _person(family, "a")["name_status"] == UNKNOWN
    assert "birth_outcome" not in show_event(family, "birth_a")


def test_merge_claims(family):
    from engine.core.merge import merge_person
    from engine.core.edits import merge_events
    with pytest.raises(ValueError, match="birth_outcome"):
        merge_events(family, "birth_a", "birth_b", reason="Review")
    add_event_participant(family, "ev_b", {"new_person": {"id": "p_will", "full_name": "Will Reed"},
                                           "role": "mentioned"})
    with pytest.raises(ValueError, match="never_named"):
        merge_person(family, "a", "p_will", reason="Review")
    merge_person(family, "b", "p_will", reason="Identified")
    p = _person(family, "b")
    assert p["full_name"] == "Will Reed" and "name_status" not in p
    assert not p.get("name_variants") and "p_will" in p["legacy_ids"]


def test_reextraction(family):
    data = bundle()
    del data["new_persons"]
    data["events"][0].pop("birth_outcome")
    apply_record_bundle(family, data)
    assert show_event(family, "birth_a")["birth_outcome"] == STILL
    data["events"][0]["participants"][0]["person_id"] = "I2"
    with pytest.raises(ValidationError, match="birth_outcome"):
        apply_record_bundle(family, data)
    data["events"][0]["birth_outcome"] = None
    data["events"][0]["participants"][0]["person_id"] = "a"
    apply_record_bundle(family, data)
    assert "birth_outcome" not in show_event(family, "birth_a")


def test_last_name_citation(family):
    from engine.core.edits import remove_event_participant
    add_event_participant(family, "ev_b", {"new_person": {"id": "u1", "name_status": dict(NEVER, record_id="rec_b")},
                                           "role": "mentioned"})
    with pytest.raises(ValueError, match="name_status"):
        remove_event_participant(family, "ev_b", "u1", "Mistaken attribution")
