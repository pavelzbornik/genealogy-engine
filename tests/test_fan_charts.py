"""Chart catalogue slice 2: the radial charts, the descendant fan and the print export of the ancestor fan. All people
and places are invented."""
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
from engine.core.ancestor_fan import build_ancestor_fan, layout_fan  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from engine.core.descendant_fan import layout_descendant_fan  # noqa: E402
from engine.core.descendants import build_descendants  # noqa: E402
from engine.core.radial import polygons_overlap, sector_contains, text_polygon  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes, _sid, small  # noqa: E402,F401


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con
    con.close()


def fid(con, key):
    return fx.person_id(con, "fr", key)


def wedge(sheet, name):
    found = [w for p in sheet.pages for w in p.wedges if w.card is not None and w.card.name == name]
    assert len(found) == 1, (name, [w.card.name for p in sheet.pages for w in p.wedges if w.card is not None])
    return found[0]


def drawn_names(sheet):
    return {w.card.name for p in sheet.pages for w in p.wedges if w.card is not None and w.kind == "person"}


def texts(sheet):
    return [t.text for p in sheet.pages for t in p.texts]


def _assert_legible(sheet, min_pt):
    """Minimum type, every text inside the safe area, no two texts overlapping, and every wedge label inside its
    wedge, all measured on the rotated text boxes."""
    for page in sheet.pages:
        assert page.texts
        assert min(t.size_pt for t in page.texts) >= min_pt
        polys = [text_polygon(t) for t in page.texts]
        s = page.safe
        for t, poly in zip(page.texts, polys):
            for x, y in poly:
                assert s.x - 0.01 <= x <= s.right + 0.01 and s.y - 0.01 <= y <= s.bottom + 0.01, (t.text, poly)
        for i, a in enumerate(polys):
            for j in range(i + 1, len(polys)):
                assert not polygons_overlap(a, polys[j]), (page.texts[i].text, page.texts[j].text)
        for w in page.wedges:
            for t in w.labels:
                assert sector_contains(w, text_polygon(t)), (t.text, w.a0, w.a1, w.r0, w.r1)


# Descendant fan ---------------------------------------------------------------------------------------------


def test_small_proof_descendant_fan_draws_the_union_without_partners(small):
    chart = build_descendants(small, _sid(small, "Adam"), _sid(small, "Bea"))
    sheet = layout_descendant_fan(chart, "page")
    assert drawn_names(sheet) == {"Cara Test", "Dan Test", "Quinn Test"}
    cara, quinn = wedge(sheet, "Cara Test"), wedge(sheet, "Quinn Test")
    assert cara.a0 - 1e-6 <= quinn.a0 and quinn.a1 <= cara.a1 + 1e-6
    assert quinn.r0 >= cara.r1 - 1e-6
    lena = layout_descendant_fan(build_descendants(small, _sid(small, "Adam"), _sid(small, "Lena")), "page")
    assert drawn_names(lena) == {"Max Test"}


def test_descendant_fan_spans_follow_drawn_descendants_and_fill_the_circle(fr):
    _, con = fr
    sheet = layout_descendant_fan(build_descendants(con, fid(con, "A"), audience="shared"), "poster")
    rene, helene = wedge(sheet, "René Lavergne"), wedge(sheet, "Hélène Lavergne")
    # The children of the root share the whole circle, first child from the top, clockwise.
    assert rene.a0 == pytest.approx(-90) and helene.a1 == pytest.approx(270)
    assert rene.a1 == pytest.approx(helene.a0)
    # René leads to more drawn descendants than Hélène, so his span is wider.
    assert rene.a1 - rene.a0 > helene.a1 - helene.a0
    # Children fill their parent's span, grouped by union in marriage order (Marcel's children before Lucien's).
    kids = sorted((w for w in sheet.pages[0].wedges if w.card is not None and w.gen == 2
                   and helene.a0 - 1e-6 <= w.a0 <= helene.a1), key=lambda w: w.a0)
    assert [w.card.name for w in kids] == ["Jacqueline Vidal", "Yves Vidal", "Danielle Garnier"]
    assert kids[0].a0 == pytest.approx(helene.a0) and kids[-1].a1 == pytest.approx(helene.a1)


def test_descendant_fan_branch_tints_lighten_outward(fr):
    _, con = fr
    sheet = layout_descendant_fan(build_descendants(con, fid(con, "A"), audience="shared"), "page")
    rene, bernard = wedge(sheet, "René Lavergne"), wedge(sheet, "Bernard Lavergne")
    olivier, helene = wedge(sheet, "Olivier Lavergne"), wedge(sheet, "Hélène Lavergne")
    assert rene.color == bernard.color == olivier.color == "accent"
    assert helene.color == "gold"
    assert rene.tint > bernard.tint > olivier.tint > 0


def test_descendant_fan_centre_and_generation_key(fr):
    _, con = fr
    sheet = layout_descendant_fan(build_descendants(con, fid(con, "A"), audience="shared"), "page")
    words = texts(sheet)
    assert "Lavergne" in words and "& Morel" in words
    assert "LAVERGNE / MOREL" in words
    for numeral, title in (("I", "Les enfants"), ("II", "Les petits-enfants"), ("III", "Les arrière-petits-enfants")):
        assert numeral in words and title in words
    assert any(t.startswith("René et Hélène") for t in words)
    assert "Du centre vers le bord \u00b7 Enfants, petits-enfants et arrière-petits-enfants" in words
    # Names in the wedges are first names only.
    assert "René" in words and "René Lavergne" not in words


def test_deep_descendant_fan_subtitle_counts_generations():
    from engine.core.descendant_fan import _subtitle

    assert _subtitle(6, "fr") == "Du centre vers le bord \u00b7 6 générations"
    assert _subtitle(2, "cs") == "Od středu k okraji \u00b7 Děti a vnoučata"


def test_descendant_fan_key_counts_only_drawn_people(fr):
    _, con = fr
    sheet = layout_descendant_fan(build_descendants(con, fid(con, "A"), audience="private"), "page")
    joined = " ".join(texts(sheet))
    # Gérard (living) and Odette (restricted) keep labelled positions in a private draft, but the key names and
    # counts only the people it can print.
    assert "René et Hélène" in joined
    assert "Personne vivante" in joined or "1.1." in joined


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_descendant_fan_is_legible(fr, layout, min_pt, audience):
    _, con = fr
    sheet = layout_descendant_fan(build_descendants(con, fid(con, "A"), audience=audience), layout)
    assert sheet.trim_mm == ((700, 500) if layout == "poster" else (297, 210)) and sheet.bleed_mm == 3
    _assert_legible(sheet, min_pt)


def test_descendant_fan_page_defaults_to_three_generations(fr, tmp_path):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "f.html"), kind="descendant-fan", person=fid(con, "A"),
                          layout="page")
    assert report["unsupported"] is None and report["generations"] == 3


def test_narrow_wedges_show_the_number_and_the_key_resolves_it(tmp_path):
    """Thirty children share the circle: their wedges are too narrow for names on a page."""
    root, con = _many_children(tmp_path, 30)
    chart = build_descendants(con, _sid(con, "Root"), _sid(con, "Spouse"))
    sheet = layout_descendant_fan(chart, "page")
    _assert_legible(sheet, 7)
    labels = [t.text for w in sheet.pages[0].wedges for t in w.labels]
    assert "1.17" in labels
    assert any("1.17" in t and "Kid17" in t for t in texts(sheet) if t not in labels)
    con.close()


def _many_children(tmp_path, n):
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    # Long given names, and a grandchild under each child, so the names cannot fit the narrow wedges.
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8",
             "0 @R@ INDI", "1 NAME Root /Many/", "1 SEX M", "1 BIRT", "2 DATE 1850", "1 DEAT", "2 DATE 1920",
             "1 FAMS @F1@",
             "0 @S@ INDI", "1 NAME Spouse /Many/", "1 SEX F", "1 BIRT", "2 DATE 1852", "1 DEAT", "2 DATE 1925",
             "1 FAMS @F1@"]
    for i in range(1, n + 1):
        lines += [f"0 @K{i}@ INDI", f"1 NAME Kid{i:02d} Maximilienne-Albertine /Many/", "1 SEX F", "1 BIRT",
                  f"2 DATE {1870 + i}", "1 DEAT", f"2 DATE {1940 + i}", "1 FAMC @F1@", f"1 FAMS @G{i}@",
                  f"0 @C{i}@ INDI", f"1 NAME G{i} /Many/", "1 SEX M", "1 BIRT", f"2 DATE {1900 + i}", "1 DEAT",
                  f"2 DATE {1960 + i}", f"1 FAMC @G{i}@",
                  f"0 @G{i}@ FAM", f"1 WIFE @K{i}@", f"1 CHIL @C{i}@"]
    lines += ["0 @F1@ FAM", "1 HUSB @R@", "1 WIFE @S@"] + [f"1 CHIL @K{i}@" for i in range(1, n + 1)]
    lines.append("0 TRLR")
    root = tmp_path / "many"
    init_workspace(str(root), project_id="many", name="Many", locale="en")
    (tmp_path / "m.ged").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import_gedcom_to_workspace(str(tmp_path / "m.ged"), str(root), root_person="Root Many")
    con = connect_db(default_db_path(str(root)))
    con.execute("UPDATE persons SET given_name = REPLACE(given_name, 'Kid0', 'Kid'), "
                "full_name = REPLACE(full_name, 'Kid0', 'Kid')")
    return root, con


def test_shared_descendant_fan_leaves_no_trace_of_a_restricted_grandchild(fr, tmp_path):
    """The shared fan with Pascal (restricted) is byte for byte the fan of a family where Pascal never existed."""
    root, con = fr
    pascal = fid(con, "D13")
    out = tmp_path / "with.html"
    render_chart(con, root, str(out), kind="descendant-fan", person=fid(con, "A"), layout="page", audience="shared")
    rows = con.execute("SELECT * FROM relationships WHERE to_person_id = ? OR from_person_id = ?",
                       (pascal, pascal)).fetchall()
    con.execute("DELETE FROM relationships WHERE to_person_id = ? OR from_person_id = ?", (pascal, pascal))
    try:
        without = tmp_path / "without.html"
        render_chart(con, root, str(without), kind="descendant-fan", person=fid(con, "A"), layout="page",
                     audience="shared")
    finally:
        marks = ",".join("?" * len(rows[0]))
        con.executemany(f"INSERT INTO relationships VALUES ({marks})", rows)
    assert out.read_text(encoding="utf-8") == without.read_text(encoding="utf-8")
    assert "Pascal" not in out.read_text(encoding="utf-8")


def test_shared_fans_do_not_change_when_a_restricted_birth_year_moves(fr, tmp_path, monkeypatch):
    root, con = fr
    # Font subsetting stamps the time into each embedded font; a fixed time makes the PDF bytes comparable.
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
    # Pascal is a restricted grandchild of A, Eugénie a restricted grandmother of B.
    pascal, eugenie = fid(con, "D13"), fid(con, "B_FM")
    pdf = _can_render_pdf()
    outputs = []
    for shift in (0, 11):
        con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (1955 + shift, pascal))
        con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (1840 + shift, eugenie))
        run = []
        for kind, person in (("descendant-fan", fid(con, "A")), ("fan", fid(con, "B"))):
            for layout in ("poster", "page"):
                out = tmp_path / f"{kind}-{layout}.{'pdf' if pdf and layout == 'page' else 'html'}"
                render_chart(con, root, str(out), kind=kind, person=person, layout=layout, audience="shared")
                run.append(out.read_bytes())
        outputs.append(run)
    con.execute("UPDATE person_computed SET birth_year = 1955 WHERE person_id = ?", (pascal,))
    con.execute("UPDATE person_computed SET birth_year = 1840 WHERE person_id = ?", (eugenie,))
    assert outputs[0] == outputs[1]


def test_cycle_renders_both_fans_and_terminates(tmp_path):
    root, con = fx.build_workspace(tmp_path, "fr", extended=True, cycle=True)
    report = render_chart(con, root, str(tmp_path / "c.html"), kind="descendant-fan",
                          person=fx.person_id(con, "fr", "A"), layout="poster")
    bernard, hugues = fx.person_id(con, "fr", "D11"), fx.person_id(con, "fr", "E113")
    assert report["cycles"] == [[bernard, hugues, bernard]]
    report = render_chart(con, root, str(tmp_path / "a.html"), kind="fan", person=bernard, layout="page")
    assert report["unsupported"] is None
    con.close()


def test_ancestor_fan_ends_a_cycle_with_a_reference(small):
    """Cara recorded as her own grandmother's mother: Adam's fan meets Adam again and stops there."""
    con = small
    adam, gwen, cara = _sid(con, "Adam"), _sid(con, "Gwen"), _sid(con, "Cara")
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_cycle', 'parent_child', ?, ?, 'mother', 'accepted', 'test')", (cara, gwen))
    try:
        fan = build_ancestor_fan(con, adam, generations=5)
        assert fan.cycles == [[adam, gwen, cara, adam]]
        again = fan.slot(14)
        assert (again.kind, again.repeat_of) == ("repeat", fan.root.number)
        assert {fan.slot(28).kind, fan.slot(29).kind} == {"open"}
        layout_fan(fan, "page")
    finally:
        con.execute("DELETE FROM relationships WHERE id = 'rel_test_cycle'")


def test_ancestor_fan_reports_a_cycle_between_two_branches(small):
    """Hugo recorded as Jon's father and Jon as Hugo's father: Cara's two lines meet in a loop that neither line
    walks on its own, since each meets the other's person as a reference first."""
    con = small
    hugo, jon = _sid(con, "Hugo"), _sid(con, "Jon")
    con.executemany("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                    "VALUES (?, 'parent_child', ?, ?, 'father', 'accepted', 'test')",
                    [("rel_test_c1", hugo, jon), ("rel_test_c2", jon, hugo)])
    try:
        for audience in ("private", "shared"):
            fan = build_ancestor_fan(con, _sid(con, "Cara"), generations=5, audience=audience)
            assert fan.cycles and all(c[0] == c[-1] and {hugo, jon} <= set(c) for c in fan.cycles), audience
            assert (fan.slot(12).kind, fan.slot(16).kind) == ("repeat", "repeat"), audience
            layout_fan(fan, "page")
    finally:
        con.execute("DELETE FROM relationships WHERE id IN ('rel_test_c1', 'rel_test_c2')")


# Ancestor fan -----------------------------------------------------------------------------------------------


def test_ancestor_fan_puts_father_above_and_mother_below(fr):
    _, con = fr
    fan = build_ancestor_fan(con, fid(con, "A"), generations=4)
    sheet = layout_fan(fan, "page")
    father, mother = wedge(sheet, "François Lavergne"), wedge(sheet, "Joséphine Faure")
    assert (father.a0, father.a1) == (pytest.approx(180), pytest.approx(360))
    assert (mother.a0, mother.a1) == (pytest.approx(0), pytest.approx(180))
    assert fan.prefix == "Sosa"


def test_ancestor_fan_of_a_person_with_a_repeated_ancestor_shows_the_reference(fr):
    _, con = fr
    fan = build_ancestor_fan(con, fid(con, "A"), generations=4)
    sheet = layout_fan(fan, "poster")
    full = [w for w in sheet.pages[0].wedges if w.card is not None and w.card.name == "Pierre Faure"]
    assert [w.kind for w in full] == ["person", "repeat"]
    first, repeat = full
    labels = " ".join(t.text for t in repeat.labels).replace("\u00a0", " ")
    assert f"= Sosa {first.card.number}" in labels
    assert first.card.number < repeat.card.number


def test_private_ancestor_fan_numbers_empty_positions(fr):
    _, con = fr
    fan = build_ancestor_fan(con, fid(con, "B"), generations=3)
    sheet = layout_fan(fan, "page")
    empty = [w for w in sheet.pages[0].wedges if w.kind == "empty"]
    assert empty and all(w.labels for w in empty)
    assert all(w.labels[0].text.startswith("Sosa\u00a0") for w in empty)
    hidden = [w for w in sheet.pages[0].wedges if w.kind == "withheld"]
    assert [t.text for w in hidden for t in w.labels if "Personne" in t.text]


def test_shared_ancestor_fan_hidden_and_unknown_slots_look_the_same(fr):
    _, con = fr
    fan = build_ancestor_fan(con, fid(con, "B"), generations=3, audience="shared")
    sheet = layout_fan(fan, "page")
    blank = [w for w in sheet.pages[0].wedges if w.kind == "blank"]
    # Position 5 (a restricted grandmother) and position 6 (an unknown grandfather) are both blank.
    assert {w.pos for w in blank} >= {5, 6}
    assert {(w.labels == [], w.color, w.tint) for w in blank} == {(True, "paper-deep", 1.0)}
    assert {w.kind for w in sheet.pages[0].wedges} <= {"centre", "person", "blank", "repeat"}
    joined = " ".join(texts(sheet))
    for clue in ("Personne", "Eugénie", "inconnu"):
        assert clue not in joined


def test_shared_ancestor_fan_keeps_a_living_persons_ancestors(fr):
    _, con = fr
    # Thierry (living) is the workspace root; his ancestors stay, his own slot is the centre and so not drawn.
    with pytest.raises(ValueError, match="withheld"):
        build_ancestor_fan(con, fid(con, "G1"), audience="shared")
    rene = fid(con, "C1")
    con.execute("UPDATE person_computed SET is_living = 1 WHERE person_id = ?", (rene,))
    try:
        fan = build_ancestor_fan(con, fid(con, "D11"), generations=3, audience="shared")
        sheet = layout_fan(fan, "page")
        assert wedge(sheet, "Jean-Baptiste Lavergne").pos == 4
        assert [w for w in sheet.pages[0].wedges if w.pos == 2][0].kind == "blank"
    finally:
        con.execute("UPDATE person_computed SET is_living = 0 WHERE person_id = ?", (rene,))


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_ancestor_fan_is_legible(fr, layout, min_pt, audience):
    _, con = fr
    fan = build_ancestor_fan(con, fid(con, "A"), generations=5 if layout == "poster" else 4, audience=audience)
    sheet = layout_fan(fan, layout)
    _assert_legible(sheet, min_pt)
    assert "LAVERGNE / FAURE" in texts(sheet)


def test_ancestor_fan_drops_generations_to_stay_legible(tmp_path):
    from test_couple_chart import _large

    root, con = _large(tmp_path)
    person = con.execute("SELECT person_id FROM person_computed WHERE primary_kekule = 2").fetchone()[0]
    report = render_chart(con, root, str(tmp_path / "big.html"), kind="fan", person=person, layout="page")
    assert report["unsupported"] is None and report["min_pt"] >= 7
    assert 3 <= report["generations"] <= 4
    with pytest.raises(ChartDoesNotFit, match="--generations"):
        render_chart(con, root, str(tmp_path / "big2.html"), kind="fan", person=person, layout="page",
                     generations=9)
    con.close()


# Registry, report, CLI and print -------------------------------------------------------------------------------


def test_registry_lists_the_radial_kinds():
    assert CHART_KINDS["descendant-fan"]["layouts"] == ("poster", "page")
    assert CHART_KINDS["fan"]["layouts"] == ("poster", "page")


@pytest.mark.parametrize("kwargs,needle", [
    ({"kind": "fan", "layout": "spread"}, "poster"),
    ({"kind": "descendant-fan", "continue_sheets": True}, "descendants"),
    ({"kind": "fan", "descendants": 2}, "couple"),
    ({"kind": "fan", "variant": "person"}, "descendants"),
])
def test_radial_options_that_do_not_apply_are_reported(fr, tmp_path, kwargs, needle):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "x.html"), person=fid(con, "A"), **kwargs)
    assert report["unsupported"] and needle in report["unsupported"]


@pytest.mark.parametrize("kind", ["descendant-fan", "fan"])
def test_radial_report_contract(fr, tmp_path, kind):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "c.html"), kind=kind, person=fid(con, "A"), layout="page",
                          audience="shared")
    assert report["report_version"] == 1 and report["kind"] == kind
    assert {"layout", "unsupported", "path", "html_path", "pdf_path", "generations", "recorded_generations",
            "numbering", "audience", "people_shown", "withheld", "privacy", "warnings", "min_pt", "print",
            "clearance"} <= report.keys()
    assert set(report["print"]) == {"trim_mm", "bleed_mm", "pages", "pdf"}
    assert set(report["privacy"]) == {"withheld", "restricted", "living", "unnamed_parents_hidden"}
    assert report["clearance"] == [] and report["print"]["trim_mm"] == [297, 210]
    assert report["numbering"] == ("daboville" if kind == "descendant-fan" else "book")


def test_cli_exports_both_radial_kinds(fr, tmp_path, capsys):
    from engine.__main__ import main

    root, con = fr
    for kind in ("descendant-fan", "fan"):
        out = tmp_path / f"{kind}.html"
        code = main(["--root", str(root), "export", "chart", kind, fid(con, "A"), "--layout", "page", "--shared",
                     "-o", str(out)])
        assert code == 0
        assert json.loads(capsys.readouterr().out)["kind"] == kind
        assert out.exists()


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
@pytest.mark.parametrize("kind", ["descendant-fan", "fan"])
def test_radial_pdf_trim_box_is_a4_landscape_with_bleed(fr, tmp_path, kind):
    root, con = fr
    out = tmp_path / f"{kind}.pdf"
    report = render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), layout="page")
    boxes = _pdf_boxes(out)
    assert len(boxes["TrimBox"]) == len(boxes["MediaBox"]) == report["print"]["pages"] == 1
    (tx0, ty0, tx1, ty1), (mx0, my0, mx1, my1) = boxes["TrimBox"][0], boxes["MediaBox"][0]
    assert (round(tx1 - tx0, 1), round(ty1 - ty0, 1)) == (297, 210)
    assert [round(v, 1) for v in (tx0 - mx0, ty0 - my0, mx1 - tx1, my1 - ty1)] == [3.0] * 4


# Review round 1 -------------------------------------------------------------------------------------------------


def test_descendant_fan_report_counts_both_partners_in_the_centre(small, tmp_path):
    report = render_chart(small, tmp_path, str(tmp_path / "f.html"), kind="descendant-fan",
                          person=_sid(small, "Adam"), partner=_sid(small, "Bea"), layout="page")
    assert report["people_shown"] == 5   # Adam, Bea, Cara, Dan and Quinn


def test_number_only_repeat_keeps_its_reference_in_the_key():
    from engine.core.descendant_fan import _key_entry
    from engine.core.descendants import DCard
    from engine.core.radial import Wedge

    card = DCard(kind="repeat", gen=2, number="1.2.1", name="Maximilienne-Albertine Many", repeat_of="1.1.3")
    assert _key_entry(Wedge(0, 0, 1, 2, 0, 10, "repeat", card=card)) == "1.2.1\u00a0= 1.1.3"


def test_ancestor_fan_caps_the_positions_it_builds(small):
    fan = build_ancestor_fan(small, _sid(small, "Lena"), generations=20)
    assert fan.generations <= 12 and len(fan.slots) < 2 ** 13


# Concentric rings -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("layout", ["poster", "page"])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_descendant_fan_rings_are_concentric_and_closed(fr, layout, audience):
    """Every generation is one ring: the same radii all the way round, and its wedges (people and empty
    segments) cover the full circle, so a childless person's span stays an empty band, never a gap."""
    _, con = fr
    sheet = layout_descendant_fan(build_descendants(con, fid(con, "A"), audience=audience), layout)
    rings = {}
    for w in sheet.pages[0].wedges:
        if w.gen:
            rings.setdefault(w.gen, []).append(w)
    assert sorted(rings) == list(range(1, sheet.generations + 1))
    for g, ring in rings.items():
        assert len({(round(w.r0, 6), round(w.r1, 6)) for w in ring}) == 1, g
        spans = sorted((w.a0, w.a1) for w in ring)
        assert spans[0][0] == pytest.approx(-90) and spans[-1][1] == pytest.approx(270)
        for (_, end), (start, _) in zip(spans, spans[1:]):
            assert start == pytest.approx(end)
    empty = [w for w in sheet.pages[0].wedges if w.kind == "empty"]
    assert empty and all(not w.labels and w.card is None for w in empty)
    # Monique has no drawn children: the ring beyond her is empty over her span (joined with a childless
    # neighbour's empty segment when there is one).
    monique = wedge(sheet, "Monique Lavergne")
    assert any(w.gen == 3 and w.a0 <= monique.a0 + 1e-6 and w.a1 >= monique.a1 - 1e-6 for w in empty)


# Depth labels --------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    root, con, ids = fx.build_tiny_workspace(tmp_path_factory.mktemp("tiny"))
    yield root, con, ids
    con.close()


@pytest.mark.parametrize("kind,layout,generations,requested", [
    ("fan", "poster", None, 5), ("fan", "page", None, 4), ("fan", "page", 3, 3),
    ("descendant-fan", "page", None, 3), ("descendant-fan", "page", 2, 2), ("descendant-fan", "poster", None, 1)])
def test_fans_report_the_depth_drawn_and_the_depth_asked_for(tiny, kind, layout, generations, requested):
    """A one-generation family: one ring is drawn whatever the depth asked for. The descendant fan's poster
    default is every recorded generation, here one."""
    root, con, ids = tiny
    report = render_chart(con, root, str(root / f"{kind}-{layout}-{generations}.html"), kind=kind,
                          person=ids["Jean"], layout=layout, generations=generations, audience="shared")
    assert report["unsupported"] is None
    assert report["generations"] == 1
    assert report["requested_generations"] == requested
