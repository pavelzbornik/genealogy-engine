"""The searches for a free place on a chart give the same answer as their plain versions, which are kept here.

The plain versions look at everything. The engine's skip what cannot win. Order, ties and edges have to stay the same,
because one name that moves changes the sheet. All people and places are invented."""
from __future__ import annotations

import math
import os
import random
import sys

import pytest

for path in (os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
import organic_fixture  # noqa: E402
from engine.core import branch_chart, branch_names, organic_chart  # noqa: E402
from engine.core.branch_names import Free, _Counts  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit  # noqa: E402
from engine.core.couple_layout import Box  # noqa: E402


# The plain versions ----------------------------------------------------------------------------------------------

def plain_distance(x, y, w, h, dots):
    return min(math.hypot(max(x - a, 0, a - x - w), max(y - b, 0, b - y - h)) for a, b in dots)


def plain_nearest_spot(free, w, h, own, others):
    mx, my = (sum(p[k] for p in own) / len(own) for k in (0, 1))
    spots = sorted((plain_distance(a, b, w, h, own) + .08 * math.hypot(a + w / 2 - mx, b + h / 2 - my), a, b)
                   for a, b in free.spots(w, h))
    if not spots:
        return None
    _, a, b = next((s for s in spots if not others or plain_distance(s[1], s[2], w, h, own)
                    <= plain_distance(s[1], s[2], w, h, others)), spots[0])
    return a, b


def plain_add(self, boxes, by):
    cells = set()
    for box in boxes:
        i0, j0, i1, j1 = self._cells(*box)
        cells.update((j, i) for j in range(max(0, j0), min(self.ny - 1, j1) + 1)
                     for i in range(max(0, i0), min(self.nx - 1, i1) + 1))
    for j, i in cells:
        self.taken[j][i] += by


def plain_is_free(self, x0, y0, x1, y1):
    i0, j0, i1, j1 = self._cells(x0, y0, x1, y1)
    if i0 < 0 or j0 < 0 or i1 >= self.nx or j1 >= self.ny:
        return False
    return not any(any(self.taken[j][i0:i1 + 1]) for j in range(j0, j1 + 1))


# The place of a heading ------------------------------------------------------------------------------------------

def area(rng, taken=12):
    free = Free(Box(3.5, -2.0, 60, 40), 2.0)
    for _ in range(taken):
        x, y = rng.uniform(-5, 65), rng.uniform(-8, 40)
        free.take(x, y, x + rng.uniform(0, 18), y + rng.uniform(0, 9))
    return free


@pytest.mark.parametrize("seed", range(60))
def test_a_heading_stands_where_the_plain_search_puts_it(seed):
    rng = random.Random(seed)
    free = area(rng)
    # Half of them on the grid of the free cells, where many places are equally good.
    def dots(n):
        at = (lambda lo, hi: rng.randrange(lo, hi, 2)) if seed % 2 else rng.uniform
        return [(at(0, 64), at(-4, 40)) for _ in range(n)]
    own, others, w, h = dots(rng.randint(1, 9)), dots(rng.randint(0, 9)), rng.uniform(1, 20), rng.uniform(1, 9)
    assert branch_chart.nearest_spot(free, w, h, own, others) == plain_nearest_spot(free, w, h, own, others)


def test_equally_good_places_go_to_the_left_then_to_the_top():
    free, own = Free(Box(0, 0, 40, 40), 2.0), [(20, 20)]
    free.take(12, 12, 27.9, 27.9)
    found = branch_chart.nearest_spot(free, 4, 4, own, [])
    assert found == plain_nearest_spot(free, 4, 4, own, []) == (8.0, 18.0)


def test_a_heading_nearer_to_another_branch_everywhere_takes_the_first_place():
    free, own, others = Free(Box(0, 0, 40, 40), 2.0), [(-50, 20)], [(1, 1), (20, 20), (39, 39), (1, 39), (39, 1), (1, 20)]
    found = branch_chart.nearest_spot(free, 4, 4, own, others)
    assert found is not None and found == plain_nearest_spot(free, 4, 4, own, others)


def test_a_full_sheet_has_no_place_for_a_heading():
    free = Free(Box(0, 0, 40, 40), 2.0)
    assert branch_chart.nearest_spot(free, 50, 4, [(1, 1)], []) is None
    free.take(-1, -1, 41, 41)
    assert branch_chart.nearest_spot(free, 4, 4, [(1, 1)], []) is None


def test_most_places_are_ruled_out_without_measuring_to_every_dot(monkeypatch):
    calls, measure = [], branch_chart._distance
    monkeypatch.setattr(branch_chart, "_distance", lambda *a: calls.append(a) or measure(*a))
    free = Free(Box(0, 0, 200, 200), 2.0)
    own = [(20 + n % 7, 20 + n % 5) for n in range(35)]
    assert branch_chart.nearest_spot(free, 10, 6, own, [(190, 190)]) == plain_nearest_spot(free, 10, 6, own, [(190, 190)])
    assert len(calls) < len(free.spots(10, 6)) / 4


# Which cells names take ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(30))
def test_names_take_and_give_back_the_same_cells(seed):
    rng = random.Random(seed)
    got, plain = (_Counts(Box(3.5, -2.0, 60, 40), 1.5) for _ in range(2))
    marked = []
    for step in range(60):
        if marked and rng.random() < .4:
            boxes, by = marked.pop(rng.randrange(len(marked))), -1
        else:                                       # a name, partly or wholly off the sheet at times, and its hairline
            x, y = rng.uniform(-15, 70), rng.uniform(-12, 45)
            boxes, by = [(x, y, x + rng.uniform(0, 20), y + rng.uniform(0, 6))], 1
            boxes += [(x - n * .4, y + n * .3) * 2 for n in range(rng.choice((0, 0, 12)))]
            boxes += [(x + n * .4, y + n * .3) * 2 for n in range(rng.choice((0, 9)))]      # through its own box
            marked.append(boxes)
        got.add(boxes, by)
        plain_add(plain, boxes, by)
        assert got.taken == plain.taken
        for _ in range(12):
            x, y = rng.uniform(0, 64), rng.uniform(-6, 40)
            box = (x, y, x + rng.choice((0, 3, 14)), y + rng.choice((0, 4)))
            assert got.is_free(*box) == plain_is_free(plain, *box)


@pytest.mark.parametrize("held,by", [(255, 1), (0, -1)])
def test_a_count_that_leaves_its_byte_is_an_error(held, by):
    for add in (_Counts.add, plain_add):
        counts = _Counts(Box(0, 0, 6, 6), 1.0)
        counts.taken[2][3] = held
        with pytest.raises(ValueError):
            add(counts, [(2, 2, 4, 2)], by)


@pytest.mark.parametrize("box", [(3.4, 0, 9, 4), (4, -2.1, 9, 4), (4, 0, 63.6, 4), (4, 0, 9, 38.1)])
def test_a_place_over_any_edge_is_not_free(box):
    for kind in (Free, _Counts):
        assert not kind(Box(3.5, -2.0, 60, 40), 1.5).is_free(*box)


# Whole sheets ----------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def family(tmp_path_factory):
    _, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield con, fx.person_id(con, "fr", "A")
    con.close()


def drawn(con, person, kind, shape, layout, **kw):
    try:
        sheet = organic_chart.layout_organic(con, kind, person, shape, layout=layout, **kw)
    except ChartDoesNotFit as refusal:
        return str(refusal)
    return repr((sheet.pages, sheet.placed, sheet.names, sheet.unnamed, sheet.warnings, sheet.generations,
                 sheet.descendant_generations, sheet.years_left_out))


def use_plain_searches(monkeypatch):
    monkeypatch.setattr(organic_chart, "nearest_spot", plain_nearest_spot)
    monkeypatch.setattr(branch_names._Counts, "add", plain_add)
    monkeypatch.setattr(branch_names._Counts, "is_free", plain_is_free)


@pytest.mark.parametrize("kind,shape,layout,more", [
    ("couple", "tree", "page", {}), ("couple", "wings", "page", {"audience": "shared"}),
    ("family-bowtie", "time", "page", {}), ("bowtie", "wings", "poster", {}),
    ("family-bowtie", "tree", "page", {"generations": 5, "descendants": 3})])
def test_a_whole_sheet_is_the_one_the_plain_searches_draw(family, monkeypatch, kind, shape, layout, more):
    got = drawn(*family, kind, shape, layout, **more)
    use_plain_searches(monkeypatch)
    assert got == drawn(*family, kind, shape, layout, **more)


def test_a_depth_that_does_not_fit_is_refused_in_the_same_words(tmp_path, monkeypatch):
    _, con, person = organic_fixture.build_workspace(tmp_path)
    every = organic_chart.tunes
    monkeypatch.setattr(organic_chart, "tunes", lambda *a: every(*a)[:2])      # two arrangements are enough to compare
    got = drawn(con, person, "bowtie", "tree", "page", generations=6)
    use_plain_searches(monkeypatch)
    plain = drawn(con, person, "bowtie", "tree", "page", generations=6)
    con.close()
    assert got == plain and got.startswith("6 ancestor generations do not fit")
