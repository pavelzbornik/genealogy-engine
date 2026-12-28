import json

import pytest
from test_connection_index import act, family, ready

from engine.core.connections import query


def context(c):
    c.execute("UPDATE places SET name='Fernford'")
    c.executemany(
        "INSERT INTO addresses(id,place_id,house_number,source_file) VALUES (?,?,'3','')",
        [("east", "fern"), ("west", "brook")],
    )
    c.executemany(
        "INSERT INTO organizations(id,slug,name,source_file) VALUES (?,?,'Weavers','')",
        [("guild", "guild"), ("other_org", "other_org")],
    )
    act(c, "entry", "ada", "iris", role="witness", kind="membership", address="east", org="guild")
    c.execute("UPDATE events SET organization_role='clerk' WHERE id='entry'")
    act(c, "home", "ada", kind="residence", address="east", year=1902)
    act(c, "late", "max", kind="census", subject_role="resident", address="east", year=1932)
    act(c, "far", "bram", kind="occupation", address="west", org="other_org", place="brook")
    act(c, "unknown", "ada", "max", address="east", year=None)
    return ready(c)


def rows(result):
    return [r for g in result["groups"] for r in g["appearances"]]


def test_record_starts_with_exact_participants():
    c = family()
    act(c, "parent", "ella", "max")
    for i in range(6):
        act(c, "early" + str(i), "cora", year=1850)
    result = query(ready(c), "record", ["fern_42"])
    assert [g["ids"] for g in result["groups"]] == [["cora"], ["ada"], ["iris"]]
    cora = result["groups"][0]
    assert cora["anchor_roles"] == ["godparent"] and cora["family_id"] == "bram"
    assert cora["evidence_count"] == 8
    assert "parent" not in {r["event_id"] for r in rows(result)}
    page = query(c, "record", ["fern_42"], evidence=cora["key"], offset=6)
    assert [r["role"] for r in rows(page)] == ["godparent", "mother"]
    assert page["page"]["total"] == 8
    c.close()


def test_witness_follows_subject_families_even_if_frequent():
    c = family()
    act(c, "third", "max", "iris", role="witness")
    act(c, "fourth", "other", "iris")
    act(c, "own", "iris")
    act(c, "relative", "ella", "iris", role="officiant")
    result = query(ready(c), "witness", ["iris"])
    assert [g["ids"] for g in result["groups"]] == [["ada"], ["max"], ["other"], ["bram"]]
    assert {r["role"] for r in rows(result)} == {"godparent", "witness"}
    assert query(c, "witness", ["ada"])["status"] == "empty"
    c.close()


@pytest.mark.parametrize("role", ["spouse", "officiant", "witness"])
def test_restricted_participant_removes_context_event(role):
    c = context(family())
    act(c, "private_act", "ada", "other", role=role, kind="marriage", address="east", org="guild")
    c.execute("UPDATE persons SET privacy='restricted' WHERE id='other'")
    ready(c)
    for mode, anchor in [("house", "east"), ("place", "fern"), ("organization", "guild")]:
        assert "private_act" not in json.dumps(query(c, mode, [anchor]))
    c.close()


def test_exact_context_and_roles():
    c = context(family())
    result = query(c, "house", ["east"])
    assert [g["ids"] for g in result["groups"]] == [["ada"], ["iris"], ["max"]]
    assert [r["event_id"] for r in result["groups"][0]["appearances"]] == ["entry", "home", "unknown"]
    assert {r["event_id"] for r in rows(result) if r["residence"]} == {"home", "late"}
    org = rows(query(c, "organization", ["guild"]))
    assert [(r["role"], r["organization_role"]) for r in org] == [("principal", "clerk"), ("witness", None)]
    assert {r["address_id"] for r in rows(query(c, "place", ["fern"]))} == {"east", None}
    assert query(c, "between", ["ada", "max"])["status"] == "empty"
    c.close()


def test_year_filter_and_scope():
    c = context(family())
    for prec, year in [("before", 1905), ("after", 1880), ("range", 1850), ("approx", 1910)]:
        act(c, prec, "ada", address="east", year=year)
        c.execute(
            "UPDATE events SET precision=?, year_end=? WHERE id=?", (prec, 1900 if prec == "range" else None, prec)
        )
    ready(c)
    result = query(c, "house", ["east"], from_year=1900, to_year=1900)
    assert {r["precision"] for r in rows(result)} == {"range", "before", "after", "approx"}
    assert result["warnings"] == ["undated_events=1"]
    assert {r["event_id"] for r in rows(query(c, "house", ["east"], from_year=1932))} == {"after", "late"}
    with pytest.raises(ValueError):
        query(c, "house", ["east"], to_year=1900, evidence=result["groups"][0]["key"])
    c.close()


@pytest.mark.parametrize("show", [True, False])
def test_shared_record_and_sensitive_organization(show):
    c = context(family())
    c.execute("UPDATE _meta SET value=?", (json.dumps({"living_policy": {"show_on_web": show}}),))
    c.execute("UPDATE organizations SET sensitive_category='party' WHERE id='guild'")
    c.execute("UPDATE persons SET living_override=1 WHERE id='ada'")
    act(c, "copy", "max", rid="r_entry")
    ready(c)
    for mode, anchor in [("organization", "guild"), ("record", "r_entry"), ("witness", "ada")]:
        with pytest.raises(ValueError, match="^Connection query unavailable"):
            query(c, mode, [anchor])
    output = json.dumps(query(c, "house", ["east"]))
    assert "guild" not in output and "r_entry" not in output and "ada" not in output
    c.close()
