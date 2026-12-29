"""`record apply` adds to a relationship or event that is already stored. It never takes earlier proofs away."""
from __future__ import annotations

import copy
import itertools
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from test_coverage_warnings import _workspace
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path
from engine.core.edits import edit_relationship, remove_event_participant, set_participant_role
from engine.core.event_copies import event_copies
from engine.core.export_gedcom import export_gedcom
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import ValidationError, apply_record_bundle

PEOPLE = [{"id": "KID", "full_name": "Ada Moss", "sex": "F"}, {"id": "MUM", "full_name": "Eva Moss", "sex": "F"},
          {"id": "MAN", "full_name": "Jon Reed", "sex": "M"}]
ACTS = {"baptism": ("1772-03-02", "principal"), "marriage": ("1795-05-05", "bride"), "death": ("1840-01-09", "principal")}


def _bundle(act="baptism", new=False, **relationship):
    date, role = ACTS[act]
    people = [{"person_id": "KID", "role": role}] + ([{"person_id": "MAN", "role": "groom"}] if act == "marriage" else [])
    rel = {"id": "rel_mum", "kind": "parent_child", "from_person_id": "MUM", "to_person_id": "KID", "role": "mother"}
    rel.update(relationship)
    return {"record": {"id": f"rec_{act}", "volume_id": "vol_x", "kind": act, "date": date, "title": act.title(),
                       "summary": f"{act.title()} of Ada."},
            **({"new_persons": copy.deepcopy(PEOPLE)} if new else {}),
            "events": [{"id": f"ev_{act}", "kind": act, "date": date, "place_id": "pl_x", "participants": people}],
            "relationships": [{k: v for k, v in rel.items() if v is not ...}]}


def _rel(root, rid="rel_mum"):
    return read_json(CanonicalStore(root).relationship_shard_path(rid))[rid]


def _cited(root):
    return [e["record_id"] for e in _rel(root)["evidence"]]


@pytest.mark.parametrize("kind, evidence, confidence, quality", [
    ("index", None, "prob", "2"),
    ("index", [{"note": "Listed"}], "prob", "2"),
    ("index", [{"record_id": "rec_baptism"}], "prob", "2"),
    ("index", [{"confidence": "doc"}], "doc", "3"),
    ("baptism", None, "doc", "3"),
])
def test_record_confidence_in_both_proofs_and_gedcom(tmp_path, kind, evidence, confidence, quality):
    root = _workspace(tmp_path)
    bundle = _bundle(new=True)
    bundle["record"]["kind"] = kind
    if evidence is not None:
        for item in (bundle["events"][0], bundle["relationships"][0]):
            item["evidence"] = evidence
    apply_record_bundle(root, bundle)
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    for item in (event, _rel(root)):
        proof, = item["evidence"]
        assert proof["record_id"] == "rec_baptism" and proof.get("confidence") == confidence
    con = connect_db(default_db_path(root), read_only=True)
    try:
        for table in ("event_evidence", "relationship_evidence"):
            assert con.execute(f"SELECT confidence FROM {table} WHERE record_id='rec_baptism'").fetchone()[0] == confidence
        ged = export_gedcom(con, only_main_component=False, privacy="full")
        assert {line for line in ged.splitlines() if " QUAY " in line} == {f"2 QUAY {quality}", f"3 QUAY {quality}"}
    finally:
        con.close()


def test_index_adds_to_stored_proofs_and_keeps_corrections_on_reapply(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    bundle = _bundle()
    bundle["record"].update(id="rec_list", kind="index")
    path = CanonicalStore(root).event_shard_path({"volume_id": "vol_x"})
    for entry, expected in [(None, "prob"), ({"confidence": "fam"}, "fam"), ({"note": "Listed"}, "fam")]:
        if entry is not None:
            for item in (bundle["events"][0], bundle["relationships"][0]):
                item["evidence"] = [entry, {"record_id": "rec_baptism", "note": "Other source"}]
        apply_record_bundle(root, bundle)
        for item in (read_json(path)["ev_baptism"], _rel(root)):
            assert [(e["record_id"], e["confidence"]) for e in item["evidence"]] == [
                ("rec_baptism", "doc"), ("rec_list", expected)]


@pytest.mark.parametrize("order", list(itertools.permutations(ACTS)))
def test_every_act_leaves_its_proof_in_any_order(tmp_path, order):
    root = _workspace(tmp_path)
    for n, kind in enumerate(order):
        result = apply_record_bundle(root, _bundle(kind, new=n == 0))
        entry, = result["relationships"]
        assert entry["id"] == "rel_mum" and entry["action"] == ("updated" if n else "created")
        assert entry["evidence_added"] == [f"rec_{kind}"]
    assert _cited(root) == [f"rec_{kind}" for kind in order]
    assert any("rel_mum" in w and f"rec_{order[2]}" in w for w in result["warnings"])


def test_the_same_bundle_twice_changes_nothing(tmp_path):
    root = _workspace(tmp_path)
    note = {"record_id": "rec_baptism", "confidence": "doc", "note": "Named as mother"}
    apply_record_bundle(root, _bundle(new=True, evidence=[note], notes="Seen twice."))
    apply_record_bundle(root, _bundle("death"))
    before = Path(CanonicalStore(root).relationship_shard_path("rel_mum")).read_bytes()
    result = apply_record_bundle(root, _bundle(evidence=[note], notes="Seen twice."))
    assert Path(CanonicalStore(root).relationship_shard_path("rel_mum")).read_bytes() == before
    assert result["relationships"][0]["action"] == "unchanged"
    # Without evidence in the bundle, the stored entry of this record keeps its note.
    apply_record_bundle(root, _bundle())
    assert Path(CanonicalStore(root).relationship_shard_path("rel_mum")).read_bytes() == before


def test_the_entry_of_the_same_record_is_corrected(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True, evidence=[{"record_id": "rec_baptism", "confidence": "prob", "note": "A"}]))
    apply_record_bundle(root, _bundle("death"))
    result = apply_record_bundle(root, _bundle(evidence=[{"record_id": "rec_baptism", "confidence": "doc"}]))
    assert _rel(root)["evidence"][0] == {"record_id": "rec_baptism", "confidence": "doc", "note": "A"}
    assert _cited(root) == ["rec_baptism", "rec_death"]
    assert result["relationships"][0]["evidence_replaced"] == ["rec_baptism"]


def test_empty_fields_clear_nothing_and_missing_ones_are_filled(tmp_path):
    root = _workspace(tmp_path)
    proof = {"record_id": "rec_baptism", "confidence": "doc"}
    apply_record_bundle(root, _bundle(new=True, notes="First note.", proof=proof))
    apply_record_bundle(root, _bundle("death", notes="", proof=None))
    assert _rel(root)["notes"] == "First note." and _rel(root)["proof"] == proof
    apply_record_bundle(root, _bundle("marriage", notes="Second note."))
    assert _rel(root)["notes"] == "First note.\n\nSecond note."


def test_another_proof_never_replaces_or_mixes_with_the_stored_one(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True, proof={"record_id": "rec_baptism", "confidence": "doc"}))
    result = apply_record_bundle(root, _bundle("death", proof={"record_id": "rec_death", "confidence": "prob"}))
    assert _rel(root)["proof"] == {"record_id": "rec_baptism", "confidence": "doc"}
    assert result["relationships"][0]["kept"] == ["proof"]
    assert any("proof" in w and "relationship update" in w for w in result["warnings"])
    assert _cited(root) == ["rec_baptism", "rec_death"]


@pytest.mark.parametrize("field,value,command", [
    ("role", "father", "relationship update"), ("kind", "couple", "relationship update"),
    ("status", "disputed", "relationship update"), ("from_person_id", "MAN", "relationship retarget"),
    ("to_person_id", "MAN", "relationship retarget")])
def test_a_contradiction_is_refused_and_writes_nothing(tmp_path, field, value, command):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    before = _files(root)
    with pytest.raises(ValidationError, match=f"rel_mum.*{field}.*{command}"):
        apply_record_bundle(root, _bundle("death", **{field: value}))
    assert _files(root) == before


def _files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root, "data").rglob("*.json*")}


def test_a_disputed_relationship_stays_disputed_when_the_bundle_says_nothing(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    edit_relationship(root, "update", "rel_mum", {"status": "disputed"}, "Two women of this name")
    result = apply_record_bundle(root, _bundle("death"))
    assert _rel(root)["status"] == "disputed" and _cited(root) == ["rec_baptism", "rec_death"]
    assert result["relationships"][0]["status"] == "disputed"
    assert any("rel_mum" in w and "is still disputed" in w for w in result["warnings"])


def test_a_couple_named_the_other_way_round_is_the_same_couple(tmp_path):
    root = _workspace(tmp_path)
    couple = {"id": "rel_pair", "kind": "couple", "role": "marriage"}
    apply_record_bundle(root, _bundle("marriage", new=True, **couple, from_person_id="MAN", to_person_id="KID"))
    apply_record_bundle(root, _bundle("death", **couple, from_person_id="KID", to_person_id="MAN"))
    rel = _rel(root, "rel_pair")
    assert (rel["from_person_id"], rel["to_person_id"]) == ("MAN", "KID")
    assert [e["record_id"] for e in rel["evidence"]] == ["rec_marriage", "rec_death"]


def test_an_entry_without_a_record_stays(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    path = CanonicalStore(root).relationship_shard_path("rel_mum")
    rows = read_json(path)
    rows["rel_mum"]["evidence"] = [{"record_id": None, "confidence": "mh"}]   # from an imported tree
    write_json_atomic(path, rows)
    apply_record_bundle(root, _bundle("death", evidence=[{"confidence": "doc"}]))
    assert _rel(root)["evidence"] == [{"record_id": None, "confidence": "mh"},
                                      {"record_id": "rec_death", "confidence": "doc"}]


def test_a_batch_rehearses_and_writes_the_same(tmp_path):
    root = _workspace(tmp_path)
    steps = [{"op": "record apply", "bundle": _bundle(kind, new=not n)} for n, kind in enumerate(ACTS)]
    before = _files(root)
    dry = run_manifest(root, {"steps": steps}, dry_run=True)
    assert dry["ok"] and _files(root) == before
    done = run_manifest(root, {"steps": steps})
    assert done["ok"], done
    assert [s["result"]["relationships"] for s in dry["steps"]] == [s["result"]["relationships"] for s in done["steps"]]
    assert _cited(root) == ["rec_baptism", "rec_marriage", "rec_death"]
    bad = run_manifest(root, {"steps": [{"op": "record apply", "bundle": _bundle("death", role="father")}]})
    assert not bad["ok"] and "relationship_contradiction" in bad["steps"][0]["error"]


def test_evidence_is_taken_away_only_on_purpose(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    apply_record_bundle(root, _bundle("death"))
    edit_relationship(root, "remove-evidence", "rel_mum", {"record_id": "rec_death"}, "Another woman")
    edit_relationship(root, "add-evidence", "rel_mum", {"record_id": "rec_baptism", "replace": True, "confidence": "prob"},
                      "Hard to read")
    assert _rel(root)["evidence"][0]["confidence"] == "prob" and _cited(root) == ["rec_baptism"]


def test_a_stored_event_keeps_the_proofs_of_other_records(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    second = _bundle("death")
    second["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted in the death act"))   # the death act repeats the baptism
    result = apply_record_bundle(root, second)
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    assert [e["record_id"] for e in event["evidence"]] == ["rec_baptism", "rec_death"]
    assert any("ev_baptism" in w and "rec_baptism" in w for w in result["warnings"])
    # Its own record may still correct the event, without piling up entries.
    apply_record_bundle(root, _bundle())
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    assert [e["record_id"] for e in event["evidence"]] == ["rec_baptism", "rec_death"]


@pytest.fixture
def stored(tmp_path):
    """A baptism with details added after its bundle, as `event update` and `person set-age` do."""
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    path = CanonicalStore(root).event_shard_path({"volume_id": "vol_x"})
    rows = read_json(path)
    rows["ev_baptism"].update(detail="In the old church", occupation="weaver", conflict_note="Two readings",
                              organization_id="org_x", organization_role="member")
    rows["ev_baptism"]["participants"][0].update(age_text="2 days", occupation="none", recorded={"given": "Adda"})
    rows["ev_baptism"]["participants"].append({"person_id": "MUM", "role": "mother"})
    write_json_atomic(path, rows)
    write_json_atomic(CanonicalStore(root).organizations_path(), {"org_x": {"id": "org_x", "name": "Guild", "kind": "other"}})
    return root, path


@pytest.mark.parametrize("by", ["baptism", "death"])
def test_what_a_bundle_leaves_out_of_an_event_stays(stored, by):
    root, path = stored
    before = read_json(path)["ev_baptism"]
    bundle = _bundle(by)
    if by == "death":
        bundle["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    bundle["events"][-1].pop("place_id")
    bundle["events"][-1]["participants"].append({"person_id": "MUM", "role": "mother"})
    result = apply_record_bundle(root, bundle)
    after = read_json(path)["ev_baptism"]
    for key in ("detail", "occupation", "conflict_note", "organization_id", "organization_role", "place_id", "date"):
        assert after[key] == before[key], key
    assert after["participants"] == before["participants"]
    kept = next(r["kept"] for r in result["replaced_events"] if r["id"] == "ev_baptism") if result["replaced_events"] else []
    assert by == "baptism" or "detail" in kept


def test_null_clears_and_a_given_value_corrects(stored):
    root, path = stored
    bundle = _bundle()
    bundle["events"][0].update(detail=None, occupation="miller")
    bundle["events"][0]["participants"][0]["age_text"] = "3 days"
    result = apply_record_bundle(root, bundle)
    after = read_json(path)["ev_baptism"]
    assert not after.get("detail") and after["occupation"] == "miller"
    assert after["participants"][0]["age_text"] == "3 days" and after["participants"][0]["recorded"] == {"given": "Adda"}
    assert {"detail", "occupation", "participants"} <= set(result["replaced_events"][0]["changed"])


def test_only_the_single_record_of_an_event_takes_a_participant_away(stored):
    root, path = stored
    result = apply_record_bundle(root, _bundle())
    assert [p["person_id"] for p in read_json(path)["ev_baptism"]["participants"]] == ["KID"]
    assert "participants" in result["replaced_events"][0]["changed"]


def test_another_record_takes_no_participant_away(stored):
    root, path = stored
    other = _bundle("death")
    other["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    apply_record_bundle(root, other)
    assert [p["person_id"] for p in read_json(path)["ev_baptism"]["participants"]] == ["KID", "MUM"]


@pytest.mark.parametrize("right", [None, "MAN"])
def test_a_participant_that_stays_is_named_with_the_command_that_removes_it(stored, right):
    root, path = stored
    other = _bundle("death")
    other["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    apply_record_bundle(root, other)
    again = _bundle()
    if right:
        again["events"][0]["participants"].append({"person_id": right, "role": "father"})
    result = apply_record_bundle(root, again)
    assert result["kept_participants"] == [{"event_id": "ev_baptism", "person_id": "MUM", "role": "mother"}]
    warning, = [w for w in result["warnings"] if "remove-participant" in w and "MUM" in w]
    assert "person remove-participant ev_baptism MUM --role mother" in warning and "rec_death" in warning


def test_a_role_for_one_person_is_not_filled_twice_by_a_corrected_reading(stored):
    root, path = stored
    other = _bundle("death")
    other["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    apply_record_bundle(root, other)
    before = Path(path).read_bytes()
    again = _bundle()
    again["events"][0]["participants"] = [{"person_id": "MAN", "role": "principal"}]
    with pytest.raises(ValidationError) as error:
        apply_record_bundle(root, again)
    assert "person remove-participant ev_baptism KID --role principal" in str(error.value)
    assert Path(path).read_bytes() == before


def test_a_misread_only_participant_can_be_replaced_as_the_message_says(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    other = _bundle("death")
    other["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    apply_record_bundle(root, other)
    again = _bundle()
    again["events"][0]["participants"] = [{"person_id": "MAN", "role": "principal"}]
    with pytest.raises(ValidationError) as error:
        apply_record_bundle(root, again)
    message = str(error.value)
    assert message.index("person set-role ev_baptism KID") < message.index("person remove-participant ev_baptism KID")
    set_participant_role(root, "ev_baptism", "KID", "godparent", reason="Misread")
    apply_record_bundle(root, again)
    remove_event_participant(root, "ev_baptism", "KID", "Misread")
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    assert [p["person_id"] for p in event["participants"]] == ["MAN"] and len(event["evidence"]) == 2


def test_a_persons_names_and_notes_are_out_of_a_bundles_reach(stored):
    root, _ = stored
    path = CanonicalStore(root).person_shard_path("KID")
    rows = read_json(path)
    rows["KID"].update(notes="Weaver", name_variants=[{"name": "Adda Moss", "record_id": "rec_baptism"}])
    write_json_atomic(path, rows)
    with pytest.raises(ValidationError, match="duplicate_person_id"):
        apply_record_bundle(root, _bundle("death", new=True))
    apply_record_bundle(root, _bundle("death"))
    assert read_json(path) == rows


def test_an_exception_id_is_not_taken_over(tmp_path):
    root = _workspace(tmp_path)
    exc = {"id": "exc_1", "rule_id": "max_age_soft", "entity_ids": ["KID"], "reason": "Checked"}
    apply_record_bundle(root, dict(_bundle(new=True), exceptions=[exc]))
    apply_record_bundle(root, dict(_bundle(), exceptions=[dict(exc, reason="Checked twice")]))
    with pytest.raises(ValidationError, match="exc_1"):
        apply_record_bundle(root, dict(_bundle("death"), exceptions=[dict(exc, entity_ids=["MUM"])]))
    stored = read_json(CanonicalStore(root).exceptions_path())
    assert json.dumps(stored).count("exc_1") == 1 and "Checked twice" in json.dumps(stored)


@pytest.mark.parametrize("volume", ["vol_y", "vol_a"])
def test_a_record_of_another_volume_adds_to_the_event_where_it_is(tmp_path, volume):
    root = _workspace(tmp_path)
    path = CanonicalStore(root).volumes_path()
    volumes = read_json(path)
    write_json_atomic(path, {**volumes, volume: dict(volumes["vol_x"], id=volume)})
    apply_record_bundle(root, _bundle(new=True))
    other = _bundle("death")
    other["record"]["volume_id"] = volume
    other["events"].append(dict(_bundle()["events"][0], detail="Quoted later", date_mismatch_note="Quoted"))
    apply_record_bundle(root, other)
    assert event_copies(root) == {}
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    assert [e["record_id"] for e in event["evidence"]] == ["rec_baptism", "rec_death"] and event["detail"] == "Quoted later"
    assert "ev_death" in read_json(CanonicalStore(root).event_shard_path({"volume_id": volume}))


def _change_event(root, **fields):
    path = CanonicalStore(root).event_shard_path({"volume_id": "vol_x"})
    rows = read_json(path)
    rows["ev_baptism"].update(fields)
    write_json_atomic(path, rows)
    return path


def test_evidence_without_a_record_counts_as_another_source(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    loose = {"record_id": None, "confidence": "mh", "note": "From a tree"}
    path = _change_event(root, evidence=[loose], participants=[{"person_id": "KID", "role": "principal"},
                                                               {"person_id": "MUM", "role": "mother"}])
    result = apply_record_bundle(root, _bundle())
    event = read_json(path)["ev_baptism"]
    assert event["evidence"][0] == loose and [e["record_id"] for e in event["evidence"]] == [None, "rec_baptism"]
    assert [p["person_id"] for p in event["participants"]] == ["KID", "MUM"]
    assert any("MUM stays" in w and "without a record" in w for w in result["warnings"])
    again = _bundle("death")
    again["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    apply_record_bundle(root, again)
    assert [e["record_id"] for e in read_json(path)["ev_baptism"]["evidence"]] == [None, "rec_baptism", "rec_death"]


@pytest.mark.parametrize("evidence", [None, [{"record_id": "rec_baptism", "confidence": "prob"}], [{"confidence": "prob"}]])
def test_the_single_proof_of_an_event_keeps_its_note(tmp_path, evidence):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    proof = {"record_id": "rec_baptism", "confidence": "prob", "note": "Faded ink"}
    path = _change_event(root, evidence=[proof])
    bundle = _bundle()
    if evidence:
        bundle["events"][0]["evidence"] = evidence
    apply_record_bundle(root, bundle)
    assert read_json(path)["ev_baptism"]["evidence"] == [proof]


def test_entries_without_a_record_mean_the_bundles_record_from_the_start(tmp_path):
    root = _workspace(tmp_path)
    bundle = _bundle(new=True, evidence=[{"confidence": "prob"}])
    bundle["events"][0]["evidence"] = [{"confidence": "prob"}]
    apply_record_bundle(root, bundle)
    bundle.pop("new_persons")
    result = apply_record_bundle(root, bundle)
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    assert _rel(root)["evidence"] == event["evidence"] == [{"confidence": "prob", "record_id": "rec_baptism"}]
    assert result["relationships"][0]["action"] == "unchanged"


@pytest.mark.parametrize("stored_before", [False, True])
def test_a_relationship_listed_twice_in_a_bundle_is_written(tmp_path, stored_before):
    root = _workspace(tmp_path)
    if stored_before:
        apply_record_bundle(root, _bundle(new=True))
    bundle = _bundle("death" if stored_before else "baptism", new=not stored_before)
    bundle["relationships"] *= 2
    entry, = apply_record_bundle(root, bundle)["relationships"]
    assert entry["action"] == ("updated" if stored_before else "created")
    assert _cited(root) == (["rec_baptism", "rec_death"] if stored_before else ["rec_baptism"])


def test_an_old_copy_without_a_volume_does_not_win(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    path = _change_event(root, detail="Read in the register")
    write_json_atomic(CanonicalStore(root).event_shard_path({"id": "ev_baptism"}),
                      {"ev_baptism": dict(read_json(path)["ev_baptism"], detail="Old guess")})
    apply_record_bundle(root, _bundle())
    assert read_json(path)["ev_baptism"]["detail"] == "Read in the register" and event_copies(root) == {}


def test_fields_that_belong_to_a_replaced_value_go_with_it(tmp_path):
    root = _workspace(tmp_path)
    store = CanonicalStore(root)
    apply_record_bundle(root, _bundle(new=True))
    places = read_json(store.places_path())
    write_json_atomic(store.places_path(), {**places, "pl_y": dict(places["pl_x"], id="pl_y", name="Far")})
    write_json_atomic(store.organizations_path(), {"org_x": {"id": "org_x", "name": "Guild", "kind": "other"}})
    path = _change_event(root, year=1772, organization_id="org_x", organization_role="master", address_unresolved="House 12")
    bundle = _bundle()
    bundle["events"][0].update(date="1772-03-03", organization_id=None, place_id="pl_y")
    apply_record_bundle(root, bundle)
    event = read_json(path)["ev_baptism"]
    assert not {"year", "organization_role", "address_unresolved"} & {k for k, v in event.items() if v}


def test_another_record_does_not_turn_an_event_into_another_kind(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    other = _bundle("death")
    other["events"][0]["id"] = "ev_baptism"
    with pytest.raises(ValidationError, match="event_contradiction"):
        apply_record_bundle(root, other)


def test_an_exception_keeps_what_the_bundle_leaves_out(tmp_path):
    root = _workspace(tmp_path)
    exc = {"id": "exc_1", "rule_id": "max_age_soft", "entity_ids": ["KID"]}
    full = dict(exc, record_id="rec_baptism", reason="Read on page 42", approved_at="2025-01-10")
    apply_record_bundle(root, dict(_bundle(new=True), exceptions=[full]))
    apply_record_bundle(root, dict(_bundle("death"), exceptions=[exc]))
    assert read_json(CanonicalStore(root).exceptions_path()) == [full]
    twice = [dict(exc, id="exc_2", reason="A"), dict(exc, id="exc_2", entity_ids=["MUM"], reason="B")]
    with pytest.raises(ValidationError, match="exception_id_taken"):
        apply_record_bundle(root, dict(_bundle("death"), exceptions=twice))


def test_evidence_without_a_record_is_added_once(tmp_path):
    root = _workspace(tmp_path)
    loose = {"record_id": None, "confidence": "fam", "note": "Told by a cousin"}
    bundle = _bundle(new=True, evidence=[loose])
    apply_record_bundle(root, bundle)
    bundle.pop("new_persons")
    apply_record_bundle(root, bundle)
    assert _rel(root)["evidence"] == [loose]


def test_an_undated_event_reports_no_kept_date(tmp_path):
    root = _workspace(tmp_path)
    bundle = _bundle(new=True)
    bundle["events"].append({"id": "ev_trade", "kind": "occupation", "occupation": "weaver", "place_id": "pl_x",
                             "participants": [{"person_id": "KID", "role": "principal"}]})
    apply_record_bundle(root, bundle)
    other = _bundle("death")
    other["events"].append({"id": "ev_trade", "kind": "occupation", "occupation": "miller", "date_mismatch_note": "Quoted",
                            "participants": [{"person_id": "KID", "role": "principal"}]})
    entry = next(r for r in apply_record_bundle(root, other)["replaced_events"] if r["id"] == "ev_trade")
    assert "date" not in entry["kept"] and "place_id" in entry["kept"]


def test_an_old_copy_does_not_decide_the_file(tmp_path):
    root = _workspace(tmp_path)
    store = CanonicalStore(root)
    volumes = read_json(store.volumes_path())
    write_json_atomic(store.volumes_path(), {**volumes, "vol_y": dict(volumes["vol_x"], id="vol_y")})
    apply_record_bundle(root, _bundle(new=True))
    other = _bundle("death")
    other["record"]["volume_id"] = "vol_y"
    other["events"].append(dict(_bundle()["events"][0], date_mismatch_note="Quoted"))
    apply_record_bundle(root, other)
    event = read_json(store.event_shard_path({"volume_id": "vol_x"}))["ev_baptism"]
    write_json_atomic(store.event_shard_path({"id": "ev_baptism"}), {"ev_baptism": dict(event, evidence=event["evidence"][1:])})
    apply_record_bundle(root, _bundle())
    assert event_copies(root) == {}
    assert "ev_baptism" in read_json(store.event_shard_path({"volume_id": "vol_x"}))


def test_the_answer_names_evidence_without_a_record_in_words(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(new=True))
    apply_record_bundle(root, _bundle("death"))
    loose = [{"record_id": None, "confidence": "fam"}]
    result = apply_record_bundle(root, _bundle(evidence=loose))
    assert any("added evidence evidence without" not in w and "without a record" in w for w in result["warnings"])
    _change_event(root, evidence=[dict(loose[0]), {"record_id": "rec_baptism", "confidence": "doc"}])
    again = _bundle()
    again["events"][0]["participants"] = [{"person_id": "MUM", "role": "mother"}]
    result = apply_record_bundle(root, again)
    warning, = [w for w in result["warnings"] if "KID stays" in w]
    assert "remove-participant" in warning and "set-role" not in warning
    assert "evidence without a record" in result["replaced_events"][0]["kept"]
