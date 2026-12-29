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


def test_person_scope_reads_one_act_in_large_family():
    from test_connection_index import people

    with closing(family()) as c:
        people(c, {f"p{i}": f"Child{i} Fern" for i in range(1000)})
        for i in range(1000):
            link(c, "ella", f"p{i}")
            act(c, f"extra{i}", f"p{i}")
        text(c, "Ada Fern daughter of Max Doe.")
        ready(c)
        reads = []
        c.set_trace_callback(lambda sql: reads.append(sql) if "orig_text" in sql else None)
        assert gaps(c, person="ada")[0]["candidates"] == ["max"]
        assert len(reads) == 1 and "fern_42" in reads[0]


@pytest.mark.parametrize("reason", ["private", "shared", "missing", "malformed"])
def test_hidden_act_never_enters_discovery(reason):
    with closing(family()) as c:
        text(c, "Ada Fern daughter of Max Doe.")
        if reason == "shared":
            act(c, "secret", "other", kind="death", rid="fern_42")
            c.execute("UPDATE persons SET living_override=1 WHERE id='other'")
        elif reason == "private":
            c.execute("UPDATE records SET record_private=1 WHERE id='fern_42'")
        elif reason == "malformed":
            c.execute("""UPDATE persons SET extra_json='{"restricted_events":42}' WHERE id='ada'""")
        ready(c)
        if reason == "missing":
            c.execute("DELETE FROM person_computed WHERE person_id='ada'")
        assert not gaps(c)


def test_separate_parent_names_do_not_make_a_namesake():
    with closing(family()) as c:
        text(c, "Ada Fern daughter of Max Doe and Cora Pool.")
        (group,) = gaps(ready(c), person="ada")
        assert "competing_candidates" not in group["reasons"]
        assert group["observations"][0]["matches"] == [["max"], ["cora"]]
        text(c, "Ada Fern daughter of Max Doe, and Cora Pool daughter of Ella Fern.")
        assert gaps(c, person="ada")[0]["candidates"] == ["max"]


def test_parent_slots_and_english_article():
    with closing(family()) as c:
        text(c, "Ada Fern daughter of Ella Fern a weaver.")
        assert not gaps(ready(c), person="ada")
        text(c, "Ada Fern daughter of Max Doe and Cora Pool.")
        assert gaps(c, person="ada")[0]["reasons"][0] == "different_parent"
        link(c, "bram", "ada", "father")
        text(c, "Ada Fern daughter of Max Doe.")
        assert gaps(c, person="ada")[0]["reasons"][0] == "different_parent"
        text(c, "Ada Fern daughter of Unknown Spruce.")
        assert not gaps(c, person="ada")


def test_unassigned_act_without_participation():
    with closing(family()) as c:
        c.execute("INSERT INTO records(id,kind,volume_id,source_file) VALUES ('loose','marriage','v','')")
        text(c, "Bram Pool son of Max Doe", rid="loose")
        (item,) = gaps(ready(c), record="loose")
        assert item["kind"] == "pointer" and "max" not in json.dumps(item)
        text(c, "Bram Pool dite Max Doe", lang="", rid="loose")
        assert not gaps(c, record="loose")
        c.execute("UPDATE events SET status='disputed' WHERE id='a'")
        c.execute("UPDATE event_participants SET recorded_json='{}' WHERE event_id='a'")
        text(c, "Ada Fern daughter of Max Doe")
        assert not gaps(c, record="fern_42")
