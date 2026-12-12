"""Tests for Bohemian Theresian Cadastre (Tereziánský katastr český) support."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.coverage import build_coverage
from engine.core.db import connect_db, sync_db
from engine.core.ontology import load_ontology
from engine.core.reasoner import run_reasoner
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json, write_json_atomic
from engine.core.writer import ValidationError, apply_record_bundle


# ---- adapter: URL normalization, editions, citations, volumes ----

def test_normalize_url_digitalnibadatelna_and_kramerius():
    from engine.adapters.cz import theresian_cadastre as tk

    assert tk.normalize_url(
        "http://digitalnibadatelna.nacr.cz/permalink/xyz123;jsessionid=ABCDEF?lang=cs&utm_source=test&scan=4"
    ) == "https://digitalnibadatelna.nacr.cz/permalink/xyz123?scan=4"

    assert tk.normalize_url(
        "https://digitalnibadatelna.nacr.cz/proarchiv_vade/permalink?xid=abc-123&page=2&sessionId=999&token=secret&sid=7"
    ) == "https://digitalnibadatelna.nacr.cz/proarchiv_vade/permalink?xid=abc-123&page=2"

    assert tk.normalize_url("uuid:3112a300-328d-11e4-8e0d-005056827e51") == (
        "https://ceskadigitalniknihovna.cz/uuid/uuid:3112a300-328d-11e4-8e0d-005056827e51"
    )
    assert tk.normalize_url(
        "http://ceskadigitalniknihovna.cz/view/uuid:93a5fc70-29d1-11e4-8f64-005056827e52?page=uuid:11111111-2222-3333-4444-555555555555&foo=bar"
    ) == "https://ceskadigitalniknihovna.cz/view/uuid:93a5fc70-29d1-11e4-8f64-005056827e52?page=uuid:11111111-2222-3333-4444-555555555555"

    with pytest.raises(ValueError):
        tk.normalize_url("ftp://digitalnibadatelna.nacr.cz/file")
    with pytest.raises(ValueError):
        tk.normalize_url("")


def test_printed_editions_and_region_lookup():
    from engine.adapters.cz import theresian_cadastre as tk

    editions = tk.printed_editions()
    assert len(editions) == 3
    assert editions[0]["volume"] == 1
    assert editions[0]["uuid"] == "uuid:3112a300-328d-11e4-8e0d-005056827e51"
    assert editions[1]["volume"] == 2
    assert editions[1]["uuid"] == "uuid:93a5fc70-29d1-11e4-8f64-005056827e52"
    assert editions[2]["volume"] == 3
    assert editions[2]["uuid"] == "uuid:ad54db60-328b-11e4-8f64-005056827e52"

    assert tk.printed_edition_for_region("Bechyňsko")["volume"] == 1
    assert tk.printed_edition_for_region("Hradecko")["volume"] == 1
    assert tk.printed_edition_for_region("Chrudimsko")["volume"] == 1
    assert tk.printed_edition_for_region("Kouřimsko")["volume"] == 2
    assert tk.printed_edition_for_region("Žatecko")["volume"] == 2
    assert tk.printed_edition_for_region("Kouřimsko", dominikal=True)["volume"] == 3
    with pytest.raises(ValueError):
        tk.printed_edition_for_region("")

    # Every region listed in Sv. 1 / Sv. 2 metadata must agree with printed_edition_for_region.
    for ed in editions[:2]:
        listed = ed["regions"].split("(", 1)[1].rstrip(")").split(",")
        for reg in listed:
            assert tk.printed_edition_for_region(reg.strip())["volume"] == ed["volume"], reg


def test_format_citation_original_printed_and_estate():
    from engine.adapters.cz import theresian_cadastre as tk

    c_orig = tk.format_citation(
        region="Bechyňsko",
        estate="Nové Dvory",
        village="Horní Lhota",
        year="1713-1715",
        series="rustikální fase",
        folio="fol. 14r",
        scan="18",
        url="http://digitalnibadatelna.nacr.cz/permalink/demo-1?lang=cs",
    )
    assert "Národní archiv, Praha" in c_orig
    assert "Tereziánský katastr český" in c_orig
    assert "rustikální fase" in c_orig
    assert "Bechyňsko" in c_orig
    assert "Nové Dvory" in c_orig
    assert "Horní Lhota" in c_orig
    assert "fol. 14r" in c_orig
    assert "https://digitalnibadatelna.nacr.cz/permalink/demo-1" in c_orig

    c_print = tk.format_citation(
        source="printed",
        region="Kouřimsko",
        village="Dolní Ves",
        page="214",
    )
    assert "Sv. 2" in c_print
    assert "p. 214" in c_print
    assert "uuid:93a5fc70-29d1-11e4-8f64-005056827e52" in c_print

    c_estate = tk.format_citation(
        source="estate",
        archive="SOA Plzeň",
        estate="Nové Dvory",
        village="Horní Lhota",
        year="1715",
        folio="fol. 5",
    )
    assert "SOA Plzeň" in c_estate
    assert "Velkostatek Nové Dvory" in c_estate

    c_dom = tk.format_citation(region="Bechyňsko", dominikal=True)
    assert "dominikální fase" in c_dom
    with pytest.raises(ValueError):
        tk.format_citation(source="printed")


def test_volume_entry_and_write_volume(tmp_path: Path):
    from engine.adapters.cz import theresian_cadastre as tk

    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="demo", name="Demo", locale="cs", root_name="Jan Novák", build_db=False)

    vid, entry = tk.volume_entry(
        region="Bechyňsko",
        estate="Nové Dvory",
        years="1713-1715",
        series="rustikální fase",
        url="http://digitalnibadatelna.nacr.cz/permalink/tk-demo-01?lang=cs",
    )
    assert vid.startswith("tk_")
    assert entry["portal"] == "nacr-badatelna"
    assert entry["archive"] == "Národní archiv, Praha"
    assert entry["kind"] == "cadastre"
    assert entry["url"] == "https://digitalnibadatelna.nacr.cz/permalink/tk-demo-01"

    saved_id = tk.write_volume(str(ws), vid, entry)
    assert saved_id == vid
    vols = read_json(str(ws / "data" / "volumes.json"), {})
    assert vols[vid]["portal"] == "nacr-badatelna"
    assert vols[vid]["kind"] == "cadastre"


def test_cli_editions_and_normalize_url(capsys):
    from engine.adapters.cz import theresian_cadastre as tk

    assert tk.main(["editions", "--json"]) == 0
    ed = json.loads(capsys.readouterr().out)
    assert len(ed) == 3

    assert tk.main(["normalize-url", "http://digitalnibadatelna.nacr.cz/permalink/abc?lang=cs"]) == 0
    assert capsys.readouterr().out.strip() == "https://digitalnibadatelna.nacr.cz/permalink/abc"

    with pytest.raises(SystemExit) as exc:
        tk.main(["cite", "--source", "printed"])
    assert exc.value.code == 2

    assert tk.main(["volume", "--region", "Bechyňsko", "--dominikal", "--print"]) == 0
    vol_out = json.loads(capsys.readouterr().out)
    assert next(iter(vol_out.values()))["series"] == "dominikální fase"


# ---- ontology, writer, reasoner, coverage ----

def test_cz_and_core_ontology_include_theresian_cadastre():
    ont = load_ontology(["cz"])
    cz_hist = ont.adapters["cz"]["historical_rules"]
    assert cz_hist["berni_rula_year"] == 1654
    assert cz_hist["theresian_cadastre_rustical_fase_years"] == [1713, 1715]
    assert cz_hist["theresian_cadastre_promulgated_year"] == 1748
    assert cz_hist["theresian_cadastre_revised_year"] == 1757

    tk_meta = ont.adapters["cz"]["historical_sources"]["theresian_cadastre"]
    assert tk_meta["portal"] == "nacr-badatelna"
    assert tk_meta["landed_householders_only"] is True
    assert "household_head" in ont.event_kinds["property"]["allowed_roles"]


def test_writer_accepts_cadastre_record_and_hints_event_kind(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="demo", name="Demo", locale="cs", root_name="Jan Dvořák",
                   root_sex="M", root_birth_year=1680, build_db=False)
    root_id = read_json(str(ws / "project.json"), {})["root_person_id"]
    write_json_atomic(str(ws / "data" / "places.json"), {
        "pl_horni_lhota": {"id": "pl_horni_lhota", "name": "Horní Lhota", "country": "CZ"},
    })
    write_json_atomic(str(ws / "data" / "volumes.json"), {
        "tk_bechynsko_nove_dvory": {
            "id": "tk_bechynsko_nove_dvory",
            "archive": "Národní archiv, Praha",
            "portal": "nacr-badatelna",
            "kind": "cadastre",
            "title": "Tereziánský katastr český – Bechyňsko, panství Nové Dvory (1713–1715)",
            "url": "https://digitalnibadatelna.nacr.cz/permalink/demo-1",
        }
    })
    sync_db(str(ws))

    # Wrong event kind "cadastre" suggests "property"
    bad_bundle = {
        "record": {
            "id": "rec_tk_bad",
            "volume_id": "tk_bechynsko_nove_dvory",
            "kind": "cadastre",
            "date": "1714",
            "title": "Tereziánský katastr: Horní Lhota",
            "summary": "Jan Dvořák, sedlák",
            "url": "https://digitalnibadatelna.nacr.cz/permalink/demo-1",
        },
        "events": [{
            "id": "ev_tk_bad",
            "kind": "cadastre",
            "date": {"raw": "1714", "year": 1714, "precision": "year"},
            "place_id": "pl_horni_lhota",
            "participants": [{"person_id": root_id, "role": "principal"}],
            "evidence": [{"record_id": "rec_tk_bad", "confidence": "doc"}],
        }],
    }
    with pytest.raises(ValidationError, match="did you mean 'property'"):
        apply_record_bundle(str(ws), bad_bundle)

    # Valid cadastre record with property event and household_head role
    good_bundle = {
        "record": {
            "id": "rec_tk_1714",
            "volume_id": "tk_bechynsko_nove_dvory",
            "kind": "cadastre",
            "date": "1714",
            "title": "Tereziánský katastr: Horní Lhota",
            "summary": "Jan Dvořák, sedlák na gruntu v Horní Lhotě (rustikální fase 1714).",
            "url": "https://digitalnibadatelna.nacr.cz/permalink/demo-1",
            "transcription": {"orig": "Jan Dworzak, sedlak", "orig_lang": "cs"},
        },
        "events": [{
            "id": "ev_tk_1714",
            "kind": "property",
            "date": {"raw": "1714", "year": 1714, "precision": "year"},
            "place_id": "pl_horni_lhota",
            "detail": "Tereziánský katastr český, rustikální fase 1714",
            "participants": [
                {"person_id": root_id, "role": "principal", "occupation": "sedlák"},
            ],
            "evidence": [{"record_id": "rec_tk_1714", "confidence": "doc"}],
        }],
    }
    res = apply_record_bundle(str(ws), good_bundle)
    assert res["record_id"] == "rec_tk_1714"


def test_reasoner_flags_theresian_cadastre_before_1713(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="demo", name="Demo", locale="cs", root_name="Jan Dvořák",
                   root_sex="M", root_birth_year=1670, build_db=False)
    root_id = read_json(str(ws / "project.json"), {})["root_person_id"]
    write_json_atomic(str(ws / "data" / "places.json"), {
        "pl_horni_lhota": {"id": "pl_horni_lhota", "name": "Horní Lhota", "country": "CZ"},
    })
    write_json_atomic(str(ws / "data" / "events" / "unlinked" / "e_tk.json"), {
        "ev_tk_early": {
            "id": "ev_tk_early",
            "kind": "property",
            "status": "accepted",
            "date": {"raw": "1695", "year": 1695, "precision": "year"},
            "place_id": "pl_horni_lhota",
            "detail": "Tereziánský katastr – rustikální fase",
            "participants": [{"person_id": root_id, "role": "principal"}],
            "evidence": [],
        },
        "ev_tk_ok": {
            "id": "ev_tk_ok",
            "kind": "property",
            "status": "accepted",
            "date": {"raw": "1714", "year": 1714, "precision": "year"},
            "place_id": "pl_horni_lhota",
            "detail": "Tereziánský katastr – rustikální fase",
            "participants": [{"person_id": root_id, "role": "principal"}],
            "evidence": [],
        },
    })
    db_path = sync_db(str(ws))["db_path"]
    con = connect_db(db_path)
    try:
        out = run_reasoner(con, write_results=False)
    finally:
        con.close()
    soft = [f for f in out["soft"] if f["rule_id"] == "historical_regime_mismatch"]
    assert any("ev_tk_early" in f["entity_ids"] for f in soft)
    assert not any("ev_tk_ok" in f["entity_ids"] for f in soft)


def test_coverage_suggests_theresian_cadastre_for_early_18c_bohemian_gap(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="demo", name="Demo", locale="cs", root_name="Jan Dvořák",
                   root_sex="M", root_birth_year=1720, build_db=False)
    root_id = read_json(str(ws / "project.json"), {})["root_person_id"]
    write_json_atomic(str(ws / "data" / "places.json"), {
        "pl_cz": {"id": "pl_cz", "name": "Horní Lhota", "country": "CZ"},
        "pl_fr": {"id": "pl_fr", "name": "Saint-Martin", "country": "FR"},
    })
    write_json_atomic(str(ws / "data" / "persons" / "p_extra.json"), {
        "p_1690_cz": {"id": "p_1690_cz", "full_name": "Václav Král", "sex": "M"},
        "p_1690_fr": {"id": "p_1690_fr", "full_name": "Marie Martin", "sex": "F"},
        "p_1860_cz": {"id": "p_1860_cz", "full_name": "Josef Dvořák", "sex": "M"},
    })
    write_json_atomic(str(ws / "data" / "relationships" / "r_extra.json"), {
        "r1": {"id": "r1", "kind": "parent_child", "from_person_id": "p_1690_cz", "to_person_id": root_id, "role": "father", "status": "accepted"},
        "r2": {"id": "r2", "kind": "parent_child", "from_person_id": "p_1690_fr", "to_person_id": root_id, "role": "mother", "status": "accepted"},
        "r3": {"id": "r3", "kind": "parent_child", "from_person_id": root_id, "to_person_id": "p_1860_cz", "role": "father", "status": "accepted"},
    })
    write_json_atomic(str(ws / "data" / "events" / "unlinked" / "e_extra.json"), {
        "e_cz": {"id": "e_cz", "kind": "birth", "status": "accepted",
                 "date": {"raw": "1690", "year": 1690, "precision": "year"},
                 "place_id": "pl_cz", "participants": [{"person_id": "p_1690_cz", "role": "principal"}], "evidence": []},
        "e_fr": {"id": "e_fr", "kind": "birth", "status": "accepted",
                 "date": {"raw": "1690", "year": 1690, "precision": "year"},
                 "place_id": "pl_fr", "participants": [{"person_id": "p_1690_fr", "role": "principal"}], "evidence": []},
        "e_1860": {"id": "e_1860", "kind": "birth", "status": "accepted",
                   "date": {"raw": "1860", "year": 1860, "precision": "year"},
                   "place_id": "pl_cz", "participants": [{"person_id": "p_1860_cz", "role": "principal"}], "evidence": []},
    })
    db_path = sync_db(str(ws))["db_path"]
    con = connect_db(db_path)
    try:
        cov = build_coverage(con, root=str(ws))
    finally:
        con.close()
    by_id = {row["person_id"]: row for row in cov["queue"]}
    cz_hints = by_id["p_1690_cz"].get("source_hints") or []
    assert any("Tereziánský katastr" in h for h in cz_hints)
    assert not any("Tereziánský katastr" in h for h in (by_id["p_1690_fr"].get("source_hints") or []))
    assert not any("Tereziánský katastr" in h for h in (by_id["p_1860_cz"].get("source_hints") or []))


def test_web_i18n_and_archives_cz_skill_include_cadastre():
    for lang in ("cs", "en", "fr"):
        text = (ROOT / "engine" / "web" / "src" / "i18n" / f"{lang}.ts").read_text(encoding="utf-8")
        assert "cadastre:" in text, f"Missing cadastre label in {lang}.ts"

    skill = (ROOT / "engine" / "skills" / "archives-cz" / "SKILL.md").read_text(encoding="utf-8")
    assert "Tereziánský katastr" in skill
    assert "digitalnibadatelna.nacr.cz" in skill
    assert "landed householders" in skill.lower() or "usedlí" in skill.lower()
