"""Tests for spatial parish & jurisdiction awareness, expanding-ring ranking,
external gazetteer providers, jurisdiction bootstrapping, and country-adapter geocoding.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def _build_fixture_workspace(tmp_path: Path) -> Path:
    """Create a minimal workspace with made-up places, parishes, persons, events, and logs."""
    _write_json(tmp_path / "project.json", {
        "schema_version": 1,
        "layout": "english",
        "countries": ["CZ", "AT", "FR"],
        "root_person_id": "p_anna",
    })

    # Coordinates around (49.30, 14.10) — made-up South Bohemian-like layout
    # Horní Ves: (49.300, 14.100) — anchor
    # Dolní Ves: (49.305, 14.110) — same parish (Nová Farnost)
    # Nová Farnost: (49.308, 14.105) — Ring 0 seat (from 1784), ~1.0 km
    # Staré Město: (49.330, 14.120) — Ring 1 (~3.6 km), old parish before 1784, same panství Borová
    # Buková: (49.260, 14.140) — Ring 1 (~5.3 km), same panství Borová, no books fetched yet
    # Říčany: (49.380, 14.150) — Ring 2 (~9.6 km), panství Skála, has index book
    # Daleká: (49.470, 14.160) — Ring 3 (~19.4 km), same panství Borová (manor jump for mobile)
    # Vzdálená: (49.490, 14.300) — Ring 3 (~25.6 km), panství Skála, married daughter lives here
    places = {
        "pl_horni_ves": {
            "name": "Horní Ves",
            "country": "CZ",
            "lat": 49.300,
            "lon": 14.100,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Staré Město",
                    "seat_place_id": "pl_stare_mesto",
                    "denomination": "catholic",
                    "from_year": 1650,
                    "to_year": 1783,
                    "volume_ids": ["vol_sm_d1"],
                },
                {
                    "kind": "parish",
                    "name": "Nová Farnost",
                    "seat_place_id": "pl_nova_farnost",
                    "denomination": "catholic",
                    "from_year": 1784,
                    "to_year": None,
                    "portal": "soa-trebon",
                    "portal_id": "1001",
                    "volume_ids": ["vol_nf_d1"],
                },
                {
                    "kind": "estate",
                    "name": "Borová",
                    "from_year": 1600,
                    "to_year": 1848,
                },
            ],
        },
        "pl_dolni_ves": {
            "name": "Dolní Ves",
            "country": "CZ",
            "lat": 49.305,
            "lon": 14.110,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Nová Farnost",
                    "seat_place_id": "pl_nova_farnost",
                    "denomination": "catholic",
                    "from_year": 1784,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Borová", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_nova_farnost": {
            "name": "Nová Farnost",
            "country": "CZ",
            "lat": 49.308,
            "lon": 14.105,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Nová Farnost",
                    "seat_place_id": "pl_nova_farnost",
                    "denomination": "catholic",
                    "from_year": 1784,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Borová", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_stare_mesto": {
            "name": "Staré Město",
            "country": "CZ",
            "lat": 49.330,
            "lon": 14.120,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Staré Město",
                    "seat_place_id": "pl_stare_mesto",
                    "denomination": "catholic",
                    "from_year": 1650,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Borová", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_bukova": {
            "name": "Buková",
            "country": "CZ",
            "lat": 49.260,
            "lon": 14.140,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Buková",
                    "seat_place_id": "pl_bukova",
                    "denomination": "catholic",
                    "from_year": 1700,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Borová", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_ricany": {
            "name": "Říčany",
            "country": "CZ",
            "lat": 49.380,
            "lon": 14.150,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Říčany",
                    "seat_place_id": "pl_ricany",
                    "denomination": "catholic",
                    "from_year": 1680,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Skála", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_daleka": {
            "name": "Daleká",
            "country": "CZ",
            "lat": 49.470,
            "lon": 14.160,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Daleká",
                    "seat_place_id": "pl_daleka",
                    "denomination": "catholic",
                    "from_year": 1680,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Borová", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_vzdalena": {
            "name": "Vzdálená",
            "country": "CZ",
            "lat": 49.490,
            "lon": 14.300,
            "jurisdictions": [
                {
                    "kind": "parish",
                    "name": "Vzdálená",
                    "seat_place_id": "pl_vzdalena",
                    "denomination": "catholic",
                    "from_year": 1700,
                    "to_year": None,
                },
                {"kind": "estate", "name": "Skála", "from_year": 1600, "to_year": 1848},
            ],
        },
        "pl_neznama": {
            "name": "Neznámá",
            "country": "CZ",
            "lat": None,
            "lon": None,
            "jurisdictions": [],
        },
        "pl_fr_commune": {
            "name": "Saint-Martin",
            "country": "FR",
            "admin_code": "38421",
            "lat": None,
            "lon": None,
            "jurisdictions": [],
        },
        "pl_at_village": {
            "name": "Altdorf",
            "country": "AT",
            "lat": None,
            "lon": None,
            "jurisdictions": [],
        },
    }
    _write_json(tmp_path / "data" / "places.json", places)

    # CZ parishes.json with books for Nová Farnost, Staré Město, Říčany, Daleká
    parishes_json = {
        "Horní Ves": {
            "parish": "Nová Farnost",
            "portal": "soa-trebon",
            "place_id": 1001,
            "portal_name": "Horní Ves",
            "found_on": "2026-01-01",
            "books": [
                {"parish": "Nová Farnost", "number": "14", "kinds": {"D": [1784, 1830]}, "index": True, "id": 5014, "online": True, "note": ""},
                {"parish": "Nová Farnost", "number": "15", "kinds": {"D": [1810, 1850]}, "index": False, "id": 5015, "online": True, "note": ""},
                {"parish": "Staré Město", "number": "04", "kinds": {"D": [1720, 1783]}, "index": False, "id": 4004, "online": True, "note": ""},
            ],
        },
        "Staré Město": {
            "parish": "Staré Město",
            "portal": "soa-trebon",
            "place_id": 1002,
            "portal_name": "Staré Město",
            "found_on": "2026-01-01",
            "books": [
                {"parish": "Staré Město", "number": "22", "kinds": {"D": [1784, 1820], "M": [1784, 1820]}, "index": True, "id": 4022, "online": True, "note": ""},
                {"parish": "Staré Město", "number": "23", "kinds": {"D": [1821, 1845]}, "index": False, "id": 4023, "online": True, "note": ""},
            ],
        },
        "Říčany": {
            "parish": "Říčany",
            "portal": "soa-trebon",
            "place_id": 1003,
            "portal_name": "Říčany",
            "found_on": "2026-01-01",
            "books": [
                {"parish": "Říčany", "number": "08", "kinds": {"D": [1784, 1835]}, "index": True, "id": 6008, "online": True, "note": ""},
            ],
        },
        "Daleká": {
            "parish": "Daleká",
            "portal": "soa-trebon",
            "place_id": 1004,
            "portal_name": "Daleká",
            "found_on": "2026-01-01",
            "books": [
                {"parish": "Daleká", "number": "05", "kinds": {"D": [1780, 1840]}, "index": False, "id": 7005, "online": True, "note": ""},
            ],
        },
    }
    _write_json(tmp_path / "data" / "parishes.json", parishes_json)

    _write_json(tmp_path / "data" / "volumes.json", {
        "vol_nf_d1": {"archive": "SOA Třeboň", "portal": "soa-trebon", "title": "Nová Farnost 14 (D 1784-1830)", "url": "https://digi.ceskearchivy.cz/5014"},
        "vol_sm_d1": {"archive": "SOA Třeboň", "portal": "soa-trebon", "title": "Staré Město 04 (D 1720-1783)", "url": "https://digi.ceskearchivy.cz/4004"},
    })

    # Persons:
    # - p_anna: settled (chalupník's wife / výměnkářka), last seen 1798 in Horní Ves, missing death; daughter p_marie married in Vzdálená in 1794
    # - p_jan: husband of Anna, chalupník in Horní Ves
    # - p_marie: daughter of Anna & Jan, married in Vzdálená (1794)
    # - p_karel: mobile (ovčák / pastýř), last seen 1795 in Horní Ves, missing death
    _write_json(tmp_path / "data" / "persons" / "a.json", {
        "p_anna": {"full_name": "Anna Nováková", "given_name": "Anna", "surname": "Nováková", "sex": "F"},
        "p_jan": {"full_name": "Jan Novák", "given_name": "Jan", "surname": "Novák", "sex": "M"},
        "p_marie": {"full_name": "Marie Nováková", "given_name": "Marie", "surname": "Nováková", "sex": "F"},
        "p_karel": {"full_name": "Karel Kovář", "given_name": "Karel", "surname": "Kovář", "sex": "M"},
    })

    _write_json(tmp_path / "data" / "relationships" / "all.json", {
        "rel_aj": {"kind": "couple", "from_person_id": "p_jan", "to_person_id": "p_anna", "role": "marriage", "status": "accepted"},
        "rel_am": {"kind": "parent_child", "from_person_id": "p_anna", "to_person_id": "p_marie", "role": "mother", "status": "accepted"},
        "rel_jm": {"kind": "parent_child", "from_person_id": "p_jan", "to_person_id": "p_marie", "role": "father", "status": "accepted"},
    })

    _write_json(tmp_path / "data" / "events" / "by-volume" / "all.json", {
        "ev_anna_b": {
            "kind": "birth", "status": "accepted", "date": {"year": 1740, "iso": "1740-03-10"},
            "place_id": "pl_horni_ves",
            "participants": [{"person_id": "p_anna", "role": "principal"}],
            "evidence": [{"record_id": "rec_1", "confidence": "doc"}],
        },
        "ev_anna_resi": {
            "kind": "residence", "status": "accepted", "date": {"year": 1798, "iso": "1798-05-01"},
            "place_id": "pl_horni_ves",
            "participants": [
                {"person_id": "p_anna", "role": "principal", "occupation": "výměnkářka"},
                {"person_id": "p_jan", "role": "spouse", "occupation": "chalupník"},
            ],
            "evidence": [{"record_id": "rec_1", "confidence": "doc"}],
        },
        "ev_marie_m": {
            "kind": "marriage", "status": "accepted", "date": {"year": 1794, "iso": "1794-11-12"},
            "place_id": "pl_vzdalena",
            "participants": [{"person_id": "p_marie", "role": "bride"}],
            "evidence": [{"record_id": "rec_1", "confidence": "doc"}],
        },
        "ev_karel_b": {
            "kind": "birth", "status": "accepted", "date": {"year": 1750, "iso": "1750-01-01"},
            "place_id": "pl_horni_ves",
            "participants": [{"person_id": "p_karel", "role": "principal"}],
            "evidence": [{"record_id": "rec_1", "confidence": "doc"}],
        },
        "ev_karel_resi": {
            "kind": "residence", "status": "accepted", "date": {"year": 1795, "iso": "1795-06-01"},
            "place_id": "pl_horni_ves",
            "participants": [{"person_id": "p_karel", "role": "principal", "occupation": "ovčák"}],
            "evidence": [{"record_id": "rec_1", "confidence": "doc"}],
        },
        "ev_neznama_b": {
            "kind": "baptism", "status": "accepted", "date": {"year": 1765, "iso": "1765-04-04"},
            "place_id": "pl_neznama",
            "participants": [{"person_id": "p_jan", "role": "witness"}],
            "evidence": [{"record_id": "rec_estate", "confidence": "doc"}],
        },
    })

    _write_json(tmp_path / "data" / "records" / "all.json", {
        "rec_1": {
            "volume_id": "vol_sm_d1",
            "kind": "other",
            "year": 1798,
            "title": "Horní Ves record",
            "summary": "Anna Nováková, panství Borová",
            "transcription": {"orig": "Anna poddaná k panství Borová", "translation": "Anna subject to estate Borová"},
        },
        "rec_estate": {
            "volume_id": "vol_sm_d1",
            "kind": "baptism",
            "year": 1765,
            "title": "Neznámá baptism",
            "summary": "Neznámá, panství Borová",
            "transcription": {"orig": "z obce Neznámá k panství Borová patřící", "translation": "from Neznámá belonging to estate Borová"},
        },
    })

    # Search logs:
    # - log_1: Anna searched in Nová Farnost book 14 (5014), 1784-1830, register, not_found -> EXHAUSTED for Anna, NOT for Jan
    # - log_2: Anna searched in Staré Město book 23 (4023), 1821-1822 only, register, limited -> PARTIAL for Anna
    # - log_3: Anna catalog-only check on Říčany book 08 (6008) -> CATALOG_ONLY
    _write_jsonl(tmp_path / "data" / "log" / "2026-04.jsonl", [
        {
            "id": "log_1",
            "date": "2026-04-10",
            "volume_id": "vol_nf_d1",
            "text": "Searched Nová Farnost 14 (D 1784-1830) for Anna Nováková — not found.",
            "outcome": "not_found",
            "persons": [{"id": "p_anna", "role": "searched", "how": "id"}],
            "coverage": [
                {
                    "repository": "SOA Třeboň",
                    "collection": "Nová Farnost",
                    "ref": "book 5014 (14)",
                    "years": "1784-1830",
                    "checked": "register",
                    "access": "browser",
                }
            ],
        },
        {
            "id": "log_2",
            "date": "2026-04-11",
            "text": "Checked Staré Město 23 for 1821-1822 only.",
            "outcome": "limited",
            "persons": [{"id": "p_anna", "role": "searched", "how": "id"}],
            "coverage": [
                {
                    "repository": "SOA Třeboň",
                    "collection": "Staré Město",
                    "ref": "4023",
                    "years": "1821-1822",
                    "checked": "register",
                    "access": "browser",
                }
            ],
        },
        {
            "id": "log_3",
            "date": "2026-04-12",
            "text": "Checked catalog for Říčany 08.",
            "outcome": "limited",
            "persons": [{"id": "p_anna", "role": "searched", "how": "id"}],
            "coverage": [
                {
                    "repository": "SOA Třeboň",
                    "collection": "Říčany",
                    "ref": "6008",
                    "years": "1784-1835",
                    "checked": "catalog",
                    "access": "browser",
                }
            ],
        },
    ])

    return tmp_path


def test_db_syncs_extended_jurisdictions_and_log_coverage(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db

    ws = _build_fixture_workspace(tmp_path)
    db_path = default_db_path(str(ws))
    sync_db(str(ws), db_path=db_path)

    con = connect_db(db_path)
    try:
        jrow = con.execute(
            "SELECT seat_place_id, denomination, extra_json FROM place_jurisdictions WHERE place_id='pl_horni_ves' AND name='Nová Farnost'"
        ).fetchone()
        assert jrow is not None
        assert jrow["seat_place_id"] == "pl_nova_farnost"
        assert jrow["denomination"] == "catholic"
        extra = json.loads(jrow["extra_json"])
        assert extra["portal"] == "soa-trebon"
        assert extra["portal_id"] == "1001"

        lrow = con.execute("SELECT coverage_json FROM search_log WHERE id='log_1'").fetchone()
        assert lrow is not None
        cov = json.loads(lrow["coverage_json"])
        assert len(cov) == 1
        assert cov[0]["ref"] == "book 5014 (14)"
    finally:
        con.close()


def test_mobility_profile_inference():
    from engine.core.spatial import infer_mobility_profile

    assert infer_mobility_profile(["chalupník"], kind="D")["profile"] == "settled"
    assert infer_mobility_profile(["výměnkářka"], kind="D")["profile"] == "settled"
    assert infer_mobility_profile(["Bauer"], kind="D")["profile"] == "settled"
    assert infer_mobility_profile(["ovčák"], kind="D")["profile"] == "mobile"
    assert infer_mobility_profile(["mlynář"], kind="B")["profile"] == "mobile"
    assert infer_mobility_profile(["podruh"], kind="D")["profile"] == "mobile"
    assert infer_mobility_profile(["Inwohner"], kind="D")["profile"] == "mobile"
    assert infer_mobility_profile([], kind="M")["profile"] == "marriage_bride"
    assert infer_mobility_profile([], kind="D")["profile"] == "default"


def test_nearby_parishes_expanding_rings_and_log_exhaustion(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.spatial import nearby_parishes

    ws = _build_fixture_workspace(tmp_path)
    db_path = default_db_path(str(ws))
    sync_db(str(ws), db_path=db_path)

    con = connect_db(db_path)
    try:
        # 1. Anna (settled, missing death after 1798)
        res = nearby_parishes(con, str(ws), person_id="p_anna", kind="D", year_range=(1798, 1825))
        assert res["profile"]["profile"] == "settled"
        assert res["anchor"]["place_id"] == "pl_horni_ves"
        assert "Borová" in res["anchor"]["estates"]

        by_ring = {r["ring"]: r["parishes"] for r in res["rings"]}
        # Ring 0: Nová Farnost (post-1784 home parish), with affiliated villages Horní Ves + Dolní Ves
        r0_names = [p["name"] for p in by_ring[0]]
        assert "Nová Farnost" in r0_names
        nf = next(p for p in by_ring[0] if p["name"] == "Nová Farnost")
        assert set(nf["affiliated_villages"]) >= {"Horní Ves", "Dolní Ves"}
        # Book 5014 is EXHAUSTED for Anna -> hidden by default, while sibling book 5015 in the same parish stays UNSEARCHED!
        assert all(b["status"] != "EXHAUSTED" for b in nf["books"])
        assert any(b["id"] == 5014 and b["status"] == "EXHAUSTED" for b in nf["exhausted_books"])
        assert any(b["id"] == 5015 and b["status"] == "UNSEARCHED" for b in nf["books"])

        # Ring 1: Staré Město, Buková, AND Vzdálená (promoted into Ring 1 because married daughter Marie is there!)
        r1_names = [p["name"] for p in by_ring[1]]
        assert "Staré Město" in r1_names
        assert "Buková" in r1_names
        assert "Vzdálená" in r1_names
        vzd = next(p for p in by_ring[1] if p["name"] == "Vzdálená")
        assert vzd["promoted_reason"]
        assert any("Marie" in k["label"] for k in vzd["kin"])

        # Staré Město book 4023 is PARTIAL (1821-1822 checked)
        sm = next(p for p in by_ring[1] if p["name"] == "Staré Město")
        b4023 = next(b for b in sm["books"] if b["id"] == 4023)
        assert b4023["status"] == "PARTIAL"
        b4022 = next(b for b in sm["books"] if b["id"] == 4022)
        assert b4022["status"] == "UNSEARCHED"

        # Ring 2: Říčany (9.6 km), book 6008 is CATALOG_ONLY
        r2_names = [p["name"] for p in by_ring.get(2, [])]
        assert "Říčany" in r2_names
        ric = next(p for p in by_ring[2] if p["name"] == "Říčany")
        b6008 = next(b for b in ric["books"] if b["id"] == 6008)
        assert b6008["status"] == "CATALOG_ONLY"

        # 2. Jan (Anna's husband) — book 5014 must NOT be EXHAUSTED for Jan!
        res_jan = nearby_parishes(con, str(ws), person_id="p_jan", kind="D", year_range=(1798, 1825))
        r0_jan = {r["ring"]: r["parishes"] for r in res_jan["rings"]}[0]
        nf_jan = next(p for p in r0_jan if p["name"] == "Nová Farnost")
        b5014_jan = next(b for b in nf_jan["books"] if b["id"] == 5014)
        assert b5014_jan["status"] == "UNSEARCHED"
        assert b5014_jan["other_person_logs"] == ["log_1"]

        # 2b. Place-only query (no --person) must NOT hide books searched for Anna as EXHAUSTED
        res_place = nearby_parishes(con, str(ws), place="Horní Ves", kind="D", year_range=(1798, 1825))
        r0_place = {r["ring"]: r["parishes"] for r in res_place["rings"]}[0]
        nf_place = next(p for p in r0_place if p["name"] == "Nová Farnost")
        b5014_place = next(b for b in nf_place["books"] if b["id"] == 5014)
        assert b5014_place["status"] == "UNSEARCHED"
        assert b5014_place["other_person_logs"] == ["log_1"]

        # 3. Historical parish split: query Horní Ves in 1775 -> Ring 0 is Staré Město (not Nová Farnost)
        res_1775 = nearby_parishes(con, str(ws), place="Horní Ves", kind="D", year_range=(1770, 1780))
        r0_1775 = [p["name"] for p in {r["ring"]: r["parishes"] for r in res_1775["rings"]}[0]]
        assert "Staré Město" in r0_1775
        assert "Nová Farnost" not in r0_1775

        # 4. Karel (mobile: ovčák) -> expands to Ring 3 and includes Daleká (same panství Borová, 19.4 km)
        res_karel = nearby_parishes(con, str(ws), person_id="p_karel", kind="D", year_range=(1795, 1825))
        assert res_karel["profile"]["profile"] == "mobile"
        all_names = [p["name"] for r in res_karel["rings"] for p in r["parishes"]]
        assert "Daleká" in all_names
    finally:
        con.close()


def test_external_gazetteer_providers_matriky_index_and_gov(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.spatial import GovGazetteerProvider, MatrikyIndexProvider, nearby_parishes

    ws = _build_fixture_workspace(tmp_path)
    db_path = default_db_path(str(ws))
    sync_db(str(ws), db_path=db_path)

    # Mock matriky-index obce.json payload
    fake_obce = {
        "bukova": {
            "nazvy": ["Buková"],
            "zapisu": 42,
            "vykladu": 0,
            "vyskyty": [{"archiv": "soa-trebon", "farnost": "Buková", "knihy": 3, "zapisu": 42}],
        }
    }
    matriky_prov = MatrikyIndexProvider(fetcher=lambda _url: fake_obce)

    # Mock GOV searchByBoundingBox payload with a brand-new neighboring parish "Kamenice" (~6 km away)
    fake_gov = [
        {
            "id": "KAMENICE_01",
            "name": [{"lang": "cze", "value": "Kamenice"}],
            "position": {"lat": 49.255, "lon": 14.060, "type": "p"},
            "type": [{"value": "150"}],  # Pfarrei
            "partOf": [],
        }
    ]
    gov_prov = GovGazetteerProvider(fetcher=lambda _url: fake_gov)

    con = connect_db(db_path)
    try:
        res = nearby_parishes(
            con,
            str(ws),
            place="pl_horni_ves",
            kind="D",
            year_range=(1798, 1825),
            providers=[matriky_prov, gov_prov],
        )
        by_ring = {r["ring"]: r["parishes"] for r in res["rings"]}
        r1 = by_ring[1]
        # Buková should now show a volunteer_index book/hint from matriky-index
        buk = next(p for p in r1 if p["name"] == "Buková")
        assert any(b["availability"] == "volunteer_index" for b in buk["books"])
        # Kamenice should be discovered from GOV in Ring 1 (~5.8 km)
        kam = next((p for p in r1 if p["name"] == "Kamenice"), None)
        assert kam is not None
        assert kam["source"] == "gov"
        assert 4.0 < kam["distance_km"] < 7.0

        # Failing external provider degrades gracefully with a warning instead of crashing
        def _boom(_url: str):
            raise OSError("network offline")
        res_fail = nearby_parishes(
            con, str(ws), place="pl_horni_ves", kind="D", year_range=(1798, 1825),
            providers=[GovGazetteerProvider(fetcher=_boom)],
        )
        assert any("gov" in w and "network offline" in w for w in res_fail["warnings"])
    finally:
        con.close()


def test_partial_span_not_found_and_estate_regex_no_name_leak(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.spatial import _evaluate_book_log_status, bootstrap_jurisdictions

    # Partial span coverage with outcome=not_found -> PARTIAL, not EXHAUSTED
    book = {"id": 5014, "parish": "Nová Farnost", "number": "14", "kinds": {"D": [1784, 1830]}, "volume_ids": []}
    logs = [{
        "id": "log_part", "date": "2026-04-10", "volume_id": "", "outcome": "not_found", "text": "",
        "searched_persons": {"p_anna"},
        "coverage": [{"ref": "5014", "years": "1798-1810", "checked": "register"}],
    }]
    status, mlogs, _ = _evaluate_book_log_status(book, logs, person_id="p_anna", target_years=(1798, 1825))
    assert status == "PARTIAL"
    assert mlogs == ["log_part"]

    # Estate regex should not capture a following capitalized given name ("k panství Borová Josef Novák")
    ws = _build_fixture_workspace(tmp_path)
    rec_path = ws / "data" / "records" / "all.json"
    recs = json.loads(rec_path.read_text(encoding="utf-8"))
    recs["rec_estate"]["transcription"]["orig"] = "z obce Neznámá k panství Borová Josef Novák"
    _write_json(rec_path, recs)
    db_path = default_db_path(str(ws))
    sync_db(str(ws), db_path=db_path)
    con = connect_db(db_path)
    try:
        dry = bootstrap_jurisdictions(con, str(ws), from_parishes=False, from_records=True, apply=False)
        estates = [p["jurisdiction"]["name"] for p in dry["proposals"] if p["place_id"] == "pl_neznama"]
        assert estates == ["Borová"]
    finally:
        con.close()


def test_bootstrap_jurisdictions_from_parishes_and_records(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.spatial import bootstrap_jurisdictions

    ws = _build_fixture_workspace(tmp_path)
    # Add Neznámá to parishes.json so bootstrap discovers both its parish and its estate from rec_estate
    pfile = ws / "data" / "parishes.json"
    pdata = json.loads(pfile.read_text(encoding="utf-8"))
    pdata["Neznámá"] = {
        "parish": "Nová Farnost",
        "portal": "soa-trebon",
        "place_id": 1099,
        "portal_name": "Neznámá",
        "found_on": "2026-01-01",
        "books": [
            {"parish": "Staré Město", "number": "04", "kinds": {"B": [1700, 1783]}, "index": False, "id": 4004, "online": True, "note": ""},
            {"parish": "Nová Farnost", "number": "11", "kinds": {"B": [1784, 1820]}, "index": False, "id": 5011, "online": True, "note": ""},
        ],
    }
    _write_json(pfile, pdata)

    db_path = default_db_path(str(ws))
    sync_db(str(ws), db_path=db_path)

    con = connect_db(db_path)
    try:
        # Dry run first
        dry = bootstrap_jurisdictions(con, str(ws), from_parishes=True, from_records=True, apply=False)
        assert dry["dry_run"] is True
        props = [p for p in dry["proposals"] if p["place_id"] == "pl_neznama"]
        assert any(p["jurisdiction"]["kind"] == "parish" and p["jurisdiction"]["name"] == "Nová Farnost" for p in props)
        assert any(p["jurisdiction"]["kind"] == "estate" and p["jurisdiction"]["name"] == "Borová" for p in props)

        # Apply
        applied = bootstrap_jurisdictions(con, str(ws), from_parishes=True, from_records=True, apply=True)
        assert applied["applied_count"] >= 2
        places = json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))
        jurs = places["pl_neznama"]["jurisdictions"]
        assert any(j["kind"] == "parish" and j["name"] == "Nová Farnost" for j in jurs)
        assert any(j["kind"] == "estate" and j["name"] == "Borová" for j in jurs)
    finally:
        con.close()


def test_country_adapter_geocoder(tmp_path: Path):
    from engine.core.geocoder import geocode_places

    ws = _build_fixture_workspace(tmp_path)

    def fake_fetcher(url: str):
        if "geo.api.gouv.fr" in url:
            return {"nom": "Saint-Martin", "code": "38421", "centre": {"coordinates": [5.76, 45.17]}, "codeDepartement": "38"}
        if "nominatim.openstreetmap.org" in url:
            if "countrycodes=cz" in url:
                return [{"lat": "49.315", "lon": "14.125", "display_name": "Neznámá, Česko"}]
            if "countrycodes=at" in url:
                return [{"lat": "48.208", "lon": "16.373", "display_name": "Altdorf, Österreich"}]
        return []

    res = geocode_places(str(ws), dry_run=False, delay_sec=0.0, fetcher=fake_fetcher, index_dir=str(tmp_path / "no_index"))
    assert res["updated_count"] == 3
    by_id = {u["place_id"]: u for u in res["updated"]}
    assert by_id["pl_fr_commune"]["provider"] == "fr-geo-api"
    assert by_id["pl_neznama"]["provider"] == "cz-nominatim"
    assert by_id["pl_at_village"]["provider"] == "nominatim"

    places = json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))
    assert places["pl_neznama"]["lat"] == pytest.approx(49.315)
    assert places["pl_fr_commune"]["lat"] == pytest.approx(45.17)
    assert places["pl_at_village"]["lat"] == pytest.approx(48.208)


def test_cli_nearby_parishes_and_spatial_bootstrap(tmp_path: Path):
    ws = _build_fixture_workspace(tmp_path)
    env = dict(os.environ, PYTHONPATH=str(ROOT))

    p_sync = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws), "sync"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_sync.returncode == 0, p_sync.stderr

    p_near = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "nearby-parishes", "--person", "p_anna", "--kind", "D", "--years", "1798-1825", "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_near.returncode == 0, p_near.stderr
    data = json.loads(p_near.stdout)
    assert data["anchor"]["place_id"] == "pl_horni_ves"
    assert any(r["ring"] == 0 for r in data["rings"])

    p_text = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "nearby-parishes", "--person", "p_anna", "--kind", "D", "--years", "1798-1825"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_text.returncode == 0, p_text.stderr
    assert "Ring 0" in p_text.stdout
    assert "Ring 1" in p_text.stdout

    p_boot = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "bootstrap", "--from-parishes", "--from-records", "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_boot.returncode == 0, p_boot.stderr
    bdata = json.loads(p_boot.stdout)
    assert bdata["dry_run"] is True


def test_foreign_parishes_do_not_inflate_ring0_or_bootstrap_or_coords(tmp_path: Path):
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.spatial import bootstrap_jurisdictions, nearby_parishes

    ws = _build_fixture_workspace(tmp_path)
    # Add stray foreign parish + anachronistic headings to Horní Ves and Neznámá in parishes.json
    pfile = ws / "data" / "parishes.json"
    pdata = json.loads(pfile.read_text(encoding="utf-8"))
    pdata["Horní Ves"]["books"].extend([
        {"parish": "Cizí Město", "number": "1997%", "kinds": {"D": [1785, 1835]}, "index": False, "id": 9001, "online": True, "note": ""},
        {"parish": "Czechoslovak Hussite Church Buková", "number": "01", "kinds": {"D": [1920, 1945]}, "index": False, "id": 9002, "online": True, "note": ""},
        {"parish": "Registers of the Citizens of the Third Reich Staré Město", "number": "01", "kinds": {"D": [1938, 1945]}, "index": False, "id": 9003, "online": True, "note": ""},
    ])
    pdata["Neznámá"] = {
        "parish": "Nová Farnost",
        "portal": "soa-trebon",
        "place_id": 1099,
        "portal_name": "Neznámá",
        "found_on": "2026-01-01",
        "books": [
            {"parish": "Staré Město", "number": "04", "kinds": {"B": [1700, 1783]}, "index": False, "id": 4004, "online": True, "note": ""},
            {"parish": "Nová Farnost", "number": "11", "kinds": {"B": [1784, 1820]}, "index": False, "id": 5011, "online": True, "note": ""},
            {"parish": "Cizí Město", "number": "09", "kinds": {"B": [1790, 1825]}, "index": False, "id": 9009, "online": True, "note": ""},
        ],
    }
    _write_json(pfile, pdata)

    # Also simulate a workspace where places.json has:
    # - unbounded Catholic foreign parish ("Buková") on anchor -> should be demoted out of Ring 0
    # - evangelical second home parish ("Lhota (evang.)") on anchor -> must STAY in Ring 0
    # - seatless neighboring parish ("Kopec" -> "Horská Farnost", ~2 km away) -> must appear in Ring 1
    # - anachronistic headings -> filtered out for 1798-1825
    pl_file = ws / "data" / "places.json"
    pl_data = json.loads(pl_file.read_text(encoding="utf-8"))
    pl_data["pl_horni_ves"]["jurisdictions"].extend([
        {"kind": "parish", "name": "Buková", "from_year": None, "to_year": None},
        {"kind": "parish", "name": "Cizí Město", "denomination": "catholic", "from_year": 1785, "to_year": 1835},
        {"kind": "parish", "name": "Lhota (evang.)", "denomination": "evangelical", "from_year": 1785, "to_year": None},
        {"kind": "parish", "name": "Czechoslovak Hussite Church Buková", "from_year": None, "to_year": None},
        {"kind": "parish", "name": "Registers of the Citizens of the Third Reich Staré Město", "from_year": None, "to_year": None},
        {"kind": "parish", "name": "Churchless / Civil Registers Staré Město", "from_year": None, "to_year": None},
    ])
    pl_data["pl_kopec"] = {
        "name": "Kopec",
        "country": "CZ",
        "lat": 49.318,
        "lon": 14.100,
        "jurisdictions": [
            {"kind": "parish", "name": "Horská Farnost", "from_year": 1700, "to_year": None},
        ],
    }
    _write_json(pl_file, pl_data)

    db_path = default_db_path(str(ws))
    sync_db(str(ws), db_path=db_path)

    con = connect_db(db_path)
    try:
        # 1. Bootstrap must propose own parish + pre-split parish, NOT stray overlapping foreign parish
        dry = bootstrap_jurisdictions(con, str(ws), from_parishes=True, from_records=False, apply=False)
        nez_names = {p["jurisdiction"]["name"] for p in dry["proposals"] if p["place_id"] == "pl_neznama"}
        assert "Nová Farnost" in nez_names
        assert "Staré Město" in nez_names
        assert "Cizí Město" not in nez_names

        # 2. nearby_parishes: Ring 0 keeps home Catholic parish + evangelical second parish, demotes unbounded Catholic Buková
        res = nearby_parishes(con, str(ws), person_id="p_anna", kind="D", year_range=(1798, 1825))
        by_ring = {r["ring"]: r["parishes"] for r in res["rings"]}
        all_parishes = [p for r in res["rings"] for p in r["parishes"]]
        all_names = {p["name"] for p in all_parishes}
        r0_names = {p["name"] for p in by_ring[0]}
        r1_names = {p["name"] for p in by_ring[1]}
        assert r0_names == {"Nová Farnost", "Lhota (evang.)"}
        assert "Buková" in r1_names  # demoted from Ring 0 to Ring 1 by actual distance
        assert "Horská Farnost" in r1_names  # seatless neighboring parish preserved via sole-parish coord fallback
        assert "Cizí Město" not in all_names  # no seat coords, not home parish -> must not inherit Horní Ves coords!
        assert "Czechoslovak Hussite Church Buková" not in all_names
        assert "Registers of the Citizens of the Third Reich Staré Město" not in all_names
        assert "Churchless / Civil Registers Staré Město" not in all_names
    finally:
        con.close()


def test_geocode_disambiguates_by_district_and_workspace_centroid(tmp_path: Path):
    from engine.core.geocoder import geocode_places

    ws = _build_fixture_workspace(tmp_path)
    pl_file = ws / "data" / "places.json"
    pl_data = json.loads(pl_file.read_text(encoding="utf-8"))
    pl_data["pl_ambig_district"] = {"name": "Vráž", "country": "CZ", "district": "Písek", "lat": None, "lon": None, "jurisdictions": []}
    pl_data["pl_ambig_centroid"] = {"name": "Sudoměř", "country": "CZ", "lat": None, "lon": None, "jurisdictions": []}
    pl_data["pl_qual_retry"] = {"name": "Lhotka", "country": "CZ", "region": "Bezirk Historisch", "lat": None, "lon": None, "jurisdictions": []}
    pl_data["pl_qual_display"] = {"name": "Ostrov", "country": "CZ", "district": "Tábor", "lat": None, "lon": None, "jurisdictions": []}
    _write_json(pl_file, pl_data)

    seen_urls = []

    def fake_fetcher(url: str):
        seen_urls.append(url)
        if "geo.api.gouv.fr" in url:
            return {"nom": "Saint-Martin", "code": "38421", "centre": {"coordinates": [5.76, 45.17]}, "codeDepartement": "38"}
        if "Vr%C3%A1%C5%BE" in url:
            assert "P%C3%ADsek" in url  # district was included in query
            return [{"lat": "49.380", "lon": "14.130", "display_name": "Vráž, okres Písek, Česko"}]
        if "Sudom%C4%9B%C5%99" in url:
            # Return two candidates: far one first (Mladá Boleslav ~120 km), near one second (near workspace 49.30, 14.10)
            return [
                {"lat": "50.445", "lon": "14.739", "display_name": "Sudoměř, okres Mladá Boleslav, Česko"},
                {"lat": "49.240", "lon": "14.070", "display_name": "Sudoměř, okres Strakonice, Česko"},
            ]
        if "Lhotka" in url:
            # Qualified query fails -> must retry bare name
            if "Bezirk" in url:
                return []
            return [{"lat": "49.310", "lon": "14.110", "display_name": "Lhotka, Česko"}]
        if "Ostrov" in url:
            # Closer candidate does NOT match qualifier "Tábor"; farther candidate DOES -> must prefer qualifier match
            return [
                {"lat": "49.305", "lon": "14.105", "display_name": "Ostrov, okres Písek, Česko"},
                {"lat": "49.414", "lon": "14.658", "display_name": "Ostrov, okres Tábor, Česko"},
            ]
        return [{"lat": "49.315", "lon": "14.125", "display_name": "Other"}]

    res = geocode_places(str(ws), country="CZ", dry_run=False, delay_sec=0.0, fetcher=fake_fetcher, index_dir=str(tmp_path / "no_index"))
    by_id = {u["place_id"]: u for u in res["updated"]}
    assert by_id["pl_ambig_district"]["lat"] == pytest.approx(49.380)
    # Must pick the Strakonice candidate near workspace centroid, NOT the first Mladá Boleslav one
    assert by_id["pl_ambig_centroid"]["lat"] == pytest.approx(49.240)
    assert by_id["pl_ambig_centroid"]["lon"] == pytest.approx(14.070)
    # Qualified retry fell back to bare name
    assert by_id["pl_qual_retry"]["lat"] == pytest.approx(49.310)
    # display_name qualifier match beat closer non-matching candidate
    assert by_id["pl_qual_display"]["lat"] == pytest.approx(49.414)


def test_format_summarizes_many_other_person_logs_and_cleans_book_percentages(tmp_path: Path):
    from engine.adapters.cz.parishes import load_normalized_parishes
    from engine.core.spatial import format_nearby_parishes

    ws = _build_fixture_workspace(tmp_path)
    pfile = ws / "data" / "parishes.json"
    pdata = json.loads(pfile.read_text(encoding="utf-8"))
    pdata["Horní Ves"]["books"][0]["number"] = "45100%"
    pdata["Horní Ves"]["books"][1]["number"] = "1997%"
    pdata["Horní Ves"]["books"][2]["number"] = "5346%"
    _write_json(pfile, pdata)

    norm = load_normalized_parishes(str(ws))
    nums = [b["number"] for b in norm["Horní Ves"]["books"]]
    assert nums == ["45", "19", "53"]

    fake_res = {
        "anchor": {"place_id": "pl_1", "name": "Horní Ves", "country": "CZ", "lat": 49.3, "lon": 14.1, "estates": []},
        "person": None,
        "kind": "D",
        "years": [1798, 1825],
        "radius_km": 15.0,
        "profile": {"profile": "default", "label": "General", "matched_occupations": []},
        "warnings": [],
        "rings": [{
            "ring": 0,
            "label": "Home parish (0 km)",
            "parishes": [{
                "name": "Nová Farnost",
                "denomination": "catholic",
                "distance_km": 0.0,
                "shared_estates": [],
                "promoted_reason": None,
                "kin": [],
                "source": "workspace",
                "affiliated_villages": ["Horní Ves"],
                "exhausted_books": [],
                "books": [{
                    "number": "14",
                    "kinds": {"D": [1784, 1830]},
                    "availability": "online_register",
                    "portal": "soa-trebon",
                    "status": "UNSEARCHED",
                    "matched_logs": ["log_a", "log_b", "log_c", "log_d"],
                    "other_person_logs": [f"hash_{i:064d}" for i in range(12)],
                }],
            }],
        }],
    }
    txt = format_nearby_parishes(fake_res)
    assert "logs: 4 (log_a,log_b, ...)" in txt
    assert "other-person logs: 12" in txt
    assert "hash_000000" not in txt
