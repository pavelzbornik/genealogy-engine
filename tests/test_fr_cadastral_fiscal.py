"""Tests for French cadastral/fiscal jurisdictions, succession ontology, structured metadata, and doc fixes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import upsert_registry
from engine.core.ontology import load_ontology
from engine.core.reasoner import run_reasoner
from engine.core.scaffold import init_workspace
from engine.core.writer import ValidationError, apply_record_bundle


def _make_fr_workspace(tmp_path: Path) -> tuple[Path, str]:
    ws = tmp_path / "ws_fr"
    info = init_workspace(
        str(ws),
        project_id="ws_fr",
        name="Famille Moreau",
        locale="fr",
        root_name="Jeanne Moreau",
        root_sex="F",
        root_birth_year=1800,
        build_db=True,
    )
    root_pid = info["root_person_id"]
    upsert_registry(
        str(ws),
        "places",
        "pl_valmont",
        {
            "name": "Valmont",
            "country": "FR",
            "jurisdictions": [
                {
                    "kind": "civil_registry",
                    "name": "Valmont",
                    "from_year": 1792,
                    "to_year": 1950,
                    "volume_ids": ["v_ec_valmont"],
                }
            ],
        },
    )
    upsert_registry(
        str(ws),
        "volumes",
        "v_ec_valmont",
        {"archive": "AD Test", "portal": "ad69", "title": "Valmont - Etat civil 1850-1860", "kind": "civil_registry"},
    )
    upsert_registry(
        str(ws),
        "volumes",
        "v_tsa_canton",
        {"archive": "AD Test", "portal": "ad73", "title": "Bureau de Saint-Clair - TSA 3 Q 12", "kind": "succession"},
    )
    upsert_registry(
        str(ws),
        "volumes",
        "v_cad_valmont",
        {"archive": "AD Test", "portal": "ad73", "title": "Valmont - Matrice cadastrale 3 P 4", "kind": "cadastre"},
    )
    upsert_registry(
        str(ws),
        "volumes",
        "v_ec_other",
        {"archive": "AD Test", "portal": "ad69", "title": "Autreville - Etat civil 1850-1860", "kind": "civil_registry"},
    )
    return ws, root_pid


def test_fr_ontology_has_enregistrement_and_cadastre_jurisdictions_and_kinds():
    ont = load_ontology(["fr"])
    fr_jurs = ont.adapters["fr"]["jurisdiction_kinds"]
    assert "enregistrement" in fr_jurs
    assert "cadastre" in fr_jurs

    assert "cadastre" in ont.volume_kinds
    assert "succession" in ont.volume_kinds
    assert "fiscal" in ont.volume_kinds
    assert "cadastre" in ont.record_kinds
    assert "succession" in ont.record_kinds
    assert "fiscal" in ont.record_kinds


def test_reasoner_no_jurisdiction_mismatch_for_fiscal_volume_or_enregistrement_jurisdiction(tmp_path: Path):
    ws, root_pid = _make_fr_workspace(tmp_path)

    # 1. Death event evidenced by a canton-level TSA (kind="succession") volume -> no jurisdiction_mismatch
    bundle_tsa = {
        "record": {
            "id": "r_tsa_death",
            "volume_id": "v_tsa_canton",
            "kind": "succession",
            "date": "1856-05-30",
            "title": "TSA Saint-Clair - Jeanne Moreau",
            "summary": "Death noted in canton TSA.",
        },
        "events": [
            {
                "id": "ev_death_jeanne",
                "kind": "death",
                "date": {"iso": "1856-05-30", "year": 1856, "month": 5, "day": 30, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": root_pid, "role": "principal"}],
                "evidence": [{"record_id": "r_tsa_death", "confidence": "doc"}],
            }
        ],
    }
    res = apply_record_bundle(str(ws), bundle_tsa)
    assert res["record_id"] == "r_tsa_death"

    # 2. Untyped canton volume registered under an `enregistrement` jurisdiction -> no jurisdiction_mismatch
    upsert_registry(
        str(ws),
        "volumes",
        "v_tsa_untyped",
        {"archive": "AD Test", "portal": "ad73", "title": "Bureau de Saint-Clair - 3 Q 99"},
    )
    upsert_registry(
        str(ws),
        "places",
        "pl_valmont",
        {
            "name": "Valmont",
            "country": "FR",
            "jurisdictions": [
                {
                    "kind": "civil_registry",
                    "name": "Valmont",
                    "from_year": 1792,
                    "to_year": 1950,
                    "volume_ids": ["v_ec_valmont"],
                },
                {
                    "kind": "enregistrement",
                    "name": "Saint-Clair",
                    "from_year": 1791,
                    "to_year": 1968,
                    "volume_ids": ["v_tsa_untyped"],
                },
            ],
        },
    )
    bundle_enreg = {
        "record": {
            "id": "r_enreg_death",
            "volume_id": "v_tsa_untyped",
            "kind": "other",
            "date": "1858-02-10",
            "title": "3 Q 99 - Louis Moreau",
            "summary": "Death in enregistrement volume.",
        },
        "new_persons": [{"id": "p_louis", "full_name": "Louis Moreau", "sex": "M"}],
        "events": [
            {
                "id": "ev_death_louis",
                "kind": "death",
                "date": {"iso": "1858-02-10", "year": 1858, "month": 2, "day": 10, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": "p_louis", "role": "principal"}],
                "evidence": [{"record_id": "r_enreg_death", "confidence": "doc"}],
            }
        ],
    }
    assert apply_record_bundle(str(ws), bundle_enreg)["record_id"] == "r_enreg_death"

    # 3. Wrong commune's civil_registry volume -> STILL triggers jurisdiction_mismatch
    bundle_wrong = {
        "record": {
            "id": "r_wrong_ec",
            "volume_id": "v_ec_other",
            "kind": "death",
            "date": "1859-03-14",
            "title": "Autreville - Claire Moreau",
            "summary": "Wrong commune civil registry.",
        },
        "new_persons": [{"id": "p_claire", "full_name": "Claire Moreau", "sex": "F"}],
        "events": [
            {
                "id": "ev_death_claire",
                "kind": "death",
                "date": {"iso": "1859-03-14", "year": 1859, "month": 3, "day": 14, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": "p_claire", "role": "principal"}],
                "evidence": [{"record_id": "r_wrong_ec", "confidence": "doc"}],
            }
        ],
    }
    with pytest.raises(ValidationError) as exc_info:
        apply_record_bundle(str(ws), bundle_wrong)
    assert any(e["code"] == "jurisdiction_mismatch" for e in exc_info.value.errors)

    # 4. Civil-registry volume titled after the canton seat ("Saint-Clair") must STILL trigger jurisdiction_mismatch
    upsert_registry(
        str(ws),
        "volumes",
        "v_ec_saint_clair",
        {"archive": "AD Test", "portal": "ad69", "title": "Saint-Clair - Etat civil 1850-1860", "kind": "civil_registry"},
    )
    bundle_seat_ec = {
        "record": {
            "id": "r_seat_ec",
            "volume_id": "v_ec_saint_clair",
            "kind": "death",
            "date": "1859-04-20",
            "title": "Saint-Clair - Paul Moreau",
            "summary": "Canton seat civil registry should not match Valmont.",
        },
        "new_persons": [{"id": "p_paul_seat", "full_name": "Paul Moreau", "sex": "M"}],
        "events": [
            {
                "id": "ev_death_paul_seat",
                "kind": "death",
                "date": {"iso": "1859-04-20", "year": 1859, "month": 4, "day": 20, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": "p_paul_seat", "role": "principal"}],
                "evidence": [{"record_id": "r_seat_ec", "confidence": "doc"}],
            }
        ],
    }
    with pytest.raises(ValidationError) as exc_seat:
        apply_record_bundle(str(ws), bundle_seat_ec)
    assert any(e["code"] == "jurisdiction_mismatch" for e in exc_seat.value.errors)

    # 5. Place with ONLY an `enregistrement` jurisdiction must NOT block its own civil-registry volumes
    upsert_registry(
        str(ws),
        "places",
        "pl_fiscal_only",
        {
            "name": "Bourgneuf",
            "country": "FR",
            "jurisdictions": [
                {
                    "kind": "enregistrement",
                    "name": "Saint-Clair",
                    "from_year": 1791,
                    "to_year": 1968,
                    "volume_ids": ["v_tsa_untyped"],
                }
            ],
        },
    )
    upsert_registry(
        str(ws),
        "volumes",
        "v_ec_bourgneuf",
        {"archive": "AD Test", "portal": "ad69", "title": "Bourgneuf - Etat civil 1850-1860", "kind": "civil_registry"},
    )
    bundle_fiscal_only = {
        "record": {
            "id": "r_ec_bourgneuf",
            "volume_id": "v_ec_bourgneuf",
            "kind": "death",
            "date": "1859-06-01",
            "title": "Bourgneuf - Anne Moreau",
            "summary": "Civil registry death in commune with only enregistrement registered.",
        },
        "new_persons": [{"id": "p_anne_bg", "full_name": "Anne Moreau", "sex": "F"}],
        "events": [
            {
                "id": "ev_death_anne_bg",
                "kind": "death",
                "date": {"iso": "1859-06-01", "year": 1859, "month": 6, "day": 1, "precision": "exact"},
                "place_id": "pl_fiscal_only",
                "participants": [{"person_id": "p_anne_bg", "role": "principal"}],
                "evidence": [{"record_id": "r_ec_bourgneuf", "confidence": "doc"}],
            }
        ],
    }
    assert apply_record_bundle(str(ws), bundle_fiscal_only)["record_id"] == "r_ec_bourgneuf"


def test_succession_event_allows_post_mortem_principal_and_living_heir(tmp_path: Path):
    ws, root_pid = _make_fr_workspace(tmp_path)
    ont = load_ontology(["fr"])
    desc = ont.describe_event("succession")
    assert desc["sets_life_bound"] == "post_death"
    assert "heir" in desc["roles"]

    # Jeanne Moreau died 1856-12-10, succession declared 1857-04-15 (next calendar year!)
    bundle = {
        "record": {
            "id": "r_succ_jeanne",
            "volume_id": "v_tsa_canton",
            "kind": "succession",
            "date": "1857-04-15",
            "title": "Declaration de succession - Jeanne Moreau",
            "summary": "Estate settled four months after death.",
        },
        "new_persons": [{"id": "p_henri", "full_name": "Henri Moreau", "sex": "M"}],
        "events": [
            {
                "id": "ev_death_jeanne",
                "kind": "death",
                "date": {"iso": "1856-12-10", "year": 1856, "month": 12, "day": 10, "precision": "exact"},
                "place_id": "pl_valmont",
                "date_mismatch_note": "Death occurred 4 months before succession declaration.",
                "participants": [{"person_id": root_pid, "role": "principal"}],
                "evidence": [{"record_id": "r_succ_jeanne", "confidence": "doc"}],
            },
            {
                "id": "ev_succ_jeanne",
                "kind": "succession",
                "date": {"iso": "1857-04-15", "year": 1857, "month": 4, "day": 15, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [
                    {"person_id": root_pid, "role": "principal"},
                    {"person_id": "p_henri", "role": "heir"},
                ],
                "estate": {
                    "movables": 450,
                    "real_estate": 3200,
                    "currency": "francs",
                    "indivision": {"share": "1/2", "note": "joint with surviving brother"},
                },
                "evidence": [{"record_id": "r_succ_jeanne", "confidence": "doc"}],
            },
        ],
    }
    res = apply_record_bundle(str(ws), bundle)
    assert res["record_id"] == "r_succ_jeanne"

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        findings = run_reasoner(con, ont=ont, write_results=False)
        assert not findings["hard"]
        row = con.execute("SELECT extra_json FROM events WHERE id = 'ev_succ_jeanne'").fetchone()
        assert row is not None
        extra = json.loads(row["extra_json"])
        assert extra["estate"]["movables"] == 450
        assert extra["estate"]["real_estate"] == 3200
        assert extra["estate"]["indivision"]["share"] == "1/2"
    finally:
        con.close()

    # An heir who died before the succession still triggers participant_not_alive
    bundle_dead_heir = {
        "record": {
            "id": "r_succ_dead_heir",
            "volume_id": "v_tsa_canton",
            "kind": "succession",
            "date": "1862-05-01",
            "title": "Succession with predeceased heir",
            "summary": "Heir died in 1860, succession in 1862.",
        },
        "new_persons": [
            {"id": "p_paul", "full_name": "Paul Moreau", "sex": "M"},
            {"id": "p_marc", "full_name": "Marc Moreau", "sex": "M"},
        ],
        "events": [
            {
                "id": "ev_death_marc",
                "kind": "death",
                "date": {"iso": "1860-01-10", "year": 1860, "precision": "exact"},
                "place_id": "pl_valmont",
                "date_mismatch_note": "Prior death of heir.",
                "participants": [{"person_id": "p_marc", "role": "principal"}],
                "evidence": [{"record_id": "r_succ_dead_heir", "confidence": "doc"}],
            },
            {
                "id": "ev_succ_paul",
                "kind": "succession",
                "date": {"iso": "1862-05-01", "year": 1862, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [
                    {"person_id": "p_paul", "role": "principal"},
                    {"person_id": "p_marc", "role": "heir"},
                ],
                "evidence": [{"record_id": "r_succ_dead_heir", "confidence": "doc"}],
            },
        ],
    }
    with pytest.raises(ValidationError) as exc_info:
        apply_record_bundle(str(ws), bundle_dead_heir)
    assert any(e["code"] == "participant_not_alive" for e in exc_info.value.errors)

    # Succession without a death date tightens inferred death_max to succession year
    bundle_no_death = {
        "record": {
            "id": "r_succ_no_death",
            "volume_id": "v_tsa_canton",
            "kind": "succession",
            "date": "1870-08-12",
            "title": "TSA only - Pierre Moreau",
            "summary": "Succession declared without known death date.",
        },
        "new_persons": [{"id": "p_pierre", "full_name": "Pierre Moreau", "sex": "M"}],
        "events": [
            {
                "id": "ev_succ_pierre",
                "kind": "succession",
                "date": {"iso": "1870-08-12", "year": 1870, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": "p_pierre", "role": "principal"}],
                "evidence": [{"record_id": "r_succ_no_death", "confidence": "doc"}],
            }
        ],
    }
    assert apply_record_bundle(str(ws), bundle_no_death)["record_id"] == "r_succ_no_death"
    con = connect_db(default_db_path(str(ws)), read_only=False)
    try:
        run_reasoner(con, ont=ont, write_results=True)
        row = con.execute("SELECT est_death_max FROM person_computed WHERE person_id = 'p_pierre'").fetchone()
        assert row is not None and row["est_death_max"] == 1870
    finally:
        con.close()


def test_cadastral_metadata_on_property_event_and_address_and_validation(tmp_path: Path):
    ws, root_pid = _make_fr_workspace(tmp_path)

    # Address with structured cadastral metadata
    upsert_registry(
        str(ws),
        "addresses",
        "addr_combe",
        {
            "id": "addr_combe",
            "place_id": "pl_valmont",
            "kind": "hamlet",
            "label": "La Combe",
            "cadastral": {
                "section": "B",
                "parcels": ["142", "143"],
                "land_use": "vigne et terre",
                "area": {"journaux": 2, "tables": 15, "toises": 4},
                "tax_assessment": {"taille": "12 livres 5 sols", "annual_revenue": 45.5},
                "indivision": True,
            },
        },
    )

    # Property event with structured cadastral metadata
    bundle = {
        "record": {
            "id": "r_cad_jeanne",
            "volume_id": "v_cad_valmont",
            "kind": "cadastre",
            "date": "1832-06-01",
            "title": "Matrice cadastrale Valmont - Jeanne Moreau",
            "summary": "Parcels in section B.",
        },
        "events": [
            {
                "id": "ev_prop_jeanne",
                "kind": "property",
                "date": {"iso": "1832-06-01", "year": 1832, "month": 6, "day": 1, "precision": "exact"},
                "place_id": "pl_valmont",
                "address_id": "addr_combe",
                "participants": [{"person_id": root_pid, "role": "principal"}],
                "cadastral": {
                    "section": "B",
                    "parcels": ["142", "143"],
                    "land_use": "vigne",
                    "area": {"journaux": 2, "tables": 15, "toises": 4},
                    "tax_assessment": {"annual_revenue": 45.5, "currency": "francs"},
                    "indivision": False,
                },
                "evidence": [{"record_id": "r_cad_jeanne", "confidence": "doc"}],
            }
        ],
    }
    assert apply_record_bundle(str(ws), bundle)["record_id"] == "r_cad_jeanne"

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        ev_row = con.execute("SELECT extra_json FROM events WHERE id = 'ev_prop_jeanne'").fetchone()
        assert json.loads(ev_row["extra_json"])["cadastral"]["section"] == "B"
        assert json.loads(ev_row["extra_json"])["cadastral"]["area"]["journaux"] == 2
        addr_row = con.execute("SELECT extra_json FROM addresses WHERE id = 'addr_combe'").fetchone()
        assert json.loads(addr_row["extra_json"])["cadastral"]["parcels"] == ["142", "143"]
    finally:
        con.close()

    # Invalid cadastral metadata is rejected
    bad_bundle = {
        "record": {
            "id": "r_cad_bad",
            "volume_id": "v_cad_valmont",
            "kind": "cadastre",
            "date": "1833-01-01",
            "title": "Bad cadastral",
            "summary": "Malformed cadastral field.",
        },
        "events": [
            {
                "id": "ev_prop_bad",
                "kind": "property",
                "date": {"iso": "1833-01-01", "year": 1833, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": root_pid, "role": "principal"}],
                "cadastral": {"section": "B", "parcels": "142"},  # must be a list
                "evidence": [{"record_id": "r_cad_bad", "confidence": "doc"}],
            }
        ],
    }
    with pytest.raises(ValidationError) as exc_info:
        apply_record_bundle(str(ws), bad_bundle)
    assert any(e["code"] == "invalid_cadastral" for e in exc_info.value.errors)

    bad_estate_bundle = {
        "record": {
            "id": "r_est_bad",
            "volume_id": "v_tsa_canton",
            "kind": "succession",
            "date": "1857-04-15",
            "title": "Bad estate",
            "summary": "Malformed estate field.",
        },
        "events": [
            {
                "id": "ev_succ_bad",
                "kind": "succession",
                "date": {"iso": "1857-04-15", "year": 1857, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": root_pid, "role": "principal"}],
                "estate": "not-a-dict",
                "evidence": [{"record_id": "r_est_bad", "confidence": "doc"}],
            }
        ],
    }
    with pytest.raises(ValidationError) as exc_info2:
        apply_record_bundle(str(ws), bad_estate_bundle)
    assert any(e["code"] == "invalid_estate" for e in exc_info2.value.errors)

    # Structured fields are rejected on event kinds that do not declare them
    bad_bap_bundle = {
        "record": {
            "id": "r_bap_est_bad",
            "volume_id": "v_ec_valmont",
            "kind": "baptism",
            "date": "1835-04-15",
            "title": "Baptism with estate",
            "summary": "Estate is not allowed on baptism.",
        },
        "new_persons": [{"id": "p_luc", "full_name": "Luc Moreau", "sex": "M"}],
        "events": [
            {
                "id": "ev_bap_luc",
                "kind": "baptism",
                "date": {"iso": "1835-04-15", "year": 1835, "precision": "exact"},
                "place_id": "pl_valmont",
                "participants": [{"person_id": "p_luc", "role": "principal"}],
                "estate": {"movables": 100},
                "evidence": [{"record_id": "r_bap_est_bad", "confidence": "doc"}],
            }
        ],
    }
    with pytest.raises(ValidationError) as exc_info3:
        apply_record_bundle(str(ws), bad_bap_bundle)
    assert any(e["code"] == "invalid_estate" for e in exc_info3.value.errors)

    with pytest.raises(ValueError, match="cadastral"):
        upsert_registry(
            str(ws),
            "addresses",
            "addr_bad",
            {"id": "addr_bad", "place_id": "pl_valmont", "label": "Bad", "cadastral": "not-a-dict"},
        )


def test_cli_help_and_archives_fr_skill_fixes():
    skill_text = (ROOT / "engine" / "skills" / "archives-fr" / "SKILL.md").read_text(encoding="utf-8")
    assert "brake curl" not in skill_text
    assert "fr ligeo" in skill_text

    proc = subprocess.run(
        [sys.executable, "-m", "engine", "record", "apply", "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "from_person_id" in proc.stdout
    assert "to_person_id" in proc.stdout
    assert '"from_id"' not in proc.stdout
    assert '"to_id"' not in proc.stdout
