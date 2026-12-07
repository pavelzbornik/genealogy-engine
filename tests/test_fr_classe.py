"""Tests for the conscription-class helper (`fr classe`). Places and names are synthetic."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.fr.francearchives import conscription_class, departement_of


def test_class_is_birth_year_plus_twenty_in_france():
    res = conscription_class(born=1911)
    assert res["classes"] == [1931] and res["country"] == "fr"
    assert "1931" in res["series"][0] and "département" in res["series"][0]


def test_italian_class_is_the_birth_year_and_points_to_district_of_birth():
    res = conscription_class(born=1890, country="it")
    assert res["classes"] == [1890]   # classe di leva = birth year ("ragazzi del '99" were born in 1899)
    assert any("distretto militare" in s for s in res["series"])
    assert any("liste di leva" in s.lower() for s in res["series"])


def test_stated_age_gives_two_possible_classes():
    res = conscription_class(age=30, on="1941-06-09")
    assert res["birth_window"] == {"from": "1910-06-10", "to": "1911-06-09"}
    assert res["classes"] == [1930, 1931]


def test_place_sets_country_and_departement():
    res = conscription_class(born=1900, place={"id": "pl_x", "name": "Villeneuve", "country": "FR",
                                               "admin_code": "69123"})
    assert res["place"]["departement"] == "69"
    assert any("69" in s for s in res["series"])
    res = conscription_class(born=1900, place={"id": "pl_y", "name": "Paese", "country": "IT", "admin_code": "001272"})
    assert res["country"] == "it" and res["place"]["departement"] is None   # ISTAT code, not INSEE


def test_other_countries_are_refused():
    with pytest.raises(ValueError, match="CZ"):
        conscription_class(born=1880, place={"id": "pl_z", "name": "Vesnice", "country": "CZ", "admin_code": "555"})


def test_two_birth_years_give_each_note_once():
    res = conscription_class(age=20, on="1916-06-01")
    assert len(res["notes"]) == len(set(res["notes"]))


def test_departement_of_insee_codes():
    assert departement_of("38006") == "38"
    assert departement_of("2A004") == "2A"
    assert departement_of("97105") == "971"
    assert departement_of("") is None and departement_of(None) is None


def test_needs_a_birth_year_or_an_age_but_not_both():
    with pytest.raises(ValueError):
        conscription_class()
    with pytest.raises(ValueError):
        conscription_class(age=30)
    with pytest.raises(ValueError, match="not both"):
        conscription_class(born=1911, age=30, on="1941-06-09")


def test_cli_with_workspace_place(tmp_path, capsys):
    from engine.__main__ import main
    from engine.core.scaffold import init_workspace
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Exemplar", root_sex="M")
    places = ws / "data" / "places.json"
    places.write_text(json.dumps({"pl_test": {"id": "pl_test", "name": "Villeneuve-sur-Test", "country": "FR",
                                              "admin_code": "38999", "departement": "Isère"}}), encoding="utf-8")
    assert main(["--root", str(ws), "fr", "classe", "--born", "1911", "--place", "pl_test"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["classes"] == [1931] and out["place"]["departement"] == "38"
    assert main(["--root", str(ws), "fr", "classe", "--born", "1911", "--place", "pl_missing"]) == 2
    assert "pl_missing" in capsys.readouterr().err


def test_foreign_place_with_french_rules_gets_no_departement():
    res = conscription_class(born=1890, country="fr",
                             place={"id": "pl_y", "name": "Paese", "country": "IT", "admin_code": "001272"})
    assert res["classes"] == [1910] and res["place"]["departement"] is None
    assert "département 00" not in " ".join(res["series"])
