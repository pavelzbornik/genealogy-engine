"""Tests for Phase 4 shared open-data search, privacy/age validator, FR COG, Léonore, and INSEE Parquet."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.common.open_data_validator import (
    BulkImportBlockedError,
    can_merge_undated_candidate,
    check_bulk_threshold,
    compute_default_living,
    is_filler_birth_date,
    validate_open_data_entry,
    validate_open_data_person,
)
from engine.adapters.cz.open_data import (
    _clean_date_iso as cz_clean_date_iso,
    _clean_municipality as cz_clean_municipality,
    search_cz_open_data,
    surname_stem_cz,
)
from engine.adapters.fr.cog import FrCogProvider
from engine.adapters.fr import insee as fr_insee
from engine.adapters.fr import leonore as fr_leonore
from engine.adapters.fr.open_data import (
    _iso_from_any as fr_iso_from_any,
    search_fr_open_data,
)
from engine.core.batch import check_manifest, run_manifest
from engine.core.open_data import open_data_search, open_data_status
from engine.core.place_index import get_place_index_provider
from engine.core.storage import write_json_atomic


def _make_workspace(tmp_path: Path, *, country: str = "CZ", locale: str = "cs") -> Path:
    root = tmp_path / f"ws_{country.lower()}"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events" / "by-volume").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    write_json_atomic(root / "project.json", {
        "schema_version": 1,
        "id": f"demo_{country.lower()}",
        "locale": locale,
        "name": f"Demo {country}",
        "root_person_id": "I1",
        "adapters": [country.lower()],
        "lineages": [
            {"id": "lin_1", "name": "Kovář" if country == "CZ" else "Marchand", "forms": ["Kovář", "Kovářová"] if country == "CZ" else ["Marchand"]},
        ],
    })
    write_json_atomic(root / "data" / "places.json", {
        "pl_lindenfeld": {"id": "pl_lindenfeld", "name": "Lípa", "lat": 49.30, "lon": 14.15, "country": "CZ"},
        "pl_valbourg": {"id": "pl_valbourg", "name": "Valbourg", "lat": 45.20, "lon": 5.70, "country": "FR"},
    })
    write_json_atomic(root / "data" / "addresses.json", {})
    write_json_atomic(root / "data" / "volumes.json", {})
    write_json_atomic(root / "data" / "documents.json", {})
    write_json_atomic(root / "data" / "persons" / "0.json", {
        "I1": {
            "id": "I1",
            "slug": "jan-kovar-1960" if country == "CZ" else "jean-marchand-1910",
            "given_name": "Jan" if country == "CZ" else "Jean",
            "surname": "Kovář" if country == "CZ" else "Marchand",
            "full_name": "Jan Kovář" if country == "CZ" else "Jean Marchand",
            "sex": "M",
        },
        "Iod_cz_existing01" if country == "CZ" else "od_existing01": {
            "id": "Iod_cz_existing01" if country == "CZ" else "od_existing01",
            "slug": "petr-kovar-1975" if country == "CZ" else "paul-marchand-1920",
            "given_name": "Petr" if country == "CZ" else "Paul",
            "surname": "Kovář" if country == "CZ" else "Marchand",
            "full_name": "Petr Kovář" if country == "CZ" else "Paul Marchand",
            "sex": "M",
        },
    })
    write_json_atomic(root / "data" / "events" / "by-volume" / "base.json", {
        "ev_ex_b": {
            "id": "ev_ex_b",
            "kind": "birth",
            "status": "accepted",
            "date": {"iso": "1975-06-15", "year": 1975, "month": 6, "day": 15, "precision": "exact"}
            if country == "CZ"
            else {"iso": "1920-03-10", "year": 1920, "month": 3, "day": 10, "precision": "exact"},
            "place_id": "pl_lindenfeld" if country == "CZ" else "pl_valbourg",
            "participants": [{"person_id": "Iod_cz_existing01" if country == "CZ" else "od_existing01", "role": "principal"}],
            "evidence": [],
        },
    })
    return root


def test_validator_enforces_allowlist_privacy_opt_outs_age_and_bulk_guard():
    # 1. Forbidden fields (party, money, street address, relationships) rejected
    ok, errs, _ = validate_open_data_entry({
        "dataset": "volby",
        "source_id": "s1",
        "title": "Test",
        "pstrana": "Example Party",
        "castka": 5000,
        "ulice": "Main Street 12",
    })
    assert not ok
    codes = {e.code for e in errs}
    assert "forbidden_field" in codes

    # 2. Confidence capped at 'prob' (never 'doc')
    ok_doc, errs_doc, _ = validate_open_data_entry({
        "dataset": "justice",
        "source_id": "s2",
        "title": "Test",
        "confidence": "doc",
    })
    assert not ok_doc
    assert any(e.code == "confidence_exceeds_prob" for e in errs_doc)

    # 3. INSEE opposition & Sirene non-diffusible opt-outs rejected
    ok_opp, errs_opp, _ = validate_open_data_entry({
        "dataset": "insee_deces",
        "source_id": "s3",
        "insee_opposition": True,
    })
    assert not ok_opp and any(e.code == "insee_opposition_excluded" for e in errs_opp)

    ok_sir, errs_sir, _ = validate_open_data_entry({
        "dataset": "sirene",
        "source_id": "s4",
        "statut_diffusion": "P",
    })
    assert not ok_sir and any(e.code == "sirene_non_diffusible" for e in errs_sir)

    # 4. Birth on/after record date rejected (e.g. born 2023-07-31 vs record 2023-06-01)
    ok_after, errs_after, _ = validate_open_data_entry(
        {"dataset": "justice", "source_id": "s5", "record_date": "2023-06-01", "role": "jednatel"},
        birth_date="2023-07-31",
        birth_year=2023,
    )
    assert not ok_after and any(e.code == "birth_on_or_after_record" for e in errs_after)

    # 5. Age < 18 at adult-role record date rejected; age 18 allowed
    ok_minor, errs_minor, _ = validate_open_data_entry(
        {"dataset": "volby", "source_id": "s6", "record_date": "2022-09-23", "role": "kandidát"},
        birth_date="2004-09-24",
        birth_year=2004,
    )
    assert not ok_minor and any(e.code == "under_18_adult_role" for e in errs_minor)

    ok_adult, errs_adult, _ = validate_open_data_entry(
        {"dataset": "volby", "source_id": "s7", "record_date": "2022-09-23", "role": "kandidát"},
        birth_date="2004-09-23",
        birth_year=2004,
    )
    assert ok_adult and not errs_adult

    # 6. Undated same-municipality merge < 18 guard
    allowed, reason = can_merge_undated_candidate(
        "2008-05-01", 2008, [{"dataset": "res", "source_id": "u1", "date_from": "2022-01-10", "is_sole_trader": True}],
    )
    assert not allowed and reason == "under_18_adult_role"

    # 7. Exact YYYY-01-01 birth date emits filler warning (does not reject valid adult)
    assert is_filler_birth_date("1980-01-01") is True
    assert is_filler_birth_date("1980-01-02") is False
    vres = validate_open_data_person({
        "person_key": "k1",
        "given_name": "Karel",
        "surname": "Nový",
        "birth_date": "1980-01-01",
        "birth_year": 1980,
        "sources": [{"dataset": "justice", "source_id": "s8", "record_date": "2020-05-01", "role": "jednatel"}],
    })
    assert vres.ok
    assert any(w.code == "possible_filler_birth_date" for w in vres.warnings)

    # 8. Sensitive living organisation (health/religion/union) is tagged rather than blocked; deceased also allowed
    ent_sliv = {"dataset": "justice", "source_id": "s9", "organization_name": "Nemocnice Lípa a.s.", "organization_kind": "company"}
    ok_sliv, errs_sliv, _ = validate_open_data_entry(ent_sliv, is_living=True)
    assert ok_sliv and not errs_sliv
    assert ent_sliv.get("sensitive_category") == "health"
    ok_sdec, _, _ = validate_open_data_entry(
        {"dataset": "justice", "source_id": "s9", "organization_name": "Nemocnice Lípa a.s.", "organization_kind": "company"},
        is_living=False,
    )
    assert ok_sdec

    # 9. Living defaults & bulk threshold guard
    assert compute_default_living({"birth_year": 1985}, current_year=2026) is True
    assert compute_default_living({"birth_year": 1910}, current_year=2026) is False
    assert compute_default_living({"birth_year": 1985, "death_year": 2020}, current_year=2026) is False
    with pytest.raises(BulkImportBlockedError):
        check_bulk_threshold(26, confirm_bulk=False, threshold=25)
    check_bulk_threshold(26, confirm_bulk=True, threshold=25)
    check_bulk_threshold(25, confirm_bulk=False, threshold=25)


def test_fr_cog_provider_builds_and_resolves_current_and_historical_codes(tmp_path: Path):
    cog_dir = tmp_path / "cog"
    cog_dir.mkdir()
    (cog_dir / "v_commune_2026.csv").write_text(
        '"TYPECOM","COM","REG","DEP","CTCD","ARR","TNCC","NCC","NCCENR","LIBELLE","CAN","COMPARENT"\n'
        '"COM","38500","84","38","38D","381","0","VALBOURG","Valbourg","Valbourg","3801",""\n'
        '"COMD","38501","84","38","38D","381","0","ANCIEN BOURG","Ancien-Bourg","Ancien-Bourg","3801","38500"\n',
        encoding="utf-8",
    )
    (cog_dir / "v_commune_depuis_1943.csv").write_text(
        '"TYPECOM","COM","TNCC","NCC","NCCENR","LIBELLE","DATE_DEBUT","DATE_FIN"\n'
        '"COM","38999","0","VIEUX VILLAGE","Vieux-Village","Vieux-Village","1943-01-01","1972-12-31"\n',
        encoding="utf-8",
    )
    (cog_dir / "v_mvt_commune_2026.csv").write_text(
        '"MOD","DATE_EFF","TYPECOM_AV","COM_AV","TNCC_AV","NCC_AV","NCCENR_AV","LIBELLE_AV","TYPECOM_AP","COM_AP","TNCC_AP","NCC_AP","NCCENR_AP","LIBELLE_AP"\n'
        '"32","1973-01-01","COM","38999","0","VIEUX VILLAGE","Vieux-Village","Vieux-Village","COM","38500","0","VALBOURG","Valbourg","Valbourg"\n',
        encoding="utf-8",
    )
    (cog_dir / "communes_gps.json").write_text(json.dumps([
        {"code": "38500", "nom": "Valbourg", "centre": {"type": "Point", "coordinates": [5.7012, 45.2034]}, "codeDepartement": "38"},
    ]), encoding="utf-8")

    prov = get_place_index_provider("FR")
    assert isinstance(prov, FrCogProvider)
    idx_path = str(tmp_path / "fr_cog.sqlite")
    meta = prov.build(index_path=idx_path, source=str(cog_dir))
    assert meta.country == "FR"
    assert meta.municipality_count == 1
    assert prov.status(idx_path)["built"] is True

    # Current commune code
    c1 = prov.lookup_by_code("38500", index_path=idx_path)
    assert len(c1) == 1 and c1[0].name == "Valbourg" and c1[0].district == "Isère"
    assert abs(c1[0].lat - 45.2034) < 1e-4

    # Historical 1943 commune code resolves via v_mvt_commune to current Valbourg + inherits coords
    c_hist = prov.lookup_by_code("38999", index_path=idx_path)
    assert len(c_hist) == 1
    assert c_hist[0].name == "Vieux-Village"
    assert c_hist[0].municipality_code == "38500"
    assert c_hist[0].municipality_name == "Valbourg"
    assert abs(c_hist[0].lat - 45.2034) < 1e-4

    # Name lookup is accent-insensitive
    c_nm = prov.lookup_by_name("ancien-bourg", index_path=idx_path)
    assert len(c_nm) == 1 and c_nm[0].municipality_code == "38500"


def test_fr_leonore_and_insee_opposition_loader(tmp_path: Path):
    leo = tmp_path / "base_leonore.csv"
    leo.write_text(
        "id_legionnaire,nom,autre_nom,prenoms,sexe,date_naissance,lieu_naissance,id_wikidata,cote,dossier,url_leonore\n"
        '101,MARCHAND,,Henri Louis,homme,1872-04-15,"Isère, Valbourg",,LH/1000/1,101,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/101\n'
        '102,DUPONT,MARCHAND,Claire,femme,1880-01-01,"Rhône, Lyon",,LH/1000/2,102,\n',
        encoding="utf-8",
    )
    hits = fr_leonore.search_csv(leo, ["Marchand"])
    assert len(hits) == 2
    assert hits[0]["birth_date"] == "1872-04-15" and hits[0]["sex"] == "M"
    assert hits[1]["url"] == "https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/102"

    opp = tmp_path / "fichier-opposition-deces-261209.csv"
    opp.write_text(
        "\ufeffDate de décès;Code du lieu de décès;Numéro d'acte de décès\n"
        "20160121;38500;170\n",
        encoding="utf-8",
    )
    opposed = fr_insee.load_opposition_set(opp)
    assert ("20160121", "38500", "170") in opposed


def test_open_data_search_cz_dedup_clustering_shared_orgs_and_bulk_guard(tmp_path: Path):
    ws = _make_workspace(tmp_path, country="CZ", locale="cs")
    od_dir = tmp_path / "cz_od"
    od_dir.mkdir()
    # Fixture with:
    # 1. Existing Petr Kovář (1975-06-15) -> must match Iod_cz_existing01 (0 duplicate!)
    # 2. New Eva Kovářová (1980-01-01) -> valid adult, triggers 01-01 filler warning, shares org 12345678 with Petr
    # 3. New Marek Kovář (2010-05-01) + undated RES sole trader in Lípa (2022) -> undated merge BLOCKED (<18)
    # 4. Bad row with birth after record date -> REJECTED
    # 5. Sensitive living org -> neutralized & marked private
    (od_dir / "justice.jsonl").write_text("\n".join([
        json.dumps({
            "source_id": "j_petr", "given_name": "Petr", "surname": "Kovář",
            "birth_date": "1975-06-15", "municipality": "Lípa",
            "role": "jednatel", "organization_name": "Stavba Lípa s.r.o.",
            "organization_kind": "Společnost s ručením omezeným", "ico": "12345678",
            "date_from": "2010-05-01", "date_to": "2020-06-30",
        }),
        json.dumps({
            "source_id": "j_eva", "given_name": "Eva", "surname": "Kovářová",
            "birth_date": "1980-01-01", "municipality": "Lípa",
            "role": "členka dozorčí rady", "organization_name": "Stavba Lípa s.r.o.",
            "organization_kind": "Společnost s ručením omezeným", "ico": "12345678",
            "date_from": "2015-03-01",
        }),
        json.dumps({
            "source_id": "j_bad_dob", "given_name": "Tomáš", "surname": "Kovář",
            "birth_date": "2023-07-31", "municipality": "Lípa",
            "role": "jednatel", "organization_name": "Alfa Lípa s.r.o.",
            "organization_kind": "Společnost s ručením omezeným", "ico": "22345678",
            "record_date": "2023-06-01", "date_from": "2023-06-01",
        }),
        json.dumps({
            "source_id": "j_marek", "given_name": "Marek", "surname": "Kovář",
            "birth_date": "2010-05-01", "municipality": "Lípa",
            "role": "společník", "organization_name": "Beta Lípa s.r.o.",
            "organization_kind": "Společnost s ručením omezeným", "ico": "32345678",
            "date_from": "2022-01-01",
        }),
        json.dumps({
            "source_id": "j_sens", "given_name": "Lucie", "surname": "Kovářová",
            "birth_date": "1982-04-10", "municipality": "Lípa",
            "role": "předsedkyně", "organization_name": "Nemocnice Lípa z.s.",
            "organization_kind": "Spolek", "ico": "42345678",
            "date_from": "2020-01-01",
        }),
    ]), encoding="utf-8")
    (od_dir / "res.jsonl").write_text("\n".join([
        json.dumps({
            "source_id": "res_marek_undated", "given_name": "Marek", "surname": "Kovář",
            "municipality": "Lípa", "role": "živnostník", "ico": "52345678",
            "is_sole_trader": True, "date_from": "2022-04-01",
        }),
    ]), encoding="utf-8")

    st = open_data_status("cz", data_dir=str(od_dir))
    assert st["datasets"]["justice"]["available"] is True
    assert st["datasets"]["res"]["available"] is True

    # Dry-run search (zero workspace writes!)
    rep = open_data_search(str(ws), country="cz", data_dir=str(od_dir))
    assert rep["dry_run"] is True
    assert rep["matched_existing_count"] == 1
    assert rep["matched_existing"][0]["existing_person_id"] == "Iod_cz_existing01"
    # Eva (valid), Lucie (neutralized private), and Marek undated sole trader (kept separate from 2010 Marek!)
    assert rep["new_candidates_count"] == 3
    assert any(w["code"] == "possible_filler_birth_date" for w in rep["warnings"])
    # Birth after record date (Tomáš) & under-18 Marek rejected
    assert rep["rejected_count"] == 2
    assert any(m["reason"] == "under_18_adult_role" for m in rep["blocked_undated_merges"])
    # Shared organisation hint surfaced for Stavba Lípa s.r.o. (Petr + Eva)
    assert len(rep["shared_organization_hints"]) == 1
    assert rep["shared_organization_hints"][0]["org_key"] == "12345678"
    assert rep["shared_organization_hints"][0]["people_count"] == 2
    # Sensitive living health entry is tagged (not neutralized at import; governed by living_policy.sensitive_organizations)
    lucie = next(c for c in rep["new_candidates"] if c["given_name"] == "Lucie")
    assert lucie["sources"][0]["private"] is False
    assert lucie["sources"][0].get("sensitive_category") == "health"
    assert "Nemocnice" in lucie["sources"][0]["title"]
    assert "&jenPlatne=VSECHNY" in lucie["sources"][0]["url"]
    # Plain title has no dataset codes
    eva = next(c for c in rep["new_candidates"] if c["given_name"] == "Eva")
    assert "justice" not in eva["sources"][0]["title"].lower()
    assert "&jenPlatne=VSECHNY" in eva["sources"][0]["url"]

    # Bulk threshold guard blocks when new_candidates > threshold without --confirm-bulk
    out_dir = tmp_path / "out_batch"
    with pytest.raises(BulkImportBlockedError, match="threshold"):
        open_data_search(str(ws), country="cz", data_dir=str(od_dir), bulk_threshold=2, confirm_bulk=False, out_dir=str(out_dir))
    assert not out_dir.exists()

    # With confirm_bulk=True, emits report.json, batch.json, and org_refs.json with 0 duplicates of existing persons
    rep_out = open_data_search(str(ws), country="cz", data_dir=str(od_dir), bulk_threshold=2, confirm_bulk=True, out_dir=str(out_dir))
    assert (out_dir / "report.json").is_file()
    assert (out_dir / "batch.json").is_file()
    assert (out_dir / "org_refs.json").is_file()
    assert rep_out["emitted_files"]["batch_steps"] >= 3
    batch_doc = json.loads((out_dir / "batch.json").read_text("utf-8"))
    # C1: emitted batch.json must pass check_manifest AND dry-run rehearsal via engine.core.batch
    check_manifest(str(ws), batch_doc)
    rehearsal = run_manifest(str(ws), batch_doc, dry_run=True)
    assert rehearsal["ok"] is True
    org_refs = json.loads((out_dir / "org_refs.json").read_text("utf-8"))
    assert any(r["ico"] == "12345678" for r in org_refs.values())
    assert any(r.get("ico") == "42345678" for r in org_refs.values())


def test_open_data_cli_status_and_search_dry_run(tmp_path: Path):
    ws = _make_workspace(tmp_path, country="FR", locale="fr")
    od_dir = tmp_path / "fr_od"
    (od_dir / "leonore").mkdir(parents=True)
    (od_dir / "leonore" / "base_leonore.csv").write_text(
        "id_legionnaire,nom,autre_nom,prenoms,sexe,date_naissance,lieu_naissance,id_wikidata,cote,dossier,url_leonore\n"
        '55,MARCHAND,,Paul,homme,1920-03-10,"Isère, Valbourg",,LH/1/1,55,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/55\n'
        '56,MARCHAND,,Louis,homme,1885-07-14,"Isère, Valbourg",,LH/1/2,56,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/56\n',
        encoding="utf-8",
    )
    proc_st = subprocess.run(
        [sys.executable, "-m", "engine", "--root", str(ws), "open-data", "status", "--country", "fr", "--data-dir", str(od_dir)],
        cwd=str(ROOT), capture_output=True, text=True, check=True,
    )
    st = json.loads(proc_st.stdout)
    assert st["country"] == "FR" and st["datasets"]["leonore"]["available"] is True

    proc_s = subprocess.run(
        [sys.executable, "-m", "engine", "--root", str(ws), "open-data", "search", "--country", "fr", "--data-dir", str(od_dir), "--json"],
        cwd=str(ROOT), capture_output=True, text=True, check=True,
    )
    rep = json.loads(proc_s.stdout)
    assert rep["dry_run"] is True
    assert rep["matched_existing_count"] == 1
    assert rep["matched_existing"][0]["existing_person_id"] == "od_existing01"
    assert rep["new_candidates_count"] == 1
    assert rep["new_candidates"][0]["given_name"] == "Louis"
    assert rep["new_candidates"][0]["is_living"] is False
    assert "sirene" not in rep["datasets_searched"]
    assert "rne_elus" not in rep["datasets_searched"]


def test_open_data_fr_elus_opt_in_and_existing_source_id_dedup(tmp_path: Path):
    """RNE Élus stays off by default, omits political fields when opted in, and matches existing records by SIREN/URL."""
    ws = _make_workspace(tmp_path, country="FR", locale="fr")
    write_json_atomic(ws / "data" / "records" / "od_sir.json", {
        "rec_ex_siren": {
            "id": "rec_ex_siren",
            "volume_id": "insee_sirene",
            "kind": "occupation",
            "title": "Paul Marchand, entrepreneur individuel",
            "url": "https://annuaire-entreprises.data.gouv.fr/entreprise/400000001",
        },
    })
    write_json_atomic(ws / "data" / "events" / "by-volume" / "od_sir.json", {
        "ev_ex_siren": {
            "id": "ev_ex_siren",
            "kind": "occupation",
            "status": "accepted",
            "date": {"iso": "2018", "year": 2018, "precision": "year"},
            "participants": [{"person_id": "od_existing01", "role": "principal"}],
            "evidence": [{"record_id": "rec_ex_siren", "confidence": "prob"}],
        },
    })

    od_dir = tmp_path / "fr_od_elus"
    (od_dir / "rne_elus").mkdir(parents=True)
    (od_dir / "rne_elus" / "elus-maires-mai.csv").write_text(
        "Code du département;Libellé du département;Code de la collectivité à statut particulier;"
        "Libellé de la collectivité à statut particulier;Code de la commune;Libellé de la commune;"
        "Nom de l'élu;Prénom de l'élu;Code sexe;Date de naissance;Code de la catégorie socio-professionnelle;"
        "Libellé de la catégorie socio-professionnelle;Date de début du mandat;Date de début de la fonction\n"
        "38;Isère;;;38500;Valbourg;MARCHAND;Claire;F;1975-04-12;38;Ingénieur;2020-05-18;2020-05-25\n",
        encoding="utf-8",
    )
    (od_dir / "rne_elus" / "elus-conseillers-communautaires-epci.csv").write_text(
        "Code du département;Libellé du département;N° SIREN;Libellé de l'EPCI;"
        "Code de la commune;Libellé de la commune;Nom de l'élu;Prénom de l'élu;"
        "Code sexe;Date de naissance;Date de début du mandat;Libellé de la fonction\n"
        "38;Isère;400000001;Valbourg Métropole;38500;Valbourg;MARCHAND;Paul;M;;2020-05-18;Conseiller communautaire\n",
        encoding="utf-8",
    )

    # Off by default
    rep_off = open_data_search(str(ws), country="fr", data_dir=str(od_dir))
    assert "rne_elus" not in rep_off["datasets_searched"]
    assert rep_off["raw_entries_count"] == 0

    # Opt-in includes elus: Paul matches od_existing01 by SIREN (official_number_and_name, 0 duplicate!), Claire is new & living
    rep_on = open_data_search(str(ws), country="fr", data_dir=str(od_dir), include_elus=True)
    assert "rne_elus" in rep_on["datasets_searched"]
    assert rep_on["matched_existing_count"] == 1
    assert rep_on["matched_existing"][0]["match_basis"] == "official_number_and_name"
    assert rep_on["new_candidates_count"] == 1
    claire = rep_on["new_candidates"][0]
    assert claire["given_name"] == "Claire" and claire["is_living"] is True
    assert "party" not in claire["sources"][0] and "nuance" not in claire["sources"][0]

    # M5: emitting batch + org_refs includes non-EPCI municipality ref and passes batch dry-run
    out_dir = tmp_path / "fr_out"
    open_data_search(str(ws), country="fr", data_dir=str(od_dir), include_elus=True, out_dir=str(out_dir))
    batch_doc = json.loads((out_dir / "batch.json").read_text("utf-8"))
    check_manifest(str(ws), batch_doc)
    rehearsal = run_manifest(str(ws), batch_doc, dry_run=True)
    assert rehearsal["ok"] is True
    org_refs = json.loads((out_dir / "org_refs.json").read_text("utf-8"))
    assert any(r.get("kind") == "municipality" and r.get("municipality_code") == "38500" for r in org_refs.values())


def test_validator_fail_closed_sirene_urls_month_age_and_calendar_dates():
    # I2: blank/missing statut_diffusion on Sirene fails closed
    ok_blank, errs_blank, _ = validate_open_data_entry({
        "dataset": "sirene", "source_id": "s_blank", "statut_diffusion": "",
    })
    assert not ok_blank and any(e.code == "sirene_non_diffusible" for e in errs_blank)
    ok_missing, errs_missing, _ = validate_open_data_entry({
        "dataset": "sirene", "source_id": "s_none",
    })
    assert not ok_missing and any(e.code == "sirene_non_diffusible" for e in errs_missing)

    # I2: javascript: and whitespace URLs rejected
    ok_js, errs_js, _ = validate_open_data_entry({
        "dataset": "justice", "source_id": "s_js", "url": "javascript:alert(1)",
    })
    assert not ok_js and any(e.code == "invalid_url" for e in errs_js)
    ok_ws, errs_ws, _ = validate_open_data_entry({
        "dataset": "justice", "source_id": "s_ws", "url": "https://example.org/foo bar",
    })
    assert not ok_ws and any(e.code == "invalid_url" for e in errs_ws)

    # I8: month-level under-18 rejected; year-only same birth year allowed for non-adult role
    ok_m17, errs_m17, _ = validate_open_data_entry(
        {"dataset": "justice", "source_id": "s_m17", "record_date": "2022-01", "role": "jednatel"},
        birth_date="2004-12-01", birth_year=2004,
    )
    assert not ok_m17 and any(e.code == "under_18_adult_role" for e in errs_m17)
    ok_inf, errs_inf, _ = validate_open_data_entry(
        {"dataset": "insee_deces", "source_id": "s_inf", "record_date": "1990", "is_adult_role": False},
        birth_date="1990-01-10", birth_year=1990,
    )
    assert ok_inf and not errs_inf

    # M3: invalid calendar dates rejected by CZ and FR date cleaners
    assert cz_clean_date_iso("2020-02-30") == (None, None)
    assert cz_clean_date_iso("2020-13-01") == (None, None)
    assert fr_iso_from_any("2020-02-30") == (None, None)
    assert fr_iso_from_any("31/02/1920") == (None, None)


def test_cz_dataset_allowlist_political_party_stems_and_municipality_cleaning(tmp_path: Path):
    # I1: unknown/traversal dataset name rejected
    with pytest.raises(ValueError):
        search_cz_open_data(tmp_path, ["Kovář"], datasets=["../etc/passwd"])
    with pytest.raises(ValueError):
        search_cz_open_data(tmp_path, ["Kovář"], datasets=["unknown_ds"])

    # I5: surname_stem_cz unifies -a/-ová and -ek/-ková variants
    assert surname_stem_cz("Svoboda") == surname_stem_cz("Svobodová")
    assert surname_stem_cz("Nováček") == surname_stem_cz("Nováčková")
    assert surname_stem_cz("Procházka") == surname_stem_cz("Procházková")

    # I7: street/house numbers never leak and Praha districts normalize cleanly
    assert cz_clean_municipality("Lípa, Hlavní 42") == "Lípa"
    assert cz_clean_municipality("Hlavní 12, 110 00 Praha 1") == "Praha"
    assert cz_clean_municipality("110 00 Praha 1, Hlavní 12") == "Praha"
    assert cz_clean_municipality("Praha 4 - Nusle, Na Návsi 10/2") == "Praha"
    assert cz_clean_municipality("Praha-Čakovice") == "Praha"
    assert cz_clean_municipality("Brno-Bosonohy") == "Brno"
    assert cz_clean_municipality("Lípa 42") == "Lípa"
    assert cz_clean_municipality(", ,") == ""

    # I3: political party and udhpsh are accepted and tagged sensitive_category='party' (not hard-rejected or neutralized);
    # financial/money fields remain strictly rejected.
    ws = _make_workspace(tmp_path, country="CZ", locale="cs")
    write_json_atomic(ws / "data" / "persons" / "0.json", {
        "I1": {"id": "I1", "slug": "jan-kovar-1960", "given_name": "Jan", "surname": "Kovář", "full_name": "Jan Kovář", "sex": "M"},
    })
    write_json_atomic(ws / "data" / "events" / "by-volume" / "base.json", {})
    od_dir = tmp_path / "cz_i3"
    od_dir.mkdir()
    (od_dir / "justice.jsonl").write_text(json.dumps({
        "source_id": "j_party", "given_name": "Karel", "surname": "Kovář",
        "birth_date": "1970-03-05", "municipality": "Lípa",
        "role": "předseda", "organization_name": "Občanská politická strana",
        "organization_kind": "political_party", "ico": "62345678",
        "date_from": "2018-01-01",
    }) + "\n", encoding="utf-8")
    (od_dir / "udhpsh.jsonl").write_text(json.dumps({
        "source_id": "u_donor", "given_name": "Milan", "surname": "Kovář",
        "birth_date": "1972-08-12", "municipality": "Lípa",
        "role": "dárce", "event_kind": "other", "record_date": "2020-04-01",
        "organization_name": "Občanské hnutí Lípa", "organization_kind": "political_party",
        "ico": "62345679",
    }) + "\n", encoding="utf-8")

    out_dir = tmp_path / "cz_i3_out"
    rep = open_data_search(str(ws), country="cz", data_dir=str(od_dir), out_dir=str(out_dir))
    assert rep["rejected_count"] == 0
    assert rep["new_candidates_count"] == 2
    batch_doc = json.loads((out_dir / "batch.json").read_text("utf-8"))
    vol_steps = {s["id"]: s["entry"] for s in batch_doc["steps"] if s["op"] == "registry upsert"}
    assert "od_cz_udhpsh_2026" in vol_steps
    assert not vol_steps["od_cz_udhpsh_2026"].get("private")
    org_refs = json.loads((out_dir / "org_refs.json").read_text("utf-8"))
    assert len(org_refs) == 2
    assert all(r.get("kind") == "political_party" for r in org_refs.values())
    check_manifest(str(ws), batch_doc)
    assert run_manifest(str(ws), batch_doc, dry_run=True)["ok"] is True


def test_dedup_guards_conflicting_exact_dates_and_undated_lifespan(tmp_path: Path):
    # I4: conflicting exact YYYY-MM-DD birth dates never merge; undated adult role never merges onto child or deceased ancestor
    ws = _make_workspace(tmp_path, country="CZ", locale="cs")
    # Add a child (born 2012) and a deceased historical ancestor (born 1880, died 1950) in Lípa
    persons = json.loads((ws / "data" / "persons" / "0.json").read_text("utf-8"))
    persons["I_child"] = {"id": "I_child", "slug": "jakub-kovar-2012", "given_name": "Jakub", "surname": "Kovář", "full_name": "Jakub Kovář", "sex": "M"}
    persons["I_hist"] = {"id": "I_hist", "slug": "josef-kovar-1880", "given_name": "Josef", "surname": "Kovář", "full_name": "Josef Kovář", "sex": "M"}
    write_json_atomic(ws / "data" / "persons" / "0.json", persons)
    events = json.loads((ws / "data" / "events" / "by-volume" / "base.json").read_text("utf-8"))
    events["ev_child_b"] = {
        "id": "ev_child_b", "kind": "birth", "status": "accepted",
        "date": {"iso": "2012-03-01", "year": 2012, "month": 3, "day": 1, "precision": "exact"},
        "place_id": "pl_lindenfeld", "participants": [{"person_id": "I_child", "role": "principal"}], "evidence": [],
    }
    events["ev_hist_b"] = {
        "id": "ev_hist_b", "kind": "birth", "status": "accepted",
        "date": {"iso": "1880-02-01", "year": 1880, "month": 2, "day": 1, "precision": "exact"},
        "place_id": "pl_lindenfeld", "participants": [{"person_id": "I_hist", "role": "principal"}], "evidence": [],
    }
    events["ev_hist_d"] = {
        "id": "ev_hist_d", "kind": "death", "status": "accepted",
        "date": {"iso": "1950-11-10", "year": 1950, "month": 11, "day": 10, "precision": "exact"},
        "place_id": "pl_lindenfeld", "participants": [{"person_id": "I_hist", "role": "principal"}], "evidence": [],
    }
    write_json_atomic(ws / "data" / "events" / "by-volume" / "base.json", events)

    od_dir = tmp_path / "cz_i4"
    od_dir.mkdir()
    (od_dir / "justice.jsonl").write_text("\n".join([
        # Same name/year/place as existing Petr Kovář (1975-06-15) but different exact day -> must NOT merge!
        json.dumps({
            "source_id": "j_petr_diff_day", "given_name": "Petr", "surname": "Kovář",
            "birth_date": "1975-06-16", "municipality": "Lípa",
            "role": "jednatel", "organization_name": "Gama Lípa s.r.o.",
            "organization_kind": "Společnost s ručením omezeným", "ico": "72345678",
            "date_from": "2015-01-01",
        }),
        # Undated sole trader Jakub in Lípa -> must NOT match I_child (age 10 in 2022)
        json.dumps({
            "source_id": "r_jakub_undated", "given_name": "Jakub", "surname": "Kovář",
            "municipality": "Lípa", "role": "živnostník", "ico": "82345678",
            "is_sole_trader": True, "date_from": "2022-05-01",
        }),
        # Undated sole trader Josef in Lípa -> must NOT match I_hist (died 1950)
        json.dumps({
            "source_id": "r_josef_undated", "given_name": "Josef", "surname": "Kovář",
            "municipality": "Lípa", "role": "živnostník", "ico": "92345678",
            "is_sole_trader": True, "date_from": "2022-05-01",
        }),
    ]), encoding="utf-8")

    rep = open_data_search(str(ws), country="cz", data_dir=str(od_dir))
    assert rep["matched_existing_count"] == 0
    assert rep["new_candidates_count"] == 3


def test_fr_cog_com_precedence_split_filter_and_corrupt_status(tmp_path: Path):
    # I6: COM is not overwritten by COMD with same code; MOD=21 split is ignored; corrupt SQLite returns built=False
    cog_dir = tmp_path / "cog_i6"
    cog_dir.mkdir()
    (cog_dir / "v_commune_2026.csv").write_text(
        '"TYPECOM","COM","REG","DEP","CTCD","ARR","TNCC","NCC","NCCENR","LIBELLE","CAN","COMPARENT"\n'
        '"COM","38500","84","38","38D","381","0","VALBOURG","Valbourg","Valbourg","3801",""\n'
        '"COMD","38500","84","38","38D","381","0","VALBOURG DELEGUEE","Valbourg-Déléguée","Valbourg-Déléguée","3801","38500"\n'
        '"COM","38600","84","38","38D","381","0","SPLIT VILLE","Split-Ville","Split-Ville","3801",""\n',
        encoding="utf-8",
    )
    (cog_dir / "v_mvt_commune_2026.csv").write_text(
        '"MOD","DATE_EFF","TYPECOM_AV","COM_AV","TNCC_AV","NCC_AV","NCCENR_AV","LIBELLE_AV","TYPECOM_AP","COM_AP","TNCC_AP","NCC_AP","NCCENR_AP","LIBELLE_AP"\n'
        '"21","1980-01-01","COM","38500","0","VALBOURG","Valbourg","Valbourg","COM","38600","0","SPLIT VILLE","Split-Ville","Split-Ville"\n',
        encoding="utf-8",
    )
    prov = FrCogProvider()
    idx_path = str(tmp_path / "cog_i6.sqlite")
    prov.build(index_path=idx_path, source=str(cog_dir))
    c = prov.lookup_by_code("38500", index_path=idx_path)
    assert len(c) == 1
    assert c[0].name == "Valbourg"
    assert c[0].municipality_code == "38500"

    bad_db = tmp_path / "corrupt.sqlite"
    bad_db.write_text("not a sqlite file", encoding="utf-8")
    assert prov.status(str(bad_db))["built"] is False


def test_insee_parquet_requires_opposition_and_normalizes_act_zeros(tmp_path: Path):
    # C2: search_parquet refuses missing opposition CSV, and leading-zero act numbers match opposition
    duckdb = pytest.importorskip("duckdb")
    od_dir = tmp_path / "fr_insee_c2"
    insee_dir = od_dir / "insee_deces"
    insee_dir.mkdir(parents=True)
    pq_path = insee_dir / "deces.parquet"

    con = duckdb.connect(":memory:")
    con.execute("""
        COPY (
            SELECT 'MARCHAND' AS nom, 'Henri' AS prenoms, '1' AS sexe,
                   '19300510' AS date_naissance, '38500' AS code_insee_naissance, 'VALBOURG' AS commune_naissance,
                   '20160121' AS date_deces, '38500' AS code_insee_deces, '00170' AS numero_acte_deces
            UNION ALL
            SELECT 'MARCHAND', 'Luc', '1', '19320401', '38500', 'VALBOURG', '20160122', '38500', '00171'
        ) TO ? (FORMAT PARQUET)
    """, [str(pq_path)])
    con.close()

    with pytest.raises(FileNotFoundError):
        fr_insee.search_parquet(pq_path, ["Marchand"], opposition_path=None)

    with pytest.raises(FileNotFoundError):
        search_fr_open_data(od_dir, ["Marchand"])

    opp_csv = insee_dir / "fichier-opposition-deces-261209.csv"
    opp_csv.write_text(
        "\ufeffDate de décès;Code du lieu de décès;Numéro d'acte de décès\n"
        "20160121;38500;170\n",
        encoding="utf-8",
    )
    res = fr_insee.search_parquet(pq_path, ["Marchand"], opposition_path=opp_csv)
    assert res["excluded_opposition"] == 1
    assert len(res["rows"]) == 1
    assert res["rows"][0]["given_name"] == "Luc"


def test_dedup_priority_order_merged_variants_maybe_bucket_and_titles(tmp_path: Path):
    """Priority order (official number -> source id -> exact DOB -> year+muni -> maybe), merged name_variants, and Stanislav/arch titles."""
    from engine.adapters.cz.open_data import _split_cz_name

    # Title regex strips standalone 'arch.' without mangling 'Stanislav'
    assert _split_cz_name("Ing. arch. Martin Kovář") == ("Martin", "Kovář")
    assert _split_cz_name("arch. Martin Kovář") == ("Martin", "Kovář")
    assert _split_cz_name("Stanislav Kovář") == ("Stanislav", "Kovář")

    ws = _make_workspace(tmp_path, country="CZ", locale="cs")
    # Merged tree person (married name in name_variants), non-principal member on shared org, RES /res/<ico> record, and undated town resident
    persons = json.loads((ws / "data" / "persons" / "0.json").read_text("utf-8"))
    persons["I_merged"] = {
        "id": "I_merged", "slug": "klara-novakova-1971",
        "given_name": "Klára", "surname": "Nováková", "full_name": "Klára Nováková", "sex": "F",
        "name_variants": [{"name": "Klára Kovářová"}],
    }
    persons["I_member"] = {
        "id": "I_member", "slug": "stanislav-kovar-1973",
        "given_name": "Stanislav", "surname": "Kovář", "full_name": "Stanislav Kovář", "sex": "M",
    }
    persons["I_res_ex"] = {
        "id": "I_res_ex", "slug": "daniel-kovar",
        "given_name": "Daniel", "surname": "Kovář", "full_name": "Daniel Kovář", "sex": "M",
    }
    persons["I_town"] = {
        "id": "I_town", "slug": "karel-kovar-1970",
        "given_name": "Karel", "surname": "Kovář", "full_name": "Karel Kovář", "sex": "M",
    }
    write_json_atomic(ws / "data" / "persons" / "0.json", persons)
    write_json_atomic(ws / "data" / "records" / "od_cz_res_2026.json", {
        "rec_od_cz_daniel_10101010": {
            "id": "rec_od_cz_daniel_10101010", "volume_id": "od_cz_res_2026", "kind": "occupation",
            "title": "Daniel Kovář", "url": "https://ares.gov.cz/ekonomicke-subjekty/res/10101010",
            "extra": {"ico": "10101010", "official_name": "Daniel Kovář", "seat_municipality": "Lípa"},
        },
        "rec_od_cz_shared_20202020": {
            "id": "rec_od_cz_shared_20202020", "volume_id": "od_cz_justice_2026", "kind": "membership",
            "title": "Spolek Lípa", "url": "https://or.justice.cz/ias/ui/rejstrik-$firma?ico=20202020&jenPlatne=VSECHNY",
            "extra": {"ico": "20202020", "seat_municipality": "Lípa"},
        },
    })
    events = json.loads((ws / "data" / "events" / "by-volume" / "base.json").read_text("utf-8"))
    events["ev_merged_b"] = {
        "id": "ev_merged_b", "kind": "birth", "status": "accepted",
        "date": {"iso": "1971-04-08", "year": 1971, "month": 4, "day": 8, "precision": "exact"},
        "participants": [{"person_id": "I_merged", "role": "principal"}], "evidence": [],
    }
    events["ev_shared_mem"] = {
        "id": "ev_shared_mem", "kind": "membership", "status": "accepted",
        "date": {"iso": "2016-03-10", "year": 2016, "month": 3, "day": 10, "precision": "exact"},
        "place_id": "pl_lindenfeld",
        "participants": [{"person_id": "I_merged", "role": "principal"}, {"person_id": "I_member", "role": "member"}],
        "evidence": [{"record_id": "rec_od_cz_shared_20202020", "confidence": "prob"}],
    }
    events["ev_res_daniel"] = {
        "id": "ev_res_daniel", "kind": "occupation", "status": "accepted",
        "date": {"iso": "2021-07-04", "year": 2021, "month": 7, "day": 4, "precision": "exact"},
        "place_id": "pl_lindenfeld",
        "participants": [{"person_id": "I_res_ex", "role": "principal"}],
        "evidence": [{"record_id": "rec_od_cz_daniel_10101010", "confidence": "prob"}],
    }
    events["ev_town_b"] = {
        "id": "ev_town_b", "kind": "birth", "status": "accepted",
        "date": {"iso": "1970-05-01", "year": 1970, "month": 5, "day": 1, "precision": "exact"},
        "place_id": "pl_lindenfeld",
        "participants": [{"person_id": "I_town", "role": "principal"}], "evidence": [],
    }
    write_json_atomic(ws / "data" / "events" / "by-volume" / "base.json", events)

    od_dir = tmp_path / "cz_prio"
    od_dir.mkdir()
    (od_dir / "justice.jsonl").write_text("\n".join([
        # Matches merged person I_merged via name_variants ('Klára Kovářová') + exact birth date
        json.dumps({
            "source_id": "j_klara", "given_name": "Klára", "surname": "Kovářová",
            "birth_date": "1971-04-08", "municipality": "Lípa",
            "role": "členka", "organization_name": "Klub Lípa z.s.",
            "organization_kind": "Spolek", "ico": "11223344", "date_from": "2020-01-01",
        }),
        # Matches non-principal member I_member via Priority 1 official_number_and_name (20202020)
        json.dumps({
            "source_id": "j_stanislav", "given_name": "Stanislav", "surname": "Kovář",
            "birth_date": "1973-09-12", "municipality": "Lípa",
            "role": "člen", "organization_name": "Spolek Lípa",
            "organization_kind": "Spolek", "ico": "20202020", "date_from": "2016-03-10",
        }),
    ]), encoding="utf-8")
    (od_dir / "res.jsonl").write_text("\n".join([
        # Matches I_res_ex via Priority 1 official_number_and_name (/res/10101010 + extra.ico)
        json.dumps({
            "source_id": "r_daniel", "given_name": "Daniel", "surname": "Kovář",
            "municipality": "Lípa", "role": "živnostník", "ico": "10101010",
            "is_sole_trader": True, "date_from": "2021-07-04",
        }),
        # Undated Karel Kovář in Lípa with NEW IČO -> must land in third bucket 'maybe_existing', NOT new and NOT batch.json!
        json.dumps({
            "source_id": "r_karel_maybe", "given_name": "Karel", "surname": "Kovář",
            "municipality": "Lípa", "role": "živnostník", "ico": "55667788",
            "is_sole_trader": True, "date_from": "2018-05-01",
        }),
        # Distinct undated sole trader in Lípa with new name -> genuinely new!
        json.dumps({
            "source_id": "r_new_ondrej", "given_name": "Ondřej", "surname": "Kovář",
            "municipality": "Lípa", "role": "živnostník", "ico": "66778899",
            "is_sole_trader": True, "date_from": "2019-06-01",
        }),
    ]), encoding="utf-8")

    out_dir = tmp_path / "prio_out"
    rep = open_data_search(str(ws), country="cz", data_dir=str(od_dir), out_dir=str(out_dir))
    matched_map = {m["existing_person_id"]: m["match_basis"] for m in rep["matched_existing"]}
    assert matched_map["I_merged"] == "exact_birth_date_and_name"
    assert matched_map["I_member"] == "official_number_and_name"
    assert matched_map["I_res_ex"] == "official_number_and_name"
    # Third bucket 'maybe_existing': Karel Kovář (undated, same municipality, new IČO)
    assert rep["maybe_existing_count"] == 1
    assert rep["maybe_existing"][0]["existing_person_id"] == "I_town"
    assert rep["maybe_existing"][0]["match_basis"] == "undated_same_name_and_municipality"
    # Only Ondřej Kovář is new and emitted into batch.json (Karel is NEVER in batch.json!)
    assert rep["new_candidates_count"] == 1
    assert rep["new_candidates"][0]["given_name"] == "Ondřej"
    batch_txt = (out_dir / "batch.json").read_text("utf-8")
    assert "55667788" not in batch_txt
    assert "66778899" in batch_txt
    batch_doc = json.loads(batch_txt)
    check_manifest(str(ws), batch_doc)
    assert run_manifest(str(ws), batch_doc, dry_run=True)["ok"] is True


def test_reproducible_cut_core_lineages_and_common_radius_km(tmp_path: Path):
    """--core-lineages skips bare fragments of compound lineages; common_radius_km=15 keeps nearby and drops far/big-city hits."""
    ws = _make_workspace(tmp_path, country="FR", locale="fr")
    write_json_atomic(ws / "project.json", {
        "schema_version": 1, "id": "demo_fr_cut", "locale": "fr", "name": "Demo FR",
        "root_person_id": "I1", "adapters": ["fr"],
        "lineages": [
            {"id": "l1", "slug": "marchand-leblanc", "name": "Marchand-Leblanc", "forms": ["Marchand-Leblanc", "Marchand"]},
            {"id": "l2", "slug": "dupont", "name": "Dupont", "forms": ["Dupont"]},
        ],
    })
    write_json_atomic(ws / "data" / "places.json", {
        "pl_valbourg": {"id": "pl_valbourg", "name": "Valbourg", "lat": 45.20, "lon": 5.70, "country": "FR"},
        "pl_near": {"id": "pl_near", "name": "Procheville", "lat": 45.25, "lon": 5.75, "country": "FR"},
        "pl_paris": {"id": "pl_paris", "name": "Paris", "lat": 48.8566, "lon": 2.3522, "country": "FR"},
    })
    write_json_atomic(ws / "data" / "surnames.json", {
        "dupont": {"names": ["Dupont"], "stats": {"total": 10000}},
        "marchand-leblanc": {"names": ["Marchand-Leblanc"], "stats": {"total": 50}},
    })
    od_dir = tmp_path / "fr_cut"
    (od_dir / "leonore").mkdir(parents=True)
    (od_dir / "leonore" / "base_leonore.csv").write_text(
        "id_legionnaire,nom,autre_nom,prenoms,sexe,date_naissance,lieu_naissance,id_wikidata,cote,dossier,url_leonore\n"
        '1,MARCHAND-LEBLANC,,Henri,homme,1880-03-10,"Seine, Paris",,LH/1/1,1,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/1\n'
        '2,MARCHAND,,Paul,homme,1882-04-12,"Isère, Valbourg",,LH/1/2,2,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/2\n'
        '3,DUPONT,,Jean,homme,1884-05-15,"Isère, Procheville",,LH/1/3,3,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/3\n'
        '4,DUPONT,,Pierre,homme,1886-06-20,"Seine, Paris",,LH/1/4,4,https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/4\n',
        encoding="utf-8",
    )

    rep_core = open_data_search(
        str(ws), country="fr", data_dir=str(od_dir),
        core_lineages=True, common_radius_km=15.0,
    )
    # Bare 'Marchand' fragment is excluded under core_lineages=True; compound 'Marchand-Leblanc' stays nationwide even in Paris!
    assert "Marchand" not in rep_core["surnames_queried"]
    assert "Marchand-Leblanc" in rep_core["surnames_queried"]
    names_found = {(c["given_name"], c["surname"]) for c in rep_core["new_candidates"]}
    assert ("Henri", "MARCHAND-LEBLANC") in names_found
    # Common 'Dupont' keeps Procheville (~7 km from Valbourg) and excludes Paris (big city)
    assert ("Jean", "DUPONT") in names_found
    assert ("Pierre", "DUPONT") not in names_found
    assert ("Paul", "MARCHAND") not in names_found


@pytest.mark.parametrize(("death_date", "existing_deaths", "expected_id"), [
    pytest.param("1910-01-03", ["1899-01-03"], None, id="conflict"),
    pytest.param("1910-01-03", ["1910-01-04"], None, id="different-day"),
    pytest.param("1910-01-03", ["1899-01-03", "1910-01-03"], "lea_1", id="skip-conflict"),
    pytest.param("1910-01-03", ["1910-01-03"], "lea_0", id="same-death"),
    pytest.param("1910-01-03", [None], "lea_0", id="unknown-existing-death"),
    pytest.param(None, ["1899-01-03"], "lea_0", id="unknown-candidate-death"),
])
def test_exact_birth_date_match_checks_death_dates(death_date, existing_deaths, expected_id):
    from engine.core.open_data import _match_existing_person

    candidate = {
        "given_name": "Léa", "surname": "Brume",
        "birth_date": "1841-02-04", "birth_year": 1841,
        "death_date": death_date, "death_year": 1910 if death_date else None,
    }
    existing = [{
        "id": f"lea_{i}", "first_given": "lea", "surname_keys": {"brume"},
        "birth_dates": {"1841-02-04"}, "birth_years": {1841},
        "death_dates": {date} if date else set(),
        "death_years": {int(date[:4])} if date else set(),
        "places": {"orivelle"},
    } for i, date in enumerate(existing_deaths)]

    match = _match_existing_person(candidate, existing, "FR")
    if expected_id is None:
        assert match is None
    else:
        assert match == (expected_id, "exact_birth_date_and_name", "matched")


@pytest.mark.parametrize(("birth_date", "basis"), [
    ("1920-03-10", "exact_birth_date_and_name"),
    ("1920", "birth_year_municipality_and_name"),
])
@pytest.mark.parametrize(("candidate_death", "kind", "date", "exact_match", "year_match"), [
    ("1985", "death", "1974", False, False),
    ("1974", "death", "1985", False, False),
    ("1985", "death", "1974-01-03", False, False),
    ("1985-01-03", "death", "1974", False, False),
    ("1985-01-03", "death", "1985-01-05", False, False),
    ("1985", "death", "1983", False, False),
    ("1985", "death", "1984", True, True),
    ("1985", "death", "1985", True, True),
    ("1985", "death", None, True, True),
    (None, "death", "1974", True, True),
    ("1985-01-03", "death", "after 1950", True, True),
    ("1985-01-03", "death", "before 1990", True, True),
    ("1985-01-03", "death", "between 1970 and 1990", True, True),
    # Only the weaker birth-year rule already rejected a different burial date.
    ("1985-01-03", "burial", "1985-01-05", True, False),
])
def test_birth_matches_check_death_evidence(tmp_path, birth_date, basis, candidate_death, kind, date, exact_match, year_match):
    from engine.core.calendars import parse_date
    from engine.core.open_data import _load_existing_persons, _match_existing_person

    ws = _make_workspace(tmp_path, country="FR", locale="fr")
    if date:
        write_json_atomic(ws / "data/events/by-volume/end.json", {
            "end": {"id": "end", "kind": kind, "status": "accepted", "date": parse_date(date),
                    "participants": [{"person_id": "od_existing01", "role": "principal"}]},
        })
    existing = _load_existing_persons(str(ws), "FR")
    death_date, death_year = fr_iso_from_any(candidate_death)
    candidate = {
        "given_name": "Paul", "surname": "Marchand", "municipality": "Valbourg",
        "birth_date": birth_date, "birth_year": 1920,
        "death_date": death_date, "death_year": death_year,
    }
    match = _match_existing_person(candidate, existing, "FR")
    compatible = exact_match if basis == "exact_birth_date_and_name" else year_match
    assert match == (("od_existing01", basis, "matched") if compatible else None)


def test_election_municipality_code_resolution_and_mdh_death_conflict_guard(tmp_path: Path):
    """volby resolves kodzastup to canonical municipality ahead of bydlisten part-name; Priority 2 blocks conflicting death dates."""
    duckdb = pytest.importorskip("duckdb")
    from engine.core.open_data import _match_existing_person
    from engine.core.place_index import PlaceCandidate

    # 1. Stub place provider mapping kodzastup '599901' -> 'Lípa' even when bydlisten says 'Lípa II - Předměstí'
    class _StubProvider:
        def lookup_by_code(self, code, index_path=None):
            if code == "599901":
                return [PlaceCandidate(country="CZ", code="599901", name="Lípa", kind="municipality",
                                       municipality_code="599901", municipality_name="Lípa", lat=49.3, lon=14.15, source="stub")]
            return []

    od_dir = tmp_path / "cz_volby_part"
    (od_dir / "db").mkdir(parents=True)
    con = duckdb.connect(str(od_dir / "db" / "od_volby.duckdb"))
    con.execute("CREATE SCHEMA volby")
    con.execute("""
        CREATE TABLE volby.komunalni_kandidati (
            datum DATE, jmeno_prijmeni VARCHAR, vek INTEGER, povolani VARCHAR,
            bydlisten VARCHAR, kodzastup VARCHAR
        )
    """)
    con.execute("INSERT INTO volby.komunalni_kandidati VALUES ('2002-11-01', 'Martin Kovář', 26, 'technik', 'Lípa II - Předměstí', '599901')")
    con.close()

    res = search_cz_open_data(od_dir, ["Kovář"], datasets=["volby"], place_provider=_StubProvider())
    assert len(res["entries"]) == 1
    assert res["entries"][0]["municipality"] == "Lípa"
    assert res["entries"][0]["municipality_code"] == "599901"

    # 2. Priority 2 coarse mdh_base key must NOT false-merge two homonyms with conflicting exact death dates
    ex = [{
        "id": "od_ex_soldier", "given_name": "Jean", "first_given": "jean", "first_givens": {"jean"},
        "surname": "Marchand", "surname_keys": {"marchand"},
        "birth_dates": set(), "birth_years": set(),
        "death_dates": {"1915-05-10"}, "death_years": {1915},
        "places": set(), "muni_codes": set(),
        "official_numbers": set(), "source_keys": {"mdh_base:mpf"},
    }]
    cand = {
        "given_name": "Jean", "surname": "Marchand",
        "birth_date": None, "birth_year": None,
        "death_date": "1918-09-20", "death_year": 1918,
        "sources": [{"dataset": "mdh", "source_id": "fr_mdh_mpf_14_18_abc", "title": "MPF"}],
    }
    assert _match_existing_person(cand, ex, "FR") is None


def test_res_text_ic_zuj_subpart_resolves_canonical_municipality(tmp_path: Path):
    """RES text ic_zuj sub-parts ('Lípa I', 'Lípa (Předměstí)') canonicalize via lookup_by_name; ambiguous names stay untouched."""
    duckdb = pytest.importorskip("duckdb")
    from engine.core.place_index import PlaceCandidate

    class _StubProvider:
        def lookup_by_code(self, code, index_path=None):
            return []

        def lookup_by_name(self, name, index_path=None):
            if name in ("Lípa I", "Lípa"):
                return [PlaceCandidate(country="CZ", code="599901", name=name, kind="part",
                                       municipality_code="599901", municipality_name="Lípa", lat=49.3, lon=14.15, source="stub")]
            if name == "Lhota":
                return [
                    PlaceCandidate(country="CZ", code="500001", name="Lhota", kind="municipality",
                                   municipality_code="500001", municipality_name="Lhota", lat=49.1, lon=14.1, source="stub"),
                    PlaceCandidate(country="CZ", code="500002", name="Lhota", kind="municipality",
                                   municipality_code="500002", municipality_name="Lhota", lat=50.1, lon=15.1, source="stub"),
                ]
            return []

    od_dir = tmp_path / "cz_res_subpart"
    (od_dir / "db").mkdir(parents=True)
    con = duckdb.connect(str(od_dir / "db" / "od_res.duckdb"))
    con.execute("CREATE SCHEMA res")
    con.execute("""
        CREATE TABLE res.subjekty (
            ico VARCHAR, firma VARCHAR, pravni_forma VARCHAR,
            datum_vznik DATE, datum_zanik DATE, ic_zuj VARCHAR
        )
    """)
    con.execute("INSERT INTO res.subjekty VALUES ('10101011', 'Jan Kovář', '101', '2012-03-01', NULL, 'Lípa I')")
    con.execute("INSERT INTO res.subjekty VALUES ('10101012', 'Petr Kovář', '101', '2014-06-01', NULL, 'Lípa (Předměstí)')")
    con.execute("INSERT INTO res.subjekty VALUES ('10101013', 'Pavel Kovář', '101', '2016-09-01', NULL, 'Lhota')")
    con.close()

    res = search_cz_open_data(od_dir, ["Kovář"], datasets=["res"], place_provider=_StubProvider())
    by_ico = {e["ico"]: e for e in res["entries"]}
    assert by_ico["10101011"]["municipality"] == "Lípa"
    assert by_ico["10101011"]["municipality_code"] == "599901"
    assert by_ico["10101012"]["municipality"] == "Lípa"
    assert by_ico["10101012"]["municipality_code"] == "599901"
    assert by_ico["10101013"]["municipality"] == "Lhota"
    assert by_ico["10101013"]["municipality_code"] is None


def test_cz_list_prefix_stripping_and_max_national_default():
    """Leading list prefixes ('4)Marie Nováková') strip cleanly, --dataset ares parses, and default --max-national is 800."""
    from engine.__main__ import build_parser
    from engine.adapters.cz.open_data import _split_cz_name
    from engine.core.open_data import classify_surnames

    assert _split_cz_name("4)Marie Nováková") == ("Marie", "Nováková")
    assert _split_cz_name("3) Ing. Jan Novák") == ("Jan", "Novák")
    # Default max_national_count is 800: 950 -> common, 750 -> small_local
    cls = classify_surnames(["Novotný", "Kovář"], [], national_counts={"Novotný": 950, "Kovář": 750}, country="CZ")
    assert cls["Novotný"]["classification"] == "common"
    assert cls["Kovář"]["classification"] == "small_local"
    args = build_parser().parse_args(["open-data", "search", "--country", "cz", "--data-dir", "/tmp/od", "--dataset", "ares"])
    assert args.max_national == 800
    assert args.dataset == ["ares"]


def test_cz_ares_duckdb_adapter_and_same_ico_clustering(tmp_path: Path):
    """ares DuckDB dataset joins ares.fosoby + ares.firmy, normalizes ALL-CAPS, strips streets, and guards same-IČO clustering."""
    duckdb = pytest.importorskip("duckdb")
    from engine.core.open_data import _cluster_entries

    od_dir = tmp_path / "cz_ares_test"
    (od_dir / "db").mkdir(parents=True)

    # 1. od_ares.duckdb with ares.firmy + ares.fosoby (including ALL-CAPS names)
    con_a = duckdb.connect(str(od_dir / "db" / "od_ares.duckdb"))
    con_a.execute("CREATE SCHEMA ares")
    con_a.execute("""
        CREATE TABLE ares.firmy (
            ico BIGINT, obchodni_firma VARCHAR, datum_zapisu DATE, datum_vymazu DATE, sidlo JSON
        )
    """)
    con_a.execute("""
        CREATE TABLE ares.fosoby (
            ico BIGINT, nazev_organu VARCHAR, datum_zapisu DATE, datum_vymazu DATE,
            nazev_funkce VARCHAR, jmeno VARCHAR, prijmeni VARCHAR,
            titul_pred VARCHAR, titul_za VARCHAR, adresa JSON, bydliste JSON
        )
    """)
    con_a.execute(
        "INSERT INTO ares.firmy VALUES (10203040, 'Lípa Stroje s.r.o.', '1995-04-01', NULL, '{\"obec\": \"Praha\", \"ulice\": \"Secret Street 99\"}')"
    )
    con_a.execute(
        "INSERT INTO ares.firmy VALUES (10203041, 'Družstvo Lípa', '1991-02-01', '1998-06-30', '{\"obec\": \"Lípa\", \"ulice\": \"Tajná 12\"}')"
    )
    con_a.execute(
        "INSERT INTO ares.fosoby VALUES (10203040, 'Statutární orgán', '1995-04-01', NULL, 'jednatel', 'JAN', 'NOVÁK', 'Ing.', NULL, '{\"obec\": \"Praha 4\", \"ulice\": \"Soukromá 42\"}', NULL)"
    )
    con_a.execute(
        "INSERT INTO ares.fosoby VALUES (10203041, 'Představenstvo', '1991-02-01', '1998-06-30', 'předseda', 'KAREL', 'NOVÁK', NULL, NULL, NULL, '{\"obec\": \"Lípa\", \"ulice\": \"Hlavní 5\"}')"
    )
    con_a.close()

    # 2. od_justice.duckdb with dated Jan Novák at the exact same company (Praha) + numbered duplicate prefix
    con_j = duckdb.connect(str(od_dir / "db" / "od_justice.duckdb"))
    con_j.execute("CREATE SCHEMA justice")
    con_j.execute("CREATE TABLE justice.subjekty (ico BIGINT, nazev VARCHAR)")
    con_j.execute("""
        CREATE TABLE justice.angazovane_osoby (
            ico BIGINT, jmeno_prijmeni VARCHAR, datum_narozeni DATE, funkce VARCHAR,
            funkce_od DATE, funkce_do DATE, clenstvi_od DATE, clenstvi_do DATE,
            datum_zapis DATE, datum_vymaz DATE, bydliste JSON, adresa JSON
        )
    """)
    con_j.execute("INSERT INTO justice.subjekty VALUES (10203040, 'Lípa Stroje s.r.o.')")
    con_j.execute(
        "INSERT INTO justice.angazovane_osoby VALUES (10203040, 'Jan Novák', '1965-03-15', 'jednatel', '1995-04-01', NULL, NULL, NULL, '1995-04-01', NULL, '{\"obec\": \"Praha\"}', NULL)"
    )
    con_j.execute(
        "INSERT INTO justice.angazovane_osoby VALUES (10203040, '4)Jan Novák', NULL, NULL, NULL, NULL, NULL, NULL, '1994-06-15', NULL, NULL, NULL)"
    )
    con_j.close()

    res = search_cz_open_data(od_dir, ["Novák"], datasets=["justice", "ares"])
    assert "ares" in res["datasets_searched"]
    ares_entries = [e for e in res["entries"] if e["dataset"] == "ares"]
    assert len(ares_entries) == 2
    for e in ares_entries:
        assert "Soukromá" not in (e["municipality"] + e["summary"])
        assert "Hlavní" not in (e["municipality"] + e["summary"])
        assert "Secret" not in (e["municipality"] + e["summary"])
        assert e["organization_kind"] == "organizace"
        assert not e["surname"].isupper()
        assert not e["given_name"].isupper()
    clusters, _ = _cluster_entries(res["entries"], "CZ")
    jan_clusters = [c for c in clusters if c["given_name"] == "Jan"]
    karel_clusters = [c for c in clusters if c["given_name"] == "Karel"]
    assert len(jan_clusters) == 1
    assert len(jan_clusters[0]["sources"]) == 3
    assert len(karel_clusters) == 1
    assert karel_clusters[0]["sources"][0]["ico"] == "10203041"

    # 3. Edge cases in step 2b: conflicting birth_year, father+son homonyms (ambiguous vs date_from vs <18 guard), and undated+undated certainty
    edge_entries = [
        # Father (1950-05-01) and son (year-only 1980) on same IČO 20304050 -> MUST stay separate!
        {"dataset": "justice", "source_id": "j_f", "given_name": "Josef", "surname": "Kovář", "birth_date": "1950-05-01", "birth_year": 1950, "ico": "20304050", "date_from": "1995-01-10", "is_adult_role": True, "municipality": "Praha"},
        {"dataset": "justice", "source_id": "j_s", "given_name": "Josef", "surname": "Kovář", "birth_date": None, "birth_year": 1980, "ico": "20304050", "date_from": "2010-03-01", "is_adult_role": True, "municipality": "Praha"},
        # Ambiguous undated entry in 2015 (both father age 65 and son age 35 eligible, date_from matches neither) -> creates undated cluster C3
        {"dataset": "ares", "source_id": "a_ambig", "given_name": "Josef", "surname": "Kovář", "birth_date": None, "birth_year": None, "ico": "20304050", "date_from": "2015-05-01", "is_adult_role": True, "municipality": "Praha"},
        # Uniquely disambiguated by date_from='2010-03-01' -> merges with son despite C3 existing
        {"dataset": "ares", "source_id": "a_son_df", "given_name": "Josef", "surname": "Kovář", "birth_date": None, "birth_year": None, "ico": "20304050", "date_from": "2010-03-01", "is_adult_role": True, "municipality": "Praha"},
        # Undated entry in 1994 (son age 14 < 18 rejected, only father age 44 eligible) -> merges with father despite C3 existing!
        {"dataset": "ares", "source_id": "a_father_only", "given_name": "Josef", "surname": "Kovář", "birth_date": None, "birth_year": None, "ico": "20304050", "date_from": "1994-06-01", "is_adult_role": True, "municipality": "Praha"},
        # Too-young (<18) undated entry on a single dated person's IČO -> blocked & logged in blocked_merges!
        {"dataset": "justice", "source_id": "j_young", "given_name": "Lukáš", "surname": "Kovář", "birth_date": "1985-05-01", "birth_year": 1985, "ico": "20304052", "date_from": "2010-01-01", "is_adult_role": True, "municipality": "Praha"},
        {"dataset": "ares", "source_id": "a_too_young", "given_name": "Lukáš", "surname": "Kovář", "birth_date": None, "birth_year": None, "ico": "20304052", "date_from": "1999-01-01", "is_adult_role": True, "municipality": "Praha"},
        # Two undated entries on a distinct IČO -> merge with certainty='probable' (not 'strong')
        {"dataset": "ares", "source_id": "a_u1", "given_name": "Petr", "surname": "Kovář", "birth_date": None, "birth_year": None, "ico": "20304051", "date_from": "2001-01-01", "is_adult_role": True, "municipality": "Lípa"},
        {"dataset": "ares", "source_id": "a_u2", "given_name": "Petr", "surname": "Kovář", "birth_date": None, "birth_year": None, "ico": "20304051", "date_from": "2005-01-01", "is_adult_role": True, "municipality": "Lípa"},
    ]
    e_clusters, e_blocked = _cluster_entries(edge_entries, "CZ")
    josef_cls = [c for c in e_clusters if c["given_name"] == "Josef"]
    assert len(josef_cls) == 3  # father, son, ambiguous undated
    by_by = {c["birth_year"]: {s["source_id"] for s in c["sources"]} for c in josef_cls}
    assert by_by[1950] == {"j_f", "a_father_only"}
    assert by_by[1980] == {"j_s", "a_son_df"}
    assert by_by[None] == {"a_ambig"}
    lukas_cls = [c for c in e_clusters if c["given_name"] == "Lukáš"]
    assert len(lukas_cls) == 2
    assert any(b["source_id"] == "a_too_young" for b in e_blocked)
    petr_cls = [c for c in e_clusters if c["given_name"] == "Petr"]
    assert len(petr_cls) == 1
    assert petr_cls[0]["certainty"] == "probable"


def test_sole_trader_structured_extra_and_end_only_date_dict(tmp_path: Path):
    import shutil
    import sqlite3
    import subprocess
    from engine.core.db import default_db_path, sync_db
    from engine.core.open_data import _build_batch_and_org_refs, _build_date_dict
    from engine.core.writer import apply_record_bundle

    assert _build_date_dict(None, "1984-06-15") == {"precision": "unknown", "year_end": 1984}
    assert _build_date_dict("1975-03-01", "1984-06-15") == {
        "iso": "1975-03-01", "year": 1975, "month": 3, "day": 1, "precision": "exact", "year_end": 1984,
    }
    assert _build_date_dict(None, None) is None

    cand = {
        "person_key": "martin_jean",
        "given_name": "Jean",
        "surname": "Martin",
        "sex": "M",
        "is_living": False,
        "birth_date": "1930-05-01",
        "birth_year": 1930,
        "sources": [{
            "dataset": "sirene",
            "source_id": "fr_sirene_770000123",
            "volume_id": "insee_sirene",
            "title": "Jean Martin, boulangerie (radiée en 1984)",
            "summary": "Entreprise individuelle radiée en 1984.",
            "record_date": None,
            "date_from": None,
            "date_to": "1984-06-15",
            "url": "https://annuaire-entreprises.data.gouv.fr/entreprise/770000123",
            "siren": "770000123",
            "activity": "10.71C",
            "event_kind": "occupation",
            "is_sole_trader": True,
            "private": False,
            "confidence": "prob",
        }],
    }
    batch, _org_refs = _build_batch_and_org_refs([cand], [], country="FR")
    apply_steps = [s for s in batch["steps"] if s["op"] == "record apply"]
    assert len(apply_steps) == 1
    rec = apply_steps[0]["bundle"]["record"]
    ev = apply_steps[0]["bundle"]["events"][0]
    assert rec["extra"]["sole_trader"] is True
    assert rec["extra"]["siren"] == "770000123"
    # Raw APE/NAF code is stored in ape_code, NOT as a human-readable trade label
    assert rec["extra"]["ape_code"] == "10.71C"
    assert "trade" not in rec["extra"]
    assert rec["extra"]["to"] == "1984-06-15"
    assert ev["date"] == {"precision": "unknown", "year_end": 1984}

    # End-to-end sync_db -> SQLite records.extra_json -> web getRecordPage:
    # - public sole trader: full extra_json exposed, soleTrader shown
    # - private sole trader on a published volume: summary/address/dates stay stashed in private_record_texts,
    #   only allowlisted trade + SIREN stay in records.extra_json so the Entreprise row renders with no address
    # - sole trader on an unpublished volume & private non-sole-trader record: extra_json stays empty '{}', soleTrader null
    ws = _make_workspace(tmp_path, country="FR", locale="fr")
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    project["living_policy"] = {**project.get("living_policy", {}), "show_on_web": True}  # he counts as living
    write_json_atomic(ws / "project.json", project)
    write_json_atomic(ws / "data" / "volumes.json", {
        "insee_sirene": {
            "id": "insee_sirene", "archive": "INSEE", "portal": "annuaire-entreprises.data.gouv.fr",
            "title": "Sirene", "kind": "database", "url": "",
        },
        "fam_notes": {
            "id": "fam_notes", "archive": "Family", "portal": "family",
            "title": "Private Notes", "kind": "family_document", "url": "",
        },
    })
    write_json_atomic(ws / "data" / "persons" / "0.json", {
        "I_JEAN": {"id": "I_JEAN", "slug": "jean-martin", "given_name": "Jean", "surname": "Martin", "full_name": "Jean Martin", "sex": "M"},
    })
    write_json_atomic(ws / "data" / "events" / "by-volume" / "insee_sirene.json", {})
    write_json_atomic(ws / "data" / "events" / "by-volume" / "fam_notes.json", {})
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_pub_sole", "volume_id": "insee_sirene", "kind": "other",
            "title": "Jean Martin, boulangerie (radiée en 1984)",
            "summary": "Entreprise individuelle.",
            "extra": {"sole_trader": True, "kind": "entrepreneur_individuel", "siren": "770000123", "trade": "Boulangerie", "to": "1984-06-15"},
        },
        "events": [{
            "id": "ev_pub_sole", "kind": "occupation", "status": "accepted",
            "date": {"precision": "unknown", "year_end": 1984},
            "participants": [{"person_id": "I_JEAN", "role": "principal", "occupation": "Boulangerie"}],
        }],
    })
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_priv_sole", "volume_id": "insee_sirene", "kind": "other", "private": True,
            "title": "Living sole trader",
            "summary": "Secret details.",
            "extra": {
                "sole_trader": True,
                "kind": "entrepreneur_individuel",
                "siren": "770000124",
                "trade": "Menuiserie",
                "address": "12 Rue Secrète",
                "from": "2020-01-10",
                "to": "2024-05-01",
            },
        },
        "events": [{
            "id": "ev_priv_sole", "kind": "occupation", "status": "accepted",
            "date": {"iso": "2020", "year": 2020, "precision": "year"},
            "participants": [{"person_id": "I_JEAN", "role": "principal"}],
        }],
    })
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_unpub_sole", "volume_id": "fam_notes", "kind": "other",
            "title": "Unpublished sole trader note",
            "summary": "Private family note.",
            "extra": {"sole_trader": True, "kind": "entrepreneur_individuel", "siren": "770000125", "trade": "Menuiserie"},
        },
        "events": [{
            "id": "ev_unpub_sole", "kind": "occupation", "status": "accepted",
            "date": {"iso": "2021", "year": 2021, "precision": "year"},
            "participants": [{"person_id": "I_JEAN", "role": "principal"}],
        }],
    })
    apply_record_bundle(str(ws), {
        "record": {
            "id": "rec_priv_other", "volume_id": "insee_sirene", "kind": "other", "private": True,
            "title": "Private non-sole record",
            "summary": "Secret non-sole summary.",
            "extra": {"note": "Keep private"},
        },
        "events": [{
            "id": "ev_priv_other", "kind": "other", "status": "accepted",
            "date": {"iso": "2022", "year": 2022, "precision": "year"},
            "participants": [{"person_id": "I_JEAN", "role": "principal"}],
        }],
    })
    sync_db(str(ws))
    db_path = default_db_path(str(ws))
    con = sqlite3.connect(db_path)
    try:
        pub_ex, pub_priv = con.execute("SELECT extra_json, private FROM records WHERE id='rec_pub_sole'").fetchone()
        priv_ex, priv_priv, priv_sum = con.execute("SELECT extra_json, private, summary FROM records WHERE id='rec_priv_sole'").fetchone()
        priv_stash_ex, priv_stash_sum = con.execute("SELECT extra_json, summary FROM private_record_texts WHERE record_id='rec_priv_sole'").fetchone()
        unpub_ex, unpub_priv = con.execute("SELECT extra_json, private FROM records WHERE id='rec_unpub_sole'").fetchone()
        other_ex, other_priv = con.execute("SELECT extra_json, private FROM records WHERE id='rec_priv_other'").fetchone()

        assert pub_priv == 0 and json.loads(pub_ex)["siren"] == "770000123"
        assert priv_priv == 1 and priv_sum == ""
        assert json.loads(priv_ex) == {
            "kind": "entrepreneur_individuel",
            "siren": "770000124",
            "sole_trader": True,
            "trade": "Menuiserie",
        }
        assert json.loads(priv_stash_ex)["address"] == "12 Rue Secrète"
        assert priv_stash_sum == "Secret details."
        assert unpub_priv == 1 and json.loads(unpub_ex) == {}
        assert other_priv == 1 and json.loads(other_ex) == {}
    finally:
        con.close()

    if shutil.which("node"):
        web_db = Path(__file__).resolve().parent.parent / "engine" / "web" / "src" / "lib" / "db.ts"
        js = (
            f"import assert from 'node:assert/strict';"
            f"import {{ getRecordPage }} from {json.dumps(str(web_db))};"
            f"const pub = getRecordPage('rec_pub_sole', {json.dumps(db_path)});"
            f"assert.equal(pub.soleTrader.trade, 'Boulangerie');"
            f"assert.equal(pub.soleTrader.identifier_formatted, 'SIREN 770 000 123');"
            f"assert.equal(pub.events[0].year_end, 1984);"
            f"const priv = getRecordPage('rec_priv_sole', {json.dumps(db_path)});"
            f"assert.equal(priv.record.summary, '');"
            f"assert.equal(priv.soleTrader.trade, 'Menuiserie');"
            f"assert.equal(priv.soleTrader.identifier_formatted, 'SIREN 770 000 124');"
            f"const unpub = getRecordPage('rec_unpub_sole', {json.dumps(db_path)});"
            f"assert.equal(unpub.soleTrader, null);"
            f"const other = getRecordPage('rec_priv_other', {json.dumps(db_path)});"
            f"assert.equal(other.soleTrader, null);"
        )
        res = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True)
        assert res.returncode == 0, f"Node integration check failed: {res.stderr}"

