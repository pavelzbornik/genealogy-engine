"""Chart catalogue slice 4: the bowtie (rect and curved), the family bowtie and the print pedigree. All people and
places are invented."""
from __future__ import annotations

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
from engine.core.ancestry import build_ancestry  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from engine.core.pedigree_layout import layout_pedigree  # noqa: E402
from engine.core.wing_layout import layout_bowtie, layout_family_bowtie  # noqa: E402
from test_couple_chart import _can_render_pdf, _deepest_husband, _large, _pdf_boxes, _sid, small  # noqa: E402,F401
from test_descendant_chart import _assert_clean, joined  # noqa: E402


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con
    con.close()


@pytest.fixture(scope="module")
def cs(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("cs"), "cs", extended=True)
    yield root, con
    con.close()


def fid(con, key):
    return fx.person_id(con, "fr", key)


def drawn_names(sheet):
    """Names of the people the sheet draws in full, boxed or not."""
    return {c.name for c in sheet.people if c.person_id}


def texts(sheet):
    return [t.text for p in sheet.pages for t in p.texts]


# Selection ------------------------------------------------------------------------------------------------------


def test_ancestry_numbers_from_the_focus_with_both_lines(fr):
    _, con = fr
    chart = build_ancestry(con, fid(con, "A"), generations=3, locale="fr")
    by_pos = {c.pos: c for c in chart.ancestors}
    assert chart.focus.name == "Jean-Baptiste Lavergne"
    assert (by_pos[2].name, by_pos[2].side, by_pos[3].name, by_pos[3].side) == (
        "François Lavergne", "a", "Joséphine Faure", "b")
    assert by_pos[4].name == "Étienne Lavergne" and by_pos[7].name.startswith("Marie-Françoise")
    # The fixture's root is Jean-Baptiste's grandson, so the book's Sosa numbers apply: Jean-Baptiste is 4.
    assert chart.numbering == "book" and chart.prefix == "Sosa"
    assert (chart.focus.number, by_pos[2].number, by_pos[3].number) == (4, 8, 9)


def test_ancestry_cycle_terminates_and_is_reported(small):
    """Cara is recorded as Gwen's mother, so Adam is his own great-grandparent."""
    con = small
    adam, gwen, cara = _sid(con, "Adam"), _sid(con, "Gwen"), _sid(con, "Cara")
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_cycle', 'parent_child', ?, ?, 'mother', 'accepted', 'test')", (cara, gwen))
    try:
        chart = build_ancestry(con, adam, generations=6)
        assert chart.cycles == [[adam, gwen, cara, adam]]
        repeats = [c for c in chart.ancestors if c.kind == "repeat" and c.repeat_of == chart.focus.number]
        assert len(repeats) == 1 and repeats[0].pos == 14
        assert max(c.gen for c in chart.ancestors) <= 6
    finally:
        con.execute("DELETE FROM relationships WHERE id = 'rel_test_cycle'")


def test_bowtie_cycle_is_reported_in_the_report(small, tmp_path):
    con = small
    adam, gwen, cara = _sid(con, "Adam"), _sid(con, "Gwen"), _sid(con, "Cara")
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_cycle', 'parent_child', ?, ?, 'mother', 'accepted', 'test')", (cara, gwen))
    try:
        for kind in ("bowtie", "pedigree"):
            report = render_chart(con, tmp_path, str(tmp_path / f"{kind}.html"), kind=kind, person=adam,
                                  generations=4)
            assert report["cycles"] == [[adam, gwen, cara, adam]], kind
    finally:
        con.execute("DELETE FROM relationships WHERE id = 'rel_test_cycle'")


# Bowtie ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("variant", ["rect", "curved"])
def test_bowtie_for_jean_baptiste(fr, variant):
    _, con = fr
    sheet = layout_bowtie(build_ancestry(con, fid(con, "A"), generations=3, locale="fr"), "page", variant=variant)
    names = drawn_names(sheet)
    assert {"Jean-Baptiste Lavergne", "François Lavergne", "Joséphine Faure", "Étienne Lavergne",
            "Claude Lavergne", "Joseph Faure"} <= names
    # No siblings: Jean-Baptiste is an only child here, so check his own children and half-siblings stay out.
    assert not names & {"René Lavergne", "Émile Lavergne", "Hélène Lavergne"}
    words = texts(sheet)
    assert "LAVERGNE" in words and "FAURE" in words
    lavergne = next(t for p in sheet.pages for t in p.texts if t.text == "LAVERGNE")
    faure = next(t for p in sheet.pages for t in p.texts if t.text == "FAURE")
    assert lavergne.x < sheet.pages[0].trim_w / 2 < faure.x
    assert (lavergne.color, faure.color) == ("accent", "gold")
    father = next(s for s in sheet.pages[0].cards if s.card is not None and s.card.name == "François Lavergne")
    mother = next(s for s in sheet.pages[0].cards if s.card is not None and s.card.name == "Joséphine Faure")
    assert father.box.right < mother.box.x and (father.side, mother.side) == ("a", "b")
    # Older generations are unboxed: the father's line left, the mother's right.
    claude = next(t for p in sheet.pages for t in p.texts if t.text.startswith("Claude"))
    joseph = next(t for p in sheet.pages for t in p.texts if t.text.startswith("Joseph"))
    assert claude.x < father.box.x and joseph.x > mother.box.right
    assert "Les deux lignées de Jean-Baptiste" in words


def test_bowtie_variants_hold_the_same_people_and_differ_only_in_connectors(fr):
    _, con = fr
    chart = build_ancestry(con, fid(con, "A"), generations=3, locale="fr")
    rect, curved = layout_bowtie(chart, "page", variant="rect"), layout_bowtie(chart, "page", variant="curved")
    assert [(t.text, round(t.x, 2), round(t.y, 2)) for t in rect.pages[0].texts] == \
        [(t.text, round(t.x, 2), round(t.y, 2)) for t in curved.pages[0].texts]
    assert [s.box for s in rect.pages[0].cards] == [s.box for s in curved.pages[0].cards]
    rect_lines = [ln.points for ln in rect.pages[0].lines]
    curved_lines = [ln.points for ln in curved.pages[0].lines]
    assert rect_lines != curved_lines
    # Brackets have square turns; curves have many points and the same end points.
    assert all(len(p) <= 4 for p in rect_lines)
    assert any(len(p) > 8 for p in curved_lines)
    assert sorted((p[0], p[-1]) for p in rect_lines) == sorted((p[0], p[-1]) for p in curved_lines)


def test_bowtie_default_depth_is_four_generations_including_the_focus(fr, tmp_path):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "b.html"), kind="bowtie", person=fid(con, "A"), layout="page")
    assert report["generations"] == 3 and report["variant"] == "rect"
    html = (tmp_path / "b.html").read_text(encoding="utf-8")
    assert "Claude" in html and "Jacques" not in html   # Jacques is a fourth ancestor generation


def test_bowtie_for_cara_keeps_both_parental_lines(small):
    con = small
    sheet = layout_bowtie(build_ancestry(con, _sid(con, "Cara"), generations=3), "page")
    names = drawn_names(sheet)
    assert {"Adam Test", "Bea Test", "Eli Test", "Gwen Test", "Jon Test", "Kay Test", "Hugo Test",
            "Iris Test"} <= names
    assert "Dan Test" not in names and "Quinn Test" not in names


def test_bowtie_repeats_use_the_reference_rule(small):
    """Hugo and Iris are Cara's great-grandparents on both sides: drawn once, referenced once with a number."""
    con = small
    chart = build_ancestry(con, _sid(con, "Cara"), generations=3)
    sheet = layout_bowtie(chart, "page")
    hugo = [c for c in sheet.people if c.name == "Hugo Test"]
    assert sorted(c.kind for c in hugo) == ["person", "repeat"]
    full = next(c for c in hugo if c.kind == "person")
    assert f"= {chart.prefix}\u00a0{full.number}" in texts(sheet)
    assert f"{chart.prefix}\u00a0{full.number}" in texts(sheet)


@pytest.mark.parametrize("layout,min_pt,trim", [("poster", 10, (700, 500)), ("page", 7, (297, 210))])
@pytest.mark.parametrize("variant", ["rect", "curved"])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_bowtie_fits_with_legible_type(fr, layout, min_pt, trim, variant, audience):
    _, con = fr
    chart = build_ancestry(con, fid(con, "A"), generations=3, locale="fr", audience=audience)
    sheet = layout_bowtie(chart, layout, variant=variant)
    assert sheet.trim_mm == trim and sheet.bleed_mm == 3
    _assert_clean(sheet, min_pt)
    assert "LAVERGNE / MOREL" in texts(sheet)


def test_bowtie_shared_leaves_no_trace_of_withheld_people(cs, tmp_path):
    """Ludmila's paternal grandmother is restricted: her slot is blank and her line is omitted."""
    root, con = cs
    ludmila = fx.person_id(con, "cs", "B")
    report = render_chart(con, root, str(tmp_path / "s.html"), kind="bowtie", person=ludmila, audience="shared")
    html = (tmp_path / "s.html").read_text(encoding="utf-8")
    assert report["clearance"] == []
    assert "Šimon" in html   # her husband's line stays
    for clue in ("Františka", "Chráněná osoba", "Žijící osoba"):
        assert clue not in html, clue
    private = render_chart(con, root, str(tmp_path / "p.html"), kind="bowtie", person=ludmila)
    assert private["withheld"] >= 1


def test_bowtie_shared_refuses_a_withheld_focus(fr, tmp_path):
    root, con = fr
    with pytest.raises(ValueError, match="withheld"):
        render_chart(con, root, str(tmp_path / "x.html"), kind="bowtie", person=fid(con, "C4"), audience="shared")


# Family bowtie --------------------------------------------------------------------------------------------------


def test_family_bowtie_small_proof_adam_and_bea(small):
    con = small
    sheet = layout_family_bowtie(con, _sid(con, "Adam"), _sid(con, "Bea"), "page")
    names = drawn_names(sheet)
    assert {"Adam Test", "Eli Test", "Gwen Test", "Hugo Test", "Iris Test", "Bea Test"} <= names
    assert not names & {"Jon Test", "Kay Test"}
    below = {n for n in names if n not in {"Adam Test", "Eli Test", "Gwen Test", "Hugo Test", "Iris Test",
                                           "Bea Test"}}
    assert below == {"Cara Test", "Dan Test", "Pete Test", "Quinn Test"}
    bea = next(s for s in sheet.pages[0].cards if s.card is not None and s.card.name == "Bea Test")
    adam = next(s for s in sheet.pages[0].cards if s.card is not None and s.card.name == "Adam Test")
    assert bea.box.y > adam.box.bottom


def test_family_bowtie_small_proof_adam_and_lena(small):
    con = small
    sheet = layout_family_bowtie(con, _sid(con, "Adam"), _sid(con, "Lena"), "page")
    names = drawn_names(sheet)
    assert names - {"Adam Test", "Eli Test", "Gwen Test", "Hugo Test", "Iris Test", "Lena Test"} == {"Max Test"}


def test_family_bowtie_default_partner_and_caption(fr):
    _, con = fr
    sheet = layout_family_bowtie(con, fid(con, "A"), None, "page", locale="fr")
    words = joined(sheet)
    assert "Marie-Thérèse Morel" in drawn_names(sheet)
    assert "Les ascendants de Marie-Thérèse figurent sur le tableau du couple" in words
    assert "× 1921" in texts(sheet)
    # Marie-Thérèse's own ancestors are not drawn.
    assert "Aimé Morel" not in drawn_names(sheet)
    assert {"René Lavergne", "Hélène Lavergne", "Bernard Lavergne"} <= drawn_names(sheet)
    assert "Olivier Lavergne" not in drawn_names(sheet)   # default: 2 descendant generations


def test_family_bowtie_for_cara_keeps_both_parental_lines(small):
    con = small
    sheet = layout_family_bowtie(con, _sid(con, "Cara"), None, "page")
    names = drawn_names(sheet)
    assert {"Adam Test", "Bea Test", "Pete Test", "Quinn Test"} <= names
    assert "Dan Test" not in names


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_family_bowtie_fits_with_legible_type(fr, layout, min_pt, audience):
    _, con = fr
    sheet = layout_family_bowtie(con, fid(con, "A"), None, layout, locale="fr", audience=audience)
    _assert_clean(sheet, min_pt)
    assert "LAVERGNE / MOREL" in texts(sheet)


# Pedigree -------------------------------------------------------------------------------------------------------


def test_pedigree_reads_left_to_right_with_numbers(fr):
    _, con = fr
    sheet = layout_pedigree(build_ancestry(con, fid(con, "A"), generations=3, locale="fr"), "page", auto=False)
    page = sheet.pages[0]
    card = {s.card.name: s for s in page.cards if s.card is not None and s.card.person_id}
    assert card["Jean-Baptiste Lavergne"].box.right <= card["François Lavergne"].box.x
    assert card["François Lavergne"].box.right <= card["Étienne Lavergne"].box.x
    assert card["Étienne Lavergne"].box.right <= card["Claude Lavergne"].box.x
    assert card["François Lavergne"].box.y < card["Joséphine Faure"].box.y
    words = texts(sheet)
    assert "Sosa 4" in words and "Sosa 8" in words and "Sosa 39" in words
    names = [t for t in page.texts if t.text == "Claude Lavergne"]
    assert names and names[0].style == "bold" and names[0].font == "serif"


def test_pedigree_fits_as_many_generations_as_stay_legible(fr):
    _, con = fr
    for layout, min_pt in (("page", 7), ("poster", 10)):
        chart = build_ancestry(con, fid(con, "A"), generations=None, locale="fr")
        sheet = layout_pedigree(chart, layout)
        _assert_clean(sheet, min_pt)
        assert sheet.generations >= 4


def test_pedigree_marks_continuations_at_the_edge(fr):
    _, con = fr
    sheet = layout_pedigree(build_ancestry(con, fid(con, "A"), generations=2, locale="fr"), "page", auto=False)
    assert sheet.continued and any("+" in t for t in texts(sheet))


def test_pedigree_on_a_deep_tree_keeps_what_fits_or_refuses_an_explicit_depth(tmp_path):
    root, con = _large(tmp_path)
    person = _deepest_husband(con)
    report = render_chart(con, root, str(tmp_path / "p.html"), kind="pedigree", person=person, layout="page")
    assert report["min_pt"] >= 7 and report["generations"] >= 3 and report["continued"]
    with pytest.raises(ChartDoesNotFit, match="--generations"):
        render_chart(con, root, str(tmp_path / "q.html"), kind="pedigree", person=person, layout="page",
                     generations=9)
    con.close()


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
def test_pedigree_shared_fits_and_passes_clearance(cs, tmp_path, layout, min_pt):
    root, con = cs
    out = tmp_path / f"p-{layout}.html"
    report = render_chart(con, root, str(out), kind="pedigree", person=fx.person_id(con, "cs", "B"), layout=layout,
                          audience="shared")
    assert report["clearance"] == [] and report["min_pt"] >= min_pt
    html = out.read_text(encoding="utf-8")
    for clue in ("Františka", "Chráněná osoba"):
        assert clue not in html, clue


# Privacy across kinds -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["bowtie", "family-bowtie", "pedigree"])
def test_shared_output_does_not_change_when_a_restricted_birth_year_moves(fr, tmp_path, kind):
    """Monique's birth is a restricted event; Jean-Baptiste's family bowtie draws her as his grandchild."""
    root, con = fr
    monique = fid(con, "D12")
    person = fid(con, "A")
    extra = {"descendants": 2} if kind == "family-bowtie" else {}
    first = render_chart(con, root, str(tmp_path / "1.html"), kind=kind, person=person, audience="shared", **extra)
    old = con.execute("SELECT birth_year FROM person_computed WHERE person_id = ?", (monique,)).fetchone()[0]
    con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (1890, monique))
    try:
        second = render_chart(con, root, str(tmp_path / "2.html"), kind=kind, person=person, audience="shared",
                              **extra)
    finally:
        con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (old, monique))
    assert (tmp_path / "1.html").read_text(encoding="utf-8") == (tmp_path / "2.html").read_text(encoding="utf-8")
    assert first["min_pt"] == second["min_pt"]


# Registry, report and CLI ---------------------------------------------------------------------------------------


def test_registry_lists_the_slice_four_kinds():
    for kind in ("bowtie", "family-bowtie", "pedigree"):
        assert CHART_KINDS[kind]["layouts"] == ("poster", "page")
    assert CHART_KINDS["bowtie"]["variants"][:2] == ("rect", "curved")      # the organic ones follow


@pytest.mark.parametrize("kwargs,needle", [
    ({"kind": "pedigree", "variant": "curved"}, "bowtie"),
    ({"kind": "family-bowtie", "variant": "rect"}, "bowtie"),
    ({"kind": "bowtie", "variant": "person"}, "rect, curved"),
    ({"kind": "bowtie", "layout": "spread"}, "poster"),
    ({"kind": "bowtie", "descendants": 2}, "family-bowtie"),
    ({"kind": "family-bowtie", "descendants": 5}, "1 to 4"),
    ({"kind": "pedigree", "continue_sheets": True}, "descendants"),
])
def test_wing_options_are_reported_not_raised(fr, tmp_path, kwargs, needle):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "x.html"), person=fid(con, "A"), **kwargs)
    assert report["unsupported"] and needle in report["unsupported"], report["unsupported"]
    assert report["report_version"] == 1 and report["kind"] == kwargs["kind"]
    assert not (tmp_path / "x.html").exists()


@pytest.mark.parametrize("kind,extra", [("bowtie", {"variant": "curved"}), ("family-bowtie", {}), ("pedigree", {})])
def test_wing_report_contract_version_1_with_kind(fr, tmp_path, kind, extra):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "c.html"), kind=kind, person=fid(con, "A"), layout="page",
                          audience="shared", **extra)
    assert report["report_version"] == 1 and report["kind"] == kind and report["unsupported"] is None
    assert {"layout", "unsupported", "path", "html_path", "pdf_path", "generations", "recorded_generations",
            "numbering", "audience", "people_shown", "continued", "withheld", "privacy", "warnings", "min_pt",
            "print", "cycles"} <= report.keys()
    assert set(report["print"]) == {"trim_mm", "bleed_mm", "pages", "pdf"}
    assert set(report["privacy"]) == {"withheld", "restricted", "living", "unnamed_parents_hidden"}
    assert report["print"]["trim_mm"] == [297, 210] and report["print"]["bleed_mm"] == 3
    assert report["clearance"] == [] and report["min_pt"] >= 7


def test_czech_wing_charts_render(cs, tmp_path):
    root, con = cs
    for kind in ("bowtie", "family-bowtie", "pedigree"):
        out = tmp_path / f"{kind}.html"
        report = render_chart(con, root, str(out), kind=kind, person=fx.person_id(con, "cs", "A"), layout="poster")
        assert report["unsupported"] is None and report["min_pt"] >= 10
        assert "Řezníček" in out.read_text(encoding="utf-8")


def test_cli_exports_the_wing_kinds(fr, tmp_path, capsys):
    from engine.__main__ import main

    root, con = fr
    for kind, extra in (("bowtie", ["--variant", "curved"]), ("family-bowtie", ["--descendants", "1"]),
                        ("pedigree", ["--shared"])):
        out = tmp_path / f"{kind}.html"
        code = main(["--root", str(root), "export", "chart", kind, fid(con, "A"), "--layout", "page", *extra,
                     "-o", str(out)])
        assert code == 0, kind
        report = json.loads(capsys.readouterr().out)
        assert (report["kind"], report["layout"]) == (kind, "page")
        assert report["report_version"] == 1 and report["unsupported"] is None
        assert report["audience"] == ("shared" if "--shared" in extra else "private")
        assert report["path"] == report["html_path"] == str(out) and out.exists()
        assert {"warnings", "print", "privacy", "clearance", "generations", "requested_generations"} <= report.keys()
    refused = tmp_path / "x.html"
    code = main(["--root", str(root), "export", "chart", "pedigree", fid(con, "A"), "--variant", "curved", "-o",
                 str(refused)])
    assert code == 2
    assert json.loads(capsys.readouterr().out) == {
        "report_version": 1, "kind": "pedigree", "layout": "poster", "path": None, "warnings": [],
        "unsupported": "--variant does not apply to the pedigree chart. It is used by: "
                       "couple, descendants, bowtie, family-bowtie.",
    }
    assert not refused.exists()


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
@pytest.mark.parametrize("kind", ["bowtie", "family-bowtie", "pedigree"])
def test_wing_page_pdf_trim_box_is_a4_landscape_with_bleed(fr, tmp_path, kind):
    root, con = fr
    out = tmp_path / f"{kind}.pdf"
    report = render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), layout="page")
    boxes = _pdf_boxes(out)
    assert len(boxes["TrimBox"]) == len(boxes["MediaBox"]) == report["print"]["pages"]
    for (tx0, ty0, tx1, ty1), (mx0, my0, mx1, my1) in zip(boxes["TrimBox"], boxes["MediaBox"]):
        assert (round(tx1 - tx0, 1), round(ty1 - ty0, 1)) == (297, 210)
        assert [round(v, 1) for v in (tx0 - mx0, ty0 - my0, mx1 - tx1, my1 - ty1)] == [3.0] * 4


# Review round 1 -------------------------------------------------------------------------------------------------


def test_restricted_birth_never_decides_whether_an_unnamed_parent_shows(small, tmp_path):
    """Gwen's birth is restricted and her mother is flagged as not named in the record. Moving the hidden year
    across the hundred-year line must not change the shared bowtie."""
    con = small
    adam, gwen = _sid(con, "Adam"), _sid(con, "Gwen")
    old_extra = con.execute("SELECT extra_json FROM persons WHERE id = ?", (gwen,)).fetchone()[0]
    old_year = con.execute("SELECT birth_year FROM person_computed WHERE person_id = ?", (gwen,)).fetchone()[0]
    con.execute("UPDATE persons SET extra_json = ? WHERE id = ?",
                (json.dumps({"unnamed_parents": {"mother": {}}, "restricted_events": ["birth"]}), gwen))
    try:
        pages = []
        for year in (1872, 1990):
            con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, gwen))
            out = tmp_path / f"{year}.html"
            render_chart(con, tmp_path, str(out), kind="bowtie", person=adam, generations=2, audience="shared")
            pages.append(out.read_text(encoding="utf-8"))
        assert pages[0] == pages[1]
    finally:
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (old_extra, gwen))
        con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (old_year, gwen))


def test_cycle_between_two_branches_is_reported(small):
    """Hugo is recorded as Jon's father and Jon as Hugo's father: Bea's and Adam's lines meet in a loop."""
    con = small
    hugo, jon = _sid(con, "Hugo"), _sid(con, "Jon")
    con.executemany("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                    "VALUES (?, 'parent_child', ?, ?, 'father', 'accepted', 'test')",
                    [("rel_test_c1", hugo, jon), ("rel_test_c2", jon, hugo)])
    try:
        chart = build_ancestry(con, _sid(con, "Cara"), generations=6)
        assert chart.cycles and all(c[0] == c[-1] and {hugo, jon} <= set(c) for c in chart.cycles)
    finally:
        con.execute("DELETE FROM relationships WHERE id IN ('rel_test_c1', 'rel_test_c2')")


def test_pedigree_of_a_person_without_recorded_parents_draws_them_alone(small, tmp_path):
    report = render_chart(small, tmp_path, str(tmp_path / "p.html"), kind="pedigree", person=_sid(small, "Hugo"),
                          layout="page")
    assert report["unsupported"] is None and report["generations"] == 0
    assert "Hugo Test" in (tmp_path / "p.html").read_text(encoding="utf-8")


def test_pedigree_refuses_rather_than_dropping_parents_that_cannot_fit(small, tmp_path):
    """Eli's name is one word too wide for any card: the pedigree refuses instead of drawing Adam alone."""
    con = small
    eli = _sid(con, "Eli")
    old = con.execute("SELECT full_name FROM persons WHERE id = ?", (eli,)).fetchone()[0]
    con.execute("UPDATE persons SET full_name = ? WHERE id = ?", ("Eli" + "x" * 400, eli))
    try:
        with pytest.raises(ChartDoesNotFit):
            render_chart(con, tmp_path, str(tmp_path / "p.html"), kind="pedigree", person=_sid(con, "Adam"),
                         layout="page")
    finally:
        con.execute("UPDATE persons SET full_name = ? WHERE id = ?", (old, eli))


# Depth labels --------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    root, con, ids = fx.build_tiny_workspace(tmp_path_factory.mktemp("tiny"))
    yield root, con, ids
    con.close()


@pytest.mark.parametrize("generations", [None, 4])
@pytest.mark.parametrize("kind,variant", [("bowtie", "rect"), ("bowtie", "curved"), ("family-bowtie", None),
                                          ("pedigree", None)])
def test_winged_charts_state_the_generations_drawn(tiny, kind, variant, generations):
    """A one-generation family: the report and the caption give one generation of ancestors (two with the
    person), whatever depth was asked for or is the default, and no column is left for missing ancestors."""
    from engine.core.descendant_layout import generations_label

    root, con, ids = tiny
    for layout in ("poster", "page"):
        for audience in ("private", "shared"):
            out = root / f"{kind}-{variant}-{generations}-{layout}-{audience}.html"
            report = render_chart(con, root, str(out), kind=kind, person=ids["Jean"], layout=layout,
                                  generations=generations, audience=audience,
                                  **({"variant": variant} if variant else {}))
            assert report["unsupported"] is None
            assert report["generations"] == 1, (layout, audience)
            html = out.read_text(encoding="utf-8")
            for n in (3, 4, 5):
                assert generations_label(n, "fr") not in html, (layout, audience, n)


@pytest.mark.parametrize("kind", ["bowtie", "family-bowtie", "pedigree"])
def test_winged_charts_of_a_person_without_parents_report_no_ancestor_generation(tiny, kind):
    """Marie has no recorded parents: whatever depth is asked for, the chart draws her and its report gives no
    ancestor generation. The bowtie used to be refused, since nothing measured her box."""
    root, con, ids = tiny
    for generations in (None, 4):
        for audience in ("private", "shared"):
            report = render_chart(con, root, str(root / f"m-{kind}-{generations}-{audience}.html"), kind=kind,
                                  person=ids["Marie"], layout="page", generations=generations, audience=audience)
            assert report["unsupported"] is None
            assert report["generations"] == 0, (generations, audience)


@pytest.mark.parametrize("kind,extra,requested,requested_down", [
    ("bowtie", {}, 3, None), ("bowtie", {"generations": 4}, 4, None), ("family-bowtie", {}, 2, 2),
    ("family-bowtie", {"generations": 3, "descendants": 3}, 3, 3), ("pedigree", {}, 1, None),
    ("pedigree", {"generations": 4}, 4, None)])
def test_winged_charts_report_the_depth_asked_for(tiny, kind, extra, requested, requested_down):
    """The pedigree's default is as many generations as are recorded, here one."""
    root, con, ids = tiny
    report = render_chart(con, root, str(root / f"q-{kind}.html"), kind=kind, person=ids["Jean"], layout="page",
                          audience="shared", **extra)
    assert report["generations"] == 1
    assert report["requested_generations"] == requested
    if requested_down is not None:
        assert report["requested_descendant_generations"] == requested_down


@pytest.mark.parametrize("kind", ["bowtie", "pedigree"])
def test_small_winged_charts_grow_on_the_poster(tiny, kind):
    from engine.core import couple_render
    from engine.core.chart_plate import PLATE_FORMATS

    root, con, ids = tiny
    seen = {}
    original = couple_render.write_chart

    def spy(sheet, *a, **k):
        seen["sheet"] = sheet
        return original(sheet, *a, **k)

    couple_render.write_chart = spy
    try:
        report = render_chart(con, root, str(root / f"g-{kind}.html"), kind=kind, person=ids["Jean"],
                              layout="poster", audience="shared")
    finally:
        couple_render.write_chart = original
    names = [t.size_pt for t in seen["sheet"].pages[0].texts if t.font == "serif"]
    assert max(names) >= 3.5 * PLATE_FORMATS["poster"].min_pt, names
    if kind == "pedigree":
        assert any("small part of the poster" in w for w in report["warnings"]), report["warnings"]


def test_family_bowtie_reselects_descendants_at_the_depth_it_draws(tmp_path):
    """The second child of the couple is also the partner of the first child's child. When the page keeps one
    descendant generation, no repeat may point to the grandchild, who is no longer drawn."""
    import re

    from engine.core.descendants import build_descendants
    from test_descendant_chart import _wide

    root, con = _wide(tmp_path, width=4, depth=3)
    number = {n.card.number: n.card.person_id for n in build_descendants(con, "W1", "W2").root.walk()
              if n.card.person_id}
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_partner', 'couple', ?, ?, 'marriage', 'accepted', 'test')",
                (number["1.2"], number["1.1.1"]))
    for layout in ("page", "poster"):
        sheet = layout_family_bowtie(con, "W1", "W2", layout, descendants=3, locale="en")
        texts = [t.text for p in sheet.pages for t in p.texts]
        refs = {m for t in texts for m in re.findall(r"= ?(\d+(?:\.\d+)+)", t)}
        shown = {w for t in texts if not t.lstrip().startswith("=") for w in t.split()}
        assert refs <= shown, (layout, sheet.descendant_generations, refs - shown)
    con.close()


def test_a_long_birthplace_does_not_stop_a_parentless_bowtie(tiny):
    """Review M2: the place is optional on the focus card, so it must not set the card's minimum width."""
    root, con, ids = tiny
    old = con.execute("SELECT birth_place_id FROM person_computed WHERE person_id = ?", (ids["Marie"],)).fetchone()[0]
    con.execute("INSERT INTO places (id, name, source_file) VALUES ('place_test_long', ?, 'test')",
                (" ".join(["Saint-Barthélemy-de-Séchilienne-sur-Romanche-et-Vallée-de-la-Haute-Durance"] * 6),))
    con.execute("UPDATE person_computed SET birth_place_id = 'place_test_long' WHERE person_id = ?", (ids["Marie"],))
    try:
        for layout in ("page", "poster"):
            report = render_chart(con, root, str(root / f"place-{layout}.html"), kind="bowtie", person=ids["Marie"],
                                  layout=layout, audience="shared")
            assert report["unsupported"] is None and report["generations"] == 0
    finally:
        con.execute("UPDATE person_computed SET birth_place_id = ? WHERE person_id = ?", (old, ids["Marie"]))
        con.execute("DELETE FROM places WHERE id = 'place_test_long'")
