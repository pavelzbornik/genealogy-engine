"""Exercise local open-data readers with invented rows and real database files."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.adapters.cz.open_data import search_cz_open_data
from engine.adapters.fr.insee import search_parquet
from engine.adapters.fr.open_data import search_fr_open_data


def test_czech_duckdb_members_and_donations(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    with duckdb.connect(str(tmp_path / "od_psp.duckdb")) as con:
        con.execute("CREATE SCHEMA psp")
        con.execute("""
            CREATE TABLE psp.poslanci_osoby AS
            SELECT 7 AS id_osoba, 'Otto Lantor' AS jmeno_prijmeni, DATE '1910-01-03' AS narozeni,
                   'M' AS pohlavi, DATE '1974-04-04' AS umrti
        """)
    with duckdb.connect(str(tmp_path / "od_udhpsh.duckdb")) as con:
        con.execute("CREATE SCHEMA udhpsh")
        con.execute("""
            CREATE TABLE udhpsh.penizefo AS
            SELECT 2017 AS rok, '01234567' AS ico_prijemce, recipient AS nazev_prijemce,
                   DATE '2017-01-04' AS datum, donor AS jmeno_prijmeni, DATE '1953-02-02' AS datum_narozeni,
                   'Hillford' AS adresa_mesto, 876543 AS castka
            FROM (VALUES ('Emil Lantor', 'Hillford Party'), ('Jan Lantor', NULL)) AS t(donor, recipient)
        """)
    report = search_cz_open_data(tmp_path, ["Lantor"], datasets=["psp", "udhpsh"])
    assert report["counts_by_dataset"] == {"psp": 1, "udhpsh": 2}
    rows = {r["given_name"]: r for r in report["entries"]}
    assert rows["Otto"]["death_date"] == "1974-04-04"
    assert rows["Emil"]["sensitive_category"] == "party"
    assert rows["Jan"]["private"] is True
    assert "876543" not in json.dumps(report)


def test_sirene_parquet_requires_opt_in_and_public_status_for_each_table(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    directory = tmp_path / "sirene"
    directory.mkdir()
    with duckdb.connect() as con:
        con.execute("""
            COPY (SELECT siren, status AS statutDiffusionUniteLegale, '1000' AS categorieJuridiqueUniteLegale,
                         '2010-03-04' AS dateCreationUniteLegale, 'F' AS sexeUniteLegale,
                         given_name AS prenom1UniteLegale, '' AS prenomUsuelUniteLegale,
                         'LANTOR' AS nomUniteLegale, '' AS nomUsageUniteLegale,
                         '' AS denominationUniteLegale, 'AA' AS activitePrincipaleUniteLegale
                  FROM (VALUES ('111111111', 'O', 'Ada'), ('222222222', 'P', 'Bea'),
                               ('333333333', 'O', 'Ida')) AS t(siren, status, given_name))
            TO ? (FORMAT PARQUET)
        """, [str(directory / "StockUniteLegale.parquet")])
        con.execute("""
            COPY (SELECT siren, true AS etablissementSiege, status AS statutDiffusionEtablissement,
                         '00001' AS codeCommuneEtablissement, town AS libelleCommuneEtablissement,
                         'Willow Lane' AS libelleVoieEtablissement
                  FROM (VALUES ('111111111', 'O', 'Eastmere'), ('333333333', 'P', 'Westmere'))
                  AS t(siren, status, town))
            TO ? (FORMAT PARQUET)
        """, [str(directory / "StockEtablissement.parquet")])
    assert search_fr_open_data(tmp_path, ["Lantor"])["entries"] == []
    report = search_fr_open_data(tmp_path, ["Lantor"], include_sirene=True)
    assert report["excluded_non_diffusible"] == 1
    assert {r["given_name"]: r["municipality"] for r in report["entries"]} == {"Ada": "Eastmere", "Ida": ""}
    for hidden in ("Bea", "222222222", "Westmere", "Willow Lane"):
        assert hidden not in json.dumps(report)


def test_insee_pyarrow_fallback_honours_both_opposition_sources(tmp_path, monkeypatch):
    arrow = pytest.importorskip("pyarrow")
    parquet = pytest.importorskip("pyarrow.parquet")
    path = tmp_path / "deces.parquet"
    parquet.write_table(arrow.table({
        "nom": ["LANTOR"] * 3, "prenoms": ["Ada", "Bea", "Ida"],
        "date_deces": ["20170216"] * 3, "code_insee_deces": ["00001"] * 3,
        "numero_acte_deces": ["001", "002", "003"], "opposition": [False, True, False],
    }), path)
    csv = tmp_path / "opposition.csv"
    csv.write_text("date;code;act\n20170216;00001;1\n", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "duckdb", None)
    result = search_parquet(path, ["Lantor"], opposition_path=csv)
    assert result["excluded_opposition"] == 2
    assert [r["given_name"] for r in result["rows"]] == ["Ida"]
