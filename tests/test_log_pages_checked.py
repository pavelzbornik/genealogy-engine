"""Coverage items say what was read, and `not_found` needs a search that worked and was read to the end."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.__main__ import main
from engine.core import writer
from engine.core.db import connect_db, sync_db
from engine.core.history import validate_coverage
from engine.core.restricted import restricted_ids
from test_engine_bridges import _seed_family

ITEM = {"repository": "Milltown Archive", "collection": "Baptisms index", "checked": "index", "access": "browser"}
FULL = dict(ITEM, pages="images 12-48", query="surname Carver", control={"query": "Anna Miller 1850", "found": True},
            results=40, result_limit=100, rows_reviewed=40, gaps="images 30-31 torn")
SEARCHED = [{"id": "I2", "role": "searched", "how": "id"}]


def entry(outcome, *items, **more):
    return dict({"id": "search", "text": "Looked for the baptism", "outcome": outcome, "persons": SEARCHED,
                 "coverage": list(items)}, **more)


REFUSED = [
    (dict(ITEM, control={"query": "Anna Miller", "found": False}), "control"),
    (dict(ITEM, results=340, rows_reviewed=100), "100 of 340"),
    (dict(ITEM, results=340, result_limit=100, rows_reviewed=100), "100 of 340"),
    (dict(ITEM, results=3), "rows_reviewed"),
    (dict(ITEM, result_limit=100, rows_reviewed=100), "limit"),
    (dict(ITEM, result_limit=100), "limit"),
]


@pytest.mark.parametrize("item,message", REFUSED)
def test_incomplete_search_is_not_a_miss(tmp_path, item, message):
    root, db = _seed_family(tmp_path)
    with pytest.raises(ValueError, match=message) as refused:
        writer.append_search_log(root, entry("not_found", item), db)
    assert "Milltown Archive" in str(refused.value) and "limited" in str(refused.value)
    writer.append_search_log(root, entry("limited", item), db)
    with pytest.raises(ValueError, match=message):
        writer.change_search_log(root, "search", {"outcome": "not_found"}, reason="Read it", db_path=db)
    assert writer.show_search_log(root, "search")["current"]["outcome"] == "limited"


def test_one_incomplete_item_is_enough():
    with pytest.raises(ValueError, match="control"):
        validate_coverage(entry("not_found", FULL, REFUSED[0][0]))


@pytest.mark.parametrize("item", [
    FULL, dict(ITEM, results=0), dict(ITEM, results=0, result_limit=100), dict(ITEM, result_limit=100, rows_reviewed=7),
    dict(ITEM, results=100, result_limit=100, rows_reviewed=100), dict(ITEM, pages="fol. 3-9"), ITEM])
def test_complete_search_can_be_a_miss(item):
    validate_coverage(entry("not_found", item))


@pytest.mark.parametrize("bad,message", [
    ({"pages": 12}, "pages"), ({"query": " "}, "query"), ({"gaps": []}, "gaps"),
    ({"control": "Anna Miller"}, "control"), ({"control": {"query": "Anna Miller"}}, "control"),
    ({"control": {"query": "Anna Miller", "found": "yes"}}, "control"), ({"control": {"query": "", "found": True}}, "control"),
    ({"control": {"query": "Anna Miller", "found": True, "hits": 2}}, "control"),
    ({"results": -1}, "results"), ({"results": True}, "results"), ({"rows_reviewed": "7"}, "rows_reviewed"),
    ({"result_limit": 0}, "result_limit"), ({"results": 5, "rows_reviewed": 6}, "rows_reviewed"),
    ({"result_limit": 5, "rows_reviewed": 6}, "rows_reviewed"), ({"page": "12"}, "unknown coverage field")])
def test_shape_is_checked_for_every_outcome(bad, message):
    with pytest.raises(ValueError, match=message):
        validate_coverage(entry("limited", dict(ITEM, **bad)))


def test_log_add_refuses_unknown_top_level_fields(tmp_path):
    root, db = _seed_family(tmp_path)
    with pytest.raises(ValueError, match="unknown log field: gaps, pages"):
        writer.append_search_log(root, entry("limited", ITEM, pages="12-48", gaps="30"), db)
    everything = entry("limited", FULL, date="2026-01-02", title="Baptism", scans="12-48", result="none",
                       person_ids=["I2"], record_ids=[], matches_complete=True, kind="search")
    assert writer.append_search_log(root, everything, db)["id"] == "search"


def test_stored_entry_with_an_unknown_field_still_works(tmp_path):
    root, db = _seed_family(tmp_path)
    path = tmp_path / writer.append_search_log(root, {"id": "note", "text": "note"}, db)["file"]
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(dict(entry("not_found", ITEM), id="old", date="2026-01-01", author="x")) + "\n")
    writer.change_search_log(root, "old", {"text": "Read twice"}, reason="Typo", db_path=db)
    assert writer.show_search_log(root, "old")["current"]["author"] == "x"


def test_log_coverage_prints_what_was_read(tmp_path, capsys):
    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, entry("limited", dict(FULL, results=340, rows_reviewed=100), ITEM), db)
    assert main(["--root", root, "--db", db, "log", "coverage"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1:3] == ["    pages: images 12-48; gaps: images 30-31 torn",
                        "    query: surname Carver; control: Anna Miller 1850 (found); reviewed 100 of 340, limit 100"]
    assert len(out) == 4 and out[3].endswith("(index, browser)")


@pytest.mark.parametrize("item", [
    lambda name: {"collection": "Estate file of " + name, "pages": "1-4"},
    lambda name: {"collection": "Estates\n" + name, "pages": "1-4"},
    lambda name: {"pages": "1-4\t" + name},
    lambda name: {"control": {"query": "\n" + name, "found": True}}])
def test_restricted_name_in_coverage_hides_the_entry(tmp_path, item):
    root, db = _seed_family(tmp_path)
    con = connect_db(db)
    name = con.execute("SELECT full_name FROM persons WHERE id='I3'").fetchone()[0]
    con.close()
    writer.append_search_log(root, {"id": "named", "text": "Estate files", "coverage": [
        dict(ITEM, **item(name))]}, db)
    writer.append_search_log(root, {"id": "other", "text": "Estate files", "coverage": [ITEM]}, db)
    sync_db(root, db)
    con = connect_db(db)
    try:
        assert restricted_ids(con, also=["I3"]).search_log == {"named"}
    finally:
        con.close()


def test_restricted_name_with_quotes_in_coverage_hides_the_entry(tmp_path):
    root, db = _seed_family(tmp_path)
    name = 'Anna "Nan" Carver'
    writer.append_search_log(root, {"id": "named", "text": "Estate files", "coverage": [
        dict(ITEM, collection="Estate file of " + name)]}, db)
    con = connect_db(db)
    try:
        con.execute("UPDATE persons SET full_name=? WHERE id='I3'", (name,))
        assert restricted_ids(con, also=["I3"]).search_log == {"named"}
    finally:
        con.close()


# What a search was for, and other researchers' work ------------------------------------------------------------------

NOTES = {"repository": "A cousin's tree", "checked": "compiled", "access": "browser", "years": "1838-1846"}


def test_purpose_is_stored_changed_and_printed(tmp_path, capsys):
    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, entry("not_found", dict(ITEM, purpose=["birth", "parents"])), db)
    assert writer.show_search_log(root, "search")["current"]["coverage"][0]["purpose"] == ["birth", "parents"]
    assert main(["--root", root, "log", "coverage"]) == 0
    assert "purpose: birth, parents" in capsys.readouterr().out
    writer.change_search_log(root, "search", {"coverage": [dict(ITEM, purpose=["death"])]}, reason="Mixed up", db_path=db)
    con = connect_db(db, read_only=True)
    assert json.loads(con.execute("SELECT coverage_json FROM search_log WHERE id='search'").fetchone()[0])[0]["purpose"] == ["death"]


@pytest.mark.parametrize("purpose", [[], "birth", ["baptism"], ["birth", "birth"], [["birth"]], [{}], [None], None, {"birth": 1}])
def test_a_purpose_outside_the_list_is_refused(purpose):
    with pytest.raises(ValueError, match="purpose"):
        validate_coverage(entry("limited", dict(ITEM, purpose=purpose)))


def test_other_researchers_work_cannot_support_a_miss():
    validate_coverage(entry("limited", NOTES))
    validate_coverage(entry("not_found", NOTES, ITEM))
    with pytest.raises(ValueError, match="index or register"):
        validate_coverage(entry("not_found", NOTES))


def test_an_entry_without_a_purpose_reads_as_before(tmp_path, capsys):
    root, db = _seed_family(tmp_path)
    writer.append_search_log(root, entry("not_found", ITEM), db)
    assert main(["--root", root, "log", "coverage"]) == 0
    out = capsys.readouterr().out
    assert "Milltown Archive" in out and "purpose" not in out


def test_the_help_names_the_new_fields(capsys):
    with pytest.raises(SystemExit):
        main(["log", "add", "--help"])
    out = capsys.readouterr().out
    assert "compiled" in out and '"purpose": ["birth"]' in out


@pytest.mark.parametrize("items,status", [
    ([dict(NOTES, ref="5014")], "UNSEARCHED"),
    ([dict(NOTES, ref="5014"), {"ref": "5014", "checked": "catalog"}], "CATALOG_ONLY"),
    ([dict(NOTES, ref="5014"), {"ref": "5014", "checked": "register", "years": "1838-1846"}], "EXHAUSTED")])
def test_a_book_known_from_notes_only_was_not_searched(items, status):
    from engine.core.spatial import _evaluate_book_log_status
    book = {"number": "5014", "id": "5014", "ref": "5014", "kinds": {"N": [1838, 1846]}}
    log = {"id": "l1", "volume_id": None, "coverage": items, "searched_persons": ["I2"], "outcome": "not_found", "text": ""}
    found = _evaluate_book_log_status(book, [log], person_id="I2", target_years=(1838, 1846))
    assert found == (status, [] if status == "UNSEARCHED" else ["l1"], [])
