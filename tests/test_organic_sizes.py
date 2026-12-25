"""The organic couple chart on A3 to A0, and how a small family grows on the sheet. Everyone is invented."""
from __future__ import annotations

import os
import sys

import pytest

for path in (os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
from engine.core import organic_chart  # noqa: E402
from engine.core.charts import render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes  # noqa: E402
from test_descendant_chart import _assert_clean  # noqa: E402
from test_organic_chart import assert_owners_are_clear, fid, fr, full, lay, visible, words  # noqa: E402,F401

PAPER = {"a3": ((420, 297), 8), "a2": ((594, 420), 9), "poster": ((700, 500), 10), "a1": ((841, 594), 10),
         "a0": ((1189, 841), 11)}
STYLES = ("wings", "tree")


def couple(con, person, shape, layout, **kw):
    return lay(con, "couple", person, shape, layout, "shared", **kw)


def assert_fits(sheet, layout):
    trim, floor = PAPER[layout]
    page, = sheet.pages
    assert sheet.layout == layout and sheet.trim_mm == (page.trim_w, page.trim_h) == trim and sheet.bleed_mm == 3
    assert sheet.unnamed == [] and sheet.min_pt == min(t.size_pt for t in page.texts)
    _assert_clean(sheet, floor - .01)
    assert_owners_are_clear(sheet)
    for x, y, r, _ in page.dots:
        assert page.safe.x <= x - r and x + r <= page.safe.right and page.safe.y <= y - r and y + r <= page.safe.bottom


@pytest.mark.parametrize("shape", STYLES)
@pytest.mark.parametrize("layout", list(PAPER))
def test_every_size_is_legible_and_clean(fr, layout, shape):
    assert_fits(couple(fr[1], fid(fr[1], "A"), shape, layout), layout)


@pytest.mark.parametrize("layout,least", [("a3", 4), ("a2", 4), ("poster", 4), ("a1", 4), ("a0", 5)])
@pytest.mark.parametrize("shape", STYLES)
def test_a_full_tree_fits_every_size(full, shape, layout, least):
    sheet = couple(*full, shape, layout)
    assert_fits(sheet, layout)
    assert sheet.generations >= least


@pytest.mark.parametrize("shape", STYLES)
def test_a_long_line_goes_as_far_back_as_on_the_cards(tmp_path, shape):
    """Eight generations of one line: few people, so nothing keeps them off the sheet."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    people = [f"0 @I{n}@ INDI\n1 NAME Adam{'abcdefghi'[n]} /Pradel/\n1 SEX M\n1 BIRT\n2 DATE {1900 - 30 * n}\n"
              f"1 DEAT\n2 DATE {1960 - 30 * n}\n1 FAMS @F{n}@\n" + (f"1 FAMC @F{n + 1}@\n" if n < 8 else "")
              for n in range(9)]
    wife = "0 @W@ INDI\n1 NAME Berthe /Vialle/\n1 SEX F\n1 BIRT\n2 DATE 1902\n1 DEAT\n2 DATE 1970\n1 FAMS @F0@\n"
    families = ["0 @F0@ FAM\n1 HUSB @I0@\n1 WIFE @W@\n"] + \
        [f"0 @F{n}@ FAM\n1 HUSB @I{n}@\n1 CHIL @I{n - 1}@\n" for n in range(1, 9)]
    ged, root = tmp_path / "t.ged", tmp_path / "w"
    ged.write_text("0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n" + "".join(people) + wife + "".join(families)
                   + "0 TRLR\n", encoding="utf-8")
    init_workspace(str(root), project_id="line", name="Pradel", locale="en")
    import_gedcom_to_workspace(str(ged), str(root), root_person="Adama Pradel")
    con = connect_db(default_db_path(str(root)))
    person = con.execute("SELECT id FROM persons WHERE given_name = 'Adama'").fetchone()[0]
    for layout in PAPER:
        cards = render_chart(con, str(root), str(tmp_path / "c.html"), "couple", person, layout=layout, audience="shared")
        sheet = couple(con, person, shape, layout)
        assert_fits(sheet, layout)
        assert sheet.generations >= cards["generations"] >= 6, layout
    con.close()


def name_size(sheet, text):
    return next(t.size_pt for t in sheet.pages[0].texts if t.text.startswith(text))


@pytest.mark.parametrize("layout", list(PAPER))
@pytest.mark.parametrize("shape", STYLES)
def test_a_small_family_grows_and_its_title_does_not(tmp_path, monkeypatch, shape, layout):
    _, con, ids = fx.build_tiny_workspace(tmp_path)
    grown = couple(con, ids["Jean"], shape, layout)
    monkeypatch.setattr(organic_chart, "_GROWTH", (1.0,))
    plain = couple(con, ids["Jean"], shape, layout)
    con.close()
    assert name_size(grown, "Paul") >= 1.9 * name_size(plain, "Paul")
    assert grown.generations == plain.generations and sorted(grown.names) == sorted(plain.names)
    title = max(t.size_pt for t in plain.pages[0].texts if t.y < 60)
    assert max(t.size_pt for t in grown.pages[0].texts if t.y < 60) == pytest.approx(title, rel=.02)


def test_growing_never_costs_a_generation(full, monkeypatch):
    con, person = full
    grown = couple(con, person, "wings", "poster")
    monkeypatch.setattr(organic_chart, "_GROWTH", (1.0,))
    assert grown.generations == couple(con, person, "wings", "poster").generations


def test_a_line_with_one_known_ancestor_has_no_count(tmp_path):
    _, con, ids = fx.build_tiny_workspace(tmp_path)
    text = words(couple(con, ids["Jean"], "wings", "poster"))
    con.close()
    assert "Paul" in text and "1 known ancestor" not in text and "1 ancêtre connu" not in text


def test_a_depth_that_does_not_fit_names_the_real_type_size(full, monkeypatch):
    con, person = full
    monkeypatch.setattr(organic_chart, "_fit", lambda *a, **k: None)
    with pytest.raises(ChartDoesNotFit, match="at least 8 pt"):
        couple(con, person, "tree", "a3", generations=5)


@pytest.mark.parametrize("layout", ["a3", "a0"])
def test_shared_leaves_no_trace_of_withheld_people(fr, tmp_path, layout):
    root, con = fr
    out = tmp_path / "s.html"
    report = render_chart(con, root, str(out), kind="couple", person=fid(con, "A"), variant="tree", layout=layout,
                          audience="shared")
    assert report["clearance"] == [] and report["unsupported"] is None
    text = visible(out.read_text(encoding="utf-8"))
    for name in ("Eugénie", "Odette", "Gérard", "vivante)", "Personne"):
        assert name not in text, name


@pytest.mark.parametrize("kind", ["bowtie", "family-bowtie"])
def test_only_the_couple_chart_has_the_sizes(fr, tmp_path, kind):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "x.html"), kind=kind, person=fid(con, "A"), variant="tree",
                          layout="a2")
    assert "poster, page" in report["unsupported"]


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
def test_the_pdf_has_the_trim_and_bleed(fr, tmp_path):
    root, con = fr
    out = tmp_path / "c.pdf"
    render_chart(con, root, str(out), kind="couple", person=fid(con, "A"), variant="wings", layout="a1",
                 audience="shared")
    boxes = _pdf_boxes(out)
    for name, wanted in (("TrimBox", (841, 594)), ("MediaBox", (847, 600))):
        x0, y0, x1, y1 = boxes[name][0]
        assert (round(x1 - x0), round(y1 - y0)) == wanted
