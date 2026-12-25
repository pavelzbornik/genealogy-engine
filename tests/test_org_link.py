"""Tests for Phase 3: linking structured open-data refs into organizations."""
from __future__ import annotations

import json
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.org_link import link_open_data_organizations, normalize_military_unit_name
from engine.core.storage import write_json_atomic
from engine import __main__ as cli


def _make_workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events" / "by-volume").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(root / "project.json", {
        "schema_version": 1,
        "id": "demo",
        "locale": "fr",
        "name": "Demo",
        "root_person_id": "P_ROOT",
        "adapters": ["fr"],
    })
    write_json_atomic(root / "data" / "places.json", {
        "pl_fr_99001_valbourg": {"id": "pl_fr_99001_valbourg", "name": "Valbourg", "country": "FR"},
        "pl_lindenfeld": {"id": "pl_lindenfeld", "name": "Lindenfeld", "country": "CZ"},
    })
    write_json_atomic(root / "data" / "addresses.json", {})
    write_json_atomic(root / "data" / "volumes.json", {
        "vol_od": {"id": "vol_od", "archive": "Open Data", "portal": "open-data", "title": "Open Data", "kind": "database"},
    })
    write_json_atomic(root / "data" / "documents.json", {})
    write_json_atomic(root / "data" / "persons" / "0.json", {
        "P_ROOT": {"id": "P_ROOT", "slug": "jean-martin", "given_name": "Jean", "surname": "Martin", "full_name": "Jean Martin", "sex": "M", "living_override": False},
        "P_ELU": {"id": "P_ELU", "slug": "paul-martin", "given_name": "Paul", "surname": "Martin", "full_name": "Paul Martin", "sex": "M", "living_override": True},
        "P_SOL1": {"id": "P_SOL1", "slug": "louis-martin", "given_name": "Louis", "surname": "Martin", "full_name": "Louis Martin", "sex": "M", "living_override": False},
        "P_SOL2": {"id": "P_SOL2", "slug": "henri-martin", "given_name": "Henri", "surname": "Martin", "full_name": "Henri Martin", "sex": "M", "living_override": False},
        "P_SOL3": {"id": "P_SOL3", "slug": "pierre-martin", "given_name": "Pierre", "surname": "Martin", "full_name": "Pierre Martin", "sex": "M", "living_override": False},
        "P_CZ1": {"id": "P_CZ1", "slug": "jan-novak", "given_name": "Jan", "surname": "Novák", "full_name": "Jan Novák", "sex": "M", "living_override": False},
        "P_CZ2": {"id": "P_CZ2", "slug": "karel-novak", "given_name": "Karel", "surname": "Novák", "full_name": "Karel Novák", "sex": "M", "living_override": False},
        "P_LIV_SENS": {"id": "P_LIV_SENS", "slug": "luc-martin", "given_name": "Luc", "surname": "Martin", "full_name": "Luc Martin", "sex": "M", "living_override": True},
    })
    write_json_atomic(root / "data" / "records" / "od.json", {
        "rec_epci": {"id": "rec_epci", "volume_id": "vol_od", "kind": "membership", "title": "Mandat EPCI"},
        "rec_commune": {"id": "rec_commune", "volume_id": "vol_od", "kind": "membership", "title": "Mandat commune"},
        "rec_commune_nosiren": {"id": "rec_commune_nosiren", "volume_id": "vol_od", "kind": "membership", "title": "Mandat sans SIREN"},
        "rec_sole": {"id": "rec_sole", "volume_id": "vol_od", "kind": "occupation", "title": "Entrepreneur individuel"},
        "rec_dec": {"id": "rec_dec", "volume_id": "vol_od", "kind": "other", "title": "Décoration"},
        "rec_shd": {"id": "rec_shd", "volume_id": "vol_od", "kind": "other", "title": "Dossier SHD"},
        "rec_mil1": {"id": "rec_mil1", "volume_id": "vol_od", "kind": "military", "title": "Fiche soldat 1"},
        "rec_mil2_death": {"id": "rec_mil2_death", "volume_id": "vol_od", "kind": "death", "title": "Mort pour la France 2"},
        "rec_mil1_burial": {"id": "rec_mil1_burial", "volume_id": "vol_od", "kind": "burial", "title": "Sépulture soldat 1"},
        "rec_mil_air": {"id": "rec_mil_air", "volume_id": "vol_od", "kind": "military", "title": "Base aérienne"},
        "rec_mil_doubt1": {"id": "rec_mil_doubt1", "volume_id": "vol_od", "kind": "military", "title": "Aéro générique"},
        "rec_mil_doubt2": {"id": "rec_mil_doubt2", "volume_id": "vol_od", "kind": "military", "title": "Compagnie colonelle"},
        "rec_mil_doubt3": {"id": "rec_mil_doubt3", "volume_id": "vol_od", "kind": "burial", "title": "Sigle RMLE"},
        "rec_mil_doubt4": {"id": "rec_mil_doubt4", "volume_id": "vol_od", "kind": "military", "title": "Unité composée"},
        "rec_cz1": {"id": "rec_cz1", "volume_id": "vol_od", "kind": "occupation", "title": "Firma 1"},
        "rec_cz2": {"id": "rec_cz2", "volume_id": "vol_od", "kind": "occupation", "title": "Firma 2"},
        "rec_sens_liv": {"id": "rec_sens_liv", "volume_id": "vol_od", "kind": "membership", "title": "Clinique"},
        "rec_sens_dec": {"id": "rec_sens_dec", "volume_id": "vol_od", "kind": "occupation", "title": "Hôpital historique"},
    })
    write_json_atomic(root / "data" / "events" / "by-volume" / "od.json", {
        "ev_elu_birth": {
            "id": "ev_elu_birth", "kind": "birth", "status": "accepted",
            "date": {"iso": "1980-01-02", "year": 1980, "precision": "exact"},
            "participants": [{"person_id": "P_ELU", "role": "principal"}],
            "evidence": [{"record_id": "rec_epci", "confidence": "prob"}],
        },
        "ev_elu_epci": {
            "id": "ev_elu_epci", "kind": "membership", "status": "accepted",
            "date": {"iso": "2026-03-22", "year": 2026, "precision": "exact"},
            "participants": [{"person_id": "P_ELU", "role": "principal"}],
            "evidence": [{"record_id": "rec_epci", "confidence": "prob"}],
        },
        "ev_elu_commune": {
            "id": "ev_elu_commune", "kind": "membership", "status": "accepted",
            "date": {"iso": "2026-03-22", "year": 2026, "precision": "exact"},
            "participants": [{"person_id": "P_ELU", "role": "principal"}],
            "evidence": [{"record_id": "rec_commune", "confidence": "prob"}],
        },
        "ev_elu_nosiren": {
            "id": "ev_elu_nosiren", "kind": "membership", "status": "accepted",
            "date": {"iso": "2026-03-22", "year": 2026, "precision": "exact"},
            "participants": [{"person_id": "P_ELU", "role": "principal"}],
            "evidence": [{"record_id": "rec_commune_nosiren", "confidence": "prob"}],
        },
        "ev_sole": {
            "id": "ev_sole", "kind": "occupation", "status": "accepted",
            "date": {"iso": "2010", "year": 2010, "precision": "year"},
            "participants": [{"person_id": "P_ELU", "role": "principal"}],
            "evidence": [{"record_id": "rec_sole", "confidence": "prob"}],
        },
        "ev_dec": {
            "id": "ev_dec", "kind": "other", "status": "accepted",
            "date": {"iso": "1920", "year": 1920, "precision": "year"},
            "participants": [{"person_id": "P_SOL1", "role": "principal"}],
            "evidence": [{"record_id": "rec_dec", "confidence": "prob"}],
        },
        "ev_shd": {
            "id": "ev_shd", "kind": "military", "status": "accepted",
            "date": {"iso": "1944", "year": 1944, "precision": "year"},
            "participants": [{"person_id": "P_SOL1", "role": "principal"}],
            "evidence": [{"record_id": "rec_shd", "confidence": "prob"}],
        },
        "ev_mil1": {
            "id": "ev_mil1", "kind": "military", "status": "accepted",
            "date": {"iso": "1914", "year": 1914, "precision": "year"},
            "participants": [{"person_id": "P_SOL1", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil1", "confidence": "doc"}],
        },
        "ev_mil1_bur": {
            "id": "ev_mil1_bur", "kind": "burial", "status": "accepted",
            "date": {"iso": "1915-05-10", "year": 1915, "precision": "exact"},
            "participants": [{"person_id": "P_SOL1", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil1_burial", "confidence": "prob"}],
        },
        "ev_mil2_death": {
            "id": "ev_mil2_death", "kind": "death", "status": "accepted",
            "date": {"iso": "1916-09-01", "year": 1916, "precision": "exact"},
            "participants": [{"person_id": "P_SOL2", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil2_death", "confidence": "doc"}],
        },
        "ev_mil_air": {
            "id": "ev_mil_air", "kind": "military", "status": "accepted",
            "date": {"iso": "1938", "year": 1938, "precision": "year"},
            "participants": [{"person_id": "P_SOL3", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil_air", "confidence": "prob"}],
        },
        "ev_mil_d1": {
            "id": "ev_mil_d1", "kind": "military", "status": "accepted",
            "date": {"iso": "1916", "year": 1916, "precision": "year"},
            "participants": [{"person_id": "P_SOL3", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil_doubt1", "confidence": "prob"}],
        },
        "ev_mil_d2": {
            "id": "ev_mil_d2", "kind": "military", "status": "accepted",
            "date": {"iso": "1710", "year": 1710, "precision": "year"},
            "participants": [{"person_id": "P_SOL3", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil_doubt2", "confidence": "prob"}],
        },
        "ev_mil_d3": {
            "id": "ev_mil_d3", "kind": "burial", "status": "accepted",
            "date": {"iso": "1919-02-12", "year": 1919, "precision": "exact"},
            "participants": [{"person_id": "P_SOL3", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil_doubt3", "confidence": "prob"}],
        },
        "ev_mil_d4": {
            "id": "ev_mil_d4", "kind": "military", "status": "accepted",
            "date": {"iso": "1917", "year": 1917, "precision": "year"},
            "participants": [{"person_id": "P_SOL3", "role": "principal"}],
            "evidence": [{"record_id": "rec_mil_doubt4", "confidence": "prob"}],
        },
        "ev_cz1": {
            "id": "ev_cz1", "kind": "occupation", "status": "accepted",
            "date": {"iso": "1995", "year": 1995, "precision": "year"},
            "participants": [{"person_id": "P_CZ1", "role": "principal"}],
            "evidence": [{"record_id": "rec_cz1", "confidence": "prob"}],
        },
        "ev_cz2": {
            "id": "ev_cz2", "kind": "occupation", "status": "accepted",
            "date": {"iso": "1998", "year": 1998, "precision": "year"},
            "participants": [{"person_id": "P_CZ2", "role": "principal"}],
            "evidence": [{"record_id": "rec_cz2", "confidence": "prob"}],
        },
        "ev_sens_liv": {
            "id": "ev_sens_liv", "kind": "membership", "status": "accepted",
            "date": {"iso": "2020", "year": 2020, "precision": "year"},
            "participants": [{"person_id": "P_LIV_SENS", "role": "principal"}],
            "evidence": [{"record_id": "rec_sens_liv", "confidence": "prob"}],
        },
        "ev_sens_dec": {
            "id": "ev_sens_dec", "kind": "occupation", "status": "accepted",
            "date": {"iso": "1920", "year": 1920, "precision": "year"},
            "participants": [{"person_id": "P_ROOT", "role": "principal"}],
            "evidence": [{"record_id": "rec_sens_dec", "confidence": "prob"}],
        },
    })
    sync_db(str(root), refresh=True)
    return root


def test_normalize_military_unit_name_and_doubtful_guards():
    assert normalize_military_unit_name("101e régiment d'infanterie (101e RI)") == ("101e régiment d'infanterie", None)
    assert normalize_military_unit_name("101e régiment d’infanterie") == ("101e régiment d'infanterie", None)
    assert normalize_military_unit_name("base aérienne 901 (BA 901)") == ("Base aérienne 901", None)
    assert normalize_military_unit_name("9e groupe d'artillerie de campagne (9e GAC)") == (
        "9e groupe d'artillerie de campagne", None
    )

    for raw in [
        "Aéronautique militaire (1914-1918)",
        "Légion étrangère (1914)",
        "compagnie Colonelle",
        "1 X.Y.Z.",
        "2 A.B.C.",
        "101e régiment d'infanterie (101e RI), 12e compagnie de transport",
        "",
    ]:
        canon, reason = normalize_military_unit_name(raw)
        assert canon is None and reason is not None, f"expected doubtful for {raw!r}"


def test_link_open_data_dry_run_apply_idempotent_and_guards(tmp_path: Path):
    root = _make_workspace(tmp_path)
    refs_path = tmp_path / "refs.json"
    siren_map_path = tmp_path / "sirens.json"
    siren_map_path.write_text(json.dumps({"99001": "210000001"}), encoding="utf-8")
    refs = {
        "rec_epci": {"official_id": "240000001", "official_name": "Valbourg Métropole", "kind": "epci", "commune": "Valbourg", "commune_code": "99001", "role": "Conseiller communautaire", "from": "2026-03-22"},
        "rec_commune": {"official_id": "99001", "official_name": "Commune de Aubigny", "kind": "municipality", "commune": "Valbourg", "commune_code": "99001", "role": "Conseiller municipal", "from": "2026-03-22"},
        "rec_commune_nosiren": {"official_id": "99999", "official_name": "Commune Inconnue", "kind": "municipality", "commune": "Inconnue", "commune_code": "99999", "role": "Conseiller municipal"},
        "rec_sole": {"official_id": "400000001", "official_name": "PAUL MARTIN", "kind": "sole_trader", "role": "entrepreneur individuel"},
        "rec_dec": {"official_id": "10001", "official_name": "Ordre national de la Légion d'honneur", "kind": "decoration", "role": "décoré"},
        "rec_shd": {"official_id": "GR 16 P 0001", "official_name": "Service historique de la Défense, Vincennes", "kind": "resistance_file", "role": "FFL"},
        "rec_mil1": {"official_id": "101e régiment d'infanterie (101e RI)", "official_name": "101e régiment d'infanterie (101e RI)", "kind": "military_unit", "commune": "Valbourg", "role": "soldat de 2e classe", "from": "1914"},
        "rec_mil2_death": {"official_id": "101e régiment d'infanterie (101e RI)", "official_name": "101e régiment d'infanterie (101e RI)", "kind": "military_unit", "commune": "Valbourg", "role": "caporal", "from": "1914", "to": "1916-09-01"},
        "rec_mil1_burial": {"official_id": "101e régiment d'infanterie (101e RI)", "official_name": "101e régiment d'infanterie (101e RI)", "kind": "military_unit", "commune": "Valbourg", "role": "soldat", "to": "1915-05-10"},
        "rec_mil_air": {"official_id": "base aérienne 901 (BA 901)", "official_name": "base aérienne 901 (BA 901)", "kind": "military_unit", "role": "mécanicien"},
        "rec_mil_doubt1": {"official_id": None, "official_name": "Aéronautique militaire (1914-1918)", "kind": "military_unit", "role": "aviateur"},
        "rec_mil_doubt2": {"official_id": "compagnie Colonelle", "official_name": "compagnie Colonelle", "kind": "military_unit", "role": "anspessade"},
        "rec_mil_doubt3": {"official_id": "1 X.Y.Z.", "official_name": "1 X.Y.Z.", "kind": "military_unit", "role": "soldat"},
        "rec_mil_doubt4": {"official_id": "101e régiment d'infanterie (101e RI), 12e compagnie de transport", "official_name": "101e régiment d'infanterie (101e RI), 12e compagnie de transport", "kind": "military_unit", "role": "soldat"},
        "rec_cz1": {"official_id": "12345678", "official_name": "Bohemia Mill s.r.o.", "kind": "company", "commune": "Lindenfeld", "role": "jednatel"},
        "rec_cz2": {"official_id": "12345678", "official_name": "Bohemia Mill s.r.o.", "kind": "company", "commune": "Lindenfeld", "role": "společník"},
        "rec_sens_liv": {"official_id": "88887777", "official_name": "Clinique Saint-Luc", "kind": "company", "role": "administrateur"},
        "rec_sens_dec": {"official_id": "77776666", "official_name": "Hôpital de Lindenfeld", "kind": "other", "role": "infirmier"},
    }
    refs_path.write_text(json.dumps(refs, ensure_ascii=False), encoding="utf-8")
    rec_bytes_before = (root / "data" / "records" / "od.json").read_bytes()

    # 1. Dry run makes zero writes and returns full structured preview
    dry = link_open_data_organizations(str(root), str(refs_path), siren_map_path=str(siren_map_path), apply=False)
    assert dry["dry_run"] is True
    assert not (root / "data" / "organizations.json").exists()
    assert dry["counts_by_kind"] == {"company": 2, "military_unit": 2, "municipality": 2, "other": 1}
    assert dry["skipped"]["sole_trader"] == 1
    assert dry["skipped"]["decoration"] == 1
    assert dry["skipped"]["archive_or_file"] == 1
    assert dry["skipped"]["missing_official_id"] == 1
    assert dry["skipped"].get("sensitive_living", 0) == 0
    assert dry["skipped"]["already_linked"] == 1
    assert len(dry["doubtful_units"]) == 4
    multi_names = {m["name"] for m in dry["multi_person_organizations"]}
    assert multi_names == {"101e régiment d'infanterie", "Bohemia Mill s.r.o."}

    # 2. Apply creates orgs, updates existing events, creates 1 military event for death-only soldier,
    # leaves birth event and data/records/*.json untouched
    res = link_open_data_organizations(str(root), str(refs_path), siren_map_path=str(siren_map_path), apply=True)
    assert res["dry_run"] is False
    assert (root / "data" / "records" / "od.json").read_bytes() == rec_bytes_before

    orgs = json.loads((root / "data" / "organizations.json").read_text("utf-8"))
    assert len(orgs) == 7
    # Verify seat_place_id set for municipality & Czech company, NEVER copied from soldier commune for military_unit
    reg_org = next(o for o in orgs.values() if o["name"] == "101e régiment d'infanterie")
    assert reg_org.get("seat_place_id") is None
    comm_org = next(o for o in orgs.values() if o["name"] == "Commune d'Aubigny")
    assert comm_org["identifiers"] == {"fr_siren": "210000001"}
    assert comm_org["seat_place_id"] == "pl_fr_99001_valbourg"
    cz_org = next(o for o in orgs.values() if o["name"] == "Bohemia Mill s.r.o.")
    assert cz_org["identifiers"] == {"cz_ico": "12345678"}
    assert cz_org["seat_place_id"] == "pl_lindenfeld"
    clinique = next(o for o in orgs.values() if "Clinique" in o["name"])
    assert clinique.get("sensitive_category") == "health"
    hopital = next(o for o in orgs.values() if "Hôpital" in o["name"])
    assert hopital.get("sensitive_category") == "health"

    evs = json.loads((root / "data" / "events" / "by-volume" / "od.json").read_text("utf-8"))
    assert evs["ev_elu_birth"].get("organization_id") is None
    assert evs["ev_elu_epci"]["organization_id"] == "org_valbourg-metropole"
    assert evs["ev_elu_epci"]["organization_role"] == "Conseiller communautaire"
    assert evs["ev_mil1"]["organization_id"] == reg_org["id"]
    # Death-only soldier P_SOL2 got a clean new military event referencing rec_mil2_death; P_SOL1 did NOT get a duplicate!
    p_sol2_mil = [e for e in evs.values() if e["kind"] == "military" and e.get("organization_id") == reg_org["id"] and any(p["person_id"] == "P_SOL2" for p in e["participants"])]
    assert len(p_sol2_mil) == 1
    assert p_sol2_mil[0]["organization_role"] == "caporal"
    assert p_sol2_mil[0]["evidence"] == [{"record_id": "rec_mil2_death", "confidence": "doc"}]
    p_sol1_mil = [e for e in evs.values() if e["kind"] == "military" and e.get("organization_id") == reg_org["id"] and any(p["person_id"] == "P_SOL1" for p in e["participants"])]
    assert len(p_sol1_mil) == 1

    # Verify SQLite synced cleanly
    con = connect_db(default_db_path(str(root)))
    try:
        cnt = con.execute("SELECT COUNT(*) FROM organizations").fetchone()[0]
        assert cnt == 7
    finally:
        con.close()

    # 3. Re-running apply is strictly idempotent (zero mutations)
    res2 = link_open_data_organizations(str(root), str(refs_path), siren_map_path=str(siren_map_path), apply=True)
    assert res2["organizations_created"] == 0
    assert res2["events_updated"] == 0
    assert res2["events_created"] == 0


def test_cli_organization_link_open_data(tmp_path: Path, capsys):
    root = _make_workspace(tmp_path)
    refs_path = tmp_path / "refs_cli.json"
    refs_path.write_text(json.dumps({
        "rec_cz1": {"official_id": "12345678", "official_name": "Bohemia Mill s.r.o.", "kind": "company", "role": "jednatel"},
    }), encoding="utf-8")
    rc = cli.main(["--root", str(root), "organization", "link-open-data", str(refs_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["organizations_created"] == 1
    assert not (root / "data" / "organizations.json").exists()

    rc2 = cli.main(["--root", str(root), "organization", "link-open-data", str(refs_path), "--apply"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["dry_run"] is False
    assert out2["organizations_created"] == 1
    assert (root / "data" / "organizations.json").exists()


def test_org_link_edge_cases_stale_db_dates_admin_code_reuse_and_conflicts(tmp_path: Path):
    """Regression coverage for Round 1 findings (stale/absent DB, invalid dates, admin_code,
    existing sensitive org reuse, multi-identifier in-batch dedup, conflict_other_org, curly apostrophe)."""
    root = tmp_path / "edge_ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events" / "by-volume").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(root / "project.json", {
        "schema_version": 1, "id": "edge", "locale": "fr", "name": "Edge",
        "root_person_id": "P_DEC", "adapters": ["fr"],
    })
    # Place matched strictly via canonical admin_code (non-matching id & homonym names)
    write_json_atomic(root / "data" / "places.json", {
        "pl_saint_loup_a": {"id": "pl_saint_loup_a", "name": "Saint-Loup", "admin_code": "99111"},
        "pl_saint_loup_b": {"id": "pl_saint_loup_b", "name": "Saint-Loup", "admin_code": "99222"},
    })
    write_json_atomic(root / "data" / "addresses.json", {})
    write_json_atomic(root / "data" / "volumes.json", {
        "vol_od": {"id": "vol_od", "archive": "OD", "portal": "od", "title": "OD", "kind": "database"},
    })
    write_json_atomic(root / "data" / "documents.json", {})
    # Pre-existing orgs: neutral legal name with sensitive former_names; military unit with curly apostrophe; existing org for conflict
    write_json_atomic(root / "data" / "organizations.json", {
        "org_alpha_reused": {
            "id": "org_alpha_reused",
            "name": "Alpha Holding s.r.o.",
            "kind": "company",
            "identifiers": {"cz_ico": "55554444"},
            "former_names": [{"name": "Sanatorium Alpha"}],
        },
        "org_existing_unit": {
            "id": "org_existing_unit",
            "name": "102e régiment d\u2019infanterie",
            "kind": "military_unit",
        },
        "org_other_holder": {
            "id": "org_other_holder",
            "name": "Other Corp",
            "kind": "company",
            "identifiers": {"cz_ico": "33332222"},
        },
    })
    # Note: NO SQLite DB synced (absent DB) AND P_LIV_UNSYNCED has living_override=None (born 1988, no death!)
    write_json_atomic(root / "data" / "persons" / "0.json", {
        "P_DEC": {"id": "P_DEC", "slug": "jean-old", "given_name": "Jean", "surname": "Old", "full_name": "Jean Old", "sex": "M", "living_override": False},
        "P_LIV_UNSYNCED": {"id": "P_LIV_UNSYNCED", "slug": "marc-young", "given_name": "Marc", "surname": "Young", "full_name": "Marc Young", "sex": "M"},
    })
    write_json_atomic(root / "data" / "records" / "od.json", {
        "r_sens_unsynced": {"id": "r_sens_unsynced", "volume_id": "vol_od", "kind": "membership", "title": "Union"},
        "r_reused_sens": {"id": "r_reused_sens", "volume_id": "vol_od", "kind": "membership", "title": "Holding"},
        "r_party_dec": {"id": "r_party_dec", "volume_id": "vol_od", "kind": "membership", "title": "Party"},
        "r_baddate_death": {"id": "r_baddate_death", "volume_id": "vol_od", "kind": "death", "title": "Death"},
        "r_admin_code": {"id": "r_admin_code", "volume_id": "vol_od", "kind": "membership", "title": "Commune"},
        "r_multi_id_1": {"id": "r_multi_id_1", "volume_id": "vol_od", "kind": "occupation", "title": "Multi 1"},
        "r_multi_id_2": {"id": "r_multi_id_2", "volume_id": "vol_od", "kind": "occupation", "title": "Multi 2"},
        "r_conflict": {"id": "r_conflict", "volume_id": "vol_od", "kind": "occupation", "title": "Conflict"},
    })
    write_json_atomic(root / "data" / "events" / "by-volume" / "od.json", {
        "ev_liv_birth": {
            "id": "ev_liv_birth", "kind": "birth", "status": "accepted",
            "date": {"iso": "1988-06-15", "year": 1988, "precision": "exact"},
            "participants": [{"person_id": "P_LIV_UNSYNCED", "role": "principal"}],
            "evidence": [{"record_id": "r_sens_unsynced", "confidence": "prob"}],
        },
        "ev_sens_unsynced": {
            "id": "ev_sens_unsynced", "kind": "membership", "status": "accepted",
            "date": {"iso": "2020", "year": 2020, "precision": "year"},
            "participants": [{"person_id": "P_LIV_UNSYNCED", "role": "principal"}],
            "evidence": [{"record_id": "r_sens_unsynced", "confidence": "prob"}],
        },
        "ev_reused_sens": {
            "id": "ev_reused_sens", "kind": "membership", "status": "accepted",
            "date": {"iso": "2021", "year": 2021, "precision": "year"},
            "participants": [{"person_id": "P_LIV_UNSYNCED", "role": "principal"}],
            "evidence": [{"record_id": "r_reused_sens", "confidence": "prob"}],
        },
        "ev_party_dec": {
            "id": "ev_party_dec", "kind": "membership", "status": "accepted",
            "date": {"iso": "1930", "year": 1930, "precision": "year"},
            "participants": [{"person_id": "P_DEC", "role": "principal"}],
            "evidence": [{"record_id": "r_party_dec", "confidence": "prob"}],
        },
        "ev_baddate_death": {
            "id": "ev_baddate_death", "kind": "death", "status": "accepted",
            "date": {"iso": "1915-05-01", "year": 1915, "precision": "exact"},
            "participants": [{"person_id": "P_DEC", "role": "principal"}],
            "evidence": [{"record_id": "r_baddate_death", "confidence": "fam"}],
        },
        "ev_admin_code": {
            "id": "ev_admin_code", "kind": "membership", "status": "accepted",
            "date": {"iso": "1950", "year": 1950, "precision": "year"},
            "participants": [{"person_id": "P_DEC", "role": "principal"}],
            "evidence": [{"record_id": "r_admin_code", "confidence": "prob"}],
        },
        "ev_multi_1": {
            "id": "ev_multi_1", "kind": "occupation", "status": "accepted",
            "date": {"iso": "1960", "year": 1960, "precision": "year"},
            "participants": [{"person_id": "P_DEC", "role": "principal"}],
            "evidence": [{"record_id": "r_multi_id_1", "confidence": "prob"}],
        },
        "ev_multi_2": {
            "id": "ev_multi_2", "kind": "occupation", "status": "accepted",
            "date": {"iso": "1961", "year": 1961, "precision": "year"},
            "participants": [{"person_id": "P_DEC", "role": "principal"}],
            "evidence": [{"record_id": "r_multi_id_2", "confidence": "prob"}],
        },
        "ev_conflict": {
            "id": "ev_conflict", "kind": "occupation", "status": "accepted",
            "date": {"iso": "1965", "year": 1965, "precision": "year"},
            "participants": [{"person_id": "P_DEC", "role": "principal"}],
            "evidence": [{"record_id": "r_conflict", "confidence": "prob"}],
            "organization_id": "org_other_holder",
        },
    })

    refs_path = tmp_path / "edge_refs.json"
    siren_map_path = tmp_path / "edge_sirens.json"
    siren_map_path.write_text(json.dumps({"99111": "219911101"}), encoding="utf-8")
    refs_path.write_text(json.dumps({
        "r_sens_unsynced": {"official_id": "11112222", "official_name": "Syndicat Général", "kind": "association", "role": "membre"},
        "r_reused_sens": {"official_id": "55554444", "official_name": "Alpha Holding s.r.o.", "kind": "company", "role": "membre"},
        "r_party_dec": {"official_id": "22223333", "official_name": "Parti politique local", "kind": "association", "role": "membre"},
        "r_baddate_death": {"official_id": "102e régiment d'infanterie (102e RI)", "official_name": "102e régiment d'infanterie (102e RI)", "kind": "military_unit", "role": "soldat", "from": "1915-02-30", "to": "1915-13-00"},
        "r_admin_code": {"official_id": "99111", "official_name": "Commune de Saint-Loup", "kind": "municipality", "commune": "Saint-Loup", "commune_code": "99111", "role": "Maire"},
        "r_multi_id_1": {"identifiers": {"cz_ico": "44445555", "fr_siren": "444455556"}, "official_name": "Cross Border s.r.o.", "kind": "company", "role": "director"},
        "r_multi_id_2": {"official_id": "444455556", "official_name": "Cross Border SAS", "kind": "company", "role": "partner"},
        "r_conflict": {"official_id": "66667777", "official_name": "Never Created Corp", "kind": "company", "role": "director"},
    }, ensure_ascii=False), encoding="utf-8")

    res = link_open_data_organizations(str(root), str(refs_path), siren_map_path=str(siren_map_path), apply=True)
    # 1. Political party, trade union, and reused sensitive org are tagged & linked (governed by living_policy)
    assert res["skipped"].get("sensitive_living", 0) == 0
    assert res["skipped"]["conflict_other_org"] == 1
    orgs = json.loads((root / "data" / "organizations.json").read_text("utf-8"))
    # Commune de Saint-Loup + Cross Border s.r.o. + Syndicat Général + Parti politique local created; Never Created Corp NOT created
    assert res["organizations_created"] == 4
    assert not any("Never Created" in o["name"] for o in orgs.values())
    assert any("Syndicat" in o["name"] and o.get("sensitive_category") == "union" for o in orgs.values())
    assert any("Parti politique" in o["name"] and o.get("sensitive_category") == "party" for o in orgs.values())
    # 2. admin_code disambiguated Saint-Loup homonym cleanly
    sl_org = next(o for o in orgs.values() if o["name"] == "Commune de Saint-Loup")
    assert sl_org["seat_place_id"] == "pl_saint_loup_a"
    # 3. Curly-apostrophe existing 102e RI reused without duplicate, invalid dates fell back to valid death date, and confidence stayed 'fam' (not upgraded to 'prob')
    assert sum(1 for o in orgs.values() if o["kind"] == "military_unit") == 1
    evs = json.loads((root / "data" / "events" / "by-volume" / "od.json").read_text("utf-8"))
    created_mil = evs["ev_orglink_r_baddate_death"]
    assert created_mil["organization_id"] == "org_existing_unit"
    assert created_mil["date"]["iso"] == "1915-05-01"
    assert created_mil["evidence"] == [{"record_id": "r_baddate_death", "confidence": "fam"}]
    # 4. In-batch multi-identifier dedup linked both events to the single Cross Border org
    assert evs["ev_multi_1"]["organization_id"] == evs["ev_multi_2"]["organization_id"]


def test_org_link_czech_legal_forms_private_records_and_elections(tmp_path: Path):
    """Czech open-data legal forms map cleanly, private records & elections & sole traders are skipped."""
    root = tmp_path / "cz_ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events" / "by-volume").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(root / "project.json", {
        "schema_version": 1, "id": "czdemo", "locale": "cs", "name": "CZ Demo",
        "root_person_id": "P_CZ_DEC", "adapters": ["cz"],
    })
    write_json_atomic(root / "data" / "places.json", {
        "pl_lipa": {"id": "pl_lipa", "name": "Lípa", "admin_code": "599901"},
    })
    write_json_atomic(root / "data" / "addresses.json", {})
    write_json_atomic(root / "data" / "volumes.json", {
        "vol_od": {"id": "vol_od", "archive": "OD", "portal": "od", "title": "OD", "kind": "database"},
        "vol_priv": {"id": "vol_priv", "archive": "OD", "portal": "od", "title": "Private OD", "kind": "database", "private": True},
        "vol_extra_priv": {"id": "vol_extra_priv", "archive": "OD", "portal": "od", "title": "Extra Priv", "kind": "database", "extra": {"private": True}},
        "vol_family": {"id": "vol_family", "archive": "Family", "portal": "family", "title": "Family docs", "kind": "family_document"},
    })
    write_json_atomic(root / "data" / "documents.json", {})
    write_json_atomic(root / "data" / "persons" / "0.json", {
        "P_CZ_DEC": {"id": "P_CZ_DEC", "slug": "jan-novak", "given_name": "Jan", "surname": "Novák", "full_name": "Jan Novák", "sex": "M", "living_override": False},
        "P_CZ_LIV": {"id": "P_CZ_LIV", "slug": "eva-novakova", "given_name": "Eva", "surname": "Nováková", "full_name": "Eva Nováková", "sex": "F", "living_override": True},
    })
    write_json_atomic(root / "data" / "records" / "od.json", {
        "r_sro": {"id": "r_sro", "volume_id": "vol_od", "kind": "occupation", "title": "SRO"},
        "r_org_sro": {"id": "r_org_sro", "volume_id": "vol_od", "kind": "occupation", "title": "Org SRO"},
        "r_org_zs": {"id": "r_org_zs", "volume_id": "vol_od", "kind": "membership", "title": "Org ZS"},
        "r_svj": {"id": "r_svj", "volume_id": "vol_od", "kind": "membership", "title": "SVJ"},
        "r_spolek": {"id": "r_spolek", "volume_id": "vol_od", "kind": "membership", "title": "Spolek"},
        "r_druz": {"id": "r_druz", "volume_id": "vol_od", "kind": "membership", "title": "Družstvo"},
        "r_skola": {"id": "r_skola", "volume_id": "vol_od", "kind": "occupation", "title": "Škola"},
        "r_osvc": {"id": "r_osvc", "volume_id": "vol_od", "kind": "occupation", "title": "OSVČ"},
        "r_volby": {"id": "r_volby", "volume_id": "vol_od", "kind": "membership", "title": "Volby"},
        "r_party_cz": {"id": "r_party_cz", "volume_id": "vol_od", "kind": "membership", "title": "Strana"},
        "r_priv_rec": {"id": "r_priv_rec", "volume_id": "vol_od", "kind": "membership", "title": "Soukromý záznam", "private": True},
        "r_priv_vol": {"id": "r_priv_vol", "volume_id": "vol_priv", "kind": "membership", "title": "Soukromý svazek"},
        "r_priv_extra": {"id": "r_priv_extra", "volume_id": "vol_extra_priv", "kind": "membership", "title": "Extra priv"},
        "r_priv_family": {"id": "r_priv_family", "volume_id": "vol_family", "kind": "membership", "title": "Family vol"},
        "r_odbory": {"id": "r_odbory", "volume_id": "vol_od", "kind": "membership", "title": "Odbory"},
        "r_odbory_dec": {"id": "r_odbory_dec", "volume_id": "vol_od", "kind": "membership", "title": "Odbory historické"},
        "r_long_sens": {"id": "r_long_sens", "volume_id": "vol_od", "kind": "membership", "title": "Long tail sens"},
    })
    write_json_atomic(root / "data" / "events" / "by-volume" / "od.json", {
        f"ev_{k}": {
            "id": f"ev_{k}",
            "kind": "occupation" if k in ("sro", "org_sro", "skola", "osvc") else "membership",
            "status": "accepted",
            "date": {"iso": "2010", "year": 2010, "precision": "year"},
            "participants": [{"person_id": "P_CZ_LIV" if k in ("odbory", "svj", "long_sens") else "P_CZ_DEC", "role": "principal"}],
            "evidence": [{"record_id": f"r_{k}", "confidence": "prob"}],
        }
        for k in (
            "sro", "org_sro", "org_zs", "svj", "spolek", "druz", "skola", "osvc", "volby",
            "party_cz", "priv_rec", "priv_vol", "priv_extra", "priv_family", "odbory", "odbory_dec", "long_sens",
        )
    })
    long_neutral = "Mgr. Jan Novák založil strojírenský závod v obci Lípa. " + ("Výroba a opravy strojů, zámečnictví, obrábění kovů. " * 4)
    long_tail_sens = "Regionální společnost se sídlem v obci Lípa. " + ("Obchodní činnost a správa majetku v kraji. " * 4) + "Provozuje soukromou nemocnici."
    refs_path = tmp_path / "cz_refs.json"
    refs_path.write_text(json.dumps({
        "r_sro": {"ico": "10000001", "official_name": "Lípa Strojírna s.r.o.", "kind": "Společnost s ručením omezeným", "seat_municipality": "Lípa", "municipality_code": "599901", "role": "jednatel", "summary": long_neutral},
        "r_org_sro": {"ico": "10000011", "official_name": "Stavba Lípa s.r.o. v likvidaci", "kind": "organizace", "seat_municipality": "Lípa", "role": "jednatel"},
        "r_org_zs": {"ico": "10000012", "official_name": "Klub přátel Lípy, z.s.", "kind": "organizace", "seat_municipality": "Lípa", "role": "člen"},
        "r_svj": {"ico": "10000002", "official_name": "Společenství vlastníků jednotek Lipová 10", "kind": "Společenství vlastníků jednotek", "seat_municipality": "Lípa", "role": "předsedkyně výboru"},
        "r_spolek": {"ico": "10000003", "official_name": "Hasičský spolek Lípa, z.s.", "kind": "Spolek", "seat_municipality": "Lípa", "role": "člen"},
        "r_druz": {"ico": "10000004", "official_name": "Bytové družstvo Lipová v likvidaci", "kind": "organizace", "seat_municipality": "Lípa", "role": "místopředseda"},
        "r_skola": {"ico": "10000005", "official_name": "Mateřská škola Lípa", "kind": "Příspěvková organizace", "seat_municipality": "Lípa", "role": "ředitel"},
        "r_osvc": {"ico": "10000006", "official_name": None, "kind": "Fyzická osoba podnikající dle živnostenského zákona", "seat_municipality": "Lípa", "role": "živnostník"},
        "r_volby": {"ico": None, "official_name": None, "kind": "Komunální volby 2018", "seat_municipality": "Lípa", "role": "kandidát"},
        "r_party_cz": {"ico": "10000013", "official_name": "Místní hnutí", "kind": "Politická strana, politické hnutí", "seat_municipality": "Lípa", "role": "člen"},
        "r_priv_rec": {"ico": "10000007", "official_name": "Soukromý spolek", "kind": "Spolek", "seat_municipality": "Lípa", "role": "člen"},
        "r_priv_vol": {"ico": "10000008", "official_name": "Soukromá firma s.r.o.", "kind": "Společnost s ručením omezeným", "seat_municipality": "Lípa", "role": "jednatel"},
        "r_priv_extra": {"ico": "10000014", "official_name": "Extra priv s.r.o.", "kind": "Společnost s ručením omezeným", "seat_municipality": "Lípa", "role": "jednatel"},
        "r_priv_family": {"ico": "10000015", "official_name": "Rodinný spolek", "kind": "Spolek", "seat_municipality": "Lípa", "role": "člen"},
        "r_odbory": {"ico": "10000009", "official_name": "Základní organizace Lípa", "kind": "Odborová organizace", "seat_municipality": "Lípa", "role": "předsedkyně"},
        "r_odbory_dec": {"ico": "10000016", "official_name": "Základní organizace Sever", "kind": "Odborová organizace", "seat_municipality": "Lípa", "role": "předseda"},
        "r_long_sens": {"ico": "10000017", "official_name": "Regionální správa Lípa s.r.o.", "kind": "Společnost s ručením omezeným", "seat_municipality": "Lípa", "role": "jednatelka", "summary": long_tail_sens},
    }, ensure_ascii=False), encoding="utf-8")

    res = link_open_data_organizations(str(root), str(refs_path), apply=True)
    # Dotted Czech suffixes under 'organizace' classify cleanly; political party, trade unions & health orgs are tagged & linked
    assert res["counts_by_kind"] == {"association": 4, "company": 3, "cooperative": 1, "owners_association": 1, "political_party": 1, "school": 1}
    assert res["skipped"]["sole_trader"] == 1
    assert res["skipped"]["election_or_candidacy"] == 1
    assert res["skipped"]["private_record"] == 4
    assert res["skipped"].get("sensitive_living", 0) == 0
    orgs = json.loads((root / "data" / "organizations.json").read_text("utf-8"))
    assert len(orgs) == 11
    party_org = next(o for o in orgs.values() if o["name"] == "Místní hnutí")
    assert party_org["kind"] == "political_party"
    assert party_org.get("sensitive_category") == "party"
    assert all(o["seat_place_id"] == "pl_lipa" for o in orgs.values())
    sro_org = next(o for o in orgs.values() if o["name"] == "Lípa Strojírna s.r.o.")
    assert sro_org["summary"] == "Mgr. Jan Novák založil strojírenský závod v obci Lípa"
    dec_union = next(o for o in orgs.values() if o["name"] == "Základní organizace Sever")
    assert dec_union["summary"] == "Odborová organizace"
    long_org = next(o for o in orgs.values() if "Regionální správa" in o["name"])
    assert long_org.get("sensitive_category") == "health"


def test_org_link_political_party_donors_and_identifierless_matching(tmp_path: Path):
    """Political party donors patch 'other' in Pass 1 or create 'other' in Pass 2; identifier-less parties link cleanly."""
    root = tmp_path / "party_ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events" / "by-volume").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(root / "project.json", {
        "schema_version": 1, "id": "partydemo", "locale": "cs", "name": "Party Demo",
        "root_person_id": "P_LIV", "adapters": ["cz"],
    })
    write_json_atomic(root / "data" / "places.json", {"pl_lipa": {"id": "pl_lipa", "name": "Lípa"}})
    write_json_atomic(root / "data" / "addresses.json", {})
    write_json_atomic(root / "data" / "volumes.json", {
        "vol_udh": {"id": "vol_udh", "title": "ÚDHPSH", "portal": "udh.gov.cz", "kind": "database"},
    })
    write_json_atomic(root / "data" / "persons" / "0.json", {
        "P_LIV": {"id": "P_LIV", "given_name": "Petra", "surname": "Nováková", "full_name": "Petra Nováková", "sex": "F", "living_override": True},
    })
    write_json_atomic(root / "data" / "records" / "vol_udh.json", {
        "r_donor_p1": {"id": "r_donor_p1", "volume_id": "vol_udh", "kind": "other", "title": "Donor Pass 1"},
        "r_donor_noid": {"id": "r_donor_noid", "volume_id": "vol_udh", "kind": "other", "title": "Donor No ICO"},
        "r_donor_p2": {"id": "r_donor_p2", "volume_id": "vol_udh", "kind": "birth", "title": "Donor Pass 2"},
        "r_member_p2": {"id": "r_member_p2", "volume_id": "vol_udh", "kind": "birth", "title": "Member Pass 2"},
        "r_org_party": {"id": "r_org_party", "volume_id": "vol_udh", "kind": "membership", "title": "Organizace party"},
    })
    write_json_atomic(root / "data" / "events" / "by-volume" / "vol_udh.json", {
        "ev_donor_p1": {
            "id": "ev_donor_p1", "kind": "other", "status": "accepted",
            "date": {"iso": "2021-01-01", "year": 2021, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_donor_p1", "confidence": "prob"}],
        },
        "ev_donor_noid": {
            "id": "ev_donor_noid", "kind": "other", "status": "accepted",
            "date": {"iso": "2022-01-01", "year": 2022, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_donor_noid", "confidence": "prob"}],
        },
        "ev_birth_p2_d": {
            "id": "ev_birth_p2_d", "kind": "birth", "status": "accepted",
            "date": {"iso": "1985-04-10", "year": 1985, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_donor_p2", "confidence": "prob"}],
        },
        "ev_birth_p2_m": {
            "id": "ev_birth_p2_m", "kind": "birth", "status": "accepted",
            "date": {"iso": "1985-04-10", "year": 1985, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_member_p2", "confidence": "prob"}],
        },
        "ev_org_party": {
            "id": "ev_org_party", "kind": "membership", "status": "accepted",
            "date": {"iso": "2020-01-01", "year": 2020, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_org_party", "confidence": "prob"}],
        },
    })
    refs_path = root / "refs.json"
    refs_path.write_text(json.dumps({
        "r_donor_p1": {"ico": "12345680", "official_name": "Občanské hnutí Lípa", "kind": "political_party", "role": "dárce", "from": "2021-01-01"},
        "r_donor_noid": {"ico": None, "official_name": "Hnutí bez IČO Lípa", "kind": "political_party", "role": "dárce", "from": "2022-01-01"},
        "r_donor_p2": {"ico": "12345682", "official_name": "Strana Dárců Lípa", "kind": "political_party", "role": "dárce", "from": "2023-01-01"},
        "r_member_p2": {"ico": "12345683", "official_name": "Strana Členů Lípa", "kind": "political_party", "role": "člen", "from": "2023-01-01"},
        "r_org_party": {"ico": "12345684", "official_name": "Politická strana Sever", "kind": "organizace", "role": "člen", "from": "2020-01-01"},
    }, ensure_ascii=False), encoding="utf-8")

    res = link_open_data_organizations(str(root), str(refs_path), apply=True)
    assert res["skipped"].get("missing_official_id", 0) == 0
    assert res["organizations_created"] == 5
    assert res["events_updated"] == 3
    assert res["events_created"] == 2
    assert all(c["url"] == "" for c in res["created"])
    orgs = json.loads((root / "data" / "organizations.json").read_text("utf-8"))
    assert all(o["kind"] == "political_party" and o.get("sensitive_category") == "party" for o in orgs.values())
    evs = json.loads((root / "data" / "events" / "by-volume" / "vol_udh.json").read_text("utf-8"))
    assert evs["ev_donor_p1"]["kind"] == "other" and evs["ev_donor_p1"]["organization_role"] == "dárce"
    assert evs["ev_donor_noid"]["kind"] == "other" and evs["ev_donor_noid"]["organization_id"] in orgs
    assert evs["ev_orglink_r_donor_p2"]["kind"] == "other" and evs["ev_orglink_r_donor_p2"]["organization_role"] == "dárce"
    assert evs["ev_orglink_r_member_p2"]["kind"] == "membership" and evs["ev_orglink_r_member_p2"]["organization_role"] == "člen"


def test_org_link_backfills_event_year_end_from_ref_and_blocks_psychosocial_health(tmp_path: Path):
    """Pass 1 stores year_end from structured ref['to'] (including on already-linked events) and widens health screening."""
    root = tmp_path / "end_ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events" / "by-volume").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(root / "project.json", {
        "schema_version": 1, "id": "czdemo2", "locale": "cs", "name": "CZ Demo 2",
        "root_person_id": "P_LIV", "adapters": ["cz"],
    })
    write_json_atomic(root / "data" / "places.json", {"pl_lipa": {"id": "pl_lipa", "name": "Lípa"}})
    write_json_atomic(root / "data" / "addresses.json", {})
    write_json_atomic(root / "data" / "volumes.json", {
        "vol_od": {"id": "vol_od", "archive": "OD", "portal": "od", "title": "OD", "kind": "database"},
    })
    write_json_atomic(root / "data" / "documents.json", {})
    write_json_atomic(root / "data" / "persons" / "0.json", {
        "P_LIV": {"id": "P_LIV", "slug": "jan-novy", "given_name": "Jan", "surname": "Nový", "full_name": "Jan Nový", "sex": "M", "living_override": True},
    })
    write_json_atomic(root / "data" / "records" / "od.json", {
        "r_ended": {"id": "r_ended", "volume_id": "vol_od", "kind": "membership", "title": "Jan Nový, člen, 1996–2021"},
        "r_open": {"id": "r_open", "volume_id": "vol_od", "kind": "membership", "title": "Jan Nový, člen, od roku 2013"},
        "r_psycho": {"id": "r_psycho", "volume_id": "vol_od", "kind": "membership", "title": "Psychosociální péče"},
        "r_syndrome": {"id": "r_syndrome", "volume_id": "vol_od", "kind": "membership", "title": "Pacientský spolek"},
    })
    write_json_atomic(root / "data" / "events" / "by-volume" / "od.json", {
        "ev_ended": {
            "id": "ev_ended", "kind": "membership", "status": "accepted",
            "date": {"iso": "1996-05-01", "year": 1996, "month": 5, "day": 1, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_ended", "confidence": "prob"}],
        },
        "ev_open": {
            "id": "ev_open", "kind": "membership", "status": "accepted",
            "date": {"iso": "2013-04-10", "year": 2013, "month": 4, "day": 10, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_open", "confidence": "prob"}],
        },
        "ev_psycho": {
            "id": "ev_psycho", "kind": "membership", "status": "accepted",
            "date": {"iso": "2018-01-01", "year": 2018, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_psycho", "confidence": "prob"}],
        },
        "ev_syndrome": {
            "id": "ev_syndrome", "kind": "membership", "status": "accepted",
            "date": {"iso": "2019-01-01", "year": 2019, "precision": "exact"},
            "participants": [{"person_id": "P_LIV", "role": "principal"}],
            "evidence": [{"record_id": "r_syndrome", "confidence": "prob"}],
        },
    })
    refs_path = tmp_path / "refs_end.json"
    refs_path.write_text(json.dumps({
        "r_ended": {"ico": "20000001", "official_name": "Stavba Lípa a.s.", "kind": "Akciová společnost", "seat_municipality": "Lípa", "role": "člen představenstva", "from": "1996-05-01", "to": "2021-08-12"},
        "r_open": {"ico": "20000002", "official_name": "Most Lípa s.r.o.", "kind": "Společnost s ručením omezeným", "seat_municipality": "Lípa", "role": "jednatel", "from": "2013-04-10", "to": None},
        "r_psycho": {"ico": "20000003", "official_name": "Spolek pro rozvoj psychosociální péče", "kind": "Spolek", "seat_municipality": "Lípa", "role": "předseda"},
        "r_syndrome": {"ico": "20000004", "official_name": "Asociace pacientů se vzácným syndromem, z.s.", "kind": "Spolek", "seat_municipality": "Lípa", "role": "člen výboru"},
    }, ensure_ascii=False), encoding="utf-8")

    # First run links all 4 orgs (tagging both health orgs with sensitive_category='health') and stores year_end=2021 on ev_ended
    res = link_open_data_organizations(str(root), str(refs_path), apply=True)
    assert res["organizations_created"] == 4
    assert res["skipped"].get("sensitive_living", 0) == 0
    orgs = json.loads((root / "data" / "organizations.json").read_text("utf-8"))
    health_orgs = [o for o in orgs.values() if o.get("sensitive_category") == "health"]
    assert len(health_orgs) == 2
    evs = json.loads((root / "data" / "events" / "by-volume" / "od.json").read_text("utf-8"))
    assert evs["ev_ended"]["date"]["year_end"] == 2021
    assert "year_end" not in evs["ev_open"]["date"]

    # Simulate an already-linked event missing year_end: re-running backfills year_end cleanly
    del evs["ev_ended"]["date"]["year_end"]
    write_json_atomic(root / "data" / "events" / "by-volume" / "od.json", evs)
    res2 = link_open_data_organizations(str(root), str(refs_path), apply=True)
    assert res2["events_updated"] == 1
    evs2 = json.loads((root / "data" / "events" / "by-volume" / "od.json").read_text("utf-8"))
    assert evs2["ev_ended"]["date"]["year_end"] == 2021



