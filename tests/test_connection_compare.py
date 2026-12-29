import json
from contextlib import closing

import pytest
from test_connection_index import act, family, link, people, ready

from engine.core.connections import query


def compare(c, pid="ada", candidates=("iris", "other"), **options):
    return query(c, "compare", [pid], candidate=candidates, **options)["groups"]


def test_namesakes_until_burial():
    with closing(family()) as c:
        people(c, {"adult": "Iris Lark"})
        act(c, "wed", "adult", kind="marriage", year=1900, subject_role="bride")
        act(c, "own", "adult", kind="death", year=1920)
        for p in ("adult", "iris", "other"):
            link(c, "ella", p)
        ready(c)
        before = compare(c, "adult")
        assert all({"name", "mother"} <= set(i["support"]) and not i["conflicts"] for i in before)
        act(c, "lost", "other", kind="burial", year=1870)
        first, second = compare(ready(c), "adult")
        assert not first["conflicts"] and second["conflicts"] == ["lifespan"]
        assert second["next_check"]["record_id"] == "r_lost"
        assert second["observations"][0]["record_id"] == "r_lost"
        c.execute("""UPDATE persons SET extra_json='{"restricted_events":["death"]}' WHERE id='other'""")
        result = compare(c, "adult")
        assert "1870" not in json.dumps(result) and not result[1]["conflicts"]


def test_parent_hypothesis_rejection_tolerance_and_search_history():
    with closing(family()) as c:
        act(c, "born", "ada", kind="birth", year=1880)
        act(c, "late", "bram", kind="birth", year=1883)
        act(c, "end", "max", kind="death", year=1870)
        c.execute("UPDATE events SET precision='approx' WHERE id='end'")
        link(c, "bram", "ada", "father", "rejected")
        ready(c)
        c.execute("""INSERT INTO search_log(id,coverage_json,outcome,source_file)
            VALUES ('look','[{"purpose":["marriage"],"years":"1890-1899","gaps":"secret"}]','limited','')""")
        c.execute("INSERT INTO search_log_persons VALUES ('look','ada','searched','id','')")
        bram, maxim = compare(c, candidates=["max", "bram"], role="father")
        assert {"rejected_relationship", "lifespan"} <= set(bram["conflicts"])
        assert "lifespan" not in maxim["conflicts"]
        check = maxim["next_check"]
        assert check["kind"] == "marriage" and check["place_id"] == "fern"
        assert check["from_year"] < check["to_year"] and check["prior_attempts"] == ["look"]
        assert check["coverage"] == "partial" and "secret" not in json.dumps(check)
        c.execute("UPDATE events SET precision='year' WHERE id='end'")
        assert "lifespan" in compare(c, candidates=["bram", "max"], role="father")[1]["conflicts"]


def test_visitors_addresses_occupation_and_privacy():
    with closing(family()) as c:
        c.executemany(
            "INSERT INTO addresses(id,place_id,house_number,source_file) VALUES (?,?,'3','')",
            [("east", "fern"), ("west", "brook")],
        )
        act(c, "home", "ada", "other", kind="residence", address="east", role="witness")
        act(c, "away", "iris", kind="residence", address="west", place="brook")
        c.execute("UPDATE event_participants SET occupation='secret trade' WHERE person_id IN ('ada','iris')")
        first, second = compare(ready(c))
        assert "occupation" in first["support"] and "secret trade" not in json.dumps(first)
        assert "household" not in first["support"] and "household" in second["unknowns"]
        c.execute("UPDATE event_participants SET role='resident' WHERE person_id='other'")
        assert "household" in compare(c)[1]["support"]
        c.execute("DELETE FROM person_computed WHERE person_id='other'")
        with pytest.raises(ValueError, match="unavailable"):
            compare(c)


def test_validate_comparison_and_key():
    with closing(family()) as c:
        ready(c)
        for bad in ([], ["max"], ["max", "max"], ["max", "ada"], "iris", ["iris", {}], list("abcdefghijk")):
            with pytest.raises(ValueError):
                compare(c, candidates=bad)
        key = compare(c)[0]["key"]
        assert len(compare(c, candidates=["other", "iris"], evidence=key)) == 1
        with pytest.raises(ValueError):
            compare(c, role="mother", evidence=key)
        with pytest.raises(ValueError):
            compare(c, candidates=["iris", "bram"], evidence=key)


def test_partial_history_and_local_marriage():
    with closing(family()) as c:
        ready(c)
        c.execute("""INSERT INTO search_log(id,coverage_json,outcome,source_file)
            VALUES ('look','[{"purpose":["marriage"],"years":"1890-1899","gaps":"secret"}]','limited','')""")
        c.execute("INSERT INTO search_log_persons VALUES ('look','ada','searched','id','')")
        c.execute("INSERT INTO search_log_persons VALUES ('look','bram','searched','id','')")
        c.execute("""INSERT INTO search_log(id,coverage_json,record_ids_json,source_file)
                     SELECT 'withheld',coverage_json,'["unavailable"]','' FROM search_log WHERE id='look'""")
        c.execute("INSERT INTO search_log_persons VALUES ('withheld','ada','searched','id','')")
        check = compare(c, role="father")[0]["next_check"]
        assert check["has_gaps"] and check["prior_attempts"] == ["look"]
        act(c, "wed", "ada", kind="marriage", subject_role="bride", year=1901)
        act(c, "birth", "ada", "iris", kind="birth", role="father")
        c.execute("UPDATE records SET orig_text='Ada Fern daughter of Iris Lark' WHERE id='r_wed'")
        first, second = compare(ready(c), role="father")
        assert {"participant", "name_in_clause"} <= set(first["support"])
        assert "name_in_clause" in second["support"] and "participant" not in second["support"]
        assert first["next_check"]["record_id"] == "r_wed"
        assert second["next_check"]["record_id"] == "r_wed"


def test_repeated_birth_events_and_parent_not_a_resident():
    with closing(family()) as c:
        act(c, "home", "ada", "other", kind="residence", role="father")
        act(c, "early", "other", kind="birth", year=1800)
        act(c, "late", "ada", kind="birth", year=1880)
        result = compare(ready(c))
        assert "lifespan" in result[1]["conflicts"]
        assert "household" in result[1]["unknowns"]


@pytest.mark.parametrize(
    "role,kind,year,precision,end,expected",
    [
        ("father", "birth", 1812, "year", None, "conflicts"),
        ("father", "baptism", 1812, "year", None, "unknowns"),
        ("father", "birth", 1812, "approx", None, "unknowns"),
        ("father", "birth", 1812, "before", None, "unknowns"),
        ("father", "birth", 1812, "after", None, "conflicts"),
        ("father", "birth", 1790, "range", 1800, "compatible"),
        ("father", "birth", 1808, "year", None, "conflicts"),
        ("mother", "birth", 1808, "year", None, "compatible"),
        ("mother", "birth", 1764, "year", None, "compatible"),
        ("mother", "birth", 1763, "year", None, "conflicts"),
        ("father", "burial", 1819, "year", None, "unknowns"),
        ("mother", "burial", 1819, "year", None, "conflicts"),
        ("father", "burial", 1818, "year", None, "conflicts"),
    ],
)
def test_parent_age_evidence(role, kind, year, precision, end, expected):
    with closing(family()) as c:
        act(c, "born", "other", kind="birth", year=1820)
        act(c, "parent", "max", kind=kind, year=year)
        c.execute("UPDATE events SET precision=?, year_end=? WHERE id='parent'", (precision, end))
        item = compare(ready(c), "other", ("max", "bram"), role=role)[1]
        assert "lifespan" in item[expected]


def test_baptism_is_an_upper_bound_even_with_a_computed_birth_year():
    with closing(family()) as c:
        act(c, "baptized", "other", year=1820)
        act(c, "parent", "max", kind="birth", year=1790)
        ready(c)
        assert c.execute("SELECT birth_year FROM person_computed WHERE person_id='other'").fetchone()[0] == 1820
        assert "lifespan" in compare(c, "other", ("max", "bram"), role="father")[1]["unknowns"]
        act(c, "born", "other", kind="birth", year=1815)
        assert "lifespan" in compare(ready(c), "other", ("max", "bram"), role="father")[1]["compatible"]
        c.execute("UPDATE records SET private=1 WHERE id='r_born'")
        assert "lifespan" in compare(c, "other", ("max", "bram"), role="father")[1]["unknowns"]


@pytest.mark.parametrize("kind", ["death", "burial"])
def test_check_respects_subject_lifetime(kind):
    with closing(family()) as c:
        act(c, "born", "other", kind="birth", year=1820)
        act(c, "parent", "max", year=1812)
        act(c, "end", "other", kind=kind, year=1820)

        def check():
            return compare(ready(c), "other", ("max", "bram"), role="father")[1]["next_check"]

        assert check()["record_id"] == "r_born"
        c.execute("UPDATE events SET year=1840, precision='range', year_end=1843 WHERE id='end'")
        assert check()["to_year"] == 1843
        c.execute("UPDATE events SET precision='after' WHERE id='end'")
        assert check()["to_year"] == 1865
        c.execute("UPDATE events SET precision='year' WHERE id='end'")
        c.execute("UPDATE records SET record_private=1 WHERE id='r_end'")
        assert check()["to_year"] == 1865


def test_early_burial_with_imprecise_birth_and_delayed_baptism():
    with closing(family()) as c:
        act(c, "born", "other", kind="birth", year=1820)
        act(c, "end", "other", kind="burial", year=1821)
        c.execute("UPDATE events SET precision='approx' WHERE id='born'")
        check = compare(ready(c), "other", ("bram", "max"), role="mother")[0]["next_check"]
        assert check["record_id"] == "r_born"
        c.execute("UPDATE events SET year=1850 WHERE id='end'")
        check = compare(ready(c), "other", ("bram", "max"), role="mother")[0]["next_check"]
        assert check["to_year"] == 1850 and check["coverage"] == "unknown"
        c.execute("UPDATE events SET precision='year' WHERE id='born'")
        act(c, "baptized", "other", year=1840)
        check = compare(ready(c), "other", ("bram", "max"), role="mother")[0]["next_check"]
        assert (check["from_year"], check["to_year"]) == (1832, 1850)
        c.execute("UPDATE events SET status='disputed' WHERE id='born'")
        check = compare(ready(c), "other", ("bram", "max"), role="mother")[0]["next_check"]
        assert check["kind"] == "marriage" and check["to_year"] == 1850 and "from_year" not in check
