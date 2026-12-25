"""The couple chart on A3 to A0: the 70 x 50 cm poster laid out for the paper, with its own type floor.

All people and places are invented.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import couple_fixture as fx  # noqa: E402
from engine.core.charts import render_chart  # noqa: E402
from engine.core.couple_chart import build_couple_chart  # noqa: E402
from engine.core.couple_layout import layout_chart  # noqa: E402

PAPER = {"a3": ((420, 297), 8), "a2": ((594, 420), 9), "a1": ((841, 594), 10), "a0": ((1189, 841), 11)}


@pytest.fixture(scope="module", params=["fr", "cs"])
def couple(request, tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("sizes"), request.param)
    yield root, con, fx.person_id(con, request.param, "A")
    con.close()


def lay(couple, layout, audience="shared", generations=7, **kw):
    _, con, person = couple
    return layout_chart(build_couple_chart(con, person, generations=generations, audience=audience), layout, **kw)


@pytest.mark.parametrize("audience", ["private", "shared"])
@pytest.mark.parametrize("layout", list(PAPER))
def test_every_text_is_legible_inside_the_margins_and_apart(couple, layout, audience):
    sheet = lay(couple, layout, audience)
    (width, height), floor = PAPER[layout]
    page, = sheet.pages
    assert sheet.layout == layout and sheet.trim_mm == (width, height) and sheet.bleed_mm == 3
    assert (page.trim_w, page.trim_h) == (width, height)
    assert sheet.min_pt == min(t.size_pt for t in page.texts) >= floor - .01
    for n, a in enumerate(page.texts):
        assert page.safe.contains(a.box), a
        assert not any(a.box.overlaps(b.box) for b in page.texts[n + 1:]), a
    for card in page.cards:
        assert page.safe.contains(card.box)


def test_a_larger_sheet_never_shows_fewer_generations(couple):
    drawn = [lay(couple, layout).generations for layout in ("a3", "a2", "poster", "a1", "a0")]
    assert drawn == sorted(drawn) and drawn[-1] > drawn[0]


def test_a_note_about_the_depth_states_the_real_type_size(couple):
    sheet = lay(couple, "a3")
    note, = [w for w in sheet.warnings if "requested generations" in w]
    assert note.endswith("at 8 pt or larger.")


@pytest.mark.parametrize("layout", list(PAPER))
def test_the_report_and_the_file_have_the_paper_size(couple, tmp_path, layout):
    root, con, person = couple
    out = tmp_path / "c.html"
    report = render_chart(con, root, str(out), kind="couple", person=person, layout=layout, audience="shared")
    assert report["unsupported"] is None and report["clearance"] == []
    (width, height), _ = PAPER[layout]
    assert report["print"] == {"trim_mm": [width, height], "bleed_mm": 3, "pages": 1, "pdf": None}
    assert re.search(rf"@page {{ size: {width}mm {height}mm;", out.read_text(encoding="utf-8"))


def test_a_long_partner_name_keeps_the_type_floor(couple):
    _, con, person = couple
    chart = build_couple_chart(con, person, generations=4, audience="shared")
    for partner in chart.partners if hasattr(chart, "partners") else (chart.partner_a, chart.partner_b):
        partner.name = "Maximilian-Ferdinand Bartholomew Montgomery-Featherstonehaugh of Upper Winterbourne " * 2
    sheet = layout_chart(chart, "a3")
    assert sheet.min_pt >= 8 - .001


@pytest.mark.parametrize("layout", ["a3", "a0"])
def test_the_coloured_edge_of_a_card_scales_with_the_paper(couple, layout):
    from engine.core.couple_render import chart_html

    sheet = lay(couple, layout)
    widths = {float(w) for w in re.findall(r'<rect [^>]*? width="([\d.]+)"[^>]*? fill="#[0-9A-Fa-f]{6}"/>', chart_html(sheet))}
    assert widths & {round(n * sheet.paper_scale, 2) for n in (1.0, 1.6)} and not widths & {1.0, 1.6}


def test_the_extended_couple_has_no_paper_sizes(couple, tmp_path):
    root, con, person = couple
    report = render_chart(con, root, str(tmp_path / "c.html"), kind="couple", person=person, layout="a1", descendants=1)
    assert "--descendants" in report["unsupported"] and report["path"] is None


@pytest.mark.parametrize("layout,trim", [("a3", [420, 297]), ("a0", [1189, 841])])
def test_an_organic_couple_with_descendants_prints_on_the_paper_sizes(couple, tmp_path, layout, trim):
    root, con, person = couple
    report = render_chart(con, root, str(tmp_path / "c.html"), kind="couple", person=person, layout=layout,
                          variant="wings", descendants=2)
    assert report["unsupported"] is None and report["print"]["trim_mm"] == trim
    assert report["requested_descendant_generations"] == 2 and report["descendant_generations"] >= 1
