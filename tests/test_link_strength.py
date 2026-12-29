"""Link strength and line ends on the ancestor charts. All people are invented."""
from __future__ import annotations

import ast
import json
import os
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (ROOT, os.path.join(ROOT, "tests")) if p not in sys.path]

from engine.core.reports import chart_steps, line_end_reasons, line_ends_report, weak_links_report  # noqa: E402
from test_line_reports import FAMILY, LIVING, add_log, build, mark_unnamed, recompute, write_research  # noqa: E402


@pytest.fixture
def family():
    return build(FAMILY, LIVING)


@pytest.mark.parametrize("module,forbidden", [
    ("reports", {"couple_chart"}),
    ("ancestry", {"reports"}),
    ("db", {"reports"}),
    ("ancestry_query", {"reports", "couple_chart", "ancestry"}),
    ("ancestry_visibility", {"reports", "couple_chart", "ancestry"}),
    ("query_values", {"reports", "couple_chart"}),
])
def test_ancestry_read_dependencies(module, forbidden):
    """Include local imports, such as the ones in sync and chart marking."""
    source = Path(ROOT, "engine", "core", module + ".py").read_text(encoding="utf-8")
    imports = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), "engine.core")
            imports.add(base)
            imports.update(f"{base}.{alias.name}" for alias in node.names)
    assert not imports.intersection("engine.core." + name for name in forbidden)


# Steps and who stands behind an uncertain one --------------------------------------------------------------------


def test_each_link_carries_its_strength(family):
    found = chart_steps(family, "p_nora")
    links = {child_parent: s for child_parent, s in found["links"].items()}
    assert links[("p_nora", "p_paul")] == links[("p_nora", "p_jane")] == "known"     # both living
    assert links[("p_jane", "p_ida")] == "known"                                     # family knowledge, a grandparent
    assert links[("p_paul", "p_karl")] == "doc" and links[("p_karl", "p_josef")] == "prob"
    assert links[("p_matej", "p_vit")] == "mh" and links[("p_tom", "p_marie")] == "none"


def test_uncertain_people_are_those_no_solid_route_reaches(family):
    found = chart_steps(family, "p_nora")
    assert found["uncertain"] == {"p_josef", "p_matej", "p_eva", "p_vit", "p_marie"}
    assert found["ancestors"] == 13
    summary = weak_links_report(family)["summary"]
    # The report also counts the grandmother whom only the family vouches for.
    assert summary["ancestors"] == 13 and summary["ancestors"] - summary["documented_only"] == 6


def test_family_knowledge_counts_as_known_only_up_to_the_grandparents():
    con = build([("p_nora", "f", "father", "fam"), ("f", "gf", "father", "fam"), ("gf", "ggf", "father", "fam"),
                 ("ggf", "gggf", "father", "doc")])
    found = chart_steps(con, "p_nora")
    assert [found["links"][k] for k in (("p_nora", "f"), ("f", "gf"), ("gf", "ggf"))] == ["known", "known", "fam"]
    assert found["uncertain"] == {"ggf", "gggf"}


@pytest.mark.parametrize("strength,style", [(None, "none"), ("prob", "prob"), ("mh", "mh"), ("unk", "none")])
def test_other_evidence_near_the_root_stays_uncertain(strength, style):
    con = build([("p_nora", "f", "father", "doc"), ("f", "gf", "father", strength)])
    found = chart_steps(con, "p_nora")
    assert found["links"][("f", "gf")] == style and found["uncertain"] == {"gf"}


def test_a_repeated_ancestor_with_one_solid_route_is_certain():
    con = build([("p_nora", "f", "father", "doc"), ("p_nora", "m", "mother", "doc"), ("f", "gf", "father", "prob"),
                 ("m", "gf", "father", "doc"), ("gf", "ggf", "father", "doc")])
    assert chart_steps(con, "p_nora")["uncertain"] == set()


def test_a_chart_can_start_above_the_root_or_off_the_line(family):
    above = chart_steps(family, "p_josef")
    assert above["uncertain"] == {"p_vit"} and above["ancestors"] == 3
    assert chart_steps(family, "p_jane")["links"][("p_jane", "p_ida")] == "known"
    con = build(FAMILY + [("stray", "stray_f", "father", "prob"), ("stray_f", "stray_gf", "father", "doc")], LIVING)
    off = chart_steps(con, "stray")
    assert off["links"] == {("stray", "stray_f"): "prob", ("stray_f", "stray_gf"): "doc"}
    assert off["uncertain"] == {"stray_f", "stray_gf"}


def test_a_workspace_without_a_root_still_has_strengths(family):
    family.execute("UPDATE _meta SET value='{}' WHERE key='project_json'")
    assert chart_steps(family, "p_karl")["links"][("p_karl", "p_josef")] == "prob"


def test_adoptive_and_disputed_parents_make_nobody_uncertain():
    con = build([("p_nora", "f", "father", "doc"), ("f", "adopter", "adoptive_father", "prob"),
                 ("adopter", "far", "father", "doc")])
    found = chart_steps(con, "p_nora")
    assert ("f", "adopter") not in found["links"] and found["uncertain"] == set()


# Why a line ends -------------------------------------------------------------------------------------------------


def item(status, reason=None):
    kind = {"cekame": "odeslani", "uzavreno": "uzavreni"}.get(status)
    items = {"Q": {"id": "Q", "title": "Secret title", "person_ids": ["p_ida"], "status": status}}
    events = [dict({"id": "e", "date": "2026-10-15", "kind": kind, "item_ids": ["Q"]},
                   **({"reason": reason} if reason else {"request_id": "rq"}))] if kind else []
    return items, events


def coverage(con, lid, *years):
    con.execute("UPDATE search_log SET coverage_json=? WHERE id=?", (json.dumps(
        [{"repository": "Milltown", "checked": "register", "access": "browser", "years": y} for y in years]), lid))


def reason(con, root, pid="p_ida"):
    con.commit()
    return line_end_reasons(con, str(root))[pid]


def test_ends_are_those_of_the_report(family, tmp_path):
    ends = {e["person"]["id"]: [m["role"] for m in e["missing"]] for e in line_ends_report(family, str(tmp_path))["ends"]}
    assert {pid: e["missing"] for pid, e in line_end_reasons(family, str(tmp_path)).items()} == ends


@pytest.mark.parametrize("status,closing,code", [("cekame", None, "waiting"), ("probiha", None, "in_progress"),
                                                 ("uzavreno", "vycerpano", "exhausted"), ("k_provereni", None, "to_check")])
def test_reason_from_a_research_item(family, tmp_path, status, closing, code):
    write_research(tmp_path, *item(status, closing))
    assert reason(family, tmp_path) == {"missing": ["father", "mother"], "code": code, "years": ""}


def test_a_search_comes_after_open_work_and_before_the_list(family, tmp_path):
    add_log(family, "l1", "p_ida", "2026-11-01")
    write_research(tmp_path, *item("k_provereni"))
    assert reason(family, tmp_path)["code"] == "not_found"
    write_research(tmp_path, *item("uzavreno", "vyreseno"))
    assert reason(family, tmp_path)["code"] == "not_found"
    write_research(tmp_path, *item("probiha"))
    assert reason(family, tmp_path)["code"] == "in_progress"


@pytest.mark.parametrize("years,shown", [
    (["1838-1846"], "1838\u20131846"), (["1838\u20131840", "1841-1846"], "1838\u20131846"), (["1850"], "1850"),
    (["1838-1840", "1850-1852"], "1838\u20131840, 1850\u20131852"), (["1838-1840", "1850", "1860"], ""),
    (["about 1840"], ""), (["1846-1838"], ""), ([None], ""), ([1840], "1840"), ([], "")])
def test_years_of_the_latest_search(family, tmp_path, years, shown):
    add_log(family, "l0", "p_ida", "2026-01-01")
    coverage(family, "l0", "1700-1710")
    add_log(family, "l1", "p_ida", "2026-11-01")
    coverage(family, "l1", *years)
    assert reason(family, tmp_path) == {"missing": ["father", "mother"], "code": "not_found", "years": shown}


def test_other_searches_and_none(family, tmp_path):
    assert reason(family, tmp_path)["code"] == "no_search"
    add_log(family, "l1", "p_ida", "2026-11-01", how="name")
    assert reason(family, tmp_path)["code"] is None      # a name match may be someone else: claim nothing
    add_log(family, "l2", "p_ida", "2026-11-02", outcome="limited")
    assert reason(family, tmp_path)["code"] == "searched"


def test_an_unnamed_parent_shows_only_when_the_mark_may_be_shown(family, tmp_path):
    mark_unnamed(family, "p_vit", "father", "mother")
    family.execute("UPDATE person_computed SET birth_year=1780 WHERE person_id='p_vit'")
    assert reason(family, tmp_path, "p_vit")["code"] == "unnamed"
    family.execute("UPDATE person_computed SET birth_year=1990 WHERE person_id='p_vit'")
    assert reason(family, tmp_path, "p_vit")["code"] is None


def test_a_restricted_birth_or_person_gives_no_reason(family, tmp_path):
    add_log(family, "l1", "p_ida", "2026-11-01")
    coverage(family, "l1", "1838-1846")
    family.execute("UPDATE persons SET extra_json=? WHERE id='p_ida'", (json.dumps({"restricted_events": ["birth"]}),))
    assert reason(family, tmp_path) == {"missing": ["father", "mother"], "code": None, "years": ""}
    family.execute("UPDATE persons SET extra_json='{}', privacy='restricted' WHERE id='p_ida'")
    family.commit()
    assert "p_ida" not in line_end_reasons(family, str(tmp_path))


# The poster ------------------------------------------------------------------------------------------------------

from engine.core.ancestry import build_ancestry, mark_steps  # noqa: E402
from engine.core.charts import render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from engine.core.pedigree_layout import CHART_WORDS, layout_pedigree  # noqa: E402
from test_descendant_chart import _assert_clean, joined  # noqa: E402

GREEN, OCHRE = "#2F6A3B", "#94600F"


def test_shared_pedigree_exercises_every_step_and_reason_and_the_poster_can_word_them():
    from engine.core.ancestry_query import LineEndCode, _LINK_STRENGTH

    fixture = json.loads(Path(ROOT, "tests", "fixtures", "pedigree.json").read_text(encoding="utf-8"))
    steps = {step for _, _, step in fixture["parent_steps"]}
    codes = {code for _, _, code, _ in fixture["line_ends"] if code}
    assert steps == set(_LINK_STRENGTH) | {"known"}
    assert codes == {reason.value for reason in LineEndCode}
    keys = steps | (codes - {"unnamed"}) | {"unnamed_both", "unnamed_father", "unnamed_mother"}
    for locale in ("en", "cs", "fr"):
        for key in keys:
            assert CHART_WORDS[locale][key].strip(), (locale, key)
        assert "{years}" in CHART_WORDS[locale]["not_found_years"]


def draw(con, root, start="p_nora", layout="poster", locale="en", audience="private", generations=None):
    chart = build_ancestry(con, start, generations=generations or 10, locale=locale, audience=audience)
    mark_steps(con, chart, str(root))
    return chart, layout_pedigree(chart, layout, auto=generations is None)


def shape(sheet, name):
    return next(s for s in sheet.pages[0].cards if s.card is not None and s.card.name == name)


def lines_to(sheet, name):
    """The connector pieces that end at this person's card."""
    box = shape(sheet, name).box
    y = box.y + box.h / 2
    return [ln for ln in sheet.pages[0].lines if abs(ln.points[-1][0] - box.x) < 0.01 and abs(ln.points[-1][1] - y) < 0.01]


def test_steps_and_cards_by_position(family, tmp_path):
    chart, _ = draw(family, tmp_path)
    # A link that touches a hidden person claims nothing.
    assert chart.steps == {2: "hidden", 3: "hidden", 4: "hidden", 5: "hidden", 6: "hidden", 7: "hidden", 8: "prob", 9: "doc",
                           12: "doc", 13: "none", 16: "doc", 17: "doc", 32: "mh", 33: "hidden"}
    assert chart.uncertain == {8, 13, 16, 17, 32}
    assert set(chart.ends) == {5, 7, 9, 12, 13, 17, 32, 33}


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("locale", ["en", "cs", "fr"])
def test_the_drawing_is_clean_and_words_carry_the_meaning(family, tmp_path, layout, min_pt, locale):
    _, sheet = draw(family, tmp_path, layout=layout, locale=locale)
    _assert_clean(sheet, min_pt)
    w, text = CHART_WORDS[locale], joined(sheet)
    for key in ("prob", "mh", "none", "behind", "stops"):
        assert w[key] in text, key
    assert w["no_search"] in text and w["count"].format(n=5, all=13) in text
    assert w["fam"] not in text       # the legend lists only what the chart contains


def test_line_patterns(family, tmp_path):
    _, sheet = draw(family, tmp_path)
    solid, dashed, dotted = (lines_to(sheet, n)[0] for n in ("Anna Elm", "Josef Alder", "Vit Alder"))
    assert solid.color == GREEN and solid.dash is None
    assert dashed.color == OCHRE and dashed.dash and dotted.dash and dotted.dash != dashed.dash
    assert all(ln.color == "line-strong" and ln.dash is None for ln in lines_to(sheet, "Karl Alder"))
    assert shape(sheet, "Josef Alder").evidence == shape(sheet, "Matej Alder").evidence == "uncertain"
    assert shape(sheet, "Anna Elm").evidence == "doc"
    assert lines_to(sheet, "Matej Alder")[0].color == GREEN      # a documented step behind a probable one


def test_the_two_solid_lines_differ_without_colour(tmp_path):
    con = build([("a", "f", "father", "doc"), ("a", "m", "mother", "fam")], root="a")
    _, sheet = draw(con, tmp_path, start="a")
    documented, known = lines_to(sheet, "f")[0], lines_to(sheet, "m")[0]
    assert documented.dash is None and known.dash is None and known.width_pt < documented.width_pt


def test_parents_of_equal_strength_share_one_label(tmp_path):
    con = build([("a", "f", "father", "prob"), ("a", "m", "mother", "prob"), ("f", "ff", "father", "prob"),
                 ("f", "fm", "mother", "mh")], root="a")
    _, sheet = draw(con, tmp_path, start="a")
    labels = [t.text for t in sheet.pages[0].texts if t.text in ("probable", "other tree")]
    # One for both parents, one each for the grandparents, and one in the legend, which has the long form.
    assert sorted(labels) == ["other tree"] + ["probable"] * 3


def test_a_repeated_uncertain_person_is_dashed_at_every_place(tmp_path):
    con = build([("a", "f", "father", "doc"), ("a", "m", "mother", "doc"), ("f", "g", "father", "prob"),
                 ("m", "g", "father", "prob")], root="a")
    chart, _ = draw(con, tmp_path, start="a")
    assert chart.uncertain == {4, 6}


def test_ends_stop_with_a_mark_and_a_reason(family, tmp_path):
    add_log(family, "l1", "p_rosa", "2026-11-01")
    coverage(family, "l1", "1838-1846")
    family.commit()
    chart, sheet = draw(family, tmp_path)
    assert "Last search 1838\u20131846: not found" in joined(sheet)
    # Matej's father is known, so only his mother's place says why it is empty.
    assert chart.ends[33] == {"missing": ["mother"], "code": "no_search", "years": ""} and 16 not in chart.ends


def test_someone_off_the_direct_line_gets_marks_without_reasons(tmp_path):
    con = build(FAMILY + [("stray", "stray_f", "father", "prob")], LIVING)
    chart, sheet = draw(con, tmp_path, start="stray")
    assert chart.ends == {2: {"missing": ["father", "mother"], "code": None, "years": ""},
                          3: {"missing": ["mother"], "code": None, "years": ""}}
    assert CHART_WORDS["en"]["stops"] in joined(sheet) and CHART_WORDS["en"]["no_search"] not in joined(sheet)


def test_an_ancestor_beyond_the_edge_is_not_an_end(family, tmp_path):
    chart, _ = draw(family, tmp_path, generations=3)
    assert 8 not in chart.ends and 16 not in chart.ends


@pytest.mark.parametrize("change", ["UPDATE persons SET privacy='restricted' WHERE id='p_josef'",
                                    "UPDATE person_computed SET is_living=1 WHERE person_id='p_josef'"])
def test_a_hidden_parent_leaves_no_trace(family, tmp_path, change):
    family.execute(change)
    family.commit()
    chart, sheet = draw(family, tmp_path)
    assert chart.steps[8] == "hidden" and 4 not in chart.ends and 8 not in chart.ends and 8 not in chart.uncertain
    shared, page = draw(family, tmp_path, start="p_karl", audience="shared")
    text = joined(page)
    assert shared.ends == {} and "Josef Alder" not in text
    for key in ("stops", "no_search", "waiting", "not_found"):
        assert CHART_WORDS["en"][key].split("{")[0] not in text
    assert "ancestors stand" not in text


def test_a_shared_chart_draws_no_line_to_a_blank_slot_with_nobody_behind(family, tmp_path):
    family.execute("UPDATE persons SET privacy='restricted' WHERE id='p_anna'")
    family.commit()
    _, sheet = draw(family, tmp_path, start="p_karl", audience="shared")
    blank = next(s for s in sheet.pages[0].cards if s.kind == "blank")
    assert not [ln for ln in sheet.pages[0].lines if abs(ln.points[-1][0] - blank.box.x) < 0.01
                and blank.box.y < ln.points[-1][1] < blank.box.bottom]


@pytest.fixture(scope="module")
def deep(tmp_path_factory):
    from test_couple_chart import _deepest_husband, _large
    root, con = _large(tmp_path_factory.mktemp("deep"))
    yield root, con, _deepest_husband(con)
    con.close()


def test_a_route_through_a_restricted_person_never_shows_on_a_shared_chart(tmp_path):
    """Two trees that differ only in how a hidden mother is linked to the grandfather give the same shared chart."""
    pages = []
    for hidden in ([("m", "g", "father", "doc")], [("m", "g", "father", "prob")], []):
        con = build([("a", "f", "father", "doc"), ("a", "m", "mother", "doc"), ("f", "g", "father", "prob"),
                     ("g", "gg", "father", "doc")] + hidden, root="a")
        con.execute("UPDATE persons SET privacy='restricted' WHERE id='m'")
        con.commit()
        out = tmp_path / f"{len(pages)}.html"
        render_chart(con, str(tmp_path), str(out), kind="pedigree", person="a", locale="en", audience="shared")
        chart = build_ancestry(con, "a", generations=5, locale="en", audience="shared")
        mark_steps(con, chart, str(tmp_path))
        assert chart.uncertain == {4, 8}
        pages.append(out.read_text(encoding="utf-8"))
    assert pages[0] == pages[1] == pages[2]


def test_a_hidden_route_beyond_the_drawn_generations_does_not_show_either(tmp_path):
    con = build([("a", "f", "father", "doc"), ("a", "m", "mother", "doc"), ("f", "g", "father", "prob"),
                 ("m", "far", "mother", "doc"), ("far", "g", "father", "doc")], root="a")
    con.execute("UPDATE persons SET privacy='restricted' WHERE id='far'")
    chart = build_ancestry(con, "a", generations=1, locale="en", audience="shared")
    assert not chart.withheld_people
    chart = build_ancestry(con, "a", generations=2, locale="en", audience="shared")
    chart.withheld_people = []      # as when the walk stopped below the restricted person
    mark_steps(con, chart, str(tmp_path))
    assert chart.uncertain == {4}


def end_bars(sheet, box):
    """End marks that stand on the right edge of a card or beside it."""
    return [ln for ln in sheet.pages[0].lines if ln.color == "ink-soft" and ln.points[0][0] == ln.points[1][0]
            and box.right - 0.01 <= ln.points[0][0] < box.right + 20 and box.y <= ln.points[0][1] <= box.bottom]


@pytest.mark.parametrize("change", ["UPDATE persons SET privacy='restricted' WHERE id='g'",
                                    "UPDATE person_computed SET is_living=1 WHERE person_id='g'"])
def test_a_hidden_person_claims_nothing_at_any_of_their_places(tmp_path, change):
    con = build([("a", "f", "father", "doc"), ("a", "m", "mother", "doc"), ("f", "g", "father", "prob"),
                 ("m", "g", "father", "prob")], root="a")
    con.execute(change)
    con.commit()
    chart, sheet = draw(con, tmp_path, start="a")
    assert {c.kind for c in chart.cards() if c.pos in (4, 6)} == {"withheld", "repeat"}
    assert chart.steps[4] == chart.steps[6] == "hidden" and chart.uncertain == set()
    assert "probable" not in joined(sheet)


def test_an_empty_place_has_an_end_mark(family, tmp_path):
    _, sheet = draw(family, tmp_path)
    assert end_bars(sheet, shape(sheet, "mother unknown").box)
    assert end_bars(sheet, shape(sheet, "Anna Elm").box) and not end_bars(sheet, shape(sheet, "Karl Alder").box)


def test_a_parent_the_records_do_not_name_counts_as_an_end(family, tmp_path):
    mark_unnamed(family, "p_matej", "mother")
    family.execute("UPDATE person_computed SET birth_year=1780 WHERE person_id='p_matej'")
    family.commit()
    chart, sheet = draw(family, tmp_path)
    assert next(c for c in chart.cards() if c.pos == 33).kind == "unnamed" and chart.ends[33]["missing"] == ["mother"]
    # The card says it already, and couple_render gives it a bar.
    assert CHART_WORDS["en"]["unnamed_mother"] not in joined(sheet)


@pytest.mark.parametrize("layout", ["poster", "page"])
def test_someone_without_recorded_parents_alone_on_the_chart(family, tmp_path, layout):
    _, sheet = draw(family, tmp_path, start="p_vit", layout=layout)
    assert end_bars(sheet, shape(sheet, "Vit Alder").box)
    assert CHART_WORDS["en"]["stops"] in joined(sheet) and CHART_WORDS["en"]["no_search"] in joined(sheet)


def test_a_repeated_person_on_a_solid_route_has_a_solid_outline(tmp_path):
    con = build([("a", "f", "father", "doc"), ("a", "m", "mother", "doc"), ("f", "g", "father", "doc"),
                 ("m", "g", "father", "prob")], root="a")
    out = tmp_path / "p.html"
    render_chart(con, str(tmp_path), str(out), kind="pedigree", person="a", locale="en")
    cards = [r for r in out.read_text(encoding="utf-8").split("<rect")[1:] if 'stroke="#9E3B2B"' in r]
    assert len(cards) == 1 and not [r for r in cards if "stroke-dasharray" in r.split("/>")[0]]


def test_no_marking_shrinks_the_names_by_more_than_a_quarter(family, tmp_path, monkeypatch):
    from engine.core import pedigree_layout
    asked = []
    real = pedigree_layout._Pedigree
    monkeypatch.setattr(pedigree_layout, "_Pedigree", lambda *a: asked.append((a[-1], a[3])) or real(*a))
    draw(family, tmp_path, layout="page")
    plain = min(size for marking, size in asked if marking == 0)     # the first that fits ends the search
    assert all(size >= plain * 0.75 for marking, size in asked if marking)


@pytest.mark.parametrize("layout", ["poster", "page"])
def test_labels_and_reasons_never_cost_a_generation(deep, layout):
    root, con, person = deep
    chart = build_ancestry(con, person, generations=10, locale="en")
    plain = layout_pedigree(chart, layout)
    mark_steps(con, chart, str(root))
    marked = layout_pedigree(chart, layout)
    assert marked.generations == plain.generations
    assert any(w.startswith("Left out") for w in marked.warnings) == (layout == "page")   # and the report says so
    _assert_clean(marked, 10 if layout == "poster" else 7)


def test_the_report_counts_and_the_html_has_no_ids(family, tmp_path):
    out = tmp_path / "p.html"
    report = render_chart(family, str(tmp_path), str(out), kind="pedigree", person="p_nora", locale="en")
    assert report["uncertain_ancestors"] == 5 and report["line_ends"] == 8
    html = out.read_text(encoding="utf-8")
    assert "p_josef" not in html and 'stroke-dasharray' in html
