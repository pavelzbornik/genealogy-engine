"""Census states in the coverage worklist (read, searched with no result, not online, missing) and places
normalised through the workspace place catalogue (aliases, declension patterns, house numbers)."""
from __future__ import annotations

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core import writer
from engine.core.calendars import parse_date
from engine.core.coverage import (PlaceCatalogue, build_coverage, diff_coverage, filter_coverage_queue,
                                  format_coverage_markdown, worklist_rows)
from engine.core.db import connect_db, sync_db
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

from test_engine_bridges import _seed_family

SNAPSHOT = {"sources": {"FS-1": []}}

CATALOGUE_ROWS = [
    {"id": "pl_upper", "name": "Upper Hill", "aliases": ["Oberberg"], "historical_names": [{"name": "Hillam"}],
     "declension_re": "Upper Hill[su]?|Ober-?berg(?:e|s)?"},
    {"id": "pl_lower", "name": "Lower Brook", "aliases": [], "historical_names": []},
]


def person(**values):
    result = {"name": "Anna", "gid": "I1", "fs": "FS-1", "birth": ["", ""], "death": ["", ""],
              "resi": ["", ""], "parents": [], "children": [], "spouses": [], "records": []}
    result.update(values)
    return result


def catalogue(rows=CATALOGUE_ROWS):
    return PlaceCatalogue(rows)


# ---- place catalogue ----

@pytest.mark.parametrize("text", ["Upper Hill", "upper hill", "Oberberg", "Hillam", "Upper Hill čp. 12",
                                  "Upper Hill 48, Some District", "Upper Hill/ Oberberg", "Oberberge", "Ober-berg"])
def test_catalogue_resolves_names_aliases_and_house_numbers(text):
    assert catalogue().resolve(text) == "pl_upper"


def test_catalogue_leaves_unknown_and_ambiguous_text_unresolved():
    rows = CATALOGUE_ROWS + [{"id": "pl_dup", "name": "Twin", "aliases": []},
                             {"id": "pl_dup2", "name": "Twin", "aliases": []}]
    cat = catalogue(rows)
    assert cat.resolve("Nowhere") is None
    assert cat.resolve("Twin") is None
    assert cat.resolve("") is None


def test_catalogue_query_names_cover_every_alias():
    names = catalogue().query_names("Oberberg")
    assert {"upper hill", "oberberg", "hillam"} <= names


# ---- worklist_rows: places ----

def test_missing_census_uses_canonical_place_name():
    p = person(by=1895, birth=["1895", "Oberberg 12"])
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue())[0]
    assert [1900, "Upper Hill (rodiště)"] in [list(x) for x in row["scitani_chybi"]]
    assert any(k == 3 and "Upper Hill" in text and "Oberberg" not in text for k, text in row["kroky"])


def test_unresolved_place_text_stays_as_it_is():
    p = person(by=1895, birth=["1895", "Nowhere 3"])
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue())[0]
    assert [1900, "Nowhere (rodiště)"] in [list(x) for x in row["scitani_chybi"]]


# ---- worklist_rows: census states ----

def test_searched_census_leaves_the_missing_list_and_step_three():
    p = person(by=1895, birth=["1895", "Oberberg"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_upper", "place": "Upper Hill", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), searches=searches)[0]
    assert [list(x) for x in row["census_searched"]] == [[1900, "Upper Hill (rodiště)", "L1"]]
    assert 1900 not in [y for y, _ in row["scitani_chybi"]]
    assert all(k != 3 for k, _ in row["kroky"])


def test_search_in_another_place_does_not_count():
    p = person(by=1895, birth=["1895", "Oberberg"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_lower", "place": "Lower Brook", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), searches=searches)[0]
    assert row["census_searched"] == []
    assert 1900 in [y for y, _ in row["scitani_chybi"]]


def test_search_without_place_counts_for_that_year():
    p = person(by=1895, birth=["1895", "Oberberg"])
    searches = {"I1": [{"year": 1900, "place_id": None, "place": "", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), searches=searches)[0]
    assert [y for y, _, _ in row["census_searched"]] == [1900]


def test_read_census_wins_over_a_search():
    records = [{"klic": "x_scitani_1900_1", "nazev": "Census 1900: Upper Hill 4", "druh": "S"}]
    p = person(by=1895, birth=["1895", "Oberberg"], records=["x_scitani_1900_1"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_upper", "place": "Upper Hill", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, records, SNAPSHOT, {}, places=catalogue(), searches=searches)[0]
    assert row["scitani_ctena"] == [1900] and row["census_searched"] == []


def test_census_not_online_is_reported_separately():
    rows = [dict(CATALOGUE_ROWS[0], census_not_online=[1900]), CATALOGUE_ROWS[1]]
    p = person(by=1895, birth=["1895", "Oberberg"])
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(rows))[0]
    assert [list(x) for x in row["census_not_online"]] == [[1900, "Upper Hill (rodiště)"]]
    assert 1900 not in [y for y, _ in row["scitani_chybi"]]


def test_census_not_online_true_covers_every_year():
    rows = [dict(CATALOGUE_ROWS[0], census_not_online=True), CATALOGUE_ROWS[1]]
    p = person(by=1885, birth=["1885", "Oberberg"])
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(rows))[0]
    assert [y for y, _ in row["census_not_online"]] == [1890]


def test_worklist_without_catalogue_or_searches_keeps_old_shape():
    p = person(by=1895, birth=["1895", "Horní Lhota 4"])
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {})[0]
    assert [list(x) for x in row["scitani_chybi"]][0] == [1900, "Horní Lhota (rodiště)"]
    assert row["census_searched"] == [] and row["census_not_online"] == []


# ---- filter, markdown, diff ----

def _rows():
    p = person(by=1895, birth=["1895", "Oberberg"])
    q = person(name="Bob", gid="I2", by=1895, birth=["1895", "Lower Brook"])
    searches = {"I2": [{"year": 1900, "place_id": "pl_lower", "place": "Lower Brook", "log_id": "L7"}]}
    return worklist_rows({"I1": p, "I2": q}, [], SNAPSHOT, {}, places=catalogue(), searches=searches)


@pytest.mark.parametrize("query", ["Oberberg", "Upper Hill", "Hillam", "Oberberge"])
def test_place_filter_matches_any_alias(query):
    rows = filter_coverage_queue(_rows(), place=query, places=catalogue())
    assert [r["name"] for r in rows] == ["Anna"]


def test_place_filter_matches_searched_census_places():
    rows = filter_coverage_queue(_rows(), place="Lower Brook", places=catalogue())
    assert [r["name"] for r in rows] == ["Bob"]


def test_place_filter_without_catalogue_is_a_substring_match():
    assert [r["name"] for r in filter_coverage_queue(_rows(), place="upper")] == ["Anna"]


def test_markdown_shows_census_states():
    text = format_coverage_markdown({"summary": {}, "queue": _rows()})
    assert "Census" in text
    assert "missing 1900" in text
    assert "searched 1900 (L7)" in text


def test_diff_with_old_snapshot_without_new_keys():
    before = [{"id": "I1", "gid": "I1", "name": "Anna", "zaznamy": 0, "zapisy": [], "fs": "FS-1",
               "kroky": [[3, "census"]], "scitani_chybi": [[1900, "Upper Hill"], [1910, "Upper Hill"]]}]
    after = {"queue": [{"id": "I1", "gid": "I1", "name": "Anna", "zaznamy": 0, "zapisy": [], "fs": "FS-1",
                        "kroky": [[3, "census"]], "scitani_chybi": [[1910, "Upper Hill"]],
                        "census_searched": [[1900, "Upper Hill", "L1"]], "census_not_online": []}]}
    result = diff_coverage(before, after)
    assert "Anna: sčítání 1900" in result["splnene_kroky"]
    assert diff_coverage({"queue": after["queue"]}, before)["nove_fs"] == []


# ---- end to end: log add with a census, then coverage ----

SEARCHED = [{"id": "I2", "role": "searched", "how": "id"}]


def _jan(root, db_path):
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1890 WHERE person_id='I2'")
        return next(r for r in build_coverage(con, root=root, snapshots="missing-*")["queue"]
                    if r["person_id"] == "I2")
    finally:
        con.close()


def _add_places(root, db_path, **extra):
    store = CanonicalStore(root)
    places = read_json(store.places_path(), {})
    places["pl_lhota"].update(extra)
    places["pl_brook"] = {"name": "Lower Brook", "country": "CZ"}
    write_json_atomic(store.places_path(), places)
    sync_db(root, db_path=db_path)


def test_logged_census_search_marks_year_searched(tmp_path):
    root, db_path = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "log_c1900", "text": "census", "persons": SEARCHED,
                                    "outcome": "not_found", "census": {"year": 1900, "place_id": "pl_lhota"}},
                             db_path=db_path)
    row = _jan(root, db_path)
    assert [y for y, _, log in row["census_searched"] if log == "log_c1900"] == [1900]
    years = [y for y, _ in row["scitani_chybi"]]
    assert 1900 not in years and 1890 in years


def test_limited_census_search_still_counts_as_missing(tmp_path):
    root, db_path = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "log_l", "text": "census", "persons": SEARCHED,
                                    "outcome": "limited", "census": {"year": 1900, "place_id": "pl_lhota"}},
                             db_path=db_path)
    row = _jan(root, db_path)
    assert row["census_searched"] == [] and 1900 in [y for y, _ in row["scitani_chybi"]]


def test_census_year_and_place_come_from_the_volume(tmp_path):
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    volumes = read_json(store.volumes_path(), {})
    volumes["v_census"] = {"archive": "Example Archive", "title": "Census 1890 Horní Lhota", "kind": "census",
                           "year": 1890, "place_id": "pl_lhota"}
    write_json_atomic(store.volumes_path(), volumes)
    writer.append_search_log(root, {"id": "log_v", "text": "census", "persons": SEARCHED, "volume_id": "v_census",
                                    "outcome": "not_found"}, db_path=db_path)
    row = _jan(root, db_path)
    assert [(y, log) for y, _, log in row["census_searched"]] == [(1890, "log_v")]


def test_census_place_text_resolves_to_place_id_on_write(tmp_path):
    root, db_path = _seed_family(tmp_path)
    _add_places(root, db_path, aliases=["Oberdorf"])
    writer.append_search_log(root, {"id": "log_t", "text": "census", "persons": SEARCHED, "outcome": "not_found",
                                    "census": {"year": 1900, "place": "Oberdorf"}}, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        census = json.loads(con.execute("SELECT census_json FROM search_log WHERE id='log_t'").fetchone()[0])
    finally:
        con.close()
    assert census == {"year": 1900, "place": "Oberdorf", "place_id": "pl_lhota"}


@pytest.mark.parametrize("census, message", [
    ({"place_id": "pl_lhota"}, "census year"),
    ({"year": "1900"}, "census year"),
    ({"year": 1900, "place_id": "pl_nowhere"}, "unknown census place_id"),
    ({"year": 1900, "where": "x"}, "unknown census field"),
    ("1900", "census must be an object"),
])
def test_bad_census_is_rejected(tmp_path, census, message):
    root, db_path = _seed_family(tmp_path)
    with pytest.raises(ValueError, match=message):
        writer.append_search_log(root, {"text": "census", "persons": SEARCHED, "outcome": "not_found",
                                        "census": census}, db_path=db_path)


def test_coverage_place_aliases_are_folded(tmp_path):
    root, db_path = _seed_family(tmp_path)
    _add_places(root, db_path, aliases=["Oberdorf"], census_not_online=[1890])
    folder = tmp_path / "data" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "coverage-legacy-vitals.json").write_text(
        json.dumps({"I2": {"birth": ["1890", "Oberdorf čp. 7"]}}), encoding="utf-8")
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1890, birth_place_id=NULL WHERE person_id='I2'")
        row = next(r for r in build_coverage(con, root=root, snapshots="missing-*")["queue"]
                   if r["person_id"] == "I2")
    finally:
        con.close()
    assert [1900, "Horní Lhota (rodiště)"] in [list(x) for x in row["scitani_chybi"]]
    assert [list(x) for x in row["census_not_online"]] == [[1890, "Horní Lhota (rodiště)"]]


def test_help_documents_census_format(capsys):
    from engine.__main__ import main
    for argv in (["coverage", "--help"], ["log", "add", "--help"]):
        with pytest.raises(SystemExit):
            main(argv)
    out = capsys.readouterr().out
    assert "census_searched" in out and "census_not_online" in out
    assert '"census": {"year": 1900' in out


def test_cli_place_filter_matches_alias(tmp_path, capsys):
    from engine.__main__ import main
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    events_path = os.path.join(store.data_dir, "events", "by-volume", "v1.json")
    events = read_json(events_path, {})
    events["ev_jan_b"]["date"] = parse_date("1895-09-07")
    write_json_atomic(events_path, events)
    folder = tmp_path / "data" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "coverage-legacy-vitals.json").write_text(
        json.dumps({"I2": {"birth": ["1895", "Horní Lhota 7"]}}), encoding="utf-8")
    _add_places(root, db_path, aliases=["Oberdorf"])
    args = ["--root", root, "--db", db_path, "coverage", "--json", "--snapshots", "missing-*"]
    assert main(args + ["--place", "Horní Lhota"]) == 0
    canonical = [r["person_id"] for r in json.loads(capsys.readouterr().out)["queue"]]
    assert "I2" in canonical
    assert main(args + ["--place", "Oberdorf"]) == 0
    assert [r["person_id"] for r in json.loads(capsys.readouterr().out)["queue"]] == canonical


def test_household_sheet_keeps_its_house_number_under_the_catalogue_name():
    records = [{"klic": "x_scitani_1900_1", "nazev": "Census 1900: Oberberg čp. 13", "druh": "S"}]
    people = {"I1": person(by=1895, parents=["I2"]),
              "I2": person(name="Jan", gid="I2", by=1860, records=["x_scitani_1900_1"])}
    row = next(r for r in worklist_rows(people, records, SNAPSHOT, {}, places=catalogue()) if r["id"] == "I1")
    assert [1900, "Upper Hill čp. 13 (domácnost Jan)"] in [list(x) for x in row["scitani_chybi"]]


# ---- review round 1 ----

DISAMBIGUATED = [
    {"id": "pl_a", "name": "Marsh (District A)", "aliases": ["Marsh, Northland"]},
    {"id": "pl_b", "name": "Marsh (District B)", "aliases": []},
    {"id": "pl_c1", "name": "Port 1", "aliases": []},
]


@pytest.mark.parametrize("text, pid", [("Marsh (District A)", "pl_a"), ("Marsh, Northland", "pl_a"),
                                       ("Marsh (District B)", "pl_b"), ("Port 1", "pl_c1")])
def test_full_catalogue_names_with_parens_commas_and_digits_resolve(text, pid):
    assert PlaceCatalogue(DISAMBIGUATED).resolve(text) == pid


def test_disambiguated_place_shows_its_full_name_and_not_a_doubled_number():
    cat = PlaceCatalogue(DISAMBIGUATED)
    row = worklist_rows({"I1": person(by=1895, birth=["1895", "Port 1"])}, [], SNAPSHOT, {}, places=cat)[0]
    assert [1900, "Port 1 (rodiště)"] in [list(x) for x in row["scitani_chybi"]]
    from engine.core.coverage import census_of
    assert census_of({"year": 1900, "place": "Port 1"}, None, cat)["place"] == "Port 1"
    records = [{"klic": "x_scitani_1900_1", "nazev": "Census 1900: Port 1", "druh": "S"}]
    people = {"I1": person(by=1895, parents=["I2"]),
              "I2": person(name="Jan", gid="I2", by=1860, records=["x_scitani_1900_1"])}
    row = next(r for r in worklist_rows(people, records, SNAPSHOT, {}, places=cat) if r["id"] == "I1")
    assert [1900, "Port 1 (domácnost Jan)"] in [list(x) for x in row["scitani_chybi"]]


def test_search_in_a_namesake_village_does_not_count():
    cat = PlaceCatalogue(DISAMBIGUATED)
    p = person(by=1895, birth=["1895", "Marsh (District A)"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_b", "place": "Marsh (District B)", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=cat, searches=searches)[0]
    assert row["census_searched"] == [] and 1900 in [y for y, _ in row["scitani_chybi"]]


def test_search_with_place_id_does_not_match_unresolved_text_of_the_same_stem():
    cat = PlaceCatalogue(DISAMBIGUATED)
    p = person(by=1895, birth=["1895", "Marsh"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_b", "place": "Marsh (District B)", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=cat, searches=searches)[0]
    assert row["census_searched"] == []


def test_ambiguous_exact_name_does_not_fall_through_to_a_declension_pattern():
    cat = PlaceCatalogue([{"id": "pl_1", "name": "Twin", "declension_re": "Twin[sy]?"},
                          {"id": "pl_2", "name": "Twin"}])
    assert cat.resolve("Twin") is None
    assert cat.resolve("Twins") == "pl_1"


def test_slash_text_naming_two_places_stays_unresolved():
    assert catalogue().resolve("Upper Hill / Lower Brook") is None


def test_logged_search_wins_over_not_online():
    rows = [dict(CATALOGUE_ROWS[0], census_not_online=[1900]), CATALOGUE_ROWS[1]]
    p = person(by=1895, birth=["1895", "Oberberg"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_upper", "place": "Upper Hill", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(rows), searches=searches)[0]
    assert [y for y, _, _ in row["census_searched"]] == [1900] and row["census_not_online"] == []


def test_census_volume_marked_offline_reports_not_online(tmp_path):
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    volumes = read_json(store.volumes_path(), {})
    volumes["v_off"] = {"archive": "Example Archive", "title": "Census 1900", "kind": "census", "year": 1900,
                        "place_id": "pl_lhota", "online": False}
    write_json_atomic(store.volumes_path(), volumes)
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        assert PlaceCatalogue.from_db(con).not_online("pl_lhota", 1900)
    finally:
        con.close()


def test_searched_census_without_a_place_hint_shows_the_catalogue_name():
    p = person(by=1885)
    searches = {"I1": [{"year": 1900, "place_id": "pl_upper", "place": "Upper Hill čp. 3", "log_id": "L1"}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), searches=searches)[0]
    assert [1900, "Upper Hill čp. 3", "L1"] in [list(x) for x in row["census_searched"]]


def test_census_of_canonicalises_the_place_text():
    from engine.core.coverage import census_of
    got = census_of({"year": 1900, "place": "Oberberg čp. 3", "place_id": "pl_upper"}, None, catalogue())
    assert got["place"] == "Upper Hill" and got["houses"] == ["3"]


@pytest.mark.parametrize("census", [{"year": 1900, "place": 123}, {"year": 1900, "place_id": ["pl_lhota"]}])
def test_non_string_census_place_is_a_value_error(tmp_path, census):
    root, db_path = _seed_family(tmp_path)
    with pytest.raises(ValueError, match="must be a string"):
        writer.append_search_log(root, {"text": "census", "persons": SEARCHED, "outcome": "not_found",
                                        "census": census}, db_path=db_path)


def test_found_elsewhere_counts_as_searched(tmp_path):
    root, db_path = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "log_fe", "text": "census", "persons": SEARCHED,
                                    "outcome": "found_elsewhere", "census": {"year": 1900, "place_id": "pl_lhota"}},
                             db_path=db_path)
    row = _jan(root, db_path)
    assert [y for y, _, _ in row["census_searched"]] == [1900]


# ---- house checks ----

def test_house_check_does_not_mark_the_whole_place_searched():
    p = person(by=1895, birth=["1895", "Oberberg"])
    searches = {"I1": [{"year": 1900, "place_id": "pl_upper", "place": "Upper Hill", "log_id": "L1",
                        "houses": ["14", "194"]}]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), searches=searches)[0]
    assert row["census_searched"] == []
    assert 1900 in [y for y, _ in row["scitani_chybi"]]


def test_houses_read_are_shown_next_to_a_missing_year():
    p = person(by=1895, birth=["1895", "Oberberg"])
    houses = {("pl_upper", 1900): ["14", "194"]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), houses=houses)[0]
    assert [list(x) for x in row["census_houses_read"]] == [[1900, "Upper Hill (rodiště)", ["14", "194"]]]


def test_houses_read_are_not_shown_for_an_unknown_place_or_another_year():
    p = person(by=1895, birth=["1895", "Nowhere"])
    houses = {("pl_upper", 1900): ["14"], ("pl_upper", 1910): ["2"]}
    row = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), houses=houses)[0]
    assert row["census_houses_read"] == []


def test_markdown_lists_houses_read():
    p = person(by=1895, birth=["1895", "Oberberg"])
    rows = worklist_rows({"I1": p}, [], SNAPSHOT, {}, places=catalogue(), houses={("pl_upper", 1900): ["14", "194"]})
    assert "houses read 1900: 14, 194" in format_coverage_markdown({"summary": {}, "queue": rows})


def test_house_numbers_come_from_census_records_and_house_checks(tmp_path):
    from engine.core.coverage import census_houses_read
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    write_json_atomic(store.record_shard_path("v1"), dict(read_json(store.record_shard_path("v1"), {}), **{
        "lhota_scitani_1900_cp13": {"id": "lhota_scitani_1900_cp13", "volume_id": "v1", "kind": "census",
                                    "title": "Sčítání 1900: Horní Lhota čp. 13"}}))
    sync_db(root, db_path=db_path)
    writer.append_search_log(root, {"id": "log_h", "text": "houses checked",
                                    "census": {"year": 1900, "place_id": "pl_lhota", "houses": ["2", "40"]}},
                             db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        got = census_houses_read(con, PlaceCatalogue.from_db(con))
    finally:
        con.close()
    assert got[("pl_lhota", 1900)] == ["2", "13", "40"]


def test_logged_house_check_with_a_person_stays_missing_end_to_end(tmp_path):
    root, db_path = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "log_hc", "text": "census", "persons": SEARCHED, "outcome": "not_found",
                                    "census": {"year": 1900, "place_id": "pl_lhota", "houses": ["7"]}},
                             db_path=db_path)
    row = _jan(root, db_path)
    assert row["census_searched"] == [] and 1900 in [y for y, _ in row["scitani_chybi"]]


@pytest.mark.parametrize("census, message", [
    ({"year": 1900, "place": "Horní Lhota čp. 7"}, "houses"),
    ({"year": 1900, "place_id": "pl_lhota", "houses": "7"}, "houses must be a list"),
    ({"year": 1900, "place_id": "pl_lhota", "houses": ["7", ""]}, "houses must be a list"),
    ({"year": 1900, "houses": ["7"]}, "houses need a place"),
])
def test_bad_house_checks_are_rejected(tmp_path, census, message):
    root, db_path = _seed_family(tmp_path)
    with pytest.raises(ValueError, match=message):
        writer.append_search_log(root, {"text": "census", "persons": SEARCHED, "outcome": "not_found",
                                        "census": census}, db_path=db_path)


# ---- declension stems ----

STEMS = [{"id": "pl_low", "name": "Low Marsh", "declension_re": "Low Mars|Lowmars"},
         {"id": "pl_heath", "name": "Heath", "declension_re": "Heat"}]


@pytest.mark.parametrize("text, pid", [("Low Marshe", "pl_low"), ("Low Marsích", "pl_low"), ("Lowmarsu", "pl_low"),
                                       ("Heathu", "pl_heath")])
def test_declension_stem_with_a_short_ending_resolves(text, pid):
    assert PlaceCatalogue(STEMS).resolve(text) == pid


@pytest.mark.parametrize("text", ["New Heath", "Low Marshland", "Heatherfield"])
def test_declension_stem_does_not_match_inside_or_with_a_long_tail(text):
    assert PlaceCatalogue(STEMS).resolve(text) is None


# ---- review round 1 of the house checks ----

def test_bare_house_number_in_place_is_rejected_but_a_numbered_catalogue_name_is_not(tmp_path):
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    places = read_json(store.places_path(), {})
    places["pl_district"] = {"name": "Port 1", "country": "CZ"}
    write_json_atomic(store.places_path(), places)
    sync_db(root, db_path=db_path)
    with pytest.raises(ValueError, match="houses"):
        writer.append_search_log(root, {"text": "c", "persons": SEARCHED, "outcome": "not_found",
                                        "census": {"year": 1900, "place": "Horní Lhota 7"}}, db_path=db_path)
    writer.append_search_log(root, {"text": "c", "persons": SEARCHED, "outcome": "not_found",
                                    "census": {"year": 1900, "place": "Port 1"}}, db_path=db_path)


@pytest.mark.parametrize("place, houses", [("Upper Hill čp. 7", ["7"]), ("Upper Hill 7", ["7"]),
                                           ("Upper Hill č. 92 a 93", ["92", "93"]), ("Upper Hill", [])])
def test_census_of_takes_houses_from_old_place_text(place, houses):
    from engine.core.coverage import census_of
    assert census_of({"year": 1900, "place": place}, None, catalogue())["houses"] == houses


def test_census_of_keeps_a_numbered_catalogue_name_whole():
    from engine.core.coverage import census_of
    got = census_of({"year": 1900, "place": "Port 1"}, None, PlaceCatalogue(DISAMBIGUATED))
    assert got["houses"] == [] and got["place_id"] == "pl_c1"


def test_house_check_on_a_census_volume(tmp_path):
    from engine.core.coverage import census_houses_read
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    volumes = read_json(store.volumes_path(), {})
    volumes["v_cen"] = {"archive": "Example Archive", "title": "Census", "kind": "census", "year": 1890,
                        "place_id": "pl_lhota"}
    write_json_atomic(store.volumes_path(), volumes)
    sync_db(root, db_path=db_path)
    writer.append_search_log(root, {"id": "log_vh", "text": "c", "volume_id": "v_cen", "census": {"houses": ["5"]}},
                             db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        assert census_houses_read(con, PlaceCatalogue.from_db(con))[("pl_lhota", 1890)] == ["5"]
    finally:
        con.close()


def test_record_title_needs_a_house_marker_boundary(tmp_path):
    from engine.core.coverage import census_houses_read
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    places = read_json(store.places_path(), {})
    places["pl_brno"] = {"name": "Brno 1", "country": "CZ"}
    write_json_atomic(store.places_path(), places)
    write_json_atomic(store.record_shard_path("v1"), dict(read_json(store.record_shard_path("v1"), {}), **{
        "brno_scitani_1900_a": {"id": "brno_scitani_1900_a", "volume_id": "v1", "kind": "census",
                                "title": "Census 1900: Brno 1"},
        "lhota_scitani_1900_b": {"id": "lhota_scitani_1900_b", "volume_id": "v1", "kind": "census",
                                 "title": "Census 1900: Horní Lhota č. 7"}}))
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        got = census_houses_read(con, PlaceCatalogue.from_db(con))
    finally:
        con.close()
    assert ("pl_brno", 1900) not in got and got[("pl_lhota", 1900)] == ["7"]


# ---- review round 2 of the house checks (minor) ----

def test_stem_with_alternatives_backtracks_to_the_longer_one():
    assert PlaceCatalogue([{"id": "pl_h", "name": "Heath", "declension_re": "Heat|Heather"}]).resolve("Heatheru") == "pl_h"


@pytest.mark.parametrize("place, houses", [("Upper Hill čp. 7: 2 households", ["7"]),
                                           ("Upper Hill čp. 13 (2. arch)", ["13"]),
                                           ("Upper Hill čp. 2, byt 1", ["2"]),
                                           ("Upper Hill čp. 92 a 93", ["92", "93"]),
                                           ("Upper Hill čp. 1–9", ["1–9"])])
def test_house_list_stops_where_the_description_starts(place, houses):
    from engine.core.coverage import _split_houses
    assert _split_houses(place)[1] == houses


# ---- census records keyed without "_scitani_" ----

def _census_record(root, db_path, volume, record, place_id="pl_lhota"):
    """Add census volume `v_rp` and record `ex_rp_hill_v2` (linked to Jan through a residence event) and re-sync."""
    store = CanonicalStore(root)
    volumes = read_json(store.volumes_path(), {})
    volumes["v_rp"] = dict({"archive": "Example Archive", "title": "Census register", "kind": "census",
                            "place_id": place_id}, **volume)
    write_json_atomic(store.volumes_path(), volumes)
    write_json_atomic(store.record_shard_path("v_rp"), {
        "ex_rp_hill_v2": dict({"id": "ex_rp_hill_v2", "volume_id": "v_rp", "kind": "census",
                               "title": "Census register, page 4"}, **record)})
    write_json_atomic(os.path.join(store.data_dir, "events", "by-volume", "v_rp.json"), {
        "ev_jan_rp": {"id": "ev_jan_rp", "kind": "residence", "status": "accepted",
                      "participants": [{"person_id": "I2", "role": "principal"}],
                      "evidence": [{"record_id": "ex_rp_hill_v2", "confidence": "doc"}]}})
    sync_db(root, db_path=db_path)


def test_census_record_year_comes_from_its_date(tmp_path):
    root, db_path = _seed_family(tmp_path)
    _census_record(root, db_path, {}, {"date": parse_date("1900-12-31")})
    row = _jan(root, db_path)
    assert row["scitani_ctena"] == [1900] and 1900 not in [y for y, _ in row["scitani_chybi"]]


def test_census_record_year_comes_from_its_volume(tmp_path):
    root, db_path = _seed_family(tmp_path)
    _census_record(root, db_path, {"year": 1910}, {})
    row = _jan(root, db_path)
    assert row["scitani_ctena"] == [1910]


def test_census_record_without_any_year_is_not_read(tmp_path):
    root, db_path = _seed_family(tmp_path)
    _census_record(root, db_path, {}, {})
    assert _jan(root, db_path)["scitani_ctena"] == []


def test_scitani_key_year_wins_over_a_record_date():
    p = person(by=1885, records=["x_scitani_1900_cp1"])
    rows = worklist_rows({"I1": p}, [{"klic": "x_scitani_1900_cp1", "druh": "S", "rok": 1901}], SNAPSHOT, {})
    assert rows[0]["scitani_ctena"] == [1900]


def test_household_census_place_falls_back_to_the_volume_place():
    wife = person(name="Eva", by=1880, spouses=[{"id": "I1", "marr": "1899"}])
    husband = person(by=1875, records=["ex_rp_1"], spouses=[{"id": "I2", "marr": "1899"}])
    records = [{"klic": "ex_rp_1", "nazev": "Census register, page 4", "druh": "S", "rok": 1900,
                "place_id": "pl_upper"}]
    rows = worklist_rows({"I1": husband, "I2": wife}, records, SNAPSHOT, {}, places=catalogue())
    missing = dict(next(r for r in rows if r["id"] == "I2")["scitani_chybi"])
    assert missing[1900].startswith("Upper Hill (")


def test_houses_read_use_the_census_year_of_a_volume_without_scitani_key(tmp_path):
    from engine.core.coverage import census_houses_read
    root, db_path = _seed_family(tmp_path)
    _census_record(root, db_path, {"year": 1910}, {"title": "Census 1910: Horní Lhota čp. 5"})
    con = connect_db(db_path, read_only=True)
    try:
        got = census_houses_read(con, PlaceCatalogue.from_db(con))
    finally:
        con.close()
    assert got[("pl_lhota", 1910)] == ["5"]


def test_census_volume_without_year_does_not_break_coverage(tmp_path):
    root, db_path = _seed_family(tmp_path)
    _census_record(root, db_path, {"online": False}, {"date": parse_date("1900-12-31")})
    row = _jan(root, db_path)
    assert row["scitani_ctena"] == [1900] and row["census_not_online"] == []


def test_log_fix_restores_missing_census(tmp_path):
    root, db_path = _seed_family(tmp_path)
    writer.append_search_log(root, {"id": "early", "date": "2001-01-03", "persons": SEARCHED,
                                    "outcome": "not_found", "census": {"year": 1900, "place_id": "pl_lhota"}},
                             db_path=db_path)
    assert 1900 not in [y for y, _ in _jan(root, db_path)["scitani_chybi"]]
    writer.change_search_log(root, "early", {"outcome": "limited"}, reason="Index incomplete", db_path=db_path)
    for full in (False, True):
        sync_db(root, db_path=db_path, force=full)
        row = _jan(root, db_path)
        assert row["census_searched"] == []
        assert 1900 in [y for y, _ in row["scitani_chybi"]]
