"""The organic couple chart on A3 to A0, and how a small family grows on the sheet. Everyone is invented."""
from __future__ import annotations

import hashlib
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
from engine.core.couple_render import chart_html  # noqa: E402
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
    surnames = [t for t in page.texts if t.font == "serif" and t.color.startswith("#")]
    for n, a in enumerate(surnames):                # two of them side by side read as one name
        for b in surnames[n + 1:]:
            gap = max(b.x - a.box.right, a.x - b.box.right, b.y - a.box.bottom, a.y - b.box.bottom)
            assert gap > .3 * a.h, (a.text, b.text)
    for x, y, r, _ in page.dots:
        assert page.safe.x <= x - r and x + r <= page.safe.right and page.safe.y <= y - r and y + r <= page.safe.bottom


@pytest.mark.parametrize("shape", STYLES)
@pytest.mark.parametrize("layout", list(PAPER))
def test_every_size_is_legible_and_clean(fr, tmp_path, layout, shape):
    assert_fits(couple(fr[1], fid(fr[1], "A"), shape, layout), layout)
    _, con, ids = fx.build_tiny_workspace(tmp_path)
    assert_fits(couple(con, ids["Jean"], shape, layout), layout)
    con.close()


@pytest.mark.parametrize("layout,least", [("a3", 4), ("a2", 4), ("poster", 4), ("a1", 4), ("a0", 5)])
@pytest.mark.parametrize("shape", STYLES)
def test_a_full_tree_fits_every_size(full, shape, layout, least):
    sheet = couple(*full, shape, layout)
    assert_fits(sheet, layout)
    assert sheet.generations >= least


# Henri La Vergne, his fathers and their wives. Nothing is known about his wife's parents.
LINE = [("Henri /La Vergne/", 1897, 1967, "Marguerite /Faucher/", 1899, 1965),
        ("Martial /La Vergne/", 1869, 1920, "Marguerite /Coudert/", 1868, 1934),
        ("François /La Vergne/", 1838, 1895, "Françoise /Faucher/", 1838, 1904),
        ("Pierre /La Vergne/", 1807, 1876, "Berthe /Vialle/", 1812, 1878),
        ("Joseph /Lavergne/", 1782, 1851, "Marie /Peyrat/", 1782, 1848),
        ("René /Lavergne/", 1755, 1803, "Marie /Peyrat/", 1756, 1822),
        ("Guillaume /Lavergne/", 1727, 1803, "Louise /Roubaud/", 1725, 1791),
        ("Pierre /Lavergne/", 1702, 1768, "Yvonne /Teyssier/", 1707, 1773)]


def line_workspace(base, children=(("Lucien /La Vergne/", 1924, 2004), ("Marie /La Vergne/", 1927, 1989)), rename=None,
                   more="", links=None):
    """Eight generations of one line with few people beside it, imported; returns (root, connection, Henri's id)."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    def person(key, sex, name, born, died, own):
        name = (rename or {}).get(key, name)
        return (f"0 @{key}@ INDI\n1 NAME {name}\n1 SEX {sex}\n1 BIRT\n2 DATE {born}\n1 DEAT\n2 DATE {died}\n"
                + "".join(f"1 {link}\n" for link in own) + (links or {}).get(key, ""))

    out = ["0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"]
    for n, (man, born, died, wife, wife_born, wife_died) in enumerate(LINE):
        parents = [f"FAMC @F{n + 1}@"] if n + 1 < len(LINE) else []
        kids = [f"H{n - 1}"] if n else [f"C{k}" for k in range(len(children))]
        out += [person(f"H{n}", "M", man, born, died, [f"FAMS @F{n}@", *parents]),
                person(f"W{n}", "F", wife, wife_born, wife_died, [f"FAMS @F{n}@"]),
                f"0 @F{n}@ FAM\n1 HUSB @H{n}@\n1 WIFE @W{n}@\n" + "".join(f"1 CHIL @{k}@\n" for k in kids)]
    out += [person(f"C{k}", "M", *child, ["FAMC @F0@"]) for k, child in enumerate(children)] + [more, "0 TRLR\n"]
    (base / "t.ged").write_text("".join(out), encoding="utf-8")
    init_workspace(str(base / "w"), project_id="line", name="La Vergne", locale="en")
    import_gedcom_to_workspace(str(base / "t.ged"), str(base / "w"), root_person="Henri La Vergne")
    con = connect_db(default_db_path(str(base / "w")))
    return base / "w", con, con.execute("SELECT id FROM persons WHERE given_name = 'Henri'").fetchone()[0]


@pytest.fixture(scope="module")
def line(tmp_path_factory):
    root, con, person = line_workspace(tmp_path_factory.mktemp("line"))
    yield root, con, person
    con.close()


@pytest.mark.parametrize("layout", list(PAPER))
@pytest.mark.parametrize("shape", STYLES)
def test_a_long_line_goes_as_far_back_as_on_the_cards(line, tmp_path, shape, layout):
    root, con, person = line
    cards = render_chart(con, str(root), str(tmp_path / "c.html"), "couple", person, layout=layout, audience="shared")
    sheet = couple(con, person, shape, layout)
    assert_fits(sheet, layout)
    assert sheet.generations >= cards["generations"] >= 6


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


def test_year_retries_only_place_headings_for_a_better_sheet(fr, monkeypatch):
    con = fr[1]
    family, _ = organic_chart._Selection(con, "couple", fid(con, "A"), None, "wings", 3, 1, None, "shared").family(3, 1)
    fmt = organic_chart.PLATE_FORMATS["poster"]
    made = organic_chart._fit(family, fmt, None, "wings", patient=True)
    assert made is not None
    # All six attempts lose the same year, so none can win.
    monkeypatch.setattr(organic_chart, "_without_years", lambda sheet: [sheet.names[0].ask.id])
    monkeypatch.setattr(organic_chart._Attempt, "labels", lambda self: pytest.fail("placing discarded headings"))
    assert organic_chart._with_more_years(made, family, fmt, None, "wings") is made


def test_short_legend_reuses_the_drawing(fr, monkeypatch):
    from engine.core import year_text

    calls, place = [], organic_chart.branch_names.place

    def counted(*args, **kwargs):
        calls.append(year_text.sign_notes())
        return place(*args, **kwargs)

    monkeypatch.setattr(organic_chart.branch_names, "place", counted)
    monkeypatch.setattr(year_text, "sign_legend", lambda *_: "≈ vers")
    sheet = couple(fr[1], fid(fr[1], "A"), "wings", "poster")
    assert "≈ vers" in words(sheet)
    assert calls and not any(calls)


def test_rough_years_match_the_original_sheet(tmp_path):
    _, con = fx.build_workspace(tmp_path, "fr", extended=True)
    try:
        con.execute("UPDATE person_computed SET birth_precision='approx', death_precision='before'")
        sheet = couple(con, fid(con, "A"), "wings", "page")
    finally:
        con.close()
    assert "≈ vers · < avant" in words(sheet)
    # Complete HTML of the same invented family at be497ff3, before layout reuse.
    assert hashlib.sha256(chart_html(sheet).encode()).hexdigest() == \
        "d339cebae5128045b42504a59af47c206a0c8dd7c925ad7ba869c085fd5115d0"


def test_growth_has_its_own_attempt_limit_even_at_the_same_size(fr, monkeypatch):
    fit, limits = organic_chart._fit, []

    def counted(*args, **kwargs):
        limits.append(kwargs.get("attempts"))
        return fit(*args, **kwargs)

    monkeypatch.setattr(organic_chart, "_fit", counted)
    monkeypatch.setattr(organic_chart, "_GROWTH", (1.0, 1.0))
    couple(fr[1], fid(fr[1], "A"), "wings", "poster")
    assert 6 in limits


def test_growing_is_given_up_early(full, monkeypatch):
    """A dense tree must not try every arrangement at a size it cannot have."""
    tried, attempt = [], organic_chart._Attempt

    def counted(*args, **kwargs):
        made = attempt(*args, **kwargs)
        tried.append((made.fmt.width, len(made.unnamed)))
        return made
    monkeypatch.setattr(organic_chart, "_Attempt", counted)
    # Neither the search for more years at the size found nor a second pass for the footer belongs to growing.
    monkeypatch.setattr(organic_chart, "_with_more_years", lambda made, *_: made)
    monkeypatch.setattr(organic_chart, "_lay_out", organic_chart._lay_out.__wrapped__)
    couple(*full, "wings", "a1")
    failed = [width for width, unnamed in tried if unnamed and width == tried[-1][0]]
    assert 0 < len(failed) <= 6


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


def refused_at_once(con, person, monkeypatch, shape="wings"):
    """The chart is refused before anybody is selected or laid out: the file may come from a stranger."""
    for name in ("build_couple_chart", "build_descendants", "_Attempt"):
        monkeypatch.setattr(organic_chart, name, lambda *a, **k: pytest.fail(f"{name} was called"))
    with pytest.raises(ChartDoesNotFit, match="more than any sheet holds"):
        couple(con, person, shape, "a0")
    con.close()


ENDLESS = "Anna " * 4000


@pytest.mark.parametrize("key,name", [("C0", ENDLESS + "/Long/"), ("W3", ENDLESS + "/Long/"),
                                      ("W7", "Eve /" + "Long" * 80 + "/"), ("C1", "?-?" * 200)])
def test_an_endless_name_is_refused_at_once(tmp_path, monkeypatch, key, name):
    _, con, person = line_workspace(tmp_path, rename={key: name})
    refused_at_once(con, person, monkeypatch)


def test_more_children_than_any_sheet_holds_are_refused_at_once(tmp_path, monkeypatch):
    children = [(f"Kid{n} /La Vergne/", 1920, 1990) for n in range(61)]
    _, con, person = line_workspace(tmp_path, children)
    refused_at_once(con, person, monkeypatch)


@pytest.mark.parametrize("who", ["H0", "C0"])
def test_more_marriages_than_any_sheet_holds_are_refused_at_once(tmp_path, monkeypatch, who):
    more = "".join(f"0 @X{n}@ INDI\n1 NAME Eve{n} /Other/\n1 SEX F\n1 DEAT\n2 DATE 1950\n1 FAMS @Y{n}@\n"
                   f"0 @Y{n}@ FAM\n1 HUSB @{who}@\n1 WIFE @X{n}@\n" for n in range(61))
    links = "".join(f"1 FAMS @Y{n}@\n" for n in range(61))
    _, con, person = line_workspace(tmp_path, more=more, links={who: links})
    refused_at_once(con, person, monkeypatch)


def test_sixty_children_are_no_reason_to_refuse(tmp_path):
    children = [(f"Kid{n} /La Vergne/", 1920, 1990) for n in range(60)]
    _, con, person = line_workspace(tmp_path, children)
    sheet = couple(con, person, "wings", "a0")
    con.close()
    assert sheet.generations == 7 and "60 more recorded relatives are not on this sheet" in words(sheet)


def test_the_children_are_selected_without_walking_the_whole_tree(tmp_path, monkeypatch):
    """A crafted tree may branch without end below the grandchildren, whom the poster does not show."""
    from engine.core import descendants

    more = ("0 @G0@ INDI\n1 NAME Zoé /La Vergne/\n1 SEX F\n1 DEAT\n2 DATE 2005\n1 FAMC @Y0@\n"
            "0 @Y0@ FAM\n1 HUSB @C0@\n1 CHIL @G0@\n")
    _, con, person = line_workspace(tmp_path, more=more, links={"C0": "1 FAMS @Y0@\n"})
    depths, build = [], descendants.build_descendants

    def spied(*args, **kwargs):
        depths.append(kwargs.get("generations"))
        return build(*args, **kwargs)
    monkeypatch.setattr(descendants, "build_descendants", spied)
    monkeypatch.setattr(organic_chart, "build_descendants", spied)
    sheet = couple(con, person, "wings", "poster")
    con.close()
    assert depths == [1] and "Zoé" not in words(sheet) and "1 more recorded relative" in words(sheet)


def test_shared_descendants_are_counted_once(line, monkeypatch):
    _, con, person = line
    counted, count = [], organic_chart._descendants
    monkeypatch.setattr(organic_chart, "_descendants", lambda *a: counted.append(a[1]) or count(*a))
    couple(con, person, "wings", "poster")
    assert len(counted) == 2                                    # once for each child, not once for each depth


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
