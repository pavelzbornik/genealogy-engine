"""Tests for structured election party/list display and party='hide' redaction across FTS and GEDCOM."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.core.db import default_db_path, sync_db
from engine.core.election_party import (
    extract_election_party,
    format_election_party_event_detail,
    format_election_party_summary,
    format_election_party_title,
)
from engine.core.export_gedcom import export_gedcom
from engine.core.organizations import IDENTIFIER_FORMATS, add_organization
from engine.core.storage import write_json_atomic
from engine.core.writer import apply_record_bundle


def _make_ws(tmp_path: Path, party_policy: str = "show") -> Path:
    ws = tmp_path / f"ws_{party_policy}"
    (ws / "data" / "persons").mkdir(parents=True)
    (ws / "data" / "events" / "by-volume").mkdir(parents=True)
    (ws / "data" / "records").mkdir(parents=True)
    (ws / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(ws / "project.json", {
        "id": "test-ws",
        "name": "Test",
        "locale": "cs",
        "root_person_id": "I_LIV_MEM",
        "living_policy": {
            "show_on_web": True,
            "presumed_dead_after_years": 100,
            "sensitive_organizations": {
                "health": "hide",
                "religion": "show",
                "union": "show",
                "party": party_policy,
            },
        },
        "site": {"features": {"organizations": True}},
        "url_policy": {
            "ancestor_prefix": "/osoba/",
            "relative_prefix": "/pribuzny/",
            "record_prefix": "/zdroj/",
            "place_prefix": "/obec/",
            "house_prefix": "/dum/",
            "line_prefix": "/rod/",
            "organization_prefix": "/organizace/",
        },
    })
    write_json_atomic(ws / "data" / "places.json", {
        "pl_lipa": {"id": "pl_lipa", "name": "Lípa", "country": "CZ"},
    })
    write_json_atomic(ws / "data" / "addresses.json", {})
    write_json_atomic(ws / "data" / "volumes.json", {
        "od_cz_volby_2026": {
            "id": "od_cz_volby_2026",
            "archive": "ČSÚ",
            "portal": "volby.gov.cz",
            "title": "Volební přehledy",
            "kind": "database",
            "url": "",
        },
        "od_cz_udhpsh_2026": {
            "id": "od_cz_udhpsh_2026",
            "archive": "ÚDHPSH",
            "portal": "udh.gov.cz",
            "title": "Evidence dárců",
            "kind": "database",
            "url": "",
        },
    })
    write_json_atomic(ws / "data" / "persons" / "0.json", {
        "I_LIV_MEM": {
            "id": "I_LIV_MEM", "slug": "jana-novakova",
            "given_name": "Jana", "surname": "Nováková", "full_name": "Jana Nováková", "sex": "F",
            "living_override": True,
        },
        "I_LIV_NOM": {
            "id": "I_LIV_NOM", "slug": "petr-novak",
            "given_name": "Petr", "surname": "Novák", "full_name": "Petr Novák", "sex": "M",
            "living_override": True,
        },
        "I_LIV_IND": {
            "id": "I_LIV_IND", "slug": "eva-kralova",
            "given_name": "Eva", "surname": "Králová", "full_name": "Eva Králová", "sex": "F",
            "living_override": True,
        },
        "I_DEAD_MEM": {
            "id": "I_DEAD_MEM", "slug": "karel-dvorak",
            "given_name": "Karel", "surname": "Dvořák", "full_name": "Karel Dvořák", "sex": "M",
            "living_override": False,
        },
    })
    write_json_atomic(ws / "data" / "relationships" / "0.json", {
        "rel_1": {"id": "rel_1", "from_person_id": "I_DEAD_MEM", "to_person_id": "I_LIV_MEM", "kind": "parent_child", "role": "father", "status": "accepted"},
        "rel_2": {"id": "rel_2", "from_person_id": "I_DEAD_MEM", "to_person_id": "I_LIV_NOM", "kind": "parent_child", "role": "father", "status": "accepted"},
        "rel_3": {"id": "rel_3", "from_person_id": "I_DEAD_MEM", "to_person_id": "I_LIV_IND", "kind": "parent_child", "role": "father", "status": "accepted"},
    })
    write_json_atomic(ws / "data" / "events" / "by-volume" / "od_cz_volby_2026.json", {})
    write_json_atomic(ws / "data" / "events" / "by-volume" / "od_cz_udhpsh_2026.json", {})
    write_json_atomic(ws / "data" / "organizations.json", {})

    add_organization(str(ws), "org_strana-sever", {
        "name": "Strana Sever",
        "kind": "political_party",
        "sensitive_category": "party",
        "identifiers": {"cz_ico": "12345678", "cz_party_code": "501"},
        "summary": "Politická strana.",
    })
    add_organization(str(ws), "org_spolek-zdravi", {
        "name": "Spolek podpory zdraví Lípa",
        "kind": "association",
        "sensitive_category": "health",
        "identifiers": {"cz_ico": "23456789"},
        "summary": "Pacientský spolek.",
    })

    # 1. Living member on coalition list (list name != party name)
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_liv_mem",
            "volume_id": "od_cz_volby_2026",
            "kind": "other",
            "title": "Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)",
            "summary": "Volební přehled uvádí osobu Jana Nováková (40 let, povolání učitelka, bydliště Lípa) na kandidátní listině do zastupitelstva obce Lípa v komunálních volbách 23. 9. 2022.",
            "url": "https://volby.gov.cz/pls/kv2022/kv21111?xobec=599901",
            "extra": {
                "source_dataset": "volby",
                "election_party": {
                    "list_name": "Lípa společně",
                    "title_list_label": "Lípa společně",
                    "party_code": 501,
                    "party_name": "Strana Sever",
                    "nomination_code": 501,
                    "nomination_name": "Strana Sever",
                    "affiliation": "member",
                    "no_party_affiliation": False,
                    "election_year": 2022,
                    "sex": "F",
                },
            },
        },
        "events": [
            {
                "id": "ev_liv_mem",
                "kind": "membership",
                "status": "accepted",
                "date": {"iso": "2022-09-23", "year": 2022, "month": 9, "day": 23, "precision": "exact"},
                "place_id": "pl_lipa",
                "organization_id": "org_strana-sever",
                "organization_role": "členka a kandidátka",
                "detail": "kandidátka do zastupitelstva obce Lípa (2022)",
                "participants": [{"person_id": "I_LIV_MEM", "role": "principal", "age_text": "40"}],
            },
            {
                "id": "ev_liv_mem_occ",
                "kind": "occupation",
                "status": "accepted",
                "date": {"iso": "2022-09-23", "year": 2022, "month": 9, "day": 23, "precision": "exact"},
                "place_id": "pl_lipa",
                "detail": "povolání uvedené na kandidátní listině (Lípa 2022)",
                "participants": [{"person_id": "I_LIV_MEM", "role": "principal", "occupation": "učitelka"}],
            },
        ],
    })

    # 2. Living nominated without membership
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_liv_nom",
            "volume_id": "od_cz_volby_2026",
            "kind": "other",
            "title": "Petr Novák, kandidát do zastupitelstva obce Lípa (2018)",
            "summary": "Volební přehled uvádí osobu Petr Novák (45 let, bydliště Lípa) na kandidátní listině do zastupitelstva obce Lípa v komunálních volbách 5. 10. 2018.",
            "extra": {
                "source_dataset": "volby",
                "election_party": {
                    "list_name": "Strana Sever",
                    "title_list_label": "Strana Sever",
                    "party_code": None,
                    "party_name": None,
                    "nomination_code": 501,
                    "nomination_name": "Strana Sever",
                    "affiliation": "nominated",
                    "no_party_affiliation": True,
                    "election_year": 2018,
                    "sex": "M",
                },
            },
        },
        "events": [{
            "id": "ev_liv_nom",
            "kind": "membership",
            "status": "accepted",
            "date": {"iso": "2018-10-05", "year": 2018, "month": 10, "day": 5, "precision": "exact"},
            "place_id": "pl_lipa",
            "organization_id": "org_strana-sever",
            "organization_role": "kandidát (navržen, bez politické příslušnosti)",
            "detail": "kandidát do zastupitelstva obce Lípa (2018)",
            "participants": [{"person_id": "I_LIV_NOM", "role": "principal"}],
        }],
    })

    # 3. Living independent list (naming a party in its list title, no org link)
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_liv_ind",
            "volume_id": "od_cz_volby_2026",
            "kind": "other",
            "title": "Eva Králová, kandidátka do zastupitelstva obce Lípa (2014)",
            "summary": "Volební přehled uvádí osobu Eva Králová (35 let, bydliště Lípa) na kandidátní listině do zastupitelstva obce Lípa v komunálních volbách 10. 10. 2014. Získala mandát zastupitelky.",
            "extra": {
                "source_dataset": "volby",
                "election_party": {
                    "list_name": "Nezávislí s podporou Severu",
                    "title_list_label": "Nezávislí s podporou Severu",
                    "party_code": None,
                    "party_name": None,
                    "nomination_code": 80,
                    "nomination_name": None,
                    "affiliation": "independent_list",
                    "no_party_affiliation": True,
                    "election_year": 2014,
                    "sex": "F",
                },
            },
        },
        "events": [{
            "id": "ev_liv_ind",
            "kind": "membership",
            "status": "accepted",
            "date": {"iso": "2014-10-10", "year": 2014, "month": 10, "day": 10, "precision": "exact"},
            "place_id": "pl_lipa",
            "detail": "kandidátka do zastupitelstva obce Lípa (2014, mandát)",
            "participants": [{"person_id": "I_LIV_IND", "role": "principal"}],
        }],
    })

    # 4. Deceased member (stays visible even when party='hide')
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_dead_mem",
            "volume_id": "od_cz_volby_2026",
            "kind": "other",
            "title": "Karel Dvořák, kandidát do zastupitelstva obce Lípa (2006)",
            "summary": "Volební přehled uvádí osobu Karel Dvořák (65 let, bydliště Lípa) na kandidátní listině do zastupitelstva obce Lípa v komunálních volbách 20. 10. 2006.",
            "extra": {
                "source_dataset": "volby",
                "election_party": {
                    "list_name": "Strana Sever",
                    "title_list_label": "Strana Sever",
                    "party_code": 501,
                    "party_name": "Strana Sever",
                    "nomination_code": 501,
                    "nomination_name": "Strana Sever",
                    "affiliation": "member",
                    "no_party_affiliation": False,
                    "election_year": 2006,
                    "sex": "M",
                },
            },
        },
        "events": [{
            "id": "ev_dead_mem",
            "kind": "membership",
            "status": "accepted",
            "date": {"iso": "2006-10-20", "year": 2006, "month": 10, "day": 20, "precision": "exact"},
            "place_id": "pl_lipa",
            "organization_id": "org_strana-sever",
            "organization_role": "člen a kandidát",
            "detail": "kandidát do zastupitelstva obce Lípa (2006)",
            "participants": [{"person_id": "I_DEAD_MEM", "role": "principal"}],
        }],
    })

    # 5. Non-election donor record (UDHPSH): must stay completely hidden under party='hide'
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_liv_donor",
            "volume_id": "od_cz_udhpsh_2026",
            "kind": "other",
            "title": "Jana Nováková, dar politické straně Strana Sever (2023)",
            "summary": "Evidence dárců uvádí osobu Jana Nováková jako dárkyni politické straně Strana Sever.",
            "extra": {"source_dataset": "udhpsh"},
        },
        "events": [{
            "id": "ev_liv_donor",
            "kind": "membership",
            "status": "accepted",
            "date": {"iso": "2023-05-10", "year": 2023, "month": 5, "day": 10, "precision": "exact"},
            "place_id": "pl_lipa",
            "organization_id": "org_strana-sever",
            "organization_role": "dárkyně",
            "detail": "dar politické straně Strana Sever (2023)",
            "participants": [{"person_id": "I_LIV_MEM", "role": "principal"}],
        }],
    })

    # 6. Non-party sensitive org (health='hide') with extra.election_party must NOT bypass health redaction
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_liv_health_ep",
            "volume_id": "od_cz_volby_2026",
            "kind": "other",
            "title": "Jana Nováková, zdravotní spolek Lípa (2021)",
            "summary": "Záznam se skrytou zdravotní organizací.",
            "extra": {
                "election_party": {
                    "list_name": "Lípa společně",
                    "title_list_label": "Lípa společně",
                    "affiliation": "independent_list",
                    "no_party_affiliation": True,
                    "election_year": 2021,
                    "sex": "F",
                },
            },
        },
        "events": [{
            "id": "ev_liv_health_ep",
            "kind": "membership",
            "status": "accepted",
            "date": {"iso": "2021-06-01", "year": 2021, "month": 6, "day": 1, "precision": "exact"},
            "place_id": "pl_lipa",
            "organization_id": "org_spolek-zdravi",
            "organization_role": "členka výboru",
            "detail": "členka výboru zdravotního spolku",
            "participants": [{"person_id": "I_LIV_MEM", "role": "principal"}],
        }],
    })
    return ws


def test_election_party_formatters_and_cz_party_code():
    assert "cz_party_code" in IDENTIFIER_FORMATS
    assert IDENTIFIER_FORMATS["cz_party_code"].match("714")

    # 1. Member on coalition list: title carries LIST name, never the member's party
    ep_mem = extract_election_party({
        "election_party": {
            "list_name": "Lípa společně",
            "title_list_label": "Lípa společně",
            "party_code": 501,
            "party_name": "Strana Sever",
            "affiliation": "member",
            "no_party_affiliation": False,
            "election_year": 2022,
            "sex": "F",
        },
    })
    assert ep_mem is not None
    assert format_election_party_title(
        "Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)", ep_mem
    ) == "Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)"
    assert format_election_party_event_detail(
        "kandidátka do zastupitelstva obce Lípa (2022)", ep_mem
    ) == "kandidátka do zastupitelstva obce Lípa (2022), na kandidátce: Lípa společně; v roce 2022 členka: Strana Sever"
    summ_with_instr = (
        "Volební přehled uvádí osobu Jana Nováková. "
        "Na portálu volby.gov.cz vyhledejte obec Lípa."
    )
    assert format_election_party_summary(summ_with_instr, ep_mem) == (
        "Volební přehled uvádí osobu Jana Nováková. "
        "Na kandidátce: Lípa společně; v roce 2022 členka: Strana Sever. "
        "Na portálu volby.gov.cz vyhledejte obec Lípa."
    )

    # 2. Nominated without membership uses "navržena: <strana>, bez politické příslušnosti"
    ep_nom = extract_election_party({
        "election_party": {
            "list_name": "Koalice Sever",
            "title_list_label": "Koalice Sever",
            "nomination_code": 501,
            "nomination_name": "Strana Sever",
            "affiliation": "nominated",
            "no_party_affiliation": True,
            "election_year": 2024,
            "sex": "F",
        },
    })
    assert ep_nom is not None
    assert format_election_party_event_detail(
        "kandidátka do krajského zastupitelstva (Severní kraj, 2024)", ep_nom
    ) == "kandidátka do krajského zastupitelstva (Severní kraj, 2024), na kandidátce: Koalice Sever; v roce 2024 navržena: Strana Sever, bez politické příslušnosti"

    # 3. Independent list: "bez politické příslušnosti" ONLY when no_party_affiliation is True
    ep_ind_no = extract_election_party({
        "election_party": {
            "list_name": "Občané Lípy",
            "title_list_label": "Občané Lípy",
            "affiliation": "independent_list",
            "no_party_affiliation": False,
            "election_year": 2018,
            "sex": "M",
        },
    })
    assert ep_ind_no is not None
    assert "bez politické příslušnosti" not in format_election_party_summary("Základní shrnutí.", ep_ind_no)
    assert format_election_party_summary("Základní shrnutí.", ep_ind_no) == "Základní shrnutí. Na kandidátce: Občané Lípy."

    # 4. Numeric parsing rejects empty/whitespace strings and booleans (parity with TS)
    ep_bad_nums = extract_election_party({
        "election_party": {
            "list_name": "Občané Lípy",
            "affiliation": "member",
            "party_code": False,
            "party_name": "Strana Sever",
            "nomination_code": "",
            "election_year": " ",
            "sex": "F",
        },
    })
    assert ep_bad_nums is not None
    assert ep_bad_nums["party_code"] is None
    assert ep_bad_nums["nomination_code"] is None
    assert ep_bad_nums["election_year"] is None
    assert "v roce 0" not in format_election_party_summary("Základ.", ep_bad_nums)


def test_election_party_hide_keeps_candidacy_and_strips_party_in_fts_and_gedcom(tmp_path: Path):
    # party = 'show': visitor_fts indexes list & party terms; GEDCOM includes AGNC Strana Sever
    ws_show = _make_ws(tmp_path, party_policy="show")
    sync_db(str(ws_show))
    con_show = sqlite3.connect(default_db_path(str(ws_show)))
    con_show.row_factory = sqlite3.Row
    try:
        fts_mem = con_show.execute("SELECT title, body FROM visitor_fts WHERE entity_type='record' AND entity_id='rec_liv_mem'").fetchone()
        fts_ind = con_show.execute("SELECT title, body FROM visitor_fts WHERE entity_type='record' AND entity_id='rec_liv_ind'").fetchone()
        assert fts_mem is not None
        assert "Lípa společně" in fts_mem[0]
        assert "Strana Sever" in fts_mem[1]
        assert fts_ind is not None
        assert "Nezávislí s podporou Severu" in fts_ind[0]
        ged_show = export_gedcom(con_show, redact_living=False)
    finally:
        con_show.close()
    assert "Strana Sever" in ged_show
    assert "Lípa společně" in ged_show

    # party = 'hide': living candidacies STAY in visitor_fts & GEDCOM, but party/nomination/list DISAPPEAR
    ws_hide = _make_ws(tmp_path, party_policy="hide")
    sync_db(str(ws_hide))
    con_hide = sqlite3.connect(default_db_path(str(ws_hide)))
    con_hide.row_factory = sqlite3.Row
    try:
        for rid in ("rec_liv_mem", "rec_liv_nom", "rec_liv_ind"):
            row = con_hide.execute("SELECT title, body FROM visitor_fts WHERE entity_type='record' AND entity_id=?", (rid,)).fetchone()
            assert row is not None, f"{rid} neutral candidacy must remain in visitor_fts under party=hide"
            combined = f"{row[0]} {row[1]}"
            assert "Lípa společně" not in combined
            assert "Strana Sever" not in combined
            assert "Nezávislí s podporou Severu" not in combined
            assert "členka" not in combined and "navržen" not in combined
        # Non-election UDHPSH donor record stays completely hidden under party='hide'
        assert con_hide.execute("SELECT 1 FROM visitor_fts WHERE entity_type='record' AND entity_id='rec_liv_donor'").fetchone() is None
        # Non-party sensitive category (health='hide') stays hidden even if extra.election_party is present
        assert con_hide.execute("SELECT 1 FROM visitor_fts WHERE entity_type='record' AND entity_id='rec_liv_health_ep'").fetchone() is None
        # Deceased member still keeps party & list in visitor_fts
        dead_row = con_hide.execute("SELECT title, body FROM visitor_fts WHERE entity_type='record' AND entity_id='rec_dead_mem'").fetchone()
        assert dead_row is not None and "Strana Sever" in f"{dead_row[0]} {dead_row[1]}"
        ged_hide = export_gedcom(con_hide, redact_living=False)
    finally:
        con_hide.close()
    # Living people's candidacies stay in GEDCOM (their SOUR records & neutral candidacy survive),
    # while party name / list name / membership role / UDHPSH donor / hidden health org do not leak!
    assert "Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)" in ged_hide
    assert "Lípa společně" not in ged_hide
    assert "Nezávislí s podporou Severu" not in ged_hide
    assert "členka a kandidátka" not in ged_hide
    assert "navržen, bez politické příslušnosti" not in ged_hide
    assert "dárkyně" not in ged_hide
    assert "rec_liv_donor" not in ged_hide and "Evidence dárců" not in ged_hide
    assert "Spolek podpory zdraví Lípa" not in ged_hide
    assert "zdravotní spolek" not in ged_hide
    # Deceased Karel Dvořák still retains his party membership in GEDCOM
    assert "Strana Sever" in ged_hide


def test_audit_links_accepts_organization_routes_and_flags_unknown_org(tmp_path: Path):
    from engine.core.audit import check_links

    ws = _make_ws(tmp_path, party_policy="show")
    (ws / "data" / "news.md").write_text(
        "Odkaz na [Strana Sever](/organizace/strana-sever/), "
        "[FR](/organisation/strana-sever/), [EN](/organization/strana-sever/), "
        "[index](/organisations/), a [neexistující](/organisation/unknown-org/).\n",
        encoding="utf-8",
    )
    sync_db(str(ws))
    con = sqlite3.connect(default_db_path(str(ws)))
    try:
        findings = check_links(con, str(ws))
    finally:
        con.close()
    broken = [f.message for f in findings if f.code == "broken_internal_link"]
    assert len(broken) == 1
    assert "/organisation/unknown-org/" in broken[0]

