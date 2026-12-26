"""Merging a duplicate place (`registry merge places`) and removing an unused one (`registry remove places`)."""
from __future__ import annotations

import contextlib
import glob
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core.db import connect_db, sync_db
from engine.core.place_merge import merge_place, remove_place
from engine.core.storage import CanonicalStore, read_json, read_jsonl, write_json_atomic


def _db(store):
    return os.path.join(store.root, "pracovni", "engine.sqlite")


def _snapshot(root):
    out = {}
    for path in sorted(glob.glob(os.path.join(root, "data", "**", "*.json*"), recursive=True)):
        with open(path, encoding="utf-8") as f:
            out[os.path.relpath(path, root)] = f.read()
    return out


def _log_rows(store):
    return [row for path in sorted(glob.glob(os.path.join(store.data_dir, "log", "*.jsonl")))
            for row in read_jsonl(path)]


def _workspace(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({
        "schema_version": 1, "id": "test", "locale": "en", "name": "Test", "root_person_id": "P1",
        "adapters": ["cz"],
        "url_policy": {"ancestor_prefix": "/person/", "relative_prefix": "/relative/", "record_prefix": "/record/"},
        "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100},
    })
    write_json_atomic(store.volumes_path(), {"vol_parish": {"archive": "Archive", "title": "Hilltown baptisms"}})
    write_json_atomic(store.places_path(), {
        "pl_hilltown": {"id": "pl_hilltown", "name": "Hilltown", "country": "CZ", "aliases": ["Hill Town"],
                        "lat": 50.1, "lon": 14.1, "jurisdictions": [
                            {"kind": "parish", "name": "Hilltown parish", "volume_ids": ["vol_parish"]}],
                        "history": {"rows": [{"year": "1715", "text": "Listed in the cadastre."}]}},
        "pl_hilltown-dup": {"id": "pl_hilltown-dup", "name": "Hiltown", "country": "CZ", "aliases": ["Hilltoun"],
                            "admin_code": "12345", "lat": 50.2, "lon": 14.2, "slug": "hiltown",
                            "jurisdictions": [
                                {"kind": "parish", "name": "Hilltown parish", "volume_ids": ["vol_parish"]},
                                {"kind": "civil_registry", "name": "Hilltown town hall"}],
                            "history": {"rows": [], "sources": "Old map."}},
        "pl_mill": {"id": "pl_mill", "name": "The Mill", "country": "CZ", "parent_place_id": "pl_hilltown-dup"},
        "pl_county": {"id": "pl_county", "name": "County", "country": "CZ"},
    })
    write_json_atomic(store.addresses_path(), {
        "addr_dup_4": {"id": "addr_dup_4", "place_id": "pl_hilltown-dup", "kind": "house_number",
                       "label": "No. 4", "house_number": "4"},
    })
    write_json_atomic(store.exceptions_path(), [])
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "John Miller", "given_name": "John", "surname": "Miller", "sex": "M"},
    })
    store.upsert_sharded_dict(store.event_shard_path({"id": "ev_birth"}), {"ev_birth": {
        "id": "ev_birth", "kind": "birth", "date": {"iso": "1850-01-02", "year": 1850}, "place_id": "pl_hilltown-dup",
        "address_id": "addr_dup_4", "participants": [{"person_id": "P1", "role": "principal",
                                                      "recorded": {"residence_place_id": "pl_hilltown-dup"}}]}})
    return store


def test_merge_place_repoints_every_reference(tmp_path):
    store = _workspace(tmp_path)
    res = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", reason="Same village, misspelt",
                      db_path=_db(store))
    places = read_json(store.places_path())
    assert "pl_hilltown-dup" not in places
    kept = places["pl_hilltown"]
    assert kept["aliases"] == ["Hill Town", "Hiltown", "Hilltoun"]
    assert kept["legacy_ids"] == ["pl_hilltown-dup", "hiltown"]
    assert kept["admin_code"] == "12345"
    assert (kept["lat"], kept["lon"]) == (50.1, 14.1)
    assert [j["kind"] for j in kept["jurisdictions"]] == ["parish", "civil_registry"]
    assert kept["history"] == {"rows": [{"year": "1715", "text": "Listed in the cadastre."}], "sources": "Old map."}
    assert places["pl_mill"]["parent_place_id"] == "pl_hilltown"
    assert read_json(store.addresses_path())["addr_dup_4"]["place_id"] == "pl_hilltown"
    event = read_json(store.event_shard_path({"id": "ev_birth"}))["ev_birth"]
    assert event["place_id"] == "pl_hilltown"
    assert event["participants"][0]["recorded"]["residence_place_id"] == "pl_hilltown"
    assert {"field": "lat", "kept": 50.1, "dropped": 50.2} in res["field_conflicts"]
    assert "data/places.json" in res["files"] and "data/addresses.json" in res["files"]
    row = _log_rows(store)[-1]
    assert row["id"] == res["log_id"] and row["kind"] == "merge"
    assert row["text"] == "Merged place pl_hilltown-dup into pl_hilltown. Same village, misspelt"
    audits = glob.glob(os.path.join(store.data_dir, "merges", "*.json"))
    assert len(audits) == 1
    entries = read_json(audits[0])["changes"]["data/places.json"]["entries"]
    assert {"id": "pl_hilltown-dup"}.items() <= next(e for e in entries if "new" not in e)["old"].items()
    con = connect_db(_db(store), read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM places WHERE id='pl_hilltown-dup'").fetchone()[0] == 0
        assert con.execute("SELECT place_id FROM events WHERE id='ev_birth'").fetchone()[0] == "pl_hilltown"
    finally:
        con.close()


def test_merge_place_reports_addresses_with_the_same_house(tmp_path):
    store = _workspace(tmp_path)
    write_json_atomic(store.addresses_path(), dict(read_json(store.addresses_path()), addr_hill_4={
        "id": "addr_hill_4", "place_id": "pl_hilltown", "kind": "house_number", "label": "No. 4",
        "house_number": "4"}))
    res = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert res["duplicate_addresses"] == [["addr_hill_4", "addr_dup_4"]]


def test_merge_place_dry_run_writes_nothing(tmp_path):
    store = _workspace(tmp_path)
    before = _snapshot(store.root)
    res = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", dry_run=True, db_path=_db(store))
    assert res["dry_run"] is True and res["log_id"] is None
    assert "data/places.json" in res["files"]
    assert _snapshot(store.root) == before


@pytest.mark.parametrize("keep, drop, message", [
    ("pl_hilltown", "pl_hilltown", "Two distinct existing places"),
    ("pl_hilltown", "pl_nope", "Two distinct existing places"),
    ("pl_nope", "pl_hilltown", "Two distinct existing places"),
])
def test_merge_place_needs_two_places(tmp_path, keep, drop, message):
    store = _workspace(tmp_path)
    with pytest.raises(ValueError, match=message):
        merge_place(store.root, keep, drop, db_path=_db(store))


def test_merge_place_refuses_conflicting_country(tmp_path):
    store = _workspace(tmp_path)
    places = read_json(store.places_path())
    places["pl_hilltown-dup"]["country"] = "AT"
    write_json_atomic(store.places_path(), places)
    before = _snapshot(store.root)
    with pytest.raises(ValueError, match="Conflicting place fields: country"):
        merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert _snapshot(store.root) == before


def test_merge_place_refuses_to_make_a_place_its_own_parent(tmp_path):
    store = _workspace(tmp_path)
    with pytest.raises(ValueError, match="own parent"):
        merge_place(store.root, "pl_mill", "pl_hilltown-dup", db_path=_db(store))


def test_merge_place_takes_the_parent_of_the_dropped_place(tmp_path):
    store = _workspace(tmp_path)
    places = read_json(store.places_path())
    places["pl_hilltown-dup"]["parent_place_id"] = "pl_county"
    write_json_atomic(store.places_path(), places)
    merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert read_json(store.places_path())["pl_hilltown"]["parent_place_id"] == "pl_county"


def test_merge_place_refuses_unhandled_references(tmp_path):
    store = _workspace(tmp_path)
    write_json_atomic(os.path.join(store.data_dir, "branches.json"), {"br_x": {"home": "pl_hilltown-dup"}})
    before = _snapshot(store.root)
    with pytest.raises(ValueError, match=r"Unresolved place references: data/branches.json/br_x/home"):
        merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert _snapshot(store.root) == before


def test_remove_place_refuses_while_referenced(tmp_path):
    store = _workspace(tmp_path)
    before = _snapshot(store.root)
    with pytest.raises(ValueError) as exc:
        remove_place(store.root, "pl_hilltown-dup", db_path=_db(store))
    msg = str(exc.value)
    assert "still in use" in msg and "registry merge places" in msg
    assert "data/addresses.json/addr_dup_4/place_id" in msg and "data/places.json/pl_mill/parent_place_id" in msg
    assert _snapshot(store.root) == before


def test_remove_unused_place(tmp_path):
    store = _workspace(tmp_path)
    res = remove_place(store.root, "pl_county", reason="Never used", db_path=_db(store))
    assert "pl_county" not in read_json(store.places_path())
    row = _log_rows(store)[-1]
    assert row["id"] == res["log_id"] and row["kind"] == "removal"
    assert row["text"] == "Removed place pl_county. Never used"
    with pytest.raises(ValueError, match="Unknown place: pl_nope"):
        remove_place(store.root, "pl_nope", db_path=_db(store))


def test_the_reason_of_a_merge_stays_out_of_the_visitor_search(tmp_path):
    store = _workspace(tmp_path)
    res = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", reason="Asked by Zdenka Testova", db_path=_db(store))
    assert "Zdenka" in _log_rows(store)[-1]["text"]  # the data keeps it

    def found(table):
        with contextlib.closing(connect_db(_db(store), read_only=True)) as con:
            return [r[0] for r in con.execute(
                f"SELECT entity_id FROM {table} WHERE entity_type='log' AND {table} MATCH 'Zdenka'")]

    assert found("search_fts") == [res["log_id"]]
    assert found("visitor_fts") == []
    # A database from before this rule loses the line with the next sync.
    with contextlib.closing(connect_db(_db(store))) as con:
        con.execute("INSERT INTO visitor_fts SELECT entity_type, entity_id, title, body, original, title_terms "
                    "FROM search_fts WHERE entity_type='log' AND search_fts MATCH 'Zdenka'")
        con.execute("UPDATE _meta SET value='1.3.31' WHERE key='schema_version'")
        con.commit()
    assert found("visitor_fts") == [res["log_id"]]
    sync_db(store.root, db_path=_db(store))
    assert found("visitor_fts") == []


def test_cli_registry_merge_and_remove_places(tmp_path, capsys):
    store = _workspace(tmp_path)
    assert main(["--root", store.root, "registry", "remove", "places", "pl_hilltown-dup"]) == 2
    assert "still in use" in capsys.readouterr().err
    assert main(["--root", store.root, "registry", "merge", "places", "pl_hilltown", "pl_hilltown-dup",
                 "--reason", "Duplicate", "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    assert main(["--root", store.root, "registry", "merge", "places", "pl_hilltown", "pl_hilltown-dup",
                 "--reason", "Duplicate"]) == 0
    assert json.loads(capsys.readouterr().out)["keep_id"] == "pl_hilltown"
    assert main(["--root", store.root, "registry", "remove", "places", "pl_county"]) == 0
    assert "pl_county" not in read_json(store.places_path())


def test_remove_place_counts_structured_log_references(tmp_path):
    store = _workspace(tmp_path)
    log = store.log_month_path("2026-01")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "log_1", "kind": "search", "text": "Searched pl_county census, nothing.",
                            "census": {"place_id": "pl_county", "year": 1900}}) + "\n")
    with pytest.raises(ValueError, match=r"data/log/2026-01.jsonl/0/census/place_id"):
        remove_place(store.root, "pl_county", db_path=_db(store))


def test_merge_place_refuses_an_indirect_parent_cycle(tmp_path):
    store = _workspace(tmp_path)
    places = read_json(store.places_path())
    places["pl_hilltown"]["parent_place_id"] = "pl_mill"
    write_json_atomic(store.places_path(), places)
    before = _snapshot(store.root)
    with pytest.raises(ValueError, match="parent cycle"):
        merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert _snapshot(store.root) == before


def test_merge_place_reports_a_different_parent(tmp_path):
    store = _workspace(tmp_path)
    places = read_json(store.places_path())
    places["pl_hilltown"]["parent_place_id"] = "pl_county"
    places["pl_hilltown-dup"]["parent_place_id"] = "pl_mill"
    places["pl_mill"].pop("parent_place_id")
    write_json_atomic(store.places_path(), places)
    res = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert {"field": "parent_place_id", "kept": "pl_county", "dropped": "pl_mill"} in res["field_conflicts"]


def test_merge_place_whose_duplicate_sits_under_it(tmp_path):
    store = _workspace(tmp_path)
    places = read_json(store.places_path())
    places["pl_hilltown-dup"]["parent_place_id"] = "pl_hilltown"
    write_json_atomic(store.places_path(), places)
    res = merge_place(store.root, "pl_hilltown", "pl_hilltown-dup", db_path=_db(store))
    assert "parent_place_id" not in read_json(store.places_path())["pl_hilltown"]
    assert not [c for c in res["field_conflicts"] if c["field"] == "parent_place_id"]
