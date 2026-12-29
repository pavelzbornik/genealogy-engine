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


def test_accepted_inflected_parent_only_clears_its_own_clause():
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name='Jan Hájek' WHERE id='max'")
        c.execute("UPDATE persons SET full_name='Anna Hájková' WHERE id='ella'")
        text(c, "Ada Fern, dcera Anny Hájkové.", "cs")
        assert not gaps(ready(c), person="ada")
        # A single link cannot account for both parents, even when both stems agree.
        c.execute("UPDATE persons SET full_name='Jana Hájková' WHERE id='ella'")
        text(c, "Ada Fern, dcera Jana Hájka a Jany Hájkové.", "cs")
        assert gaps(c, person="ada")[0]["reasons"][0] == "missing_link"
        link(c, "max", "ada", "father")
        assert not gaps(ready(c), person="ada")
        text(c, "Ada Fern, dcera Jana Hájka a Marie Polní.", "cs")
        # No profile can settle the second name. Keep the citation for review.
        assert gaps(c, person="ada")
        text(c, "Ada Fern, dcera Iris Lark a Cora Pool.", "cs")
        assert gaps(c, person="ada")[0]["reasons"][0] == "different_parent"


def test_french_partial_name_does_not_identify_a_profile():
    with closing(family()) as c:
        act(c, "wed", "max", kind="marriage", subject_role="groom")
        c.execute("UPDATE persons SET full_name='Luc Pin' WHERE id='bram'")
        text(c, "Max Doe, fils de feu Luc.", "fr", rid="r_wed")
        (item,) = gaps(ready(c), person="max")
        assert not item["candidates"] and "Luc" not in json.dumps(item)
        link(c, "bram", "max", "father")
        assert not gaps(c, person="max")
        text(c, "Max Doe, fils de feu Luc et de Cora Pool.", "fr", rid="r_wed")
        assert gaps(c, person="max")[0]["candidates"] == ["cora"]
        text(c, "Max Doe, fils de feu Luc Bois.", "fr", rid="r_wed")
        assert gaps(c, person="max")


def test_french_namesakes_and_an_unresolved_second_parent():
    with closing(family()) as c:
        link(c, "iris", "ada", "father")
        text(c, "Ada Fern, fille de Iris Lark et de Ella Fern.", "fr")
        assert not gaps(ready(c), person="ada")
        text(c, "Ada Fern, fille de Iris Lark et de Max Doe.", "fr")
        (item,) = gaps(c, person="ada")
        assert item["candidates"] == ["max"] and item["reasons"][0] == "different_parent"
        text(c, "Ada Fern, fille de feu Max Doe et de Ella Fern.", "fr")
        assert gaps(c, person="ada")[0]["candidates"] == ["max"]
        text(c, "Ada Fern, fille de Ella Fern et de Rose Pin.", "fr")
        assert gaps(c, person="ada")


@pytest.mark.parametrize(
    "language,phrase",
    [
        ("en", "widow of Peter Reed, daughter of"),
        ("en", "widow of the late Peter Reed, daughter of"),
        ("fr", "veuve de Peter Reed, fille de"),
        ("fr", "veuve de feu Peter Reed, fille de"),
        ("fr", "veuve de défunt Peter Reed, fille de"),
        ("fr", "veuf de feue Petra Reed, fils de"),
        ("fr", "veuf de défunte Petra Reed, fils de"),
        ("it", "vedova di Peter Reed, figlia di"),
        ("it", "vedova del fu Peter Reed, figlia di"),
        ("de", "Witwe des Peter Reed, Tochter des"),
        ("de", "Witwe von Peter Reed, Tochter des"),
        ("de", "Witwe des verstorbenen Peter Reed, Tochter des"),
        ("cs", "vdova po Peter Reed, dcera"),
        ("la", "vidua Peter Reed, filia"),
    ],
)
def test_widows_clause_never_supplies_the_husbands_parents(language, phrase):
    with closing(family()) as c:
        act(c, "end", "ada", "bram", kind="death", role="spouse")
        speaker, spouse = ("Louis Fern", "Petra Reed") if "Petra" in phrase else ("Louisa Fern", "Peter Reed")
        c.execute("UPDATE persons SET full_name=? WHERE id='ada'", (speaker,))
        c.execute("UPDATE persons SET full_name=? WHERE id='bram'", (spouse,))
        text(c, f"{speaker}, {phrase} Max Doe.", language, rid="r_end")
        (item,) = gaps(ready(c), record="r_end")
        assert item["kind"] == "pointer" and "max" not in json.dumps(item)
        assert not gaps(c, person="bram")


def test_czech_baptism_shared_given_name_and_occupations():
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name='Anna Polní' WHERE id='ada'")
        c.execute("UPDATE persons SET full_name='Anna Hájková' WHERE id='ella'")
        c.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('a','ella','mother','')")
        text(c, "Křtěna Anna, matka Anna Polní, dcera Max Doe.", "cs")
        (item,) = gaps(ready(c), record="fern_42")
        assert item["kind"] == "pointer"
        for phrase in ("syn podruha", "dcera učitele"):
            text(c, f"Anna Hájková, {phrase}.", "cs")
            assert not gaps(c, record="fern_42")
        text(c, "Anna Hájková, dcera učitele Max Doe.", "cs")
        (item,) = gaps(c, record="fern_42")
        assert item["subject_id"] == "ella" and item["candidates"] == ["max"]


def test_czech_mother_label_without_a_structured_mother():
    with closing(family()) as c:
        text(c, "Křtěna Ada. Matka Ada Fern, dcera Max Doe.", "cs")
        (item,) = gaps(ready(c), record="fern_42")
        assert item["kind"] == "pointer"
