"""Tests for pre-commit hooks, soft write checks, place_country_mismatch, and bug fixes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from engine.__main__ import main as cli_main
from engine.core.audit import run_audit
from engine.core.batch import run_manifest
from engine.core.db import connect_db, fts_search, sync_db
from engine.core.edits import add_event_evidence, correct_person_event, link_person_record, unlink_person_record
from engine.core.hooks import HOOK_MARKER, check_staged, check_working_tree, install_hook, uninstall_hook
from engine.core.reasoner import run_reasoner
from engine.core.reports import date_conflicts_report
from engine.core.storage import CanonicalStore


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "ws"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")

    _write_json(
        repo / "project.json",
        {"id": "ws", "title": "Test", "locale": "cs", "root_person_id": "I1", "adapters": ["cz"], "layout": "english"},
    )
    _write_json(
        repo / "data" / "places.json",
        {
            "pl_protivin": {
                "id": "pl_protivin",
                "name": "Protivín",
                "country": "CZ",
                "lat": 49.1982,
                "lon": 14.2175,
                "jurisdictions": [
                    {"kind": "parish", "name": "Protivín", "from_year": 1700, "to_year": 1950, "volume_ids": ["vol_prot"]}
                ],
            },
            "pl_protivin-ia": {
                "id": "pl_protivin-ia",
                "name": "Protivin (Iowa)",
                "country": "US",
                "lat": 43.2155,
                "lon": -92.0907,
            },
        },
    )
    _write_json(
        repo / "data" / "volumes.json",
        {
            "vol_prot": {"id": "vol_prot", "title": "Protivín N", "portal": "digi.ceskearchivy.cz"},
            "vol_other": {"id": "vol_other", "title": "Other Parish", "portal": "digi.ceskearchivy.cz"},
            "vol_fam": {"id": "vol_fam", "title": "Family testimony", "portal": "family", "archive": "Family"},
        },
    )
    _write_json(repo / "data" / "addresses.json", {})
    _write_json(repo / "data" / "branches.json", {})
    _write_json(repo / "data" / "exceptions.json", [])
    _write_json(
        repo / "data" / "records" / "vol_other.json",
        {
            "rec_other": {
                "id": "rec_other",
                "volume_id": "vol_other",
                "kind": "baptism",
                "title": "Other record",
                "date": {"iso": "1850-05-10", "year": 1850, "month": 5, "day": 10, "precision": "exact"},
                "summary": "Baptism",
                "transcription": {"orig": "text", "orig_lang": "de", "translation": "překlad"},
            }
        },
    )
    _write_json(
        repo / "data" / "records" / "vol_fam.json",
        {
            "rec_fam": {
                "id": "rec_fam",
                "volume_id": "vol_fam",
                "kind": "interview",
                "title": "Rozhovor s rodinou",
                "date": {"iso": "2026-11-01", "year": 2026, "month": 11, "day": 1, "precision": "exact"},
                "summary": "Vzpomínka",
                "transcription": {"orig": "Narodil se v květnu.", "orig_lang": "", "translation": ""},
            }
        },
    )
    store = CanonicalStore(str(repo))
    people = {
        "I1": {
            "id": "I1",
            "slug": "jan-novak-1850",
            "given_name": "Jan",
            "surname": "Novák",
            "full_name": "Jan Novák",
            "sex": "M",
            "external_ids": {"familysearch": "ABCD-123"},
        },
        "I2": {
            "id": "I2",
            "slug": "marie-novakova-1852",
            "given_name": "Marie",
            "surname": "Nováková",
            "full_name": "Marie Nováková",
            "sex": "F",
            "external_ids": {"familysearch": "EFGH-456"},
        },
        "I3": {
            "id": "I3",
            "slug": "petr-novak-1875",
            "given_name": "Petr",
            "surname": "Novák",
            "full_name": "Petr Novák",
            "sex": "M",
        },
        "I4": {
            "id": "I4",
            "slug": "anna-novakova-1878",
            "given_name": "Anna",
            "surname": "Nováková",
            "full_name": "Anna Nováková",
            "sex": "F",
        },
    }
    by_shard = {}
    for pid, pdata in people.items():
        shard = Path(store.person_shard_path(pid))
        by_shard.setdefault(shard, {})[pid] = pdata
    for shard, entries in by_shard.items():
        _write_json(shard, entries)
    _write_json(
        repo / "data" / "events" / "unlinked" / "0.json",
        {
            "ev_birth_I1": {
                "id": "ev_birth_I1",
                "kind": "birth",
                "status": "accepted",
                "date": {"iso": "1850-05-10", "year": 1850, "month": 5, "day": 10, "precision": "exact"},
                "place_id": "pl_protivin",
                "participants": [{"person_id": "I1", "role": "principal"}],
                "evidence": [],
            },
            "ev_baptism_I1": {
                "id": "ev_baptism_I1",
                "kind": "baptism",
                "status": "accepted",
                "date": {"iso": "1850-05-12", "year": 1850, "month": 5, "day": 12, "precision": "exact"},
                "place_id": "pl_protivin",
                "participants": [{"person_id": "I1", "role": "principal"}],
                "evidence": [],
            },
            "ev_baptism_I3": {
                "id": "ev_baptism_I3",
                "kind": "baptism",
                "status": "accepted",
                "date": {"iso": "1875-03-01", "year": 1875, "month": 3, "day": 1, "precision": "exact"},
                "place_id": "pl_protivin",
                "participants": [
                    {"person_id": "I3", "role": "principal"},
                    {"person_id": "I1", "role": "father"},
                ],
                "evidence": [],
            },
            "ev_baptism_I4": {
                "id": "ev_baptism_I4",
                "kind": "baptism",
                "status": "accepted",
                "date": {"iso": "1878-07-04", "year": 1878, "month": 7, "day": 4, "precision": "exact"},
                "place_id": "pl_protivin",
                "participants": [
                    {"person_id": "I4", "role": "principal"},
                    {"person_id": "I1", "role": "father"},
                ],
                "evidence": [],
            },
        },
    )
    _write_json(repo / "data" / "relationships" / "0.json", {})
    _write_json(
        repo / "data" / "research" / "items.json",
        {
            "voda-vojtech-1835-umrti": {
                "id": "voda-vojtech-1835-umrti",
                "title": "Úmrtí Vojtěcha Vody 1868 vs 1869",
                "status": "k_provereni",
                "person_ids": ["I1"],
            }
        },
    )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    return repo


# --- 1. Reasoner place_country_mismatch ---

def test_reasoner_place_country_mismatch(tmp_path: Path):
    repo = _make_repo(tmp_path)
    efile = repo / "data" / "events" / "unlinked" / "0.json"
    evs = json.loads(efile.read_text(encoding="utf-8"))
    evs["ev_us_wrong"] = {
        "id": "ev_us_wrong",
        "kind": "death",
        "status": "accepted",
        "date": {"iso": "1931-06-28", "year": 1931, "month": 6, "day": 28, "precision": "exact"},
        "place_id": "pl_protivin",
        "detail": "Protivin, Howard, Iowa",
        "participants": [{"person_id": "I2", "role": "principal"}],
        "evidence": [],
    }
    _write_json(efile, evs)
    res_sync = sync_db(str(repo))
    con = connect_db(res_sync["db_path"], read_only=True)
    try:
        out = run_reasoner(con, write_results=False)
    finally:
        con.close()
    assert any(f["rule_id"] == "place_country_mismatch" and "ev_us_wrong" in f["entity_ids"] for f in out["soft"])

    # Switching to pl_protivin-ia clears the finding
    evs["ev_us_wrong"]["place_id"] = "pl_protivin-ia"
    _write_json(efile, evs)
    res_sync = sync_db(str(repo))
    con = connect_db(res_sync["db_path"], read_only=True)
    try:
        out = run_reasoner(con, write_results=False)
    finally:
        con.close()
    assert not any(f["rule_id"] == "place_country_mismatch" for f in out["soft"])

    # Lowercase "ia" / "mn" tokens must not false-positive; uppercase "IA" must match
    evs["ev_us_wrong"]["place_id"] = "pl_protivin"
    evs["ev_us_wrong"]["detail"] = "folio ia mn"
    _write_json(efile, evs)
    res_sync = sync_db(str(repo))
    con = connect_db(res_sync["db_path"], read_only=True)
    try:
        out = run_reasoner(con, write_results=False)
    finally:
        con.close()
    assert not any(f["rule_id"] == "place_country_mismatch" for f in out["soft"])

    evs["ev_us_wrong"]["detail"] = "Protivin, IA"
    _write_json(efile, evs)
    res_sync = sync_db(str(repo))
    con = connect_db(res_sync["db_path"], read_only=True)
    try:
        out = run_reasoner(con, write_results=False)
    finally:
        con.close()
    assert any(f["rule_id"] == "place_country_mismatch" and "ev_us_wrong" in f["entity_ids"] for f in out["soft"])


# --- 2. Soft write-check guard & --allow-soft ---

def test_write_checks_block_new_soft_unless_allowed(tmp_path: Path):
    repo = _make_repo(tmp_path)
    with pytest.raises(ValueError, match="New soft violations"):
        correct_person_event(str(repo), "I1", "ev_baptism_I1", {"date": "1850-05-01"})

    # Explicit allow_soft lets it through
    res = correct_person_event(str(repo), "I1", "ev_baptism_I1", {"date": "1850-05-01"}, allow_soft=True)
    assert res["id"] == "ev_baptism_I1"


def test_add_evidence_blocks_jurisdiction_mismatch_unless_allowed(tmp_path: Path):
    repo = _make_repo(tmp_path)
    with pytest.raises(ValueError, match="New soft violations"):
        add_event_evidence(str(repo), "I1", "ev_birth_I1", {"record_id": "rec_other", "confidence": "doc"})

    res = add_event_evidence(
        str(repo), "I1", "ev_birth_I1", {"record_id": "rec_other", "confidence": "doc"}, allow_soft=True
    )
    assert res["id"] == "ev_birth_I1"


# --- 3. Git pre-commit hook (hooks.py + CLI) ---

def test_hook_blocks_syntax_duplicates_hard_and_new_soft_ignores_unstaged(tmp_path: Path):
    repo = _make_repo(tmp_path)

    # Non-data file passes
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    assert check_staged(str(repo))["ok"] is True

    # Invalid JSON blocked
    (repo / "data" / "places.json").write_text("{bad", encoding="utf-8")
    _git(repo, "add", "data/places.json")
    r = check_staged(str(repo))
    assert not r["ok"] and any("[json]" in e for e in r["errors"])

    # Conflict markers blocked
    _git(repo, "reset", "--hard", "HEAD")
    (repo / "data" / "news.md").write_text("<<<<<<< ours\nA\n=======\nB\n>>>>>>> theirs\n", encoding="utf-8")
    _git(repo, "add", "data/news.md")
    r = check_staged(str(repo))
    assert not r["ok"] and any("[conflict]" in e for e in r["errors"])

    # Duplicate FS ID blocked
    _git(repo, "reset", "--hard", "HEAD")
    store = CanonicalStore(str(repo))
    pfile = Path(store.person_shard_path("I2"))
    pfile_rel = pfile.relative_to(repo).as_posix()
    persons = json.loads(pfile.read_text(encoding="utf-8"))
    persons["I2"]["external_ids"]["familysearch"] = "ABCD-123"
    _write_json(pfile, persons)
    _git(repo, "add", pfile_rel)
    r = check_staged(str(repo))
    assert not r["ok"] and any("[duplicate_fs_id]" in e for e in r["errors"])

    # New soft (place_country_mismatch) blocked
    _git(repo, "reset", "--hard", "HEAD")
    efile = repo / "data" / "events" / "unlinked" / "0.json"
    evs = json.loads(efile.read_text(encoding="utf-8"))
    evs["ev_us"] = {
        "id": "ev_us",
        "kind": "death",
        "status": "accepted",
        "date": {"iso": "1931-06-28", "year": 1931, "month": 6, "day": 28, "precision": "exact"},
        "place_id": "pl_protivin",
        "detail": "Protivin, Iowa",
        "participants": [{"person_id": "I2", "role": "principal"}],
        "evidence": [],
    }
    _write_json(efile, evs)
    _git(repo, "add", "data/events/unlinked/0.json")
    r = check_staged(str(repo))
    assert not r["ok"] and any("NEW SOFT:place_country_mismatch" in e for e in r["errors"])

    # Clean staged change passes even when another thread leaves invalid unstaged JSON on disk
    _git(repo, "reset", "--hard", "HEAD")
    persons = json.loads(pfile.read_text(encoding="utf-8"))
    persons["I2"]["notes"] = "Verified."
    _write_json(pfile, persons)
    _git(repo, "add", pfile_rel)
    (repo / "data" / "events" / "unlinked" / "0.json").write_text("{half-written", encoding="utf-8")
    r = check_staged(str(repo))
    assert r["ok"], r["errors"]


def test_check_reports_and_repairs_an_event_stored_in_two_shards(tmp_path: Path, capsys):
    repo = _make_repo(tmp_path)
    assert cli_main(["--root", str(repo), "check"]) == 0
    unlinked = repo / "data" / "events" / "unlinked" / "0.json"
    volume = repo / "data" / "events" / "by-volume" / "vol_other.json"
    ev = json.loads(unlinked.read_text(encoding="utf-8"))["ev_birth_I1"]
    _write_json(volume, {"ev_birth_I1": dict(ev, evidence=[{"record_id": "rec_other", "confidence": "doc"}])})
    capsys.readouterr()

    assert cli_main(["--root", str(repo), "check"]) == 1
    out = capsys.readouterr().out
    assert "duplicate_event_copy" in out and "ev_birth_I1" in out and "vol_other.json" in out
    r = check_working_tree(str(repo))
    assert not r["ok"] and any("[duplicate_event_copy]" in e and "ev_birth_I1" in e for e in r["errors"])
    _git(repo, "add", "data/events/by-volume/vol_other.json")
    r = check_staged(str(repo))
    assert not r["ok"] and any("[duplicate_event_copy]" in e and "ev_birth_I1" in e for e in r["errors"])

    # The repair keeps the copy in the shard its record's volume picks and drops the stale one.
    assert cli_main(["--root", str(repo), "check", "--fix-event-copies"]) == 0
    out = capsys.readouterr().out
    assert "ev_birth_I1" in out and "data/events/unlinked/0.json" in out
    assert "ev_birth_I1" not in json.loads(unlinked.read_text(encoding="utf-8"))
    assert "ev_birth_I1" in json.loads(volume.read_text(encoding="utf-8"))
    assert check_working_tree(str(repo))["ok"] is True


def test_event_copy_repair_leaves_copies_it_cannot_place(tmp_path: Path, capsys):
    repo = _make_repo(tmp_path)
    unlinked = repo / "data" / "events" / "unlinked" / "0.json"
    ev = json.loads(unlinked.read_text(encoding="utf-8"))["ev_birth_I1"]
    # Two volume shards, neither of which the event's evidence points to.
    evs = json.loads(unlinked.read_text(encoding="utf-8"))
    del evs["ev_birth_I1"]
    _write_json(unlinked, evs)
    for vol in ("vol_a", "vol_b"):
        _write_json(repo / "data" / "events" / "by-volume" / f"{vol}.json", {"ev_birth_I1": ev})
    assert cli_main(["--root", str(repo), "check", "--fix-event-copies"]) == 1
    for vol in ("vol_a", "vol_b"):
        assert "ev_birth_I1" in json.loads((repo / "data" / "events" / "by-volume" / f"{vol}.json").read_text("utf-8"))
    assert "duplicate_event_copy" in capsys.readouterr().out


def test_hook_install_uninstall_and_cli(tmp_path: Path):
    repo = _make_repo(tmp_path)
    info = install_hook(str(repo))
    hook_path = Path(info["hook"])
    assert hook_path.is_file()
    assert HOOK_MARKER in hook_path.read_text(encoding="utf-8")

    # CLI `check --staged` and `hook check --all`
    assert cli_main(["--root", str(repo), "check", "--staged"]) == 0
    assert cli_main(["--root", str(repo), "hook", "check", "--all"]) == 0
    assert check_working_tree(str(repo))["ok"] is True

    assert uninstall_hook(str(repo))["removed"] is True
    assert not hook_path.exists()

    # Refuses to clobber unmanaged hook without --force
    hook_path.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
    with pytest.raises(RuntimeError):
        install_hook(str(repo), force=False)
    install_hook(str(repo), force=True)
    assert HOOK_MARKER in hook_path.read_text(encoding="utf-8")


# --- 4. report conflicts ignores parent roles and non-accepted events ---

def test_date_conflicts_report_ignores_parent_baptisms(tmp_path: Path):
    repo = _make_repo(tmp_path)
    # I1 has birth 1850-05-10 and baptism 1850-05-12 -> genuine 2-day diff on principal,
    # while his participation as father on I3 (1875) and I4 (1878) MUST NOT appear!
    res = sync_db(str(repo))
    con = connect_db(res["db_path"], read_only=True)
    try:
        conflicts = date_conflicts_report(con)
    finally:
        con.close()
    assert len(conflicts) == 1
    assert conflicts[0]["person_id"] == "I1"
    ev_ids = {e["id"] for e in conflicts[0]["events"]}
    assert ev_ids == {"ev_birth_I1", "ev_baptism_I1"}


# --- 5. fts_search handles hyphenated IDs and operators ---

def test_fts_search_handles_hyphens_and_special_chars(tmp_path: Path):
    repo = _make_repo(tmp_path)
    res = sync_db(str(repo))
    con = connect_db(res["db_path"], read_only=True)
    try:
        hits = fts_search(con, "voda-vojtech", entity_type="research")
        assert len(hits) == 1
        assert hits[0]["entity_id"] == "voda-vojtech-1835-umrti"
        # Special chars must not crash SQLite FTS5
        assert isinstance(fts_search(con, "foo:bar/baz@1"), list)
    finally:
        con.close()


# --- 6. audit exempts family records with empty orig_lang from missing_translation ---

def test_audit_exempts_family_records_from_missing_translation(tmp_path: Path):
    repo = _make_repo(tmp_path)
    res = sync_db(str(repo))
    con = connect_db(res["db_path"], read_only=True)
    try:
        aud = run_audit(con, str(repo), sections=("media",))
    finally:
        con.close()
    fam_findings = [f for f in aud["findings"] if "rec_fam" in f.get("entity_ids", [])]
    assert fam_findings == [], f"Unexpected family media warnings: {fam_findings}"


# --- 7. person unlink-record ---

def test_unlink_person_record_and_batch_op(tmp_path: Path):
    repo = _make_repo(tmp_path)
    link_person_record(str(repo), "I1", "rec_other")
    res = unlink_person_record(str(repo), "I1", "rec_other")
    assert res["removed"] == 1
    with pytest.raises(ValueError, match="No legacy link"):
        unlink_person_record(str(repo), "I1", "rec_other")

    # Works via CLI and batch too
    link_person_record(str(repo), "I2", "rec_other")
    assert cli_main(["--root", str(repo), "person", "unlink-record", "I2", "rec_other"]) == 0


# --- 8. batch deferred reasoner allows coupled two-step date swaps ---

def test_batch_defers_reasoner_for_coupled_swaps_and_catches_final_soft(tmp_path: Path):
    repo = _make_repo(tmp_path)
    # Create a swapped birth/baptism on I2 (birth 1852-10-21, baptism 1852-10-20)
    efile = repo / "data" / "events" / "unlinked" / "0.json"
    evs = json.loads(efile.read_text(encoding="utf-8"))
    evs["ev_birth_I2"] = {
        "id": "ev_birth_I2",
        "kind": "birth",
        "status": "accepted",
        "date": {"iso": "1852-10-21", "year": 1852, "month": 10, "day": 21, "precision": "exact"},
        "place_id": "pl_protivin",
        "participants": [{"person_id": "I2", "role": "principal"}],
        "evidence": [],
    }
    evs["ev_baptism_I2"] = {
        "id": "ev_baptism_I2",
        "kind": "baptism",
        "status": "accepted",
        "date": {"iso": "1852-10-20", "year": 1852, "month": 10, "day": 20, "precision": "exact"},
        "place_id": "pl_protivin",
        "participants": [{"person_id": "I2", "role": "principal"}],
        "evidence": [],
    }
    _write_json(efile, evs)
    sync_db(str(repo))

    # Fix both in one batch: passes cleanly
    fix_manifest = {
        "steps": [
            {"op": "person correct-event", "person_id": "I2", "event_id": "ev_birth_I2", "changes": {"date": "1852-10-20"}},
            {"op": "person correct-event", "person_id": "I2", "event_id": "ev_baptism_I2", "changes": {"date": "1852-10-21"}},
        ]
    }
    out = run_manifest(str(repo), fix_manifest)
    assert out["ok"], out

    # Now try a batch whose final state introduces a NEW soft violation -> must fail in rehearsal & write nothing
    bad_manifest = {
        "steps": [
            {"op": "person correct-event", "person_id": "I2", "event_id": "ev_baptism_I2", "changes": {"date": "1852-10-01"}},
        ]
    }
    bad_out = run_manifest(str(repo), bad_manifest)
    assert not bad_out["ok"]
    assert "New soft violations" in bad_out["steps"][0]["error"]


def test_precommit_hook_rejects_new_non_ascii_entity_id(tmp_path: Path):
    repo = _make_repo(tmp_path)
    pfile = repo / "data" / "persons" / "0.json"
    persons = json.loads(pfile.read_text(encoding="utf-8"))
    persons["françois_bad"] = {"id": "françois_bad", "full_name": "François Bad", "sex": "M"}
    _write_json(pfile, persons)
    _git(repo, "add", "data/persons/0.json")
    res = check_staged(str(repo))
    assert not res["ok"]
    assert any("[invalid_id]" in err and "françois_bad" in err for err in res["errors"])
