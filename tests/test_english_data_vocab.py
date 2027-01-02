"""Tests for backward-compatible dual-read English data vocabulary (#17 section (b) 7)."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core import ancestry_query, audit, book_geography, book_model, branches, coverage, desk_research, edits, ideas, reports, research, side_links, side_records
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.database.schema import init_schema


def _memory_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_schema(con)
    return con


def _research_workspace(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test", "locale": "en", "name": "Test Family", "root_person_id": "P1"})
    directory = store.research_dir()
    write_json_atomic(os.path.join(directory, "sources.json"), {
        "S_ARCH": {"id": "S_ARCH", "name": "North Archive", "kind": "archive"},
        "S_REG": {"id": "S_REG", "name": "Parish Register", "kind": "register"},
    })
    write_json_atomic(os.path.join(directory, "requests.json"), {
        "R1": {"id": "R1", "source_id": "S_ARCH", "item_ids": ["Q1"]},
        "R2": {"id": "R2", "source_id": "S_REG", "status": "draft", "item_ids": ["Q2"]},
        "R3": {"id": "R3", "source_id": "S_REG", "status": "sent", "item_ids": ["Q2"]},
        "R4": {"id": "R4", "source_id": "S_REG", "status": "fulfilled", "item_ids": ["Q2"]},
        "R5": {"id": "R5", "source_id": "S_REG", "status": "rejected", "item_ids": ["Q2"]},
        "R6": {"id": "R6", "source_id": "S_REG", "status": "cancelled", "item_ids": ["Q2"]},
    })
    write_json_atomic(os.path.join(directory, "items.json"), {
        "Q1": {"id": "Q1", "title": "Birth of Clara", "status": "to_verify", "person_ids": ["P1"], "extra": {"sources": [{"id": "S_ARCH", "status": "to_verify"}]}},
        "Q2": {"id": "Q2", "title": "Marriage of Martin", "status": "waiting", "person_ids": ["P2"], "extra": {"sources": [{"id": "S_REG", "status": "waiting"}]}},
        "Q3": {"id": "Q3", "title": "Death of Jacob", "status": "in_progress", "person_ids": ["P3"], "extra": {}},
        "Q4": {"id": "Q4", "title": "Origin of Hannah", "status": "closed", "reason": "exhausted", "person_ids": ["P4"], "extra": {}},
        "Q5": {"id": "Q5", "title": "Census of Lukas", "status": "open", "next_step": "Check 1890 census", "person_ids": ["P5"], "extra": {}},
    })
    return store


# ---- 1. Research tracker ----

def test_research_accepts_english_events_reasons_and_results(tmp_path):
    store = _research_workspace(tmp_path)
    research.write_event(store.root, {"kind": "created", "item_ids": ["Q1"], "date": "2026-01-01"})
    research.write_event(store.root, {"kind": "draft", "item_ids": ["Q1"], "request_id": "R1", "date": "2026-01-02"})
    research.write_event(store.root, {"kind": "sent", "item_ids": ["Q1"], "request_id": "R1", "date": "2026-01-03"})
    st_sent = research.status(store.root, today="2026-02-10")
    assert st_sent["overdue_requests"] == ["R1"]
    assert st_sent["request_plan"]["sent"] == ["R1", "R3"]
    assert st_sent["request_plan"]["send_now"] == ["R2"]
    assert set(st_sent["request_plan"]["closed"]) == {"R4", "R5", "R6"}

    research.write_event(store.root, {"kind": "reply", "item_ids": ["Q1"], "request_id": "R1", "date": "2026-02-11"})
    research.write_event(store.root, {"kind": "attempt", "item_ids": ["Q1"], "source_id": "S_REG", "date": "2026-02-12"})
    research.write_event(store.root, {"kind": "next_step", "item_ids": ["Q1"], "next_step": "Inspect index", "date": "2026-02-13"})
    research.write_event(store.root, {"kind": "request_closed", "item_ids": ["Q1"], "request_id": "R1", "result": "fulfilled", "date": "2026-02-14"})
    research.write_event(store.root, {"kind": "closure", "item_ids": ["Q1"], "reason": "resolved", "date": "2026-02-15"})

    st_done = research.status(store.root, today="2026-02-20")
    assert st_done["items"]["Q1"]["next_step"] == "Inspect index"
    assert st_done["overdue_requests"] == []
    assert "R1" in st_done["request_plan"]["closed"]

    # Double closure is rejected even when mixing English and Czech event kinds
    with pytest.raises(ValueError, match="already closed"):
        research.write_event(store.root, {"kind": "uzavreni", "item_ids": ["Q1"], "reason": "deferred", "date": "2026-02-16"})

    # Reopen works and allows closing again with another English reason
    research.write_event(store.root, {"kind": "reopened", "item_ids": ["Q1"], "date": "2026-02-17"})
    for day, reason in ((18, "ruled_out"), (20, "exhausted"), (22, "deferred")):
        research.write_event(store.root, {"kind": "closure", "item_ids": ["Q1"], "reason": reason, "date": f"2026-02-{day:02d}"})
        research.write_event(store.root, {"kind": "znovuotevreni", "item_ids": ["Q1"], "date": f"2026-02-{day + 1:02d}"})

    # Request closed rejects invalid result but accepts rejected/cancelled
    for req_id, res in (("R2", "rejected"), ("R3", "cancelled")):
        research.write_event(store.root, {"kind": "request_closed", "item_ids": ["Q2"], "request_id": req_id, "result": res, "date": "2026-02-20"})

    # Write contract stays unchanged: extra.sources still refuses legacy Czech 'stav'
    with pytest.raises(ValueError, match="Invalid source fields"):
        research.add_item(store.root, {"id": "Q_BAD", "title": "Bad", "extra": {"sources": [{"id": "S_ARCH", "stav": "cekame"}]}})


def test_research_mixed_sequence_validation(tmp_path):
    store = _research_workspace(tmp_path)
    # Reply without prior sent/odeslani fails
    with pytest.raises(ValueError, match="answer without a sent request"):
        research.write_event(store.root, {"kind": "reply", "item_ids": ["Q1"], "request_id": "R1", "date": "2026-01-05"})
    # Czech odeslani followed by English reply succeeds
    research.write_event(store.root, {"kind": "odeslani", "item_ids": ["Q1"], "request_id": "R1", "date": "2026-01-04"})
    research.write_event(store.root, {"kind": "reply", "item_ids": ["Q1"], "request_id": "R1", "date": "2026-01-05"})


def test_research_english_statuses_in_audit_ancestry_reports_and_desk(tmp_path):
    con = _memory_db()
    con.execute("INSERT INTO _meta(key, value) VALUES ('project_json', ?)", (json.dumps({"id": "t", "locale": "en", "root_person_id": "P1"}),))
    for i, st in enumerate(("open", "to_verify", "in_progress", "waiting", "closed", "otevreno", "k_provereni", "probiha", "cekame", "uzavreno"), 1):
        con.execute("INSERT INTO research_items(id, title, status, source_file) VALUES (?, ?, ?, 't')", (f"I{i}", f"Title {i}", st))
    findings = audit.check_research_and_content(con, tmp_path, include_content=False)
    assert [f for f in findings if f.code == "research_invalid_status"] == []

    # Ancestry line_ends_for_items + line_end_reasons understand English statuses & reasons
    store = _research_workspace(tmp_path)
    for pid, name, k in (("P1", "Root", 1), ("P2", "Father", 2), ("P3", "Mother", 3), ("P4", "Grandfather", 4), ("P5", "Grandmother", 5)):
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: {"id": pid, "full_name": name, "sex": "M" if k % 2 == 0 else "F"}})
    for rid, parent, child, role in (("r1", "P2", "P1", "father"), ("r2", "P3", "P1", "mother"), ("r3", "P4", "P2", "father"), ("r4", "P5", "P2", "mother")):
        store.upsert_sharded_dict(store.relationship_shard_path(rid), {
            rid: {"id": rid, "kind": "parent_child", "from_person_id": parent, "to_person_id": child, "role": role, "status": "accepted", "evidence": [{"confidence": "doc"}]}
        })
    sync_db(store.root, force=True)
    with connect_db(default_db_path(store.root)) as db:
        db.execute("UPDATE person_computed SET is_living = 0")
        db.commit()
        ends = ancestry_query.line_ends_report(db, store.root)
        by_pid = {e["person"]["id"]: e for e in ends["ends"]}
        assert by_pid["P3"]["group"] == "open_item"
        assert by_pid["P4"]["group"] == "closed_items"
        assert by_pid["P4"]["items"][0]["reason"] == "exhausted"

        reasons = ancestry_query.line_end_reasons(db, store.root)
        assert reasons["P3"]["code"] == "in_progress"
        assert reasons["P4"]["code"] == "exhausted"
        # Existing behavior preserved: open/otevreno items without searches stay no_search
        assert reasons["P5"]["code"] == "no_search"

        # reports.handoff_report and _end_lines
        handoff = reports.handoff_report(db, store.root, today="2026-02-01")
        in_prog_ids = {row["id"] for row in handoff["in_progress"]}
        assert {"Q2", "Q3", "Q5"} <= in_prog_ids
        assert "Q4" not in in_prog_ids
        lines = "\n".join(reports._end_lines(by_pid["P4"]))
        assert "closed, sources exhausted" in lines

        # desk_research classification and filtering
        assert desk_research._classify({"status": "closed", "reason": "resolved"}, [], [], None, False) == "answered"
        assert desk_research._classify({"status": "closed", "reason": "deferred"}, [], [], None, False) == "closed"
        latest, _ = desk_research._latest(
            [{"id": "e1", "kind": "closure", "reason": "resolved", "date": "2026-01-05"},
             {"id": "e0", "kind": "attempt", "source_id": "S_ARCH", "date": "2026-01-01"}],
            [],
            None,
        )
        assert latest["kind"] == "answered"
        desk = desk_research.Research(db, store.root, {})
        assert desk.page(None, "questions", {"status": "closed", "reason": "vycerpano"}, 0, 10)["total"] == 1
        assert desk.page(None, "questions", {"status": "closed", "reason": "exhausted"}, 0, 10)["total"] == 1


# ---- 2. project.json ----

def test_historical_events_english_czech_and_precedence(tmp_path):
    # ideas._hazard_years accepts English keys & kinds, Czech keys & kinds, and English wins on conflict
    proj_en = {
        "historical_events": [
            {"title": "Typhus outbreak", "from": 1847, "to": 1848, "kind": "disease"},
            {"title": "Border conflict", "from": 1866, "to": 1866, "kind": "war"},
            {"title": "English Name", "nazev": "Czech Name", "from": 1871, "od": 1870, "to": 1871, "do": 1870, "kind": "war", "druh": "valka"},
            {"nazev": "Plague", "od": 1831, "do": 1833, "druh": "mor"},
        ]
    }
    hazards = ideas._hazard_years(proj_en)
    assert hazards[1847] == ("Typhus outbreak", "nemoc")
    assert hazards[1848] == ("Typhus outbreak", "nemoc")
    assert hazards[1866] == ("Border conflict", "valka")
    assert hazards[1871] == ("English Name", "valka")
    assert 1870 not in hazards
    assert hazards[1832] == ("cholera", "nemoc")
    assert 1831 not in hazards

    # audit accepts English keys in historical events file and validates them cleanly
    con = _memory_db()
    proj = {"lineages": [{"slug": "miller", "name": "Miller", "legacy_k": 8}]}
    con.execute("INSERT INTO _meta(key, value) VALUES ('project_json', ?)", (json.dumps(proj),))
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "udalosti.json").write_text(json.dumps([
        {"title": "Valid Event", "from": 1866, "to": 1866, "kind": "war", "sentence": "during the war", "families": ["miller"]},
        {"nazev": "Valid Czech", "od": 1848, "do": 1848, "druh": "stat", "veta": "pri revoluci", "rody": ["miller"]},
    ]), encoding="utf-8")
    ok_findings = [f for f in audit.check_research_and_content(con, tmp_path, include_research=False) if f.code.startswith("udalost")]
    assert ok_findings == []

    # Invalid English fields still report errors
    (tmp_path / "data" / "udalosti.json").write_text(json.dumps([
        {"title": "Broken", "from": 1918, "to": 1914, "kind": "invalid", "sentence": "  ", "families": ["unknown"]},
    ]), encoding="utf-8")
    bad_codes = {f.code for f in audit.check_research_and_content(con, tmp_path, include_research=False)}
    assert {"udalost_invalid_range", "udalost_invalid_kind", "udalost_empty_veta", "udalost_unknown_rod"} <= bad_codes


# ---- 3. branches.json, maps/pictures, side cards, record ID rules ----

def test_branches_accept_side_relation_type(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({
        "id": "test", "locale": "en", "root_person_id": "P1",
        "lineages": [{"slug": "miller", "name": "Miller", "legacy_k": 2, "anchor_person_id": "P2"}],
    })
    for pid, name in (("P1", "Root Miller"), ("P2", "Father Miller"), ("P3", "Uncle Miller"), ("P4", "Cousin Miller")):
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: {"id": pid, "full_name": name, "surname": "Miller", "sex": "M"}})
    for rid, parent, child in (("r1", "P2", "P1"), ("r2", "P2", "P3"), ("r3", "P3", "P4")):
        store.upsert_sharded_dict(store.relationship_shard_path(rid), {
            rid: {"id": rid, "kind": "parent_child", "from_person_id": parent, "to_person_id": child, "role": "father", "status": "accepted", "evidence": [{"confidence": "doc"}]}
        })
    # edits.upsert_registry accepts relation_type="side"
    edits.upsert_registry(store.root, "branches", "b_uncle", {
        "line_slug": "miller", "slug": "uncle", "name": "Uncle branch",
        "relation_type": "side", "founder_ids": ["P3"], "description": "Side branch",
    })
    sync_db(store.root, force=True)
    with connect_db(default_db_path(store.root)) as con:
        derived = branches.derive(branches.load_inputs(con), "miller")
        assert [p for p in derived["miller"].problems if p.code == "status_conflict"] == []


def test_book_geography_reads_caption_and_popis(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test", "locale": "en", "root_person_id": "P1"})
    crops = tmp_path / "crops"
    crops.mkdir(parents=True, exist_ok=True)
    (crops / "m_en.jpg").write_bytes(b"jpg")
    (crops / "m_cs.jpg").write_bytes(b"jpg")
    (crops / "m_both.jpg").write_bytes(b"jpg")
    places = {
        "pl_en": {"id": "pl_en", "name": "Northfield", "lat": 50.0, "lon": 14.0, "maps_json": json.dumps([{"img": "m_en", "caption": "1838 map"}])},
        "pl_cs": {"id": "pl_cs", "name": "Southfield", "lat": 50.1, "lon": 14.1, "maps_json": json.dumps([{"img": "m_cs", "popis": "Mapa 1840"}])},
        "pl_both": {"id": "pl_both", "name": "Westfield", "lat": 50.2, "lon": 14.2, "maps_json": json.dumps([{"img": "m_both", "caption": "English cap", "popis": "Czech cap"}])},
    }
    geo = book_geography.geography(
        places, [], store.root,
        {"start": "pl_en", "places": ["pl_en", "pl_cs", "pl_both"]},
        set(), lambda s: s,
    )
    captions = {pid: cap for pid, _name, _path, cap in geo.plates}
    assert captions == {"pl_en": "1838 map", "pl_cs": "Mapa 1840", "pl_both": "English cap"}


def test_side_card_match_codes_own_and_group(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test", "locale": "en", "root_person_id": "P1"})
    store.upsert_sharded_dict(store.person_shard_path("P0"), {
        "P0": {"id": "P0", "full_name": "Father Miller", "sex": "M"},
        "P1": {
            "id": "P1", "full_name": "Root Miller", "sex": "M",
            "side_notes": [
                {"name": "Own card", "records": ["rec_baptism_jan_1850"], "matches": {"P2": "own"}},
                {"name": "Group card", "records": ["rec_baptism_anna_1852", "rec_baptism_josef_1854"], "matches": {"P3": "group"}},
            ],
        },
        "P2": {"id": "P2", "full_name": "Jan Miller", "sex": "M"},
        "P3": {"id": "P3", "full_name": "Anna Miller", "sex": "F"},
    })
    for rid, child in (("r1", "P1"), ("r2", "P2"), ("r3", "P3")):
        store.upsert_sharded_dict(store.relationship_shard_path(rid), {
            rid: {"id": rid, "kind": "parent_child", "from_person_id": "P0", "to_person_id": child, "role": "father", "status": "accepted", "evidence": [{"confidence": "doc"}]}
        })
    for eid, pid, year in (("e_p0_b", "P0", 1820), ("e_p1_b", "P1", 1848), ("e_p2_b", "P2", 1850), ("e_p3_b", "P3", 1852)):
        ev = {"id": eid, "kind": "birth", "date": {"year": year, "precision": "year"}, "participants": [{"person_id": pid, "role": "principal"}]}
        store.upsert_sharded_dict(store.event_shard_path(ev), {eid: ev})
    store.upsert_sharded_dict(store.record_shard_path("vol_1"), {
        "rec_baptism_jan_1850": {"id": "rec_baptism_jan_1850", "kind": "baptism", "title": "Baptism Jan"},
        "rec_baptism_anna_1852": {"id": "rec_baptism_anna_1852", "kind": "baptism", "title": "Baptism Anna"},
        "rec_baptism_josef_1854": {"id": "rec_baptism_josef_1854", "kind": "baptism", "title": "Baptism Josef"},
    })
    sync_db(store.root, force=True)
    with connect_db(default_db_path(store.root)) as con:
        rows = {r["id"]: r for r in coverage.build_coverage(con, root=store.root)["queue"]}
    assert "rec_baptism_jan_1850" in rows["P2"]["zapisy"]
    assert "rec_baptism_anna_1852" in rows["P3"]["zapisy"]
    assert "rec_baptism_josef_1854" not in rows["P3"]["zapisy"]


def test_record_id_rules_english_and_czech():
    # coverage.census_year & CENSUS_KEY_RE
    assert coverage.census_year("northfield_scitani_1900_cp13") == 1900
    assert coverage.census_year("northfield_census_1900_cp13") == 1900
    assert coverage.census_year("northfield_census_family_1910") == 1910
    assert coverage.census_year("northfield_census_house_1850_owner_1921") == 1921
    assert coverage.census_year("northfield_baptism_1900") is None
    assert coverage.CENSUS_KEY_RE.search("northfield_census_1890").group(1) == "1890"
    assert coverage.CENSUS_KEY_RE.search("northfield_scitani_1890").group(1) == "1890"
    # Loose trailing year on _census_ never overrides an explicit record date
    assert coverage.record_census_year("northfield_census_anna_1820", 1906, {}) == 1906
    assert coverage.record_census_year("northfield_census_1900_cp13", 1906, {}) == 1900
    assert coverage.record_census_year("northfield_census_family_1910", None, {}) == 1910
    assert coverage.record_census_year("northfield_scitani_family_1900", 1906, {}) == 1900
    wl = coverage.worklist_rows(
        {"I1": {"name": "Anna", "gid": "I1", "fs": None, "by": 1880, "birth": ["1880", "Northfield"], "death": ["", ""],
                "resi": ["", ""], "parents": [], "children": [], "spouses": [], "records": ["northfield_census_anna_1820"]}},
        [{"klic": "northfield_census_anna_1820", "nazev": "Census 1906", "druh": "S", "rok": 1906}],
        {"sources": {}},
        {},
    )
    assert wl[0]["scitani_ctena"] == [1906]

    # side_records.record_of with Czech and English record ID parts
    person = {"name": "Anna Miller", "by": 1820, "death": ["1885"]}
    assert side_records.record_of("northfield_krest_anna_miller_1820", person) is True
    assert side_records.record_of("northfield_baptism_anna_miller_1820", person) is True
    assert side_records.record_of("northfield_baptism_anna_miller_1825", person) is False
    assert side_records.record_of("northfield_umrti_anna_miller_1885", person) is True
    assert side_records.record_of("northfield_death_anna_miller_1885", person) is True
    assert side_records.record_of("northfield_burial_anna_miller_1885", person) is True
    assert side_records.record_of("northfield_death_anna_miller_1890", person) is False
    assert side_records.record_of("northfield_snatek_anna_miller_1845", person) is True
    assert side_records.record_of("northfield_marriage_anna_miller_1845", person) is True
    assert side_records.record_of("northfield_marriage_anna_miller_1825", person) is False
