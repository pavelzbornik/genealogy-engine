"""Positions of the family branch drawing. All people and places are invented."""
from __future__ import annotations

import math
import os
import random
import sys
from itertools import combinations

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.core.branch_layout import (drawings, groups, layout_clusters, layout_families, layout_tree,  # noqa: E402
                                       COLORS)
from test_branches import Tree, line_tree  # noqa: E402

WIDE = dict(width=1008, height=760, dot=3.3, r0=26)
NARROW = dict(width=358, height=420, dot=2, r0=14)


def grow(t, root, n, year, seed=1, per=3):
    """Add n descendants below `root`."""
    rnd, ids = random.Random(seed), [(root, year)]
    for i in range(n):
        parent, born = ids[rnd.randrange(max(0, len(ids) - 3 * per), len(ids))]
        pid = f"{root}x{i:03d}"
        t.add(pid, parent, min(born + 24 + rnd.randrange(12), 2015))
        ids.append((pid, born + 30))


def chain(t, root, n, year, step=25):
    prev = root
    for i in range(n):
        prev = t.add(f"{root}c{i:03d}", prev, year + step * (i + 1))


def inside(d):
    x, y, w, h = d.box
    for dot in d.dots:
        assert x <= dot.x - dot.r and dot.x + dot.r <= x + w, dot
        assert y <= dot.y - dot.r and dot.y + dot.r <= y + h, dot
    for c in d.curves:
        for px, py in c.sample(40):
            assert x <= px <= x + w and y <= py <= y + h, c


def distinct(d):
    spots = [(dot.x, dot.y) for dot in d.dots]
    assert len(set(spots)) == len(spots)


def shapes():
    t = line_tree()
    yield "small", t
    t = line_tree()
    chain(t, "B", 40, 1792, 5)
    yield "long chain", t
    t = line_tree()
    grow(t, "A", 600, 1735)
    yield "600 people", t
    t = line_tree()
    for i in range(80):
        t.add(f"K{i}", "L4", 1731)
    yield "80 children", t
    t = Tree()
    t.add("L1", None, None)
    t.add("C", "L1", None)
    t.add("C1", "C", None)
    yield "no years", t


@pytest.mark.parametrize("size", [WIDE, NARROW], ids=["wide", "narrow"])
@pytest.mark.parametrize("tree", [pytest.param(t, id=name) for name, t in shapes()])
def test_nothing_leaves_the_drawing_and_nobody_shares_a_spot(tree, size):
    d = tree.derive()
    drawing = layout_tree(d, **size)
    inside(drawing)
    distinct(drawing)
    assert sorted(x.id for x in drawing.dots) == sorted(m.id for m in d.members.values()
                                                        if m.part in ("line", "side", "twig"))


def test_the_same_tree_gives_the_same_drawing_whatever_the_order_of_the_input():
    a, b = line_tree(), line_tree()
    grow(a, "A", 60, 1735)
    grow(b, "A", 60, 1735)
    b.people = dict(reversed(list(b.people.items())))
    b.links.reverse()
    assert drawings(a.derive()) == drawings(b.derive())


def test_a_later_birth_is_further_from_the_root_on_the_trunk():
    d = line_tree().derive()
    drawing = layout_tree(d, **WIDE)
    at = {x.id: x for x in drawing.dots}
    heights = [at[p].y for p in d.line]
    assert heights == sorted(heights, reverse=True) and len(set(heights)) == 4
    assert len({at[p].x for p in d.line}) == 1


def test_a_trunk_with_wrong_years_still_goes_up():
    t = line_tree()
    t.people["L2"] = t.people["L2"].__class__(id="L2", name="L2", surname="Volek", year=1702)
    d = t.derive()
    at = {x.id: x.y for x in layout_tree(d, **WIDE).dots}
    assert at["L4"] > at["L3"] > at["L2"] > at["L1"]


def test_at_most_six_branches_have_their_own_colour_and_the_rest_share_one():
    t = line_tree()
    for i in range(8):
        t.add(f"S{i}", "L3", 1755)
        for j in range(11 + i):
            t.add(f"S{i}k{j}", f"S{i}", 1785)
    d = t.derive()
    found = groups(d)
    big = [g for g in found if g.key not in ("line", "small")]
    assert [g.people for g in big] == [19, 18, 17, 16, 15, 14]
    assert len({g.color for g in found}) == 8 and COLORS["line"] != COLORS["small"]
    small = found[-1]
    assert small.key == "small" and len(small.branches) == 4 and small.people == 13 + 12 + 4 + 2 + 1
    assert {x.group for x in layout_tree(d, **WIDE).dots} == {g.key for g in found}
    assert sum(g.people for g in found) == len(layout_tree(d, **WIDE).dots)


def test_probable_links_are_dashed():
    t = line_tree()
    t.add("P", "L3", 1760, conf="prob")
    t.add("P1", "P", 1790)
    t.add("P2", "P1", 1820, conf="prob")
    dashed = {c.child for c in layout_tree(t.derive(), **WIDE).curves if c.dashed}
    assert dashed == {"P", "P2"}


def test_a_branch_above_a_probable_trunk_link_starts_dashed():
    t = line_tree()
    link = next(i for i, x in enumerate(t.links) if x.child == "L3")
    t.links[link] = t.links[link].__class__(id="R0", parent="L4", child="L3", role="father", confidence="prob")
    dashed = {c.child for c in layout_tree(t.derive(), **WIDE).curves if c.dashed}
    assert dashed == {"L3", "A"}


def test_the_lines_are_wider_where_more_people_descend():
    t = line_tree()
    grow(t, "A", 60, 1735)
    widths = {c.child: c.width for c in layout_tree(t.derive(), **WIDE).curves}
    assert widths["L3"] > widths["A"] > widths["B"] >= widths["T"] > 0


def test_a_hidden_year_does_not_move_anybody():
    seen = []
    for year in (1765, 1801, None):
        t = line_tree()
        t.people["A1"] = t.people["A1"].__class__(id="A1", name="A1", surname="Volek", year=year)
        seen.append(drawings(t.derive(hide_year=["A1"])))
    assert seen[0] == seen[1] == seen[2]


def unlinked():
    t = line_tree()
    for n, size in enumerate((40, 30, 22, 20, 19, 18, 17, 9)):
        t.add(f"U{n}", None, 1700 + n)
        grow(t, f"U{n}", size - 1, 1700 + n, seed=n)
    t.add("X", None, 1801)
    return t.derive()


def test_the_six_largest_unlinked_families_are_trees_and_everyone_else_a_cluster():
    d = unlinked()
    trees = layout_families(d)
    assert [len(x.dots) for x in trees] == [40, 30, 22, 20, 19, 18]
    assert len({x.dots[0].group for x in trees}) == 6
    for x in trees:
        inside(x)
        distinct(x)
    clusters = layout_clusters(d, trees)
    assert [len(x.dots) for x in clusters] == [17, 9, 1]
    for x in clusters:
        inside(x)
        for a, b in combinations(x.dots, 2):
            assert math.hypot(a.x - b.x, a.y - b.y) > 2.8
    main = layout_tree(d, **WIDE)
    everyone = [dot.id for x in [main, *trees, *clusters] for dot in x.dots]
    assert sorted(everyone) == sorted(d.members)


def test_a_lineage_without_a_known_line_has_no_main_tree():
    t = Tree(root="W")
    t.add("W", None, 1950, surname="Srnka")
    t.add("U", None, 1700)
    grow(t, "U", 20, 1700)
    d = t.derive()
    assert layout_tree(d, **WIDE) is None
    assert drawings(d)["wide"] is None and len(drawings(d)["trees"]) == 1


def test_rings_stay_off_the_name_at_the_top():
    drawing = layout_tree(line_tree().derive(), **WIDE)
    years = [r.year for r in drawing.rings]
    assert years == [1700, 1750, 1800]
    top = min(x.y for x in drawing.dots if x.group == "line")
    for r in drawing.rings:
        assert not r.label or abs(r.label_y - (top - 13)) > 12
