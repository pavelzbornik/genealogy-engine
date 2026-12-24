"""Couple chart: selection, privacy, layout limits and output. All people and places are invented."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
from engine.core.couple_chart import (  # noqa: E402
    SUPPORTED_LAYOUTS,
    ChartDoesNotFit,
    build_couple_chart,
    render_couple_chart,
)
from engine.core.couple_layout import layout_chart  # noqa: E402
from engine.core.chart_text import text_width  # noqa: E402


@pytest.fixture(scope="module")
def cs(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("cs"), "cs")
    yield root, con
    con.close()


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr")
    yield root, con
    con.close()


def pid(con, key, locale="cs"):
    return fx.person_id(con, locale, key)


def card_at(chart, number):
    found = [c for c in chart.cards() if c.number == number]
    assert len(found) == 1, (number, found)
    return found[0]


# Selection -------------------------------------------------------------------------------------------------


def test_each_partner_has_their_own_ancestor_line_with_book_numbers(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=4)
    # The couple are K4/K5 of the workspace root, so the chart uses the book's numbers.
    assert chart.numbering == "book"
    assert (chart.partner_a.number, chart.partner_b.number) == (4, 5)
    assert card_at(chart, 8).name == "Josef Řezníček"
    assert card_at(chart, 8).side == "a"
    assert card_at(chart, 10).name == "Bohumil Šťastný"
    assert card_at(chart, 10).side == "b"
    assert chart.prefix == "K"


def test_partner_b_defaults_to_the_spouse_with_children_and_can_be_chosen(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=2)
    assert chart.partner_b.person_id == pid(con, "B")
    first = build_couple_chart(con, pid(con, "A"), pid(con, "A1W"), generations=2)
    assert first.partner_b.name == "Terezie Malá"
    assert [c.name for c in first.children] == ["Karel Řezníček"]
    # She is not a direct ancestor of the root, so the chart counts from the couple's children.
    assert first.numbering == "chart"
    assert (first.partner_a.number, first.partner_b.number) == (2, 3)


def test_children_are_attributed_to_the_chosen_union(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=2)
    assert [c.name for c in chart.children] == ["Jaroslav Řezníček", "Božena Řezníčková"]
    assert chart.children_withheld == {"living": 1, "restricted": 1}
    # The first marriage's child is not a child of this union; it is noted on the husband's card.
    assert chart.other_unions["a"] == [("Terezie Malá", 1914, 1)]
    assert chart.union_year == 1921
    assert chart.union_place == "Horní Vřesová"


def test_unknown_parent_gets_a_chip_only_where_the_other_parent_is_known(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=3)
    # The wife's mother (K11) has a recorded mother (K23) and no father (K22).
    assert card_at(chart, 23).name == "Veronika Veselá"
    assert card_at(chart, 22).kind == "unknown"
    assert card_at(chart, 22).name == "otec neznámý"
    # A person with neither parent recorded ends the line without chips.
    assert not [c for c in chart.cards() if c.number in (2 * 46, 2 * 46 + 1)]


def test_withheld_ancestor_keeps_her_number_and_nothing_else(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=3)
    card = card_at(chart, 21)
    assert card.kind == "withheld"
    assert card.name == "Chráněná osoba"
    assert (card.years, card.place, card.person_id) == ("", "", None)
    assert chart.privacy["restricted"] >= 1


def test_shared_ancestors_are_drawn_once_and_referenced_from_the_other_side(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=4)
    full = card_at(chart, 34)
    assert (full.kind, full.name, full.side, full.paths) == ("person", "Ignác Veselý", "a", 2)
    repeat = card_at(chart, 46)
    assert (repeat.kind, repeat.side, repeat.repeat_of) == ("repeat", "b", 34)
    assert repeat.name == "Ignác Veselý"
    # A repeat draws no ancestors of its own.
    assert not [c for c in chart.cards() if c.number in (92, 93)]


def test_pedigree_collapse_within_one_side(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=5)
    assert card_at(chart, 72).kind == "person"
    assert card_at(chart, 72).paths == 2
    assert card_at(chart, 78).repeat_of == 72


def test_depth_limit_reports_continuations(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=4)
    edge = card_at(chart, 64)
    assert edge.name == "Jiří Řezníček"
    # Both parents and the father's father are recorded beyond the edge.
    assert edge.more == 3
    assert {"number": 64, "name": "Jiří Řezníček", "more": 3} in chart.continued
    assert chart.recorded_generations["a"] == 6
    assert chart.generations == 4


def test_evidence_labels_follow_the_derived_status(cs):
    _, con = cs
    con.execute("UPDATE person_computed SET derived_status = 'doc' WHERE person_id = ?", (pid(con, "A_F"),))
    con.execute("UPDATE person_computed SET derived_status = 'prob' WHERE person_id = ?", (pid(con, "A_M"),))
    try:
        chart = build_couple_chart(con, pid(con, "A"), generations=2)
        assert card_at(chart, 8).evidence == "doc"
        assert card_at(chart, 9).evidence == "prob"
        assert card_at(chart, 10).evidence == "unverified"
    finally:
        con.execute("UPDATE person_computed SET derived_status = 'mh' WHERE person_id IN (?, ?)",
                    (pid(con, "A_F"), pid(con, "A_M")))


def test_unnamed_parent_flag_honours_the_hundred_year_rule(cs):
    _, con = cs
    target = pid(con, "B_M")
    old = con.execute("SELECT extra_json FROM persons WHERE id = ?", (target,)).fetchone()[0]
    flag = {"unnamed_parents": {"father": {"record_id": "rec_x"}}}
    con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (json.dumps(flag), target))
    try:
        chart = build_couple_chart(con, pid(con, "A"), generations=3)
        assert card_at(chart, 22).kind == "unnamed"
        assert card_at(chart, 22).name == "otec neuveden"
        # The same flag on someone born within the last hundred years stays a plain unknown slot.
        con.execute("UPDATE person_computed SET birth_year = 1990 WHERE person_id = ?", (target,))
        chart = build_couple_chart(con, pid(con, "A"), generations=3)
        assert card_at(chart, 22).kind == "unknown"
        assert chart.privacy["unnamed_parents_hidden"] == 1
    finally:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (old, target))
        con.execute("UPDATE person_computed SET birth_year = 1870 WHERE person_id = ?", (target,))


def test_withheld_partners_show_placeholders_and_a_warning(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "C1"), generations=2)
    assert chart.partner_b.kind == "withheld"
    assert chart.partner_b.name == "Žijící osoba"
    assert chart.partner_b.years == ""
    assert any("withheld" in w for w in chart.warnings)
    assert chart.children_withheld == {"living": 1, "restricted": 0}


def test_shared_audience_leaves_no_trace_of_withheld_people(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=4, audience="shared")
    numbers = {c.number for c in chart.cards()}
    # The restricted grandmother (K21) and her branch are gone, not replaced by a placeholder.
    assert not numbers & {21, 42, 43}
    assert not [c for c in chart.cards() if c.kind in ("withheld", "unknown")]
    # The other union keeps the spouse's name and drops the child count.
    assert chart.other_unions["a"] == [("Terezie Malá", 1914, 0)]
    assert chart.audience == "shared"


def test_shared_audience_counts_continuations_without_withheld_branches(cs):
    _, con = cs
    private = build_couple_chart(con, pid(con, "A"), generations=1)
    shared = build_couple_chart(con, pid(con, "A"), generations=1, audience="shared")
    # The wife's father (K10) has a restricted mother behind him.
    assert card_at(private, 10).more > card_at(shared, 10).more
    assert shared.recorded_generations["b"] <= private.recorded_generations["b"]


def test_shared_audience_refuses_a_withheld_partner(cs):
    _, con = cs
    with pytest.raises(ValueError, match="withheld"):
        build_couple_chart(con, pid(con, "C1"), generations=2, audience="shared")


def test_shared_html_names_no_placeholder_or_count(cs, tmp_path):
    root, con = cs
    out = tmp_path / "shared.html"
    render_couple_chart(con, root, str(out), partner_a=pid(con, "A"), layout="spread", generations=2,
                        audience="shared")
    html = out.read_text(encoding="utf-8")
    for clue in ("Chráněná", "Žijící", "neznám", "1 dítě", "údaje neuvedeny", "bez jmen"):
        assert clue not in html, clue


def test_french_labels_and_accents(fr):
    _, con = fr
    chart = build_couple_chart(con, fx.person_id(con, "fr", "A"), generations=3)
    assert chart.prefix == "Sosa"
    assert chart.partner_a.name == "Jean-Baptiste Lavergne"
    assert card_at(chart, 21).name == "Personne protégée"
    assert card_at(chart, 22).name == "père inconnu"
    assert card_at(chart, 9).name == "Joséphine Faure"


# Layout ----------------------------------------------------------------------------------------------------


def test_text_width_uses_real_font_metrics():
    # Nimbus Sans is metric-compatible with Helvetica: "Hamburgefonstiv" at 10 pt is 75.6 pt wide.
    assert text_width("Hamburgefonstiv", "Nimbus Sans", 10) == pytest.approx(75.6, abs=0.3)
    assert text_width("Řehoř", "P052", 10) > text_width("Rehor", "P052", 10) * 0.99
    assert text_width("Œuvre", "P052", 10) > 0


def _assert_sheet_is_clean(sheet, min_pt):
    texts = [t for page in sheet.pages for t in page.texts]
    assert texts
    assert min(t.size_pt for t in texts) >= min_pt
    for page in sheet.pages:
        for t in page.texts:
            assert page.safe.contains(t.box), (t.text, t.box, page.safe)
        boxes = [t.box for t in page.texts]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                assert not a.overlaps(b), (a, b)
        for card in page.cards:
            for other in page.cards:
                if card is not other:
                    assert not card.box.overlaps(other.box)


def test_poster_fits_with_legible_type(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=6)
    sheet = layout_chart(chart, "poster")
    assert sheet.trim_mm == (700, 500)
    assert sheet.bleed_mm == 3
    # Wall labels stay at 10 pt or larger; the poster drops generations rather than shrink below that.
    assert 4 <= sheet.generations <= 6
    _assert_sheet_is_clean(sheet, 10)


def test_long_names_wrap_between_words_never_inside_them(cs):
    _, con = cs
    sheet = layout_chart(build_couple_chart(con, pid(con, "A"), generations=6), "poster")
    words = set("Marie Magdalena Kristýna Holubová- Dvořáková".split())
    lines = [t.text for p in sheet.pages for t in p.texts if t.font == "serif"]
    long_name = [line for line in lines if set(line.split()) & words or line in words]
    assert long_name
    for line in long_name:
        assert all(w in words or w in ("Holubová-Dvořáková",) for w in line.split()), line


def test_spread_keeps_text_out_of_the_gutter(cs):
    _, con = cs
    chart = build_couple_chart(con, pid(con, "A"), generations=6)
    sheet = layout_chart(chart, "spread")
    assert len(sheet.pages) == 2
    assert sheet.trim_mm == (210, 297)
    assert sheet.generations <= 4
    # Book pages, notes and legend included, stay at 7 pt or larger.
    _assert_sheet_is_clean(sheet, 7)
    left, right = sheet.pages
    assert all(c.side != "b" for c in left.cards if c.side)
    assert all(c.side != "a" for c in right.cards if c.side)


def test_explicit_depth_that_does_not_fit_is_refused_with_choices(tmp_path):
    root, con = _large(tmp_path)
    husband = con.execute("SELECT person_id FROM person_computed WHERE primary_kekule = 2").fetchone()[0]
    chart = build_couple_chart(con, husband, generations=9)
    with pytest.raises(ChartDoesNotFit) as err:
        layout_chart(chart, "spread", auto=False)
    message = str(err.value)
    assert "generations" in message and "--generations" in message


def _large(tmp_path):
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    root = tmp_path / "big"
    init_workspace(str(root), project_id="big", name="Synthetic", locale="cs")
    ged = tmp_path / "big.ged"
    ged.write_text(fx.large_gedcom_text(3000), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(root), root_person=None)
    return root, connect_db(default_db_path(str(root)))


def test_thousands_of_people_choose_a_legible_depth_and_list_continuations(tmp_path):
    root, con = _large(tmp_path)
    assert con.execute("SELECT COUNT(*) FROM persons").fetchone()[0] >= 3000
    husband = _deepest_husband(con)   # slow itself, so it runs before the timer starts
    start = time.process_time()   # CPU time: other jobs on the machine must not fail this test
    report = render_couple_chart(con, root, str(tmp_path / "big.html"), partner_a=husband, layout="poster")
    assert time.process_time() - start < 5
    assert report["unsupported"] is None
    assert 3 <= report["generations"] <= 6
    assert report["continued"], "a deep tree must say where its lines continue"
    # The layout dropped generations to stay legible; the report keeps what was asked for.
    assert report["requested_generations"] == 6
    assert report["generations"] < 6
    assert report["min_pt"] >= 10


def _deepest_husband(con):
    from engine.core.couple_chart import _ancestor_depth  # noqa: PLC0415

    best = None
    for (person,) in con.execute("SELECT DISTINCT from_person_id FROM relationships WHERE kind = 'couple'"):
        depth = _ancestor_depth(con, person, 14)
        if best is None or depth > best[0]:
            best = (depth, person)
    return best[1]


# Output ----------------------------------------------------------------------------------------------------


def test_unsupported_layout_is_reported_not_raised(cs, tmp_path):
    root, con = cs
    report = render_couple_chart(con, root, str(tmp_path / "x.html"), partner_a=pid(con, "A"), layout="fan")
    assert report["unsupported"]
    assert "poster" in report["unsupported"] and "spread" in report["unsupported"]
    assert set(SUPPORTED_LAYOUTS) == {"poster", "spread", "a3", "a2", "a1", "a0"}


def test_html_output_keeps_withheld_facts_out(cs, tmp_path):
    root, con = cs
    out = tmp_path / "poster.html"
    report = render_couple_chart(con, root, str(out), partner_a=pid(con, "A"), layout="poster")
    html = out.read_text(encoding="utf-8")
    assert "size: 700mm 500mm; margin: 0; bleed: 3mm" in html
    assert "Ludmila Šťastná" in html and "Vojtěch Řezníček" in html
    # Withheld people: no names, dates or count of the children left out.
    for hidden in ("Františka", "Zdeňka", "Miroslav", "1840–1910", "1931–2015", "1938", "Další děti", "žijící 1"):
        assert hidden not in html, hidden
    assert "Děti uvedené na tomto listu".upper() in html
    assert report["print"] == {"trim_mm": [700, 500], "bleed_mm": 3, "pages": 1, "pdf": None}
    assert report["privacy"]["restricted"] >= 2 and report["privacy"]["living"] >= 1
    assert "Františka" not in json.dumps(report, ensure_ascii=False)


def test_spread_html_has_two_facing_pages(cs, tmp_path):
    root, con = cs
    out = tmp_path / "spread.html"
    report = render_couple_chart(con, root, str(out), partner_a=pid(con, "A"), layout="spread")
    html = out.read_text(encoding="utf-8")
    assert html.count('class="sheet-page') == 2
    assert "size: 210mm 297mm; margin: 0; bleed: 3mm" in html
    assert report["print"]["pages"] == 2


def test_cli_exports_a_couple_chart(cs, tmp_path, capsys):
    from engine.__main__ import main

    root, con = cs
    out = tmp_path / "cli.html"
    code = main(["--root", str(root), "export", "chart", "couple", pid(con, "A"), "--layout", "spread", "-o", str(out)])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["layout"] == "spread"
    assert out.exists()


# The source-side handoff's 16-person proof: a shared grandparent couple and other unions on both sides.
_SMALL = {
    # id: (given, sex, birth, father, mother)
    "Adam": ("M", 1900, "Eli", "Gwen"), "Bea": ("F", 1902, "Jon", "Kay"), "Eli": ("M", 1870, "Hugo", "Iris"),
    "Gwen": ("F", 1872, None, None), "Jon": ("M", 1871, None, None), "Kay": ("F", 1874, "Hugo", "Iris"),
    "Hugo": ("M", 1840, None, None), "Iris": ("F", 1842, None, None), "Cara": ("F", 1925, "Adam", "Bea"),
    "Dan": ("M", 1927, "Adam", "Bea"), "Lena": ("F", 1905, None, None), "Max": ("M", 1935, "Adam", "Lena"),
    "Nils": ("M", 1898, None, None), "Ola": ("F", 1920, "Nils", "Bea"), "Pete": ("M", 1923, None, None),
    "Quinn": ("F", 1950, "Pete", "Cara"),
}
_UNIONS = [("Adam", "Bea"), ("Eli", "Gwen"), ("Jon", "Kay"), ("Hugo", "Iris"), ("Adam", "Lena"), ("Nils", "Bea"),
           ("Pete", "Cara")]


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    base = tmp_path_factory.mktemp("small")
    ids = {name: f"@I{i + 1}@" for i, name in enumerate(_SMALL)}
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    fams = {u: f"@F{i + 1}@" for i, u in enumerate(_UNIONS)}
    for name, (sex, born, father, mother) in _SMALL.items():
        lines += [f"0 {ids[name]} INDI", f"1 NAME {name} /Test/", f"1 SEX {sex}", "1 BIRT", f"2 DATE {born}",
                  "1 DEAT", f"2 DATE {born + 70}"]
        lines += [f"1 FAMS {f}" for u, f in fams.items() if name in u]
        if father or mother:
            lines.append(f"1 FAMC {fams[(father, mother)]}")
    for (h, w), f in fams.items():
        lines += [f"0 {f} FAM", f"1 HUSB {ids[h]}", f"1 WIFE {ids[w]}"]
        lines += [f"1 CHIL {ids[n]}" for n, v in _SMALL.items() if (v[2], v[3]) == (h, w)]
        lines += ["1 MARR", f"2 DATE {_SMALL[w][1] + 20}", "2 PLAC Wellmoor"]
    lines.append("0 TRLR")
    root = base / "ws"
    init_workspace(str(root), project_id="small", name="Small", locale="en")
    (base / "s.ged").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import_gedcom_to_workspace(str(base / "s.ged"), str(root), root_person="Quinn Test")
    con = connect_db(default_db_path(str(root)))
    yield con
    con.close()


def _sid(con, name):
    return con.execute("SELECT id FROM persons WHERE given_name = ?", (name,)).fetchone()[0]


def test_small_proof_union_isolates_children_and_marks_shared_grandparents(small):
    chart = build_couple_chart(small, _sid(small, "Adam"), _sid(small, "Bea"), generations=2)
    named = [c.name for c in chart.cards() if c.kind not in ("unknown",)]
    assert [c.name for c in chart.children] == ["Cara Test", "Dan Test"]
    for absent in ("Max Test", "Ola Test"):
        assert absent not in named
    hugo = [c for c in chart.ancestors if c.name == "Hugo Test"]
    assert sorted(c.kind for c in hugo) == ["person", "repeat"]
    assert {c.side for c in hugo} == {"a", "b"}


def test_small_proof_choosing_the_other_union_changes_partner_and_children(small):
    chart = build_couple_chart(small, _sid(small, "Adam"), _sid(small, "Lena"), generations=2)
    assert chart.partner_b.name == "Lena Test"
    assert [c.name for c in chart.children] == ["Max Test"]


def test_other_union_notes_hide_withheld_children_and_dates(small):
    con = small
    max_id, lena, bea = _sid(con, "Max"), _sid(con, "Lena"), _sid(con, "Bea")
    adam = _sid(con, "Adam")
    try:
        # Control: public spouses keep their marriage year (Lena born 1905, married 1925) and child count.
        chart = build_couple_chart(con, adam, bea, generations=1)
        assert chart.other_unions["a"] == [("Lena Test", 1925, 1)]
        assert chart.other_unions["b"] == [("Nils Test", 1922, 1)]
        # A withheld child neither counts nor hides the public note.
        con.execute("UPDATE persons SET privacy = 'restricted' WHERE id = ?", (max_id,))
        chart = build_couple_chart(con, adam, bea, generations=1)
        assert chart.other_unions["a"] == [("Lena Test", 1925, 0)]
        # A withheld other spouse loses the year; the other side's public note keeps its year.
        con.execute("UPDATE persons SET privacy = 'restricted' WHERE id = ?", (lena,))
        chart = build_couple_chart(con, adam, bea, generations=1)
        assert chart.other_unions["a"] == [("Protected person", None, 0)]
        assert chart.other_unions["b"] == [("Nils Test", 1922, 1)]
        con.execute("UPDATE persons SET privacy = 'default' WHERE id = ?", (lena,))
        # A withheld central partner's other marriage loses its year too.
        con.execute("UPDATE persons SET privacy = 'restricted' WHERE id = ?", (bea,))
        chart = build_couple_chart(con, adam, bea, generations=1)
        assert chart.other_unions["b"] == [("Nils Test", None, 1)]
        assert chart.other_unions["a"] == [("Lena Test", 1925, 0)]
    finally:
        con.execute("UPDATE persons SET privacy = 'default' WHERE id IN (?, ?, ?)", (max_id, lena, bea))


def test_every_card_text_fits_inside_its_card(tmp_path):
    root, con = fx.build_workspace(tmp_path, "en")
    for layout in ("poster", "spread"):
        sheet = layout_chart(build_couple_chart(con, fx.person_id(con, "en", "A"), generations=6), layout)
        for page in sheet.pages:
            for card in page.cards:
                inside = [t for t in page.texts if card.box.x - 0.01 <= t.x < card.box.right
                          and card.box.y - 0.01 <= t.y < card.box.bottom]
                for t in inside:
                    assert t.box.right <= card.box.right + 0.01, (layout, t.text, card.box)


def test_long_number_labels_fit_a_sparse_chart_with_short_names():
    from engine.core.couple_chart import Card, CoupleChart

    def line(side, root):
        cards, pos = [], root
        for gen in range(1, 7):
            pos *= 2
            cards.append(Card(kind="person", side=side, gen=gen, pos=pos, number=pos * 4 + 3, name="Al Bo",
                              years="1800\u20131860"))
        return cards

    chart = CoupleChart(
        locale="en", prefix="Ahnentafel", numbering="book", title="Al Bo and Cy Do",
        partner_a=Card(kind="partner", side="a", gen=0, pos=2, number=12, name="Al Bo"),
        partner_b=Card(kind="partner", side="b", gen=0, pos=3, number=13, name="Cy Do"),
        ancestors=line("a", 2) + line("b", 3), children=[], children_withheld={"living": 0, "restricted": 0},
        other_unions={"a": [], "b": []}, union_year=None, union_place="", generations=6,
        recorded_generations={"a": 6, "b": 6}, privacy={"withheld": 0}, project_name="x")
    for layout in ("poster", "spread"):
        sheet = layout_chart(chart, layout)
        for page in sheet.pages:
            for card in page.cards:
                for t in page.texts:
                    if card.box.x - 0.01 <= t.x < card.box.right and card.box.y - 0.01 <= t.y < card.box.bottom:
                        assert t.box.right <= card.box.right + 0.01, (layout, t.text, card.box)


def test_report_contract_version_1(cs, tmp_path):
    """Callers (the guided publisher, upload and agent tools) rely on these keys; change them only with a new
    report_version."""
    root, con = cs
    report = render_couple_chart(con, root, str(tmp_path / "c.html"), partner_a=pid(con, "A"), layout="spread",
                                 generations=2, audience="shared")
    assert report["report_version"] == 1
    assert {"layout", "unsupported", "path", "html_path", "pdf_path", "generations", "recorded_generations",
            "numbering", "audience", "people_shown", "continued", "withheld", "privacy", "warnings", "min_pt",
            "print"} <= report.keys()
    assert set(report["print"]) == {"trim_mm", "bleed_mm", "pages", "pdf"}
    assert set(report["privacy"]) == {"withheld", "restricted", "living", "unnamed_parents_hidden"}
    unsupported = render_couple_chart(con, root, str(tmp_path / "u.html"), partner_a=pid(con, "A"), layout="fan")
    assert unsupported["report_version"] == 1 and unsupported["unsupported"]


def _pdf_boxes(path):
    """Page boxes of a PDF in millimetres, read with zlib only: {box name: [(x0, y0, x1, y1), ...]}."""
    import zlib

    data = Path(path).read_bytes()
    texts = [data]
    for m in re.finditer(rb"stream\r?\n", data):
        end = data.find(b"endstream", m.end())
        try:
            texts.append(zlib.decompress(data[m.end():end]))
        except zlib.error:
            continue
    boxes = {}
    for chunk in texts:
        for name, nums in re.findall(rb"/(MediaBox|TrimBox|BleedBox)\s*\[([^\]]*)\]", chunk):
            mm = tuple(round(float(n) * 25.4 / 72, 1) for n in nums.split())
            boxes.setdefault(name.decode(), []).append(mm)
    return boxes


def _can_render_pdf():
    import shutil

    try:
        import weasyprint  # noqa: F401
        return True
    except ImportError:
        return bool(shutil.which("uvx") or shutil.which("weasyprint"))


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
@pytest.mark.parametrize("layout,trim,pages", [("poster", (700, 500), 1), ("spread", (210, 297), 2)])
def test_pdf_trim_box_is_the_trim_and_bleed_surrounds_it(cs, tmp_path, layout, trim, pages):
    root, con = cs
    out = tmp_path / f"{layout}.pdf"
    report = render_couple_chart(con, root, str(out), partner_a=pid(con, "A"), layout=layout, generations=2)
    boxes = _pdf_boxes(out)
    w, h = trim
    assert len(boxes["TrimBox"]) == len(boxes["MediaBox"]) == pages
    for (tx0, ty0, tx1, ty1), (mx0, my0, mx1, my1) in zip(boxes["TrimBox"], boxes["MediaBox"]):
        # Compare boxes with each other, not with an origin: the trim is the page size, 3 mm inside the sheet.
        assert (round(tx1 - tx0, 1), round(ty1 - ty0, 1)) == (w, h)
        assert [round(v, 1) for v in (tx0 - mx0, ty0 - my0, mx1 - tx1, my1 - ty1)] == [3.0] * 4
    assert boxes.get("BleedBox", boxes["MediaBox"]) == boxes["MediaBox"]
    assert report["print"]["trim_mm"] == [w, h] and report["print"]["bleed_mm"] == 3


# Integration with the shared privacy API (publication_privacy v1), on the privacy thread's contract fixture.


@pytest.fixture(scope="module")
def lindqvar(tmp_path_factory):
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace
    from test_gedcom_privacy import FIXTURE

    base = tmp_path_factory.mktemp("lindqvar")
    ws = base / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en", root_name="Tomas Lindqvar")
    (base / "f.ged").write_text(FIXTURE, encoding="utf-8")
    import_gedcom_to_workspace(str(base / "f.ged"), str(ws), root_person="Tomas Lindqvar")
    con = connect_db(default_db_path(str(ws)))
    yield ws, con
    con.close()


def test_restricted_birth_is_unknown_in_both_audiences(lindqvar):
    _, con = lindqvar
    for audience in ("private", "shared"):
        chart = build_couple_chart(con, "I4", "I5", generations=1, audience=audience)
        hedda = chart.partner_b
        assert hedda.name == "Hedda Pirelle"
        # Her birth carries its own restriction: no year, no estimate, no birth place. Her death stays.
        assert hedda.years == "d.\u00a01980"
        assert hedda.place == ""
        # Their only child is restricted: not drawn, not counted on the chart.
        assert chart.children == []


def test_shared_chart_passes_clearance_and_blocks_a_leak(lindqvar, tmp_path, monkeypatch):
    from engine.core import couple_render
    from engine.core.publication_privacy import SharedEditionBlocked

    ws, con = lindqvar
    out = tmp_path / "ok.html"
    report = render_couple_chart(con, ws, str(out), partner_a="I4", partner_b="I5", layout="spread",
                                 generations=1, audience="shared")
    assert report["clearance"] == []
    html = out.read_text(encoding="utf-8")
    for clue in ("Private Lindqvar", "Protected person", "Living person", "Coldwater", "1904"):
        assert clue not in html, clue

    original = couple_render.chart_html
    monkeypatch.setattr(couple_render, "chart_html", lambda *a, **k: original(*a, **k) + "Private Lindqvar")
    blocked = tmp_path / "leak.html"
    with pytest.raises(SharedEditionBlocked) as err:
        render_couple_chart(con, ws, str(blocked), partner_a="I4", partner_b="I5", layout="spread",
                            generations=1, audience="shared")
    assert any("I2" in p for p in err.value.problems)
    assert not blocked.exists()


def test_shared_living_ancestor_is_a_blank_slot_and_keeps_their_ancestors(cs):
    _, con = cs
    father = pid(con, "A_F")   # K8
    con.execute("UPDATE person_computed SET is_living = 1 WHERE person_id = ?", (father,))
    try:
        chart = build_couple_chart(con, pid(con, "A"), generations=2, audience="shared")
        slot = next(c for c in chart.ancestors if c.pos == 4)
        assert (slot.kind, slot.name, slot.years, slot.number, slot.person_id) == ("blank", "", "", None, None)
        assert card_at(chart, 16).name == "František Řezníček"
        private = build_couple_chart(con, pid(con, "A"), generations=2)
        assert card_at(private, 8).name == "Žijící osoba"
    finally:
        con.execute("UPDATE person_computed SET is_living = 0 WHERE person_id = ?", (father,))


def test_shared_blank_slots_look_the_same_whatever_hides_the_parent(cs):
    """A living, restricted or unknown parent of a drawn person is the same blank slot in a shared chart."""
    _, con = cs
    father = pid(con, "A_F")   # K8, made living
    con.execute("UPDATE person_computed SET is_living = 1 WHERE person_id = ?", (father,))
    try:
        chart = build_couple_chart(con, pid(con, "A"), generations=3, audience="shared")
        slots = {c.pos: c for c in chart.ancestors}
        # K8 is living, K21 restricted and K22 unknown: all three are blank, with no number or name.
        blanks = [c for c in chart.ancestors if c.kind == "blank"]
        assert {c.number for c in blanks} == {None}
        assert all((c.name, c.years, c.place, c.person_id) == ("", "", "", None) for c in blanks)
        assert len(blanks) >= 3
        # A living slot keeps its ancestors; restricted and unknown slots have none above them.
        assert card_at(chart, 16).name == "František Řezníček"
        above = {c.pos // 2 for c in chart.ancestors}
        living_pos = next(p for p, c in slots.items() if c.kind == "blank" and p in above)
        assert sum(1 for c in blanks if c.pos in above) == 1 and living_pos
    finally:
        con.execute("UPDATE person_computed SET is_living = 0 WHERE person_id = ?", (father,))


def test_shared_recorded_depth_ignores_generations_of_only_withheld_people(cs):
    _, con = cs
    top = pid(con, "A_FFFFFF")   # the deepest ancestor, alone in his generation
    con.execute("UPDATE person_computed SET is_living = 1 WHERE person_id = ?", (top,))
    try:
        private = build_couple_chart(con, pid(con, "A"), generations=2)
        shared = build_couple_chart(con, pid(con, "A"), generations=2, audience="shared")
        assert private.recorded_generations["a"] == 6
        assert shared.recorded_generations["a"] == 5
    finally:
        con.execute("UPDATE person_computed SET is_living = 0 WHERE person_id = ?", (top,))


def test_restricted_marriage_event_hides_union_and_other_union_dates(small):
    con = small
    adam, bea = _sid(con, "Adam"), _sid(con, "Bea")
    old = con.execute("SELECT extra_json FROM persons WHERE id = ?", (bea,)).fetchone()[0]
    try:
        chart = build_couple_chart(con, adam, bea, generations=1)
        assert (chart.union_year, chart.union_place) == (1922, "Wellmoor")
        assert chart.other_unions["b"] == [("Nils Test", 1922, 1)]
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?",
                    (json.dumps({"restricted_events": ["marriage"]}), bea))
        for audience in ("private", "shared"):
            chart = build_couple_chart(con, adam, bea, generations=1, audience=audience)
            # Her marriages read as unknown: no year or place for this union or her other one.
            assert (chart.union_year, chart.union_place) == (None, "")
            assert all(year is None for _, year, _ in chart.other_unions["b"])
            # Adam's other marriage, to Lena, is not hers and keeps its year.
            assert chart.other_unions["a"][0][1] == 1925
    finally:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (old, bea))


def test_default_partner_counts_only_publishable_children(small):
    con = small
    adam, lena = _sid(con, "Adam"), _sid(con, "Lena")
    kids = [_sid(con, n) for n in ("Cara", "Dan")]
    try:
        # With Cara and Dan restricted, Adam shares no publishable child with Bea and one (Max) with Lena.
        con.executemany("UPDATE persons SET privacy = 'restricted' WHERE id = ?", [(k,) for k in kids])
        assert build_couple_chart(con, adam, generations=1).partner_b.person_id == lena
    finally:
        con.executemany("UPDATE persons SET privacy = 'default' WHERE id = ?", [(k,) for k in kids])
    assert build_couple_chart(con, adam, generations=1).partner_b.name == "Bea Test"


def test_union_ignores_weddings_where_the_couple_were_only_witnesses(small):
    con = small
    adam, bea, lena = _sid(con, "Adam"), _sid(con, "Bea"), _sid(con, "Lena")
    con.execute("INSERT INTO places (id, name, source_file) VALUES ('pl_witness', 'Elsewhere', 't')")
    con.execute("INSERT INTO events (id, kind, status, year, place_id, source_file) "
                "VALUES ('ev_witness', 'marriage', 'accepted', 1900, 'pl_witness', 't')")
    con.executemany("INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES (?, ?, ?, 't')",
                    [("ev_witness", adam, "witness"), ("ev_witness", bea, "witness"), ("ev_witness", lena, "witness")])
    try:
        chart = build_couple_chart(con, adam, bea, generations=1)
        assert (chart.union_year, chart.union_place) == (1922, "Wellmoor")
        # Adam's other union with Lena keeps its own date, not the wedding they both witnessed.
        assert chart.other_unions["a"][0][1] == 1925
    finally:
        con.execute("DELETE FROM event_participants WHERE event_id = 'ev_witness'")
        con.execute("DELETE FROM events WHERE id = 'ev_witness'")
        con.execute("DELETE FROM places WHERE id = 'pl_witness'")


def test_restricted_birth_cannot_reveal_an_unnamed_parent(cs):
    """The 100-year rule for unnamed-parent labels must not read a birth year the source restricted."""
    _, con = cs
    target = pid(con, "B_M")   # born 1870, K11
    old = con.execute("SELECT extra_json FROM persons WHERE id = ?", (target,)).fetchone()[0]
    flag = {"unnamed_parents": {"father": {"record_id": "rec_x"}}}
    try:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (json.dumps(flag), target))
        assert card_at(build_couple_chart(con, pid(con, "A"), generations=3), 22).kind == "unnamed"
        flag["restricted_events"] = ["birth"]
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (json.dumps(flag), target))
        for audience in ("private", "shared"):
            chart = build_couple_chart(con, pid(con, "A"), generations=3, audience=audience)
            assert not [c for c in chart.ancestors if c.kind == "unnamed"], audience
    finally:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (old, target))


def test_child_order_ignores_a_restricted_birth_year(cs):
    _, con = cs
    rene = pid(con, "C1")   # born 1922; his sister Božena 1925
    old = con.execute("SELECT extra_json FROM persons WHERE id = ?", (rene,)).fetchone()[0]
    try:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?",
                    (json.dumps({"restricted_events": ["birth"]}), rene))
        orders = []
        for hidden_year in (1910, 1930):
            con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (hidden_year, rene))
            for audience in ("private", "shared"):
                chart = build_couple_chart(con, pid(con, "A"), generations=1, audience=audience)
                orders.append([c.name for c in chart.children])
        assert all(order == orders[0] for order in orders), orders
    finally:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (old, rene))
        con.execute("UPDATE person_computed SET birth_year = 1922 WHERE person_id = ?", (rene,))


# A small tree: one recorded ancestor generation per side, as many family files start.
_PAIR = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Albert /Ostrava/
1 SEX M
1 BIRT
2 DATE 1809
1 DEAT
2 DATE 1865
1 FAMS @F1@
1 FAMC @F2@
0 @I2@ INDI
1 NAME Celestine /Dorn/
1 SEX F
1 BIRT
2 DATE 1818
1 DEAT
2 DATE 1882
1 FAMS @F1@
1 FAMC @F3@
0 @I3@ INDI
1 NAME Tobiah /Ostrava/
1 SEX M
1 BIRT
2 DATE 1778
1 DEAT
2 DATE 1851
1 FAMS @F2@
0 @I4@ INDI
1 NAME Nell /Hanko/
1 SEX F
1 BIRT
2 DATE 1784
1 DEAT
2 DATE 1818
1 FAMS @F2@
0 @I5@ INDI
1 NAME Rupert /Dorn/
1 SEX M
1 BIRT
2 DATE 1791
1 DEAT
2 DATE 1849
1 FAMS @F3@
0 @I6@ INDI
1 NAME Eliza /Parr/
1 SEX F
1 BIRT
2 DATE 1794
1 DEAT
2 DATE 1825
1 FAMS @F3@
0 @I7@ INDI
1 NAME Robin /Ostrava/
1 SEX M
1 BIRT
2 DATE 1843
1 DEAT
2 DATE 1926
1 FAMC @F1@
0 @I8@ INDI
1 NAME Walt /Ostrava/
1 SEX M
1 BIRT
2 DATE 1850
1 DEAT
2 DATE 1862
1 FAMC @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 CHIL @I7@
1 CHIL @I8@
1 MARR
2 DATE 1842
2 PLAC Harrowfield
0 @F2@ FAM
1 HUSB @I3@
1 WIFE @I4@
1 CHIL @I1@
0 @F3@ FAM
1 HUSB @I5@
1 WIFE @I6@
1 CHIL @I2@
0 TRLR
"""


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    base = tmp_path_factory.mktemp("pair")
    ws = base / "ws"
    init_workspace(str(ws), project_id="pair", name="Pair", locale="en")
    (base / "p.ged").write_text(_PAIR, encoding="utf-8")
    import_gedcom_to_workspace(str(base / "p.ged"), str(ws), root_person="Robin Ostrava")
    con = connect_db(default_db_path(str(ws)))
    yield ws, con
    con.close()


@pytest.mark.parametrize("layout,requested", [("poster", 6), ("spread", 4)])
def test_depth_label_states_the_generations_drawn_not_the_capacity(pair, tmp_path, layout, requested):
    ws, con = pair
    out = tmp_path / f"{layout}.html"
    report = render_couple_chart(con, ws, str(out), partner_a="I1", partner_b="I2", layout=layout)
    assert report["generations"] == 1
    assert report["requested_generations"] == requested
    html = out.read_text(encoding="utf-8")
    assert "1 generation of ancestors" in html
    assert f"{requested} generations" not in html


def test_small_tree_fills_the_poster(pair):
    _, con = pair
    sheet = layout_chart(build_couple_chart(con, "I1", "I2", generations=6), "poster")
    from engine.core.couple_layout import _PROFILES

    # Measure against the spacing profile the sheet used: the airy one reserves a taller footer.
    f = next(p for p in _PROFILES["poster"] if p.spacing == sheet.spacing)
    boxes = [c.box for c in sheet.pages[0].cards]
    width = max(b.right for b in boxes) - min(b.x for b in boxes)
    height = max(b.bottom for b in boxes) - min(b.y for b in boxes)
    body_w = f.width - 2 * f.margin
    body_h = f.height - f.margin - f.header - f.bottom - f.footer
    assert width >= 0.6 * body_w, width
    # Bigger type, not stretched boxes: the parents' names print at more than three times the poster minimum (the
    # airy spacing trades a little type size for room). Two rows of people cannot fill a 50 cm height at a sensible
    # size, so the sheet says so instead of inflating the type.
    names = [t.size_pt for t in sheet.pages[0].texts if t.font == "serif" and t.text.startswith(("Tobiah", "Nell"))]
    assert min(names) >= 3 * f.min_name, names
    # The warning appears exactly when the figure still uses less than half the body height.
    used = height / body_h
    assert (used < 0.5) == any("small part of the poster" in w for w in sheet.warnings), (used, sheet.warnings)


# Adaptive poster spacing: a sparse tree gets an airy sheet, a dense one keeps today's compact spacing.


def _gaps(sheet):
    """(generation gap, partner gap, stacked-parent gap, partner padding) measured on the laid-out poster."""
    page = sheet.pages[0]
    partners = sorted((c for c in page.cards if c.kind == "partner"), key=lambda c: c.box.x)
    a, b = partners[0].box, partners[1].box
    left_parents = sorted((c.box for c in page.cards if c.side == "a" and c.kind != "partner"
                           and c.box.right <= a.x + 0.01), key=lambda x: x.y)
    nearest = max(p.right for p in left_parents)
    gen1 = [p for p in left_parents if abs(p.right - nearest) < 0.01]
    stacked = gen1[1].y - gen1[0].bottom if len(gen1) > 1 else None
    first_line = min(t.x for t in page.texts if a.x < t.x < a.right and a.y < t.y < a.bottom)
    return a.x - nearest, b.x - a.right, stacked, first_line - a.x


@pytest.mark.parametrize("locale", ["fr", "cs"])
def test_sparse_poster_uses_the_airy_spacing(locale, fr, cs):
    _, con = fr if locale == "fr" else cs
    sheet = layout_chart(build_couple_chart(con, fx.person_id(con, locale, "A"), generations=1), "poster")
    gen_gap, partner_gap, stacked, inset = _gaps(sheet)
    # The approved targets for a sparse 70 x 50 cm sheet: 26 mm between generations, 44 mm between the partners,
    # 25 mm between stacked parents and 8 mm padding (plus the branch bar).
    assert gen_gap == pytest.approx(26, abs=0.5)
    assert partner_gap == pytest.approx(44, abs=0.5)
    assert stacked == pytest.approx(25, abs=0.5)
    assert inset >= 8
    assert sheet.spacing == "airy"
    # Names lead; register numbers are quieter.
    texts = sheet.pages[0].texts
    label = max(t.size_pt for t in texts if t.font == "mono")
    name = min(t.size_pt for t in texts if t.font == "serif" and t.size_pt > 20)
    assert label <= 0.8 * name
    _assert_sheet_is_clean(sheet, 10)
    # Long place names stay whole.
    assert not [w for w in sheet.warnings if "Shortened" in w]


def test_union_block_breathes_on_an_airy_poster(fr):
    _, con = fr
    sheet = layout_chart(build_couple_chart(con, fx.person_id(con, "fr", "A"), generations=1), "poster")
    page = sheet.pages[0]
    partner_bottom = max(c.box.bottom for c in page.cards if c.kind == "partner")
    note = min(t.y for t in page.texts if t.text.startswith("aussi"))
    child_top = min(c.box.y for c in page.cards if c.kind == "child")
    assert note - partner_bottom >= 4
    assert child_top - note >= 25
    # The heading stands clear of the union rule, and the children's cards clear of the heading.
    rule_y = max(r.points[0][1] for r in page.rules if r.points[0][1] < child_top)
    heading = min(t.y for t in page.texts if t.text.startswith("ENFANTS"))
    assert heading - rule_y >= 8
    assert child_top - heading >= 14


def test_dense_poster_keeps_compact_spacing_and_its_depth(fr):
    _, con = fr
    sheet = layout_chart(build_couple_chart(con, fx.person_id(con, "fr", "A"), generations=6), "poster")
    assert sheet.generations == 6
    assert sheet.spacing in ("roomy", "compact")
    _assert_sheet_is_clean(sheet, 10)


def test_spread_spacing_is_unchanged(fr):
    _, con = fr
    sheet = layout_chart(build_couple_chart(con, fx.person_id(con, "fr", "A"), generations=2), "spread")
    assert sheet.spacing == "compact"
    left, right = sheet.pages
    a = next(c.box for c in left.cards if c.kind == "partner")
    b = next(c.box for c in right.cards if c.kind == "partner")
    assert (210 - a.right) + b.x == pytest.approx(28, abs=0.01)


def test_airy_spacing_never_shortens_a_place_the_compact_layout_keeps():
    """A long place on a grandparent's card must stay whole: an airy profile that would shorten it does not fit."""
    from engine.core.couple_chart import Card, CoupleChart

    place = "Little Saint Martin upon the Upper River below the Old Mill"

    def person(side, gen, pos, name, with_place=False):
        return Card(kind="person", side=side, gen=gen, pos=pos, number=pos, name=name, years="1800\u20131860",
                    place=place if with_place else "Ash")

    ancestors = [person("a", 1, 4, "Al Bo"), person("a", 1, 5, "Di Fo"), person("b", 1, 6, "Ed Go"),
                 person("b", 1, 7, "Fa Ho"), person("a", 2, 8, "Gu Io", with_place=True), person("a", 2, 9, "Ha Jo")]
    chart = CoupleChart(
        locale="en", prefix="no.", numbering="chart", title="Cy Do and Ev Ko",
        partner_a=Card(kind="partner", side="a", gen=0, pos=2, number=2, name="Cy Do"),
        partner_b=Card(kind="partner", side="b", gen=0, pos=3, number=3, name="Ev Ko"),
        ancestors=ancestors, children=[], children_withheld={"living": 0, "restricted": 0},
        other_unions={"a": [], "b": []}, union_year=None, union_place="", generations=2,
        recorded_generations={"a": 2, "b": 1}, privacy={"withheld": 0}, project_name="x")
    sheet = layout_chart(chart, "poster")
    assert not [w for w in sheet.warnings if "Shortened" in w], (sheet.spacing, sheet.warnings)
    printed = " ".join(t.text for t in sheet.pages[0].texts)
    assert "\u2026" not in printed
    assert all(word in printed for word in place.split())
