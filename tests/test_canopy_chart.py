"""The canopy variant of the couple chart, up to nine generations, and its preview. Everyone is invented."""
from __future__ import annotations

import html
import json
import math
import os
import re
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import canopy_fixture  # noqa: E402
import couple_fixture as fx  # noqa: E402
import organic_fixture  # noqa: E402
from engine.core.canopy_chart import MOST, STRINGS, Repeated, layout_canopy, recorded, shared_by_both  # noqa: E402
from engine.core.charts import render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes  # noqa: E402

PAPER = {"page": ((297, 210), 7), "a3": ((420, 297), 8), "a2": ((594, 420), 8.5), "poster": ((700, 500), 8.5),
         "a1": ((841, 594), 8.5), "a0": ((1189, 841), 8.5)}
PT = 25.4 / 72


@pytest.fixture(scope="module")
def wide(tmp_path_factory):
    """About 660 ancestors in nine generations."""
    root, con, person = canopy_fixture.build_workspace(tmp_path_factory.mktemp("canopy"))
    yield root, con, person
    con.close()


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con, fx.person_id(con, "fr", "A")
    con.close()


def words(sheet):
    return " ".join(t.text for t in sheet.pages[0].texts)


def corners(t, share=.8):
    """The corners of a text as printed. Letters fill about `share` of the line's height."""
    cx, cy, a = t.x + t.w / 2, t.y + t.h / 2, math.radians(t.rotate)
    h = t.size_pt * PT * share / 2
    return [(cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a))
            for x, y in ((t.w / 2, h), (t.w / 2, -h), (-t.w / 2, -h), (-t.w / 2, h))]


def apart(p, q):
    """Whether a straight line separates two rectangles."""
    for one in (p, q):
        for i in range(2):
            ax, ay = one[i + 1][0] - one[i][0], one[i + 1][1] - one[i][1]
            a, b = [x * ax + y * ay for x, y in p], [x * ax + y * ay for x, y in q]
            if max(a) <= min(b) or max(b) <= min(a):
                return True
    return False


def assert_clean(sheet, floor):
    page = sheet.pages[0]
    assert min(t.size_pt for t in page.texts) >= floor - 1e-6 and sheet.min_pt >= floor - 1e-6
    boxes = [(corners(t), t) for t in page.texts]
    cells = {}
    size = page.trim_w / 40
    for n, (points, t) in enumerate(boxes):
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        assert page.safe.x - .01 <= min(xs) and max(xs) <= page.safe.right + .01, t.text
        assert page.safe.y - .01 <= min(ys) and max(ys) <= page.safe.bottom + .01, t.text
        for i in range(int(min(xs) // size), int(max(xs) // size) + 1):
            for j in range(int(min(ys) // size), int(max(ys) // size) + 1):
                cells.setdefault((i, j), set()).add(n)
    for found in cells.values():
        for a in found:
            for b in found:
                assert a >= b or apart(boxes[a][0], boxes[b][0]), (boxes[a][1].text, boxes[b][1].text)
    for x, y, r, _ in page.dots:
        assert page.safe.x <= x - r and x + r <= page.safe.right and page.safe.y <= y - r and y + r <= page.safe.bottom
        for n in cells.get((int(x // size), int(y // size)), ()):
            points, t = boxes[n]
            assert t.text.isdigit() or apart(points, [(x + .1, y + .1), (x + .1, y - .1), (x - .1, y - .1), (x - .1, y + .1)]), \
                t.text


@pytest.mark.parametrize("depth", range(1, 10))
def test_everybody_has_a_name_and_nothing_overlaps(wide, depth):
    _, con, person = wide
    sheet = layout_canopy(con, person, layout="a0", generations=depth, descendants=3, name_living=True)
    assert_clean(sheet, 8.5)
    assert sheet.generations == depth and sheet.descendant_generations == 2
    entries = [e for e in sheet.canvas.family.entries.values() if e.kind in ("person", "repeat")]
    text = " ".join(t.text for t in sheet.pages[0].texts)
    for entry in entries:
        name = entry.name or entry.texts[0][0]
        assert all(part in text for part in name.split(" ")[-1:]), name
    dots = {n.id for n in sheet.canvas.family.up.walk() if n.dotted}
    assert len([e for i, e in sheet.canvas.family.entries.items() if i in dots]) == len(dots)


@pytest.mark.parametrize("depth", (3, 6, 9))
def test_the_partners_names_stand_on_the_same_side(wide, depth):
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=depth, descendants=3, name_living=True)
    y = sheet.canvas.got.cy
    bold = {t.text: t.y - y for t in sheet.pages[0].texts if t.font == "serif" and t.style == "bold"}
    assert abs(bold["Jules"] - bold["Camille"]) < .01


def children_and_partners(tmp_path, count):
    """A couple with `count` married children and no grandchildren. Everybody but the couple is living."""
    people = {"Paul Lind": ("M", 1930), "Anne Berg": ("F", 1932)}
    marriages = [("Paul Lind", "Anne Berg", [])]
    for i in range(count):
        child, spouse = f"Hugo{i} Lind", f"Vera{i} Sund"
        people.update({child: ("M", 1961), spouse: ("F", 1963)})
        marriages[0][2].append(child)
        marriages.append((child, spouse, []))
    return family(tmp_path, people, marriages)


@pytest.mark.parametrize("layout", list(PAPER))
def test_a_descendant_without_children_has_the_partner_below_the_name(tmp_path, layout):
    con, ids = children_and_partners(tmp_path, 2)
    sheet = layout_canopy(con, ids["Paul Lind"], layout=layout, descendants=1, name_living=True)
    private = layout_canopy(con, ids["Paul Lind"], layout=layout, descendants=1)
    con.close()
    assert_clean(sheet, PAPER[layout][1])
    assert "\u00d7 Vera0 Sund" in words(sheet) and "\u00d7 Vera1 Sund" in words(sheet)
    assert {ids["Vera0 Sund"], ids["Vera1 Sund"]} <= sheet.shown
    assert "Sund" not in words(private) and not {ids["Vera0 Sund"], ids["Vera1 Sund"]} & private.shown


def test_partners_give_way_before_the_names_of_the_descendants_shrink(tmp_path, monkeypatch):
    from engine.core import canopy_chart

    con, ids = children_and_partners(tmp_path, 9)
    size = lambda s: next(t.size_pt for t in s.pages[0].texts if t.text.startswith("Hugo0"))    # noqa: E731
    sheet = layout_canopy(con, ids["Paul Lind"], layout="page", descendants=1, name_living=True)
    monkeypatch.setattr(canopy_chart._Canvas, "mates", lambda *a: [])
    without = layout_canopy(con, ids["Paul Lind"], layout="page", descendants=1, name_living=True)
    con.close()
    assert_clean(sheet, 7)
    assert size(sheet) == size(without)


@pytest.mark.parametrize("layout", ("page", "a0"))
def test_type_never_grows_outwards(tmp_path_factory, layout):
    _, con, person = organic_fixture.build_workspace(tmp_path_factory.mktemp("full"))
    sheet = layout_canopy(con, person, layout=layout, name_living=True)
    con.close()
    along = [t.size_pt for t in sheet.pages[0].texts if t.rotate]
    assert max(along) <= max(sheet.canvas.parents_pt, sheet.canvas.floor) + 1e-6


@pytest.mark.parametrize("layout,depth", [("a1", 7), ("poster", 7), ("a2", 6), ("a3", 5), ("page", 4)])
def test_circled_numbers_at_the_edge_stay_on_the_sheet(wide, layout, depth):
    sheet = layout_canopy(wide[1], wide[2], layout=layout, generations=depth, name_living=True)
    assert sheet.canvas.repeated or depth < 4
    assert_clean(sheet, PAPER[layout][1])


def test_nine_generations_hold_six_hundred_people_quickly(wide):
    start = time.time()
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=9, descendants=3, name_living=True)
    assert time.time() - start < 30
    assert len(sheet.shown) > 600 and sheet.canvas.years_left_out < len(sheet.shown) * .05


@pytest.mark.parametrize("layout", list(PAPER))
@pytest.mark.parametrize("audience", ("private", "shared"))
def test_every_size_is_legible(fr, layout, audience):
    trim, floor = PAPER[layout]
    sheet = layout_canopy(fr[1], fr[2], layout=layout, descendants=2, audience=audience)
    assert sheet.trim_mm == trim and sheet.bleed_mm == 3
    assert_clean(sheet, floor)


@pytest.mark.parametrize("layout,least", [("page", 4), ("a3", 5), ("a2", 5), ("poster", 5), ("a1", 6), ("a0", 6)])
def test_a_tree_without_gaps(tmp_path_factory, layout, least):
    root, con, person = organic_fixture.build_workspace(tmp_path_factory.mktemp("full"))
    sheet = layout_canopy(con, person, layout=layout, descendants=3, name_living=True)
    con.close()
    assert_clean(sheet, PAPER[layout][1])
    assert sheet.generations >= least and sheet.descendant_generations >= 1


def test_without_being_asked_it_draws_up_to_seven(wide):
    sheet = layout_canopy(wide[1], wide[2], layout="a0", name_living=True)
    assert sheet.generations == 7 and sheet.requested[0] == 7


def test_a_depth_that_does_not_fit_is_refused(wide):
    with pytest.raises(ChartDoesNotFit, match="Use fewer --generations"):
        layout_canopy(wide[1], wide[2], layout="page", generations=9)


# Repeated ancestors ----------------------------------------------------------------------------------------------


def test_repeats_appear_only_when_the_sheet_reaches_them(wide):
    _, con, person = wide
    six, seven = (layout_canopy(con, person, layout="a0", generations=g, name_living=True) for g in (6, 7))
    both = [r for r in seven.canvas.repeated if {p[0] for p in r.places} == {"a", "b"}]
    assert len(both) == 1 and [p[1] for p in both[0].places] == [6, 7]
    assert len(six.canvas.repeated) == 1 and six.canvas.link_panel is None and seven.canvas.link_panel is True
    s = STRINGS["fr"]
    assert "Le lien entre Jules et Camille" in words(seven) and "Le lien entre" not in words(six)
    pair = s["pair"].format(a=both[0].names[0], b=both[0].names[1])
    assert pair in words(seven) and pair not in words(six)
    assert "génération Jules 6 · Camille 7" in words(seven)


def test_every_place_carries_the_number_and_its_line_ends_once(wide):
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=9, name_living=True)
    for r in sheet.canvas.repeated:
        nodes = {n.id: n for n in sheet.canvas.family.up.walk()}
        places = [nodes[f"a{pos}"] for _, _, pos in r.places]
        assert sum(1 for n in places if not n.kids) >= len(places) - 1
        marks = [t for t in sheet.pages[0].texts if t.text == str(r.number)]
        assert len(marks) >= len(r.places) * len(r.people)


def test_the_panel_names_everybody_between_the_partner_and_the_shared_couple(wide):
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=7, name_living=True)
    (r, lines), = sheet.canvas.links()
    assert [len(line) for line in lines] == [6, 7]          # generation 5 down to the partner, and 6 down
    assert lines[0][-1][0] == "Jules Tessonnet" and lines[1][-1][0] == "Camille Vaubrun"
    without = layout_canopy(wide[1], wide[2], layout="a0", generations=7, name_living=True, link_panel=False)
    assert without.canvas.link_panel is False and "Le lien entre" not in words(without)
    assert len(without.canvas.repeated) == len(sheet.canvas.repeated)


def test_a_couple_reached_through_another_shared_couple_comes_last():
    def couple(number, *places):
        return Repeated(number, ["m", "f"], [], [(side, pos.bit_length() - 2, pos) for side, pos in places])

    near = couple(1, ("a", 0b10000), ("b", 0b11000))                        # the parents of 1000 and of 1100
    above = couple(2, ("a", 0b1011000), ("b", 0b1100000))                   # b reaches them through 110000's parents only
    far = couple(3, ("a", 0b10110100), ("b", 0b11110100))
    own = couple(4, ("a", 0b1011100), ("a", 0b1011010))
    assert [r.number for r in shared_by_both([near, above, far, own])] == [1, 3, 2]
    father = Repeated(1, ["F"], ["Father"], [("a", 3, 0b10000), ("b", 3, 0b11000)])       # the mothers differ
    mothers = Repeated(2, ["M", "N"], ["M", "N"], [("a", 4, 0b100010), ("b", 4, 0b110010)])
    assert [r.number for r in shared_by_both([father, mothers, far])] == [1, 2, 3]


def test_repeated_ancestors_are_not_drawn_stronger(wide):
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=9, name_living=True)
    by_group = {}
    for curve, line in zip(sheet.canvas.got.curves, sheet.canvas.lines[-len(sheet.canvas.got.curves) - 1:]):
        by_group.setdefault(curve.group, set()).add(line.color)
    assert all(len(colors) == 1 for colors in by_group.values())


def family(tmp_path, people, marriages):
    """A small workspace. `people` maps a name to its sex and birth year, `marriages` lists (man, woman, children).
    Whoever was born from 1960 on is living."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    ids = {name: f"@I{i + 1}@" for i, name in enumerate(people)}
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    for name, (sex, born) in people.items():
        given, _, surname = name.rpartition(" ")
        lines += [f"0 {ids[name]} INDI", f"1 NAME {given} /{surname}/", f"1 SEX {sex}"]
        lines += ["1 BIRT", f"2 DATE {born}", *(["1 DEAT", f"2 DATE {born + 60}"] if born < 1960 else [])] \
            if born else ["1 DEAT Y"]
        lines += [f"1 FAMS @F{i}@" for i, m in enumerate(marriages, 1) if name in m[:2]]
        lines += [f"1 FAMC @F{i}@" for i, m in enumerate(marriages, 1) if name in m[2]]
    for i, (man, woman, children) in enumerate(marriages, 1):
        lines += [f"0 @F{i}@ FAM", f"1 HUSB {ids[man]}", f"1 WIFE {ids[woman]}"] + [f"1 CHIL {ids[c]}" for c in children]
    root, ged = tmp_path / "small", tmp_path / "small.ged"
    init_workspace(str(root), project_id="small", name="Small", locale="en")
    ged.write_text("\n".join(lines + ["0 TRLR"]) + "\n", encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(root), root_person=next(iter(people)))
    con = connect_db(default_db_path(str(root)))
    return con, {n: con.execute("SELECT id FROM persons WHERE full_name = ?", (n,)).fetchone()[0] for n in people}


def test_a_second_wife_is_not_credited_with_the_first_ones_children(tmp_path):
    """Otto is an ancestor three times: twice with Ida, once with Vera."""
    con, ids = family(tmp_path, {
        "Paul Lind": ("M", 1880), "Anne Lind": ("F", 1882), "Karl Lind": ("M", 1850), "Rosa Lind": ("F", 1852),
        "Emil Lind": ("M", 1855), "Mina Falk": ("F", 1857), "Otto Lind": ("M", 1820), "Ida Berg": ("F", 1822),
        "Vera Dorn": ("F", 1828)},
        [("Paul Lind", "Anne Lind", []), ("Karl Lind", "Rosa Lind", ["Paul Lind"]), ("Emil Lind", "Mina Falk", ["Anne Lind"]),
         ("Otto Lind", "Ida Berg", ["Karl Lind", "Rosa Lind"]), ("Otto Lind", "Vera Dorn", ["Emil Lind"])])
    sheet = layout_canopy(con, ids["Paul Lind"], ids["Anne Lind"], layout="a0")
    con.close()
    found = {tuple(r.names): {p[0] for p in r.places} for r in sheet.canvas.repeated}
    assert found == {("Otto Lind",): {"a", "b"}, ("Ida Berg",): {"a"}}
    assert [r.names for r, _ in sheet.canvas.links()] == [["Otto Lind"]]


def test_a_partner_who_is_also_an_ancestor_keeps_the_name(tmp_path):
    con, ids = family(tmp_path, {"Arthur Lind": ("M", 1800), "Clara Lind": ("F", 1830), "Mina Falk": ("F", 1805)},
                      [("Arthur Lind", "Clara Lind", []), ("Arthur Lind", "Mina Falk", ["Clara Lind"])])
    for audience in ("private", "shared"):
        sheet = layout_canopy(con, ids["Arthur Lind"], ids["Clara Lind"], layout="a0", audience=audience)
        assert words(sheet).count("Arthur") == 4 and "Protected" not in words(sheet)    # + footer
        assert sheet.canvas.repeated == [] and STRINGS["en"]["numbers"] not in words(sheet)
    con.close()


def test_a_long_list_gives_way_before_the_depth_does(tmp_path):
    """Sixteen couples repeat at the fifth generation and nobody stands below: the corner is low."""
    people, marriages = {"Paul Lind": ("M", 1900), "Anne Lind": ("F", 1902)}, [("Paul Lind", "Anne Lind", [])]
    row = ["Paul Lind", "Anne Lind"]
    for level in range(1, 5):
        above = []
        for child in row:
            n = len(people)
            pair = f"Karl Num{n}", f"Rosa Num{n + 1}"
            people[pair[0]], people[pair[1]] = ("M", 1900 - 28 * level), ("F", 1902 - 28 * level)
            marriages.append((*pair, [child]))
            above += pair
        row = above
    for i in range(16):
        pair = f"Otto Top{i}", f"Ida Top{i}"
        people[pair[0]], people[pair[1]] = ("M", 1750), ("F", 1752)
        marriages.append((*pair, [row[i], row[i + 16]]))
    con, ids = family(tmp_path, people, marriages)
    sheet = layout_canopy(con, ids["Paul Lind"], ids["Anne Lind"], layout="a0", generations=5)
    con.close()
    assert_clean(sheet, 8.5)
    assert len(sheet.canvas.repeated) == 16 and "and " in words(sheet)
    assert any("leaves out" in w for w in sheet.warnings)


# Dates and privacy -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("years,printed", [("1840–1901", "1840–1901"), ("~1840–1901", "+\u00a01901"),
                                           ("°\u00a0~1840", ""), ("°\u00a01840", "°\u00a01840"), ("", "")])
def test_an_earliest_possible_year_is_not_printed(years, printed):
    assert recorded(years, "+") == printed


def test_no_estimate_stands_on_the_sheet(wide, fr):
    for _, con, person in (wide, fr):
        assert "~" not in words(layout_canopy(con, person, layout="a0", descendants=2, name_living=True))


def test_living_people_are_named_only_when_asked_and_protected_people_never(fr, tmp_path):
    root, con, person = fr
    texts = {}
    for name, extra in (("plain", {}), ("named", {"name_living": True}), ("shared", {"audience": "shared"})):
        for preview in (False, True):
            out = tmp_path / f"{name}{preview}.html"
            report = render_chart(con, root, str(out), kind="couple", person=person, variant="canopy", descendants=2,
                                  layout="a0", preview=preview, **extra)
            assert report["unsupported"] is None
            texts[name, preview] = html.unescape(out.read_text(encoding="utf-8")) + json.dumps(
                {k: report[k] for k in ("repeated_ancestors", "warnings")}, ensure_ascii=False)
    for (name, _), text in texts.items():
        assert ("Gérard" in text) == (name == "named")
        assert "Odette" not in text and "Pascal" not in text


def test_a_withheld_ancestor_takes_no_part_in_the_list_and_the_panel(tmp_path):
    root, con, person = canopy_fixture.build_workspace(tmp_path)
    sheet = layout_canopy(con, person, layout="a0", generations=7, name_living=True)
    shared = next(r for r in sheet.canvas.repeated if len({p[0] for p in r.places}) == 2)
    con.execute("UPDATE persons SET privacy = 'restricted' WHERE id IN (?, ?)", shared.people)
    con.execute("UPDATE person_computed SET is_living = 0")
    for audience in ("private", "shared"):
        after = layout_canopy(con, person, layout="a0", generations=7, audience=audience)
        assert not any(set(r.people) & set(shared.people) for r in after.canvas.repeated)
        assert after.canvas.link_panel is None
        assert not any(name in words(after) for name in shared.names)
    con.close()


def test_withheld_people_are_in_neither_the_list_nor_the_panel_of_a_private_chart(wide):
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=7)        # both partners are living
    texts = [t.text for t in sheet.pages[0].texts]
    assert sheet.canvas.repeated and sheet.canvas.link_panel is None
    assert "génération à gauche 6 · à droite 7" in texts
    assert not any("vivante" in t for t in texts if t.startswith("génération"))


def test_the_check_of_a_preview_knows_who_is_withheld_on_every_sheet(tmp_path, monkeypatch):
    """First cousins on A4: only the sheet without the panel has room for the grandchildren, one with a living wife."""
    from engine.core import canopy_chart, chart_plate

    people = {"Paul Lind": ("M", 1905), "Anne Berg": ("F", 1907), "Karl Lind": ("M", 1875), "Mina Falk": ("F", 1877),
              "Emil Berg": ("M", 1874), "Rosa Lind": ("F", 1878), "Otto Lind": ("M", 1845), "Ida Dorn": ("F", 1847)}
    marriages = [("Paul Lind", "Anne Berg", []), ("Karl Lind", "Mina Falk", ["Paul Lind"]),
                 ("Emil Berg", "Rosa Lind", ["Anne Berg"]), ("Otto Lind", "Ida Dorn", ["Karl Lind", "Rosa Lind"])]
    for i in range(3):
        child, spouse, below = f"Hugo{i} Lind", f"Vera{i} Sund", [f"Tim{i}{n} Lind" for n in range(6)]
        people.update({child: ("M", 1930 + i), spouse: ("F", 1932), **{k: ("M", 1956) for k in below}})
        marriages[0][2].append(child)
        marriages.append((child, spouse, below))
    people["Lena Sund"] = ("F", 1961)
    marriages.append(("Tim00 Lind", "Lena Sund", []))
    con, ids = family(tmp_path, people, marriages)
    checked, sheets = [], []
    real_check, real_layout = chart_plate.clearance_check, canopy_chart.layout_canopy
    monkeypatch.setattr(chart_plate, "clearance_check",
                        lambda withheld, *a: checked.append({p["id"] for p in withheld}) or real_check(withheld, *a))
    monkeypatch.setattr(canopy_chart, "layout_canopy", lambda *a, **k: sheets.append(real_layout(*a, **k)) or sheets[-1])
    render_chart(con, tmp_path, str(tmp_path / "p.html"), kind="couple", person=ids["Paul Lind"],
                 partner=ids["Anne Berg"], variant="canopy", layout="page", descendants=2, audience="shared", preview=True)
    con.close()
    withheld = [{p["id"] for p in s.descendants.withheld_people} for s in sheets]
    assert len(sheets) == 2 and not withheld[0] and withheld[1]     # the case this test is about
    assert withheld[1] <= checked[0]


def test_a_number_without_years_has_no_stray_dot(tmp_path):
    """Two grandchildren without dates marry each other, so their children carry numbers."""
    people = {"Paul Lind": ("M", 1800), "Anne Berg": ("F", 1802), "Hugo Lind": ("M", 1830), "Vera Sund": ("F", 1831),
              "Rosa Lind": ("F", 1832), "Emil Falk": ("M", 1829), "Tim Lind": ("M", None), "Ada Falk": ("F", None),
              "Nils Lind": ("M", 1885)}
    con, ids = family(tmp_path, people, [
        ("Paul Lind", "Anne Berg", ["Hugo Lind", "Rosa Lind"]), ("Hugo Lind", "Vera Sund", ["Tim Lind"]),
        ("Emil Falk", "Rosa Lind", ["Ada Falk"]), ("Tim Lind", "Ada Falk", ["Nils Lind"])])
    sheet = layout_canopy(con, ids["Paul Lind"], ids["Anne Berg"], layout="a0", descendants=3)
    con.close()
    texts = [t.text for t in sheet.pages[0].texts]
    assert any(re.fullmatch(r"1\.1\.1", t) for t in texts), texts
    assert not any(t.strip().startswith("\u00b7") for t in texts)


# Options and preview ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("extra,reason", [
    ({"variant": "wings", "preview": True}, "--variant canopy"), ({"preview": True}, "--variant canopy"),
    ({"variant": "wings", "link_panel": False}, "--variant canopy"), ({"variant": "canopy", "generations": 10}, "1 to 9"),
    ({"variant": "canopy", "generations": 0}, "1 to 9"), ({"variant": "canopy", "layout": "spread"}, "poster"),
    ({"kind": "bowtie", "variant": "canopy"}, "canopy"), ({"kind": "family-bowtie", "variant": "canopy"}, "canopy"),
    ({"kind": "fan", "preview": True}, "--preview"), ({"variant": "canopy", "preview": True, "out": "x.pdf"}, ".html"),
    ({"variant": "canopy", "name_living": True, "audience": "shared"}, "--name-living")])
def test_a_wrong_option_is_refused_in_plain_words(fr, tmp_path, extra, reason):
    extra = {"kind": "couple", **extra}
    out = tmp_path / extra.pop("out", "x.html")
    report = render_chart(fr[1], fr[0], str(out), person=fr[2], **extra)
    assert reason in report["unsupported"] and not out.exists()


def test_the_preview_shows_every_depth_and_needs_no_network(wide, tmp_path):
    root, con, person = wide
    out, start = tmp_path / "p.html", time.time()
    kw = dict(kind="couple", person=person, variant="canopy", layout="a0", descendants=3, name_living=True)
    report = render_chart(con, root, str(out), preview=True, **kw)
    assert time.time() - start < 90
    markup = out.read_text(encoding="utf-8")
    assert [p["generations"] for p in report["previews"]] == list(range(3, MOST + 1)) and report["generations"] == 7
    assert re.findall(r'data-depth="(\d)" aria-pressed="true"', markup) == ["7"]
    assert markup.count("<template id=") == 7 + 3           # 7, 8 and 9 also without the panel
    assert not re.search(r"""(?:src|href)=|url\(|@import|https?://(?!www\.w3\.org/2000/svg)""", markup)
    for depth in (3, 9):
        one = render_chart(con, root, str(tmp_path / "one.html"), generations=depth, **kw)
        shown = next(p for p in report["previews"] if p["generations"] == depth)
        assert shown["people_shown"] == one["people_shown"] and shown["years_left_out"] == one["years_left_out"]
        assert shown["repeated_ancestors"] == len(one["repeated_ancestors"])
    asked = render_chart(con, root, str(out), preview=True, generations=5, **kw)
    assert asked["generations"] == 5 and len(asked["previews"]) == 7


def test_the_preview_of_a_small_family_and_a_small_sheet(fr, wide, tmp_path):
    root, con, person = fr
    small = render_chart(con, root, str(tmp_path / "s.html"), kind="couple", person=person, variant="canopy", preview=True)
    assert [p["generations"] for p in small["previews"]] == list(range(3, small["previews"][-1]["generations"] + 1))
    page = render_chart(wide[1], wide[0], str(tmp_path / "a4.html"), kind="couple", person=wide[2], variant="canopy",
                        layout="page", preview=True)
    assert 4 <= page["previews"][-1]["generations"] < 9


@pytest.mark.parametrize("locale", ("cs", "en", "fr"))
def test_every_language_has_every_sentence(wide, locale):
    assert STRINGS[locale].keys() == STRINGS["en"].keys()
    sheet = layout_canopy(wide[1], wide[2], layout="a0", generations=8, locale=locale, name_living=True)
    assert_clean(sheet, 8.5)
    assert STRINGS[locale]["repeated"] in words(sheet)


def test_command_line(wide, tmp_path, capsys):
    from engine.__main__ import main

    out = tmp_path / "c.html"
    code = main(["--root", str(wide[0]), "export", "chart", "couple", wide[2], "--variant", "canopy", "--generations", "7",
                 "--layout", "a0", "--no-link-panel", "--name-living", "--no-sync", "-o", str(out)])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["variant"] == "canopy" and report["link_panel"] is False and out.exists()


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not installed")
def test_the_pdf_has_the_size_of_the_paper(fr, tmp_path):
    out = tmp_path / "c.pdf"
    render_chart(fr[1], fr[0], str(out), kind="couple", person=fr[2], variant="canopy", layout="a3")
    assert _pdf_boxes(out)
