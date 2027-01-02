"""The organic variants of the bowtie, the family bowtie and the couple chart: dots on tapering coloured branches.

`wings`, `time` and `tree` differ only in where people stand (`organic_layout`). Selection, privacy, repeats, cycles and
numbers come from the same functions as the boxed variants. Everyone who may be named is named: the search tries a few
layouts and then fewer generations. Withheld people are grey dots in a private draft. In a shared chart a branch just
ends at them, the same as at an unknown parent, or runs on without a dot when a living person's ancestors are drawn.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from . import branch_names
from .ancestry import build_ancestry
from .book_themes import get_theme
from .branch_chart import nearest_spot, strings as branch_strings, visible_runs
from .branch_layout import BRANCH_COLORS, COLORS
from .branch_names import Ask, Free
from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, small_tree_warnings
from .chart_text import PT_MM, family_for, line_height_mm, width_mm
from .couple_chart import (Card, ChartDoesNotFit, _hidden_events, _Tree, build_couple_chart, chart_strings,
                           children_label, privacy_notes, report_living)
from .branch_tones import Tone, tones
from .couple_layout import PAPER, Box, Line, Page, Sheet, _fonts
from .couple_render import _mix
from .descendant_layout import PlateChart, desc_strings
from .descendants import DCard, DescendantChart, DNode, _descendants, build_descendants, choose_partner
from .organic_layout import Arrangement, Node, Tune, arrange, tunes
from .publication_privacy import is_withheld
from .wing_layout import footer_surnames, wing_strings
from .year_text import count_years, explains_signs, narrow_years, short_years

# The four family lines, father's before mother's, and the descendants.
_COLORS = {"line": COLORS["line"], "desc": BRANCH_COLORS[4],
           **{f"g{i}": BRANCH_COLORS[c] for i, c in enumerate((1, 0, 2, 5))}}
_WITHHELD, _UNKNOWN = "#B9AB97", "#9E958A"
_TINT = .62                     # how strong a branch is against the paper
# More than any sheet can hold. The file may come from a stranger, and trying such a tree takes very long.
_MAX_NAME, _MAX_RELATIVES = 300, 60
# How much larger than usual a small family is drawn, tried one after the other while everyone keeps a name.
_GROWTH = (1.0, 1.1, 1.2, 1.35, 1.5, 1.75, 2.0)
# Ancestor generations tried first. The couple goes back as far as on its boxed poster when the line is thin enough.
_MOST = {"bowtie": 6, "family-bowtie": 5, "couple": 7}

STRINGS: Dict[str, Dict[str, str]] = {
    "en": {
        "title": "The ancestors of {name}",
        "sides": "{a}\u2019s ancestors on the left \u00b7 {b}\u2019s ancestors on the right",
        "sides_noname": "One partner\u2019s ancestors on each side",
        "wings": "Each step outwards is one generation.",
        "canopy": "Each step outwards is one generation.",
        "time": "Distance from the centre is time, 50 years an arc.",
        "tree": "Distance from the centre is time, 50 years an arc.",
        "width": "Thicker branches carry more known ancestors.",
        "surname": "The darkest branch hands down the surname.",
        "dashed": "Dashed: the link is only probable.",
        "open": "Open dot: shown elsewhere or not known.",
        "known_1": "{n} known ancestor", "known_2": "{n} known ancestors", "known_5": "{n} known ancestors",
        "beyond_1": "{n} more recorded relative is not on this sheet.",
        "beyond_2": "{n} more recorded relatives are not on this sheet.",
        "beyond_5": "{n} more recorded relatives are not on this sheet.",
        "children": "Children", "descendants": "Descendants", "see": "see {ref}",
    },
    "cs": {
        "title": "Předkové: {name}",
        "sides": "Předkové vlevo: {a} \u00b7 předkové vpravo: {b}",
        "sides_noname": "Na každé straně předkové jednoho z manželů",
        "wings": "Každý krok ven je jedna generace.",
        "canopy": "Každý krok ven je jedna generace.",
        "time": "Vzdálenost od středu je čas, oblouk po 50 letech.",
        "tree": "Vzdálenost od středu je čas, oblouk po 50 letech.",
        "width": "Silnější větev nese více známých předků.",
        "surname": "Po nejtmavší větvi se dědí příjmení.",
        "dashed": "Čárkovaně: vazba je jen pravděpodobná.",
        "open": "Prázdná tečka: osoba zakreslená jinde nebo neznámá.",
        "known_1": "{n} známý předek", "known_2": "{n} známí předkové", "known_5": "{n} známých předků",
        "beyond_1": "{n} další zaznamenaný příbuzný na tomto listu není.",
        "beyond_2": "{n} další zaznamenaní příbuzní na tomto listu nejsou.",
        "beyond_5": "{n} dalších zaznamenaných příbuzných na tomto listu není.",
        "children": "Děti", "descendants": "Potomci", "see": "viz {ref}",
    },
    "fr": {
        "title": "Les ancêtres de {name}",
        "sides": "Ancêtres de {a} à gauche \u00b7 ancêtres de {b} à droite",
        "sides_noname": "Les ancêtres de chaque conjoint de son côté",
        "wings": "Chaque pas vers l\u2019extérieur est une génération.",
        "canopy": "Chaque pas vers l\u2019extérieur est une génération.",
        "time": "La distance au centre est le temps, un arc tous les 50 ans.",
        "tree": "La distance au centre est le temps, un arc tous les 50 ans.",
        "width": "Plus une branche est épaisse, plus elle porte d\u2019ancêtres connus.",
        "surname": "La branche la plus foncée transmet le nom de famille.",
        "dashed": "En pointillé\u00a0: le lien est seulement probable.",
        "open": "Point vide\u00a0: personne figurant ailleurs ou inconnue.",
        "known_1": "{n} ancêtre connu", "known_2": "{n} ancêtres connus", "known_5": "{n} ancêtres connus",
        "beyond_1": "{n} autre parent relevé ne figure pas sur cette feuille.",
        "beyond_2": "{n} autres parents relevés ne figurent pas sur cette feuille.",
        "beyond_5": "{n} autres parents relevés ne figurent pas sur cette feuille.",
        "children": "Enfants", "descendants": "Descendants", "see": "voir {ref}",
    },
}


def strings(locale: str) -> Dict[str, str]:
    return STRINGS.get((locale or "en").lower().split("-")[0], STRINGS["en"])


def _count(s: Dict[str, str], key: str, n: int) -> str:
    return s[f"{key}_{1 if n == 1 else 2 if 1 < n < 5 else 5}"].format(n=n)


# People ----------------------------------------------------------------------------------------------------------


Texts = List[Tuple[str, ...]]


@dataclass
class _Entry:
    """What a dot says. `texts` go from the fullest to the shortest."""
    kind: str                       # person | withheld | repeat | unknown | blank
    texts: Texts
    rank: int
    name: str = ""
    person_id: Optional[str] = None
    partners: List[DCard] = field(default_factory=list)


@dataclass
class _Center:
    """A person drawn with a large name: the focus or a partner."""
    node: str
    name: str
    years: str
    withheld: bool


@dataclass
class _Line:
    group: str
    surname: str
    known: int


@dataclass
class _Family:
    """One selection to draw at one depth."""
    kind: str
    up: Node
    down: Optional[Node]
    entries: Dict[str, _Entry]
    centers: List[_Center]
    lines: List[_Line]
    union: Optional[str]                    # the label of the marriage
    header: Tuple[str, str]
    caption: str
    surnames: str
    notes: List[str]
    locale: str
    below: Tuple[str, str] = ("", "")       # heading of the descendants and their number


def _short(years: str) -> str:
    return years.split("\u2013")[0].strip()


def _two_lines(name: str) -> Optional[Tuple[str, str]]:
    """The name broken where the longer half is shortest."""
    parts = name.split(" ")
    if len(parts) < 2:
        return None
    halves = [(" ".join(parts[:i]), " ".join(parts[i:])) for i in range(1, len(parts))]
    return min(halves, key=lambda h: max(len(h[0]), len(h[1])))


def _person_texts(name: str, years: str, number: str = "", given: str = "", partners: Sequence[str] = ()) -> Texts:
    """Name and years, with the number when others refer to it. `given` may stand for the whole name where there is
    little room."""
    def row(*parts: str) -> str:
        return " ".join(p for p in parts if p)

    full = " \u00b7 ".join(p for p in (years, number) if p)
    out: Texts = []
    if partners:
        out.append(tuple(p for p in (name, full, "× " + ", ".join(partners)) if p))
    out.append((name, full) if full else (name,))
    halves = _two_lines(name)
    if halves:
        out.append((*halves, full) if full else halves)
    if given and given != name:
        out.append((given, full) if full else (given,))
        if years and not number:
            out.append((given, _short(years)))
    out.append((" \u00b7 ".join(p for p in (row(given or name, _short(years)), number) if p),))
    # Each text with words is followed by the same one with signs, before anything is left out.
    # Where even they are too wide, the years break after the dash.
    return list(dict.fromkeys(tuple(r for text in rows for r in split(text)) for rows in out
                              for split in (lambda t: [t], lambda t: [short_years(t)],
                                            lambda t: narrow_years(t) if t == years else [short_years(t)])))


class _Builder:
    """Turns the selected cards into places and texts."""

    def __init__(self, tree: _Tree, locale: str, prefix: str, cards: Sequence[Card]):
        self.tree, self.s, self.prefix = tree, strings(locale), prefix
        # The numbers something on this sheet refers to. Only they are printed.
        self.refs = {c.repeat_of for c in cards if c.kind == "repeat"}
        self.refs -= {c.number for c in cards if c.kind == "withheld"}
        self.entries: Dict[str, _Entry] = {}
        self.lines: List[_Line] = []
        self.drawn: Set[str] = set()                    # person ids with a place, the withheld included

    def year(self, pid: Optional[str]) -> Optional[float]:
        """The birth year that may decide where the dot stands: never one that is withheld or restricted."""
        row = self.tree.row(pid)
        if row is None or is_withheld(row) or _hidden_events(row)[0]:
            return None
        return float(row["birth_year"]) if row["birth_year"] else None

    def ancestor(self, cards: Dict[int, Card], pos: int, pid: Optional[str], extra: int) -> Optional[Node]:
        """The card at `pos` with everyone behind it; None for an empty slot at the end of a line. `extra` is 1 when the
        marriage is the centre and everybody stands one step further out."""
        card = cards[pos]
        known = self.tree.parents.get(pid, {}) if pid else {}
        kids = [self.ancestor(cards, 2 * pos + n, known.get(role), extra)
                for n, role in enumerate(("father", "mother")) if 2 * pos + n in cards]
        found = [k for k in kids if k is not None]
        if card.kind == "blank" and not found:
            return None
        head = pos
        while head > 7:
            head //= 2
        gen = card.gen + extra
        node = Node(f"a{pos}", self.year(card.person_id), gen, "line" if pos < 4 else f"g{head - 4}", found,
                    card.uncertain_link, card.kind != "blank", pos == 3)
        self.entry(node, card, max(0, gen - 1) if pos > 3 else 0, is_withheld(self.tree.row(pid) or {}))
        if pid and card.kind != "blank":
            self.drawn.add(pid)
        if 4 <= pos <= 7 and card.kind == "person":
            surname = str((self.tree.row(card.person_id) or {}).get("surname") or "")
            if surname:
                self.lines.append(_Line(node.group, surname, 1 + card.known_ancestors))
        return node

    def number(self, card: Any) -> str:
        """The number to print with a person whom another place refers to."""
        return f"{self.prefix}\u00a0{card.number}" if card.number is not None and card.number in self.refs else ""

    def entry(self, node: Node, card: Card, rank: int, withheld: bool) -> None:
        if card.kind == "blank":
            entry = _Entry("blank", [], 3)
        elif withheld:                              # also where the line comes to the same person again
            entry = _Entry("withheld", [], 3)
        elif card.kind == "repeat":
            see = self.s["see"].format(ref=f"{self.prefix}\u00a0{card.repeat_of}")
            entry = _Entry("repeat", _person_texts(card.name, see), rank)
            entry.texts[-1] = (f"{card.name}, {see}",)
        elif card.kind in ("unknown", "unnamed"):
            entry = _Entry("unknown", [(card.name,)], 3)
        else:
            entry = _Entry("person", _person_texts(card.name, card.years, self.number(card)),
                           min(rank, 3 if not node.kids else 2), card.name, card.person_id)
        self.entries[node.id] = entry

    def descendant(self, dnode: DNode, gen: int, parents: Sequence[Optional[str]]) -> Node:
        card = dnode.card
        node = Node(f"d{card.number}", self.year(card.person_id), gen, "desc")
        node.dashed = any((p, card.person_id) in self.tree.uncertain for p in parents if p and card.person_id)
        partners = [u.partner for u in dnode.unions if u.partner is not None and u.partner.name
                    and u.partner.kind in ("partner", "repeat")]
        given = card.given.split(" ")[0]
        if card.kind == "withheld":
            entry = _Entry("withheld", [], 3)
        elif card.kind == "repeat":
            see = self.s["see"].format(ref=card.repeat_of)
            entry = _Entry("repeat", [(card.name, see), (f"{card.name}, {see}",)], 3)
        else:
            number = (card.number or "") if card.show_number else ""
            entry = _Entry("person", _person_texts(card.name, card.years, number, given, [p.name for p in partners]),
                           0 if gen == 1 else 2 if any(u.children for u in dnode.unions) else 3, card.name,
                           card.person_id, partners)
            self.drawn.add(card.person_id or "")
        self.entries[node.id] = entry
        for union in dnode.unions:
            for kid in union.children:
                node.kids.append(self.descendant(kid, gen + 1, (card.person_id, union.partner_id)))
        return node


# The sheet -------------------------------------------------------------------------------------------------------


def _frame(family: _Family, fmt: PlateFormat, theme: Optional[str]) -> Tuple[Plate, Box]:
    plate = Plate(fmt, _fonts(theme))
    plate.inset = fmt.margin
    top = plate.header(*family.header)
    bottom = plate.footer(family.caption, family.surnames, family.notes)
    return plate, Box(plate.safe.x, top, plate.safe.w, bottom - top)


class _Attempt:
    """The sheet with one set of positions. `missing` counts the names that found no place."""

    def __init__(self, family: _Family, fmt: PlateFormat, theme: Optional[str], shape: str, tune: Tune,
                 left_out: Mapping[str, int] = MappingProxyType({}),
                 free_cache: Optional[Dict[Any, Free]] = None):
        self.family, self.fmt, self.shape, self.tune, self.left_out = family, fmt, shape, tune, left_out
        self._free_cache = free_cache
        self.k = 1.0 if fmt.name == "poster" else .5
        self.paper = get_theme(theme).css_vars.get("--paper", "#FBF9F5")
        self.plate, self.body = _frame(family, fmt, theme)
        self.frame_texts = len(self.plate.texts)
        self.small = fmt.min_pt * 1.1                   # years of the people in the centre
        self.sans = family_for(self.plate.fonts["sans"])
        self.tones = tones((n.id for n in family.up.walk()), _COLORS)
        self.printed: List[DCard] = []                  # the partners named beside a descendant
        self.unnamed: List[str] = []
        self.spots = self.arrange()
        self.paint()
        self.name()

    def large(self, center: _Center) -> List[Tuple[str, str]]:
        """The name of a person in the centre on two lines, for the narrow place between two partners."""
        return [(t, "serif") for t in (_two_lines(center.name) or (center.name,))] + \
            ([(center.years, "sans")] if center.years else [])

    def width(self, rows: Sequence[Tuple[str, str]], size: float, style: str = "bold") -> float:
        return max(self.plate.measure(t, f, size if f == "serif" else self.small, style if f == "serif" else "regular")
                   for t, f in rows)

    def arrange(self) -> Arrangement:
        gap = None
        if self.family.kind == "couple":
            gap = 24.0 * self.k
            if self.shape != "tree":
                gap = max(gap, (sum(self.width(self.large(c), self.size_large()) for c in self.family.centers)
                                + 5 * self.k) / 2)
            gap = min(gap, self.body.w * .14)
        return arrange(self.family.up, self.family.down, self.shape, self.body, self.k, self.tune, gap)

    def size_large(self) -> float:
        return (20.0 if self.family.kind == "bowtie" else 16.0) * (1 if self.fmt.name == "poster" else .56)

    def paint(self) -> None:
        plate, k, got = self.plate, self.k, self.spots
        if self.family.kind == "family-bowtie" and self.family.down is not None:
            a, b = got.spots[self.family.up.id], got.spots[self.family.down.id]
            plate.lines.append(Line([a, b], _mix(_COLORS["line"], self.paper, _TINT), 3.2 * k / PT_MM))
        for c in got.curves:
            tone = self.tones.get(c.child) or Tone(_COLORS[c.group], _TINT)
            plate.lines.append(Line(c.sample(28), _mix(tone.color, self.paper, tone.share), c.width / PT_MM,
                                    dash=(c.width + 1.6 * k, c.width * .4 + 1.8 * k) if c.dashed else None))
        centers = {c.node for c in self.family.centers}
        self.dots: List[branch_names.DotAt] = []
        nodes = list(self.family.up.walk()) + (list(self.family.down.walk()) if self.family.down else [])
        for node in nodes:
            if node.id not in got.spots:
                continue
            x, y = got.spots[node.id]
            entry = self.family.entries.get(node.id)
            r = (3.0 if node.id in centers else 1.9 if node.gen <= 1 else 1.55 if node.gen == 2 else 1.2) * k
            color = self.tones[node.id].color if node.id in self.tones else _COLORS[node.group]
            plate.dots.append((x, y, r + .45 * k, "paper"))
            if entry is not None and entry.kind in ("unknown", "repeat"):
                plate.dots += [(x, y, r, color if entry.kind == "repeat" else _UNKNOWN), (x, y, r * .6, "paper")]
            else:
                plate.dots.append((x, y, r, _WITHHELD if entry is not None and entry.kind == "withheld" else color))
            self.dots.append((node.id, x, y, r, node.group))

        if self.family.kind == "couple":                # the marriage, in the middle between the partners
            plate.dots.append((got.up.cx, got.up.cy, 1.5 * k, "gold"))
            self.dots.append(("marriage", got.up.cx, got.up.cy, 1.5 * k, "line"))

    def free(self, cell: float, margin: float) -> Free:
        plate, free = self.plate, Free(self.body, cell)
        for line in plate.lines:
            free.take_line(line.points, line.width_pt * PT_MM / 2 + margin)
        for x, y, r, _ in plate.dots:
            free.take(x - r - margin, y - r - margin, x + r + margin, y + r + margin)
        for t in plate.texts:
            free.take(t.x - margin, t.y, t.box.right + margin, t.box.bottom)
        return free

    def name(self) -> None:
        fmt, plate, tune = self.fmt, self.plate, self.tune
        lh = line_height_mm(fmt.min_pt, 1.0)
        margin = lh * .08
        if self._free_cache is not None:
            gkey = (tune.fan, tune.fan_even, tune.wing, tune.wing_even, fmt, self.body.h)
            cached = self._free_cache.get(gkey)
            if cached is None:
                cached = self.free(lh / 8, margin)
                self._free_cache[gkey] = cached
            free = cached.clone()
        else:
            free = self.free(lh / 8, margin)
        self.centers(free, margin)
        asks = []
        for node, x, y, r, group in self.dots:
            entry = self.family.entries.get(node)
            if entry is not None and entry.texts:
                asks.append(Ask(node, x, y, r, group, entry.rank, entry.texts))
        asks.sort(key=lambda a: (-self.left_out.get(a.id, 0), a.rank, a.id))
        key = max(fmt.min_pt, (12.0 if fmt.name == "poster" else 8.0) * tune.key)
        names = branch_names.place(
            asks, free, self.dots, lambda t, size, bold: width_mm(t, self.sans, size, "bold" if bold else "regular"),
            lambda size: line_height_mm(size, 1.0), fmt.min_pt, key, reach=tune.reach, retry=True,
            branches=[line.points for line in plate.lines])
        self.names = names
        self.unnamed += sorted({a.id for a in asks} - {n.ask.id for n in names})
        for found in names:
            entry = self.family.entries[found.ask.id]
            text = tuple(line[0] for line in found.lines)
            # The part of the text that is a name is darker than years and references.
            strong = 2 if len(text) > 1 and " ".join(text[:2]) == entry.name else 1
            tone = self.tones.get(found.ask.id)
            color = _mix(tone.color if tone else _COLORS[found.ask.group], "#000000", .55)
            for n, (line, x, y, bold) in enumerate(found.lines):
                plate.add_text(line, x, y, "sans", found.size, color if n < strong else "ink-soft",
                               "bold" if bold else "regular").h = line_height_mm(found.size, 1.0)
            if found.leader:
                plate.rules.append(Line([(found.ask.x, found.ask.y), found.leader], color, .4))
            if entry.partners and text[-1].startswith("× "):
                self.printed += entry.partners

    def finish(self) -> None:
        if not self.unnamed:
            self.labels()
            self.arcs()

    # The people in the centre ------------------------------------------------------------------------------------

    def centers(self, free: Free, margin: float) -> None:
        """The large names, then the year of the marriage, each at the first of its places that is free."""
        kind, tree = self.family.kind, self.shape == "tree"
        for center in self.family.centers:
            whole = [(center.name, "serif")] + ([(center.years, "sans")] if center.years else [])
            split = self.large(center)
            # Rows, side of the dot, and how far they move up (negative) or down, in units of k.
            order: List[Tuple[List[Tuple[str, str]], str, Sequence[float]]]
            if kind == "couple":
                left = center.node == "a2"
                beside, inside, outside = ("left", "from", "to") if left else ("right", "to", "from")
                order = [(whole, beside, (2, 4, 6, 8)), (split, beside, (2, 4, 6, 8))] if tree else \
                    [(split, "above " + inside, (0, -3, -6))]
                order += [(whole, "below " + outside, (0, 3, 6)), (split, "below " + outside, (0, 3, 6))]
            elif kind == "bowtie":
                order = [(rows, side, (0,)) for side in ("below", "above") for rows in (whole, split)]
            elif center.node == "partner":
                order = [(rows, side, (0, -2, -4, -6, -8)) for side in ("right", "left") for rows in (whole, split)]
            elif tree:
                order = [(rows, side, (4, 6, 2, 8)) for side in ("right", "left") for rows in (whole, split)]
            else:
                order = [(whole, "above", (0, -3, -6, -9)), (split, "above", (0, -4, -8, -12))]
                order += [(rows, side, (4, 6, 8)) for side in ("right", "left") for rows in (whole, split)]
            if not self.put(free, margin, center, order):
                self.unnamed.append(center.node)
        if self.family.union:
            self.marriage(free, margin)

    def put(self, free: Free, margin: float, center: _Center,
            order: Sequence[Tuple[List[Tuple[str, str]], str, Sequence[float]]]) -> bool:
        k, style = self.k, "italic" if center.withheld else "bold"
        x0, y0 = self.spots.spots[center.node]
        for share in (1.0, .85, .7):
            size = max(self.fmt.min_pt, self.size_large() * share)
            for rows, side, shifts in order:
                heights = [line_height_mm(size if font == "serif" else self.small) for _, font in rows]
                w, h = self.width(rows, size, style), sum(heights)
                # The left edge, and where the shorter lines stand (0 left, 1 right).
                x, flush = {"left": (x0 - w - 5.5 * k, 1.0), "right": (x0 + 5.5 * k, 0.0)}.get(side, (x0 - w / 2, .5))
                if side.endswith("from"):               # starts at the dot
                    x, flush = x0 - 1.5 * k, 0.0
                elif side.endswith("to"):               # ends at the dot
                    x, flush = x0 - w + 1.5 * k, 1.0
                top = y0 - h - 4.2 * k if side.startswith("above") else y0 + 4.5 * k if side.startswith("below") else \
                    y0 - h / 2
                for shift in shifts:
                    y = top + shift * k
                    if free.is_free(x, y, x + w, y + h):
                        break
                else:
                    continue
                free.take(x - margin, y - margin, x + w + margin, y + h + margin)
                for (text, font), high in zip(rows, heights):
                    pt, st = (size, style) if font == "serif" else (self.small, "regular")
                    own = self.plate.measure(text, font, pt, st)
                    self.plate.add_text(text, x + (w - own) * flush, y, font, pt,
                                        "ink" if font == "serif" else "ink-soft", st)
                    y += high
                return True
        return False

    def marriage(self, free: Free, margin: float) -> None:
        k, text = self.k, self.family.union or ""
        w, h = self.plate.measure(text, "sans", self.small), line_height_mm(self.small)
        if self.family.kind == "family-bowtie" and self.family.down is not None:
            (x, y0), (_, y1) = self.spots.spots[self.family.up.id], self.spots.spots[self.family.down.id]
            y = (y0 + y1) / 2 - h / 2
            places = [(a, y + n * k) for n in (0, -3, 3, 6, -6) for a in (x - 4 * k - w, x + 4 * k)]
        else:
            x, y = self.spots.up.cx, self.spots.up.cy
            places = [(x - w / 2, y + n * k) for n in (2.6, 4, 5.5)]
            places += [(a, y + n * k) for m in (2.5, 5, 8, 12, 16, 20) for n in (2.6, 4, 5.5)
                       for a in (x - w - m * k, x + m * k)]
            places += [(x - w / 2, y - h - n * k) for n in (2.6, 4, 6, 12, 18, 24)]
        for a, b in places:
            if free.is_free(a, b, a + w, b + h):
                free.take(a - margin, b - margin, a + w + margin, b + h + margin)
                self.plate.add_text(text, a, b, "sans", self.small, "gold")
                return
        self.unnamed.append("union")

    # Lines and arcs ----------------------------------------------------------------------------------------------

    def labels(self) -> None:
        """The surname of each family line and the heading of the descendants, in serif beside their dots."""
        fmt, plate, k, s = self.fmt, self.plate, self.k, strings(self.family.locale)
        coarse = self.free(2 * k, k)
        airy = coarse.clone()
        for _, x, y, r, _ in self.dots:                 # beside a dot the surname would look like that person's name
            airy.take(x - r - 7 * k, y - r - 3 * k, x + r + 7 * k, y + r + 3 * k)
        largest = 24.0 if self.family.kind == "bowtie" else 22.0
        largest *= 1 if fmt.name == "poster" else .52
        # The count of a single ancestor would only repeat the name beside it.
        wanted = [(ln.group, ln.surname, _count(s, "known", ln.known) if ln.known > 1 else "")
                  for ln in self.family.lines]
        if self.family.below[0]:
            wanted.append(("desc", *self.family.below))
        for group, title, text in wanted:
            own = [(x, y) for _, x, y, _, g in self.dots if g == group]
            others = [(x, y) for _, x, y, _, g in self.dots if g not in (group, "line")]
            if not own:
                continue
            for share in (1.0, .85, .7, .55):
                size = max(fmt.min_pt, largest * share)
                w = max(plate.measure(title, "serif", size), plate.measure(text, "sans", fmt.min_pt))
                h = line_height_mm(size) + (line_height_mm(fmt.min_pt) if text else 0)
                spot = nearest_spot(airy, w, h, own, others) or nearest_spot(coarse, w, h, own, others)
                if spot is not None:
                    break
            else:
                self.unnamed.append(f"line {group}")
                continue
            x, y = spot
            for free in (coarse, airy):             # with room around it, or two surnames read as one name
                free.take(x - 4 * k, y - 2 * k, x + w + 4 * k, y + h + 2 * k)
            plate.add_text(title, x + w / 2, y, "serif", size, _mix(_COLORS[group], "#000000", .72), anchor="middle")
            if text:
                plate.add_text(text, x + w / 2, y + line_height_mm(size), "sans", fmt.min_pt, "ink-soft",
                               anchor="middle")
        self.coarse = coarse

    def arcs(self) -> None:
        fmt, plate = self.fmt, self.plate
        h = line_height_mm(fmt.min_pt)
        drawn = []                                      # an arc without its year would say nothing
        for arc in self.spots.arcs:
            w = plate.measure(str(arc.year), "sans", fmt.min_pt)
            for x, y in arc.labels:
                if self.coarse.is_free(x - w / 2, y - h / 2, x + w / 2, y + h / 2):
                    self.coarse.take(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                    plate.add_text(str(arc.year), x, y - h / 2, "sans", fmt.min_pt, "ink-faint", anchor="middle")
                    drawn.append(arc)
                    break
        boxes, clear = [t.box for t in plate.texts], h * .25
        plate.rules[:0] = [Line(run, "line", fmt.rule_pt * .8) for arc in drawn
                           for run in visible_runs(arc.points, boxes, self.body, clear)]


def _format(layout: str, growth: float = 1.0) -> Tuple[PlateFormat, float]:
    """The sheet to lay a chart out on, and the scale to print it at. The A sizes are the poster drawn for other paper,
    and a family that grows is laid out on less room and printed larger. The type floor is that of the paper. Title,
    footer and margins come out the same whatever the growth."""
    fmt = PLATE_FORMATS["poster" if layout in PAPER else layout]
    if layout not in PAPER and growth == 1.0:
        return fmt, 1.0
    width, height, floor = PAPER.get(layout, (fmt.width, fmt.height, fmt.min_pt))
    paper = min(width / fmt.width, height / fmt.height)
    scale = paper * growth

    def frame(pt: float) -> float:
        return max(pt / growth, floor / scale)
    return replace(fmt, width=width / scale, height=height / scale, margin=fmt.margin / growth, min_pt=floor / paper,
                   title_pt=fmt.title_pt / growth, title_min=fmt.title_min / growth,
                   subtitle_pt=frame(fmt.subtitle_pt), caption_pt=frame(fmt.caption_pt), label_pt=frame(fmt.label_pt),
                   family_pt=frame(fmt.family_pt), rule_pt=fmt.rule_pt / growth), scale


def _printed(page: Page, scale: float) -> Page:
    """The page at the size it is printed."""
    def line(ln: Line) -> Line:
        return replace(ln, points=[(x * scale, y * scale) for x, y in ln.points], width_pt=ln.width_pt * scale,
                       dash=(ln.dash[0] * scale, ln.dash[1] * scale) if ln.dash else None)

    return replace(page, trim_w=round(page.trim_w * scale), trim_h=round(page.trim_h * scale),
                   safe=_scale_box(page.safe, scale),
                   texts=[replace(t, x=t.x * scale, y=t.y * scale, w=t.w * scale, h=t.h * scale,
                                  size_pt=t.size_pt * scale, tracking=t.tracking * scale) for t in page.texts],
                   lines=[line(ln) for ln in page.lines], rules=[line(ln) for ln in page.rules],
                   dots=[(x * scale, y * scale, r * scale, color) for x, y, r, color in page.dots])


def _scale_box(b: Box, scale: float) -> Box:
    return Box(b.x * scale, b.y * scale, b.w * scale, b.h * scale)


def _printed_name(name: branch_names.Name, scale: float) -> branch_names.Name:
    ask = name.ask
    return replace(name, ask=replace(ask, x=ask.x * scale, y=ask.y * scale, r=ask.r * scale),
                   box=_scale_box(name.box, scale), size=name.size * scale, distance=name.distance * scale,
                   lines=[(text, x * scale, y * scale, bold) for text, x, y, bold in name.lines],
                   leader=(name.leader[0] * scale, name.leader[1] * scale) if name.leader else None)


def _missing(sheet: _Attempt) -> int:
    return len(sheet.unnamed)


def _fit(family: _Family, fmt: PlateFormat, theme: Optional[str], shape: str, patient: bool,
         attempts: Optional[int] = None, free_cache: Optional[Dict[Any, Free]] = None) -> Optional[_Attempt]:
    """The first attempt with every name, or None. Unless `patient`, a depth far from fitting is given up at once.
    Whoever found no place most often chooses first in the next one."""
    left_out: Counter = Counter()
    cache = {} if free_cache is None else free_cache
    for n, tune in enumerate(tunes(bool(family.down and family.down.kids))[:attempts]):
        try:
            sheet = _Attempt(family, fmt, theme, shape, tune, left_out, cache)
            sheet.finish()
        except Fit:
            return None                                 # the header or the footer has no room
        left = _missing(sheet)
        if not left:
            return sheet
        left_out.update(sheet.unnamed)
        if n == 0 and not patient and left > max(8, len(family.entries) * .12):
            return None
    return None


def _without_years(sheet: _Attempt) -> List[str]:
    """The dots whose text on the sheet has fewer years than the full one."""
    return [n.ask.id for n in sheet.names
            if count_years(" ".join(line[0] for line in n.lines)) < count_years(" ".join(n.ask.texts[0]))]


def _with_more_years(made: _Attempt, family: _Family, fmt: PlateFormat, theme: Optional[str], shape: str,
                     free_cache: Optional[Dict[Any, Free]] = None) -> _Attempt:
    """The sheet, or one of the same size that prints more years: those who lost theirs choose first, then with signs
    instead of words for everybody."""
    best, lost = made, _without_years(made)
    words = {key: entry.texts for key, entry in family.entries.items()}
    signs = {key: [rows for rows in texts if all(short_years(row) == row for row in rows)] or texts
             for key, texts in words.items()}
    cache = {} if free_cache is None else free_cache
    try:
        for texts in (words, signs) if signs != words else (words,):
            for key, entry in family.entries.items():
                entry.texts = texts[key]
            first: Counter = Counter(lost)
            for tune in tunes(bool(family.down and family.down.kids))[:6]:   # later ones rarely save another year
                if not lost:
                    return best
                try:
                    sheet = _Attempt(family, fmt, theme, shape, tune, first, cache)
                except Fit:
                    continue
                left = _without_years(sheet)
                # Headings can rule a sheet out, but cannot put back a year. A missing heading
                # has no dot, so it never changes the order in which the next attempt places names.
                if len(left) < len(lost):
                    sheet.finish()
                    if not _missing(sheet):
                        best, lost = sheet, left
                first.update([*sheet.unnamed, *left])
    finally:
        for key, entry in family.entries.items():
            entry.texts = words[key]
    return best


# Selection -------------------------------------------------------------------------------------------------------


class _Selection:
    """Everybody the chart may draw, and the family it draws at a given depth."""

    def __init__(self, con: sqlite3.Connection, kind: str, person: str, partner: Optional[str], shape: str,
                 generations: int, descendants: int, locale: Optional[str], audience: str, measure: bool = True,
                 name_living: bool = False):
        self.con, self.kind, self.shape, self.measure, self.name_living = con, kind, shape, measure, name_living
        self.shared = audience == "shared"
        if self.shared and name_living:
            raise ValueError("A shared chart never names living people.")
        self.tree = _Tree(con, name_living)
        self.couple = None
        if kind != "bowtie" and partner is None:
            partner = choose_partner(self.tree, person, self.shared)
            if partner is None:
                raise ValueError(f"{person} has no {'publishable ' if self.shared else ''}partner. Pass the partner "
                                 "explicitly.")
        self.refuse_extremes(person, partner)
        if kind == "couple":
            chart: Any = build_couple_chart(con, person, partner, generations=generations, locale=locale,
                                            audience=audience, name_living=name_living)
            self.couple, self.roots = chart, list(chart.partner_ids)
            self.recorded: Dict[str, int] = dict(chart.recorded_generations)
        else:
            chart = build_ancestry(con, person, generations=generations, locale=locale, audience=audience)
            self.roots = [person]
            self.recorded = {"ancestors": chart.recorded_generations}
        self.chart = chart
        self.locale, self.audience = chart.locale, audience
        self.pair = (self.roots[0], self.roots[1] if self.couple else partner)
        self.below: Dict[int, DescendantChart] = {}
        self.all_below: Optional[Set[str]] = None
        self.depth_down = 0
        if kind != "bowtie":
            self.depth_down = min(descendants, self.select(descendants).generations)
        # An empty slot at the end of a line is not drawn, so it is no generation either.
        self.depth_up = max([c.gen for c in chart.ancestors if c.kind != "blank"] + [0])

    def refuse_extremes(self, person: str, partner: Optional[str]) -> None:
        """Before any work: names, children or marriages beyond what a sheet can hold."""
        longest = self.con.execute("SELECT max(max(length(given_name), length(surname), length(full_name))) "
                                   "FROM persons").fetchone()[0] or 0
        pair = [p for p in (person, partner) if p]
        near = {*pair, *(kid for p in pair for kid in self.tree.children.get(p, ()))}
        most = max(len(found.get(p, ())) for p in near for found in (self.tree.children, self.tree.partners))
        if longest > _MAX_NAME or most > _MAX_RELATIVES:
            raise ChartDoesNotFit(f"The tree has a name over {_MAX_NAME} characters, or someone with over "
                                  f"{_MAX_RELATIVES} children or partners. That is more than any sheet holds.")

    def select(self, depth: int) -> DescendantChart:
        """The couple's descendants, selected anew for each depth so that references stay on the sheet."""
        if depth not in self.below:
            self.below[depth] = build_descendants(self.con, self.pair[0], self.pair[1], generations=depth,
                                                  locale=self.locale, audience=self.audience, keep_order=True,
                                                  measure=self.measure, name_living=self.name_living)
        return self.below[depth]

    def living(self, people: Set[str]) -> Set[str]:
        """The living people among `people`, and the partners' other spouses, whom the sheet names."""
        found = {p for p in people if self.tree.row(p) is not None} & self.tree.living
        return found | (self.couple.living_spouses if self.couple is not None else set())

    def given(self, pid: Optional[str]) -> str:
        row = self.tree.row(pid)
        return "" if row is None or is_withheld(row) else str(row["given_name"] or "").split(" ")[0]

    def family(self, up: int, down: int) -> Tuple[_Family, Dict[str, Any]]:
        """What to draw with `up` generations of ancestors and `down` of descendants, and the facts for the report."""
        chart, s = self.chart, strings(self.locale)
        shown = chart.limited(up).ancestors
        middle = [chart.focus] if self.couple is None else [self.couple.partner_a, self.couple.partner_b]
        build = _Builder(self.tree, self.locale, chart.prefix, [*middle, *shown])
        by_pos = {c.pos: c for c in shown}
        dchart = self.select(max(1, down)) if self.kind != "bowtie" else None
        if self.couple is not None:
            partners = {2: self.couple.partner_a, 3: self.couple.partner_b}
            kids = [build.ancestor({**by_pos, **partners}, pos, pid, 1) for pos, pid in zip((2, 3), self.roots)]
            root = Node("marriage", None, 0, "line", [k for k in kids if k is not None], dotted=False)
            heads = [(f"a{pos}", card, self.roots[pos - 2]) for pos, card in partners.items()]
        else:
            made = build.ancestor({**by_pos, 1: chart.focus}, 1, self.roots[0], 0)
            assert made is not None
            root, heads = made, [(made.id, chart.focus, self.roots[0])]
        below: Optional[Node] = None
        cuts: List[DNode] = []
        if dchart is not None:
            if self.couple is None:
                below = Node("partner", build.year(self.pair[1]), 0, "line")
                card = dchart.root_partner
                assert card is not None
                heads.append(("partner", card, self.pair[1]))
            else:
                below = Node("children", None, 0, "line", dotted=False)
            first = dchart.root.unions[0].children if down and dchart.root.unions else []
            below.kids = [build.descendant(n, 1, self.pair) for n in first]
            cuts = [n for f in first for n in f.walk() if n.hidden]
            if self.couple is not None and not below.kids:
                below = None
        centers = []
        for node, card, pid in heads:
            hidden = card.kind == "withheld"
            number = "" if hidden or node == "partner" else build.number(card)
            years = " \u00b7 ".join(t for t in (card.years, number) if t)
            centers.append(_Center(node, card.name, years, hidden))
            build.entries[node] = _Entry(card.kind if hidden else "person", [], 0, card.name, card.person_id)
            build.drawn.add(pid or "")
        entries = build.entries
        people = [entries[n.id] for n in (below.walk() if below else ()) if n.id.startswith("d")]
        caption = [s[self.shape], s["width"]]
        if any(not t.surname for t in tones((n.id for n in root.walk()), _COLORS).values()):
            caption.append(s["surname"])
        family = _Family(self.kind, root, below, entries, centers, build.lines, self.union(dchart), self.header(heads),
                         " ".join(caption), self.surnames(dchart),
                         self.notes(shown, dchart if down else None, build, root, below), self.locale)
        if people:
            n = sum(e.kind != "repeat" for e in people)
            t = branch_strings(self.locale)
            family.below = (s["children"] if down == 1 else s["descendants"],
                            t["people_1" if n == 1 else "people_2" if 1 < n < 5 else "people_5"].format(n=n))
        continued = [{"number": c.number, "name": c.name, "more": c.more} for c in shown if c.more]
        continued += [{"number": n.card.number, "name": n.card.name, "more": n.hidden} for n in cuts]
        return family, {"continued": continued, "dchart": dchart}

    def union(self, dchart: Optional[DescendantChart]) -> Optional[str]:
        # The year comes from the descendant selection, which reads a restricted marriage as unknown.
        return None if dchart is None else "×" + (f" {dchart.union_year}" if dchart.union_year else "")

    def header(self, heads: Sequence[Tuple[str, Any, Optional[str]]]) -> Tuple[str, str]:
        chart, s, ws = self.chart, strings(self.locale), wing_strings(self.locale)
        given = [self.given(pid) for _, _, pid in heads]
        if self.kind == "couple":
            return chart.title, s["sides"].format(a=given[0], b=given[1]) if all(given) else s["sides_noname"]
        if self.kind == "bowtie":
            return s["title"].format(name=chart.focus.name) if given[0] else chart.title, ws["subtitle_bowtie"]
        if all(given):
            return (ws["title_family"].format(name=chart.focus.name),
                    ws["subtitle_family"].format(given=given[0], partner=given[1]))
        return chart.title, ws["subtitle_family_noname"]

    def surnames(self, dchart: Optional[DescendantChart]) -> str:
        if self.kind == "bowtie":                       # the two families on the sheet, not the partner's
            both = [self.chart.surname, self.chart.line_surnames.get("b", "")]
            return " / ".join(dict.fromkeys(name.upper() for name in both if name))
        if self.couple is None:
            card = dchart.root_partner if dchart is not None else None
            return footer_surnames(self.chart, card.surname if card is not None and card.person_id else "")
        names: List[str] = []
        for pid in self.roots:
            row = self.tree.row(pid) or {}
            name = "" if is_withheld(row) else str(row["surname"] or "").upper()
            if name and name not in names:
                names.append(name)
        return " / ".join(names)

    def descendants_of_the_couple(self) -> Set[str]:
        """Everyone recorded below this marriage whom the chart may draw."""
        if self.all_below is not None:
            return self.all_below
        found: Set[str] = set()
        for kid in self.tree.children.get(self.pair[0], set()) & self.tree.children.get(self.pair[1] or "", set()):
            if not is_withheld(self.tree.row(kid) or {}):
                found |= {kid} | _descendants(self.tree, kid, self.shared)
        self.all_below = found
        return found

    def repeat_notes(self, kinds: Set[str], build: _Builder) -> List[str]:
        """What the open dots and the printed numbers mean."""
        s, cs, ws, chart = strings(self.locale), chart_strings(self.locale), wing_strings(self.locale), self.chart
        out = [s["open"]] if kinds & {"repeat", "unknown"} else []
        if build.refs:
            out.append(cs["numbers_book"].format(prefix=chart.prefix) if chart.numbering == "book"
                       else cs["numbers_chart"] if self.couple is not None
                       else ws["numbers_focus"].format(given=getattr(chart, "given", "") or chart.focus.name))
        return out

    def notes(self, shown: Sequence[Card], dchart: Optional[DescendantChart], build: _Builder, root: Node,
              below: Optional[Node]) -> List[str]:
        s, cs = strings(self.locale), chart_strings(self.locale)
        kinds = {e.kind for e in build.entries.values()}
        nodes = list(root.walk()) + (list(below.walk()) if below else [])
        out = [s["dashed"]] if any(n.dashed for n in nodes) else []
        out += self.repeat_notes(kinds, build)
        unions = []
        if dchart is not None and any(c.kind == "repeat" or c.show_number for c in dchart.cards()[2:]):
            out.append(desc_strings(self.locale)["numbers"])
        if self.couple is not None:
            for side, pid in zip(("a", "b"), self.roots):
                for name, year, n in self.couple.other_unions.get(side, []):
                    text = cs["also_married"].format(name=name) + (f" {year}" if year else "")
                    text += " \u00b7 " + children_label(n, self.locale) if n else ""
                    given = self.given(pid)
                    unions.append(f"{given}: {text}" if given else text)
        if self.shared:
            if self.kind != "bowtie":
                # Always, so that it does not tell whether anyone is.
                out.append(branch_strings(self.locale)["shared"])
        else:
            named = {p.person_id for e in build.entries.values() for p in (e, *e.partners) if p.person_id}
            out += privacy_notes(self.locale, "withheld" in kinds, self.name_living, bool(self.living(named)))
        beyond: Set[str] = set()
        # A shared sheet counts on from the people it draws at the edge. Counting through a slot it leaves out would tell
        # a living parent, whose ancestors may be named, from an unknown one.
        for pid in [c.person_id for c in shown if c.more and c.person_id] if self.shared else self.roots:
            beyond |= self.tree.ancestors(pid, skip_withheld=self.shared)
        if self.kind != "bowtie":
            beyond |= self.descendants_of_the_couple()
        beyond -= build.drawn
        if beyond:
            out.append(_count(s, "beyond", len(beyond)))
        # Running text, so that the footer leaves the height to the drawing.
        return [text for text in (" ".join(out), "; ".join(unions)) if text]


def _depths(up: int, down: int, fixed: bool) -> List[Tuple[int, int]]:
    """The depths to try: one generation less at a time, ancestors before descendants, and the children to the last."""
    ups = [up] if fixed else list(range(up, 0, -1)) or [0]
    pairs = [(u, d) for u in ups for d in range(down, 0, -1)]
    pairs.sort(key=lambda p: (up - p[0] + down - p[1], down - p[1]))
    return pairs + [(u, 0) for u in ups]


def layout_organic(con: sqlite3.Connection, kind: str, person: str, shape: str, partner: Optional[str] = None,
                   layout: str = "poster", generations: Optional[int] = None, descendants: Optional[int] = None,
                   theme: Optional[str] = None, locale: Optional[str] = None, audience: str = "private",
                   name_living: bool = False) -> Sheet:
    """Lay one organic variant out at final size, as deep as every name has a place. An explicit `generations` that
    does not fit raises ChartDoesNotFit; the descendants then lose generations, as on the boxed charts."""
    want = generations or (5 if kind == "couple" and layout == "page" else _MOST[kind])
    want_down = descendants or (3 if kind == "family-bowtie" else 1)
    # The children alone say nothing about the depth below them, and measuring it walks the whole tree.
    selection = _Selection(con, kind, person, partner, shape, want, want_down, locale, audience,
                           measure=kind != "couple" or descendants is not None, name_living=name_living)
    return _lay_out(selection, layout, theme, generations is not None, (want, want_down), {}, {})


@explains_signs
def _lay_out(selection: _Selection, layout: str, theme: Optional[str], exact: bool, wanted: Tuple[int, int],
             fits: Dict[Tuple[int, int, PlateFormat, float, bool], Optional[_Attempt]],
             best: Dict[_Attempt, _Attempt]) -> Sheet:
    """Share the search results between footer passes, then release them when this drawing is done."""
    kind, shape, audience = selection.kind, selection.shape, selection.audience
    up, down = selection.depth_up, selection.depth_down
    fmt, scale = _format(layout)
    floor = f"{fmt.min_pt * scale:g}"
    for u, d in _depths(up, down, exact):
        family, facts = selection.family(u, d)
        free_cache: Dict[Any, Free] = {}

        def fit(size: PlateFormat, growing: bool = False) -> Optional[_Attempt]:
            # A legend often fits on the existing caption line. Only a change in the room
            # between the rules can change which names fit, even at depths we gave up on.
            try:
                _, body = _frame(family, size, theme)
            except Fit:
                return None
            key = (u, d, size, body.h, growing)
            if key not in fits:
                fits[key] = _fit(family, size, theme, shape, patient=exact and not growing,
                                 attempts=6 if growing else None, free_cache=free_cache)
            return fits[key]

        made = fit(fmt)
        if made is None:
            continue
        for growth in _GROWTH[1:] if kind == "couple" and layout != "page" else ():
            larger, larger_scale = _format(layout, growth)
            grown = fit(larger, growing=True)
            if grown is None:
                break
            made, fmt, scale = grown, larger, larger_scale
        if made not in best:
            best[made] = _with_more_years(made, family, fmt, theme, shape, free_cache)
        made = best[made]
        chart = selection.chart
        warnings = list(chart.warnings)
        for drawn, asked, what in ((u, up, "ancestor generations"), (d, down, "generations of descendants")):
            if drawn < asked:
                warnings.append(f"Showing {drawn} of the {asked} {what} so that everyone has a name of at least "
                                f"{floor} pt.")
        laid_out = made.plate.page()
        frame, _ = _frame(family, fmt, theme)
        # Equal body heights put the footer's gold rule at the same position, so only its text needs replacing.
        laid_out.texts = frame.texts + laid_out.texts[made.frame_texts:]
        page = laid_out if scale == 1.0 else _printed(laid_out, scale)
        sheet = Sheet(layout, [page], (round(page.trim_w), round(page.trim_h)), fmt.bleed, u,
                      min(t.size_pt for t in page.texts),
                      PlateChart(family.header[0], selection.locale, chart.project_name, audience), _fonts(theme),
                      warnings + small_tree_warnings(fmt, [laid_out]))
        entries = family.entries.values()
        sheet.unnamed = made.unnamed
        sheet.years_left_out = len(_without_years(made))
        sheet.placed = made.names if scale == 1.0 else [_printed_name(n, scale) for n in made.names]
        sheet.descendant_generations = d
        sheet.requested = wanted
        sheet.continued = facts["continued"]
        sheet.selection, sheet.descendants = selection, facts["dchart"]
        sheet.shown = {p.person_id for p in [*entries, *made.printed] if p.person_id}
        sheet.names = [p.name for p in [*entries, *made.printed] if p.person_id]
        return sheet
    raise ChartDoesNotFit(f"{up} ancestor generations do not fit the {layout} {kind} ({shape}) with a name of at least "
                          f"{floor} pt for everyone. Use fewer --generations"
                          + (" or the poster layout." if layout == "page" else "."))


def render_organic(con: sqlite3.Connection, out_path: str, kind: str, person: str, partner: Optional[str],
                   layout: str, generations: Optional[int], descendants: Optional[int], shape: str, audience: str,
                   theme: Optional[str], locale: Optional[str], report: Dict[str, Any],
                   name_living: bool = False) -> Dict[str, Any]:
    """Lay out and write one organic variant, and fill in the catalogue's report."""
    from .couple_render import write_chart

    sheet = layout_organic(con, kind, person, shape, partner, layout, generations, descendants, theme, locale, audience,
                           name_living)
    return report_organic(con, sheet, shape, audience, report, name_living,
                          lambda check: write_chart(sheet, out_path, theme=theme, check=check))


def report_organic(con: sqlite3.Connection, sheet: Sheet, shape: str, audience: str, report: Dict[str, Any],
                   name_living: bool, write: Callable[[Any], Dict[str, Optional[str]]],
                   also_withheld: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """Let `write` write the sheet, with the check a shared chart has to pass, and fill in the report. `also_withheld`
    are people the check has to look for beyond those of this sheet."""
    from .chart_plate import clearance_check
    from .charts import _merge_people, _privacy

    selection, dchart = sheet.selection, sheet.descendants
    chart = selection.chart
    withheld = _merge_people(chart.withheld_people, dchart.withheld_people if dchart is not None else [])
    privacy = _privacy(con, withheld)
    privacy["unnamed_parents_hidden"] = chart.privacy.get("unnamed_parents_hidden", 0)
    published = list(sheet.names)
    if selection.couple is not None:
        published += [name for unions in selection.couple.other_unions.values() for name, _, _ in unions]
    check = clearance_check(_merge_people(withheld, also_withheld), published, selection.locale) \
        if audience == "shared" else None
    paths = write(check)
    recorded, extra, cycles = dict(selection.recorded), {}, list(getattr(chart, "cycles", []))
    if dchart is not None:
        if selection.measure:
            recorded["descendants"] = dchart.recorded_generations
        extra = {"descendant_generations": sheet.descendant_generations,
                 "requested_descendant_generations": sheet.requested[1], "merged_unions": dchart.merged_unions}
        cycles += [c for c in dchart.cycles if c not in cycles]
    report.update({
        "path": paths["pdf"] or paths["html"], "html_path": paths["html"], "pdf_path": paths["pdf"],
        "variant": shape, "generations": sheet.generations, "requested_generations": sheet.requested[0],
        "recorded_generations": recorded, "numbering": chart.numbering, **extra,
        "audience": audience, "clearance": [] if audience == "shared" else None,
        "people_shown": len(sheet.shown), "continued": sheet.continued, "withheld": privacy["withheld"],
        "privacy": privacy, "warnings": list(sheet.warnings), "min_pt": round(sheet.min_pt, 2),
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages),
                  "pdf": paths["pdf"]},
        "cycles": cycles,
    })
    if name_living:
        report_living(report, selection.living(sheet.shown))
    return report
