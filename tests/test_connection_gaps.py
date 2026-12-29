import json
from contextlib import closing

import pytest
from test_connection_index import act, family, link, ready

from engine.core.connections import query


def father(c, event="a", pid="max"):
    c.execute(
        "INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,'father','')",
        (event, pid),
    )


def gaps(c, **options):
    return query(c, "gaps", [], **options)["groups"]


def test_structured_sources_and_scope():
    with closing(family()) as c:
        father(c)
        act(c, "born", "ada", "max", role="father", kind="birth", rid="later")
        c.execute("""UPDATE records SET kind='marriage',extra_json='{"copy_of":"fern_42"}' WHERE id='later'""")
        c.execute("INSERT INTO event_evidence SELECT * FROM event_evidence")
        ready(c)
        (item,) = gaps(c)
        assert item["ids"] == ["ada", "father"] and item["candidates"] == ["max"]
        assert item["reasons"] == ["missing_link", "other_parent_linked"]
        assert item["record_count"] == 2
        (later,) = gaps(c, record="later")
        (row,) = later["observations"]
        assert row["kind"] == "birth" and row["record_kind"] == "marriage"
        assert row["type"] == "participant" and row["copy_of"] == "fern_42"
        assert not gaps(c, person="bram")
        assert gaps(c, person="ada")[0]["key"] != item["key"]
        with pytest.raises(ValueError):
            gaps(c, person="ada", record="later")
        with pytest.raises(ValueError):
            gaps(c, record="unknown")


@pytest.mark.parametrize(
    "role,status,expected",
    [
        ("father", "accepted", None),
        ("father", "rejected", None),
        ("adoptive_father", "accepted", "missing_link"),
        ("mother", "accepted", "missing_link"),
        ("conflict", "accepted", "different_parent"),
        ("unnamed", "accepted", "unnamed_parent"),
    ],
)
def test_parent_decisions(role, status, expected):
    with closing(family()) as c:
        father(c)
        if role == "unnamed":
            c.execute(
                """UPDATE persons SET extra_json='{"unnamed_parents":{"father":{"record_id":"fern_42"}}}' WHERE id='ada'"""
            )
        elif role == "conflict":
            link(c, "bram", "ada", "father")
        else:
            link(c, "max", "ada", role, status)
        result = gaps(ready(c))
        assert (result[0]["reasons"][0] if result else None) == expected


def test_notes_are_pointers_only():
    with closing(family()) as c:
        c.execute("INSERT INTO addresses(id,place_id,house_number,source_file) VALUES ('hidden','fern','7','')")
        act(c, "current", "max", kind="residence", address="hidden")
        c.execute("UPDATE persons SET living_override=1 WHERE id='max'")
        c.execute("UPDATE persons SET notes='house 7, her mother died 1901' WHERE id='ada'")
        assert not gaps(ready(c), person="ada")
        c.execute("UPDATE persons SET notes='her mother, died 1901' WHERE id='ada'")
        assert not gaps(c, person="ada")
        c.execute("INSERT INTO addresses(id,place_id,house_number,source_file) VALUES ('east','fern','7','')")
        act(c, "old", "ella", kind="residence", address="east")
        c.execute(
            "UPDATE persons SET notes='private words house 7, died 1901-02-01, brook_17, 1878' WHERE id='ada'"
        )
        ready(c)
        (item,) = gaps(c, person="ada")
        assert item["kind"] == "pointer" and item["next_queries"][0] == ["connections", "house", "east", "--json"]
        assert "1901-02-01" in json.dumps(item) and "brook_17" in json.dumps(item)
        assert "private words" not in json.dumps(item) and "1878" not in json.dumps(item)
        assert not gaps(c, record="fern_42")
        c.execute("INSERT INTO addresses(id,place_id,house_number,source_file) VALUES ('west','fern','7','')")
        act(c, "second", "ella", kind="residence", address="west")
        ready(c)
        c.execute("UPDATE persons SET notes='house 7, 1901, brook_178' WHERE id='ada'")
        assert not gaps(c)
        c.execute(
            """UPDATE persons SET notes='died 1901',extra_json='{"restricted_events":["death"]}' WHERE id='ada'"""
        )
        assert not gaps(c)


def test_unrecognized_optional_metadata():
    with closing(family()) as c:
        father(c)
        ready(c)
        c.execute("UPDATE records SET extra_json='[]' WHERE id='fern_42'")
        c.execute("""UPDATE persons SET notes='died 1901-02-31',name_variants_json='[{}]' WHERE id='ada'""")
        c.execute("UPDATE persons SET notes='died 1902' WHERE id='ella'")
        c.execute("""UPDATE persons SET extra_json='{"unnamed_parents":"unknown"}' WHERE id='ada'""")
        (item,) = gaps(c, person="ada")
        assert item["reasons"][0] == "missing_link"


def test_other_documented_child_breaks_tie_and_private_links_do_not():
    with closing(family()) as c:
        father(c)
        act(c, "new", "bram", "other", role="father", kind="birth")
        link(c, "max", "iris", "father", record="brook_17")
        link(c, "ella", "iris", "mother", record="brook_17")
        first, second = gaps(ready(c))
        assert first["subject_id"] == "ada" and "other_children" in first["reasons"]
        assert second["subject_id"] == "bram"
        c.execute("UPDATE records SET private=1 WHERE id='brook_17'")
        assert all("other_children" not in g["reasons"] for g in gaps(c))


def test_ambiguous_principal_never_supplies_a_structured_parent():
    with closing(family()) as c:
        father(c)
        c.execute(
            "INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('a','other','principal','')"
        )
        assert not gaps(ready(c))
