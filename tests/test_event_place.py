import json
from contextlib import closing

import pytest

from test_engine_core import _make_workspace
from engine.__main__ import main
from engine.core.backfill import _extract_event_for_record
from engine.core.batch import run_manifest
from engine.core.couple_chart import _union
from engine.core.db import connect_db, default_db_path
from engine.core.edits import update_event
from engine.core.export_gedcom import export_gedcom
from engine.core.storage import write_json_atomic
from engine.core.writer import ValidationError, apply_record_bundle


KINDS = ("marriage", "baptism", "burial")


@pytest.fixture
def root(tmp_path):
    store = _make_workspace(tmp_path)
    for pid, name, sex in (("P1", "Alan", "M"), ("P2", "Helen", "F")):
        store.upsert_sharded_dict(store.person_shard_path(pid), {
            pid: {"id": pid, "full_name": name, "given_name": name, "sex": sex},
        })
    write_json_atomic(store.volumes_path(), {
        "family": {"title": "Family notes", "portal": "family"},
        "parish": {"title": "Oldtown", "kind": "parish_register", "portal": "iiif"},
        "civil": {"title": "Oldtown", "kind": "civil_registry", "portal": "iiif"},
        "stone": {"title": "Inscription", "kind": "gravestone", "portal": "iiif"},
        "tree": {"title": "Tree", "kind": "external_tree", "portal": "iiif"},
        "vol_lhota_1": {"title": "Lhota", "portal": "digi"},
    })
    return store.root


def _bundle(kind, date="1820", volume="family"):
    parts = [{"person_id": "P1", "role": "resident" if kind == "census" else "principal"}]
    if kind in ("marriage", "banns"):
        parts = [{"person_id": "P1", "role": "groom"}, {"person_id": "P2", "role": "bride"}]
    return {
        "record": {"id": "rec_" + kind, "volume_id": volume, "kind": kind, "title": "Entry"},
        "events": [{"id": "ev_" + kind, "kind": kind, "date": date, "participants": parts}],
    }


@pytest.mark.parametrize("kind", KINDS)
def test_year_or_place_on_apply_and_update(root, kind):
    with pytest.raises(ValidationError) as err:
        apply_record_bundle(root, _bundle(kind, None))
    assert "missing_place_id" in {e["code"] for e in err.value.errors}
    apply_record_bundle(root, _bundle(kind))
    eid = "ev_" + kind
    with pytest.raises(ValueError, match="place"):
        update_event(root, eid, {"date": None})
    update_event(root, eid, {"date": None, "place_id": "pl_lhota"})
    with pytest.raises(ValueError, match="place"):
        update_event(root, eid, {"place_id": None})
    update_event(root, eid, {"date": "about 1820", "place_id": None})


@pytest.mark.parametrize("kind", KINDS)
def test_batch_requires_year_or_place(root, kind):
    invalid = {"op": "record apply", "bundle": _bundle(kind, None)}
    result = run_manifest(root, {"steps": [invalid]})
    assert not result["ok"] and "missing_place_id" in result["steps"][0]["error"]
    apply = {"op": "record apply", "bundle": _bundle(kind, {"iso": "1820"})}
    edit = {"op": "event update", "event_id": "ev_" + kind, "entry": {"date": None}}
    result = run_manifest(root, {"steps": [apply, edit]})
    assert not result["ok"] and "requires a place" in result["steps"][1]["error"]
    edit["entry"] = {"date": "1821", "place_id": None}
    assert run_manifest(root, {"steps": [apply, edit]})["ok"]


@pytest.mark.parametrize("kind", ("banns", "residence", "census", "property"))
def test_place_still_required(root, kind):
    with pytest.raises(ValidationError) as err:
        apply_record_bundle(root, _bundle(kind))
    assert "missing_place_id" in {e["code"] for e in err.value.errors}


def test_check_summarizes_missing_places_and_identifies_registers(root, capsys):
    for kind, date, volume in (("baptism", "1800", "parish"), ("marriage", "1820", "civil"),
                               ("burial", "1870", "vol_lhota_1")):
        apply_record_bundle(root, _bundle(kind, date, volume))
    assert main(["--root", root, "check"]) == 0
    out = capsys.readouterr().out
    assert out.count("without a place") == 1 and "3 events without a place" in out
    assert "3 cite a parish or civil register." in out
    assert "ev_" not in out
    assert main(["--root", root, "check", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["missing_place_ids"] == ["ev_baptism", "ev_burial", "ev_marriage"]
    assert [f["entity_ids"] for f in report["info"] if f["rule_id"] == "register_missing_place"] == [
        ["ev_baptism"], ["ev_burial"], ["ev_marriage"]]


@pytest.mark.parametrize("volume,act", [("stone", "burial"), ("tree", "burial"), ("parish", "marriage")])
def test_missing_place_only_flags_a_direct_register_entry(root, capsys, volume, act):
    bundle = _bundle("burial", volume=volume)
    bundle["record"]["kind"] = act
    apply_record_bundle(root, bundle)
    assert main(["--root", root, "check", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["missing_place_ids"] == ["ev_burial"]
    assert not any(f["rule_id"] == "register_missing_place" for f in report["info"])


@pytest.mark.parametrize("fields,expected", [
    ({"precision": "approx"}, "ABT 1820"),
    ({"precision": "before"}, "BEF 1820"),
    ({"precision": "range", "year_end": 1830}, "BET 1820 AND 1830"),
    ({"year_end": 1830}, "BET 1820 AND 1830"),
    ({"precision": "month", "month": 3}, "MAR 1820"),
    ({"precision": "exact", "month": 3, "day": 7}, "7 MAR 1820"),
])
def test_gedcom_preserves_date_without_iso(root, fields, expected):
    apply_record_bundle(root, _bundle("baptism", {"year": 1820, **fields}))
    with closing(connect_db(default_db_path(root))) as con:
        ged = export_gedcom(con, only_main_component=False, privacy="full")
    assert f"1 CHR\n2 DATE {expected}\n" in ged


def test_family_source_and_year_only_exports(root, capsys):
    for kind, year in (("baptism", 1800), ("marriage", 1820), ("burial", 1870)):
        bundle = _bundle(kind, {"year": year, "precision": "year"})
        if kind == "marriage":
            bundle["relationships"] = [{"id": "rel_pair", "kind": "couple", "role": "marriage",
                                        "from_person_id": "P1", "to_person_id": "P2"}]
        apply_record_bundle(root, bundle)
    assert main(["--root", root, "check", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report["missing_place_ids"]) == 3
    assert not any(f["rule_id"] == "register_missing_place" for f in report["info"])
    with closing(connect_db(default_db_path(root))) as con:
        assert _union(con, "P1", "P2") == (1820, "")
        ged = export_gedcom(con, only_main_component=False, privacy="full")
    for tag, year in (("CHR", 1800), ("MARR", 1820), ("BURI", 1870)):
        assert f"1 {tag}\n2 DATE {year}\n" in ged
    assert "2 PLAC" not in ged


@pytest.mark.parametrize("kind", KINDS)
def test_legacy_backfill_accepts_a_year_without_a_place(kind):
    record = {"id": "rec_old", "kind": kind, "title": "Alan", "date": {"year": 1820, "precision": "year"}}
    people = {"P1": {"given_name": "Alan", "sex": "M"}, "P2": {"given_name": "Helen", "sex": "F"}}
    event, reason = _extract_event_for_record(record, list(people), people, {}, {("P1", "P2")}, [], {}, {})
    assert reason is None and event["kind"] == kind
