"""`registry prefix-volumes` corrects volume IDs stored before the volumes got a prefix."""
import json

import pytest

from test_jurisdiction_evidence import _make_workspace
from test_place_merge import _snapshot
from engine.__main__ import main
from engine.core import volume_prefixes
from engine.core.calendars import parse_date
from engine.core.storage import read_json, write_json_atomic


def _run(store, capsys, *args, code=0):
    assert main(["--root", store.root, *args]) == code
    out = capsys.readouterr()
    return json.loads(out.out) if code == 0 else out.err


def _prefix(store, capsys, *args, code=0):
    return _run(store, capsys, "registry", "prefix-volumes", *args, code=code)


@pytest.fixture
def store(tmp_path):
    store = _make_workspace(tmp_path)
    write_json_atomic(store.volumes_path(), {vid: {"title": title, "portal": "digi"} for vid, title in {
        "north_12": "Oldtown baptisms", "north_13": "Oldtown burials", "south_13": "Hill burials",
        "south_14": "Hill baptisms", "deep_south_15": "Mill baptisms"}.items()})
    return store


def _place(store, *volume_ids):
    write_json_atomic(store.places_path(), {"pl_lhota": {
        "id": "pl_lhota", "name": "Oldtown", "country": "CZ",
        "jurisdictions": [{"kind": "parish", "name": "Oldtown", "volume_ids": list(volume_ids)}]}})


def _volume_ids(store):
    return read_json(store.places_path())["pl_lhota"]["jurisdictions"][0]["volume_ids"]


def test_only_a_single_match_gets_its_prefix(store, capsys):
    _place(store, "south_14", "12", "13", "15", "99", 12)
    write_json_atomic(store.documents_path(), [{"id": "doc", "caption": "Page", "extra": {"volume_id": "14"}},
                                               {"id": "doc_old", "caption": "Card", "extra": {"volume_id": 12}}])
    before = _snapshot(store.root)
    plan = _prefix(store, capsys, "--dry-run")
    assert _snapshot(store.root) == before and plan["dry_run"]
    assert plan["files"] == ["data/documents.json", "data/places.json"]
    assert plan["prefixes"] == {"north": 1, "south": 1}
    assert plan["changed"] == [
        {"registry": "places", "id": "pl_lhota", "from": "12", "to": "north_12", "title": "Oldtown baptisms"},
        {"registry": "documents", "id": "doc", "from": "14", "to": "south_14", "title": "Hill baptisms"}]
    assert plan["left"] == [
        {"registry": "places", "id": "pl_lhota", "volume_id": "13", "matches": ["north_13", "south_13"]},
        *({"registry": "places", "id": "pl_lhota", "volume_id": vid, "matches": []} for vid in ("15", "99", 12)),
        {"registry": "documents", "id": "doc_old", "volume_id": 12, "matches": []}]
    result = _prefix(store, capsys)
    assert result["changed"] == plan["changed"] and "dry_run" not in result and "sync" in result
    assert _volume_ids(store) == ["south_14", "north_12", "13", "15", "99", 12]
    assert read_json(store.documents_path())[0]["extra"] == {"volume_id": "south_14"}
    after = _snapshot(store.root)
    again = _prefix(store, capsys)
    assert again["changed"] == again["files"] == [] and _snapshot(store.root) == after


def test_prefix_limits_the_matches(store, capsys):
    _place(store, "12", "13")
    plan = _prefix(store, capsys, "--prefix", "south")
    assert [(c["from"], c["to"]) for c in plan["changed"]] == [("13", "south_13")]
    assert _volume_ids(store) == ["12", "south_13"]


def test_a_corrected_id_is_not_listed_twice(store, capsys):
    _place(store, "north_12", "12")
    _prefix(store, capsys)
    assert _volume_ids(store) == ["north_12"]


def _burial(store, volume, place="pl_lhota"):
    """A burial whose record comes from `volume`."""
    store.upsert_sharded_dict(store.record_shard_path(volume), {
        "act": {"id": "act", "volume_id": volume, "kind": "burial", "date": parse_date("1820")}})
    store.upsert_sharded_dict(store.person_shard_path("P"), {"P": {"id": "P", "full_name": "Ann Hill", "sex": "F"}})
    store.upsert_sharded_dict(store.event_shard_path({"id": "ev"}), {"ev": {
        "id": "ev", "kind": "burial", "date": parse_date("1820"), "place_id": place,
        "participants": [{"person_id": "P", "role": "principal"}], "evidence": [{"record_id": "act"}]}})


def _mismatches(store, capsys):
    return [f["entity_ids"] for f in _run(store, capsys, "check", "--json")["soft"]
            if f["rule_id"] == "jurisdiction_mismatch"]


def test_corrected_ids_resolve_false_mismatches(store, capsys):
    write_json_atomic(store.volumes_path(), {"south_14": {"title": "Burials", "portal": "digi"}})
    _place(store, "14")
    _burial(store, "south_14")
    assert _mismatches(store, capsys) == [["act", "ev", "pl_lhota"]]
    plan = _prefix(store, capsys, "--dry-run")
    assert plan["resolved_findings"] == [["jurisdiction_mismatch", ["act", "ev", "pl_lhota"]]]
    assert plan["new_findings"] == []
    _prefix(store, capsys)
    assert _mismatches(store, capsys) == []


def test_new_mismatches_are_listed_and_need_allow_soft(store, capsys):
    """A record that still cites the old ID matched the old list and stops matching the corrected one."""
    _place(store, "14")
    _burial(store, "14")
    assert _mismatches(store, capsys) == []
    before = _snapshot(store.root)
    plan = _prefix(store, capsys, "--dry-run")
    assert [(f["severity"], f["rule_id"], f["entity_ids"]) for f in plan["new_findings"]] == [
        ("soft", "jurisdiction_mismatch", ["act", "ev", "pl_lhota"])]
    assert "--allow-soft" in _prefix(store, capsys, code=2)
    assert _snapshot(store.root) == before
    assert _prefix(store, capsys, "--allow-soft")["new_findings"] == plan["new_findings"]
    assert _volume_ids(store) == ["south_14"]
    assert _mismatches(store, capsys) == [["act", "ev", "pl_lhota"]]


def test_info_findings_are_listed_and_do_not_block(store, capsys):
    """A burial without a place whose volume the corrected list names as its parish register."""
    write_json_atomic(store.volumes_path(), {"south_14": {"title": "Burials", "portal": "digi"}})
    _place(store, "14")
    _burial(store, "south_14", place=None)
    plan = _prefix(store, capsys, "--dry-run")
    assert [(f["severity"], f["rule_id"], f["entity_ids"]) for f in plan["new_findings"]] == [
        ("info", "register_missing_place", ["ev"])]
    assert _prefix(store, capsys)["new_findings"] == plan["new_findings"]
    assert _volume_ids(store) == ["south_14"]


def test_a_failed_write_names_the_files_already_written(store, capsys, monkeypatch):
    _place(store, "12")
    write_json_atomic(store.documents_path(), [{"id": "doc", "caption": "Page", "extra": {"volume_id": "14"}}])
    real = volume_prefixes.write_json_atomic

    def write(path, data):
        if path == store.documents_path():
            raise OSError("Disk full")
        real(path, data)

    monkeypatch.setattr(volume_prefixes, "write_json_atomic", write)
    err = _prefix(store, capsys, code=2)
    assert "Disk full. Written before the failure: data/places.json. Run the command again to finish." in err
    monkeypatch.setattr(volume_prefixes, "write_json_atomic", real)
    assert [c["to"] for c in _prefix(store, capsys)["changed"]] == ["south_14"]
