import json
from contextlib import closing

import pytest
from test_connection_gaps import father, gaps
from test_connection_index import act, family, link, people, ready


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
        text(c, "Ada Fern daughter of the late Bram Pool and Ella Fern.")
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
    "names", ["Max et de Ella Fern", "Max Doe et de Ella", "Max et de Ella", "Max Doe et de Ella Fern"]
)
def test_french_pair_repeats_two_links(names):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        ready(c)
        text(c, f"Ada Fern fille de {names}", "fr")
        assert not gaps(c, person="ada")


@pytest.mark.parametrize(
    "phrase",
    [
        "de Max Doe et de défunte Ella Fern",
        "de Max Doe et de deffuncte Ella Fern",
        "de vivant Max Doe et de vivante Ella Fern",
        "de Max Doe et d'Ella Fern",
        "de Max Doe et d’Ella Fern",
        "d’Ella Fern et de défunt Max Doe",
        "du sieur Max Doe et de Ella Fern",
    ],
)
def test_french_status_and_elision_repeat_linked_parents(phrase):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        text(c, f"Ada Fern fille {phrase}.", "fr")
        assert not gaps(ready(c), person="ada")


@pytest.mark.parametrize(
    "reading",
    ["Ella Fenn", "Ella F.", "Ella Fe", "Ella Ferne", "Elise", "la nommée Ella Fern", "son épouse", "défunte"],
)
def test_uncertain_parent_reading_keeps_the_act_without_a_conflict(reading):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name='Ella F' WHERE id='bram'")
        text(c, f"Ada Fern fille de Max Doe et de {reading}.", "fr")
        (item,) = gaps(ready(c), person="ada")
        assert item["reasons"][0] == "uncertain_reading"
        assert not item["candidates"] and reading not in json.dumps(item, ensure_ascii=False)
        assert item["observations"][0]["matches"] == [[], []]


@pytest.mark.parametrize("names", [
    "Max Doe et de Elise Fern", "Max Doe et d'Elise Fern", "Max Doe et d’Elise Fern",
    "Max Doe et de Ella Bois", "Max Doe et de Ella née Bois", "Max Doe et de Rose Pin", "Rose Pin et de Luc Bois",
])
def test_unresolved_names_keep_stronger_evidence_in_the_same_act(names):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        ready(c)
        weak = "Ada Fern fille de Max Doe et de Ella Fenn"
        strong = f"Ada Fern fille de {names}"
        source = f"{weak}. {strong}."
        text(c, source, "fr")
        (item,) = gaps(c, person="ada")
        assert item["reasons"][0] == "different_parent" and not item["candidates"]
        assert item["record_count"] == 1
        assert [source[slice(*r["span"])] for r in item["observations"]] == [weak, strong]


@pytest.mark.parametrize("linked,reading", [
    ("Magdeleine", "Magdelaine"), ("Madeleine", "Magdeleine"), ("Jehan", "Jean"),
    ("Jean-Baptiste", "Baptiste"), ("Baptiste", "Jean-Baptiste"),
    ("Marie", "Marianna"), ("Franka", "Franz"),
])
def test_possible_given_name_variant_does_not_identify_a_parent(linked, reading):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name=? WHERE id='ella'", (linked + " Pool",))
        text(c, f"Ada Fern fille de Max et de {reading} Pool.", "fr")
        (item,) = gaps(ready(c), person="ada")
        assert item["reasons"][0] == "uncertain_reading"
        assert not item["candidates"] and item["observations"][0]["matches"] == [[], []]


def test_french_variant_with_a_sibling_namesake_keeps_other_evidence():
    with closing(family()) as c:
        people(c, {"child": "Jeanne Morel", "dad": "Paul Morel", "mom": "Magdeleine Morel"})
        link(c, "dad", "child", "father")
        link(c, "mom", "child")
        act(c, "first", "child", year=1750)
        clause = "Jeanne Morel, fille de Paul et de Magdelaine Morel"
        source = f"Bapt. Le 12e 8bre 1750 a été baptisée {clause}, mariés. A été parrain …"
        text(c, source, "fr", rid="r_first")
        (before,) = gaps(ready(c), record="r_first")
        assert before["reasons"][0] == "uncertain_reading"
        assert source[slice(*before["observations"][0]["span"])] == clause
        people(c, {"sister": "Magdelaine Morel"})
        act(c, "second", "sister", year=1758)
        link(c, "dad", "sister", "father")
        assert gaps(ready(c), record="r_first")[0]["candidates"] == ["sister"]
        link(c, "mom", "sister")
        (item,) = gaps(ready(c), record="r_first")
        assert item["reasons"][0] == "uncertain_reading" and not item["candidates"]
        assert item["observations"] == before["observations"]
        c.execute("UPDATE persons SET full_name='Elise Morel' WHERE id='mom'")
        assert gaps(ready(c), record="r_first")[0]["candidates"] == ["sister"]
        c.execute("UPDATE persons SET full_name='Magdeleine Morel' WHERE id='mom'")
        people(c, {"other1": "Magdelaine Morel", "other2": "Magdelaine Morel"})
        father(c, "first", "sister")
        structured, clause_group = sorted(gaps(ready(c), record="r_first"), key=lambda g: g["role"])
        assert structured["candidates"] == ["sister"]
        assert clause_group["reasons"][0] == "different_parent"
        assert clause_group["observations"][0]["matches"] == [[], ["other1", "other2"]]
        c.execute("UPDATE relationships SET status='disputed' WHERE id='rel_mom_child'")
        missing = next(g for g in gaps(ready(c), record="r_first") if g["role"] == "parent")
        assert missing["reasons"][0] == "competing_candidates"
        assert missing["candidates"] == ["other1", "other2", "sister"]


@pytest.mark.parametrize("given,surname,reason", [
    ("Magdeleine", "Rivière", "uncertain_reading"),
    ("Madeleine", "Rivière", "uncertain_reading"),
    ("Elise", "Rivière", "different_parent"),
    ("Magdeleine", "Rive", "different_parent"),
])
def test_french_given_variant_needs_an_exact_surname_component(given, surname, reason):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name='Madeleine Lenoir-Rivière' WHERE id='ella'")
        text(c, f"Ada Fern fille de Max et de {given} {surname}.", "fr")
        (item,) = gaps(ready(c), person="ada")
        assert item["reasons"][0] == reason and not item["candidates"]
        assert item["observations"][0]["matches"] == [[], []]


def test_compound_name_keeps_distinct_given_names_and_exact_leads():
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name='Jean-Baptiste Pool' WHERE id='max'")
        text(c, "Ada Fern fille de Jean-Pierre Pool et de Ella Fern.", "fr")
        assert gaps(ready(c), person="ada")[0]["reasons"][0] == "different_parent"
        c.execute("UPDATE persons SET full_name='Baptiste Pool' WHERE id='bram'")
        text(c, "Ada Fern fille de Baptiste Pool et de Ella Fern.", "fr")
        assert gaps(ready(c), person="ada")[0]["candidates"] == ["bram"]


def test_single_parent_reading_with_a_linked_given_name():
    with closing(family()) as c:
        text(c, "Ada Fern fille de Max Doe et ...", "fr")
        assert gaps(ready(c), person="ada")[0]["observations"][0]["matches"] == [["max"]]
        link(c, "max", "ada", "father")
        ready(c)
        text(c, "Ada Fern fille de Ella Fern et de Max Dae.", "fr")
        assert gaps(c, person="ada")[0]["reasons"][0] == "uncertain_reading"
        text(c, "Ada Fern fille de Max Doe et ...", "fr")
        assert gaps(c, person="ada")[0]["reasons"][0] == "uncertain_reading"
        text(c, "Ada Fern fille de Ella Fenn.", "fr")
        assert gaps(c, person="ada")[0]["reasons"][0] == "uncertain_reading"
        text(c, "Ada Fern fille de Ella Bois.", "fr")
        assert gaps(c, person="ada")[0]["reasons"][0] == "different_parent"
        c.execute("UPDATE persons SET full_name='Ella' WHERE id='ella'")
        (item,) = gaps(ready(c), person="ada")
        assert item["reasons"][0] == "uncertain_reading" and not item["candidates"]


def test_elision_preserves_missing_parent_and_original_span():
    with closing(family()) as c:
        clause = "Ada Fern fille d’Iris\nLark et de défunte Ella Fern"
        text(c, "À. " + clause + ".", "fr")
        (item,) = gaps(ready(c), person="ada")
        assert item["candidates"] == ["iris", "other"] and item["role"] == "parent"
        assert item["reasons"][0] == "competing_candidates"
        (row,) = item["observations"]
        assert row["span"] == [3, len(clause) + 3] and row["matches"] == [["iris", "other"], []]
        assert not row["spelling_difference"]
        text(c, "Ada Fern fille de Ella Fern et de vivant Max Doe.", "fr")
        (item,) = gaps(c, person="ada")
        assert item["reasons"][0] == "missing_link" and item["candidates"] == ["max"]
        text(c, "Ada Fern fille de Ella Fern et de Luc F.", "fr")
        (item,) = gaps(c, person="ada")
        assert item["reasons"][0] == "missing_link" and not item["candidates"]
        c.execute("UPDATE persons SET living_override=1 WHERE id='iris'")
        text(c, clause, "fr")
        assert not gaps(ready(c), person="ada")


def test_french_short_name_clears_only_one_link_and_keeps_other_leads():
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        ready(c)
        for names in ("Max Doe et de Elise Fern", "Max et de Max Doe", "Max Bois et de Ella"):
            text(c, f"Ada Fern fille de {names}", "fr")
            (item,) = gaps(c, person="ada")
            assert item["reasons"][0] == "different_parent" and not item["candidates"]
            assert "Elise" not in json.dumps(item)
        father(c, pid="bram")
        text(c, "Ada Fern fille de Max et de Ella. Ada Fern fille de Max et de Iris Lark.", "fr")
        structured, clause = sorted(gaps(c, person="ada"), key=lambda g: g["role"])
        assert structured["candidates"] == ["bram"] and structured["reasons"][0] == "different_parent"
        assert clause["candidates"] == ["iris", "other"]
        (row,) = clause["observations"]
        assert row["matches"] == [[], ["iris", "other"]]


@pytest.mark.parametrize(
    "name,phrase", [("Louis", "fils de Louis, cultivateur"), ("Maxime", "fille de Maxime ensuite de Clairpin")]
)
def test_french_given_name_at_clause_boundary(name, phrase):
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name=? WHERE id='ella'", (name + " Doe",))
        c.execute("UPDATE persons SET full_name=? WHERE id='bram'", (name + " Cultivateur",))
        c.execute("UPDATE persons SET full_name='Pierre Doe' WHERE id='max'")
        source = "À. Ada Fern " + phrase
        text(c, source.replace(name, "Pierre"), "fr")
        (item,) = gaps(ready(c), person="ada")
        assert not item["candidates"] and "Pierre" not in json.dumps(item)
        assert item["observations"][0]["span"] == [3, source.index(name) + len("Pierre")]
        text(c, source, "fr")
        assert not gaps(c, person="ada")
        text(c, f"Ada Fern fille de {name} Bois", "fr")
        assert gaps(c, person="ada")


@pytest.mark.parametrize(
    "parent,phrase",
    [
        ("Tomáš Novák", "zemřelého sedláka Tomáše Nováka"),
        ("Jan Černý", "Jana Černého"),
        ("Kašpar Veselý", "Kašpara Veselého"),
        ("Václav Novák", "Wenzela Nováka"),
        ("Jan Novák", "pana Jana Nováka"),
    ],
)
def test_czech_single_linked_repeat(parent, phrase):
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name=? WHERE id='ella'", (parent,))
        text(c, f"Ada Fern syn {phrase}", "cs")
        assert not gaps(ready(c), person="ada")
        text(c, f"Ada Fern syn Petra {phrase.split()[-1]}", "cs")
        assert gaps(c, person="ada")


@pytest.mark.parametrize("names,tail,reason", [
    ("Anny Dvořákové", "", "different_parent"),
    ("Jana Nováka a Anny roz. Dvořákové", "", "different_parent"),
    ("Jana Nováka a Anny roz. Dvořákové", " z Lhoty", "different_parent"),
    ("Anny Dvořákové", " ze Zálesí", "different_parent"),
    ("Anny Dvořákové", ", z neznámé obce", "different_parent"),
    ("Jana Nováka a Anny roz. Dvořákové", " další slova", "uncertain_reading"),
    ("Jana Nováka a A Dvořákové", " z Lhoty", "uncertain_reading"),
])
def test_czech_inflected_surname_at_a_boundary(names, tail, reason):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name='Jan Novák' WHERE id='max'")
        c.execute("UPDATE persons SET full_name='Alžběta Dvořáková' WHERE id='ella'")
        clause = f"Ada Fern dcera {names}"
        text(c, clause + tail + ".", "cs")
        (item,) = gaps(ready(c), person="ada")
        assert item["reasons"][0] == reason and not item["candidates"]
        assert item["observations"][0]["span"] == [0, len(clause)]


@pytest.mark.parametrize("wife,maiden,transition", [
    ("geho Manzielky", "rozene Dworzakowe", "S Katerzinau dczerau Jozeffa"),
    ("jeho manželky", "rozené Dvořákové", "s Kateřinou dcerou Josefa"),
])
def test_czech_marriage_parents_before_the_bride(wife, maiden, transition):
    with closing(family()) as c:
        people(c, {"son": "Matěj Novák", "dad": "Jakub Novák", "mom": "Alžběta Dvořáková"})
        act(c, "wed", "son", kind="marriage", subject_role="groom")
        c.execute("""UPDATE event_participants SET recorded_json='{"given":"Matieg","surname":"Nowak"}'
                     WHERE event_id='wed'""")
        link(c, "dad", "son", "father")
        link(c, "mom", "son")
        prefix = f"Matieg Nowak Syn Jakuba Nowaka a {wife}"
        clause = f"{prefix} Anny {maiden}"
        source = f"{clause} {transition} …"
        text(c, source, "cs", rid="r_wed")
        (item,) = gaps(ready(c), person="son")
        (row,) = item["observations"]
        assert row["span"] == [0, len(clause)] and row["field"] == "orig_text"
        assert row["spelling_difference"] and row["matches"] == [[], []]
        assert item["reasons"][0] == "different_parent"
        for unclear in (prefix, prefix + " Anny", prefix + ", Anny " + maiden,
                        clause + " s někým", clause + " s Kateřinou"):
            text(c, unclear, "cs", rid="r_wed")
            assert gaps(c, person="son")[0]["reasons"][0] == "uncertain_reading"
        text(c, source, "cs", rid="r_wed")
        c.execute("""UPDATE persons SET name_variants_json='[{"name":"Anna Dvořáková","record_id":"brook_17"}]'
                     WHERE id='mom'""")
        assert not gaps(ready(c), person="son")
        c.execute("UPDATE records SET private=1 WHERE id='brook_17'")
        assert gaps(c, person="son") == [item]


def test_linked_czech_inflections_take_precedence_over_exact_namesakes():
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name='Jan Novák' WHERE id='max'")
        c.execute("UPDATE persons SET full_name='Kateřina Dvořáková' WHERE id='ella'")
        text(c, "Ada Fern dcera Jana Nováka a Kateřiny roz. Dvořákové.", "cs")
        assert not gaps(ready(c), person="ada")
        c.execute("UPDATE persons SET full_name='Jana Nováka' WHERE id='bram'")
        c.execute("UPDATE persons SET full_name='Kateřiny Dvořákové' WHERE id='cora'")
        assert not gaps(ready(c), person="ada")
        text(c, "Ada Fern dcera Jana Nováka a Iris Lark.", "cs")
        assert gaps(c, person="ada")[0]["candidates"] == ["iris", "other"]
        for linked, lead in [("Novák", "Nováková"), ("Růže", "Růže"), ("Malý", "Malá")]:
            c.execute("UPDATE persons SET full_name=? WHERE id='max'", ("Jan " + linked,))
            c.execute("UPDATE persons SET full_name=? WHERE id='bram'", ("Jana " + lead,))
            text(c, f"Ada Fern dcera Jana {lead}.", "cs")
            assert gaps(ready(c), person="ada")[0]["candidates"] == ["bram"]


@pytest.mark.parametrize("linked,reading", [("Hájek", "Hájka"), ("Černý", "Černého")])
def test_czech_single_conflict_uses_the_linked_surname_stem(linked, reading):
    with closing(family()) as c:
        link(c, "max", "ada", "father")
        c.execute("UPDATE persons SET full_name=? WHERE id='max'", ("Jan " + linked,))
        text(c, f"Ada Fern dcera Petra {reading}.", "cs")
        (item,) = gaps(ready(c), person="ada")
        assert item["reasons"][0] == "different_parent" and not item["candidates"]


def test_distinct_czech_given_names_can_share_a_stem():
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name='Johann Novák' WHERE id='ella'")
        text(c, "Ada Fern dcera Johana Nováka", "cs")
        assert gaps(ready(c), person="ada")


@pytest.mark.parametrize("marker", ["rozené", "roz."])
def test_czech_prefixes_and_maiden_name_keep_unresolved_second_name(marker):
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name='Jan Novák' WHERE id='max'")
        c.execute("UPDATE persons SET full_name='Marie Dvořáková' WHERE id='ella'")
        link(c, "max", "ada", "father")
        text(c, f"Ada Fern syn Jana Nováka a Marie {marker} Dvořákové", "cs")
        assert not gaps(ready(c), person="ada")
        clause = f"Ada Fern syn zemřelého sedláka Jana Nováka a Marie {marker}\nPolní"
        text(c, "À. " + clause + ", svědek.", "cs")
        (item,) = gaps(c, person="ada")
        assert item["reasons"][0] == "different_parent" and not item["candidates"]
        assert item["observations"][0]["span"] == [3, 3 + len(clause)]
        text(c, "Ada Fern syn zemřelého sedláka Iris Lark a zesnulé učitelky Marie Dvořákové", "cs")
        (item,) = gaps(c, person="ada")
        assert item["observations"][0]["matches"] == [["iris", "other"], []]
        text(c, "Ada Fern syn Jana Nováka a Iris rozené, Lark", "cs")
        (item,) = gaps(c, person="ada")
        assert not item["candidates"]


@pytest.mark.parametrize(
    "language,phrase",
    [
        ("fr", "mariée avec Peter Reed, fille de feu"),
        ("fr", "marié avec Petra Reed, fils de"),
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
def test_spouse_phrase_leaves_the_speaker_unassigned(language, phrase):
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


def test_baptized_child_matches_only_mothers_recorded_form():
    with closing(family()) as c:
        c.execute("UPDATE persons SET full_name='Marie Fern' WHERE id='ada'")
        c.execute("UPDATE persons SET full_name='Marie Hájková' WHERE id='ella'")
        c.execute("""INSERT INTO event_participants(event_id,person_id,role,recorded_json,source_file)
                     VALUES ('a','ella','mother','{"given":"Marie","surname":"Anna"}','')""")
        text(c, "pokřtěna Marie Anna, dcera Václava H. a jeho manželky Marie Anny", "cs")
        (item,) = gaps(ready(c), record="fern_42")
        assert item["kind"] == "pointer" and not gaps(c, person="ella")
        text(c, "Matka Marie Anna, dcera Max Doe", "cs")
        (item,) = gaps(c, record="fern_42")
        assert item["subject_id"] == "ella" and item["candidates"] == ["max"]
