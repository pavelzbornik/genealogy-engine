"""The canopy: where a couple, many generations of ancestors and rows of descendants stand. Everyone is invented."""
from __future__ import annotations

import os
import random
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.canopy_layout import arrange  # noqa: E402
from engine.core.couple_layout import Box  # noqa: E402
from engine.core.organic_layout import Node  # noqa: E402

AREA = Box(20, 20, 1149, 790)


def ancestors(depth, seed=3, thin=.75, sides=(1.0, 1.0)):
    """Two partners with random gaps from the fourth generation on."""
    rng = random.Random(seed)

    def grow(pos, gen, share):
        node = Node(f"a{pos}", None, gen + 1, "line" if gen == 0 else f"g{pos % 4}", right=pos == 3)
        if gen < depth:
            for parent in (2 * pos, 2 * pos + 1):
                if gen < 3 or rng.random() < thin * share:
                    node.kids.append(grow(parent, gen + 1, share))
        return node

    return Node("marriage", None, 0, "line", [grow(2, 0, sides[0]), grow(3, 0, sides[1])], dotted=False)


def descendants(*counts):
    root = Node("children", None, 0, "line", dotted=False)
    root.kids = [Node(f"d{i}", None, 1, "desc", [Node(f"d{i}.{j}", None, 2, "desc") for j in range(n)])
                 for i, n in enumerate(counts)]
    return root


def crossing(p, q, r, s):
    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return side(p, q, r) * side(p, q, s) < 0 and side(r, s, p) * side(r, s, q) < 0


@pytest.mark.parametrize("depth", range(1, 10))
def test_no_two_branches_cross(depth):
    up = ancestors(depth)
    got = arrange(up, None, depth, AREA, 1.0)
    parent = {k.id: n.id for n in up.walk() for k in n.kids}
    runs = [(c.child, c.sample(14)) for c in got.curves if c.child in parent]
    boxes = [(min(x for x, _ in p), min(y for _, y in p), max(x for x, _ in p), max(y for _, y in p)) for _, p in runs]
    for i, (a, pa) in enumerate(runs):
        for j in range(i):
            b, pb = runs[j]
            (x0, y0, x1, y1), (u0, v0, u1, v1) = boxes[i], boxes[j]
            if {a, parent[a]} & {b, parent[b]} or x1 < u0 or u1 < x0 or y1 < v0 or v1 < y0:
                continue
            assert not any(crossing(p, q, r, s) for p, q in zip(pa, pa[1:]) for r, s in zip(pb, pb[1:])), (a, b)


@pytest.mark.parametrize("depth", (1, 4, 9))
@pytest.mark.parametrize("below", (None, (0, 3, 2, 0)))
def test_everybody_stands_inside_the_area(depth, below):
    got = arrange(ancestors(depth), descendants(*below) if below else None, depth, AREA, 1.0)
    for name, (x, y) in got.spots.items():
        assert AREA.x <= x <= AREA.right and AREA.y <= y <= AREA.bottom, name
    for curve in got.curves:
        assert all(AREA.x <= x <= AREA.right and AREA.y <= y <= AREA.bottom for x, y in curve.sample(12)), curve.child


def test_the_couple_sinks_with_every_generation():
    heights = [arrange(ancestors(d), descendants(1, 2), d, AREA, 1.0).spots["a2"][1] for d in range(3, 10)]
    assert heights == sorted(heights) and len(set(heights)) == len(heights)
    share = [(h - AREA.y) / AREA.h for h in heights]
    assert .5 < share[1] < .58 and .68 < share[-1] < .76


def test_without_descendants_the_couple_stands_lower():
    with_kids = arrange(ancestors(5), descendants(1), 5, AREA, 1.0).spots["a2"][1]
    assert arrange(ancestors(5), None, 5, AREA, 1.0).spots["a2"][1] > with_kids


def test_each_generation_of_descendants_is_on_one_level():
    got = arrange(ancestors(6), descendants(2, 0, 3), 6, AREA, 1.0)
    rows = {}
    for name, (_, y) in got.spots.items():
        if name.startswith("d"):
            rows.setdefault(name.count("."), set()).add(round(y, 6))
    assert all(len(ys) == 1 for ys in rows.values()) and max(rows[0]) < min(rows[1])
    order = [got.spots[f"d{i}"][0] for i in range(3)]
    assert order == sorted(order)


def test_partners_stand_level_and_the_father_comes_first():
    got = arrange(ancestors(4, thin=1), None, 4, AREA, 1.0)
    assert got.spots["a2"][1] == got.spots["a3"][1] and got.spots["a2"][0] < got.spots["a3"][0]
    left, right = [got.spots[f"a{p}"][0] for p in range(32, 48)], [got.spots[f"a{p}"][0] for p in range(48, 64)]
    middle = AREA.x + AREA.w / 2
    assert left[0] == max(left) < middle < right[0] == min(right)        # the fathers' lines run next to the middle


def test_a_small_side_keeps_its_room():
    got = arrange(ancestors(8, sides=(1.25, .25)), None, 8, AREA, 1.0)
    low, high = got.edges["a3"]
    assert (high - low) / got.length > .2


def test_every_end_has_at_least_its_share_of_the_edge():
    up = ancestors(9)
    got = arrange(up, None, 9, AREA, 1.0)
    room = [got.edges[n.id][1] - got.edges[n.id][0] for n in up.walk() if not n.kids and n.gen == 10]
    assert min(room) > .8 * got.room and max(room) < 2 * got.room


@pytest.mark.parametrize("depth", (3, 6, 9))
def test_a_wide_family_below_stays_clear_of_the_ancestors(depth):
    up, down = ancestors(depth, thin=1), descendants(0, 8, 0, 9, 6, 0)
    got = arrange(up, down, depth, AREA, 1.0)
    above = {n.id for n in up.walk()}
    first = min(got.spots[n.id][1] for n in down.kids)
    assert all(got.spots[n][1] < first - 5 for n in above if n in got.spots)
    one = [c.sample(14) for c in got.curves if c.child in above and max(y for _, y in c.points) > got.cy]
    two = [c.sample(14) for c in got.curves if c.child not in above]
    for pa in one:
        for pb in two:
            assert not any(crossing(p, q, r, s) for p, q in zip(pa, pa[1:]) for r, s in zip(pb, pb[1:]))
