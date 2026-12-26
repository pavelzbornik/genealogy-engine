"""The tones inside a family line: the surname's branch is dark, the others are soft and can be told apart."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import canopy_fixture  # noqa: E402
from engine.core.branch_tones import _lch, shifted, tones  # noqa: E402
from engine.core.canopy_chart import layout_canopy  # noqa: E402
from engine.core.couple_render import _mix  # noqa: E402
from engine.core.organic_chart import _COLORS, layout_organic  # noqa: E402

PAPER = "#FBF9F5"
ALL = tones((f"a{n}" for n in range(1, 256)), _COLORS)


def distance(a, b):
    """How far apart two colours look, in OKLab."""
    import math

    (l1, c1, h1), (l2, c2, h2) = _lch(a), _lch(b)
    return math.dist((l1, c1 * math.cos(h1), c1 * math.sin(h1)), (l2, c2 * math.cos(h2), c2 * math.sin(h2)))


def contrast(a, b):
    def light(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in parts]
        return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + .05) / (low + .05)


def printed(n):
    tone = ALL[f"a{n}"]
    return _mix(tone.color, PAPER, tone.share)


def test_a_colour_that_is_not_moved_stays():
    for color in _COLORS.values():
        assert shifted(color, 0, 1, 0).upper() == color.upper()


def test_the_surname_goes_from_father_to_father():
    assert {n for n in range(1, 256) if f"a{n}" in ALL and ALL[f"a{n}"].surname} == \
        {head << steps for head in (4, 5, 6, 7) for steps in range(6)}
    assert not {"a1", "a2", "a3"} & set(ALL)


@pytest.mark.parametrize("head", (4, 5, 6, 7))
def test_the_branches_of_a_family_can_be_told_apart(head):
    dark = printed(head)
    soft = [printed(n) for n in (head * 8 + 1, head * 4 + 1, head * 4 + 2, head * 4 + 3)]
    assert len({dark, *soft}) == 5
    assert all(_lch(dark)[0] < _lch(s)[0] - .12 for s in soft)
    assert all(distance(a, b) > .025 for i, a in enumerate(soft) for b in soft[:i])
    # Everybody further out keeps the tone of the great-grandparent's branch.
    assert {printed(n) for n in range(head * 32 + 8, head * 32 + 16)} == {soft[1]}


def test_no_tone_comes_close_to_another_familys():
    for a in range(16, 32):
        for b in range(16, a // 4 * 4):
            assert distance(printed(a), printed(b)) > .025, (a, b)


def test_names_in_every_tone_are_legible():
    for tone in ALL.values():
        assert contrast(_mix(tone.color, "#000000", .55), PAPER) >= 4.5


@pytest.mark.parametrize("variant", ("canopy", "wings", "time", "tree"))
def test_every_style_has_the_tones(tmp_path, variant):
    _, con, person = canopy_fixture.build_workspace(tmp_path)
    if variant == "canopy":
        sheet = layout_canopy(con, person, layout="a0", generations=5, name_living=True)
    else:
        sheet = layout_organic(con, "couple", person, variant, layout="a0", name_living=True)
    con.close()
    page = sheet.pages[0]
    assert {printed(n) for n in range(4, 32)} <= {line.color for line in page.lines}
    assert {ALL[f"a{n}"].color for n in range(4, 32)} <= {color for *_, color in page.dots}
    text = " ".join(t.text for t in page.texts)
    assert "nom de famille" in text
