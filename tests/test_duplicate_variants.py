"""Possible duplicates whose names are spelled differently (made-up people)."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.audit import check_duplicates
from engine.core.db import SCHEMA_SQL


def _db(people, parents=(), adapters=("cz", "fr")):
    """People as (id, given, surname, sex, birth, death[, maiden]); birth and death are a year or a full date."""
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_SQL)
    con.execute("INSERT INTO _meta (key, value) VALUES ('project_json', ?)", (json.dumps({"adapters": adapters}),))
    for pid, given, surname, sex, birth, death, *maiden in people:
        con.execute("INSERT INTO persons (id,given_name,surname,sex,maiden_surname,source_file) VALUES (?,?,?,?,?,'')",
                    (pid, given, surname, sex, maiden[0] if maiden else None))
        year = [int(str(v)[:4]) if v else None for v in (birth, death)]
        date = [v if isinstance(v, str) else None for v in (birth, death)]
        con.execute("INSERT INTO person_computed (person_id,birth_year,death_year,birth_date,death_date,in_main_component) "
                    "VALUES (?,?,?,?,?,?)", (pid, *year, *date, pid != "outside"))
    for i, (parent, child) in enumerate(parents):
        con.execute("INSERT INTO relationships (id,kind,from_person_id,to_person_id,role,status,source_file) "
                    "VALUES (?,'parent_child',?,?,'','accepted','')", (f"r{i}", parent, child))
    return con


def _pairs(con, **kw):
    return [f.entity_ids for f in check_duplicates(con, **kw) if f.code == "candidate_duplicate"]


@pytest.mark.parametrize("a, b", [
    (("Jacob", "Bramwell", "M"), ("Jakub", "Bramwell", "M")),            # one name in two languages
    (("Maria Anna", "Bramwell", "F"), ("Anna Maria", "Bramwell", "F")),  # word order
    (("Kaspar", "Kestrel", "M"), ("Caspar", "Kestrel", "M")),            # one letter of the given name
    (("Josef", "Wrabetz", "M"), ("Josef", "Vrabec", "M")),               # German and Czech spelling
    (("Anna", "Bramwellová", "F"), ("Anna", "Bramwell", "F")),           # feminine ending
    (("Pierre", "Grandvelot", "M"), ("Pierre", "Grandvellet", "M")),     # similar surname
    (("Marie Anne", "Bramwell", "F"), ("Marianne", "Bramwell", "F")),    # one word or two
])
def test_spelling_variants_with_close_years_are_candidates(a, b):
    con = _db([("a", *a, 1801, None), ("b", *b, 1802, None)])
    assert _pairs(con) == [["a", "b"]]
    assert "spelled differently" in check_duplicates(con)[0].message


def test_maiden_surname_matches_the_birth_name():
    assert _pairs(_db([("a", "Anna", "Kestrelová", "F", 1801, None, "Bramwellová"),
                       ("b", "Anna", "Bramwell", "F", 1801, None)])) == [["a", "b"]]


@pytest.mark.parametrize("a, b", [
    (("Jan", "Bramwell", "M", 1801, None), ("Jana", "Bramwellová", "F", 1802, None)),
    (("Jacob", "Bramwell", "M", 1801, None), ("Jakob", "Bramwell", "M", 1806, None)),       # too far apart
    (("Jacob", "Bramwell", "M", 1801, 1850), ("Jakob", "Bramwell", "M", 1801, 1870)),       # deaths disagree
    (("Jacob", "Bramwell", "M", None, None), ("Jakob", "Bramwell", "M", None, None)),       # no years
    (("Marie Louise", "Bramwell", "F", 1801, None), ("Anne Louise", "Bramwell", "F", 1801, None)),
    (("Jacob", "Bramwell", "M", 1801, None), ("Jakob", "Kestrel", "M", 1801, None)),
    (("Jacob", "", "M", 1801, None), ("Jakob", "", "M", 1801, None)),
    (("", "Bramwell", "M", 1801, None), ("", "Bramwel", "M", 1801, None)),
    (("Jacob", "?", "M", 1801, None), ("Jakob", "?", "M", 1801, None)),
    (("Jacob", "Unknown", "M", 1801, None), ("Jakob", "Unknown", "M", 1801, None)),
])
def test_contradicting_or_incomplete_people_are_not_candidates(a, b):
    assert _pairs(_db([("a", *a), ("b", *b)])) == []


def test_one_exact_date_outweighs_a_disagreeing_year():
    assert _pairs(_db([("a", "Jacob", "Bramwell", "M", 1801, "1850-03-04"),
                       ("b", "Jakob", "Bramwell", "M", 1809, "1850-03-04")])) == [["a", "b"]]


CHILDREN = [("a", "Jacob", "Bramwell", "M", 1801, None), ("b", "Jakob", "Bramwell", "M", 1801, None)]


def test_parents_with_other_names_rule_a_variant_out():
    fathers = [("f", "Josef", "Bramwell", "M", None, None), ("g", "Tomáš", "Bramwell", "M", None, None)]
    assert _pairs(_db(CHILDREN + fathers, [("f", "a"), ("g", "b")])) == []
    # the mothers agree, but the fathers still differ
    mothers = [("m", "Anna", "Kestrel", "F", None, None), ("n", "Anna", "Kestrel", "F", None, None)]
    assert _pairs(_db(CHILDREN + fathers + mothers, [("f", "a"), ("g", "b"), ("m", "a"), ("n", "b")])) == []


def test_shared_same_named_or_missing_parents_keep_the_candidate():
    father = ("f", "Josef", "Bramwell", "M", None, None)
    twin_entry = ("g", "Joseph", "Bramwell", "M", None, None)
    assert _pairs(_db(CHILDREN + [father], [("f", "a"), ("f", "b")])) == [["a", "b"]]
    assert _pairs(_db(CHILDREN + [father, twin_entry], [("f", "a"), ("g", "b")])) == [["a", "b"]]
    assert _pairs(_db(CHILDREN + [father], [("f", "a")])) == [["a", "b"]]


def test_linked_people_and_people_outside_the_main_tree_are_skipped():
    assert _pairs(_db(CHILDREN, [("a", "b")])) == []
    con = _db(CHILDREN + [("outside", "Jakub", "Bramwell", "M", 1801, None)])
    assert _pairs(con, main_only=True) == [["a", "b"]]
    assert len(_pairs(con)) == 3


def test_same_spelling_is_reported_once_and_as_before():
    con = _db([("a", "Jan", "Bramwell", "M", 1801, None), ("b", "Jan", "Bramwell", "M", 1801, None)])
    assert [f.message for f in check_duplicates(con)] == ["Possible duplicate persons: a / b"]
