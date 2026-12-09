"""Tests for `engine report backlog` (prioritized work queue with FS sync and diff)."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core.backlog import (
    TIERS,
    build_backlog,
    diff_backlog,
    format_backlog,
    format_backlog_diff,
)
from engine.core.db import SCHEMA_SQL


def _make_workspace(tmp_path):
    """Create a minimal workspace + SQLite DB exercising P0..P4 backlog items."""
    ws = tmp_path / "ws"
    (ws / "data").mkdir(parents=True)
    (ws / "project.json").write_text(
        json.dumps({"name": "Test", "locale": "en", "root_person_id": "P_ROOT"}),
        encoding="utf-8",
    )
    db_path = ws / "work" / "engine.sqlite"
    db_path.parent.mkdir(parents=True)
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)

    # Persons:
    # - P_ROOT: living root (must NEVER appear in fs_missing_*)
    # - P_ANC_DEAD: non-living direct ancestor without FS ID -> P1 fs_missing_direct_ancestor
    # - P_ANC_LIVE: living direct ancestor without FS ID -> EXCLUDED from FS sync
    # - P_DOC_SIDE: non-living documented side relative without FS ID -> P2 fs_missing_documented
    # - P_MH_SIDE: non-living mh side relative without FS ID -> P3 fs_missing_other
    # - P_DUP1 & P_DUP2: share duplicate FS ID -> P0 duplicate_fs_id
    persons = [
        ("P_ROOT", "Root Person", None, 1, 1, 1, "fam", 1990),
        ("P_ANC_DEAD", "Old Ancestor", None, 1, 0, 1, "doc", 1810),
        ("P_ANC_LIVE", "Living Parent", None, 1, 1, 1, "fam", 1960),
        ("P_DOC_SIDE", "Doc Relative", None, 1, 0, 0, "doc", 1840),
        ("P_MH_SIDE", "MH Relative", None, 1, 0, 0, "mh", 1850),
        ("P_DUP1", "Dup One", "ABCD-123", 1, 0, 0, "doc", 1820),
        ("P_DUP2", "Dup Two", "ABCD-123", 1, 0, 0, "doc", 1825),
    ]
    for pid, name, fsid, in_main, living, is_anc, status, byear in persons:
        con.execute(
            "INSERT INTO persons(id, full_name, familysearch_id, source_file) VALUES (?, ?, ?, 'test')",
            (pid, name, fsid),
        )
        kek = 4 if pid == "P_ANC_DEAD" else (2 if pid == "P_ANC_LIVE" else (1 if pid == "P_ROOT" else None))
        con.execute(
            "INSERT INTO person_computed(person_id, primary_kekule, is_direct_ancestor, in_main_component, "
            "is_living, derived_status, birth_year) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pid, kek, is_anc, in_main, living, status, byear),
        )

    # Disputed vital event -> P1
    con.execute(
        "INSERT INTO events(id, kind, date_iso, status, conflict_note, source_file) "
        "VALUES ('ev_disp', 'birth', '1810-05-01', 'disputed', 'Two dates in import', 'test')"
    )
    con.execute(
        "INSERT INTO event_participants(event_id, person_id, role, source_file) "
        "VALUES ('ev_disp', 'P_ANC_DEAD', 'principal', 'test')"
    )

    # Volume & records: two missing_transcription in same volume (grouped in P3) + one legacy_backfill
    con.execute("INSERT INTO volumes(id, title, archive, source_file) VALUES ('vol_1', 'Parish Book 1', 'SOA', 'test')")
    con.execute(
        "INSERT INTO records(id, volume_id, kind, url, orig_text, private, extraction_state, source_file) "
        "VALUES ('rec_1', 'vol_1', 'church', 'https://example.org/1', '', 0, 'complete', 'test'),"
        "       ('rec_2', 'vol_1', 'church', 'https://example.org/2', '', 0, 'legacy_backfill', 'test')"
    )
    con.execute(
        "INSERT INTO events(id, kind, date_iso, status, source_file) "
        "VALUES ('ev_1', 'birth', '1840-01-01', 'accepted', 'test'),"
        "       ('ev_2', 'death', '1890-01-01', 'accepted', 'test')"
    )
    con.execute(
        "INSERT INTO event_participants(event_id, person_id, role, source_file) "
        "VALUES ('ev_1', 'P_DOC_SIDE', 'principal', 'test'),"
        "       ('ev_2', 'P_DOC_SIDE', 'principal', 'test')"
    )
    con.execute(
        "INSERT INTO event_evidence(event_id, record_id, confidence, source_file) "
        "VALUES ('ev_1', 'rec_1', 'doc', 'test'),"
        "       ('ev_2', 'rec_2', 'doc', 'test')"
    )
    con.execute(
        "INSERT INTO person_records(person_id, record_id, via) "
        "VALUES ('P_DOC_SIDE', 'rec_1', 'event'), ('P_DOC_SIDE', 'rec_2', 'event')"
    )

    # Address without coordinates -> P2
    con.execute("INSERT INTO places(id, name, lat, lon, source_file) VALUES ('pl_1', 'Test Village', 49.0, 14.5, 'test')")
    con.execute(
        "INSERT INTO addresses(id, place_id, house_number, lat, lon, source_file) "
        "VALUES ('addr_1', 'pl_1', '12', NULL, NULL, 'test')"
    )

    # Overdue request (>30 days) -> P0; active thread with next_step -> P2
    # handoff_report reads canonical data/research/ files via research.status(root)
    rdir = ws / "data" / "research"
    rdir.mkdir(parents=True)
    (rdir / "items.json").write_text(
        json.dumps({
            "item_overdue": {"title": "Find military record", "status": "ceka"},
            "item_active": {"title": "Trace parish line", "status": "rozpracovano"},
        }),
        encoding="utf-8",
    )
    (rdir / "requests.json").write_text(
        json.dumps({
            "req_old": {"source_id": "archive_x", "status": "odeslano"},
        }),
        encoding="utf-8",
    )
    (rdir / "events.jsonl").write_text(
        "\n".join([
            json.dumps({
                "id": "re_1",
                "date": "2026-10-01",
                "kind": "odeslani",
                "source_id": "archive_x",
                "request_id": "req_old",
                "item_ids": ["item_overdue"],
                "text": "Sent letter",
            }),
            json.dumps({
                "id": "re_2",
                "date": "2026-12-01",
                "kind": "dalsi_krok",
                "item_ids": ["item_active"],
                "next_step": "Check volume 2",
                "text": "Check volume 2",
            }),
        ]) + "\n",
        encoding="utf-8",
    )

    con.commit()
    return ws, db_path, con


def test_backlog_tiers_and_fs_living_exclusion(tmp_path):
    ws, _, con = _make_workspace(tmp_path)
    try:
        data = build_backlog(con, str(ws), today="2026-12-09")
    finally:
        con.close()

    by_tier_kind = {(x["tier"], x["kind"]): x for x in data["items"]}

    # P0: critical data errors only (duplicate FS ID)
    assert ("P0", "duplicate_fs_id") in by_tier_kind
    assert ("P0", "overdue_request") not in by_tier_kind

    # P1: disputed vital event + non-living direct ancestor without FS ID
    assert ("P1", "disputed_vital_event") in by_tier_kind
    fs_anc_items = [x for x in data["items"] if x["kind"] == "fs_missing_direct_ancestor"]
    assert len(fs_anc_items) == 1
    assert fs_anc_items[0]["refs"] == ["P_ANC_DEAD"]

    # Living persons must NEVER appear in any fs_missing_* item
    all_fs_refs = [ref for x in data["items"] if x["kind"].startswith("fs_missing_") for ref in x["refs"]]
    assert "P_ROOT" not in all_fs_refs
    assert "P_ANC_LIVE" not in all_fs_refs

    # P2: documented non-living FS sync + waiting request (>30d) + research_next_step + address_without_coordinates
    assert by_tier_kind[("P2", "fs_missing_documented")]["count"] == 1
    assert by_tier_kind[("P2", "fs_missing_documented")]["refs"] == ["P_DOC_SIDE"]
    assert ("P2", "overdue_request") in by_tier_kind
    assert ("P2", "research_next_step") in by_tier_kind
    assert ("P2", "address_without_coordinates") in by_tier_kind

    # P3: missing_transcription grouped by volume (2 records in vol_1), legacy_backfill, fs_missing_other
    mt_items = [x for x in data["items"] if x["kind"] == "missing_transcription"]
    assert len(mt_items) == 1
    assert mt_items[0]["key"] == "media:missing_transcription:vol_1"
    assert mt_items[0]["count"] == 2
    assert by_tier_kind[("P3", "legacy_backfill")]["count"] == 1
    assert by_tier_kind[("P3", "fs_missing_other")]["count"] == 1

    # Summary structure covers all 5 tiers
    assert tuple(data["summary"].keys()) == TIERS
    assert data["summary"]["P0"]["total_units"] == 1


def test_backlog_format_filters_and_locales(tmp_path):
    ws, _, con = _make_workspace(tmp_path)
    try:
        data = build_backlog(con, str(ws), today="2026-12-09")
    finally:
        con.close()

    en_txt = format_backlog(data, tier="P1", locale="en")
    assert "=== AGENT WORK BACKLOG ===" in en_txt
    assert "[P1]" in en_txt
    assert "[P2]" not in en_txt

    cs_txt = format_backlog(data, kind="fs_missing_direct_ancestor", locale="cs")
    assert "=== BACKLOG PRÁCE PRO AGENTA ===" in cs_txt
    assert "filtr kind=fs_missing_direct_ancestor" in cs_txt
    assert "P_ANC_DEAD" in cs_txt

    empty_txt = format_backlog(data, kind="nonexistent_kind", locale="en")
    assert "No items matching kind=nonexistent_kind." in empty_txt


def test_backlog_diff(tmp_path):
    ws, _, con = _make_workspace(tmp_path)
    try:
        prev = build_backlog(con, str(ws), today="2026-12-09")
        # Resolve P_ANC_DEAD's missing FS ID and disputed event
        con.execute("UPDATE persons SET familysearch_id = 'NEWF-999' WHERE id = 'P_ANC_DEAD'")
        con.execute("UPDATE events SET status = 'accepted' WHERE id = 'ev_disp'")
        con.commit()
        curr = build_backlog(con, str(ws), today="2026-12-09")
    finally:
        con.close()

    d = diff_backlog(prev, curr)
    assert d["tiers"]["P1"]["delta"] == -2
    assert d["tiers"]["P1"]["by_kind_delta"]["fs_missing_direct_ancestor"] == -1
    assert d["tiers"]["P1"]["by_kind_delta"]["disputed_vital_event"] == -1
    assert "fs_anc:P_ANC_DEAD" in d["resolved_keys"]
    assert "disp:ev_disp" in d["resolved_keys"]
    assert d["added_keys"] == []

    txt = format_backlog_diff(d, locale="en")
    assert "=== BACKLOG DIFF ===" in txt
    assert "P1:" in txt
    assert "fs_missing_direct_ancestor: -1" in txt


def test_backlog_cli_end_to_end(tmp_path, capsys):
    ws, db_path, con = _make_workspace(tmp_path)
    con.close()

    snap = tmp_path / "snap.json"
    rc = main([
        "--root", str(ws),
        "--db", str(db_path),
        "report", "backlog",
        "--no-sync",
        "--today", "2026-12-09",
        "--out", str(snap),
        "--json",
    ])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert snap.exists()
    assert out["summary"]["P0"]["total_units"] == 1

    rc_diff = main([
        "--root", str(ws),
        "--db", str(db_path),
        "report", "backlog",
        "--no-sync",
        "--today", "2026-12-09",
        "--diff", str(snap),
    ])
    assert rc_diff == 0
    diff_out = capsys.readouterr().out
    assert "=== BACKLOG DIFF ===" in diff_out
    assert "Resolved groups: 0, added groups: 0" in diff_out
