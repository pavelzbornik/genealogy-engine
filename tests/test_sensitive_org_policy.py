"""Tests for site-controlled living_policy.sensitive_organizations (show/hide) and tagging."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


def _make_ws(tmp_path: Path, sensitive_policy=None) -> Path:
    ws = tmp_path / "ws"
    (ws / "data" / "persons").mkdir(parents=True)
    (ws / "data" / "events" / "unlinked").mkdir(parents=True)
    (ws / "data" / "records").mkdir(parents=True)
    (ws / "data" / "relationships").mkdir(parents=True)
    (ws / "data" / "log").mkdir(parents=True)
    (ws / "data" / "stories").mkdir(parents=True)
    (ws / "pracovni").mkdir(parents=True)

    lp = {"show_on_web": True, "gedcom_redact_living": True, "presumed_dead_after_years": 100}
    if sensitive_policy is not None:
        lp["sensitive_organizations"] = sensitive_policy
    (ws / "project.json").write_text(
        json.dumps({
            "schema_version": 1,
            "id": "demo",
            "locale": "cs",
            "name": "Demo",
            "root_person_id": "I_DEAD",
            "adapters": ["cz"],
            "living_policy": lp,
            "lineages": [],
        }),
        encoding="utf-8",
    )
    (ws / "data" / "places.json").write_text(
        json.dumps({"pl_lipa": {"id": "pl_lipa", "name": "Lípa", "country": "CZ", "lat": 49.3, "lon": 14.15}}),
        encoding="utf-8",
    )
    (ws / "data" / "addresses.json").write_text("{}", encoding="utf-8")
    (ws / "data" / "volumes.json").write_text(
        json.dumps({
            "vol_reg": {
                "id": "vol_reg", "archive": "Archive", "portal": "or.justice.cz",
                "title": "Public Register", "url": "https://or.justice.cz/", "kind": "database",
            }
        }),
        encoding="utf-8",
    )
    (ws / "data" / "organizations.json").write_text("{}", encoding="utf-8")
    (ws / "data" / "persons" / "0.json").write_text(
        json.dumps({
            "I_DEAD": {
                "id": "I_DEAD", "slug": "jan-novak-1890", "given_name": "Jan", "surname": "Novák",
                "sex": "M", "living_override": False,
            },
            "I_LIV": {
                "id": "I_LIV", "slug": "petra-novakova-1985", "given_name": "Petra", "surname": "Nováková",
                "sex": "F", "living_override": True,
            },
        }),
        encoding="utf-8",
    )
    (ws / "data" / "events" / "unlinked" / "0.json").write_text(
        json.dumps({
            "ev_b_dead": {
                "id": "ev_b_dead", "kind": "birth", "status": "accepted",
                "date": {"iso": "1890-01-01", "year": 1890, "precision": "exact"},
                "place_id": "pl_lipa",
                "participants": [{"person_id": "I_DEAD", "role": "principal"}],
            },
            "ev_d_dead": {
                "id": "ev_d_dead", "kind": "death", "status": "accepted",
                "date": {"iso": "1960-05-01", "year": 1960, "precision": "exact"},
                "place_id": "pl_lipa",
                "participants": [{"person_id": "I_DEAD", "role": "principal"}],
            },
            "ev_b_liv": {
                "id": "ev_b_liv", "kind": "birth", "status": "accepted",
                "date": {"iso": "1985-04-10", "year": 1985, "precision": "exact"},
                "place_id": "pl_lipa",
                "participants": [{"person_id": "I_LIV", "role": "principal"}],
            },
        }),
        encoding="utf-8",
    )
    return ws


def test_sensitive_policy_defaults_normalization_and_scaffold(tmp_path: Path):
    from engine.core.organizations import (
        is_sensitive_category_hidden_for_living,
        normalize_sensitive_category,
        sensitive_organization_category,
        sensitive_organization_policy,
    )
    from engine.core.scaffold import init_workspace

    # Missing config fails closed (all 4 categories hide)
    assert sensitive_organization_policy({}) == {
        "health": "hide", "religion": "hide", "union": "hide", "party": "hide",
    }
    assert sensitive_organization_policy({"sensitive_organizations": {"health": "show", "union": "show"}}) == {
        "health": "show", "religion": "hide", "union": "show", "party": "hide",
    }
    assert normalize_sensitive_category("trade_union") == "union"
    assert normalize_sensitive_category("political_party") == "party"
    assert normalize_sensitive_category("health") == "health"
    assert normalize_sensitive_category("religion") == "religion"
    assert is_sensitive_category_hidden_for_living("trade_union", {"sensitive_organizations": {"union": "show"}}) is False
    assert is_sensitive_category_hidden_for_living("trade_union", {}) is True
    assert is_sensitive_category_hidden_for_living("health", {"sensitive_organizations": {"health": "hide"}}) is True
    assert is_sensitive_category_hidden_for_living("political_party", {"sensitive_organizations": {"health": "show"}}) is True
    # Czech disability cooperative stem ('invalidů' / 'invalidní') classifies as health without matching English 'invalid'
    assert sensitive_organization_category("Výrobní družstvo invalidů Lípa") == "health"
    assert sensitive_organization_category("Invalid Data Corp") is None

    # Scaffold includes explicit hide defaults under living_policy.sensitive_organizations
    scaf = tmp_path / "scaf"
    init_workspace(str(scaf), project_id="demo", name="Demo", root_name="Jan Novák", locale="cs", merge_drivers=False)
    proj = json.loads((scaf / "project.json").read_text(encoding="utf-8"))
    assert proj["living_policy"]["sensitive_organizations"] == {
        "health": "hide", "religion": "hide", "union": "hide", "party": "hide",
    }


def test_import_validator_edits_and_org_link_tag_instead_of_blocking(tmp_path: Path):
    from engine.adapters.common.open_data_validator import validate_open_data_entry
    from engine.adapters.cz.open_data import _build_cz_entry
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.edits import update_event
    from engine.core.org_link import link_open_data_organizations
    from engine.core.organizations import add_organization, edit_organization
    from engine.core.writer import apply_record_bundle

    # 1. CZ adapter does NOT neutralize living health/religion/union orgs, keeps full name & URL, tags sensitive_category
    for org_name, expected_cat in [
        ("Spolek pacientů Lípa, z.s.", "health"),
        ("Farní spolek Lípa, z.s.", "religion"),
        ("Odborová organizace železničářů Lípa", "union"),
    ]:
        ent = _build_cz_entry(
            dataset="justice", source_id=f"cz_{expected_cat}",
            given_name="Petra", surname="Nováková", sex="F",
            birth_date="1985-04-10", birth_year=1985, municipality="Lípa",
            role="členka výboru", event_kind="membership",
            record_date="2020-01-01", date_from="2020-01-01",
            organization_name=org_name, organization_kind="Spolek",
            ico="12345678", url="https://or.justice.cz/ias/ui/rejstrik-$firma?ico=12345678&jenPlatne=VSECHNY",
        )
        assert ent["private"] is False
        assert org_name in ent["title"]
        assert "neuvádí" not in ent["summary"]
        assert ent["url"].endswith("&jenPlatne=VSECHNY")
        assert ent.get("sensitive_category") == expected_cat

        ok, errs, _warns = validate_open_data_entry(ent, is_living=True, birth_date="1985-04-10")
        assert ok, f"Expected {expected_cat} to be tagged not blocked, got {errs}"

    # 2. Political party and UDHPSH are allowed, tagged 'party' (not blocked or neutralized), governed by living_policy
    ent_party = _build_cz_entry(
        dataset="justice", source_id="cz_party",
        given_name="Petra", surname="Nováková", sex="F",
        birth_date="1985-04-10", birth_year=1985, municipality="Lípa",
        role="členka", event_kind="membership",
        record_date="2020-01-01", date_from="2020-01-01",
        organization_name="Politická strana Lípa", organization_kind="political_party",
        ico="12345679", url="",
    )
    assert ent_party["private"] is False
    assert ent_party.get("sensitive_category") == "party"
    ok_p, errs_p, _ = validate_open_data_entry(ent_party, is_living=True, birth_date="1985-04-10")
    assert ok_p, f"Expected political_party to be tagged not blocked, got {errs_p}"

    ent_udh = _build_cz_entry(
        dataset="udhpsh", source_id="cz_udh",
        given_name="Petra", surname="Nováková", sex="F",
        birth_date="1985-04-10", birth_year=1985, municipality="Lípa",
        role="dárce", event_kind="other", record_date="2021-01-01", date_from="2021-01-01",
        organization_name="Občanské hnutí Lípa", organization_kind="political_party",
        ico="12345680",
    )
    assert ent_udh["private"] is False
    assert ent_udh["sensitive_category"] == "party"
    assert ent_udh["organization_name"] == "Občanské hnutí Lípa"
    assert ent_udh["organization_kind"] == "political_party"
    assert ent_udh["ico"] == "12345680"
    assert ent_udh["url"] == ""
    assert "dárce" in ent_udh["title"].lower() and "dárce" in ent_udh["summary"].lower()
    assert "člen" not in ent_udh["title"].lower() and "člen" not in ent_udh["summary"].lower()
    ok_u, errs_u, _ = validate_open_data_entry(ent_udh, is_living=True, birth_date="1985-04-10")
    assert ok_u, f"Expected UDHPSH donor entry to validate cleanly, got {errs_u}"

    # UDHPSH without party name fails closed (private=True) so living donors cannot leak unlinked under party=hide
    ent_udh_nameless = _build_cz_entry(
        dataset="udhpsh", source_id="cz_udh_noname",
        given_name="Petra", surname="Nováková", sex="F",
        birth_date="1985-04-10", birth_year=1985, municipality="Lípa",
        role="dárce", event_kind="other", record_date="2021-01-01", date_from="2021-01-01",
        organization_name=None, organization_kind="political_party", ico=None,
    )
    assert ent_udh_nameless["private"] is True

    # JSONL fixture defaults udhpsh event_kind to 'other' and omits broken or.justice.cz URL for Czech party legal form
    from engine.adapters.cz.open_data import search_cz_open_data
    fx_dir = tmp_path / "cz_party_fx"
    fx_dir.mkdir()
    (fx_dir / "udhpsh.jsonl").write_text(json.dumps({
        "source_id": "u_default_kind", "given_name": "Petra", "surname": "Nováková",
        "birth_date": "1985-04-10", "municipality": "Lípa",
        "role": "dárce", "record_date": "2021-01-01",
        "organization_name": "Občanské hnutí Lípa", "ico": "12345680",
    }) + "\n", encoding="utf-8")
    (fx_dir / "justice.jsonl").write_text(json.dumps({
        "source_id": "j_cz_party", "given_name": "Petra", "surname": "Nováková",
        "birth_date": "1985-04-10", "municipality": "Lípa",
        "role": "členka", "date_from": "2020-01-01",
        "organization_name": "Místní hnutí Lípa",
        "organization_kind": "Politická strana, politické hnutí", "ico": "12345681",
    }) + "\n", encoding="utf-8")
    fx_res = search_cz_open_data(fx_dir, ["Nováková"], datasets=["udhpsh", "justice"])
    by_sid = {e["source_id"]: e for e in fx_res["entries"]}
    assert by_sid["u_default_kind"]["event_kind"] == "other"
    assert by_sid["u_default_kind"]["url"] == ""
    assert by_sid["j_cz_party"]["url"] == ""

    # Financial / money fields remain strictly rejected
    bad_money = dict(ent_udh, castka=5000)
    ok_m, errs_m, _ = validate_open_data_entry(bad_money, is_living=True, birth_date="1985-04-10")
    assert not ok_m and any(e.code == "forbidden_field" for e in errs_m)

    # Czech political party IČO must NOT derive a broken or.justice.cz URL
    from engine.core.organizations import derive_register_url
    assert derive_register_url({"cz_ico": "12345680"}, kind="political_party") == ""
    assert "or.justice.cz" in derive_register_url({"cz_ico": "12345680"}, kind="company")

    # 3. Core writer, edits, edit_organization, reasoner allow linking living people to health/religion/union/party
    ws = _make_ws(tmp_path, {"health": "hide", "religion": "hide", "union": "hide", "party": "hide"})
    sync_db(str(ws))
    add_organization(str(ws), "org_health", {"name": "Spolek pacientů Lípa, z.s.", "kind": "association", "identifiers": {"cz_ico": "11111111"}})
    add_organization(str(ws), "org_union", {"name": "Odborová organizace Lípa", "kind": "association", "identifiers": {"cz_ico": "22222222"}})
    add_organization(str(ws), "org_parish", {"name": "Farnost Lípa", "kind": "parish"})
    add_organization(str(ws), "org_party", {"name": "Občanské hnutí Lípa", "kind": "political_party", "identifiers": {"cz_ico": "66666666"}})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_liv_health", "volume_id": "vol_reg", "kind": "membership", "title": "Health club entry"},
            "events": [{
                "id": "ev_liv_health", "kind": "membership",
                "date": {"iso": "2020-01-01", "year": 2020, "precision": "exact"},
                "organization_id": "org_health", "organization_role": "členka",
                "participants": [{"person_id": "I_LIV", "role": "principal"}],
            }],
        },
    )
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_liv_party", "volume_id": "vol_reg", "kind": "other", "title": "Petra Nováková, dárce – Občanské hnutí Lípa (2021)"},
            "events": [{
                "id": "ev_liv_party", "kind": "other",
                "date": {"iso": "2021-01-01", "year": 2021, "precision": "exact"},
                "organization_id": "org_party", "organization_role": "dárce",
                "participants": [{"person_id": "I_LIV", "role": "principal"}],
            }],
        },
    )
    # update_event and edit_organization succeed too
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_liv_union", "volume_id": "vol_reg", "kind": "membership", "title": "Union entry"},
            "events": [{
                "id": "ev_liv_union", "kind": "membership",
                "date": {"iso": "2021-01-01", "year": 2021, "precision": "exact"},
                "participants": [{"person_id": "I_LIV", "role": "principal"}],
            }],
        },
    )
    update_event(str(ws), "ev_liv_union", {"organization_id": "org_union", "organization_role": "členka výboru"})
    edit_organization(str(ws), "org_health", {"summary": "Pacientský spolek v Lípě."})

    # SQLite stores sensitive_category on organizations and keeps political_party url empty (no broken or.justice.cz link)
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rows = {r["id"]: (r["sensitive_category"], r["url"]) for r in con.execute("SELECT id, sensitive_category, url FROM organizations")}
        assert rows["org_health"][0] == "health"
        assert rows["org_union"][0] == "union"
        assert rows["org_parish"][0] == "religion"
        assert rows["org_party"] == ("party", "")
    finally:
        con.close()

    # org_link also links living person's union/health records instead of skipping them
    apply_record_bundle(
        str(ws),
        {
            "record": {
                "id": "rec_liv_rel_link", "volume_id": "vol_reg", "kind": "membership",
                "title": "Farní spolek Lípa",
                "extra": {"org_ico": "33333333", "official_name": "Farní spolek Lípa, z.s.", "role": "členka"},
            },
            "events": [{
                "id": "ev_liv_rel_link", "kind": "membership",
                "date": {"iso": "2022-01-01", "year": 2022, "precision": "exact"},
                "participants": [{"person_id": "I_LIV", "role": "principal"}],
            }],
        },
    )
    refs_file = tmp_path / "org_refs.json"
    refs_file.write_text(
        json.dumps({
            "rec_liv_rel_link": {
                "ico": "33333333", "official_name": "Farní spolek Lípa, z.s.",
                "kind": "Spolek", "seat_municipality": "Lípa", "role": "členka",
            }
        }),
        encoding="utf-8",
    )
    link_res = link_open_data_organizations(str(ws), str(refs_file), apply=True)
    assert link_res["skipped"].get("sensitive_living", 0) == 0
    assert link_res["events_updated"] >= 1


def test_visitor_fts_gedcom_and_book_guard_respect_sensitive_policy(tmp_path: Path):
    from engine.core.book_library import build_guard, guard_problem
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.export_gedcom import export_gedcom
    from engine.core.organizations import add_organization
    from engine.core.writer import apply_record_bundle

    ws = _make_ws(tmp_path, {"health": "hide", "religion": "hide", "union": "hide", "party": "hide"})
    (ws / "data" / "novinky.md").write_text(
        "# Novinky\n\n## 2026-12-25\n"
        "- Nový záznam [Spolek pacientů Květ](/zdroj/rec_liv_h/) a [org](/organizace/liv-health/).\n"
        "- Historický záznam [Nemocniční spolek Starý](/zdroj/rec_dead_h/).\n",
        encoding="utf-8",
    )
    sync_db(str(ws))
    add_organization(str(ws), "org_liv_health", {"name": "Spolek pacientů Květ, z.s.", "kind": "association", "identifiers": {"cz_ico": "44444444"}})
    add_organization(str(ws), "org_dead_health", {"name": "Nemocniční spolek Starý, z.s.", "kind": "association", "identifiers": {"cz_ico": "55555555"}})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_liv_h", "volume_id": "vol_reg", "kind": "membership", "title": "Petra Nováková, Spolek pacientů Květ"},
            "events": [
                {
                    "id": "ev_liv_h", "kind": "membership",
                    "date": {"iso": "2020-01-01", "year": 2020, "precision": "exact"},
                    "organization_id": "org_liv_health", "organization_role": "členka",
                    "participants": [{"person_id": "I_LIV", "role": "principal"}],
                },
                {
                    "id": "ev_liv_h_res", "kind": "residence",
                    "date": {"iso": "2020-01-01", "year": 2020, "precision": "exact"},
                    "place_id": "pl_lipa",
                    "detail": "podle rejstříku (2020)",
                    "participants": [{"person_id": "I_LIV", "role": "principal"}],
                },
            ],
        },
    )
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_dead_h", "volume_id": "vol_reg", "kind": "membership", "title": "Jan Novák, Nemocniční spolek Starý"},
            "events": [{
                "id": "ev_dead_h", "kind": "membership",
                "date": {"iso": "1930-01-01", "year": 1930, "precision": "exact"},
                "organization_id": "org_dead_health", "organization_role": "člen",
                "participants": [{"person_id": "I_DEAD", "role": "principal"}],
            }],
        },
    )

    # Under health=hide: visitor_fts omits living health org, multi-event record, AND its novinky.md bullet; keeps dead ones
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        fts_ids = {(r["entity_type"], r["entity_id"]) for r in con.execute("SELECT entity_type, entity_id FROM visitor_fts")}
        assert ("organization", "org_liv_health") not in fts_ids
        assert ("record", "rec_liv_h") not in fts_ids
        assert ("organization", "org_dead_health") in fts_ids
        assert ("record", "rec_dead_h") in fts_ids
        news_fts = con.execute("SELECT body FROM visitor_fts WHERE entity_type='story' AND entity_id='data/novinky.md'").fetchone()
        assert news_fts is not None
        assert "Květ" not in news_fts[0]
        assert "Starý" in news_fts[0]
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE visitor_fts MATCH 'kvet'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE visitor_fts MATCH 'stary'").fetchone()[0] >= 1
        # GEDCOM: living masked when redact_living=True; when redact_living=False, living hidden org & multi-event rec omitted, dead kept
        ged_full = export_gedcom(con, only_main_component=False, redact_living=False)
        assert "Spolek pacientů Květ" not in ged_full
        assert "Nemocniční spolek Starý" in ged_full
        # Build book guard under health=hide (legacy-style guard without sensitive_organizations too)
        guard_hide = build_guard(con, str(ws), [])
        guard_legacy = dict(guard_hide, living_policy={"show_on_web": True, "gedcom_redact_living": True, "presumed_dead_after_years": 100})
    finally:
        con.close()

    # Flip health -> show: visitor_fts (incl. novinky.md) & GEDCOM now include living org, and existing hide/legacy book guard stays valid!
    proj = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    proj["living_policy"]["sensitive_organizations"]["health"] = "show"
    (ws / "project.json").write_text(json.dumps(proj), encoding="utf-8")
    sync_db(str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        fts_ids = {(r["entity_type"], r["entity_id"]) for r in con.execute("SELECT entity_type, entity_id FROM visitor_fts")}
        assert ("organization", "org_liv_health") in fts_ids
        assert ("record", "rec_liv_h") in fts_ids
        news_fts_show = con.execute("SELECT body FROM visitor_fts WHERE entity_type='story' AND entity_id='data/novinky.md'").fetchone()
        assert news_fts_show is not None and "Květ" in news_fts_show[0]
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_type='story' AND visitor_fts MATCH 'kvet'").fetchone()[0] == 1
        ged_full = export_gedcom(con, only_main_component=False, redact_living=False)
        assert "Spolek pacientů Květ" in ged_full
        ged_web = export_gedcom(con, only_main_component=False, redact_living=True)
        assert "Spolek pacientů Květ" not in ged_web  # GEDCOM living masking unchanged!
        assert guard_problem(con, str(ws), guard_hide) is None
        assert guard_problem(con, str(ws), guard_legacy) is None
        guard_show = build_guard(con, str(ws), [])
    finally:
        con.close()

    # Flip health back from show -> hide: book built under show IS invalidated immediately!
    proj["living_policy"]["sensitive_organizations"]["health"] = "hide"
    (ws / "project.json").write_text(json.dumps(proj), encoding="utf-8")
    sync_db(str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        assert guard_problem(con, str(ws), guard_show) is not None
    finally:
        con.close()

    # Verify party category follows the exact same hide/show/book-guard rules
    add_organization(str(ws), "org_liv_party", {"name": "Strana Obnova Lípa", "kind": "political_party", "identifiers": {"cz_ico": "77777777"}})
    add_organization(str(ws), "org_dead_party", {"name": "Historická strana Sever", "kind": "political_party"})
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_liv_p", "volume_id": "vol_reg", "kind": "other", "title": "Petra Nováková, dárce – Strana Obnova Lípa (2021)"},
            "events": [{
                "id": "ev_liv_p", "kind": "other",
                "date": {"iso": "2021-01-01", "year": 2021, "precision": "exact"},
                "organization_id": "org_liv_party", "organization_role": "dárce",
                "participants": [{"person_id": "I_LIV", "role": "principal"}],
            }],
        },
    )
    apply_record_bundle(
        str(ws),
        {
            "record": {"id": "rec_dead_p", "volume_id": "vol_reg", "kind": "membership", "title": "Jan Novák, Historická strana Sever"},
            "events": [{
                "id": "ev_dead_p", "kind": "membership",
                "date": {"iso": "1925-01-01", "year": 1925, "precision": "exact"},
                "organization_id": "org_dead_party", "organization_role": "člen",
                "participants": [{"person_id": "I_DEAD", "role": "principal"}],
            }],
        },
    )
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        fts_ids = {(r["entity_type"], r["entity_id"]) for r in con.execute("SELECT entity_type, entity_id FROM visitor_fts")}
        assert ("organization", "org_liv_party") not in fts_ids
        assert ("record", "rec_liv_p") not in fts_ids
        assert ("organization", "org_dead_party") in fts_ids
        assert ("record", "rec_dead_p") in fts_ids
        ged_hide = export_gedcom(con, only_main_component=False, redact_living=False)
        assert "Strana Obnova Lípa" not in ged_hide
        assert "Historická strana Sever" in ged_hide
        guard_party_hide = build_guard(con, str(ws), [])
    finally:
        con.close()

    proj["living_policy"]["sensitive_organizations"]["party"] = "show"
    (ws / "project.json").write_text(json.dumps(proj), encoding="utf-8")
    sync_db(str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        fts_ids = {(r["entity_type"], r["entity_id"]) for r in con.execute("SELECT entity_type, entity_id FROM visitor_fts")}
        assert ("organization", "org_liv_party") in fts_ids
        assert ("record", "rec_liv_p") in fts_ids
        ged_show = export_gedcom(con, only_main_component=False, redact_living=False)
        assert "Strana Obnova Lípa" in ged_show
        assert guard_problem(con, str(ws), guard_party_hide) is None
        guard_party_show = build_guard(con, str(ws), [])
    finally:
        con.close()

    proj["living_policy"]["sensitive_organizations"]["party"] = "hide"
    (ws / "project.json").write_text(json.dumps(proj), encoding="utf-8")
    sync_db(str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        assert guard_problem(con, str(ws), guard_party_show) is not None
    finally:
        con.close()
