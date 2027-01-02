"""Census years per country: a missing census year follows the census calendar of the country (and region) the
person's place belonged to in that year, from engine/ontology/census_years.json."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.adapters.fr.tables_decennales import FR_CENSUS_YEARS
from engine.core.coverage import CZ_CENSUS_YEARS, PlaceCatalogue, census_calendar, worklist_rows

SNAPSHOT = {"sources": {"FS-1": []}}

ROWS = [
    {"id": "pl_hill", "name": "Upper Hill", "country": "CZ"},
    {"id": "pl_prairie", "name": "Prairie Town", "country": "US"},
    {"id": "pl_alp", "name": "Alpine Village", "country": "FR", "admin_code": "73999"},
    {"id": "pl_alp2", "name": "Snow Pass", "country": "FR", "departement": "Savoie"},
    {"id": "pl_vale", "name": "Green Vale", "country": "FR", "admin_code": "38999"},
    {"id": "pl_moor", "name": "Grey Moor", "country": "DE"},
]


def person(**values):
    result = {"name": "Anna", "gid": "I1", "fs": "FS-1", "birth": ["", ""], "death": ["", ""],
              "resi": ["", ""], "parents": [], "children": [], "spouses": [], "records": []}
    result.update(values)
    return result


def row_for(p, override=None):
    return worklist_rows({"I1": p}, [], SNAPSHOT, {}, census_years_override=override, places=PlaceCatalogue(ROWS))[0]


def years(pairs):
    return [y for y, *_ in pairs]


def test_calendar_file_matches_the_existing_lists():
    cal = census_calendar()
    assert tuple(cal["CZ"]["years"]) == CZ_CENSUS_YEARS
    assert cal["FR"]["years"] == FR_CENSUS_YEARS


def test_us_place_uses_us_census_years_and_reports_1890_as_lost():
    row = row_for(person(by=1865, birth=["1865", "Prairie Town"], death=["1925", "Prairie Town"],
                         resi=["1890", "Prairie Town"]))
    assert years(row["scitani_chybi"]) == [1870, 1880, 1900, 1910, 1920]
    assert years(row["census_not_online"]) == [1890]


def test_emigrant_switches_calendar_with_the_place():
    row = row_for(person(by=1860, birth=["1860", "Upper Hill"], death=["1915", "Prairie Town"]))
    missing = {y: where for y, where in row["scitani_chybi"]}
    assert missing[1869] == "Upper Hill (rodiště)"
    assert 1870 not in missing                       # placed in a Czech village, which had no 1870 census
    assert missing[1880] == "obec neznámá"           # no known place: the workspace list applies
    assert missing[1910] == "Prairie Town (místo úmrtí)"
    assert 1921 not in missing


def test_savoy_before_1861_uses_the_sardinian_census():
    fr = FR_CENSUS_YEARS
    for place in ("Alpine Village", "Snow Pass"):
        row = row_for(person(by=1840, birth=["1840", place], death=["1868", place], resi=["1855", place]), fr)
        assert years(row["scitani_chybi"]) == [1848, 1858, 1861, 1866], place


def test_other_french_place_keeps_the_five_year_census():
    row = row_for(person(by=1840, birth=["1840", "Green Vale"], death=["1868", "Green Vale"],
                         resi=["1855", "Green Vale"]), FR_CENSUS_YEARS)
    assert years(row["scitani_chybi"]) == [1841, 1846, 1851, 1856, 1861, 1866]


def test_country_without_a_calendar_keeps_the_workspace_list():
    row = row_for(person(by=1885, birth=["1885", "Grey Moor"], death=["1899", "Grey Moor"]))
    assert years(row["scitani_chybi"]) == [1890]


def test_catalogue_from_db_reads_country_and_region(tmp_path):
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE places (id TEXT, name TEXT, country TEXT, admin_code TEXT, aliases_json TEXT, "
                "historical_names_json TEXT, extra_json TEXT)")
    con.execute("CREATE TABLE volumes (extra_json TEXT)")
    con.execute("INSERT INTO places VALUES ('pl_a', 'Snow Pass', 'FR', NULL, '[]', '[]', "
                "'{\"departement\": \"Savoie\"}')")
    cat = PlaceCatalogue.from_db(con)
    assert cat.census_rule("pl_a", 1858) == ({1838, 1848, 1858}, set())
    assert 1861 in cat.census_rule("pl_a", 1861)[0]


def test_logged_search_wins_over_a_lost_census_year():
    p = person(by=1885, birth=["1885", "Prairie Town"], death=["1895", "Prairie Town"])
    searches = {"I1": [{"year": 1890, "place_id": "pl_prairie", "place": "Prairie Town", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=PlaceCatalogue(ROWS), searches=searches)[0]
    assert [y for y, _, _ in row["census_searched"]] == [1890] and row["census_not_online"] == []
