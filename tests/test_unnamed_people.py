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


def facts(root, pid):
    with connect_db(default_db_path(root)) as con:
        row = con.execute("SELECT is_living, death_date, reader_facts_json FROM person_computed WHERE person_id=?",
                          (pid,)).fetchone()
        return row[0], row[1], json.loads(row[2])


def test_outcomes(tmp_path):
    root = recent_births(tmp_path, 1)
    assert facts(root, "a") == (0, None, {"name_status": "never_named", "birth_outcome": "stillborn"})
    sync_db(root, force=True)
    assert facts(root, "a")[0] == 0
    from engine.core.edits import set_person_living, update_record
    set_person_living(root, "a", True)
    assert facts(root, "a")[0] == 1
    set_person_living(root, "a", None)
    update_record(root, "rec_twins", {"private": True})
    assert facts(root, "a")[0] == 1
    assert facts(root, "a")[2].get("birth_outcome") is None


@pytest.mark.parametrize("kind,role", [
    ("census", "resident"), ("residence", "principal"), ("membership", "principal"),
    ("migration", "principal"), ("legitimation", "principal"), ("property", "principal"),
    ("census", "child"), ("census", "spouse"), ("residence", "child"), ("residence", "spouse"),
    ("other", "principal"),
])
def test_later_life_keeps_recent_child_private(tmp_path, kind, role):
    from engine.core.audit import run_audit
    root = recent_births(tmp_path, 1)
    participants = [{"person_id": "a", "role": role, "age_text": "10 years"}]
    if role in ("child", "spouse"):
        participants.append({"person_id": "I1", "role": "resident" if kind == "census" else "principal"})
    apply_record_bundle(root, {
        "record": {"id": "rec_later", "volume_id": "vol_x", "kind": "other", "date": "2025-01-02",
                   "title": "Household", "summary": "Child aged ten", "transcription": {"orig": "Reed, 10"}},
        "events": [{"id": "later", "kind": kind, "date": "2025-01-02", "place_id": "pl_x",
                    "participants": participants}],
    })
    assert facts(root, "a") == (1, None, {})
    assert summary(root, "a")["birth_outcome"] is None
    with connect_db(default_db_path(root)) as con:
        hits = run_audit(con, root, sections=["content"])["findings"]
        assert any(f["code"] == "birth_outcome_conflict" and "a" in f["entity_ids"] for f in hits)
    update_event(root, "later", {"status": "superseded"})
    assert facts(root, "a")[2]["birth_outcome"] == "stillborn"


@pytest.mark.parametrize("kind,role,conflict", [
    ("census", "mentioned", False), ("succession", "principal", False),
    ("succession", "heir", True), ("divorce", "spouse", True), ("burial", "spouse", True),
    ("birth", "father", True), ("burial", "mentioned", False),
])
def test_life_evidence_depends_on_event_and_role(family, kind, role, conflict):
    from engine.core.unnamed import later_life
    with connect_db(default_db_path(family)) as con:
        con.execute("UPDATE events SET kind=? WHERE id='birth_a'", (kind,))
        con.execute("UPDATE event_participants SET role=? WHERE event_id='birth_a' AND person_id='a'", (role,))
        assert later_life(con, "a") is conflict


def _dated_child(tmp_path, birth, death, *, kind="death", status="accepted"):
    root = _workspace(tmp_path)
    for event, date, record in (("birth", birth, "rec_twins"), (kind, death, "rec_later")):
        child = {"person_id": "a", "role": "principal"}
        entry = {"id": event, "kind": event, "date": date, "place_id": "pl_x", "participants": [child]}
        data = {
            "record": {"id": record, "volume_id": "vol_x", "kind": event, "date": date,
                       "title": event, "summary": "Stillborn child" if event == "birth" else "Child Reed"},
            "events": [entry],
        }
        if event == "birth":
            data["new_persons"] = [{"id": "a", "surname": "Reed", "name_status": NEVER, "sex": "M"}]
            entry["birth_outcome"] = STILL
        else:
            entry["status"] = status
        apply_record_bundle(root, data)
    return root


@pytest.mark.parametrize("birth,death,conflict", [
    ("1873", "1880", True),
    ("May 1873", "August 1873", True),
    ({"year": 1873, "month": 5, "precision": "month"}, {"iso": "1873-08", "precision": "month"}, True),
    ("1873-05", "1873-06-01", True),
    ("1873-05-31", "1873-06", True),
    ("1873-05-04", "1873-05-05", True),
    ("1873-1875", "1876-1880", True),
    ("before 1873", "after 1874", True),
    ("1873", "1873-12-31", False),
    ("1873-05", "1873-05-31", False),
    ("1876-02", "1876-02-29", False),
    ("1873-05-04", "1873-05-04", False),
    ("1873-1876", "1875-1880", False),
    ("1873-1875", "1875-1880", False),
    ("before 1873", "after 1873", False),
    ("after 1873", "1880", False),
    ("1873", "before 1880", False),
    ("about 1873", "1880", False),
    ("1873", {"iso": "1880-01-01", "precision": "unknown"}, False),
    ({"iso": "1873-01-01", "precision": "year"}, "1873-08", False),
    ({"iso": "1873-05-00", "precision": "exact"}, "1873-05-31", False),
    ({"year": 1873, "precision": "range"}, "1880", False),
])
def test_stillbirth_and_death_dates(tmp_path, birth, death, conflict):
    from engine.core.audit import run_audit
    root = _dated_child(tmp_path, birth, death)
    with connect_db(default_db_path(root)) as con:
        hits = run_audit(con, root, sections=["content"])["findings"]
        flagged = any(f["code"] == "birth_outcome_conflict" and "a" in f["entity_ids"] for f in hits)
    living, _, reader = facts(root, "a")
    expected = {"name_status": "never_named"}
    if not conflict:
        expected["birth_outcome"] = "stillborn"
    assert flagged is conflict
    assert summary(root, "a")["birth_outcome"] == expected.get("birth_outcome")
    assert living == 0  # The accepted death independently establishes this.
    assert reader == expected


@pytest.mark.parametrize("kind,status", [("burial", "accepted"), ("death", "disputed"), ("death", "superseded")])
def test_later_burial_or_unaccepted_death_keeps_stillbirth(tmp_path, kind, status):
    root = _dated_child(tmp_path, "1873", "1880", kind=kind, status=status)
    assert facts(root, "a")[2]["birth_outcome"] == "stillborn"


def test_conflicting_dates_preserve_living_override(tmp_path):
    from engine.core.edits import set_person_living
    root = _dated_child(tmp_path, "2015", "2016")
    set_person_living(root, "a", True)
    assert facts(root, "a") == (1, "2016", {})
    assert summary(root, "a")["birth_outcome"] is None


@pytest.mark.parametrize("interrupt", [False, True])
def test_upgrade_stale_stillbirth(tmp_path, monkeypatch, interrupt):
    from contextlib import closing
    from engine.core import reasoner, unnamed
    from engine.database import schema

    # 1.3.43 ignored dates without exact days and left a clean manifest.
    with monkeypatch.context() as patch:
        patch.setattr(schema, "SCHEMA_VERSION", "1.3.43")
        patch.setattr(unnamed, "_life_date_bound", lambda *args: None)
        root = _dated_child(tmp_path, "1873", "1880")

    def projection():
        with closing(connect_db(default_db_path(root), read_only=True)) as con:
            generation = con.execute("PRAGMA user_version").fetchone()[0]
            version = con.execute("SELECT value FROM _meta WHERE key='schema_version'").fetchone()[0]
            raw = con.execute("SELECT reader_facts_json FROM person_computed WHERE person_id='a'").fetchone()[0]
            return generation, version, json.loads(raw)

    before, version, stale = projection()
    assert before > 0 and version == "1.3.43" and stale["birth_outcome"] == "stillborn"
    if interrupt:
        def fail(con, **kwargs):
            assert projection() == (~before, version, stale)
            raise RuntimeError("interrupted rebuild")

        with monkeypatch.context() as patch:
            patch.setattr(reasoner, "run_reasoner", fail)
            with pytest.raises(RuntimeError, match="interrupted rebuild"):
                sync_db(root)
        assert projection() == (~before, version, stale)

    assert sync_db(root)["full_rebuild"]
    repaired = projection()
    assert repaired == (before + 1, schema.SCHEMA_VERSION, {"name_status": "never_named"})
    assert not sync_db(root)["full_rebuild"]
    assert projection() == repaired


def test_conflicting_outcomes(family):
    from engine.core.audit import run_audit
    data = bundle()
    data.pop("new_persons")
    data.pop("relationships")
    data["events"] = [dict(data["events"][0], id="d_a", kind="death", birth_outcome=LIVE)]
    apply_record_bundle(family, data)
    assert summary(family, "a")["birth_outcome"] is None
    assert "birth_outcome" not in facts(family, "a")[2]
    with connect_db(default_db_path(family)) as con:
        hits = run_audit(con, family, sections=["content"])["findings"]
        assert any(f["code"] == "birth_outcome_conflict" and "a" in f["entity_ids"] for f in hits)
    update_event(family, "d_a", {"status": "superseded"})
    assert summary(family, "a")["birth_outcome"] == "stillborn"
    update_event(family, "d_a", {"birth_outcome": None, "status": "accepted", "date": "1870-05-07"})
    assert summary(family, "a")["birth_outcome"] is None


def test_audit_names(family):
    from engine.core.audit import run_audit
    before = snapshot(family)
    with connect_db(default_db_path(family)) as con:
        labels = ["? ?", "?", "", "N.N.", "Anonymus Reed", "Anonyma Reed", "Fille Reed", "Child Reed",
                  "(mrtvě narozený syn) Reed", "Stillborn son Reed", "Enfant sans vie Reed", "Dítě Reed",
                  "? Reed", "[?] Reed", "Enfant mort-né Reed", "Name unknown", "Father of Joan", "[jméno neuvedeno] Reed"]
        good = ["Reed (?)", "N. Reed", "Ann Child", "Martha Childs", "Anonymussen", "Jean-Pierre", "Marie"]
        for n, label in enumerate(labels + good):
            con.execute("INSERT INTO persons(id, full_name,source_file) VALUES(?,?,'')", (f"x{n}", label))
        con.execute("UPDATE persons SET full_name='?',given_name='',surname='',extra_json='{}' WHERE id='pa'")
        con.execute("UPDATE persons SET extra_json=? WHERE id='I4'", (json.dumps({"name_status": "bogus"}),))
        con.execute("UPDATE persons SET extra_json=? WHERE id='a'",
                    (json.dumps({"name_status": dict(NEVER, record_id="missing")}),))
        def findings(main=False):
            return run_audit(con, family, sections=["content"], main_only=main)["findings"]
        report = findings()
        assert report == findings()
        hits = [f for f in report if f["code"] == "placeholder_name"]
        assert {f["entity_ids"][0] for f in hits} == {"pa"} | {f"x{i}" for i in range(len(labels))}
        assert any("father" in f["message"] and "rec_twins" in f["entity_ids"] for f in hits)
        assert not any(f["code"] == "placeholder_name" for f in findings(True))
        assert {"invalid_name_status", "missing_name_citation"} <= {f["code"] for f in report}
    assert snapshot(family) == before


def test_stated_age_and_private_source(family):
    from engine.core.edits import update_record
    data = bundle()
    data.pop("new_persons")
    data.pop("relationships")
    data["events"] = [dict(data["events"][1], id="d_b", kind="death",
                           participants=[{"person_id": "b", "role": "principal", "age_text": "two hours"}])]
    apply_record_bundle(family, data)
    from engine.core.edits import add_event_evidence
    add_event_evidence(family, "b", "d_b", {"record_id": "rec_b", "confidence": "doc"})
    update_record(family, "rec_b", {"private": True})
    assert facts(family, "b")[2]["death_age"] == [2, "hour"]
    update_record(family, "rec_twins", {"private": True})
    assert facts(family, "b")[2] == {"name_status": "unknown"}
    assert facts(family, "a")[2] == {"name_status": "unknown"}


@pytest.mark.parametrize("age, conflict", [("deux heures", True), ("dvě hodiny", True), ("six hours", True),
                                           ("0 hours", False), ("12/05/1870", False)])
def test_age_conflicts(family, age, conflict):
    from engine.core.unnamed import later_life
    with connect_db(default_db_path(family)) as con:
        con.execute("UPDATE events SET kind='death' WHERE id='birth_a'")
        con.execute("UPDATE event_participants SET age_text=? WHERE person_id='a'", (age,))
        assert later_life(con, "a") is conflict


def test_merge_other_direction(family):
    from engine.core.merge import merge_person
    add_event_participant(family, "ev_b", {"new_person": {"id": "p_will", "full_name": "Will Reed"},
                                           "role": "mentioned"})
    merge_person(family, "p_will", "b", reason="Identified")
    p = _person(family, "p_will")
    assert p["full_name"] == "Will Reed" and "name_status" not in p
    add_event_participant(family, "ev_b", {"new_person": {"id": "p_new", "name_status": UNKNOWN},
                                           "role": "mentioned"})
    merge_person(family, "p_new", "a", reason="Same record")
    assert _person(family, "p_new")["name_status"] == NEVER


@pytest.mark.parametrize("route, words", [
    ("record apply", ("name_status", "birth_outcome", "never_named")),
    ("person add-participant", ("name_status", "unknown")),
    ("event update", ("birth_outcome", "null")),
    ("batch", ("name_status", "birth_outcome")),
])
def test_claim_help(route, words, capsys):
    with pytest.raises(SystemExit) as result:
        main([*route.split(), "--help"])
    assert result.value.code == 0
    help_text = capsys.readouterr().out
    assert all(word in help_text for word in words)


def test_relocation_retains_outcome(family):
    data = bundle()
    data.pop("new_persons")
    data.pop("relationships")
    data["events"] = data["events"][:1]
    data["events"][0].pop("birth_outcome")
    apply_record_bundle(family, data, relocate_events=True)
    assert show_event(family, "birth_a")["birth_outcome"] == STILL


def test_twins_after_rebuild_and_same_day_without_outcome(family):
    from engine.core.audit import check_duplicates
    data = bundle()
    data.pop("new_persons")
    data.pop("relationships")
    death = dict(data["events"][1], id="d_b", kind="death", birth_outcome=None)
    data["events"] = [dict(data["events"][1], birth_outcome=None), death]
    apply_record_bundle(family, data)
    expected = [facts(family, pid) for pid in ("a", "b", "pa")]
    assert expected[0][2]["birth_outcome"] == "stillborn"
    assert expected[1][1] == "1870-05-04"
    assert "birth_outcome" not in expected[1][2]
    assert expected[2][1:] == (None, {"name_status": "unknown"})
    sync_db(family, force=True)
    assert [facts(family, pid) for pid in ("a", "b", "pa")] == expected
    with connect_db(default_db_path(family)) as con:
        assert not any(hit.code == "candidate_duplicate" for hit in check_duplicates(con))
        assert not con.execute("SELECT id FROM events WHERE kind='death' AND id!='d_b'").fetchall()


def test_explicit_correction_does_not_save_a_description(family):
    set_person_name(family, "b", given_name="Child")
    result = set_person_name(family, "b", given_name="", name_status="never_named",
                             record_id="rec_twins", keep_variant=True)
    assert result["previous"]["given_name"] == "Child"
    assert not _person(family, "b").get("name_variants")
    assert _person(family, "b")["name_status"] == NEVER
    set_person_name(family, "b", name_status="clear")
    assert "name_status" not in _person(family, "b")
    assert _person(family, "b")["full_name"] == "Reed"


def recent_births(tmp_path, count, separate=False):
    root = _workspace(tmp_path)
    data = bundle()
    data["new_persons"] = data["new_persons"][:count]
    data["events"] = data["events"][:count]
    data["relationships"] = []
    data["record"]["date"] = "2015-01-02"
    for ev in data["events"]:
        ev["participants"] = ev["participants"][:1]
        ev["date"] = data["record"]["date"]
        ev["birth_outcome"] = STILL
    if separate:
        birth = data["events"][0]
        data["events"].append(dict(id="burial_a", kind="burial", place_id="pl_x", participants=birth["participants"],
                                   birth_outcome=birth.pop("birth_outcome")))
    apply_record_bundle(root, data)
    return root


@pytest.mark.parametrize("separate", [False, True])
def test_private_gedcom_masks_recent_stillbirth(tmp_path, separate):
    from engine.core.export_gedcom import export_gedcom
    root = recent_births(tmp_path, 1, separate)
    assert facts(root, "a")[:2] == (0, None)
    with connect_db(default_db_path(root)) as con:
        def individual(year):
            ged = export_gedcom(con, root_person_id="a", privacy="private", today_year=year)
            return ged.split(" INDI\n")[1].split("\n0 ")[0]
        masked = individual(2044)
        assert "1 NAME Protected person" in masked and "1 BIRT" not in masked
        assert "1 BIRT" in individual(2045) and "1 DEAT" not in individual(2045)


@pytest.mark.parametrize("preferred_year", [False, True])
def test_private_gedcom_keeps_mask_for_conflicting_stillbirth(tmp_path, preferred_year):
    from engine.core.export_gedcom import export_gedcom
    root = _dated_child(tmp_path, "1994", "1995-2000")
    if preferred_year:
        apply_record_bundle(root, {
            "record": {"id": "rec_year", "volume_id": "vol_x", "kind": "death", "date": "1995",
                       "title": "Death", "summary": "Death of a child"},
            "events": [{"id": "year", "kind": "death", "date": "1995", "place_id": "pl_x",
                        "participants": [{"person_id": "a", "role": "principal"}]}],
        })
    assert facts(root, "a") == (0, "1995", {"name_status": "never_named"})
    with connect_db(default_db_path(root)) as con:
        def export(profile, year):
            return export_gedcom(con, root_person_id="a", privacy=profile, today_year=year)

        assert "1 BIRT" in export("web", 2026) and "1 BIRT" in export("full", 2026)
        assert "1 BIRT" in export("private", 2030)
        masked = export("private", 2026)
        assert "1 NAME Protected person" in masked
        assert not any(text in masked for text in ("Reed", "1 BIRT", "1 DEAT", "rec_later"))


def test_private_gedcom_hides_shared_source_outside_subtree(tmp_path):
    from engine.core.export_gedcom import export_gedcom
    root = _dated_child(tmp_path, "1994", "1995-2000")
    add_event_participant(root, "death", {"person_id": "I2", "role": "mentioned"})
    with connect_db(default_db_path(root)) as con:
        def subtree(year):
            return export_gedcom(con, root_person_id="I2", privacy="private", today_year=year)

        assert "rec_later" in subtree(2030)
        assert "rec_later" not in subtree(2026)


@pytest.mark.parametrize("change", [
    "UPDATE events SET status='disputed' WHERE id='birth_a'",
    "UPDATE event_participants SET role='mentioned' WHERE event_id='birth_a'",
    "DELETE FROM event_evidence WHERE event_id='birth_a'",
])
def test_private_gedcom_needs_an_accepted_cited_principal_claim(tmp_path, change):
    from engine.core.edits import set_person_living
    from engine.core.export_gedcom import export_gedcom
    root = recent_births(tmp_path, 1)
    set_person_living(root, "a", False)
    with connect_db(default_db_path(root)) as con:
        con.execute(change)
        con.execute("UPDATE person_computed SET reader_facts_json='{}' WHERE person_id='a'")
        ged = export_gedcom(con, root_person_id="a", privacy="private", today_year=2026)
        assert "1 NAME /Reed/" in ged


def test_same_source_for_two_recent_stillbirths(tmp_path):
    from engine.core.edits import set_person_living
    root = recent_births(tmp_path, 2)
    assert [facts(root, pid)[0] for pid in ("a", "b")] == [0, 0]
    set_person_living(root, "b", True)
    assert [facts(root, pid)[0] for pid in ("a", "b")] == [1, 1]


def test_merge_keeps_evidence_for_same_outcome(family):
    from engine.core.edits import merge_events
    data = bundle()
    data.pop("new_persons")
    data.pop("relationships")
    data["record"]["id"] = "rec_copy"
    data["events"] = [dict(data["events"][0], id="copy", birth_outcome=dict(STILL, record_id="rec_copy"))]
    apply_record_bundle(family, data)
    merge_events(family, "birth_a", "copy", reason="Same event")
    merged = show_event(family, "birth_a")
    assert merged["birth_outcome"] == STILL
    assert {e["record_id"] for e in merged["evidence"]} == {"rec_twins", "rec_copy"}


def test_malformed_outcome_blocks_merge(family):
    from engine.core.edits import _find_event, merge_events
    from engine.core.storage import CanonicalStore
    store = CanonicalStore(family)
    path, _, event = _find_event(store, "birth_a")
    store.upsert_sharded_dict(path, {"birth_a": dict(event, birth_outcome="stillborn")})
    before = snapshot(family)
    with pytest.raises(ValueError, match="birth_outcome"):
        merge_events(family, "birth_a", "birth_b", reason="Review")
    assert snapshot(family) == before


def test_malformed_status_blocks_merge():
    from engine.core.merge import _merge_name_status
    with pytest.raises(ValueError, match="name_status"):
        _merge_name_status({"name_status": "bad"}, {"name_status": UNKNOWN})
