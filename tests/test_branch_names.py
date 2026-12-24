"""Names beside the dots of a branch tree. All people are invented."""
from __future__ import annotations

import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.core import branch_names as bn  # noqa: E402
from engine.core.branches import Person  # noqa: E402
from engine.core.couple_layout import Box  # noqa: E402

LINE = 10.0


def person(pid="a", **kw):
    given = dict(name="Anna Marie Volek", surname="Volek", given="Anna Marie", year=1801, death=1850, place="Lhota")
    given.update(kw)
    return Person(pid, **given)


def wide(text, size, bold):
    return len(text) * size * .5


def put(dots, ranks, texts=None, base=10.0, key=10.0, taken=(), **kw):
    free = bn.Free(Box(0, 0, 600, 400), 1.0)
    for _, x, y, r, _ in dots:
        free.take(x - r, y - r, x + r, y + r)
    for box in taken:
        free.take(*box)
    wanted = [bn.Ask(d[0], d[1], d[2], d[3], d[4], rank, (texts or {}).get(d[0], [(d[0],)]))
              for d, rank in zip(dots, ranks)]
    return bn.place(wanted, free, dots, wide, lambda size: size, base, key, **kw)


def apart(a, b):
    return a.right <= b.x or b.right <= a.x or a.bottom <= b.y or b.bottom <= a.y


@pytest.mark.parametrize("detail,most,least", [
    (1, ("Anna 1801",), ("Anna 1801",)),
    (2, ("Anna 1801–1850",), ("Anna 1801",)),
    (3, ("Anna Marie", "1801–1850, Lhota"), ("Anna 1801",)),
])
def test_a_name_says_more_with_more_detail(detail, most, least):
    found = bn.texts(person(), (), detail)
    assert (found[0], found[-1]) == (most, least)


def test_the_list_has_no_heading_without_people():
    from engine.core.branch_layout import layout_families
    from test_branches import Tree

    t = Tree()
    t.add("L1", None, 1900)
    t.add("F", None, 1700)
    for n in range(16):
        t.add(f"F{n}", "F", 1730 + n)
    tree = t.derive()
    assert [b.kind for b in tree.branches] == ["unlinked"]
    drawings = layout_families(tree)
    assert [s.key for s in bn.who_is_who(tree, drawings, {})] == ["line", tree.branches[0].slug]
    assert bn.who_is_who(tree, drawings, {}, frozenset(tree.members)) == []


def test_a_hidden_year_stays_out_at_every_detail():
    for detail in (1, 2, 3):
        assert "1801" not in str(bn.texts(person(), {"a"}, detail))
        assert "Lhota" not in str(bn.texts(person(), {"a"}, detail))
        assert "1801" not in str(bn.texts(person(hidden_events=frozenset({"birth"})), (), detail))
        assert "1850" not in str(bn.texts(person(hidden_events=frozenset({"death"})), (), detail))
        assert not any(c.isdigit() for c in str(bn.texts(person(restricted=True), (), detail)))


def test_records_without_a_given_name_still_say_something():
    assert bn.given_names(person(given="", name="Jan Volek")) == "Jan"
    assert bn.given_names(person(given="", name="Volek")) == "Volek"
    assert bn.first_name(person(given="(daughter) unnamed")) == "(daughter) unnamed"


def test_names_cover_neither_a_dot_nor_each_other_and_stand_at_their_own_dot():
    pick = random.Random(4)
    dots = [(f"p{n}", pick.uniform(60, 540), pick.uniform(30, 370), 2.0, "g") for n in range(150)]
    names = put(dots, [1 if n < 30 else 3 for n in range(150)])
    assert len(names) > 60
    for n, a in enumerate(names):
        assert all(apart(a.box, b.box) for b in names[n + 1:])
        gaps = {d[0]: math.hypot(max(a.box.x - d[1], 0, d[1] - a.box.right), max(a.box.y - d[2], 0, d[2] - a.box.bottom))
                for d in dots}
        assert min(gaps.values()) >= 2.0 - 1.0          # the grid is one unit
        assert a.leader or gaps[a.ask.id] == min(gaps.values())


def test_a_name_away_from_its_dot_gets_a_hairline_that_misses_other_dots():
    dots = [("a", 300, 200, 2, "g"), ("b", 330, 200, 2, "g")]
    around = [(270, 185, 296, 215), (304, 185, 326, 215), (285, 170, 315, 195), (285, 205, 315, 215)]
    (name, *_), = [[n for n in put(dots, [1, 3], taken=around) if n.ask.id == "a"]]
    assert name.leader and name.distance > .35 * LINE


def test_the_direct_line_gets_the_large_type_and_leaves_get_the_small_one():
    dots = [("line", 300, 200, 2, "g"), ("leaf", 300, 300, 2, "g")]
    sizes = {n.ask.id: n.size for n in put(dots, [0, 3], key=16.0)}
    assert sizes == {"line": 16.0, "leaf": 10.0}


def test_a_longer_text_is_used_only_where_it_fits():
    dots = [("a", 300, 200, 2, "g")]
    long = {"a": [("a much longer text for this person",), ("a",)]}
    assert put(dots, [3], long)[0].lines[0][0] == "a much longer text for this person"
    tight = [(0, 0, 600, 190), (0, 212, 600, 400), (330, 190, 600, 212), (0, 190, 270, 212)]
    assert put(dots, [3], long, taken=tight)[0].lines[0][0] == "a"


def test_a_retry_names_a_dot_whose_short_text_is_too_wide():
    """The one-line text comes first and is wider than the free column; the two-line text fits it."""
    dots, texts = [("a", 100, 100, 3, "g")], {"a": [("x" * 10, "y" * 10), ("x" * 20,)]}
    column = ((0, 0, 60, 400), (140, 0, 600, 400))
    assert put(dots, [3], texts, taken=column) == []
    (name,) = put(dots, [3], texts, taken=column, retry=True)
    assert [line[0] for line in name.lines] == ["x" * 10, "y" * 10]
    assert 60 < name.box.x and name.box.right < 140


def test_a_longer_reach_names_a_dot_in_a_crowd():
    dots, around = [("a", 300, 200, 3, "g")], [(250, 150, 350, 196), (250, 204, 350, 250), (250, 190, 296, 210), (304, 190, 350, 210)]
    assert put(dots, [3], taken=around) == []
    (name,) = put(dots, [3], taken=around, reach=8.0)
    assert name.leader is not None
