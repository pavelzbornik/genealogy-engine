"""Chart catalogue slice 3: lifelines on a shared decade axis, and the hourglass around one person. All people and
places are invented."""
from __future__ import annotations

import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402
from engine.core.hourglass import build_hourglass, layout_hourglass  # noqa: E402
from engine.core.lifelines import axis_limits, build_lifelines, layout_lifelines, lifelines_sheet  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes, _sid, small  # noqa: E402,F401
from test_descendant_chart import _assert_clean, joined  # noqa: E402


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con
    con.close()


def fid(con, key):
    return fx.person_id(con, "fr", key)


def groups(chart):
    """Row names per family group."""
    return [[r.name for r in g] for g in chart.groups]


def row(chart, name):
    found = [r for g in chart.groups for r in g if r.name == name]
    assert len(found) == 1, (name, groups(chart))
    return found[0]


class _Extra:
    """Temporarily replace a person's extra_json (restricted events)."""

    def __init__(self, con, pid, value):
        self.con, self.pid, self.value = con, pid, value

    def __enter__(self):
        self.old = self.con.execute("SELECT extra_json FROM persons WHERE id = ?", (self.pid,)).fetchone()[0]
        self.con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (json.dumps(self.value), self.pid))

    def __exit__(self, *exc):
        self.con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (self.old, self.pid))


# Lifelines: selection ------------------------------------------------------------------------------------------


def test_lifelines_default_selection_is_parents_couple_and_children(fr):
    _, con = fr
    chart = build_lifelines(con, fid(con, "A"))
    assert groups(chart) == [
        ["François Lavergne", "Joséphine Faure", "Aimé Morel", "Mélanie Bérard"],
        ["Jean-Baptiste Lavergne", "Marie-Thérèse Morel"],
        ["René Lavergne", "Hélène Lavergne", "Personne protégée", "Personne vivante"],
    ]
    assert [r.color for r in chart.groups[0]] == ["accent", "accent", "gold", "gold"]
    assert [r.color for r in chart.groups[1]] == ["accent", "gold"]
    assert {r.color for r in chart.groups[2] if not r.withheld} == {"quiet"}
    assert [r.bold for r in chart.groups[1]] == [True, True]
    assert (row(chart, "François Lavergne").birth, row(chart, "François Lavergne").death) == (1858, 1920)
    assert chart.marriage_year == 1921
    assert axis_limits(chart) == (1850, 2020)


def test_lifelines_private_withheld_rows_have_a_label_and_no_bar(fr):
    _, con = fr
    chart = build_lifelines(con, fid(con, "A"))
    hidden = [r for r in chart.groups[2] if r.withheld]
    assert [(r.name, r.birth, r.death, r.estimated, r.person_id) for r in hidden] == [
        ("Personne protégée", None, None, False, None), ("Personne vivante", None, None, False, None)]


def test_lifelines_shared_leaves_withheld_rows_out(fr):
    _, con = fr
    chart = build_lifelines(con, fid(con, "A"), audience="shared")
    assert groups(chart)[2] == ["René Lavergne", "Hélène Lavergne"]
    assert chart.privacy["withheld"] >= 2


def test_lifelines_ancestor_scope_widens_by_generation_in_tree_order(fr):
    _, con = fr
    chart = build_lifelines(con, fid(con, "A"), scope="ancestors", generations=2)
    assert groups(chart)[0] == ["Étienne Lavergne", "Françoise Bérard", "Benoît Faure",
                                "Marie-Françoise Philomène Faure-Chevrier", "Hippolyte Morel", "Personne protégée",
                                "Rosalie Bérard"]
    assert groups(chart)[1][0] == "François Lavergne"
    assert groups(chart)[3][0] == "René Lavergne"
    shared = build_lifelines(con, fid(con, "A"), scope="ancestors", generations=3, audience="shared")
    names = [n for g in groups(shared) for n in g]
    # Eugénie is restricted: her row and the branch above her are left out of a shared rendition.
    assert "Personne protégée" not in names and "Grégoire Morel" in names
    assert not any("Morel" in n and n not in ("Aimé Morel", "Hippolyte Morel", "Grégoire Morel",
                                               "Marie-Thérèse Morel") for n in names)


def test_lifelines_descendant_scope_groups_families_by_daboville_number(fr):
    _, con = fr
    chart = build_lifelines(con, fid(con, "A"), scope="descendants", generations=2, audience="shared")
    assert groups(chart)[2] == ["René Lavergne", "Hélène Lavergne"]
    assert groups(chart)[3] == ["Bernard Lavergne", "Monique Lavergne"]
    assert groups(chart)[4] == ["Jacqueline Vidal", "Yves Vidal", "Danielle Garnier"]


def test_lifelines_restricted_birth_removes_bar_start_and_estimate_and_leaves_the_axis_to_others(fr):
    _, con = fr
    francois = fid(con, "A_F")
    con.execute("UPDATE person_computed SET est_birth_min = 1855 WHERE person_id = ?", (francois,))
    try:
        with _Extra(con, francois, {"restricted_events": ["birth"]}):
            chart = build_lifelines(con, fid(con, "A"))
            r = row(chart, "François Lavergne")
            assert (r.birth, r.estimated, r.death) == (None, False, 1920)
            # Joséphine (1862) is now the earliest printable year.
            assert axis_limits(chart) == (1860, 2020)
        chart = build_lifelines(con, fid(con, "A"))
        assert axis_limits(chart) == (1850, 2020)
    finally:
        con.execute("UPDATE person_computed SET est_birth_min = NULL WHERE person_id = ?", (francois,))


def test_lifelines_estimated_birth_is_marked_and_dashed_only_when_not_restricted(fr):
    _, con = fr
    aime = fid(con, "B_F")
    con.execute("UPDATE person_computed SET birth_year = NULL, est_birth_min = 1864 WHERE person_id = ?", (aime,))
    try:
        chart = build_lifelines(con, fid(con, "A"))
        r = row(chart, "Aimé Morel")
        assert (r.birth, r.estimated, r.death) == (1864, True, 1937)
        sheet = layout_lifelines(chart, "page")
        texts = [t.text for p in sheet.pages for t in p.texts]
        assert "~1864" in texts
        assert any(ln.dash for p in sheet.pages for ln in p.lines if ln.color == "gold")
        with _Extra(con, aime, {"restricted_events": ["birth"]}):
            r = row(build_lifelines(con, fid(con, "A")), "Aimé Morel")
            assert (r.birth, r.estimated) == (None, False)
    finally:
        con.execute("UPDATE person_computed SET birth_year = 1866, est_birth_min = NULL WHERE person_id = ?",
                    (aime,))


def test_lifelines_person_without_printable_dates_gets_a_name_row_without_bar(fr):
    _, con = fr
    joséphine = fid(con, "A_M")
    with _Extra(con, joséphine, {"restricted_events": ["birth", "death"]}):
        chart = build_lifelines(con, fid(con, "A"))
        r = row(chart, "Joséphine Faure")
        assert (r.birth, r.death) == (None, None)
        sheet = layout_lifelines(chart, "page")
        assert "Joséphine Faure" in joined(sheet)
        assert "1862" not in joined(sheet) and "1931" not in joined(sheet)


def test_lifelines_withheld_dates_never_reach_the_axis(fr):
    _, con = fr
    odette = fid(con, "C3")   # restricted child
    con.execute("UPDATE person_computed SET birth_year = 1700 WHERE person_id = ?", (odette,))
    try:
        for audience in ("private", "shared"):
            assert axis_limits(build_lifelines(con, fid(con, "A"), audience=audience)) == (1850, 2020)
    finally:
        con.execute("UPDATE person_computed SET birth_year = 1931 WHERE person_id = ?", (odette,))


def test_lifelines_restricted_marriage_draws_no_marker(fr):
    _, con = fr
    with _Extra(con, fid(con, "B"), {"restricted_events": ["marriage"]}):
        chart = build_lifelines(con, fid(con, "A"))
        assert chart.marriage_year is None
        assert "Mariage" not in joined(layout_lifelines(chart, "page"))


# Lifelines: layout ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_lifelines_fit_with_legible_type(fr, layout, min_pt, audience):
    _, con = fr
    sheet = layout_lifelines(build_lifelines(con, fid(con, "A"), audience=audience), layout)
    _assert_clean(sheet, min_pt)
    texts = [t.text for p in sheet.pages for t in p.texts]
    assert "Mariage \u00b7 1921" in texts
    assert "LAVERGNE / MOREL" in texts
    assert "1850" in texts and "1858" in texts and "1920" in texts


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
def test_lifelines_wide_scopes_fit_or_drop_generations(fr, layout, min_pt):
    _, con = fr
    for scope in ("ancestors", "descendants"):
        chart, sheet = lifelines_sheet(con, fid(con, "A"), None, layout, scope=scope, generations=4)
        _assert_clean(sheet, min_pt)
        assert len(sheet.pages) == 1
        if chart.generations < 4 and scope == "ancestors":
            assert any("generations" in w for w in sheet.warnings)


def test_lifelines_large_tree_continues_on_further_sheets(tmp_path):
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    root = tmp_path / "big"
    init_workspace(str(root), project_id="big", name="Big", locale="en")
    ged = tmp_path / "big.ged"
    ged.write_text(fx.large_gedcom_text(400), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(root))
    con = connect_db(default_db_path(str(root)))
    try:
        start = con.execute("SELECT p.id FROM persons p JOIN person_computed pc ON pc.person_id = p.id "
                            "ORDER BY pc.birth_year LIMIT 1").fetchone()[0]
        report = render_chart(con, root, str(tmp_path / "l.html"), kind="lifelines", person=start, layout="page",
                              scope="descendants", generations=40, continue_sheets=True)
        assert report["unsupported"] is None, report
        assert report["min_pt"] >= 7
        if report["people_shown"] > 30:
            assert report["print"]["pages"] > 1
    finally:
        con.close()


# Hourglass ----------------------------------------------------------------------------------------------------


def bands(chart):
    return [(u.year, u.partner.name if u.partner else None, [c.card.name for c in u.children])
            for u in chart.descendants.root.unions]


def test_hourglass_draws_each_marriage_as_its_own_band(fr):
    _, con = fr
    chart = build_hourglass(con, fid(con, "A"), audience="shared")
    assert bands(chart) == [(1914, "Léonie Chabert", ["Émile Lavergne"]),
                            (1921, "Marie-Thérèse Morel", ["René Lavergne", "Hélène Lavergne"])]
    sheet = layout_hourglass(chart, "page")
    texts = [t.text for p in sheet.pages for t in p.texts]
    assert "1914 \u00d7 Léonie Chabert" in texts and "1921 \u00d7 Marie-Thérèse Morel" in texts
    # Émile sits under the 1914 band, René and Hélène under the 1921 band.
    band = {t.text: t for t in sheet.pages[0].texts if "\u00d7" in t.text}
    first, second = band["1914 \u00d7 Léonie Chabert"], band["1921 \u00d7 Marie-Thérèse Morel"]

    def x(name):
        return next(t.x + t.w / 2 for t in sheet.pages[0].texts if t.text == name)

    assert abs(x("Émile Lavergne") - (first.x + first.w / 2)) < abs(x("Émile Lavergne") - (second.x + second.w / 2))
    for name in ("René Lavergne", "Hélène Lavergne"):
        assert abs(x(name) - (second.x + second.w / 2)) < abs(x(name) - (first.x + first.w / 2))


def test_hourglass_ancestors_go_up_with_the_fathers_line_left(fr):
    _, con = fr
    chart = build_hourglass(con, fid(con, "A"))
    by_pos = {c.pos: c.name for c in chart.ancestors}
    assert by_pos == {2: "François Lavergne", 3: "Joséphine Faure", 4: "Étienne Lavergne", 5: "Françoise Bérard",
                      6: "Benoît Faure", 7: "Marie-Françoise Philomène Faure-Chevrier"}
    sheet = layout_hourglass(chart, "page")
    texts = sheet.pages[0].texts

    def y(name):
        return next(t.y for t in texts if t.text == name)

    assert y("Étienne Lavergne") < y("François Lavergne") < y("Jean-Baptiste Lavergne") < y("René Lavergne")
    assert next(t.x for t in texts if t.text == "François Lavergne") < next(
        t.x for t in texts if t.text == "Joséphine Faure")


def test_hourglass_last_generation_is_first_names_without_boxes(fr):
    _, con = fr
    sheet = layout_hourglass(build_hourglass(con, fid(con, "A"), audience="shared"), "poster")
    page = sheet.pages[0]
    bernard = [t for t in page.texts if t.text == "Bernard"]
    assert len(bernard) == 1
    assert not any(s.box.contains(bernard[0].box) for s in page.cards)
    assert "Bernard Lavergne" not in [t.text for t in page.texts]


def test_hourglass_small_proof_puts_quinn_under_cara(small):
    chart = build_hourglass(small, _sid(small, "Adam"))
    assert bands(chart) == [(1922, "Bea Test", ["Cara Test", "Dan Test"]), (1925, "Lena Test", ["Max Test"])]
    cara = chart.descendants.root.unions[0].children[0]
    assert [[c.card.name for c in u.children] for u in cara.unions] == [["Quinn Test"]]
    sheet = layout_hourglass(chart, "page")
    page = sheet.pages[0]
    quinn = next(t for t in page.texts if t.text == "Quinn")
    cara_box = next(s.box for s in page.cards if s.card is not None and getattr(s.card, "name", "") == "Cara Test")
    assert cara_box.x <= quinn.x + quinn.w / 2 <= cara_box.right
    assert quinn.y > cara_box.bottom


def test_hourglass_shared_hides_withheld_ancestors_as_blank_slots(fr):
    _, con = fr
    chart = build_hourglass(con, fid(con, "B"), up=2, audience="shared")
    kinds = {c.pos: c.kind for c in chart.ancestors}
    # Marie-Thérèse's paternal grandmother Eugénie is restricted; her mother's father is unknown.
    assert kinds[5] == "blank" and kinds[6] == "blank"
    names = joined(layout_hourglass(chart, "page"))
    assert "Eugénie" not in names and "Personne" not in names and "inconnu" not in names


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_hourglass_fits_with_legible_type(fr, layout, min_pt, audience):
    _, con = fr
    sheet = layout_hourglass(build_hourglass(con, fid(con, "A"), audience=audience), layout)
    _assert_clean(sheet, min_pt)
    texts = joined(sheet)
    assert "Autour de Jean-Baptiste Lavergne" in texts
    for name in ("Étienne Lavergne", "Joséphine Faure", "Émile Lavergne", "Hélène Lavergne"):
        assert name in texts, name


# Registry, report, privacy and CLI -------------------------------------------------------------------------


def test_registry_lists_the_slice_three_kinds():
    assert CHART_KINDS["lifelines"]["layouts"] == ("poster", "page")
    assert CHART_KINDS["hourglass"]["layouts"] == ("poster", "page")
    assert "scope" in CHART_KINDS["lifelines"]["options"]


@pytest.mark.parametrize("kwargs,needle", [
    ({"kind": "descendants", "scope": "ancestors"}, "lifelines"),
    ({"kind": "couple", "scope": "descendants"}, "lifelines"),
    ({"kind": "lifelines", "scope": "everyone"}, "ancestors"),
    ({"kind": "lifelines", "layout": "spread"}, "poster"),
    ({"kind": "hourglass", "layout": "spread"}, "poster"),
    ({"kind": "hourglass", "variant": "curved"}, "variant"),
])
def test_slice_three_options_are_reported_not_raised(fr, tmp_path, kwargs, needle):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "x.html"), person=fid(con, "A"), **kwargs)
    assert report["unsupported"] and needle in report["unsupported"]
    assert not (tmp_path / "x.html").exists()


@pytest.mark.parametrize("kind", ["lifelines", "hourglass"])
def test_report_contract_version_1(fr, tmp_path, kind):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "c.html"), kind=kind, person=fid(con, "A"), layout="page",
                          audience="shared")
    assert report["report_version"] == 1 and report["kind"] == kind and report["unsupported"] is None
    assert {"layout", "path", "html_path", "pdf_path", "generations", "numbering", "audience", "people_shown",
            "withheld", "privacy", "warnings", "min_pt", "print", "clearance"} <= report.keys()
    assert set(report["privacy"]) == {"withheld", "restricted", "living", "unnamed_parents_hidden"}
    assert report["print"]["trim_mm"] == [297, 210] and report["print"]["bleed_mm"] == 3
    assert report["clearance"] == []
    html = (tmp_path / "c.html").read_text(encoding="utf-8")
    for clue in ("Odette", "Gérard", "Thierry", "Personne", "non relevé", "omises", "inconnu"):
        assert clue not in html, clue


def test_shared_output_does_not_change_when_a_restricted_birth_year_moves(fr, tmp_path):
    root, con = fr
    moved = {"C3": None, "D12": None}   # a restricted child and a restricted birth event
    for key in moved:
        moved[key] = con.execute("SELECT birth_year FROM person_computed WHERE person_id = ?",
                                 (fid(con, key),)).fetchone()[0]
    outputs = []
    try:
        for year in (1940, 1961):
            for key in moved:
                con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, fid(con, key)))
            run = []
            for kind, extra in (("lifelines", {}), ("lifelines", {"scope": "descendants"}), ("hourglass", {})):
                for layout in ("poster", "page"):
                    out = tmp_path / f"{kind}-{layout}-{year}.html"
                    render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), layout=layout,
                                 audience="shared", **extra)
                    run.append(out.read_text(encoding="utf-8"))
            outputs.append(run)
    finally:
        for key, year in moved.items():
            con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, fid(con, key)))
    assert outputs[0] == outputs[1]


def _pdf_content(path):
    """What a PDF draws: its page boxes and every decompressed stream except embedded font programs and the
    cross-reference stream. WeasyPrint writes slightly different font subsets for the same HTML on every run."""
    import zlib

    data = open(path, "rb").read()
    out = re.findall(rb"/(?:MediaBox|TrimBox|BleedBox)\s*\[[^\]]*\]", data)
    for m in re.finditer(rb"<<((?:[^<>]|<<[^<>]*>>)*)>>\s*stream\r?\n", data):
        if b"/XRef" in m.group(1):
            continue
        end = data.find(b"endstream", m.end())
        try:
            body = zlib.decompress(data[m.end():end])
        except zlib.error:
            body = data[m.end():end]
        if body[:4] in (b"OTTO", b"\x00\x01\x00\x00", b"true") or b"/FontFile" in m.group(1):
            continue
        out.append(body)
    assert len(out) > 3
    return out


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
def test_shared_lifelines_pdf_does_not_change_when_a_restricted_birth_year_moves(fr, tmp_path):
    root, con = fr
    odette = fid(con, "C3")
    pdfs = []
    try:
        for year in (1931, 1899):
            con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, odette))
            out = tmp_path / str(year) / "l.pdf"
            render_chart(con, root, str(out), kind="lifelines", person=fid(con, "A"), layout="page",
                         audience="shared")
            pdfs.append(_pdf_content(out))
    finally:
        con.execute("UPDATE person_computed SET birth_year = 1931 WHERE person_id = ?", (odette,))
    assert pdfs[0] == pdfs[1]


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
@pytest.mark.parametrize("kind", ["lifelines", "hourglass"])
def test_page_pdf_trim_box_is_a4_landscape_with_bleed(fr, tmp_path, kind):
    root, con = fr
    out = tmp_path / f"{kind}.pdf"
    report = render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), layout="page")
    boxes = _pdf_boxes(out)
    assert len(boxes["TrimBox"]) == len(boxes["MediaBox"]) == report["print"]["pages"]
    for (tx0, ty0, tx1, ty1), (mx0, my0, mx1, my1) in zip(boxes["TrimBox"], boxes["MediaBox"]):
        assert (round(tx1 - tx0, 1), round(ty1 - ty0, 1)) == (297, 210)
        assert [round(v, 1) for v in (tx0 - mx0, ty0 - my0, mx1 - tx1, my1 - ty1)] == [3.0] * 4


def test_cli_exports_lifelines_and_hourglass(fr, tmp_path, capsys):
    from engine.__main__ import main

    root, con = fr
    out = tmp_path / "l.html"
    code = main(["--root", str(root), "export", "chart", "lifelines", fid(con, "A"), "--scope", "ancestors",
                 "--generations", "2", "--layout", "page", "--shared", "-o", str(out)])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["kind"], report["scope"]) == ("lifelines", "ancestors")
    out = tmp_path / "h.html"
    code = main(["--root", str(root), "export", "chart", "hourglass", fid(con, "A"), "--layout", "page", "-o",
                 str(out)])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["kind"] == "hourglass"
    code = main(["--root", str(root), "export", "chart", "descendants", fid(con, "A"), "--scope", "ancestors", "-o",
                 str(tmp_path / "x.html")])
    assert code == 2
    assert "lifelines" in json.loads(capsys.readouterr().out)["unsupported"]


# Review round 1 -------------------------------------------------------------------------------------------------


def test_hourglass_unnamed_parent_slot_ignores_a_restricted_birth_year(small, tmp_path):
    """An unnamed-parent flag shows by the person's age. A restricted birth must not decide it."""
    con = small
    eli = _sid(con, "Eli")
    old = con.execute("SELECT extra_json FROM persons WHERE id = ?", (eli,)).fetchone()[0]
    rel = con.execute("SELECT id FROM relationships WHERE to_person_id = ? AND role = 'father'", (eli,)).fetchone()
    outputs = []
    try:
        con.execute("UPDATE relationships SET status = 'rejected' WHERE to_person_id = ? AND role = 'father'", (eli,))
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (json.dumps(
            {"restricted_events": ["birth"], "unnamed_parents": {"father": {"public": False}}}), eli))
        for year in (1870, 1990):
            con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, eli))
            out = tmp_path / f"h-{year}.html"
            render_chart(con, tmp_path, str(out), kind="hourglass", person=_sid(con, "Adam"), layout="page",
                         audience="shared")
            outputs.append(out.read_text(encoding="utf-8"))
    finally:
        con.execute("UPDATE person_computed SET birth_year = 1870 WHERE person_id = ?", (eli,))
        con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (old, eli))
        if rel:
            con.execute("UPDATE relationships SET status = 'accepted' WHERE id = ?", (rel[0],))
    assert rel is not None
    assert outputs[0] == outputs[1]


def _bars_under(page, name):
    """Horizontal connector bars hanging below `name`'s card, as {height: (left, right)}."""
    box = next(s.box for s in page.cards if getattr(s.card, "name", "") == name)
    cx = box.x + box.w / 2
    return {round(ln.points[0][1], 2): (min(ln.points[0][0], ln.points[1][0]), max(ln.points[0][0], ln.points[1][0]))
            for ln in page.lines if len(ln.points) == 2 and abs(ln.points[0][1] - ln.points[1][1]) < 0.01
            and box.bottom < ln.points[0][1] < box.bottom + 20
            and min(ln.points[0][0], ln.points[1][0]) - 0.01 <= cx <= max(ln.points[0][0], ln.points[1][0]) + 0.01}


@pytest.mark.parametrize("audience", ["private", "shared"])
def test_hourglass_child_unions_hang_from_separate_connectors(fr, audience):
    _, con = fr
    sheet = layout_hourglass(build_hourglass(con, fid(con, "A"), audience=audience), "page")
    page = sheet.pages[0]
    texts = {t.text: t for t in page.texts}

    def centre(name):
        return texts[name].x + texts[name].w / 2

    # Hélène's children by Marcel Vidal and by Lucien Garnier hang from two bars at different heights.
    bars = _bars_under(page, "Hélène Lavergne")
    assert len(bars) == 2, bars
    upper, lower = (bars[y] for y in sorted(bars))
    vidal, garnier = [centre("Jacqueline"), centre("Yves")], [centre("Danielle")]
    assert lower[0] <= min(vidal) + 0.01 and max(vidal) <= lower[1] + 0.01
    assert upper[1] >= garnier[0] - 0.01 and not lower[0] <= garnier[0] <= lower[1]
    if audience == "private":
        # René's union with Colette and his union with a living partner, likewise.
        assert len(_bars_under(page, "René Lavergne")) == 2


def test_report_counts_drawn_people_and_carries_diagnostics(fr, tmp_path):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "h.html"), kind="hourglass", person=fid(con, "A"),
                          layout="page", audience="shared")
    # Focus, 6 ancestors, both band partners, Émile, René, Hélène and five grandchildren.
    assert report["people_shown"] == 17
    report = render_chart(con, root, str(tmp_path / "l.html"), kind="lifelines", person=fid(con, "A"),
                          layout="page", scope="descendants", generations=3, audience="shared")
    assert report["merged_unions"]


def test_hourglass_counts_a_repeat_whose_full_card_is_cropped(small):
    """Max as the child of Dan (generation 2) and of Quinn (generation 3): with two generations drawn, only the
    repeat under Dan is on the page, and the count still includes Max."""
    from test_descendant_chart import _rel

    con = small
    mx, dan, quinn = _sid(con, "Max"), _sid(con, "Dan"), _sid(con, "Quinn")
    old = [r[0] for r in con.execute("SELECT id FROM relationships WHERE to_person_id = ? AND status = 'accepted'",
                                     (mx,))]
    con.execute("UPDATE relationships SET status = 'rejected' WHERE to_person_id = ?", (mx,))
    _rel(con, "rel_h_dm", "parent_child", dan, mx, "father")
    _rel(con, "rel_h_qm", "parent_child", quinn, mx, "mother")
    try:
        chart = build_hourglass(con, _sid(con, "Adam"), down=3)
        chart.down = 2
        sheet = layout_hourglass(chart, "poster")
        assert any(t.text.startswith("Max") for p in sheet.pages for t in p.texts)
        assert mx in sheet.people_ids
    finally:
        con.execute("DELETE FROM relationships WHERE id IN ('rel_h_dm', 'rel_h_qm')")
        con.execute("UPDATE relationships SET status = 'accepted' WHERE id IN (%s)" % ",".join("?" * len(old)), old)


# Depth labels --------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    root, con, ids = fx.build_tiny_workspace(tmp_path_factory.mktemp("tiny"))
    yield root, con, ids
    con.close()


@pytest.mark.parametrize("scope", ["ancestors", "descendants"])
def test_lifelines_subtitle_states_the_generations_drawn_not_requested(tiny, scope):
    """A one-generation family asked for three generations: the subtitle and the report say one."""
    from engine.core.descendant_layout import generations_label

    root, con, ids = tiny
    for audience in ("private", "shared"):
        chart = build_lifelines(con, ids["Jean"], scope=scope, generations=3, locale="fr", audience=audience)
        assert chart.generations == 1
        assert chart.subtitle.endswith(generations_label(1, "fr")), chart.subtitle
        assert generations_label(3, "fr") not in chart.subtitle
        report = render_chart(con, root, str(root / f"l-{scope}-{audience}.html"), kind="lifelines",
                              person=ids["Jean"], layout="page", scope=scope, generations=3, audience=audience)
        assert report["generations"] == 1


def test_time_charts_report_the_depth_asked_for(tiny):
    root, con, ids = tiny
    cases = [("lifelines", {}, 1, None), ("lifelines", {"scope": "ancestors"}, 2, None),
             ("lifelines", {"scope": "descendants", "generations": 3}, 3, None),
             ("hourglass", {}, 2, 2), ("hourglass", {"generations": 4, "descendants": 3}, 4, 3)]
    for kind, extra, requested, requested_down in cases:
        report = render_chart(con, root, str(root / f"r-{kind}.html"), kind=kind, person=ids["Jean"], layout="page",
                              audience="shared", **extra)
        assert report["generations"] == 1, (kind, extra)
        assert report["requested_generations"] == requested, (kind, extra)
        if requested_down is not None:
            assert report["descendant_generations"] == 1
            assert report["requested_descendant_generations"] == requested_down


def test_small_hourglass_grows_on_the_poster(tiny):
    from engine.core.chart_plate import PLATE_FORMATS

    root, con, ids = tiny
    sheet = layout_hourglass(build_hourglass(con, ids["Jean"], locale="fr", audience="shared"), "poster")
    names = [t.size_pt for t in sheet.pages[0].texts if t.font == "serif" and t.style == "bold"]
    assert max(names) >= 3.5 * PLATE_FORMATS["poster"].min_pt, names


def _converging(tmp_path):
    """X and Y's son Abel; Abel and Zoe's son Basile; Abel and Basile's daughter Cora. Cora descends from Abel in
    the first descendant generation and from Basile in the second, so one place is a repeat of the other."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    people = {"X": ("M", 1800), "Y": ("F", 1802), "Abel": ("M", 1830), "Zoe": ("F", 1832), "Basile": ("M", 1855),
              "Cora": ("F", 1880)}
    fams = [("F1", "X", "Y", ["Abel"]), ("F2", "Abel", "Zoe", ["Basile"]), ("F3", "Basile", "Abel", ["Cora"])]
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    for n, (sex, born) in people.items():
        lines += [f"0 @{n}@ INDI", f"1 NAME {n} /Conv/", f"1 SEX {sex}", "1 BIRT", f"2 DATE {born}", "1 DEAT",
                  f"2 DATE {born + 60}"]
        lines += [f"1 FAMS @{f}@" for f, h, w, _ in fams if n in (h, w)]
        lines += [f"1 FAMC @{f}@" for f, _, _, kids in fams if n in kids]
    for f, h, w, kids in fams:
        lines += [f"0 @{f}@ FAM", f"1 HUSB @{h}@", f"1 WIFE @{w}@"] + [f"1 CHIL @{k}@" for k in kids]
    lines.append("0 TRLR")
    root = tmp_path / "conv"
    init_workspace(str(root), project_id="conv", name="Conv", locale="en")
    (tmp_path / "c.ged").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import_gedcom_to_workspace(str(tmp_path / "c.ged"), str(root), root_person=None)
    return root, connect_db(default_db_path(str(root)))


def test_hourglass_prints_the_number_a_repeat_refers_to_in_the_unboxed_generation(tmp_path):
    root, con = _converging(tmp_path)
    for layout in ("page", "poster"):
        sheet = layout_hourglass(build_hourglass(con, "X", up=0, down=3, locale="en"), layout)
        texts = [t.text for t in sheet.pages[0].texts]
        refs = {m for t in texts for m in re.findall(r"= ?(\d+(?:\.\d+)+)", t)}
        assert refs, texts
        for ref in refs:
            assert any(ref in t.split() for t in texts if not t.startswith("=")), (ref, texts)
    con.close()


def test_hourglass_fallback_measures_only_the_descendants_it_draws(tmp_path):
    """A long name three generations down must not stop the page from showing the two generations that fit."""
    from engine.core.descendants import build_descendants
    from test_descendant_chart import _wide

    root, con = _wide(tmp_path, width=4, depth=3)
    deep = [n.card.person_id for n in build_descendants(con, "W1", "W2").root.walk()
            if (n.card.number or "").count(".") == 3 and n.card.person_id]
    con.execute("UPDATE persons SET full_name = ?, surname = ? WHERE id = ?",
                ("Gus Wortheringtonfeatherstonehaughcholmondeleymarjoribanks",
                 "Wortheringtonfeatherstonehaughcholmondeleymarjoribanks", deep[0]))
    sheet = layout_hourglass(build_hourglass(con, "W1", up=0, down=3, locale="en"), "page")
    assert sheet.descendant_generations < 3
    con.close()
