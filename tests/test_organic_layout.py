"""Where people stand on the organic charts. All people are invented."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.core.couple_layout import Box  # noqa: E402
from engine.core.organic_layout import SHAPES, Node, Tune, arrange, estimate, tunes  # noqa: E402

AREA = Box(16, 60, 668, 408)


def ancestors(depth, year=1900.0, gap=30, couple=False, missing=()):
    """A tree without gaps; `missing` holds positions whose own year is unknown."""
    def make(pos):
        gen = pos.bit_length() - 1
        kids = [make(2 * pos), make(2 * pos + 1)] if gen < depth else []
        born = None if pos in missing or (couple and pos == 1) else year - gap * gen - pos % 3
        return Node(f"a{pos}", born, gen, "line" if pos < 4 else f"g{pos >> (gen - 2) & 3}", kids,
                    dotted=not (couple and pos == 1), right=pos == 3)
    return make(1)


def descendants(widths, year=1900.0):
    def make(name, gen):
        n = widths[gen] if gen < len(widths) else 0
        return Node(name, year + 26 * gen + len(name) % 4 if gen else year, gen, "desc" if gen else "line",
                    [make(f"{name}.{i}", gen + 1) for i in range(n)])
    return make("d", 0)


def crossings(curves):
    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def hit(p, q, r, s):
        return turn(p, q, r) * turn(p, q, s) < 0 and turn(r, s, p) * turn(r, s, q) < 0

    lines = [(c, c.sample(12)) for c in curves]
    found = []
    for i, (a, pa) in enumerate(lines):
        for b, pb in lines[:i]:
            skip = 2 if a.points[0] == b.points[0] else 0       # brothers and sisters leave the same dot
            if any(hit(p, q, r, s) for p, q in zip(pa[skip:], pa[skip + 1:]) for r, s in zip(pb[skip:], pb[skip + 1:])):
                found.append((a.child, b.child))
    return found


CASES = [(shape, couple, down) for shape in SHAPES for couple in (False, True) for down in (None, (5,), (4, 3, 3))]


@pytest.mark.parametrize("shape,couple,down", CASES)
def test_branches_do_not_cross_and_stay_in_the_area(shape, couple, down):
    for tune in {(t.fan, t.wing): t for t in tunes(bool(down))}.values():
        up = ancestors(4, couple=couple)
        got = arrange(up, descendants(down) if down else None, shape, AREA, 1.0, tune, gap=30 if couple else None)
        assert crossings(got.curves) == []
        for x, y in list(got.spots.values()) + [p for c in got.curves for p in c.sample(12)]:
            assert AREA.x <= x <= AREA.right and AREA.y <= y <= AREA.bottom, (x, y)
        assert len(set(got.spots.values())) == len(got.spots)


@pytest.mark.parametrize("shape", SHAPES)
def test_a_parent_stands_further_out_even_with_a_wrong_year(shape):
    up = ancestors(4)
    up.kids[0].kids[0].year = 1960.0        # born after the grandchild
    got = arrange(up, None, shape, AREA, 1.0, Tune())
    fan = got.up

    def check(node, inner):
        r = fan.radius(got.spots[node.id])
        assert r > inner
        for kid in node.kids:
            check(kid, r)
    for kid in up.kids:
        check(kid, 0)


def test_only_the_generation_counts_on_wings_and_only_the_year_on_time():
    even, late = ancestors(3), ancestors(3)
    late.kids[0].kids[0].year -= 12
    same = [arrange(t, None, "wings", AREA, 1.0, Tune()).spots for t in (even, late)]
    assert same[0] == same[1]
    moved = [arrange(t, None, "time", AREA, 1.0, Tune()).spots for t in (even, late)]
    assert {k for k in moved[0] if moved[0][k] != moved[1][k]} == {"a4"}


def test_a_missing_year_is_estimated_from_the_neighbours():
    up, down = ancestors(3, missing=(5, 10)), descendants((2, 1))
    down.kids[0].year = None
    estimate(up, down)
    mother = up.kids[0].kids[1]
    assert mother.year == up.kids[0].year - 30 and mother.kids[0].year == mother.year - 30
    assert down.kids[0].year == down.year + 28


def test_a_couple_without_any_year_still_has_places():
    up = Node("m", None, 0, "line", [Node("a", None, 1, "line"), Node("b", None, 1, "line", right=True)], dotted=False)
    got = arrange(up, None, "time", AREA, 1.0, Tune(), gap=30)
    (xa, ya), (xb, yb) = got.spots["a"], got.spots["b"]
    assert ya == yb and xb - xa == pytest.approx(60)


@pytest.mark.parametrize("shape,arcs", [("wings", False), ("time", True), ("tree", True)])
def test_arcs_stand_for_fifty_years(shape, arcs):
    got = arrange(ancestors(5), None, shape, AREA, 1.0, Tune())
    assert bool(got.arcs) is arcs
    assert all(a.year % 50 == 0 for a in got.arcs)


def test_a_branch_is_wider_the_more_lines_it_carries():
    got = arrange(ancestors(5), None, "time", AREA, 1.0, Tune())
    width = {c.child: c.width for c in got.curves}
    assert width["a4"] > width["a8"] > width["a16"] >= width["a32"]
