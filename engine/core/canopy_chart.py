"""The canopy: a couple, up to nine generations of ancestors above them and rows of descendants below.

`canopy_layout` places people. Selection, privacy and numbers come from `organic_chart`. Names run along the branches,
so the sheet holds more people than the other organic variants. Everyone who may be named has a name: years give way
first, then the size of the type, and at last the chart draws a generation less.

An ancestor couple that the sheet reaches on several lines gets the same small number at every place, and a list in the
corner names it. When both partners descend from such a couple, a panel shows how. Nothing points beyond the sheet.
"""
from __future__ import annotations

import html
import math
import os
import re
import sqlite3
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

from .book_themes import get_theme
from .branch_tones import tones
from .canopy_layout import arrange
from .chart_plate import PLATE_FORMATS
from .chart_text import PT_MM, family_for, line_height_mm, width_mm, wrap
from .couple_chart import Card, ChartDoesNotFit
from .couple_layout import PAPER, Box, Line, Page, Sheet, Text, _fonts
from .couple_render import _mix, _page_html, chart_html, write_chart
from .descendant_layout import PlateChart
from .descendants import DCard
from .organic_chart import _COLORS, _UNKNOWN, _WITHHELD, _depths, _Family, _Selection, report_organic
from .organic_layout import Node
from .publication_privacy import is_withheld
from .year_text import add_legend, explains_signs, short_years

MOST, USUAL = 9, 7              # ancestor generations: at most, and at most without being asked
_FLOOR = 8.5                    # names stand close together and are read from near, so no paper needs more
_TINT = .62
_LINKS = 3                      # shared couples the panel explains
_INK = "#1B1815"

STRINGS: Dict[str, Dict[str, str]] = {
    "en": {
        "over_1": "Their ancestors, {n} generation", "over_5": "Their ancestors over {n} generations",
        "repeated": "Repeated ancestors", "same": "same number, same ancestors", "pair": "{a} and {b}",
        "at": "generation {where}", "a": "on the left", "b": "on the right", "and": " and ", "link": "How {a} and {b} are related",
        "link_noname": "Ancestors in common", "more": "and {n} more",
        "open": "Open dot: not known.", "numbers": "A circled number marks ancestors reached on several lines.",
        "generations": "Generations", "people": "{n} people", "names": "names from {pt} pt",
        "repeats": "repeated ancestors: {n}", "panel": "Show how they are related", "in": "Zoom in", "out": "Zoom out",
    },
    "cs": {
        "over_1": "Jejich předkové, {n} generace", "over_5": "Jejich předkové, počet generací: {n}",
        "repeated": "Opakovaní předkové", "same": "stejné číslo, stejní předkové", "pair": "{a} a {b}",
        "at": "generace {where}", "a": "vlevo", "b": "vpravo", "and": " a ", "link": "Společní předkové: {a} a {b}",
        "link_noname": "Společní předkové", "more": "a další: {n}",
        "open": "Prázdná tečka: osoba není známa.",
        "numbers": "Číslo v kroužku označuje předky, ke kterým vede více linií.",
        "generations": "Generace", "people": "počet osob: {n}", "names": "jména od {pt} b.",
        "repeats": "opakovaní předkové: {n}", "panel": "Ukázat příbuznost", "in": "Přiblížit", "out": "Oddálit",
    },
    "fr": {
        "over_1": "Leurs ancêtres connus sur {n} génération", "over_5": "Leurs ancêtres connus sur {n} générations",
        "repeated": "Implexes", "same": "même numéro, mêmes ancêtres", "pair": "{a} et {b}",
        "at": "génération {where}", "a": "à gauche", "b": "à droite", "and": " et ", "link": "Le lien entre {a} et {b}",
        "link_noname": "Ancêtres communs", "more": "et {n} autres",
        "open": "Point vide\u00a0: personne inconnue.",
        "numbers": "Un numéro entouré marque des ancêtres atteints par plusieurs lignes.",
        "generations": "Générations", "people": "{n} personnes", "names": "noms à partir de {pt} pt",
        "repeats": "implexes\u00a0: {n}", "panel": "Montrer le lien", "in": "Agrandir", "out": "Réduire",
    },
}


def strings(locale: str) -> Dict[str, str]:
    return STRINGS.get((locale or "en").lower().split("-")[0], STRINGS["en"])


class _People(_Selection):
    """The people of the organic couple chart. The sheet explains its circled numbers itself."""

    def repeat_notes(self, kinds: Set[str], build: Any) -> List[str]:
        return [strings(self.locale)["open"]] if "unknown" in kinds else []


# Ancestors reached on several lines ------------------------------------------------------------------------------


@dataclass
class Repeated:
    """One ancestor or couple with more than one place on the sheet."""
    number: int
    people: List[str]                       # the father first
    names: List[str]
    places: List[Tuple[str, int, int]]      # side, generation and chart position of each place, the nearest first


def with_names(cards: Sequence[Card]) -> List[Card]:
    """The cards by position. A repeat of a partner takes the name from the partner's card."""
    first = {c.number: c for c in cards if c.kind == "partner" and c.number is not None}
    return [replace(c, name=first[c.repeat_of].name) if c.kind == "repeat" and c.repeat_of in first else c
            for c in cards if c.pos]


def persons(cards: Sequence[Card]) -> Dict[int, str]:
    """Who stands at each chart position. A repeat card only has the number of the person's first place."""
    by_number = {c.number: c.person_id for c in cards if c.kind != "repeat" and c.number is not None and c.person_id}
    found = ((c.pos, by_number.get(c.repeat_of) if c.kind == "repeat" else c.person_id) for c in cards)
    return {pos: pid for pos, pid in found if pid}


def repeated_ancestors(cards: Sequence[Card], hidden: Callable[[Optional[str]], bool]) -> List[Repeated]:
    """The ancestors among `cards` with several places, parents of the same child together, the nearest first."""
    who, by_person = persons(cards), {}         # type: Dict[int, str], Dict[str, List[Card]]
    for c in cards:
        if c.kind in ("person", "repeat") and c.pos in who and not hidden(who[c.pos]):
            by_person.setdefault(who[c.pos], []).append(c)
    several = {p: found for p, found in by_person.items() if len(found) > 1}
    # Two parents share an entry only when they stand together everywhere: one of them may have married again.
    children = {p: frozenset(c.pos // 2 for c in found) for p, found in several.items()}
    at = {c.pos: p for p, found in several.items() for c in found}
    group = {p: {p} for p in several}
    for pos, p in at.items():
        mate = at.get(pos ^ 1)
        if mate and children[mate] == children[p]:
            group[p].add(mate)
    out, done = [], set()
    for p in sorted(several, key=lambda q: min((c.gen, c.pos) for c in several[q])):
        if p in done:
            continue
        people = sorted(group[p], key=lambda q: (min(c.pos % 2 for c in several[q]), q))
        done |= group[p]
        places = {(c.side, c.gen, c.pos // 2): (c.side, c.gen, c.pos) for q in people for c in several[q]}
        out.append(Repeated(len(out) + 1, people, [several[q][0].name for q in people],
                            sorted(places.values(), key=lambda x: (x[1], x[2]))))
    return out


def shared_by_both(repeated: Sequence[Repeated]) -> List[Repeated]:
    """Those with a place on both sides. A couple that a partner reaches only through another of them comes last,
    because it says little new about how the partners are related."""
    both = [r for r in repeated if {side for side, _, _ in r.places} == {"a", "b"}]

    def through_another(r: Repeated) -> bool:
        others = {at for o in both if o is not r for _, _, pos in o.places
                  for at in ((pos, pos ^ 1) if len(o.people) == 2 else (pos,))}
        for side in ("a", "b"):
            lines = []
            for at in (pos // 2 for s, _, pos in r.places if s == side):
                line = set()
                while at > 1:
                    line.add(at)
                    at //= 2
                lines.append(bool(line & others))
            if all(lines):
                return True
        return False

    return sorted(both, key=through_another)


# Room ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Block:
    """A text's box: the middle, half the width and height, and the direction it runs in."""
    x: float
    y: float
    w: float
    h: float
    cos: float = 1.0
    sin: float = 0.0

    def corners(self) -> List[Tuple[float, float]]:
        return [(self.x + a * self.w * self.cos - b * self.h * self.sin, self.y + a * self.w * self.sin
                 + b * self.h * self.cos) for a, b in ((1, 1), (1, -1), (-1, -1), (-1, 1))]

    def bounds(self) -> Tuple[float, float, float, float]:
        w = abs(self.w * self.cos) + abs(self.h * self.sin)
        h = abs(self.w * self.sin) + abs(self.h * self.cos)
        return self.x - w, self.y - h, self.x + w, self.y + h

    def near(self, x: float, y: float, r: float) -> bool:
        dx, dy = x - self.x, y - self.y
        a = max(0.0, abs(dx * self.cos + dy * self.sin) - self.w)
        b = max(0.0, abs(dy * self.cos - dx * self.sin) - self.h)
        return a * a + b * b < r * r

    def meets(self, other: "Block") -> bool:
        ax0, ay0, ax1, ay1 = self.bounds()
        bx0, by0, bx1, by1 = other.bounds()
        if ax1 < bx0 - 1e-12 or bx1 < ax0 - 1e-12 or ay1 < by0 - 1e-12 or by1 < ay0 - 1e-12:
            return False
        for one, two in ((self, other), (other, self)):
            ox, oy, ow, oh, oc, os_ = one.x, one.y, one.w, one.h, one.cos, one.sin
            min_p = math.inf
            max_p = -math.inf
            min_q = math.inf
            max_q = -math.inf
            for x, y in two.corners():
                dx, dy = x - ox, y - oy
                p = dx * oc + dy * os_
                q = dy * oc - dx * os_
                if p < min_p:
                    min_p = p
                if p > max_p:
                    max_p = p
                if q < min_q:
                    min_q = q
                if q > max_q:
                    max_q = q
            if min_p >= ow or max_p <= -ow or min_q >= oh or max_q <= -oh:
                return False
        return True


class Room:
    """What is taken on the sheet, in cells for a quick search."""

    def __init__(self, area: Box, cell: float):
        self.area, self.cell = area, cell
        self._line_cell = max(2.0, cell / 3.0)
        self.blocks: Dict[Tuple[int, int], List[Tuple[Block, float, float, float, float]]] = {}
        self.dots: Dict[Tuple[int, int], List[Tuple[float, float, float]]] = {}
        self.lines: Dict[Tuple[int, int], List[Tuple[float, float, float]]] = {}

    def clone_for_ancestors(self) -> "Room":
        """Share immutable dots and branch samples; copy only placed text blocks."""
        copy = Room.__new__(Room)
        copy.area, copy.cell, copy._line_cell = self.area, self.cell, self._line_cell
        copy.dots, copy.lines = self.dots, self.lines
        copy.blocks = {k: list(v) for k, v in self.blocks.items()}
        return copy

    def _cells(self, x0: float, y0: float, x1: float, y1: float) -> Iterator[Tuple[int, int]]:
        c = self.cell
        for i in range(int(x0 // c), int(x1 // c) + 1):
            for j in range(int(y0 // c), int(y1 // c) + 1):
                yield i, j

    def take(self, block: Block) -> None:
        c, blocks = self.cell, self.blocks
        x0, y0, x1, y1 = block.bounds()
        entry = (block, x0, y0, x1, y1)
        for i in range(int(x0 // c), int(x1 // c) + 1):
            for j in range(int(y0 // c), int(y1 // c) + 1):
                key = (i, j)
                bucket = blocks.get(key)
                if bucket is None:
                    blocks[key] = [entry]
                else:
                    bucket.append(entry)

    def take_point(self, x: float, y: float, r: float, dot: bool) -> None:
        c = self.cell if dot else self._line_cell
        target = self.dots if dot else self.lines
        item = (x, y, r)
        for i in range(int((x - r) // c), int((x + r) // c) + 1):
            for j in range(int((y - r) // c), int((y + r) // c) + 1):
                key = (i, j)
                bucket = target.get(key)
                if bucket is None:
                    target[key] = [item]
                else:
                    bucket.append(item)

    def take_line(self, points: Sequence[Tuple[float, float]], half: float) -> None:
        c, lines, step = self._line_cell, self.lines, max(.4, half)
        hypot, ceil = math.hypot, math.ceil
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            dx, dy = x1 - x0, y1 - y0
            n = max(1, ceil(hypot(dx, dy) / step))
            for k in range(n):
                x, y = x0 + dx * k / n, y0 + dy * k / n
                item = (x, y, half)
                for i in range(int((x - half) // c), int((x + half) // c) + 1):
                    for j in range(int((y - half) // c), int((y + half) // c) + 1):
                        key = (i, j)
                        bucket = lines.get(key)
                        if bucket is None:
                            lines[key] = [item]
                        else:
                            bucket.append(item)

    def free(self, block: Block, branches: bool) -> bool:
        """Whether nothing stands there. With `branches` the text keeps off the branches as well."""
        x0, y0, x1, y1 = block.bounds()
        a, slack = self.area, 1e-6
        if x0 < a.x - slack or y0 < a.y - slack or x1 > a.right + slack or y1 > a.bottom + slack:
            return False
        bx, by, bw, bh, bc, bs = block.x, block.y, block.w, block.h, block.cos, block.sin
        c, dots_map, blocks_map = self.cell, self.dots, self.blocks
        i0, i1 = int(x0 // c), int(x1 // c)
        j0, j1 = int(y0 // c), int(y1 // c)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                key = (i, j)
                bucket = dots_map.get(key)
                if bucket:
                    for px, py, r in bucket:
                        dx, dy = px - bx, py - by
                        aa = dx * bc + dy * bs
                        if aa < 0.0:
                            aa = -aa
                        aa -= bw
                        if aa >= r:
                            continue
                        if aa < 0.0:
                            aa = 0.0
                        bb = dy * bc - dx * bs
                        if bb < 0.0:
                            bb = -bb
                        bb -= bh
                        if bb < 0.0:
                            bb = 0.0
                        if aa * aa + bb * bb < r * r:
                            return False
                bbucket = blocks_map.get(key)
                if bbucket:
                    for b, ox0, oy0, ox1, oy1 in bbucket:
                        if x1 < ox0 - 1e-12 or ox1 < x0 - 1e-12 or y1 < oy0 - 1e-12 or oy1 < y0 - 1e-12:
                            continue
                        if block.meets(b):
                            return False
        if branches:
            lc, lines_map = self._line_cell, self.lines
            for i in range(int(x0 // lc), int(x1 // lc) + 1):
                for j in range(int(y0 // lc), int(y1 // lc) + 1):
                    bucket = lines_map.get((i, j))
                    if bucket:
                        for px, py, r in bucket:
                            dx, dy = px - bx, py - by
                            aa = dx * bc + dy * bs
                            if aa < 0.0:
                                aa = -aa
                            aa -= bw
                            if aa >= r:
                                continue
                            if aa < 0.0:
                                aa = 0.0
                            bb = dy * bc - dx * bs
                            if bb < 0.0:
                                bb = -bb
                            bb -= bh
                            if bb < 0.0:
                                bb = 0.0
                            if aa * aa + bb * bb < r * r:
                                return False
        return True

    def on_a_branch(self, block: Block) -> bool:
        x0, y0, x1, y1 = block.bounds()
        bx, by, bw, bh, bc, bs = block.x, block.y, block.w, block.h, block.cos, block.sin
        lc, lines_map = self._line_cell, self.lines
        for i in range(int(x0 // lc), int(x1 // lc) + 1):
            for j in range(int(y0 // lc), int(y1 // lc) + 1):
                bucket = lines_map.get((i, j))
                if bucket:
                    for px, py, r in bucket:
                        dx, dy = px - bx, py - by
                        aa = dx * bc + dy * bs
                        if aa < 0.0:
                            aa = -aa
                        aa -= bw
                        if aa >= r:
                            continue
                        if aa < 0.0:
                            aa = 0.0
                        bb = dy * bc - dx * bs
                        if bb < 0.0:
                            bb = -bb
                        bb -= bh
                        if bb < 0.0:
                            bb = 0.0
                        if aa * aa + bb * bb < r * r:
                            return True
        return False


# The sheet -------------------------------------------------------------------------------------------------------


class _DoesNotFit(Exception):
    """This depth has no room for somebody's name."""


def paper(layout: str) -> Tuple[float, float, float]:
    """Width, height and the smallest type."""
    if layout in PAPER:
        w, h, floor = PAPER[layout]
    else:
        fmt = PLATE_FORMATS[layout]
        w, h, floor = fmt.width, fmt.height, fmt.min_pt
    return float(w), float(h), min(floor, _FLOOR)


def _split(name: str, surname: str) -> Tuple[str, str]:
    """Given name and surname as they stand in the printed name, or the name broken in the middle."""
    if surname and name.lower().endswith(" " + surname.lower()):
        return name[:-len(surname) - 1], name[-len(surname):]
    parts = name.split(" ")
    half = min(range(1, len(parts)), key=lambda i: max(len(" ".join(parts[:i])), len(" ".join(parts[i:])))) \
        if len(parts) > 1 else 0
    return (" ".join(parts[:half]), " ".join(parts[half:])) if half else (name, "")


@dataclass
class _Row:
    """One line of level text."""
    text: str
    size: float
    color: str = "ink-soft"
    style: str = "regular"
    font: str = "sans"


class _Canvas:
    """One try to draw the couple at a depth. Raises _DoesNotFit."""

    def __init__(self, people: _People, family: _Family, cards: Sequence[Card], up: int, layout: str,
                 theme: Optional[str], shrink: float, link_panel: bool, signs: bool = False,
                 _run_ancestors: bool = True):
        self.signs = signs
        self.people, self.family, self.up, self.shrink = people, family, up, shrink
        self.s = strings(people.locale)
        self.width, self.height, self.floor = paper(layout)
        self.k = min(self.width / 1189, self.height / 841)
        self.fonts = _fonts(theme)
        self.sans, self.serif = family_for(self.fonts["sans"]), family_for(self.fonts["serif"])
        self.paper = get_theme(theme).css_vars.get("--paper", "#FBF9F5")
        self.tones = tones((n.id for n in family.up.walk()), _COLORS)
        self.cards = {c.pos: c for c in with_names([people.couple.partner_a, people.couple.partner_b, *cards])}
        self.repeated = repeated_ancestors(cards, self.hidden)
        self.who = persons(list(self.cards.values()))
        self.numbered = {p: r.number for r in self.repeated for p in r.people}
        margin = max(20 * self.k, 7.0)
        self.safe = Box(margin, margin, self.width - 2 * margin, self.height - 2 * margin)
        self.texts: List[Text] = []
        self.dots: List[Tuple[float, float, float, str]] = []
        self.lines: List[Line] = []
        self.halos: List[Line] = []
        self.warnings: List[str] = []
        self.years_left_out = 0
        self.parents_pt = 99.0                              # nobody further out has larger type
        self.least_pt = max(self.floor, 15.5 * self.k ** .6)     # of the ancestors' names
        self.link_panel: Optional[bool] = None
        bottom = self.notes()
        self.note_texts = len(self.texts)
        self.bottom = bottom
        self.area = Box(self.safe.x, self.safe.y, self.safe.w, bottom - self.safe.y)
        self.room = Room(Box(self.safe.x, self.safe.y, self.safe.w, bottom - self.safe.y), max(6.0, 14 * self.k))
        self.corners(link_panel)
        self.draw_branches()
        self.title()
        self.couple()
        if family.down is not None:
            self.descendants(family.down)
        self.parents()
        if _run_ancestors:
            self.ancestors()

    def _with_shrink(self, shrink: float) -> "_Canvas":
        """Clone the pre-ancestors canvas and lay out the ancestor names at `shrink`."""
        clone = _Canvas.__new__(_Canvas)
        clone.__dict__.update(self.__dict__)
        clone.shrink = shrink
        clone.texts = list(self.texts)
        clone.dots = list(self.dots)
        clone.lines = list(self.lines)
        clone.halos = list(self.halos)
        clone.warnings = list(self.warnings)
        clone.room = self.room.clone_for_ancestors()
        clone.ancestors()
        return clone

    def hidden(self, pid: Optional[str]) -> bool:
        return is_withheld(self.people.tree.row(pid) or {})

    # Text --------------------------------------------------------------------------------------------------------

    def measure(self, text: str, size: float, style: str = "regular", font: str = "sans") -> float:
        return width_mm(text, self.serif if font == "serif" else self.sans, size, style)

    def print(self, text: str, block: Block, size: float, color: str, style: str = "regular",
              font: str = "sans", halo: bool = False) -> None:
        h = line_height_mm(size, 1.0)
        angle = math.degrees(math.atan2(block.sin, block.cos))
        self.texts.append(Text(text, block.x - block.w, block.y - h / 2, 2 * block.w, h, font, size, color, style,
                               rotate=angle))
        self.room.take(block)
        if halo:                                # the branch steps back behind the letters
            dx, dy = block.cos * block.w, block.sin * block.w
            self.halos.append(Line([(block.x - dx, block.y - dy), (block.x + dx, block.y + dy)], self.paper,
                                   2 * block.h * .92 / PT_MM))

    def level(self, rows: Sequence[_Row], x: float, y: float, align: float) -> List[Tuple[_Row, Block]]:
        """Blocks of level rows below each other from `y`. `align` 0 starts at `x`, .5 centres on it, 1 ends there."""
        out = []
        for row in rows:
            w, h = self.measure(row.text, row.size, row.style, row.font), line_height_mm(row.size, 1.0)
            out.append((row, Block(x + w * (.5 - align), y + h / 2, w / 2, h / 2)))
            y += h * 1.04
        return out

    def put(self, blocks: Sequence[Tuple[_Row, Block]], halo: bool = False) -> None:
        for row, block in blocks:
            self.print(row.text, block, row.size, row.color, row.style, row.font,
                       halo and self.room.on_a_branch(block))

    def fits(self, blocks: Sequence[Tuple[_Row, Block]], branches: bool) -> bool:
        return all(self.room.free(b, branches) for _, b in blocks)

    def dark(self, group: str, node: str = "") -> str:
        return _mix(self.tones[node].color if node in self.tones else _COLORS[group], "#000000", .5)

    # Frame -------------------------------------------------------------------------------------------------------

    def _footer_texts(self) -> Tuple[List[Text], float]:
        """The footer text objects and where the drawing ends above them."""
        size = max(self.floor, 11 * self.k)
        lines: List[str] = []
        numbers = [self.s["numbers"]] if self.repeated else []
        for note in (self.family.caption, *numbers, *self.family.notes):
            lines += wrap(note, self.sans, size, self.safe.w, max_lines=6) or [note]
        lines = add_legend(lines, lambda text: self.measure(text, size) <= self.safe.w)
        lh = line_height_mm(size)
        y = top = self.safe.bottom - lh * len(lines)
        out = []
        for line in lines:
            out.append(Text(line, self.safe.x, y, self.measure(line, size), lh, "sans", size, "ink-soft"))
            y += lh
        return out, top - lh * .7

    def notes(self) -> float:
        """The notes at the foot; returns where the drawing ends."""
        out, bottom = self._footer_texts()
        self.texts.extend(out)
        return bottom

    def title(self) -> None:
        """The couple's names in the free corner at the top left, as large as the corner allows."""
        title = self.family.header[0]
        over = self.s["over_1" if self.up == 1 else "over_5"].format(n=self.up) if self.up else ""
        for size in [52 * self.k * f for f in (1, .92, .84, .76, .68, .6, .52, .45, .38, .32)]:
            size = max(size, self.floor * 1.4)
            for share in (.30, .22, .16):
                lines = wrap(title, self.serif, size, self.safe.w * share, max_lines=4)
                if lines is None:
                    continue
                rows = [_Row(t, size, _INK, font="serif") for t in lines]
                rows += [_Row(over, max(self.floor, size * .3))] if over else []
                blocks = self.level(rows, self.area.x, self.area.y, 0)
                if self.fits(blocks, True):
                    return self.put(blocks)
        raise _DoesNotFit

    # Corners -----------------------------------------------------------------------------------------------------

    def pair(self, r: Repeated) -> str:
        return self.s["pair"].format(a=r.names[0], b=r.names[1]) if len(r.names) == 2 else self.s["and"].join(r.names)

    def where(self, r: Repeated) -> str:
        out = []
        for side, pid in zip(("a", "b"), self.people.roots):
            gens = sorted({g for s, g, _ in r.places if s == side})
            if gens:
                out.append(f"{self.people.given(pid) or self.s[side]} " + self.s["and"].join(map(str, gens)))
        return self.s["at"].format(where=" \u00b7 ".join(out))

    def list_rows(self, most: int) -> Tuple[float, float, List[Any]]:
        """Width, height and rows of the list of repeated ancestors, with at most `most` of them."""
        size, head = max(self.floor, 9.5 * self.k), max(self.floor * 1.3, 24 * self.k)
        rows: List[Any] = [(None, [_Row(self.s["repeated"], head, _INK, font="serif"),
                                   _Row(self.s["same"], self.floor)])]
        rows += [(r.number, [_Row(self.pair(r), size, "ink"), _Row(self.where(r), self.floor)])
                 for r in self.repeated[:most]]
        if most < len(self.repeated):
            rows.append((None, [_Row(self.s["more"].format(n=len(self.repeated) - most), size)]))
        width = max(self.measure(r.text, r.size, r.style, r.font) for _, found in rows for r in found)
        height = sum(sum(line_height_mm(r.size, 1.0) * 1.04 for r in found) + line_height_mm(self.floor, 1.0) * .35
                     for _, found in rows)
        return width + 2.6 * self.mark(), height, rows

    def mark(self) -> float:
        """Radius of a circled number."""
        return self.floor * PT_MM * (.74 if len(self.repeated) < 10 else .86)

    def links(self) -> List[Tuple[Repeated, List[List[Tuple[str, str]]]]]:
        """The couples both partners descend from, with each partner's nearest line as (name, colour group)."""
        out = []
        for r in shared_by_both(self.repeated):
            lines = []
            for side in ("a", "b"):
                for _, _, pos in (p for p in r.places if p[0] == side):
                    line, at = [], pos // 2
                    while at >= 2:
                        card = self.cards.get(at)
                        if card is None or card.kind not in ("person", "partner"):
                            break
                        line.append((card.name, self.group(at)))
                        at //= 2
                    if at < 2 and line:
                        lines.append(line)
                        break
            if len(lines) == 2:
                out.append((r, lines))
        return out[:_LINKS]

    @staticmethod
    def group(pos: int) -> str:
        while pos > 7:
            pos //= 2
        return "line" if pos < 4 else f"g{pos - 4}"

    def panel_rows(self) -> Optional[Tuple[float, float, Any]]:
        """Width, height and content of the panel that shows how the partners are related."""
        links = self.links()
        if not links:
            return None
        size, name = self.floor, max(self.floor, 10.5 * self.k)
        given = [self.people.given(p) for p in self.people.roots]
        title = self.s["link"].format(a=given[0], b=given[1]) if all(given) else self.s["link_noname"]
        head = max(self.floor * 1.3, 24 * self.k)
        columns, gap = [], 3 * self.mark()
        for r, lines in links:
            wide = [max(self.measure(t, size, "bold") for t, _ in line) + 1.6 * self.mark() for line in lines]
            top = max(self.measure(t, name, "bold", "serif") for t in r.names) + 2.8 * self.mark()
            columns.append((r, lines, wide, max(top, sum(wide) + gap)))
        width = max(sum(c[3] for c in columns) + 1.6 * gap * (len(columns) - 1),
                    self.measure(title, head, font="serif"))
        steps = max(len(line) for _, lines, _, _ in columns for line in lines)
        lh, names = line_height_mm(size, 1.0) * 1.32, max(len(r.names) for r, *_ in columns)
        height = line_height_mm(head, 1.0) * 1.25 + line_height_mm(name, 1.0) * 1.04 * names + lh * (steps + .5)
        return width, height, (title, head, columns, name, size, steps, lh, names, gap)

    def corners(self, link_panel: bool) -> None:
        """Place everybody, with the list and the panel in the bottom corners. The corners decide how wide the
        descendants may be. The panel goes first when there is no room, then the end of the list."""
        area, gap = self.area, 8 * self.k
        panel = self.panel_rows()
        total = len(self.repeated)
        sizes = sorted({total, *(n for n in (24, 16, 12, 9, 6, 4, 3, 2, 1) if n < total)}, reverse=True)
        for most, shown in ((n, p) for n in sizes for p in ((panel, None) if panel and link_panel else (None,))):
            listed = self.list_rows(most) if total else None
            span = area.x + (listed[0] + gap if listed else 0), area.right - (shown[0] + gap if shown else 0)
            self.got = arrange(self.family.up, self.family.down, self.up, area, self.k, span,
                               self.mark() if total else 0.0)
            left = Box(area.x, area.bottom - listed[1], listed[0], listed[1]) if listed else None
            right = Box(area.right - shown[0], area.bottom - shown[1], shown[0], shown[1]) if shown else None
            if self.open(left) and self.open(right) and not (left and right and right.x < left.right):
                break
        else:
            raise _DoesNotFit
        if left and listed:
            self.draw_list(left, listed[2])
        if right and shown:
            self.draw_panel(right, shown[2])
        if panel:
            self.link_panel = shown is not None
            if link_panel and shown is None:
                self.warnings.append("The panel that shows how the partners are related has no room on this sheet.")
        if most < total:
            self.warnings.append(f"The list on the sheet leaves out {total - most} repeated ancestors. The report has "
                                 "them all.")

    def open(self, box: Optional[Box]) -> bool:
        """Whether a corner is free of branches."""
        if box is None:
            return True
        if box.w > self.area.w * .45 or box.y < self.area.y:
            return False
        gap = 3 * self.k
        return not any(box.x - gap < x < box.right + gap and box.y - gap < y < box.bottom + gap
                       for curve in self.got.curves for x, y in curve.sample(16))

    def draw_list(self, box: Box, rows: Sequence[Any]) -> None:
        y, r = box.y, self.mark()
        for number, found in rows:
            blocks = self.level(found, box.x + (2.6 * r if number else 0), y, 0)
            self.put(blocks)
            if number:
                self.circle(box.x + r, blocks[0][1].y, number)
            y += sum(line_height_mm(t.size, 1.0) * 1.04 for t in found) + line_height_mm(self.floor, 1.0) * .35

    def draw_panel(self, box: Box, content: Any) -> None:
        title, head, columns, name, size, steps, lh, names, gap = content
        self.put(self.level([_Row(title, head, _INK, font="serif")], box.x, box.y, 0))
        x, r0 = box.x, self.mark()
        for r, lines, wide, width in columns:
            y = box.y + line_height_mm(head, 1.0) * 1.25
            blocks = self.level([_Row(t, name, "ink", "bold", "serif") for t in r.names], x + 2.8 * r0, y, 0)
            self.put(blocks)
            self.circle(x + r0, blocks[0][1].y, r.number)
            y += line_height_mm(name, 1.0) * 1.04 * names + lh * .5
            left, dot = x + .35 * r0, .28 * r0
            for line, w in zip(lines, wide):
                step = lh * (steps - 1) / max(1, len(line) - 1)
                for i, (text, group) in enumerate(line):
                    cy = y + lh / 2 + i * step
                    if i + 1 < len(line):
                        self.lines.append(Line([(left, cy), (left, cy + step)], self.tint(line[i][1]),
                                               .3 * r0 / PT_MM))
                        self.room.take_line([(left, cy), (left, cy + step)], dot)
                    self.dots.append((left, cy, dot, _COLORS[group]))
                    self.room.take_point(left, cy, dot, True)
                    h = line_height_mm(size, 1.0)
                    self.put(self.level([_Row(text, size, self.dark(group),
                                              "bold" if i + 1 == len(line) else "regular")], left + 1.1 * r0, cy - h / 2, 0))
                left += w + gap
            x += width + 1.6 * gap

    def circle(self, x: float, y: float, number: int) -> None:
        r = self.mark()
        self.dots += [(x, y, r, "ink-soft"), (x, y, r - .13 * self.floor * PT_MM, "paper")]
        h = line_height_mm(self.floor, 1.0)
        w = self.measure(str(number), self.floor)
        self.texts.append(Text(str(number), x - w / 2, y - h / 2, w, h, "sans", self.floor, "ink"))
        self.room.take_point(x, y, r, True)

    # The drawing -------------------------------------------------------------------------------------------------

    def tint(self, group: str, node: str = "") -> str:
        tone = self.tones.get(node)
        return _mix(tone.color, self.paper, tone.share) if tone else _mix(_COLORS[group], self.paper, _TINT)

    def draw_branches(self) -> None:
        k, got = self.k, self.got
        for c in got.curves:
            points, width = c.sample(24), max(c.width, .28)
            dash = (width + 1.6 * k, width * .4 + 1.8 * k) if c.dashed else None
            self.lines.append(Line(points, self.tint(c.group, c.child), width / PT_MM, dash=dash))
            self.room.take_line(points, width / 2)
        a, b = got.spots["a2"], got.spots["a3"]
        self.lines.append(Line([a, b], self.tint("line"), max(5 * k, .8) / PT_MM))
        self.room.take_line([a, b], max(5 * k, .8) / 2)
        self.radius: Dict[str, float] = {}
        nodes = list(self.family.up.walk()) + (list(self.family.down.walk()) if self.family.down else [])
        small = max(.45, min(1.5 * k + .1, got.room * .2))
        for node in nodes:
            if node.id not in got.spots:
                continue
            x, y = got.spots[node.id]
            entry, number = self.family.entries.get(node.id), self.number_at(node)
            up = node.id.startswith("a")
            r = max(small, k * (4.8 if up and node.gen == 1 else 2.6 if up and node.gen < 4 or not up and node.gen == 1
                                else 1.9 if not up else 0))
            if number:
                self.circle(x, y, number)
                self.radius[node.id] = self.mark()
                continue
            self.radius[node.id] = r
            self.room.take_point(x, y, r + .3 * k, True)
            kind = entry.kind if entry is not None else "person"
            self.dots.append((x, y, r + .45 * k, "paper"))
            color = _WITHHELD if kind == "withheld" else _UNKNOWN if kind == "unknown" else \
                self.tones[node.id].color if node.id in self.tones else _COLORS[node.group]
            self.dots.append((x, y, r, color))
            if kind == "unknown":
                self.dots.append((x, y, r * .6, "paper"))

    def number_at(self, node: Node) -> Optional[int]:
        if not node.id.startswith("a"):
            return None
        card = self.cards.get(int(node.id[1:]))
        return self.numbered.get(self.who.get(card.pos, "")) if card is not None and card.kind in ("person", "repeat") \
            else None

    def couple(self) -> None:
        """The partners' names at the same place beside their dots, below if it is free, and the year of the marriage."""
        k, pair = self.k, []
        for center, card in zip(self.family.centers, (self.people.couple.partner_a, self.people.couple.partner_b)):
            row = self.people.tree.row(card.person_id) or {}
            first, last = _split(center.name, "" if center.withheld else str(row.get("surname") or ""))
            pair.append((center, first, last, "" if center.withheld else self.years(card)))

        def rows(which: Any, size: float) -> List[_Row]:
            center, first, last, years = which
            out = [_Row(t, size, "ink", "italic" if center.withheld else "bold", "serif") for t in (first, last) if t]
            return out + ([_Row(years, max(self.floor, size * .6))] if years else [])

        def place(which: Any, size: float, dx: float, dy: float, outward: bool, above: bool) -> List[Tuple[_Row, Block]]:
            x, y = self.got.spots[which[0].node]
            left, found = which[0].node == "a2", rows(which, size)
            height = sum(line_height_mm(t.size, 1.0) * 1.04 for t in found)
            return self.level(found, x + (dx if left else -dx) * k, y - height - dy * k if above else y + dy * k,
                              1.0 if left == outward else 0.0)

        # Inwards from the dot (`dx`), away from it (`dy`), whether the text runs outwards, and on which side of the bar.
        spots = [(2, d, True, False) for d in (7, 9, 12, 16)] + [(-d, 8, True, False) for d in (4, 10, 18)]
        spots += [(2, d, False, True) for d in (7, 10)]
        for branches, share in ((b, f) for f in (1.0, .85, .7, .55, .4) for b in (True, False)):
            size = max(self.floor * 1.1, 20 * k * share)
            for spot in spots:
                both = [place(which, size, *spot) for which in pair]
                if all(self.fits(b, branches) for b in both) and \
                        not any(p.meets(q) for _, p in both[0] for _, q in both[1]):
                    for blocks in both:
                        self.put(blocks, halo=True)
                    break
            else:
                continue
            break
        else:
            raise _DoesNotFit
        union = self.family.union
        if union and union != "\u00d7":
            size = max(self.floor, 11 * self.k)
            blocks = self.level([_Row(union, size)], self.got.cx,
                                self.got.cy - line_height_mm(size, 1.0) - max(4 * self.k, 1.0), .5)
            if self.fits(blocks, True):
                self.put(blocks)

    def descendants(self, down: Node) -> None:
        """Level names: beside the dot for whoever has children, below it for the others. The partners of the others
        give way before any name shrinks."""
        cards: Dict[str, DCard] = {}
        dchart = self.people.select(max(n.gen for n in down.walk()))
        for card in dchart.cards():
            if card.number is not None:
                cards.setdefault(f"d{card.number}", card)
        nodes = [n for n in down.walk() if n is not down]
        for factor, mates in ((f, m) for f in (1.0, .9, .8, .7, .6, .5) for m in (True, False)):
            plan: List[Tuple[Any, List[Tuple[_Row, Block]], bool]] = []
            taken = Room(self.room.area, self.room.cell)
            for node in sorted(nodes, key=lambda n: (n.gen, self.got.spots[n.id][0])):
                entry = self.family.entries[node.id]
                if entry.kind == "withheld" or not entry.texts:
                    continue
                found = self.descendant(node, entry, cards.get(node.id), factor, taken, mates)
                if found is None:
                    break
                for _, b in found[0]:
                    taken.take(b)
                plan.append((entry, *found))
            else:
                for entry, blocks, partner in plan:
                    entry.printed = partner
                    self.put(blocks, halo=True)
                return
        raise _DoesNotFit

    def descendant(self, node: Node, entry: Any, card: Optional[DCard], factor: float,
                   taken: Room, mates_below: bool, signs: bool = False) -> Optional[Tuple[List[Tuple[_Row, Block]], bool]]:
        """The first free place for the name, and whether it says the partner's as well."""
        x, y = self.got.spots[node.id]
        r = self.radius[node.id] + 1.4 * self.k
        first = node.gen == 1
        size = max(self.floor, (15.5 if first else 12.5) * self.k * factor)
        small, color = max(self.floor, size * .82), self.dark("desc")
        if entry.kind == "repeat" or card is None:
            name, years, last = entry.texts[0][0], entry.texts[0][1], ""
            given = name
        else:
            name, years = card.name, self.years(card)
            years = " \u00b7 ".join(t for t in (years, card.number if card.show_number else "") if t)
            given, last = _split(name, card.surname)
        words, years = years, short_years(years) if signs else years
        dates = [_Row(years, small)] if years else []
        found = []
        if node.kids:
            bold = [_Row(name, size, color, "bold")]
            two = [_Row(t, size, color, "bold") for t in (given, last) if t]
            mates = [_Row("\u00d7 " + ", ".join(p.name for p in entry.partners), small)] if entry.partners else []
            for rows in (bold + dates + mates, bold + dates, two + dates + mates, two + dates):
                up = line_height_mm(size, 1.0) * .8
                partner = bool(mates) and rows[-1] is mates[0]
                found += [(self.level(rows, x + r, y - up, 0), partner), (self.level(rows, x - r, y - up, 1), partner)]
            # Between close neighbours the name stands on the branch above the dot.
            limit = self.got.column * sum(1 for n in node.walk() if not n.kids)
            lines = [w for t in (given, last) if t for w in wrap(t, self.sans, size, limit, "bold", 3) or [t]]
            stack = [_Row(t, size, color, "bold") for t in lines] + dates
            height = sum(line_height_mm(row.size, 1.0) * 1.04 for row in stack)
            found.append((self.level(stack, x, y - r - height, .5), False))
        else:
            for limit in (self.got.column * .96, self.got.column * 1.5):
                lines = [w for t in (given, last) if t for w in wrap(t, self.sans, size, limit, "bold", 3) or [t]]
                rows = [_Row(t, size, color, "bold" if first or i == 0 else "regular") for i, t in enumerate(lines)]
                mates = self.mates(entry, small, limit) if mates_below else []
                found.append((self.level(rows + dates + mates, x, y + r + .4 * self.k, .5), bool(mates)))
        for branches in (True, False):
            for blocks, partner in found:
                if self.fits(blocks, branches) and all(taken.free(b, False) for _, b in blocks):
                    return blocks, partner
        if short_years(words) != years:   # the words have no room: the same with signs
            return self.descendant(node, entry, card, factor, taken, mates_below, True)
        return None

    def mates(self, entry: Any, size: float, limit: float) -> List[_Row]:
        """The partners of somebody without children, a line or more for each."""
        texts = ["\u00d7 " + p.name for p in entry.partners]
        return [_Row(line, size) for t in texts for line in wrap(t, self.sans, size, limit, "regular", 3) or [t]]

    def parents(self) -> None:
        """The partners' parents, level and larger, at the first free place around the dot."""
        for node in (n for p in self.family.up.kids for n in p.kids):
            entry, card = self.family.entries[node.id], self.cards.get(int(node.id[1:]))
            if entry.kind not in ("person", "repeat") or card is None:
                continue
            x, y = self.got.spots[node.id]
            r = self.radius[node.id] + 2.6 * self.k
            years, color = self.years(card) if entry.kind == "person" else "", self.dark(node.group, node.id)
            first, last = self.parts(card)
            inner = 1 if x < self.got.cx else -1
            done = False
            for share in (1.0, .85, .7, .55):
                size = max(self.floor, 17 * self.k * share)
                rows = [_Row(t, size, color, "bold") for t in (first, last) if t]
                rows += [_Row(years, max(self.floor, size * .74))] if years else []
                h = sum(line_height_mm(row.size, 1.0) * 1.04 for row in rows)
                spots = []
                for reach in (0, 3 * self.k, 7 * self.k, 12 * self.k):
                    for side in (inner, -inner):
                        align = 0.0 if side > 0 else 1.0
                        spots += [(x + side * (r + reach), y - h * up, align) for up in (.5, .85, .15)]
                    spots += [(x + inner * self.k * d, y + r + reach, 0.0 if inner > 0 else 1.0) for d in (-3, 4)]
                    spots += [(x + inner * self.k * d, y - r - reach - h, 0.0 if inner > 0 else 1.0) for d in (-3, 4)]
                for branches in (True, False):
                    for sx, sy, align in spots:
                        blocks = self.level(rows, sx, sy, align)
                        if self.fits(blocks, branches):
                            self.put(blocks, halo=True)
                            self.parents_pt = min(self.parents_pt, size)
                            if self.up == 1:
                                self.least_pt = min(self.least_pt, size)
                            done = True
                            break
                    if done:
                        break
                if done:
                    break
            if not done:
                raise _DoesNotFit

    def years(self, card: Any) -> str:
        return short_years(card.years) if self.signs else card.years

    def parts(self, card: Card) -> Tuple[str, str]:
        row = self.people.tree.row(self.who.get(card.pos)) or {}
        return _split(card.name, "" if is_withheld(row) else str(row.get("surname") or ""))

    def ancestors(self) -> None:
        top = max(self.floor * 1.35, 15.5 * self.k ** .6)
        base = max(self.floor, min(top, self.got.room * .47 / PT_MM) * self.shrink)
        todo = [n for p in self.family.up.kids for g in p.kids for n in g.walk() if n is not g and n.dotted]
        curves = {c.child: c for c in self.got.curves}
        for node in sorted(todo, key=lambda n: (n.gen, n.id)):
            entry, card = self.family.entries[node.id], self.cards.get(int(node.id[1:]))
            if entry.kind in ("person", "repeat") and card is not None:
                factor = {3: 1.4, 4: 1.2, 5: 1.08}.get(node.gen, 1.0)
                if not self.along(node, card, curves[node.id],
                                  min(top, base * factor, max(self.floor, self.parents_pt))):
                    raise _DoesNotFit
            elif entry.kind == "unknown" and entry.texts:       # its open dot is explained, so the words may go
                self.along(node, Card("unknown", "", 0, name=entry.texts[0][0]), curves[node.id], base, optional=True)

    def along(self, node: Node, card: Card, curve: Any, size: float, optional: bool = False) -> bool:
        """A name along its branch, from the dot towards the couple."""
        (x0, y0), (x, y) = curve.points[2], curve.points[3]
        length = math.hypot(x - x0, y - y0) or 1.0
        ux, uy = (x - x0) / length, (y - y0) / length
        left = ux < -1e-9 or abs(ux) <= 1e-9 and uy > 0
        cos, sin = (-ux, -uy) if left else (ux, uy)             # the way the text is read
        nx, ny = sin, -cos                                      # up, as it is read
        away = self.radius[node.id] + max(1.1 * self.k, .3)
        half = max(curve.width, .28) / 2
        color = self.dark(node.group, node.id)
        bold = "bold" if node.gen == 3 else "regular"
        years = self.years(card) if card.kind == "person" else ""
        first, last = self.parts(card) if not optional else (card.name, "")
        short = first.split(" ")[0]

        def row(text: str, pt: float, off: float, tone: str, style: str = "regular") -> Tuple[str, Block, float, str, str]:
            w = self.measure(text, pt, style)
            return (text, Block(x - ux * (away + w / 2) + nx * off, y - uy * (away + w / 2) + ny * off, w / 2,
                                line_height_mm(pt, .86) / 2, cos, sin), pt, tone, style)

        sizes, pt = [size], size
        while pt > self.floor:
            pt = max(self.floor, pt * .92)
            sizes.append(pt)
        year_forms = tuple(dict.fromkeys((years, short_years(years)))) if years else ()
        room_free = self.room.free
        shorter = [(f"{short} {last}", short, last)] if last and short != first else []
        for names in [(card.name, first, last), *shorter]:
            whole, one, two = names
            for pt in sizes:
                small = max(self.floor, pt * .88)
                above = half + line_height_mm(pt, .86) / 2 + .12 * pt * PT_MM
                below = -(half + line_height_mm(small, .86) / 2 + .12 * pt * PT_MM)
                deep = -(half + line_height_mm(pt, .86) / 2 + .12 * pt * PT_MM)
                if year_forms:
                    dated_opts: List[List[Any]] = []
                    for text in year_forms:
                        for found in (
                            [row(whole, pt, above, color, bold), row(text, small, below, "ink-soft")],
                            [row(f"{whole} {text}", pt, above, color, bold)],
                            [row(f"{whole} {text}", pt, deep, color, bold)],
                            *([[row(one, pt, above, color, bold), row(f"{two} {text}", pt, deep, color, bold)]]
                              if two else []),
                        ):
                            if all(room_free(b, True) for _, b, *_ in found):
                                if not optional:
                                    self.least_pt = min(self.least_pt, pt)
                                for rtext, block, p, tone, style in found:
                                    self.print(rtext, block, p, tone, style, halo=False)
                                return True
                            dated_opts.append(found)
                    for found in dated_opts:
                        if all(room_free(b, False) for _, b, *_ in found):
                            if not optional:
                                self.least_pt = min(self.least_pt, pt)
                            for rtext, block, p, tone, style in found:
                                self.print(rtext, block, p, tone, style, halo=self.room.on_a_branch(block))
                            return True
                bare_opts: List[List[Any]] = []
                for found in (
                    [row(whole, pt, above, color, bold)],
                    [row(whole, pt, deep, color, bold)],
                    *([[row(one, pt, above, color, bold), row(two, pt, deep, color, bold)]] if two else []),
                ):
                    if all(room_free(b, True) for _, b, *_ in found):
                        if not optional:
                            self.least_pt = min(self.least_pt, pt)
                        for rtext, block, p, tone, style in found:
                            self.print(rtext, block, p, tone, style, halo=False)
                        self.years_left_out += bool(years)
                        return True
                    bare_opts.append(found)
                for found in bare_opts:
                    if all(room_free(b, False) for _, b, *_ in found):
                        if not optional:
                            self.least_pt = min(self.least_pt, pt)
                        for rtext, block, p, tone, style in found:
                            self.print(rtext, block, p, tone, style, halo=self.room.on_a_branch(block))
                        self.years_left_out += bool(years)
                        return True
        return False

    def page(self) -> Page:
        return Page(self.width, self.height, self.safe, self.texts, [], [], self.lines + self.halos, [], self.dots)


# Depth and report ------------------------------------------------------------------------------------------------


def _shown(canvas: _Canvas) -> Tuple[Set[str], List[str]]:
    entries = canvas.family.entries.values()
    people = [*entries, *(p for e in entries if getattr(e, "printed", False) for p in e.partners)]
    return {p.person_id for p in people if p.person_id}, [p.name for p in people if p.person_id]


def _draw(people: _People, up: int, down: int, layout: str, theme: Optional[str],
          link_panel: bool) -> Optional[Tuple[_Canvas, Dict[str, Any]]]:
    """The best of a few sizes of type: the one that leaves out the fewest years, then the largest."""
    best: Optional[Tuple[int, _Canvas, Dict[str, Any]]] = None
    rough = [*people.chart.limited(up).ancestors, people.couple.partner_a, people.couple.partner_b,
             *(people.select(down).cards() if down else ())]
    tries = (False, True) if any(short_years(card.years) != card.years for card in rough) else (False,)
    # Branches, frame, couple, descendants and parents do not depend on `shrink`; build once per `signs` mode.
    bases: Dict[bool, Optional[Tuple[_Canvas, Dict[str, Any]]]] = {}
    cards = people.chart.limited(up).ancestors
    for shrink in (1.0, .9, .8, .7):
        for signs in tries:   # words where they cost no name and no year at this size
            if signs not in bases:
                family, facts = people.family(up, down)         # anew: a try fills in what it prints
                try:
                    bases[signs] = (_Canvas(people, family, cards, up, layout, theme, shrink, link_panel, signs,
                                            _run_ancestors=False), facts)
                except _DoesNotFit:
                    bases[signs] = None
            built = bases[signs]
            if built is None:
                continue
            base, facts = built
            try:
                canvas = base._with_shrink(shrink)
            except _DoesNotFit:
                continue
            if best is None or canvas.years_left_out < best[0]:
                best = canvas.years_left_out, canvas, facts
            if not canvas.years_left_out:
                return best[1:]
    return best[1:] if best else None


def _sheet(people: _People, canvas: _Canvas, facts: Dict[str, Any], up: int, down: int, layout: str,
           theme: Optional[str], asked: Tuple[int, int], warnings: Sequence[str]) -> Sheet:
    page = canvas.page()
    chart = people.chart
    sheet = Sheet(layout, [page], (round(page.trim_w), round(page.trim_h)), 3, up, min(t.size_pt for t in page.texts),
                  PlateChart(canvas.family.header[0], people.locale, chart.project_name, people.audience),
                  _fonts(theme), [*chart.warnings, *warnings, *canvas.warnings])
    sheet.descendant_generations, sheet.requested, sheet.continued = down, asked, facts["continued"]
    sheet.selection, sheet.descendants = people, facts["dchart"]
    sheet.shown, sheet.names = _shown(canvas)
    sheet.canvas = canvas
    sheet.years_left_out = canvas.years_left_out
    return sheet


def _people(con: sqlite3.Connection, person: str, partner: Optional[str], generations: int, descendants: Optional[int],
            locale: Optional[str], audience: str, name_living: bool) -> _People:
    return _People(con, "couple", person, partner, "canopy", generations, descendants or 1, locale, audience,
                   measure=descendants is not None, name_living=name_living)


def _footer_height(people: _People, family: _Family, cards: Sequence[Card], layout: str, theme: Optional[str]) -> float:
    """Where the drawing ends above the footer for the current sign notes."""
    width, height, floor = paper(layout)
    k = min(width / 1189, height / 841)
    margin = max(20 * k, 7.0)
    safe_w, safe_bottom = width - 2 * margin, height - margin
    sans = family_for(_fonts(theme)["sans"])
    size = max(floor, 11 * k)
    s = strings(people.locale)
    repeated = repeated_ancestors(cards, lambda pid: is_withheld(people.tree.row(pid) or {}))
    lines: List[str] = []
    numbers = [s["numbers"]] if repeated else []
    for note in (family.caption, *numbers, *family.notes):
        lines += wrap(note, sans, size, safe_w, max_lines=6) or [note]
    lines = add_legend(lines, lambda text: width_mm(text, sans, size) <= safe_w)
    lh = line_height_mm(size)
    return safe_bottom - lh * len(lines) - lh * .7


def layout_canopy(con: sqlite3.Connection, person: str, partner: Optional[str] = None, layout: str = "poster",
                  generations: Optional[int] = None, descendants: Optional[int] = None, theme: Optional[str] = None,
                  locale: Optional[str] = None, audience: str = "private", name_living: bool = False,
                  link_panel: bool = True, people: Optional[_People] = None) -> Sheet:
    """Lay the canopy out as deep as everyone's name fits, or at `generations`, which may raise ChartDoesNotFit."""
    want = generations or USUAL
    if want > MOST:
        raise ChartDoesNotFit(f"The canopy draws at most {MOST} ancestor generations.")
    people = people or _people(con, person, partner, want, descendants, locale, audience, name_living)
    return _lay_out_canopy(people, layout, generations is not None, want, descendants or 1, theme, link_panel, {})


@explains_signs
def _lay_out_canopy(people: _People, layout: str, exact: bool, want: int, want_down: int, theme: Optional[str],
                    link_panel: bool,
                    drawn: Dict[Tuple[int, int, float], Optional[Tuple[_Canvas, Dict[str, Any]]]]) -> Sheet:
    """Share draw results between footer passes when the legend fits on the existing footer lines."""
    up, down = min(want, people.depth_up), people.depth_down
    for u, d in _depths(up, down, exact):
        family, _ = people.family(u, d)
        cards = people.chart.limited(u).ancestors
        bottom = _footer_height(people, family, cards, layout, theme)
        key = (u, d, bottom)
        if key not in drawn:
            drawn[key] = _draw(people, u, d, layout, theme, link_panel)
        made = drawn[key]
        if made is None:
            continue
        canvas, facts = made
        # Equal footer heights leave the drawing area unchanged, so only the footer texts need refreshing.
        footer_texts, _ = canvas._footer_texts()
        if footer_texts != canvas.texts[:canvas.note_texts]:
            refreshed = _Canvas.__new__(_Canvas)
            refreshed.__dict__.update(canvas.__dict__)
            refreshed.texts = footer_texts + canvas.texts[canvas.note_texts:]
            refreshed.note_texts = len(footer_texts)
            canvas = refreshed
        warnings = [f"Showing {d_drawn} of the {asked} {what} so that everyone has a name of at least {canvas.floor:g} pt."
                    for d_drawn, asked, what in ((u, up, "ancestor generations"), (d, down, "generations of descendants"))
                    if d_drawn < asked]
        if canvas.years_left_out:
            n = canvas.years_left_out
            warnings.append(f"{n} {'person has' if n == 1 else 'people have'} a name without years, for lack of room.")
        return _sheet(people, canvas, facts, u, d, layout, theme, (want, want_down), warnings)
    raise ChartDoesNotFit(f"{up} ancestor generations do not fit the {layout} couple (canopy) with a name of at least "
                          f"{paper(layout)[2]:g} pt for everyone. Use fewer --generations or a larger --layout.")


def _facts(sheet: Sheet) -> Dict[str, Any]:
    canvas = sheet.canvas
    side = {"a": "left", "b": "right"}
    return {"repeated_ancestors": [{"number": r.number, "people": r.people, "names": r.names, "generations": {
        side[s]: sorted({g for t, g, _ in r.places if t == s}) for s in ("a", "b") if any(p[0] == s for p in r.places)}}
        for r in canvas.repeated], "years_left_out": canvas.years_left_out, "link_panel": canvas.link_panel}


def render_canopy(con: sqlite3.Connection, out_path: str, person: str, partner: Optional[str], layout: str,
                  generations: Optional[int], descendants: Optional[int], audience: str, theme: Optional[str],
                  locale: Optional[str], report: Dict[str, Any], name_living: bool = False, link_panel: bool = True,
                  preview: bool = False) -> Dict[str, Any]:
    """Lay out and write the canopy, or its preview, and fill in the catalogue's report."""
    if preview:
        return _render_preview(con, out_path, person, partner, layout, generations, descendants, audience, theme, locale,
                               report, name_living, link_panel)
    sheet = layout_canopy(con, person, partner, layout, generations, descendants, theme, locale, audience, name_living,
                          link_panel)
    report_organic(con, sheet, "canopy", audience, report, name_living,
                   lambda check: write_chart(sheet, out_path, theme=theme, check=check))
    report.update(_facts(sheet))
    return report


# Preview ---------------------------------------------------------------------------------------------------------

_PAGE = """
  body { background: #EFEAE1; color: #1B1815; font-family: var(--sans), sans-serif; }
  .bar { display: flex; flex-wrap: wrap; gap: 10px 22px; align-items: center; padding: 12px 16px; }
  .bar button { font: inherit; min-width: 44px; min-height: 44px; padding: 0 12px; border: 1px solid #8A8278;
    border-radius: 6px; background: #FBF9F5; color: inherit; cursor: pointer; }
  .bar button[aria-pressed=true] { background: #3B2F28; border-color: #3B2F28; color: #FFF; }
  .bar button:focus-visible, .bar input:focus-visible, #view:focus-visible { outline: 3px solid #35618F; outline-offset: 2px; }
  .set { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .bar label { display: flex; gap: 8px; align-items: center; min-height: 44px; }
  [hidden] { display: none !important; }
  #facts { margin: 0; padding: 0 16px 12px; }
  #view { overflow: auto; margin: 0 16px 16px; height: calc(100vh - 150px); min-height: 260px; }
  #sized { position: relative; overflow: hidden; margin: 0 auto; }
  #sized .sheet-page { margin: 0; box-shadow: none; position: absolute; left: 0; top: 0; transform-origin: 0 0; }
"""
_SCRIPT = """
  const facts = document.getElementById("facts"), view = document.getElementById("view");
  const sized = document.getElementById("sized"), panel = document.getElementById("panel");
  let depth = document.querySelector("[data-depth][aria-pressed=true]").dataset.depth, zoom = 1;
  function fit(keep) {
    const page = sized.firstElementChild, w = page.offsetWidth, h = page.offsetHeight;
    const x = (view.scrollLeft + view.clientWidth / 2) / (sized.offsetWidth || 1);
    const y = (view.scrollTop + view.clientHeight / 2) / (sized.offsetHeight || 1);
    const scale = Math.min(view.clientWidth / w, view.clientHeight / h) * zoom;
    page.style.transform = "scale(" + scale + ")";
    sized.style.width = w * scale + "px"; sized.style.height = h * scale + "px";
    if (keep) { view.scrollLeft = x * w * scale - view.clientWidth / 2; view.scrollTop = y * h * scale - view.clientHeight / 2; }
  }
  function show() {
    const plain = document.getElementById("g" + depth + "-plain");
    panel.parentElement.hidden = !plain;
    const sheet = plain && !panel.checked ? plain : document.getElementById("g" + depth);
    sized.replaceChildren(sheet.content.firstElementChild.cloneNode(true));
    facts.textContent = sheet.dataset.facts;
    document.querySelectorAll("[data-depth]").forEach(b => b.setAttribute("aria-pressed", b.dataset.depth === depth));
    fit(true);
  }
  document.querySelectorAll("[data-depth]").forEach(b => b.onclick = () => { depth = b.dataset.depth; show(); });
  panel.onchange = show;
  document.getElementById("in").onclick = () => { zoom = Math.min(16, zoom * 1.5); fit(true); };
  document.getElementById("out").onclick = () => { zoom = Math.max(1, zoom / 1.5); fit(true); };
  addEventListener("resize", () => fit(true));
  show();
"""


def _preview_html(sheets: Sequence[Tuple[Sheet, Optional[Sheet]]], opening: int, theme: Optional[str]) -> str:
    """One page with a sheet for each depth. The second sheet of a pair has no link panel."""
    from .couple_render import _colors

    first, colors = sheets[0][0], _colors(get_theme(theme))
    s, esc = strings(first.chart.locale), html.escape
    head = chart_html(first, theme)
    style = re.search(r"<style>(.*?)</style>", head, re.S)
    assert style is not None
    buttons, templates = [], []
    for sheet, plain in sheets:
        g = sheet.generations
        buttons.append(f'<button type="button" data-depth="{g}" aria-pressed="{"true" if g == opening else "false"}">{g}'
                       "</button>")
        for one, suffix in ((sheet, ""), (plain, "-plain")):
            if one is None:
                continue
            canvas = one.canvas
            text = " \u00b7 ".join((s["people"].format(n=len(one.shown)), s["repeats"].format(n=len(canvas.repeated)),
                                    s["names"].format(pt=f"{canvas.least_pt:.1f}".rstrip("0").rstrip("."))))
            templates.append(f'<template id="g{g}{suffix}" data-facts="{esc(text)}">'
                             + _page_html(one.pages[0], one, colors, 0) + "</template>")
    return (f'<!doctype html><html lang="{esc(first.chart.locale)}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{esc(first.chart.title)}</title><style>{style.group(1)}{_PAGE}</style></head><body>"
            f'<div class="bar"><div class="set" role="group" aria-label="{esc(s["generations"])}">'
            f'<span>{esc(s["generations"])}</span>{"".join(buttons)}</div>'
            f'<label><input type="checkbox" id="panel" checked> {esc(s["panel"])}</label>'
            f'<div class="set"><button type="button" id="out" aria-label="{esc(s["out"])}">\u2212</button>'
            f'<button type="button" id="in" aria-label="{esc(s["in"])}">+</button></div></div>'
            '<p id="facts" aria-live="polite"></p><div id="view" tabindex="0"><div id="sized"></div></div>'
            f'{"".join(templates)}<script>{_SCRIPT}</script></body></html>')


def _render_preview(con: sqlite3.Connection, out_path: str, person: str, partner: Optional[str], layout: str,
                    generations: Optional[int], descendants: Optional[int], audience: str, theme: Optional[str],
                    locale: Optional[str], report: Dict[str, Any], name_living: bool, link_panel: bool) -> Dict[str, Any]:
    people = _people(con, person, partner, MOST, descendants, locale, audience, name_living)
    deepest = max(1, people.depth_up)

    def lay(depth: int, panel: bool) -> Sheet:
        return layout_canopy(con, person, partner, layout, depth, descendants, theme, locale, audience, name_living, panel,
                             people)

    sheets: List[Tuple[Sheet, Optional[Sheet]]] = []
    for depth in range(min(3, deepest), deepest + 1):
        try:
            sheet = lay(depth, link_panel)
        except ChartDoesNotFit:
            if sheets:
                break                       # a deeper one has even more names
            raise
        sheets.append((sheet, lay(depth, False) if sheet.canvas.link_panel else None))
    wanted = min(generations or USUAL, sheets[-1][0].generations)
    opening = max((s for s, _ in sheets if s.generations <= wanted), key=lambda s: s.generations, default=sheets[0][0])
    everyone = list(dict.fromkeys(n for pair in sheets for s in pair if s is not None for n in s.names))
    own, opening.names = opening.names, everyone            # the check reads the whole file

    def write(check: Any) -> Dict[str, Optional[str]]:
        markup = _preview_html(sheets, opening.generations, theme)
        if check is not None:
            check(markup)
        path = os.path.abspath(out_path)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(markup)
        return {"html": path, "pdf": None}

    report_organic(con, opening, "canopy", audience, report, name_living, write,
                   [w for pair in sheets for s in pair if s is not None for w in s.descendants.withheld_people])
    opening.names = own
    report.update(_facts(opening))
    if name_living:                         # whoever opens the file sees every depth
        from .couple_chart import report_living

        report["warnings"] = [w for w in report["warnings"] if not w.endswith("Share it with the family only.")]
        report_living(report, people.living({p for pair in sheets for s in pair if s is not None for p in s.shown}))
    report["previews"] = [{"generations": s.generations, "descendant_generations": s.descendant_generations,
                           "people_shown": len(s.shown), "repeated_ancestors": len(s.canvas.repeated),
                           "years_left_out": s.canvas.years_left_out, "names_pt": round(s.canvas.least_pt, 1),
                           "link_panel": s.canvas.link_panel} for s, _ in sheets]
    return report
