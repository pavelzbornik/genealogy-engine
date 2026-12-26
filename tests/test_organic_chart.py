"""The organic variants (wings, time, tree) of the bowtie, the family bowtie and the couple chart. All people and
places are invented."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
import organic_fixture  # noqa: E402
from engine.core import organic_chart  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from engine.core.organic_layout import SHAPES  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes, _sid, small  # noqa: E402,F401
from test_descendant_chart import _assert_clean  # noqa: E402

KINDS = ("bowtie", "family-bowtie", "couple")


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con
    con.close()


def fid(con, key):
    return fx.person_id(con, "fr", key)


def lay(con, kind, person, shape="time", layout="poster", audience="private", **kw):
    return organic_chart.layout_organic(con, kind, person, shape, layout=layout, audience=audience, **kw)


def words(sheet):
    return " ".join(t.text for p in sheet.pages for t in p.texts)


def visible(markup):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", markup, flags=re.S))).split())


def assert_owners_are_clear(sheet):
    """A hairline crosses nobody else's branch, and a name away from its dot does not stand at another one."""
    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    page, lh = sheet.pages[0], sheet.min_pt * 25.4 / 72
    for name in sheet.placed:
        if name.leader is None:
            continue
        p, q, box = (name.ask.x, name.ask.y), name.leader, name.box
        for line in page.lines:
            if any(abs(e[0] - p[0]) + abs(e[1] - p[1]) < .01 for e in (line.points[0], line.points[-1])):
                continue                            # the branches of the same dot
            for r, t in zip(line.points, line.points[1:]):
                assert not (turn(p, q, r) * turn(p, q, t) < 0 and turn(r, t, p) * turn(r, t, q) < 0), name.lines
        for x, y, _, _ in page.dots:
            if abs(x - p[0]) + abs(y - p[1]) > .01:
                gap = max(x - box.right, box.x - x, y - box.bottom, box.y - y)
                assert gap > .35 * lh, (name.lines, x, y)


@pytest.mark.parametrize("layout,min_pt,trim", [("poster", 10, (700, 500)), ("page", 7, (297, 210))])
@pytest.mark.parametrize("audience", ["private", "shared"])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("shape", SHAPES)
def test_everyone_is_named_legibly_and_nothing_overlaps(fr, kind, shape, layout, min_pt, trim, audience):
    sheet = lay(fr[1], kind, fid(fr[1], "A"), shape, layout, audience)
    assert sheet.trim_mm == trim and sheet.bleed_mm == 3
    _assert_clean(sheet, min_pt)
    assert_owners_are_clear(sheet)
    text = words(sheet)
    assert sheet.unnamed == []
    for name in ("François", "Joséphine", "Étienne"):
        assert name in text, name
    page = sheet.pages[0]
    for x, y, r, _ in page.dots:
        assert page.safe.x <= x - r and x + r <= page.safe.right and page.safe.y <= y - r and y + r <= page.safe.bottom
        for t in page.texts:
            assert not (t.x < x < t.box.right and t.y < y < t.box.bottom), (t.text, x, y)


@pytest.mark.parametrize("kind", KINDS)
def test_names_do_not_cover_a_branch(fr, kind):
    page = lay(fr[1], kind, fid(fr[1], "A"), "wings").pages[0]
    for line in page.lines:
        for (a, b), (c, d) in zip(line.points, line.points[1:]):
            for i in range(5):
                x, y = a + (c - a) * i / 4, b + (d - b) * i / 4
                hit = [t.text for t in page.texts if t.x < x < t.box.right and t.y < y < t.box.bottom]
                assert hit == [], hit


def test_the_butterfly_names_the_two_families_it_shows(fr):
    text = words(lay(fr[1], "bowtie", fid(fr[1], "A")))
    assert "LAVERGNE / FAURE" in text and "MOREL" not in text          # not his wife's


def test_the_couple_has_a_side_each_and_their_children_below(fr):
    sheet = lay(fr[1], "couple", fid(fr[1], "A"))
    at = {t.text: t for t in sheet.pages[0].texts}
    middle = sheet.pages[0].trim_w / 2
    assert at["François Lavergne"].x < middle < at["Aimé Morel"].x
    child = next(t for t in sheet.pages[0].texts if t.text.startswith("René"))
    assert child.y > at["François Lavergne"].y and sheet.descendant_generations == 1
    assert "aussi × Léonie Chabert 1914" in words(sheet)
    assert "Émile" not in words(sheet)          # the child of the other marriage


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("shape", SHAPES)
def test_shared_leaves_no_trace_of_withheld_people(fr, tmp_path, kind, shape):
    root, con = fr
    out = tmp_path / "s.html"
    report = render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), variant=shape, audience="shared")
    text = visible(out.read_text(encoding="utf-8"))
    assert report["clearance"] == [] and report["unsupported"] is None
    for name in ("Eugénie", "Odette", "Gérard", "vivante)", "Personne"):
        assert name not in text, name


def test_an_unknown_and_a_protected_parent_give_the_same_shared_drawing(fr, tmp_path):
    """Marie-Thérèse's father's mother is protected. Without her parent link she is unknown."""
    root, con = fr
    child, hidden = fid(con, "B_F"), fid(con, "B_FM")
    draw = {}
    for name in ("protected", "unknown"):
        out = tmp_path / f"{name}.html"
        render_chart(con, root, str(out), kind="bowtie", person=fid(con, "B"), variant="time", audience="shared")
        draw[name] = out.read_text(encoding="utf-8")
        con.execute("UPDATE relationships SET status = 'rejected' WHERE from_person_id = ? AND to_person_id = ?", (hidden, child))
    con.rollback()
    assert draw["protected"] == draw["unknown"]


def test_the_count_of_missing_relatives_does_not_give_a_living_parent_away(fr, tmp_path):
    """Étienne stands in the last generation drawn. Living or protected, the shared sheet is the same, although the
    ancestors of a living person may be named on a deeper one."""
    root, con = fr
    pid, draw = fid(con, "A_FF"), []
    for change in ("UPDATE person_computed SET is_living = 1 WHERE person_id = ?",
                   "UPDATE persons SET privacy = 'restricted' WHERE id = ?"):
        con.execute(change, (pid,))
        try:
            out = tmp_path / f"{len(draw)}.html"
            render_chart(con, root, str(out), kind="bowtie", person=fid(con, "A"), variant="time", generations=2,
                         audience="shared")
            draw.append(out.read_text(encoding="utf-8"))
        finally:
            con.rollback()
    assert "Étienne" not in draw[0] and draw[0] == draw[1]


def test_a_restricted_birth_moves_no_dot(fr, tmp_path):
    root, con = fr
    monique = fid(con, "D12")
    pages = []
    old = con.execute("SELECT birth_year FROM person_computed WHERE person_id = ?", (monique,)).fetchone()[0]
    try:
        for year in (1950, 1931):
            con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, monique))
            pages.append(lay(con, "couple", fid(con, "A"), "time", descendants=2, audience="shared").pages[0])
    finally:
        con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (old, monique))
    assert pages[0].dots == pages[1].dots and [t.text for t in pages[0].texts] == [t.text for t in pages[1].texts]


EVERY_CHART = [("couple", v) for v in ("boxed", "wings", "time", "tree", "canopy")] + \
    [("bowtie", v) for v in ("rect", "curved", "time")] + [("family-bowtie", v) for v in ("boxed", "wings")] + \
    [(k, None) for k in ("descendants", "lifelines", "hourglass", "fan", "pedigree")]


@pytest.mark.parametrize("kind,variant", EVERY_CHART)
def test_the_earliest_possible_birth_is_on_no_chart(fr, tmp_path, kind, variant):
    """The records only rule out the years before it. In print it reads as the year of birth."""
    root, con = fr
    person, out = fid(con, "A"), tmp_path / "chart.html"
    before = dict(con.execute("SELECT person_id, birth_year FROM person_computed").fetchall())
    drawn = []
    try:
        con.execute("UPDATE person_computed SET birth_year = NULL WHERE is_living = 0")
        for earliest in (1766, 1777):
            con.execute("UPDATE person_computed SET est_birth_min = ? WHERE birth_year IS NULL", (earliest,))
            report = render_chart(con, str(root), str(out), kind=kind, person=person, variant=variant)
            assert not report["unsupported"]
            drawn.append(out.read_text(encoding="utf-8"))
    finally:
        con.rollback()
    assert dict(con.execute("SELECT person_id, birth_year FROM person_computed").fetchall()) == before
    assert "1777" not in drawn[1] and "~" not in drawn[1].split("</style>")[-1] and drawn[0] == drawn[1]


def test_a_repeated_ancestor_refers_to_a_number_on_the_sheet(fr):
    sheet = lay(fr[1], "couple", fid(fr[1], "A"), generations=4)
    text = words(sheet)
    refs = set(re.findall(r"voir ((?:Sosa|n°)\s\d+)", text))
    assert refs
    for ref in refs:
        assert len(re.findall(re.escape(ref) + r"(?!\d)", text)) >= 2, ref


def test_a_number_without_a_reference_is_not_printed(fr):
    """Étienne is the husband's grandfather and, four generations up, the wife's ancestor too. With fewer generations
    nothing refers to him."""
    con = fr[1]
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_repeat', 'parent_child', ?, ?, 'father', 'accepted', 'test')",
                (fid(con, "A_FF"), fid(con, "B_FFF")))
    try:
        selection = organic_chart._Selection(con, "couple", fid(con, "A"), None, "time", 5, 1, None, "private")
        for up in range(1, 6):
            family, _ = selection.family(up, 1)
            texts = [" ".join(t) for e in family.entries.values() for t in e.texts[:1]]
            see = {m for t in texts for m in re.findall(r"voir \S+\s(\d+)", t)}
            numbered = {m for t in texts if "voir" not in t for m in re.findall(r"(?:Sosa|n°)\s(\d+)", t)}
            assert numbered == see and bool(see) == (up >= 3), up
            assert any(w in " ".join(family.notes) for w in ("Sosa", "Numéros")) == bool(see), up
    finally:
        con.rollback()


def test_a_hidden_last_generation_does_not_count_as_a_generation(fr):
    """Marie-Thérèse's father's mother is protected, and her line has nobody else that deep."""
    con = fr[1]
    con.execute("UPDATE relationships SET status = 'rejected' WHERE from_person_id IN (?, ?)",
                (fid(con, "B_FF"), fid(con, "B_MM")))
    try:
        sheet = lay(con, "bowtie", fid(con, "B"), audience="shared")
        assert sheet.generations == sheet.selection.recorded["ancestors"] == 1
        assert not any(w.startswith("Showing") for w in sheet.warnings)
    finally:
        con.rollback()


def test_a_repeated_protected_ancestor_is_a_grey_dot_both_times(fr):
    con = fr[1]
    con.execute("UPDATE persons SET privacy = 'restricted' WHERE id = ?", (fid(con, "S_M"),))
    try:
        selection = organic_chart._Selection(con, "couple", fid(con, "A"), None, "time", 4, 1, None, "private")
        family, _ = selection.family(4, 1)
        assert not any("protégée" in " ".join(t) for e in family.entries.values() for t in e.texts)
    finally:
        con.rollback()


def test_only_printed_names_pass_the_clearance_check(fr, monkeypatch):
    con = fr[1]
    texts = organic_chart._person_texts
    monkeypatch.setattr(organic_chart, "_person_texts", lambda *a, **kw: texts(*a, **kw)[-1:])      # no room for more
    sheet = lay(con, "couple", fid(con, "A"), descendants=1)
    assert "Colette" not in words(sheet) and "Colette Arnaud" not in sheet.names


def test_names_keep_off_the_dot_of_the_marriage(tmp_path):
    root, con, ids = fx.build_tiny_workspace(tmp_path)
    for shape in SHAPES:
        page = lay(con, "couple", ids["Jean"], shape, "page").pages[0]
        (x, y, r, _), = [d for d in page.dots if d[3] == "gold"]
        for t in page.texts:
            assert not (t.x < x + r and x - r < t.box.right and t.y < y + r and y - r < t.box.bottom), t.text
    con.close()


def test_relatives_of_another_marriage_are_not_counted_as_missing(fr):
    """A child of the husband's first marriage who marries into the wife's family is not the couple's descendant."""
    con = fr[1]
    selection = organic_chart._Selection(con, "couple", fid(con, "A"), None, "time", 5, 1, None, "private")
    found = selection.descendants_of_the_couple()
    assert fid(con, "C1") in found and fid(con, "D11") in found and fid(con, "C0") not in found


def test_a_probable_link_is_dashed(fr):
    con = fr[1]
    plain = lay(con, "bowtie", fid(con, "A"))
    assert not any(line.dash for line in plain.pages[0].lines)
    rel = con.execute("SELECT id FROM relationships WHERE from_person_id = ? AND to_person_id = ?",
                      (fid(con, "A_FF"), fid(con, "A_F"))).fetchone()[0]
    con.execute("DELETE FROM relationship_evidence WHERE relationship_id = ?", (rel,))
    con.execute("INSERT INTO relationship_evidence (relationship_id, confidence, source_file) VALUES (?, 'prob', 'test')",
                (rel,))
    try:
        sheet = lay(con, "bowtie", fid(con, "A"))
        assert sum(bool(line.dash) for line in sheet.pages[0].lines) == 1
        assert "probable" in words(sheet)
    finally:
        con.rollback()


def test_a_cycle_ends_and_is_reported(small, tmp_path):
    con = small
    adam, gwen, cara = _sid(con, "Adam"), _sid(con, "Gwen"), _sid(con, "Cara")
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_cycle', 'parent_child', ?, ?, 'mother', 'accepted', 'test')", (cara, gwen))
    try:
        report = render_chart(con, tmp_path, str(tmp_path / "c.html"), kind="bowtie", person=adam, variant="tree",
                              generations=4)
        assert report["cycles"] == [[adam, gwen, cara, adam]]
    finally:
        con.execute("DELETE FROM relationships WHERE id = 'rel_test_cycle'")


@pytest.mark.parametrize("kind", KINDS)
def test_a_withheld_person_in_the_centre(fr, kind):
    """A living person's private chart keeps the place without a name; there is no shared one."""
    con = fr[1]
    person = fid(con, "G1")
    if kind == "bowtie":
        sheet = lay(con, kind, person)
        assert "Thierry" not in words(sheet) and "René Lavergne" in words(sheet)
    with pytest.raises(ValueError):
        lay(con, kind, person, audience="shared")


def test_a_family_of_one_generation(tmp_path):
    root, con, ids = fx.build_tiny_workspace(tmp_path)
    for kind in KINDS:
        for shape in SHAPES:
            sheet = lay(con, kind, ids["Jean"], shape, "page")
            _assert_clean(sheet, 7)
            assert (sheet.generations, sheet.unnamed) == (1, [])
    report = render_chart(con, root, str(tmp_path / "m.html"), kind="couple", person=ids["Paul"], variant="time")
    assert report["generations"] == 0 and "Jean" in visible((tmp_path / "m.html").read_text(encoding="utf-8"))
    con.close()


def test_a_person_without_parents(tmp_path):
    root, con, ids = fx.build_tiny_workspace(tmp_path)
    sheet = lay(con, "bowtie", ids["Marie"])
    assert sheet.generations == 0 and "Marie Petit" in words(sheet)
    con.close()


# A tree without gaps ---------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    root, con, person = organic_fixture.build_workspace(tmp_path_factory.mktemp("full"))
    yield con, person
    con.close()


DEPTHS = {      # at least this many generations up and down, from the spec
    ("bowtie", "poster"): {"wings": (6, 0), "time": (6, 0), "tree": (5, 0)},
    ("bowtie", "page"): {"wings": (5, 0), "time": (5, 0), "tree": (4, 0)},
    ("family-bowtie", "poster"): {"wings": (5, 3), "time": (5, 3), "tree": (5, 3)},
    ("family-bowtie", "page"): {"wings": (5, 3), "time": (4, 3), "tree": (4, 3)},
    ("couple", "poster"): {"wings": (4, 3), "time": (4, 3), "tree": (4, 3)},
    ("couple", "page"): {"wings": (4, 3), "time": (4, 3), "tree": (3, 3)},
}


@pytest.mark.parametrize("kind,layout,shape", [(k, la, s) for (k, la), shapes in DEPTHS.items() for s in shapes])
def test_a_tree_without_gaps_reaches_the_promised_depth(full, kind, layout, shape):
    con, person = full
    start = time.process_time()         # CPU time: other jobs on the machine must not fail this test
    sheet = lay(con, kind, person, shape, layout, descendants=None if kind == "bowtie" else 3)
    assert time.process_time() - start < 30
    up, down = DEPTHS[kind, layout][shape]
    assert sheet.generations >= up and sheet.descendant_generations >= down
    assert sheet.unnamed == []
    _assert_clean(sheet, 10 if layout == "poster" else 7)
    assert_owners_are_clear(sheet)
    years = {t.text for t in sheet.pages[0].texts if t.color == "ink-faint"}
    assert bool(years) == (shape != "wings")


@pytest.mark.parametrize("kind", KINDS)
def test_the_footer_counts_who_is_not_on_the_sheet(full, kind):
    con, person = full
    sheet = lay(con, kind, person, generations=2)
    found = re.search(r"(\d+) more recorded relatives? (?:is|are) not on this sheet", words(sheet))
    everyone = 126 * (2 if kind == "couple" else 1)
    if kind == "bowtie":
        assert int(found[1]) == everyone - 6
    else:
        assert int(found[1]) >= everyone - 12
    assert sheet.continued and all(c["more"] for c in sheet.continued)


def test_depths_are_given_up_one_at_a_time_and_the_children_last():
    assert organic_chart._depths(3, 2, False) == [(3, 2), (2, 2), (3, 1), (1, 2), (2, 1), (1, 1), (3, 0), (2, 0), (1, 0)]
    assert organic_chart._depths(3, 1, True) == [(3, 1), (3, 0)]
    assert organic_chart._depths(0, 0, False) == [(0, 0)]


# Registry, report and CLI ---------------------------------------------------------------------------------------


def test_registry_describes_the_variants():
    assert CHART_KINDS["bowtie"]["variants"] == ("rect", "curved") + SHAPES
    for kind, more in (("family-bowtie", ()), ("couple", ("canopy",))):
        assert CHART_KINDS[kind]["variants"] == ("boxed",) + SHAPES + more
        assert "variant" in CHART_KINDS[kind]["options"]
    for kind in KINDS:
        assert set(CHART_KINDS[kind]["variant_summaries"]) == set(CHART_KINDS[kind]["variants"])


@pytest.mark.parametrize("kwargs,needle", [
    ({"kind": "bowtie", "variant": "boxed"}, "rect, curved, wings, time, tree"),
    ({"kind": "family-bowtie", "variant": "rect"}, "boxed, wings, time, tree"),
    ({"kind": "couple", "variant": "curved"}, "boxed, wings, time, tree"),
    ({"kind": "couple", "variant": "time", "layout": "spread"}, "poster, page"),
    ({"kind": "couple", "variant": "time", "descendants": 5}, "1 to 4"),
])
def test_what_does_not_apply_is_reported(fr, tmp_path, kwargs, needle):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "x.html"), person=fid(con, "A"), **kwargs)
    assert report["unsupported"] and needle in report["unsupported"], report["unsupported"]
    assert not (tmp_path / "x.html").exists()


@pytest.mark.parametrize("kind", ["family-bowtie", "couple"])
def test_boxed_is_the_default(fr, tmp_path, kind):
    root, con = fr
    for name, extra in (("a", {}), ("b", {"variant": "boxed"})):
        render_chart(con, root, str(tmp_path / f"{name}.html"), kind=kind, person=fid(con, "A"), **extra)
    assert (tmp_path / "a.html").read_bytes() == (tmp_path / "b.html").read_bytes()


@pytest.mark.parametrize("kind", KINDS)
def test_the_report_has_the_shape_of_version_1(fr, tmp_path, kind):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "r.html"), kind=kind, person=fid(con, "A"), layout="page",
                          variant="time", audience="shared")
    assert {"layout", "unsupported", "path", "html_path", "pdf_path", "generations", "requested_generations",
            "recorded_generations", "numbering", "audience", "people_shown", "continued", "withheld", "privacy",
            "warnings", "min_pt", "print", "cycles", "clearance", "variant"} <= report.keys()
    assert report["variant"] == "time" and report["report_version"] == 1 and report["kind"] == kind
    assert report["print"] == {"trim_mm": [297, 210], "bleed_mm": 3, "pages": 1, "pdf": None}
    if kind != "bowtie":
        assert report["descendant_generations"] <= report["requested_descendant_generations"]


def test_an_explicit_depth_that_does_not_fit_is_refused(fr, monkeypatch):
    monkeypatch.setattr(organic_chart, "_missing", lambda sheet: 1)
    with pytest.raises(ChartDoesNotFit, match="3 ancestor generations"):
        lay(fr[1], "bowtie", fid(fr[1], "A"), generations=3)


def test_an_explicit_depth_gets_every_attempt(fr, monkeypatch):
    """Without one, a depth that is far from fitting is given up after the first attempt."""
    con = fr[1]
    family, _ = organic_chart._Selection(con, "bowtie", fid(con, "A"), None, "time", 3, 1, None, "private").family(3, 0)
    left = iter([50, 0, 50])
    monkeypatch.setattr(organic_chart, "_missing", lambda sheet: next(left))
    fmt = organic_chart.PLATE_FORMATS["poster"]
    assert organic_chart._fit(family, fmt, None, "time", patient=True) is not None
    assert organic_chart._fit(family, fmt, None, "time", patient=False) is None


def test_no_note_explains_numbers_when_a_protected_partner_comes_up_again(fr):
    """The husband is protected and also recorded among the wife's ancestors, so both places are grey dots."""
    con = fr[1]
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_again', 'parent_child', ?, ?, 'father', 'accepted', 'test')",
                (fid(con, "A"), fid(con, "B_FFF")))
    con.execute("UPDATE persons SET privacy = 'restricted' WHERE id = ?", (fid(con, "A"),))
    for key in ("S_F", "S_M", "H_F", "H_M"):        # the repeats the fixture has anyway
        con.execute("UPDATE relationships SET status = 'rejected' WHERE from_person_id = ?", (fid(con, key),))
    try:
        selection = organic_chart._Selection(con, "couple", fid(con, "B"), fid(con, "A"), "time", 4, 1, None, "private")
        family, _ = selection.family(4, 1)
        assert any(c.kind == "repeat" for c in selection.chart.limited(4).ancestors)
        assert "Sosa" not in " ".join(family.notes) and "Numéros" not in " ".join(family.notes)
    finally:
        con.rollback()


@pytest.mark.parametrize("locale,word", [("cs", "Předkové"), ("fr", "ancêtres"), ("en", "ancestors")])
def test_every_language_has_its_texts(fr, locale, word):
    assert word in words(lay(fr[1], "bowtie", fid(fr[1], "A"), locale=locale))
    keys = [set(v) for v in organic_chart.STRINGS.values()]
    assert keys[0] == keys[1] == keys[2]


def test_cli_exports_a_variant(fr, tmp_path, capsys):
    from engine.__main__ import main

    root, con = fr
    out = tmp_path / "c.html"
    assert main(["--root", str(root), "export", "chart", "couple", fid(con, "A"), "--variant", "tree", "-o", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["variant"] == "tree" and out.exists()


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
def test_the_pdf_has_the_trim_and_bleed(fr, tmp_path):
    root, con = fr
    out = tmp_path / "o.pdf"
    render_chart(con, root, str(out), kind="couple", person=fid(con, "A"), layout="page", variant="wings")
    assert out.stat().st_size > 1000 and _pdf_boxes(out)
