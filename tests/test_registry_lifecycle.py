"""Registry edits preserve the other entries and reject dangling references."""
import json
import sqlite3
from pathlib import Path

import pytest

from test_place_merge import _snapshot, _workspace
from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.db import default_db_path
from engine.core.storage import read_json, write_json_atomic


def _run(store, capsys, *args, error=None):
    code = main(["--root", store.root, "registry", *args])
    output = capsys.readouterr()
    if error:
        assert code == 2 and error in output.err
    else:
        assert code == 0, output.err
        return json.loads(output.out)


@pytest.mark.parametrize("kind,fields", [
    ("volumes", {"title": "Hilltown"}),
    ("places", {"parent_place_id": "pl_county", "jurisdictions": [{"volume_ids": ["vol_parish"]}]}),
    ("addresses", {"place_id": "pl_county"}),
    ("documents", {"person_ids": ["P1"]}),
    ("documents", {"caption": "Portrait"}),
])
def test_registry_roundtrip(tmp_path, capsys, kind, fields):
    store = _workspace(tmp_path)
    as_list = "caption" in fields
    if kind == "documents":
        other = {"id": "other", "caption": "Garden"}
        write_json_atomic(store.documents_path(), [other] if as_list else {"other": other})
    fields["extra"] = {"source": "private", "nested": {"keep": 1, "old": 2}}
    cmd = ["upsert", kind, "entry"]
    assert "sync" in _run(store, capsys, *cmd, json.dumps(fields))
    before = _snapshot(store.root)
    patch = ['{"extra":{"nested":{"new":null}}}', "--unset", "extra.nested.old"]
    preview = _run(store, capsys, *cmd, *patch, "--dry-run")
    assert preview["dry_run"] and preview["changed"] == ["extra.nested.new", "extra.nested.old"]
    assert "private" not in str(preview) and _snapshot(store.root) == before
    _run(store, capsys, *cmd, *patch)
    fields["extra"]["nested"] = {"keep": 1, "new": None}
    entry = dict(fields, id="entry")
    assert _run(store, capsys, "show", kind, "entry") == entry
    assert entry in _run(store, capsys, "list", kind)
    before = _snapshot(store.root)
    for args in (["{}", "--unset", "id"], ["{}", "--unset", "extra.missing"], ['{"id":"other"}']):
        _run(store, capsys, *cmd, *args, error="ID" if "missing" not in str(args) else "missing")
    assert _snapshot(store.root) == before
    if kind == "documents":
        assert read_json(store.documents_path()) == ([other, entry] if as_list else {"other": other, "entry": entry})


@pytest.mark.parametrize("kind,entry,patch", [
    ("places", "pl_county", {"parent_place_id": "missing"}),
    ("places", "pl_hilltown-dup", {"parent_place_id": "pl_mill"}),
    ("places", "pl_county", {"jurisdictions": [{"volume_ids": ["missing"]}]}),
    ("addresses", "addr_dup_4", {"place_id": "pl_county"}),
    ("addresses", "new", {"place_id": "missing"}),
    ("documents", "new", {"person_ids": ["missing"]}),
    ("volumes", "new", {"place_id": "missing"}),
    ("documents", "new", {"address_id": "missing"}),
    ("volumes", "new", {"title": ["invalid"]}),
])
def test_invalid_registry_links(tmp_path, capsys, kind, entry, patch):
    store = _workspace(tmp_path)
    before = _snapshot(store.root)
    _run(store, capsys, "upsert", kind, entry, json.dumps(patch), error="missing" if "missing" in str(patch)
         else {"places": "cycle", "addresses": "ev_birth", "volumes": "Invalid"}[kind])
    assert _snapshot(store.root) == before


def _outdated_place(store):
    places = read_json(store.places_path())
    places["pl_county"]["jurisdictions"] = [{"kind": "parish", "volume_ids": ["old", "older"]}]
    write_json_atomic(store.places_path(), places)


@pytest.mark.parametrize("patch", [
    {"history": {"sources": "County map"}},
    {"jurisdictions": [{"kind": "civil_registry", "volume_ids": ["vol_parish"]},
                       {"kind": "parish", "volume_ids": ["old", "older"]}]},
    {"jurisdictions": [{"volume_ids": ["older", "vol_parish", "old"]}]},
    {"jurisdictions": [{"volume_ids": ["older"]}]},
])
def test_upsert_keeps_stored_volumes(tmp_path, capsys, patch):
    store = _workspace(tmp_path)
    _outdated_place(store)
    cmd = ["upsert", "places", "pl_county", json.dumps(patch)]
    before = _snapshot(store.root)
    expected = dict(read_json(store.places_path())["pl_county"], **patch)
    assert _run(store, capsys, *cmd, "--dry-run")["dry_run"]
    assert _snapshot(store.root) == before
    assert "sync" in _run(store, capsys, *cmd)
    assert read_json(store.places_path())["pl_county"] == expected


@pytest.mark.parametrize("key,patch,error", [
    ("pl_county", {"jurisdictions": [{"volume_ids": ["old", "missing"]}]}, "Unknown volume: missing"),
    ("pl_new", {"jurisdictions": [{"volume_ids": ["old"]}]}, "Unknown volume: old"),
    ("pl_county", {"parent_place_id": "old"}, "Unknown place: old"),
    ("pl_county", {"jurisdictions": [{"volume_ids": "old"}]}, "volume_ids must be a list"),
])
def test_upsert_checks_new_links(tmp_path, capsys, key, patch, error):
    store = _workspace(tmp_path)
    _outdated_place(store)
    before = _snapshot(store.root)
    for flags in ([], ["--dry-run"]):
        _run(store, capsys, "upsert", "places", key, json.dumps(patch), *flags, error=error)
    assert _snapshot(store.root) == before


def test_batch_checks_links_after_each_step(tmp_path):
    store = _workspace(tmp_path)
    _outdated_place(store)
    before = _snapshot(store.root)
    step = {"op": "registry upsert", "kind": "places", "id": "pl_county",
            "entry": {"jurisdictions": [{"volume_ids": ["old", "vol_parish"]}]}}
    restore = dict(step, entry={"jurisdictions": [{"volume_ids": ["older"]}]})
    for dry_run in (True, False):
        result = run_manifest(store.root, {"steps": [step, restore]}, dry_run=dry_run)
        assert not result["ok"] and "Unknown volume: older" in result["steps"][1]["error"]
        assert _snapshot(store.root) == before
        assert run_manifest(store.root, {"steps": [step]}, dry_run=dry_run)["ok"]
        if dry_run:
            assert _snapshot(store.root) == before
    assert read_json(store.places_path())["pl_county"]["jurisdictions"] == step["entry"]["jurisdictions"]


def test_upsert_keeps_existing_place_chain_but_checks_new_parent(tmp_path, capsys):
    store = _workspace(tmp_path)
    places = read_json(store.places_path())
    places["pl_hilltown-dup"]["parent_place_id"] = "gone"
    write_json_atomic(store.places_path(), places)
    _run(store, capsys, "upsert", "places", "pl_mill", '{"name":"Old Mill"}')
    _run(store, capsys, "upsert", "places", "pl_county", '{"parent_place_id":"pl_hilltown-dup"}',
         error="Unknown place: gone")


@pytest.mark.parametrize("kind,stored,patch", [
    ("addresses", {"place_id": "old"}, {"label": "No. 5"}),
    ("places", {"parent_place_id": "old"}, {"name": "North Hill"}),
    ("volumes", {"extra": {"record_id": "old"}}, {"title": "Parish book"}),
    ("documents", {"person_ids": ["old"]}, {"person_ids": ["P1", "old"]}),
    ("branches", {"line_slug": "hill", "slug": "west", "name": "West", "relation_type": "direct",
                  "founder_ids": ["old"]}, {"founder_ids": ["old", "P1"]}),
    ("organizations", {"name": "Club", "seat_place_id": "old", "seat_address_id": "gone",
                       "sources": ["lost"]}, {"name": "Hill Club"}),
])
def test_upsert_keeps_stored_links(tmp_path, capsys, kind, stored, patch):
    store = _workspace(tmp_path)
    if kind == "branches":
        store.save_project(dict(store.load_project(), lineages=[{"slug": "hill"}]))
    path = getattr(store, kind + "_path")()
    write_json_atomic(path, dict(read_json(path, {}), entry=stored))
    assert "sync" in _run(store, capsys, "upsert", kind, "entry", json.dumps(patch))
    assert read_json(path)["entry"] == dict(stored, id="entry", **patch)


@pytest.mark.parametrize("kind,stored,patch,error", [
    ("volumes", {"extra": {"record_id": "old"}}, {"extra": {"record_id": "new"}}, "Unknown record: new"),
    ("organizations", {"name": "Club", "sources": ["old"]}, {"sources": ["old", "new"]}, "sources[1]: new"),
    ("organizations", {"name": "Club", "sources": ["   "]}, {"name": "Hill Club"}, "Unknown record in entry.sources[0]"),
])
def test_upsert_rejects_new_record_link(tmp_path, capsys, kind, stored, patch, error):
    store = _workspace(tmp_path)
    path = getattr(store, kind + "_path")()
    write_json_atomic(path, dict(read_json(path, {}), entry=stored))
    _run(store, capsys, "upsert", kind, "entry", json.dumps(patch), error=error)
    assert read_json(path)["entry"] == stored


def test_ambiguous_documents(tmp_path, capsys):
    store = _workspace(tmp_path)
    write_json_atomic(store.documents_path(), [{"id": "dup"}, {"id": "dup"}])
    before = _snapshot(store.root)
    for action in (["show", "documents", "dup"], ["upsert", "documents", "dup", "{}"]):
        _run(store, capsys, *action, error="Ambiguous")
    assert _snapshot(store.root) == before


@pytest.mark.parametrize("kind,key,as_list", [
    ("documents", "doc_old", False), ("documents", "doc_old", True),
    ("addresses", "addr_old", False), ("places", "pl_county", False), ("volumes", "vol_old", False),
])
def test_registry_removal(tmp_path, capsys, kind, key, as_list):
    store = _workspace(tmp_path)
    path = getattr(store, kind + "_path")()
    if as_list:
        write_json_atomic(path, [{"id": "other"}])
    original = read_json(path, {})
    if kind != "places":
        _run(store, capsys, "upsert", kind, key, "{}")
    project = store.load_project()
    store.save_project(dict(project, settings={"entity_ids": [key]}))
    cmd = ["remove", kind, key]
    before = _snapshot(store.root)
    for flags in ([], ["--dry-run"]):
        _run(store, capsys, *cmd, *flags, error="project.json")
    assert _snapshot(store.root) == before
    store.save_project(project)
    before = _snapshot(store.root)
    assert f"data/{kind}.json" in _run(store, capsys, *cmd, "--dry-run")["files"]
    assert _snapshot(store.root) == before
    result = _run(store, capsys, *cmd, "--reason", "Duplicate")
    assert result["log_id"] and "sync" in result
    if kind == "places":
        del original[key]
    assert read_json(path) == original
    _run(store, capsys, "show", kind, key, error="Unknown")


def test_registry_removal_blocks_nested_and_event_links(tmp_path, capsys):
    store = _workspace(tmp_path)
    write_json_atomic(store.documents_path(), [{"id": "d1"}, {"id": "d2", "links": [{"document_id": "d1"}]}])
    before = _snapshot(store.root)
    _run(store, capsys, "remove", "addresses", "addr_dup_4", error="ev_birth")
    _run(store, capsys, "remove", "documents", "d1", error="document_id")
    assert _snapshot(store.root) == before


def test_address_merge_retargets_events(tmp_path, capsys):
    store = _workspace(tmp_path)
    addresses = read_json(store.addresses_path())
    addresses["addr_dup_4"]["cadastral"] = {"section": "A", "area": {"yards": 2}}
    addresses["addr_keep"] = {"place_id": "pl_hilltown-dup", "cadastral": {"area": {"feet": 1}}}
    addresses["untouched"] = {"label": "Garden"}
    write_json_atomic(store.addresses_path(), addresses)
    write_json_atomic(store.documents_path(), [{"id": "d", "address_ids": ["addr_dup_4", "addr_keep"]}])
    cmd = ["merge", "addresses", "addr_keep", "addr_dup_4", "--reason", "Same house"]
    before = _snapshot(store.root)
    plan = _run(store, capsys, *cmd, "--dry-run")
    assert plan["dry_run"] and "ev_birth" in plan["event_ids"]
    assert "data/documents.json" in plan["files"] and _snapshot(store.root) == before
    result = _run(store, capsys, *cmd)
    assert result["log_id"] and "sync" in result
    after = read_json(store.addresses_path())
    assert set(after) == {"addr_keep", "untouched"} and after["untouched"] == addresses["untouched"]
    assert after["addr_keep"]["cadastral"] == {"section": "A", "area": {"feet": 1, "yards": 2}}
    assert after["addr_keep"]["legacy_ids"] == ["addr_dup_4"]
    assert read_json(store.documents_path())[0]["address_ids"] == ["addr_keep"]
    assert read_json(store.event_shard_path({"id": "ev_birth"}))["ev_birth"]["address_id"] == "addr_keep"
    with sqlite3.connect(default_db_path(store.root)) as con:
        assert con.execute("SELECT address_id FROM events WHERE id='ev_birth'").fetchone() == ("addr_keep",)
        assert not con.execute("SELECT id FROM addresses WHERE id='addr_dup_4'").fetchall()
    audit = read_json(next((Path(store.data_dir) / "merges").glob("*.json")))
    old = {e["id"]: e["old"] for e in audit["changes"]["data/addresses.json"]["entries"]}
    assert old == {k: addresses[k] for k in ("addr_keep", "addr_dup_4")}


@pytest.mark.parametrize("conflict", ["place_id", "label", "cadastral.section", "unknown_link", "log"])
def test_address_merge_refusals(tmp_path, capsys, conflict):
    store = _workspace(tmp_path)
    addresses = read_json(store.addresses_path())
    addresses["addr_dup_4"]["cadastral"] = {"section": "A"}
    keep = addresses["addr_keep"] = {"place_id": "pl_hilltown-dup"}
    if conflict == "log":
        from engine.core.storage import append_jsonl
        append_jsonl(store.log_month_path("1900-01"), {"address_id": "addr_dup_4"})
    elif conflict == "cadastral.section":
        keep["cadastral"] = {"section": "B"}
    else:
        keep[conflict] = {"place_id": "pl_county", "label": "No. 5", "unknown_link": "addr_dup_4"}[conflict]
    write_json_atomic(store.addresses_path(), addresses)
    before = _snapshot(store.root)
    for flags in ([], ["--dry-run"]):
        _run(store, capsys, "merge", "addresses", "addr_keep", "addr_dup_4", *flags, error=conflict)
    assert _snapshot(store.root) == before


def test_keyed_documents_without_redundant_id(tmp_path, capsys):
    store = _workspace(tmp_path)
    write_json_atomic(store.documents_path(), {"photo": {"person_ids": ["P1"]}, "map": {"caption": "Map"}})
    assert "sync" in _run(store, capsys, "upsert", "documents", "photo", '{"caption":"Portrait"}')
    assert read_json(store.documents_path())["map"] == {"caption": "Map"}
    with sqlite3.connect(default_db_path(store.root)) as con:
        assert con.execute("SELECT id FROM documents ORDER BY id").fetchall() == [("map",), ("photo",)]


def test_nested_document_reference(tmp_path, capsys):
    store = _workspace(tmp_path)
    before = _snapshot(store.root)
    for link in ("document_id", "record_id", "residence_address_id"):
        patch = json.dumps({"links": [{link: "missing"}]})
        _run(store, capsys, "upsert", "documents", "photo", patch, error="missing")
    assert _snapshot(store.root) == before


def test_branch_registry_lifecycle(tmp_path, capsys):
    store = _workspace(tmp_path)
    store.save_project(dict(store.load_project(), lineages=[{"slug": "millers"}]))
    fields = {"line_slug": "millers", "slug": "hill", "name": "Hill",
              "founder_ids": ["P1"], "relation_type": "unlinked"}
    cmd = ["upsert", "branches", "millers/hill"]
    for key, value in [("line_slug", "other"), ("founder_ids", ["missing"]),
                       ("relation_type", "guess"), ("founder_ids", [])]:
        _run(store, capsys, *cmd, json.dumps(dict(fields, **{key: value})), error=key)
    _run(store, capsys, *cmd, json.dumps(fields), "--dry-run")
    assert _run(store, capsys, "list", "branches") == []
    _run(store, capsys, *cmd, json.dumps(fields))
    _run(store, capsys, *cmd, '{"relation_type":"probable"}')
    assert _run(store, capsys, "show", "branches", "millers/hill")["relation_type"] == "probable"
    _run(store, capsys, "remove", "branches", "millers/hill", "--reason", "Duplicate")
    assert _run(store, capsys, "list", "branches") == []


def test_migrate_book_metadata(tmp_path, capsys):
    import hashlib
    store = _workspace(tmp_path)
    store.save_project(dict(store.load_project(), lineages=[{"slug": "millers", "name": "Millers"}]))
    path = Path(store.data_dir) / "story.md"
    path.write_text("Old.", encoding="utf-8")
    plan = {"stories": {"data/story.md": {"expected_sha256": hashlib.sha256(b"Old.").hexdigest(),
            "body": "---\nid: mill\ntype: family_history\nlineage: millers\n---\n\nOld."}},
            "lineages": {"millers": {"main_story": "wrong"}}}
    def execute(*args):
        return main(["--root", store.root, "book", "migrate", json.dumps(plan), *args])
    assert execute() == 2 and "main_story" in capsys.readouterr().err
    plan["lineages"]["millers"]["main_story"] = "mill"
    assert execute("--dry-run") == 0
    assert path.read_text() == "Old."
    assert execute() == execute() == 0
    assert store.load_project()["lineages"][0] == {"slug": "millers", "name": "Millers", "main_story": "mill"}
    path.write_text("Concurrent update.", encoding="utf-8")
    assert execute() == 2 and path.read_text() == "Concurrent update."


def test_snapshot_exclusion_settings(tmp_path, capsys):
    store = _workspace(tmp_path)
    store.save_project(dict(store.load_project(), lineages=[{"slug": "millers", "name": "Millers"}]))
    def update(value):
        patch = {"lineages": {"millers": {"mvcr_exclude": value}}}
        return main(["--root", store.root, "book", "migrate", json.dumps(patch)])
    assert update({"people": ["P1"]}) == 0
    assert update({"people": ["unknown"]}) == 2
    assert update({"branches": ["missing"]}) == 2
    assert store.load_project()["lineages"][0]["mvcr_exclude"] == {"people": ["P1"]}
    assert update(None) == 0
    assert "mvcr_exclude" not in store.load_project()["lineages"][0]


def _check(store, capsys):
    assert main(["--root", store.root, "check"]) == 0
    text = capsys.readouterr().out
    assert main(["--root", store.root, "check", "--json"]) == 0
    return text, json.loads(capsys.readouterr().out)["unknown_volume_refs"]


def test_check_is_quiet_when_every_volume_exists(tmp_path, capsys):
    text, refs = _check(_workspace(tmp_path), capsys)
    assert "unknown volume" not in text and refs == []


@pytest.mark.parametrize("as_list", [False, True])
def test_check_sums_up_unknown_volumes_in_one_line(tmp_path, capsys, as_list):
    store = _workspace(tmp_path)
    _outdated_place(store)
    scan = {"id": "doc_scan", "caption": "Scan", "extra": {"volume_id": "gone"}}
    fine = {"id": "doc_fine", "caption": "Page", "extra": {"volume_id": "vol_parish"}}
    write_json_atomic(store.documents_path(), [scan, fine] if as_list else {"doc_scan": scan, "doc_fine": fine})
    text, refs = _check(store, capsys)
    assert text.count("unknown volume") == 1
    assert "3 references to unknown volumes in 2 registry entries. Use check --json for IDs." in text
    assert "older" not in text and "gone" not in text
    assert refs == [{"registry": "places", "id": "pl_county", "volume_ids": ["old", "older"]},
                    {"registry": "documents", "id": "doc_scan", "volume_ids": ["gone"]}]


def test_check_counts_one_unknown_volume(tmp_path, capsys):
    store = _workspace(tmp_path)
    addresses = read_json(store.addresses_path(), {})
    addresses["addr_dup_4"]["extra"] = {"volume_id": "gone"}
    write_json_atomic(store.addresses_path(), addresses)
    text, _ = _check(store, capsys)
    assert "1 reference to unknown volumes in 1 registry entry. Use check --json for IDs." in text
