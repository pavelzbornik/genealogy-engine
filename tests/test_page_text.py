"""The page_text record kind: a register page kept as text, with no persons or events, and its migration."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.audit import check_extraction
from engine.core.db import default_db_path
from engine.core.edits import update_record, upsert_registry
from engine.core.page_text import convert_page_text
from engine.core.reports import missing_report, volume_report
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import ValidationError, apply_record_bundle

PREFIX = "Chance find"
TEXT = "Left 1: Jan Kolář from č. 8, godfather Petr Malý, čp. 8.\nRight 1: Anna, aged 30 years, weaver."


@pytest.fixture
def root(tmp_path):
    ws = str(tmp_path / "ws")
    init_workspace(ws, project_id="ws", name="WS", locale="cs", root_name="Jan Novák", root_sex="M",
                   root_birth_year=1890)
    upsert_registry(ws, "volumes", "vol_x", {"archive": "A", "portal": "p", "title": "Hilltown 3", "url": "",
                                             "kind": "parish"})
    upsert_registry(ws, "volumes", "vol_i", {"archive": "A", "portal": "p", "title": "Index", "url": "",
                                             "kind": "index"})
    upsert_registry(ws, "places", "pl_x", {"name": "Hilltown", "country": "CZ", "jurisdictions": []})
    return ws


def _page(rid="page_1", **fields):
    rec = {"id": rid, "volume_id": "vol_x", "kind": "page_text", "scan": "10",
           "date": {"orig_text": "7. 5. – 18. 11. 1686", "iso": "1686", "year": 1686, "precision": "year"},
           "title": "Hilltown baptisms 1686", "summary": f"{PREFIX}: 2 entries, house čp. 8.",
           "transcription": {"orig": TEXT, "translation": TEXT}}
    rec.update(fields)
    return {k: v for k, v in rec.items() if v is not None}


def _store_record(root, rec):
    path = CanonicalStore(root).record_shard_path(rec["volume_id"])
    write_json_atomic(path, dict(read_json(path, {}), **{rec["id"]: rec}))


def _kind(root, rid, volume="vol_x"):
    return read_json(CanonicalStore(root).record_shard_path(volume), {})[rid]["kind"]


def _codes(root, bundle):
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    return {e["code"] for e in exc.value.errors}


def test_page_text_needs_no_events_or_address(root):
    upsert_registry(root, "addresses", "addr_8", {"place_id": "pl_x", "kind": "house_number", "label": "čp. 8",
                                                  "house_number": "8"})
    text = {"orig": "Hilltown čp. 8: Jan Kolář.\nHilltown čp. 9: Anna."}
    assert not apply_record_bundle(root, {"record": _page(transcription=text)}).get("warnings")
    stored = read_json(CanonicalStore(root).record_shard_path("vol_x"), {})["page_1"]
    assert stored["kind"] == "page_text" and stored["date"]["orig_text"] == "7. 5. – 18. 11. 1686"
    con = sqlite3.connect(default_db_path(root))
    con.row_factory = sqlite3.Row
    try:
        assert con.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM event_evidence WHERE record_id = 'page_1'").fetchone()[0] == 0
        assert [f for f in check_extraction(con) if "page_1" in f.entity_ids] == []
        assert "page_1" not in {r["id"] for r in missing_report(con)["unlinked_records"]}
        check = volume_report(con, "vol_x", scan="10")[0]["scan_check"]
    finally:
        con.close()
    assert check["already_read"] and [r["kind"] for r in check["records"]] == ["page_text"]


def test_an_index_record_still_needs_its_address(root):
    assert _codes(root, {"record": _page(kind="index")}) == {"missing_address_id"}


def test_page_text_refuses_persons_events_and_relationships(root):
    event = {"id": "ev_1", "kind": "baptism", "date": "1686-05-07", "place_id": "pl_x",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    person = {"id": "P1", "full_name": "Jan Kolář", "sex": "M"}
    assert _codes(root, {"record": _page(), "new_persons": [person], "events": [event]}) == {"page_text_has_entities"}
    assert "page_text_has_entities" in _codes(root, {"record": _page(), "new_persons": [person]})
    assert "page_text_has_entities" in _codes(root, {"record": _page(), "relationships": [
        {"id": "rel_1", "kind": "couple", "from_person_id": "P1", "to_person_id": "P2"}]})


@pytest.mark.parametrize("field", ["scan", "summary", "transcription"])
def test_page_text_needs_scan_summary_and_text(root, field):
    assert _codes(root, {"record": _page(**{field: None})}) == {"page_text_incomplete"}


def test_a_cited_act_cannot_become_page_text(root):
    event = {"id": "ev_1", "kind": "baptism", "date": "1686-05-07", "place_id": "pl_x", "address_unresolved": "x",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    apply_record_bundle(root, {"record": _page("act_1", kind="baptism", date="1686-05-07"), "events": [event],
                               "new_persons": [{"id": "P1", "full_name": "Jan Kolář", "sex": "M"}]})
    with pytest.raises(ValueError, match="page_text_has_entities"):
        update_record(root, "act_1", {"kind": "page_text"})
    assert _codes(root, {"record": _page("act_1")}) == {"page_text_has_entities"}


def _migration_workspace(root):
    apply_record_bundle(root, {"record": _page("cited", kind="baptism", date="1686-05-07"),
                               "new_persons": [{"id": "P1", "full_name": "Jan Kolář", "sex": "M"}],
                               "events": [{"id": "ev_1", "kind": "baptism", "date": "1686-05-07", "place_id": "pl_x",
                                           "address_unresolved": "x",
                                           "participants": [{"person_id": "P1", "role": "principal"}]}]})
    _store_record(root, _page("cited", kind="index"))
    _store_record(root, _page("page_1", kind="index", extraction_state="partial"))
    _store_record(root, _page("no_scan", kind="index", scan=None))
    _store_record(root, _page("no_text", kind="index", transcription={"orig": " "}))
    _store_record(root, _page("real_index", kind="index", summary="Index entry: see act 4."))
    _store_record(root, _page("in_index", kind="index", volume_id="vol_i"))
    _store_record(root, _page("act", kind="other"))


def test_migration_converts_only_marked_uncited_index_records(root):
    _migration_workspace(root)
    path = Path(CanonicalStore(root).record_shard_path("vol_x"))
    before = path.read_bytes()
    dry = convert_page_text(root, PREFIX)
    assert dry["dry_run"] is True and path.read_bytes() == before
    assert dry["converted"] == ["page_1"] and dry["by_volume"] == {"vol_x": 1}
    assert {s["id"]: s["reason"] for s in dry["skipped"]} == {
        "cited": "cited", "no_scan": "incomplete", "no_text": "incomplete", "in_index": "index_volume"}
    assert dry["counts"] == {"converted": 1, "skipped": 4, "other_index_records": 1}

    old = json.loads(before)
    done = convert_page_text(root, PREFIX, dry_run=False)
    assert done["converted"] == ["page_1"] and "sync_error" not in done
    old["page_1"]["kind"] = "page_text"
    assert read_json(str(path), {}) == old
    assert convert_page_text(root, PREFIX, dry_run=False)["converted"] == []


@pytest.mark.parametrize("fields, reason", [
    ({"title": "Hilltown, rejstřík křtů 1686"}, "names_an_index"),
    ({"summary": f"{PREFIX}: table décennale, 40 names."}, "names_an_index"),
    ({"id": "hilltown_index_sn10"}, "names_an_index"),
    ({"transcription": {"orig": "Left 1: Jan Kolář.\n", "translation": "Jan Kolář."}}, "single_entry"),
    ({"summary": f"{PREFIX}: Only the Kolář entries, 2."}, "review_pattern"),
])
def test_migration_lists_ambiguous_records_instead_of_converting_them(root, fields, reason):
    rec = _page(kind="index", **fields)
    _store_record(root, rec)
    res = convert_page_text(root, PREFIX, dry_run=False, review="only the")
    assert res["converted"] == [] and _kind(root, rec["id"]) == "index"
    assert res["skipped"] == [{"id": rec["id"], "reason": reason, "title": rec["title"], "summary": rec["summary"]}]
    # A record judged by hand to be a page converts on its own.
    update_record(root, rec["id"], {"kind": "page_text"})
    assert _kind(root, rec["id"]) == "page_text"


def test_migration_refuses_a_broken_review_pattern(root):
    with pytest.raises(ValueError, match="review pattern"):
        convert_page_text(root, PREFIX, review="(")


def test_migration_skips_a_record_only_a_legacy_link_cites(root):
    _store_record(root, _page(kind="index"))
    write_json_atomic(CanonicalStore(root).legacy_record_links_path(), [{"person_id": "P1", "record_id": "page_1"}])
    assert [s["reason"] for s in convert_page_text(root, PREFIX)["skipped"]] == ["cited"]


def test_migration_refuses_an_empty_prefix(root):
    with pytest.raises(ValueError, match="prefix"):
        convert_page_text(root, "  ")


def test_migration_cli(root, capsys):
    _store_record(root, _page(kind="index"))
    args = ["--root", root, "backfill-page-text", "--summary-prefix", PREFIX]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True and _kind(root, "page_1") == "index"
    assert main(args + ["--apply"]) == 0
    assert _kind(root, "page_1") == "page_text"
    assert main(args[:-1] + [" "]) == 2
    assert main(args + ["--review", "("]) == 2
