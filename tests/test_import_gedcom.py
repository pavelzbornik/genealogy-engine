"""Tests for generic GEDCOM 5.5/5.5.1 importer (engine/core/import_gedcom.py)."""
from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.audit import run_audit
from engine.core.db import connect_db, default_db_path
from engine.core.export_gedcom import export_gedcom
from engine.core.import_gedcom import _parse_ged_date, import_gedcom_to_workspace, parse_gedcom
from engine.core.scaffold import init_workspace


@pytest.mark.parametrize("text, calendar", [
    ("@#DJULIAN@ 5 FEB 1700", "julian"),
    ("ABT @#DJULIAN@  5 FEB 1700", "julian"),
    ("5 FEB 1750/51", "gregorian"),
    ("1699/00", "gregorian"),
    ("BEF FEB 1750/1751", "gregorian"),
])
def test_ambiguous_dates_keep_the_whole_reading_without_a_gregorian_year(text, calendar):
    assert _parse_ged_date(text) == {
        "iso": None, "year": None, "month": None, "day": None, "precision": "unknown",
        "orig_calendar": calendar, "orig_text": text,
    }


def test_import_keeps_text_only_dates_on_individuals_and_families(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="Tree", locale="en", root_name="Ada Moss", build_db=False)
    ged = tmp_path / "dates.ged"
    ged.write_text("0 HEAD\n0 @I1@ INDI\n1 NAME Ada /Moss/\n1 BIRT\n2 DATE @#DJULIAN@ 5 FEB 1700\n"
                   "1 RESI\n2 DATE @#DJULIAN@ 1751 private words\n"
                   "1 DEAT\n2 DATE @#DGREGORIAN@ 6 MAR 1780\n1 FAMS @F1@\n"
                   "0 @I2@ INDI\n1 NAME Jon /Reed/\n1 FAMS @F1@\n"
                   "0 @F1@ FAM\n1 HUSB @I2@\n1 WIFE @I1@\n1 MARR\n2 DATE 5 FEB 1750/51\n0 TRLR\n",
                   encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Ada Moss")
    dates = {ev["kind"]: ev["date"] for path in (ws / "data/events").rglob("*.json")
             for ev in json.loads(path.read_text(encoding="utf-8")).values()}
    assert dates["birth"]["orig_text"] == "@#DJULIAN@ 5 FEB 1700"
    assert dates["marriage"]["orig_text"] == "5 FEB 1750/51"
    assert dates["death"]["iso"] == "1780-03-06"
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rows = con.execute("SELECT kind, orig_date, date_iso, year, precision FROM events WHERE kind IN ('birth', 'marriage')")
        assert {tuple(row) for row in rows} == {
            ("birth", "@#DJULIAN@ 5 FEB 1700", None, None, "unknown"),
            ("marriage", "5 FEB 1750/51", None, None, "unknown"),
        }
        exported = export_gedcom(con, privacy="full")
        assert "private words" not in exported
        assert "2 DATE 6 MAR 1780" in exported
        ged.write_text(exported, encoding="utf-8")
        tree = parse_gedcom(str(ged))
        for group, kind in (("individuals", "birth"), ("families", "marriage")):
            event, = [e for obj in tree[group].values() for e in obj["events"] if e["kind"] == kind]
            assert event["date"] == dates[kind]
    finally:
        con.close()


@pytest.mark.parametrize("date, residence", [
    ("@#DJULIAN@ 5 FEB 2001", ""),
    ("5 FEB 2001/02", ""),
    ("31 DEC {cutoff}/{next_year}", ""),
    ("ABT @#DJULIAN@ {rough}", ""),
    ("AFT @#DJULIAN@ 1900", "1 RESI\n2 DATE 2001\n"),
])
def test_text_only_birth_still_masks_the_person_and_undated_partner(tmp_path, date, residence):
    cutoff = datetime.date.today().year - 100
    date = date.format(cutoff=cutoff, next_year=cutoff + 1, rough=cutoff - 5)
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="Tree", locale="en", root_name="Ada Moss", build_db=False)
    ged = tmp_path / "dates.ged"
    ged.write_text(f"0 HEAD\n0 @I1@ INDI\n1 NAME Ada /Moss/\n1 SEX F\n1 BIRT\n2 DATE {date}\n{residence}1 FAMS @F1@\n"
                   "0 @I2@ INDI\n1 NAME Jon /Reed/\n1 SEX M\n1 FAMS @F1@\n"
                   "0 @F1@ FAM\n1 HUSB @I2@\n1 WIFE @I1@\n0 TRLR\n", encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Ada Moss")
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rows = con.execute("SELECT birth_year, is_living FROM person_computed")
        assert [tuple(row) for row in rows] == [(None, 1), (None, 1)]
        for profile in ("web", "private"):
            shared = export_gedcom(con, privacy=profile)
            assert "Moss" not in shared and "Reed" not in shared and date not in shared
        assert f"2 DATE {date}" in export_gedcom(con, privacy="full")
    finally:
        con.close()


def test_import_french_geneanet_gedcom_parses_insee_deat_y_and_republican_dates(tmp_path: Path):
    ws = tmp_path / "fr_ws"
    init_workspace(
        str(ws),
        project_id="famille-martin",
        name="Famille Martin",
        locale="fr",
        root_name="Probant",
        build_db=False,
    )

    ged = tmp_path / "sample.ged"
    ged.write_text(
        "\n".join([
            "0 HEAD",
            "1 SOUR Geneanet",
            "1 CHAR UTF-8",
            "0 @I1@ INDI",
            "1 NAME Claire /MARTIN/",
            "1 SEX F",
            "1 BIRT",
            "2 DATE 1990",
            "1 FAMC @F1@",
            "0 @I2@ INDI",
            "1 NAME Jean /MARTIN/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 1955",
            "2 PLAC Goncelin, 38181, Isère, Rhône-Alpes, France",
            "1 DEAT Y",
            "1 OCCU Cultivateur",
            "1 FAMC @F2@",
            "1 FAMS @F1@",
            "0 @I3@ INDI",
            "1 NAME Marie /DUPONT/",
            "1 SEX F",
            "1 BIRT",
            "2 DATE 1958",
            "1 FAMS @F1@",
            "0 @I4@ INDI",
            "1 NAME Pierre /MARTIN/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE @#DFRENCH R@ 14 NIVO 7",
            "1 DEAT",
            "2 DATE 1865",
            "1 FAMS @F2@",
            "0 @I5@ INDI",
            "1 NAME Jeanne /REVOL/",
            "1 SEX F",
            "1 BIRT",
            "2 DATE 1805",
            "1 DEAT",
            "2 DATE 1872",
            "1 FAMS @F2@",
            "0 @F1@ FAM",
            "1 HUSB @I2@",
            "1 WIFE @I3@",
            "1 CHIL @I1@",
            "1 MARR",
            "2 DATE 1985",
            "2 PLAC Laval, 38206, Isère, Rhône-Alpes, France",
            "0 @F2@ FAM",
            "1 HUSB @I4@",
            "1 WIFE @I5@",
            "1 CHIL @I2@",
            "0 TRLR",
        ]),
        encoding="utf-8",
    )

    res = import_gedcom_to_workspace(str(ged), str(ws), root_person="Claire Martin")
    assert res["root_person_id"] == "I1"
    assert res["counts"]["persons"] == 5
    assert res["counts"]["direct_ancestors"] == 5
    assert res["counts"]["places"] == 2

    places = json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))
    assert places["pl_goncelin"]["admin_code"] == "38181"
    assert places["pl_goncelin"]["country"] == "FR"

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        # DEAT Y must force is_living = 0 even for someone born in 1955!
        jean = con.execute("SELECT is_living FROM person_computed WHERE person_id = 'I2'").fetchone()
        assert jean["is_living"] == 0
        # French Republican date converted cleanly
        pierre = con.execute("SELECT birth_date FROM person_computed WHERE person_id = 'I4'").fetchone()
        assert pierre["birth_date"] == "1799-01-03"
        # Links audit passes with 0 errors
        audit = run_audit(con, root=str(ws), sections=["links", "graph"])
        assert audit["summary"]["error"] == 0
    finally:
        con.close()


def test_reimporting_masked_gedcom_never_overwrites_real_names(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="famille-martin", name="Famille Martin", locale="fr",
                   root_name="Claire Martin", build_db=False)
    full_ged = tmp_path / "full.ged"
    full_ged.write_text(
        "\n".join([
            "0 HEAD",
            "1 GEDC",
            "2 VERS 5.5.1",
            "1 CHAR UTF-8",
            "0 @I1@ INDI",
            "1 NAME Claire /Martin/",
            "1 SEX F",
            "1 BIRT",
            "2 DATE 1990",
            "1 FAMC @F1@",
            "0 @I2@ INDI",
            "1 NAME Jean /Martin/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 1920",
            "1 DEAT",
            "2 DATE 1988",
            "1 FAMS @F1@",
            "0 @F1@ FAM",
            "1 HUSB @I2@",
            "1 CHIL @I1@",
            "0 TRLR",
        ]),
        encoding="utf-8",
    )
    import_gedcom_to_workspace(str(full_ged), str(ws), root_person="Claire Martin")

    # Export masked web GEDCOM
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        masked_text = export_gedcom(con, privacy="web")
    finally:
        con.close()
    assert "Personne vivante" in masked_text
    assert "Claire" not in masked_text

    masked_ged = tmp_path / "masked.ged"
    masked_ged.write_text(masked_text, encoding="utf-8")

    # Both replacing and merging a masked GEDCOM into an existing workspace must be refused without changing anything.
    with pytest.raises(ValueError, match="masked"):
        import_gedcom_to_workspace(str(masked_ged), str(ws), replace_existing=True)
    with pytest.raises(ValueError, match="masked"):
        import_gedcom_to_workspace(str(masked_ged), str(ws), replace_existing=False)

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        claire = con.execute(
            "SELECT p.given_name, p.surname, pc.is_living, pc.birth_year "
            "FROM persons p JOIN person_computed pc ON pc.person_id = p.id WHERE p.id='I1'"
        ).fetchone()
        assert (claire["given_name"], claire["surname"], claire["is_living"], claire["birth_year"]) == (
            "Claire", "Martin", 1, 1990
        )
        assert con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3
    finally:
        con.close()

    # Importing a masked GEDCOM into a brand-new workspace succeeds and keeps the masked entry as living.
    fresh = tmp_path / "fresh"
    init_workspace(str(fresh), project_id="fresh", name="Fresh", locale="fr", root_name="Probant", build_db=False)
    import_gedcom_to_workspace(str(masked_ged), str(fresh))
    con = connect_db(default_db_path(str(fresh)), read_only=True)
    try:
        row = con.execute("SELECT pc.is_living FROM person_computed pc WHERE pc.person_id='I1'").fetchone()
        assert row["is_living"] == 1
    finally:
        con.close()
