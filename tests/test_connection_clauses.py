import json
from contextlib import closing

import pytest
from test_connection_gaps import father, gaps
from test_connection_index import act, family, link, ready


def text(c, source, lang="en", translation="", confidence="clear", rid="fern_42"):
    c.execute(
        "UPDATE records SET orig_text=?,orig_lang=?,translation_text=?,reading_confidence=? WHERE id=?",
        (source, lang, translation, confidence, rid),
    )


@pytest.mark.parametrize(
    "language,cue",
    [
        ("cs", "syn"),
        ("cz", "dcera"),
        ("cs", "dítě"),
        ("fr", "fils de"),
        ("fr", "fille du"),
        ("it", "figlio di"),
        ("it", "figlia di"),
        ("de", "Sohn des"),
        ("de", "Tochter der"),
        ("la", "filius"),
        ("la", "filia"),
        ("en", "son of"),
        ("en", "daughter of"),
    ],
)
def test_parent_in_childs_act(language, cue):
    with closing(family()) as c:
        father(c, pid="bram")
        clause = f"Bra\u0301m\nPool, {cue} Iris Lark"
        text(c, "À. " + clause + ".", language, "Bram Pool, son of Iris Lark.")
        ready(c)
        (group,) = gaps(c, person="bram")
        assert group["ids"] == ["bram", "parent"]
        assert group["candidates"] == ["iris", "other"] and group["record_count"] == 1
        (row,) = group["observations"]
        assert row["field"] == "orig_text" and row["span"] == [3, len(clause) + 3]
        assert row["participant_role"] == "father" and row["rule"].startswith(language.replace("cz", "cs"))
        assert not any("iris" in g["candidates"] for g in gaps(c, person="ada"))


def test_separate_spouses_and_witness():
    with closing(family()) as c:
        act(c, "wed", "ada", "bram", subject_role="bride", role="groom", kind="marriage")
        c.execute(
            "INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('wed','cora','witness','')"
        )
        text(
            c,
            "Ada Fern, fille de Max Doe, Bram Pool fils de Unknown Spruce. Cora Pool fille de Ella Fern.",
            "fr",
            rid="r_wed",
        )
        result = gaps(ready(c), record="r_wed")
        assert {g["subject_id"]: g["candidates"] for g in result} == {"ada": ["max"], "bram": []}
        assert "Unknown Spruce" not in json.dumps(result)
        text(c, "Ada Fern dite Max Doe", "fr", rid="r_wed")
        assert not gaps(c, record="r_wed")


def test_ambiguous_adult_and_uncertain_reading():
    with closing(family()) as c:
        act(c, "wed", "iris", "other", subject_role="bride", role="groom", kind="marriage")
        text(c, "Iris Lark son of Max Doe", rid="r_wed")
        (group,) = gaps(ready(c), record="r_wed")
        assert group["kind"] == "pointer" and "max" not in json.dumps(group)
        text(c, "Ada Fern daughter of Max Doe", confidence="uncertain")
        (group,) = gaps(c, record="fern_42")
        assert "max" not in json.dumps(group) and group["observations"][0]["type"] == "pointer"


def test_recorded_forms_variant_provenance_and_rejection():
    with closing(family()) as c:
        c.execute(
            """UPDATE event_participants SET recorded_json='{"given":"Adela","surname":"Ferń"}' WHERE person_id='ada'"""
        )
        c.execute(
            """UPDATE persons SET name_variants_json='[{"name":"Maxim Doe","record_id":"brook_17"}]' WHERE id='max'"""
        )
        text(c, "Adela Fern daughter of Maxim Doe and Iris Lark.")
        (group,) = gaps(ready(c), person="ada")
        assert group["candidates"] == ["iris", "max", "other"]
        assert group["observations"][0]["spelling_difference"]
        c.execute("UPDATE records SET private=1 WHERE id='brook_17'")
        assert gaps(c, person="ada")[0]["candidates"] == ["iris", "other"]
        link(c, "iris", "ada", "father", "rejected")
        assert gaps(c, person="ada")[0]["candidates"] == ["other"]


@pytest.mark.parametrize("web", [True, False])
@pytest.mark.parametrize("hidden", ["Máx\nDoe", "Hidden Alias"])
def test_hidden_spellings_in_text_and_notes(web, hidden):
    with closing(family()) as c:
        c.execute(
            "UPDATE _meta SET value=? WHERE key='project_json'",
            (json.dumps({"living_policy": {"show_on_web": web}}),),
        )
        c.execute(
            """UPDATE persons SET living_override=1,name_variants_json='[{"name":"Hidden Alias"}]' WHERE id='max'"""
        )
        c.execute("UPDATE persons SET notes=? WHERE id='ada'", (hidden + " died 1890",))
        text(c, "Ada Fern daughter of Iris Lark. " + hidden)
        assert not gaps(ready(c), person="ada")
