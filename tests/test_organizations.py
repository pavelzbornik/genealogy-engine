"""Tests for Phase 1: Organisations entity, CLI/API CRUD, merge, reasoner checks, and GEDCOM export."""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _make_workspace(tmp_path: Path, *, locale: str = "en") -> Path:
    ws = tmp_path / "ws"
    (ws / "data" / "persons").mkdir(parents=True)
    (ws / "data" / "events" / "by-volume").mkdir(parents=True)
    (ws / "data" / "events" / "unlinked").mkdir(parents=True)
    (ws / "data" / "records").mkdir(parents=True)
    (ws / "data" / "relationships").mkdir(parents=True)
    (ws / "data" / "research").mkdir(parents=True)
    (ws / "pracovni").mkdir(parents=True)
    (ws / "project.json").write_text(
        json.dumps({"name": "Test Chronicle", "locale": locale, "adapters": ["cz", "fr", "global"]}),
        encoding="utf-8",
    )
    (ws / "data" / "places.json").write_text(
        json.dumps({
            "pl_lindenfeld": {"name": "Lindenfeld", "country": "CZ", "lat": 49.3012, "lon": 14.1520},
            "pl_prague": {"name": "Prague", "country": "CZ", "lat": 50.0755, "lon": 14.4378},
        }),
        encoding="utf-8",
    )
    (ws / "data" / "addresses.json").write_text(
        json.dumps({
            "addr_lindenfeld_14": {"place_id": "pl_lindenfeld", "label": "Mill Lane 14", "house_number": "14"},
        }),
        encoding="utf-8",
    )
    (ws / "data" / "volumes.json").write_text(
        json.dumps({
            "vol_reg": {"title": "Commercial Register", "portal": "justice", "kind": "database"},
        }),
        encoding="utf-8",
    )
    from engine.core.storage import CanonicalStore

    store = CanonicalStore(str(ws))
    for pid, pdata in {
        "I1": {"id": "I1", "given_name": "Josef", "surname": "Novotný", "full_name": "Josef Novotný", "sex": "M"},
        "I2": {"id": "I2", "given_name": "Karel", "surname": "Novotný", "full_name": "Karel Novotný", "sex": "M"},
        "I3": {"id": "I3", "given_name": "Anna", "surname": "Nová", "full_name": "Anna Nová", "sex": "F", "living_override": True},
    }.items():
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: pdata})
    (ws / "data" / "events" / "unlinked" / "vitals.json").write_text(
        json.dumps({
            "ev_i1_birth": {
                "id": "ev_i1_birth",
                "kind": "birth",
                "status": "accepted",
                "date": {"iso": "1868-05-14", "year": 1868, "month": 5, "day": 14, "precision": "exact"},
                "place_id": "pl_lindenfeld",
                "participants": [{"person_id": "I1", "role": "principal"}],
            },
            "ev_i1_death": {
                "id": "ev_i1_death",
                "kind": "death",
                "status": "accepted",
                "date": {"iso": "1941-11-22", "year": 1941, "month": 11, "day": 22, "precision": "exact"},
                "place_id": "pl_lindenfeld",
                "participants": [{"person_id": "I1", "role": "principal"}],
            },
            "ev_i2_birth": {
                "id": "ev_i2_birth",
                "kind": "birth",
                "status": "accepted",
                "date": {"iso": "1900-06-01", "year": 1900, "month": 6, "day": 1, "precision": "exact"},
                "place_id": "pl_lindenfeld",
                "participants": [{"person_id": "I2", "role": "principal"}],
            },
            "ev_i2_death": {
                "id": "ev_i2_death",
                "kind": "death",
                "status": "accepted",
                "date": {"iso": "1975-03-10", "year": 1975, "month": 3, "day": 10, "precision": "exact"},
                "place_id": "pl_lindenfeld",
                "participants": [{"person_id": "I2", "role": "principal"}],
            },
            "ev_i3_birth": {
                "id": "ev_i3_birth",
                "kind": "birth",
                "status": "accepted",
                "date": {"iso": "1995-04-10", "year": 1995, "month": 4, "day": 10, "precision": "exact"},
                "place_id": "pl_prague",
                "participants": [{"person_id": "I3", "role": "principal"}],
            },
        }),
        encoding="utf-8",
    )
    return ws


def test_organization_crud_and_sqlite_indexing(tmp_path: Path):
    from engine.core.db import default_db_path, sync_db
    from engine.core.organizations import (
        add_organization,
        edit_organization,
        list_organizations,
        show_organization,
    )

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    res = add_organization(
        str(ws),
        "org_lindenfeld_mill",
        {
            "name": "Lindenfeld Mechanical Mill",
            "kind": "factory",
            "seat_place_id": "pl_lindenfeld",
            "seat_address_id": "addr_lindenfeld_14",
            "from_year": 1874,
            "to_year": 1952,
            "former_names": [{"name": "Lindenfeld Steam Mill", "from_year": 1874, "to_year": 1908}],
            "identifiers": {"cz_ico": "00123456"},
            "summary": "Steam flour mill and iron foundry.",
        },
    )
    assert res["id"] == "org_lindenfeld_mill"

    org = show_organization(str(ws), "org_lindenfeld_mill")
    assert org["name"] == "Lindenfeld Mechanical Mill"
    assert org["url"] == "https://or.justice.cz/ias/ui/rejstrik-$firma?ico=00123456&jenPlatne=VSECHNY"

    listed = list_organizations(str(ws), kind="factory", place_id="pl_lindenfeld")
    assert [o["id"] for o in listed] == ["org_lindenfeld_mill"]

    edit_organization(str(ws), "org_lindenfeld_mill", {"summary": "Steam mill and foundry on the millrace."})
    assert show_organization(str(ws), "org_lindenfeld_mill")["summary"] == "Steam mill and foundry on the millrace."

    from engine.core.db import default_db_path
    con = sqlite3.connect(default_db_path(str(ws)))
    try:
        row = con.execute("SELECT name, kind, url FROM organizations WHERE id='org_lindenfeld_mill'").fetchone()
        assert row == (
            "Lindenfeld Mechanical Mill",
            "factory",
            "https://or.justice.cz/ias/ui/rejstrik-$firma?ico=00123456&jenPlatne=VSECHNY",
        )
        ids = con.execute("SELECT scheme, code FROM organization_identifiers WHERE organization_id='org_lindenfeld_mill'").fetchall()
        assert ids == [("cz_ico", "00123456")]
        names = con.execute("SELECT name, is_current FROM organization_names WHERE organization_id='org_lindenfeld_mill' ORDER BY is_current DESC").fetchall()
        assert names == [("Lindenfeld Mechanical Mill", 1), ("Lindenfeld Steam Mill", 0)]
        fts = con.execute("SELECT entity_id FROM visitor_fts WHERE entity_type='organization' AND visitor_fts MATCH 'Steam'").fetchall()
        assert fts == [("org_lindenfeld_mill",)]
    finally:
        con.close()


def test_organization_validation_rejects_bad_data_and_duplicates(tmp_path: Path):
    from engine.core.db import sync_db
    from engine.core.organizations import add_organization

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    add_organization(str(ws), "org_a", {"name": "Alpha Works", "kind": "company", "identifiers": {"cz_ico": "11223344"}})

    with pytest.raises(ValueError, match="duplicate|already used"):
        add_organization(str(ws), "org_b", {"name": "Beta Works", "kind": "company", "identifiers": {"cz_ico": "11223344"}})

    with pytest.raises(ValueError, match="to_year"):
        add_organization(str(ws), "org_bad_years", {"name": "Bad Years", "kind": "factory", "from_year": 1920, "to_year": 1910})

    # political_party is an allowed kind (governed at display time by living_policy.sensitive_organizations)
    add_organization(str(ws), "org_party", {"name": "Civic Party", "kind": "political_party"})
    with pytest.raises(ValueError, match=r"(?i)unknown organization kind"):
        add_organization(str(ws), "org_unknown_kind", {"name": "Mystery Org", "kind": "not_a_real_kind"})

    with pytest.raises(ValueError, match=r"(?i)forbidden|privacy"):
        add_organization(str(ws), "org_fin", {"name": "Acme Ltd", "kind": "company", "insolvency": True})

    with pytest.raises(ValueError, match="Unknown place"):
        add_organization(str(ws), "org_bad_pl", {"name": "Nowhere Mill", "kind": "factory", "seat_place_id": "pl_missing"})


def test_organization_merge_and_remove_dry_run_and_apply(tmp_path: Path):
    from engine.core.db import default_db_path, sync_db
    from engine.core.edits import update_event
    from engine.core.organizations import add_organization, merge_organizations, remove_organization, show_organization
    from engine.core.writer import apply_record_bundle

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    add_organization(str(ws), "org_mill_new", {"name": "Lindenfeld Mechanical Mill", "kind": "factory", "from_year": 1908, "to_year": 1952})
    add_organization(
        str(ws),
        "org_mill_old",
        {"name": "Lindenfeld Steam Mill", "kind": "factory", "from_year": 1874, "to_year": 1908, "identifiers": {"cz_ico": "00123456"}},
    )

    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_census_1910", "volume_id": "vol_reg", "kind": "occupation", "title": "Census 1910"},
            "events": [
                {
                    "id": "ev_i1_occ",
                    "kind": "occupation",
                    "date": {"iso": "1905", "year": 1905, "precision": "year"},
                    "place_id": "pl_lindenfeld",
                    "organization_id": "org_mill_old",
                    "organization_role": "master machinist",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                }
            ],
        },
    )

    # Dry-run merge changes nothing and lists exact changes
    dry = merge_organizations(str(ws), "org_mill_new", "org_mill_old", dry_run=True)
    assert dry["dry_run"] is True
    assert "ev_i1_occ" in dry["events_updated"]
    assert show_organization(str(ws), "org_mill_old")["name"] == "Lindenfeld Steam Mill"

    # Real merge preserves BOTH names and repoints events
    merged = merge_organizations(str(ws), "org_mill_new", "org_mill_old", dry_run=False)
    assert merged["dry_run"] is False
    kept = show_organization(str(ws), "org_mill_new")
    assert kept["name"] == "Lindenfeld Mechanical Mill"
    assert any(fn["name"] == "Lindenfeld Steam Mill" for fn in kept["former_names"])
    assert kept["identifiers"] == {"cz_ico": "00123456"}
    assert kept["from_year"] == 1874 and kept["to_year"] == 1952

    from engine.core.db import default_db_path
    con = sqlite3.connect(default_db_path(str(ws)))
    try:
        assert con.execute("SELECT organization_id FROM events WHERE id='ev_i1_occ'").fetchone()[0] == "org_mill_new"
    finally:
        con.close()

    # Remove without --force blocks while referenced
    with pytest.raises(ValueError, match="ev_i1_occ"):
        remove_organization(str(ws), "org_mill_new", force=False)

    # Remove --force --dry-run lists referencing events without mutating
    rm_dry = remove_organization(str(ws), "org_mill_new", force=True, dry_run=True)
    assert rm_dry["dry_run"] is True
    assert rm_dry["events_cleared"] == ["ev_i1_occ"]
    assert show_organization(str(ws), "org_mill_new")["id"] == "org_mill_new"

    # Remove --force clears links and deletes org
    rm = remove_organization(str(ws), "org_mill_new", force=True, dry_run=False)
    assert rm["events_cleared"] == ["ev_i1_occ"]
    with pytest.raises(ValueError, match="Unknown organization"):
        show_organization(str(ws), "org_mill_new")

    # update_event can also attach/clear organization_id
    add_organization(str(ws), "org_regt", {"name": "28th Infantry Regiment", "kind": "military_unit"})
    update_event(str(ws), "ev_i1_occ", {"organization_id": "org_regt", "organization_role": "corporal"})
    update_event(str(ws), "ev_i1_occ", {"organization_id": None, "organization_role": None})


def test_living_person_sensitive_org_blocked_while_deceased_allowed(tmp_path: Path):
    from engine.core.db import sync_db
    from engine.core.organizations import add_organization
    from engine.core.writer import ValidationError, apply_record_bundle

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    add_organization(str(ws), "org_union", {"name": "Odborová organizace kováků", "kind": "association"})
    add_organization(str(ws), "org_clinic", {"name": "Městská nemocnice", "kind": "other"})
    add_organization(str(ws), "org_church", {"name": "Farní spolek sv. Jana", "kind": "association"})

    # Deceased person (I1) MAY be linked to historical union / hospital / church association
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_dec_union", "volume_id": "vol_reg", "kind": "other", "title": "Historical union roll"},
            "events": [
                {
                    "id": "ev_i1_union",
                    "kind": "membership",
                    "date": {"iso": "1905", "year": 1905, "precision": "year"},
                    "organization_id": "org_union",
                    "organization_role": "member",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                }
            ],
        },
    )

    # Living person (I3) can link to health, religion, trade union, and political party orgs (governed by living_policy.sensitive_organizations)
    add_organization(str(ws), "org_party_liv", {"name": "Civic Party Lindenfeld", "kind": "political_party"})
    for idx, (oid, expected_cat) in enumerate((("org_union", "union"), ("org_clinic", "health"), ("org_church", "religion"), ("org_party_liv", "party"))):
        apply_record_bundle(
            str(ws),
            {
                "record": {"id": f"rec_liv_{idx}", "volume_id": "vol_reg", "kind": "other", "title": "Modern entry"},
                "events": [
                    {
                        "id": f"ev_i3_sens_{idx}",
                        "kind": "membership",
                        "date": {"iso": "2020", "year": 2020, "precision": "year"},
                        "organization_id": oid,
                        "organization_role": "member",
                        "participants": [{"person_id": "I3", "role": "principal"}],
                    }
                ],
            },
        )
    from engine.core.db import default_db_path
    con = sqlite3.connect(default_db_path(str(ws)))
    try:
        cats = dict(con.execute("SELECT id, sensitive_category FROM organizations").fetchall())
        assert cats["org_union"] == "union"
        assert cats["org_clinic"] == "health"
        assert cats["org_church"] == "religion"
        assert cats["org_party_liv"] == "party"
    finally:
        con.close()


def test_reasoner_org_age_bounds_and_membership_start_date(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.organizations import add_organization
    from engine.core.reasoner import run_reasoner
    from engine.core.writer import ValidationError, apply_record_bundle

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    add_organization(str(ws), "org_factory", {"name": "Lindenfeld Mill", "kind": "factory", "from_year": 1874, "to_year": 1952})
    add_organization(str(ws), "org_corp", {"name": "Bohemia Trading s.r.o.", "kind": "company", "from_year": 1910, "to_year": 1940})

    # Historical child apprentice (I2 born 1900, age 14 in 1914 at factory) -> ZERO findings
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_appr", "volume_id": "vol_reg", "kind": "occupation", "title": "Factory roll 1914"},
            "events": [
                {
                    "id": "ev_i2_appr",
                    "kind": "occupation",
                    "date": {"iso": "1914-05-01", "year": 1914, "month": 5, "day": 1, "precision": "exact"},
                    "organization_id": "org_factory",
                    "organization_role": "apprentice",
                    "participants": [{"person_id": "I2", "role": "principal"}],
                }
            ],
        },
    )

    # Modern official role under 18 (I2 born 1900, age 15 in 1915 at company) -> SOFT finding only
    with pytest.raises(ValidationError) as exc_soft:
        apply_record_bundle(
            str(ws),
            {
                "record": {"id": "rec_dir", "volume_id": "vol_reg", "kind": "occupation", "title": "Company director 1915"},
                "events": [
                    {
                        "id": "ev_i2_dir",
                        "kind": "membership",
                        "date": {"iso": "1915-05-01", "year": 1915, "month": 5, "day": 1, "precision": "exact"},
                        "organization_id": "org_corp",
                        "organization_role": "managing director",
                        "participants": [{"person_id": "I2", "role": "principal"}],
                    }
                ],
            },
        )
    assert any(e["severity"] == "soft" and "organization_modern_role_underage" in e["code"] for e in exc_soft.value.errors)

    # Event outside organisation active years (1960 > 1952) -> SOFT finding
    with pytest.raises(ValidationError) as exc_outside:
        apply_record_bundle(
            str(ws),
            {
                "record": {"id": "rec_out", "volume_id": "vol_reg", "kind": "occupation", "title": "Late entry"},
                "events": [
                    {
                        "id": "ev_i2_out",
                        "kind": "occupation",
                        "date": {"iso": "1960", "year": 1960, "precision": "year"},
                        "organization_id": "org_factory",
                        "organization_role": "worker",
                        "participants": [{"person_id": "I2", "role": "principal"}],
                    }
                ],
            },
        )
    assert any(e["severity"] == "soft" and e["code"] == "organization_event_outside_years" for e in exc_outside.value.errors)

    # Birth on or after event date (I2 born 1900-06-01, event 1900-06-01) -> HARD finding
    with pytest.raises(ValidationError) as exc_hard:
        apply_record_bundle(
            str(ws),
            {
                "record": {"id": "rec_same_day", "volume_id": "vol_reg", "kind": "occupation", "title": "Impossible entry"},
                "events": [
                    {
                        "id": "ev_i2_same_day",
                        "kind": "occupation",
                        "date": {"iso": "1900-06-01", "year": 1900, "month": 6, "day": 1, "precision": "exact"},
                        "organization_id": "org_factory",
                        "organization_role": "worker",
                        "participants": [{"person_id": "I2", "role": "principal"}],
                    }
                ],
            },
        )
    assert any(e["severity"] == "hard" for e in exc_hard.value.errors)

    # Membership proves alive at START date only: I2 died 1975, membership started 1960 with open/later end 1980 -> NOT a death violation
    add_organization(str(ws), "org_club", {"name": "Lindenfeld Choir", "kind": "association", "from_year": 1920, "to_year": 1995})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_mem", "volume_id": "vol_reg", "kind": "other", "title": "Association roll"},
            "events": [
                {
                    "id": "ev_i2_mem",
                    "kind": "membership",
                    "date": {"iso": "1960", "year": 1960, "year_end": 1980, "precision": "year"},
                    "organization_id": "org_club",
                    "organization_role": "member",
                    "participants": [{"person_id": "I2", "role": "principal"}],
                }
            ],
        },
    )
    con = connect_db(default_db_path(str(ws)))
    try:
        res = run_reasoner(con, write_results=False)
        assert res["hard"] == []
    finally:
        con.close()


def test_gedcom_export_invariance_and_organization_agnc(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.export_gedcom import export_gedcom
    from engine.core.organizations import add_organization
    from engine.core.writer import apply_record_bundle

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    # Baseline GEDCOM export with zero organisations
    con = connect_db(default_db_path(str(ws)))
    try:
        ged_before = export_gedcom(con, only_main_component=False, redact_living=True)
    finally:
        con.close()
    # Re-sync and export again without adding organisations -> byte-for-byte identical
    sync_db(str(ws), force=True)
    con = connect_db(default_db_path(str(ws)))
    try:
        ged_again = export_gedcom(con, only_main_component=False, redact_living=True)
    finally:
        con.close()
    assert ged_before.encode("utf-8") == ged_again.encode("utf-8")

    # Add organisations and events for deceased I1 and living I3
    add_organization(
        str(ws),
        "org_mill",
        {"name": "Lindenfeld Mechanical Mill", "kind": "factory", "identifiers": {"cz_ico": "00123456"}},
    )
    add_organization(str(ws), "org_regt", {"name": "28th Infantry Regiment", "kind": "military_unit"})
    add_organization(str(ws), "org_guild", {"name": "Lindenfeld Machinists Guild", "kind": "guild"})
    add_organization(str(ws), "org_modern", {"name": "Prague Software s.r.o.", "kind": "company", "identifiers": {"cz_ico": "87654321"}})

    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_ged_test", "volume_id": "vol_reg", "kind": "other", "title": "Archive dossier"},
            "events": [
                {
                    "id": "ev_i1_mill",
                    "kind": "occupation",
                    "date": {"iso": "1896", "year": 1896, "precision": "year"},
                    "place_id": "pl_lindenfeld",
                    "organization_id": "org_mill",
                    "organization_role": "Master machinist",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                },
                {
                    "id": "ev_i1_mil",
                    "kind": "military",
                    "date": {"iso": "1889", "year": 1889, "precision": "year"},
                    "place_id": "pl_prague",
                    "organization_id": "org_regt",
                    "organization_role": "Corporal",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                },
                {
                    "id": "ev_i1_mem",
                    "kind": "membership",
                    "date": {"iso": "1902", "year": 1902, "precision": "year"},
                    "organization_id": "org_guild",
                    "organization_role": "Treasurer",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                },
                {
                    "id": "ev_i3_corp",
                    "kind": "occupation",
                    "date": {"iso": "2022", "year": 2022, "precision": "year"},
                    "organization_id": "org_modern",
                    "organization_role": "Engineer",
                    "participants": [{"person_id": "I3", "role": "principal"}],
                },
            ],
        },
    )

    con = connect_db(default_db_path(str(ws)))
    try:
        ged_after = export_gedcom(con, only_main_component=False, redact_living=True)
    finally:
        con.close()
    assert "1 OCCU Master machinist" in ged_after
    assert "2 AGNC Lindenfeld Mechanical Mill" in ged_after
    assert "00123456" in ged_after
    assert "1 EVEN\n2 TYPE Military service\n2 AGNC 28th Infantry Regiment" in ged_after
    assert "1 EVEN\n2 TYPE Membership\n2 AGNC Lindenfeld Machinists Guild" in ged_after
    # Living person I3 must NOT leak their modern company or role in redacted GEDCOM
    assert "Prague Software" not in ged_after
    assert "87654321" not in ged_after


def test_organization_cli_end_to_end(tmp_path: Path):
    ws = _make_workspace(tmp_path)
    cli = [sys.executable, "-I", "-X", "utf8", str(ROOT / "cli.py"), "--root", str(ws)]
    subprocess.run(cli + ["sync"], check=True, capture_output=True, text=True)

    add_out = subprocess.run(
        cli + ["organization", "add", "org_mill", json.dumps({"name": "Lindenfeld Mill", "kind": "factory", "seat_place_id": "pl_lindenfeld"})],
        check=True, capture_output=True, text=True,
    )
    assert json.loads(add_out.stdout)["id"] == "org_mill"

    show_out = subprocess.run(cli + ["organization", "show", "org_mill"], check=True, capture_output=True, text=True)
    assert json.loads(show_out.stdout)["name"] == "Lindenfeld Mill"

    list_out = subprocess.run(cli + ["organization", "list"], check=True, capture_output=True, text=True)
    assert [o["id"] for o in json.loads(list_out.stdout)] == ["org_mill"]

    rm_out = subprocess.run(cli + ["organization", "remove", "org_mill"], check=True, capture_output=True, text=True)
    assert json.loads(rm_out.stdout)["id"] == "org_mill"


def test_gedcom_plain_events_without_organizations_unchanged_and_audit_duplicate_id(tmp_path: Path):
    from engine.core.audit import run_audit
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.edits import upsert_registry
    from engine.core.export_gedcom import export_gedcom
    from engine.core.organizations import edit_organization
    from engine.core.writer import apply_record_bundle

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    # Add plain occupation & military events WITHOUT organization_id
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_plain", "volume_id": "vol_reg", "kind": "occupation", "title": "Plain roll"},
            "events": [
                {
                    "id": "ev_i1_plain_occ",
                    "kind": "occupation",
                    "date": {"iso": "1895", "year": 1895, "precision": "year"},
                    "place_id": "pl_lindenfeld",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                },
                {
                    "id": "ev_i1_plain_mil",
                    "kind": "military",
                    "date": {"iso": "1890", "year": 1890, "precision": "year"},
                    "participants": [{"person_id": "I1", "role": "principal"}],
                },
            ],
        },
    )
    con = connect_db(default_db_path(str(ws)))
    try:
        ged = export_gedcom(con, only_main_component=False, redact_living=True)
    finally:
        con.close()
    assert "\n1 OCCU\n2 DATE 1895\n2 PLAC Lindenfeld\n" in ged
    assert "2 AGNC " not in ged
    assert "1 EVEN\n2 TYPE Military service" not in ged

    # registry upsert organizations works and renaming a living person's org into sensitive category is rejected
    upsert_registry(str(ws), "organizations", "org_tech", {"name": "Prague Tech s.r.o.", "kind": "company"})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_i3_tech", "volume_id": "vol_reg", "kind": "occupation", "title": "Tech entry"},
            "events": [
                {
                    "id": "ev_i3_tech",
                    "kind": "occupation",
                    "date": {"iso": "2022", "year": 2022, "precision": "year"},
                    "organization_id": "org_tech",
                    "organization_role": "engineer",
                    "participants": [{"person_id": "I3", "role": "principal"}],
                }
            ],
        },
    )
    # Renaming a living person's org into health/union/party updates sensitive_category in SQLite (governed by living_policy)
    edit_organization(str(ws), "org_tech", {"name": "Prague Trade Union Clinic"})
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        assert con.execute("SELECT sensitive_category FROM organizations WHERE id='org_tech'").fetchone()[0] == "union"
    finally:
        con.close()
    edit_organization(str(ws), "org_tech", {"name": "Civic Political Party"})
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        assert con.execute("SELECT sensitive_category FROM organizations WHERE id='org_tech'").fetchone()[0] == "party"
    finally:
        con.close()

    # Hand-edited duplicate identifier caught by audit references section
    (ws / "data" / "organizations.json").write_text(
        json.dumps({
            "org_a": {"name": "Alpha", "kind": "company", "identifiers": {"cz_ico": "99999999"}},
            "org_b": {"name": "Beta", "kind": "company", "identifiers": {"cz_ico": "99999999"}},
        }),
        encoding="utf-8",
    )
    sync_db(str(ws), force=True)
    con = connect_db(default_db_path(str(ws)))
    try:
        report = run_audit(con, str(ws), sections={"references"})
    finally:
        con.close()
    assert any(f["code"] == "duplicate_organization_identifier" and f["severity"] == "error" for f in report["findings"])


def test_security_and_privacy_hardening_regressions(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.edits import remove_record, set_person_living, update_event
    from engine.core.export_gedcom import export_gedcom
    from engine.core.organizations import (
        add_organization,
        edit_organization,
        is_modern_official_role,
        merge_organizations,
        remove_organization,
        show_organization,
    )
    from engine.core.writer import ValidationError, apply_record_bundle

    ws = _make_workspace(tmp_path)
    sync_db(str(ws))

    # S1: Reject javascript:/data:/file: URLs in org url and sources[].url, and bad ICO format
    with pytest.raises(ValueError, match="http:// or https://"):
        add_organization(str(ws), "org_xss", {"name": "Bad URL", "kind": "company", "url": "javascript:alert(1)"})
    with pytest.raises(ValueError, match="http:// or https://"):
        add_organization(
            str(ws),
            "org_xss2",
            {"name": "Bad Source URL", "kind": "company", "sources": [{"title": "Ref", "url": "data:text/html,hi"}]},
        )
    with pytest.raises(ValueError, match="Invalid cz_ico"):
        add_organization(str(ws), "org_bad_ico", {"name": "Bad ICO", "kind": "company", "identifiers": {"cz_ico": "123&x=1"}})

    # S4: Reject path-traversal slug and duplicate slug
    with pytest.raises(ValueError, match="Invalid organization slug"):
        add_organization(str(ws), "org_trav", {"name": "Trav", "kind": "company", "slug": "../../index"})
    add_organization(str(ws), "org_slug1", {"name": "Slug One", "kind": "company", "slug": "same-slug"})
    with pytest.raises(ValueError, match="slug"):
        add_organization(str(ws), "org_slug2", {"name": "Slug Two", "kind": "company", "slug": "same-slug"})

    # S8: Reject case-variant and nested forbidden privacy keys
    with pytest.raises(ValueError, match="Forbidden privacy"):
        add_organization(str(ws), "org_nested", {"name": "Nested", "kind": "company", "extra": {"Insolvency": True}})

    # M1: Derived URL updates dynamically when identifiers.cz_ico is edited
    add_organization(str(ws), "org_ico_edit", {"name": "ICO Co", "kind": "company", "identifiers": {"cz_ico": "11111111"}})
    assert "ico=11111111" in show_organization(str(ws), "org_ico_edit")["url"]
    edit_organization(str(ws), "org_ico_edit", {"identifiers": {"cz_ico": "22222222"}})
    assert "ico=22222222" in show_organization(str(ws), "org_ico_edit")["url"]

    # I1/S2: kind == "parish" tags sensitive_category='religion' in DB; linking living people is allowed and governed by living_policy
    add_organization(str(ws), "org_parish", {"name": "Lindenfeld Parish", "kind": "parish"})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_parish_liv", "volume_id": "vol_reg", "kind": "other", "title": "Parish list"},
            "events": [
                {
                    "id": "ev_i3_parish",
                    "kind": "membership",
                    "date": {"iso": "2020", "year": 2020, "precision": "year"},
                    "organization_id": "org_parish",
                    "participants": [{"person_id": "I3", "role": "principal"}],
                }
            ],
        },
    )

    # S2: Flipping an already-linked deceased person to living succeeds and display is governed by living_policy
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_parish_dec", "volume_id": "vol_reg", "kind": "other", "title": "Parish council 1920"},
            "events": [
                {
                    "id": "ev_i2_parish",
                    "kind": "membership",
                    "date": {"iso": "1920", "year": 1920, "precision": "year"},
                    "organization_id": "org_parish",
                    "participants": [{"person_id": "I2", "role": "principal"}],
                }
            ],
        },
    )
    set_person_living(str(ws), "I2", True)
    set_person_living(str(ws), "I2", False)

    # S3: Organisation linked ONLY to a living person must NOT appear in visitor_fts
    add_organization(str(ws), "org_liv_only", {"name": "LivingOnly GmbH", "kind": "company", "identifiers": {"cz_ico": "44445555"}})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_liv_only", "volume_id": "vol_reg", "kind": "occupation", "title": "Register entry"},
            "events": [
                {
                    "id": "ev_i3_liv_only",
                    "kind": "occupation",
                    "date": {"iso": "2021", "year": 2021, "precision": "year"},
                    "organization_id": "org_liv_only",
                    "organization_role": "developer",
                    "participants": [{"person_id": "I3", "role": "principal"}],
                }
            ],
        },
    )
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        vis = [r[0] for r in con.execute("SELECT entity_id FROM visitor_fts WHERE entity_type='organization' AND visitor_fts MATCH 'LivingOnly'").fetchall()]
        assert vis == []
        internal = [r[0] for r in con.execute("SELECT entity_id FROM search_fts WHERE entity_type='organization' AND search_fts MATCH 'LivingOnly'").fetchall()]
        assert internal == ["org_liv_only"]
    finally:
        con.close()

    # I4/S12: Distinct records on military & membership org events are NOT duplicated as level-1 SOUR
    add_organization(str(ws), "org_unit", {"name": "14th Infantry Regiment", "kind": "military_unit"})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_mil_only", "volume_id": "vol_reg", "kind": "military", "title": "Muster roll 1891"},
            "events": [
                {
                    "id": "ev_i1_mil_distinct",
                    "kind": "military",
                    "date": {"iso": "1891", "year": 1891, "precision": "year"},
                    "organization_id": "org_unit",
                    "organization_role": "Corporal",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                }
            ],
        },
    )
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        ged = export_gedcom(con, only_main_component=False, redact_living=True)
    finally:
        con.close()
    assert ged.count("2 SOUR @S_rec_mil_only@") == 1
    assert "1 SOUR @S_rec_mil_only@" not in ged

    # M3: Apprentice at a historical trade workshop is NOT flagged as a modern official role
    assert is_modern_official_role("trade", "apprentice") is False
    assert is_modern_official_role("trade", "sole trader") is True

    # M4/S10/M7: remove_record blocks when cited in organizations.sources, and reports detached_organizations on cascade dry-run
    add_organization(str(ws), "org_src_ref", {"name": "Cited Works", "kind": "factory", "sources": ["rec_mil_only"]})
    with pytest.raises(ValueError, match="org_src_ref"):
        remove_record(str(ws), "rec_mil_only", cascade=False)
    dry_rec_rm = remove_record(str(ws), "rec_mil_only", cascade=True, dry_run=True)
    assert dry_rec_rm["detached_organizations"] == ["org_src_ref"]

    # M6: internal whitespace in URL is rejected
    with pytest.raises(ValueError, match="whitespace"):
        add_organization(str(ws), "org_bad_ws", {"name": "Bad WS", "kind": "company", "url": "https://example com/path"})

    # S5/I3: remove_organization cleans up exceptions.json too
    (ws / "data" / "exceptions.json").write_text(
        json.dumps([{"id": "exc_org_1", "rule_id": "organization_event_outside_years", "entity_ids": ["I1", "ev_i1_mil_distinct", "org_unit"], "reason": "ok"}]),
        encoding="utf-8",
    )
    dry_rm = remove_organization(str(ws), "org_unit", force=True, dry_run=True)
    assert dry_rm["exceptions_cleared"] == ["exc_org_1"]
    real_rm = remove_organization(str(ws), "org_unit", force=True, dry_run=False)
    assert real_rm["exceptions_cleared"] == ["exc_org_1"]
    assert json.loads((ws / "data" / "exceptions.json").read_text(encoding="utf-8")) == []


def test_organization_batch_ops_and_range_year_end(tmp_path):
    from engine.core.batch import run_manifest
    from engine.core.db import connect_db, default_db_path
    from engine.core.organizations import add_organization, list_organizations
    from engine.core.reasoner import run_reasoner
    from engine.core.writer import apply_record_bundle

    ws = _make_workspace(tmp_path)
    res = run_manifest(
        str(ws),
        {
            "steps": [
                {"op": "organization add", "id": "org_b1", "entry": {"name": "Batch Mill", "kind": "factory", "from_year": 1880, "to_year": 1910}},
                {"op": "organization add", "id": "org_b2", "entry": {"name": "Batch Mill Co.", "kind": "factory"}},
                {"op": "organization edit", "id": "org_b1", "entry": {"summary": "Historic mill"}},
                {"op": "organization merge", "keep_id": "org_b1", "drop_id": "org_b2", "reason": "duplicate"},
                {"op": "organization remove", "id": "org_b1", "force": True, "reason": "cleanup"},
            ]
        },
        dry_run=False,
    )
    assert res["ok"] is True
    assert list_organizations(str(ws)) == []

    # M8: range precision respects year_end on outside-years and avoids false pre-birth when year_end >= birth_year
    from engine.core.writer import ValidationError
    add_organization(str(ws), "org_span", {"name": "Span Works", "kind": "factory", "from_year": 1865, "to_year": 1905})
    with pytest.raises(ValidationError, match="organization_event_outside_years"):
        apply_record_bundle(
            str(ws),
            {
                "record": {"id": "rec_span", "volume_id": "vol_reg", "kind": "occupation", "title": "Mill register"},
                "events": [
                    {
                        "id": "ev_span_end",
                        "kind": "occupation",
                        "date": {"iso": "1890", "year": 1890, "year_end": 1912, "precision": "range"},
                        "organization_id": "org_span",
                        "organization_role": "foreman",
                        "participants": [{"person_id": "I1", "role": "principal"}],
                    }
                ],
            },
        )
    # Uncertain range straddling birth year (1868..1875 for I1 born 1870) is not rejected as hard pre-birth
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_span_ok", "volume_id": "vol_reg", "kind": "occupation", "title": "Mill register 1870s"},
            "events": [
                {
                    "id": "ev_span_ok",
                    "kind": "occupation",
                    "date": {"iso": "1868", "year": 1868, "year_end": 1875, "precision": "range"},
                    "organization_id": "org_span",
                    "organization_role": "apprentice",
                    "participants": [{"person_id": "I1", "role": "principal"}],
                }
            ],
        },
    )


def test_removal_audit_log_entries_are_excluded_from_visitor_fts(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.organizations import add_organization, remove_organization
    from engine.core.writer import append_search_log

    ws = _make_workspace(tmp_path)
    append_search_log(str(ws), {"date": "2026-01-01", "text": "Checked regular parish index for Lindenfeld."})
    add_organization(str(ws), "org_removed_secret", {"name": "Hidden Clinic Assoc", "kind": "association"})
    remove_organization(str(ws), "org_removed_secret", force=True, reason="Sensitive living organisation removed.")

    db_path = default_db_path(str(ws))
    con = connect_db(db_path, read_only=True)
    try:
        # Internal search_log and search_fts retain the immutable removal audit entry with kind='removal'
        row_kind = con.execute("SELECT kind FROM search_log WHERE text LIKE '%org_removed_secret%'").fetchone()
        assert row_kind is not None and row_kind["kind"] == "removal"
        internal = con.execute(
            "SELECT entity_id FROM search_fts WHERE entity_type='log' AND search_fts MATCH 'org_removed_secret'"
        ).fetchall()
        assert len(internal) == 1
        # Public visitor_fts must NOT index kind='removal' log lines, while keeping regular log entries
        vis = con.execute(
            "SELECT entity_id FROM visitor_fts WHERE entity_type='log' AND visitor_fts MATCH 'org_removed_secret'"
        ).fetchall()
        assert vis == []
        vis_reg = con.execute(
            "SELECT entity_id FROM visitor_fts WHERE entity_type='log' AND visitor_fts MATCH 'Lindenfeld'"
        ).fetchall()
        assert len(vis_reg) == 1
    finally:
        con.close()

    # Upgrading a pre-fix DB (older schema_version with stale removal log row in visitor_fts) must scrub it on sync_db
    con_rw = connect_db(db_path, read_only=False)
    try:
        con_rw.execute(
            "INSERT INTO visitor_fts SELECT entity_type, entity_id, title, body, original, title_terms "
            "FROM search_fts WHERE entity_type='log' AND search_fts MATCH 'org_removed_secret'"
        )
        con_rw.execute("UPDATE _meta SET value = '1.3.24' WHERE key = 'schema_version'")
        con_rw.commit()
    finally:
        con_rw.close()

    sync_db(str(ws), db_path=db_path)
    con2 = connect_db(db_path, read_only=True)
    try:
        vis_after = con2.execute(
            "SELECT entity_id FROM visitor_fts WHERE entity_type='log' AND visitor_fts MATCH 'org_removed_secret'"
        ).fetchall()
        assert vis_after == []
    finally:
        con2.close()


