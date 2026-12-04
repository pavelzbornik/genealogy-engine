"""Tests for generic GEDCOM 5.5/5.5.1 importer (engine/core/import_gedcom.py)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.audit import run_audit
from engine.core.db import connect_db, default_db_path
from engine.core.import_gedcom import import_gedcom_to_workspace
from engine.core.scaffold import init_workspace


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
