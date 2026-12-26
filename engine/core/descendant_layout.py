"""Descendant views on the shared plate: the descendant tree (with continuation sheets) and the couple chart extended
with descendants.

One row per generation. A drawn person stands beside their partners: one partner to the right, two partners on
either side in marriage order, more partners to the right in order. Each union's children hang from that union,
and every subtree gets the width it needs, so uneven sibling subtrees never overlap. The plate chooses the
largest name size and widest cards that fit, then narrower cards, then smaller type down to the format's minimum,
and only then fewer generations. With continuation sheets a subtree that does not fit is cut at a generation
boundary and drawn on a later sheet of the same PDF, with the same d'Aboville numbers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .chart_plate import (PLATE_FORMATS, WIDTH_FACTORS, Fit, Plate, PlateFormat, Row, branch_color, branch_side,
                          detail_pt, em, small_tree_warnings)
from .chart_text import line_height_mm
from .couple_chart import Card, ChartDoesNotFit, CoupleChart, chart_strings, generations_label, living_shown, privacy_notes
from .couple_layout import EPS, Box, Line, Page, Sheet, _fonts, drawn_depth
from .descendants import DCard, DescendantChart, DNode
from .year_text import explains_signs, narrow_years, year_rows

_WORDS = re.compile(r"\S+?-(?=\S)|\S+")   # the units chart_text.wrap breaks between

DESC_STRINGS: Dict[str, Dict[str, str]] = {
    "cs": {
        "caption_extended": "Rodiče obou partnerů a {gens} potomků",
        "caption_extended_none": "Rodiče obou partnerů",
        "caption_tree": "Potomci páru \u00b7 {gens}",
        "caption_person": "Potomci ze všech svazků \u00b7 {gens}",
        "subtitle_tree": "Potomci ze sňatku roku {year}",
        "subtitle_tree_noyear": "Potomci páru",
        "subtitle_person": "Potomci ze všech svazků",
        "numbers": "Čísla d\u2019Aboville počítají od páru (1): jeho děti jsou 1.1, 1.2 a tak dál.",
        "numbers_person": "Čísla d\u2019Aboville počítají od první osoby (1): její děti jsou 1.1, 1.2 a tak dál.",
        "continued_on": "pokračuje na listu {n}",
        "continued_from": "pokračování z listu {n}",
        "sheet": "list {n} z {total}",
        "see_tree": "Další potomky ukáže graf potomků: {refs}.",
        "cut": "Linie se značkou +N pokračují za okraj listu: {refs}.",
        "branch": "Větev \u2013 {name}",
        "family": "Rodina {surname}",
        "family_2": "Rodiny {a} a {b}",
    },
    "fr": {
        "caption_extended": "Les parents de chaque époux et {gens} de descendants",
        "caption_extended_none": "Les parents de chaque époux",
        "caption_tree": "Descendance du couple \u00b7 {gens}",
        "caption_person": "Descendance de toutes ses unions \u00b7 {gens}",
        "subtitle_tree": "Descendance issue du mariage de {year}",
        "subtitle_tree_noyear": "Descendance du couple",
        "subtitle_person": "Descendance de toutes ses unions",
        "numbers": "Numéros d\u2019Aboville comptés depuis le couple (1)\u00a0: ses enfants sont 1.1, 1.2, etc.",
        "numbers_person": "Numéros d\u2019Aboville comptés depuis la première personne (1)\u00a0: ses enfants sont "
                          "1.1, 1.2, etc.",
        "continued_on": "suite sur la feuille {n}",
        "continued_from": "suite de la feuille {n}",
        "sheet": "feuille {n} sur {total}",
        "see_tree": "Un tableau de descendance montre la suite\u00a0: {refs}.",
        "cut": "Les lignes marquées +N continuent au-delà de la feuille\u00a0: {refs}.",
        "branch": "Branche de {name}",
        "branch_elided": "Branche d\u2019{name}",
        "family": "Famille {surname}",
        "family_2": "Familles {a} et {b}",
    },
    "en": {
        "caption_extended": "Each partner\u2019s parents and {gens} of descendants",
        "caption_extended_none": "Each partner\u2019s parents",
        "caption_tree": "Descendants of the couple \u00b7 {gens}",
        "caption_person": "Descendants from every union \u00b7 {gens}",
        "subtitle_tree": "Descendants of the {year} marriage",
        "subtitle_tree_noyear": "Descendants of the couple",
        "subtitle_person": "Descendants from every union",
        "numbers": "d\u2019Aboville numbers count from the couple (1): their children are 1.1, 1.2 and so on.",
        "numbers_person": "d\u2019Aboville numbers count from the first person (1): their children are 1.1, 1.2 "
                          "and so on.",
        "continued_on": "continued on sheet {n}",
        "continued_from": "continued from sheet {n}",
        "sheet": "sheet {n} of {total}",
        "see_tree": "A descendant chart continues these lines: {refs}.",
        "cut": "Lines marked +N continue beyond this sheet: {refs}.",
        "branch": "Branch of {name}",
        "family": "The {surname} family",
        "family_2": "The {a} and {b} families",
    },
}


def desc_strings(locale: str) -> Dict[str, str]:
    return DESC_STRINGS.get((locale or "en").lower().split("-")[0], DESC_STRINGS["en"])


_ELIDE = set("AEIOUYHÀÂÄÆÉÈÊËÎÏÔÖŒÙÛÜŸ")


def branch_text(given: str, locale: str) -> str:
    """The branch label for a child of the root couple. French elides "de" before a vowel or a mute h (given names
    with an h are read as mute), as in "Branche d’Hélène"."""
    s = desc_strings(locale)
    if "branch_elided" in s and given[:1].upper() in _ELIDE:
        return s["branch_elided"].format(name=given)
    return s["branch"].format(name=given)


def family_text(surnames: Sequence[str], locale: str) -> Optional[str]:
    """A branch's closing family label from the surnames of its children, in order: one family or two, else None
    (a label naming only some families would mislead). Czech feminine forms count with a masculine form present."""
    s = desc_strings(locale)
    names: List[str] = []
    present = set(surnames)
    for name in surnames:
        if locale.startswith("cs"):
            if name.endswith("ová") and name[:-3] in present:
                name = name[:-3]
            elif name.endswith("á") and name[:-1] + "ý" in present:
                name = name[:-1] + "ý"
        if name and name not in names:
            names.append(name)
    if len(names) == 1:
        return s["family"].format(surname=names[0])
    if len(names) == 2:
        return s["family_2"].format(a=names[0], b=names[1])
    return None


@dataclass
class _Params:
    name_pt: float
    det_pt: float
    cw: float
    pad: float
    ug: float           # between partners
    sg: float           # between siblings
    gg: float           # between union blocks and between subtrees
    rg: float           # between generation rows
    col: float          # between ancestor columns
    max_lines: int
    places: bool


@dataclass
class PlateChart:
    """What couple_render needs from a chart: the HTML title and language."""

    title: str
    locale: str
    project_name: str = ""
    audience: str = "private"


@dataclass
class _Ctx:
    chart: DescendantChart
    fmt: PlateFormat
    fonts: Dict[str, str]
    extended: Optional[CoupleChart] = None
    marks: Dict[int, List[str]] = field(default_factory=dict)     # id(card) -> extra accent lines
    numbered: set = field(default_factory=set)                    # id(card) whose number prints


def _beyond(node: DNode) -> int:
    """Drawn-tree descendants below `node` plus those beyond the selection's depth."""
    total = node.hidden
    for u in node.unions:
        for c in u.children:
            if c.card.kind == "descendant":
                total += 1 + _beyond(c)
    return total


def _has_children(node: DNode) -> bool:
    return any(u.children for u in node.unions)


def _cut_nodes(roots: Sequence[DNode], depth: int) -> List[DNode]:
    out: List[DNode] = []

    def visit(n: DNode, g: int) -> None:
        if g == depth:
            if _has_children(n) or n.hidden:
                out.append(n)
            return
        for u in n.unions:
            for c in u.children:
                visit(c, g + 1)

    for r in roots:
        visit(r, 0)
    return out


def _arrangement(node: DNode) -> List[Tuple[DCard, Optional[int]]]:
    """Cards in the person's row, left to right, with the union each partner belongs to (None for the person)."""
    partnered = [i for i, u in enumerate(node.unions) if u.partner is not None]
    me: Tuple[DCard, Optional[int]] = (node.card, None)
    if not partnered:
        return [me]
    if len(partnered) == 2:
        a, b = partnered
        return [(node.unions[a].partner, a), me, (node.unions[b].partner, b)]   # type: ignore[list-item]
    return [me] + [(node.unions[i].partner, i) for i in partnered]               # type: ignore[misc]


class _Composer:
    """Measures and draws a forest of descendant subtrees on one plate page."""

    def __init__(self, ctx: _Ctx, roots: Sequence[DNode], depth: int, p: _Params, first: bool,
                 header: Tuple[str, str], footer: Tuple[str, str, List[str]]):
        self.ctx, self.roots, self.depth, self.p, self.first = ctx, list(roots), depth, p, first
        self.fmt = ctx.fmt
        self.plate = Plate(ctx.fmt, ctx.fonts)
        self.s = desc_strings(ctx.chart.locale)
        self.cs = chart_strings(ctx.chart.locale)
        self.header_text, self.footer_text = header, footer
        self.labels = first and ctx.extended is None   # branch and family labels on the tree's first sheet
        self.memo: Dict[int, Tuple[float, float, float]] = {}
        self.self_box: Dict[int, Box] = {}

    # Cards ------------------------------------------------------------------------------------------------------

    def rows(self, card: Any, ancestor: bool = False) -> List[Row]:
        p, plate = self.p, self.plate
        inner = p.cw - 2 * p.pad - plate.bar_width(p.cw)
        name_style, name_color = "regular", "ink"
        kind = card.kind
        if kind in ("root", "partner") and not ancestor and getattr(card, "gen", 1) == 0:
            name_style = "bold"
        if kind in ("withheld", "unrecorded", "unknown", "unnamed"):
            name_style, name_color = "italic", "ink-soft"
        if kind == "blank":
            return []
        lines = plate.wrap(card.name, "serif", p.name_pt, inner, name_style, p.max_lines) if card.name else []
        if lines is None:
            raise Fit()
        out: List[Row] = [("serif", p.name_pt, name_style, name_color, line) for line in lines]
        if card.years:
            out += [("sans", p.det_pt, "regular", "ink-soft", years)
                    for years in year_rows(card.years, lambda t: plate.measure(t, "sans", p.det_pt), inner)]
        if p.places and getattr(card, "place", "") and \
                plate.measure(card.place, "sans", p.det_pt) <= inner:
            out.append(("sans", p.det_pt, "regular", "ink-soft", card.place))
        if ancestor:
            if kind == "repeat":
                out.append(("sans", p.det_pt, "regular", "accent",
                            self.cs["repeat"].format(ref=f"{self.ctx.extended.prefix}\u00a0{card.repeat_of}")))
            elif card.paths > 1 and card.number is not None:
                out.append(("sans", p.det_pt, "regular", "accent", f"{self.ctx.extended.prefix}\u00a0{card.number}"))
            return out
        if kind == "repeat":
            out.append(("sans", p.det_pt, "regular", "accent", self.cs["repeat"].format(ref=card.repeat_of)))
        elif card.number and (card.show_number or id(card) in self.ctx.numbered):
            out.append(("sans", p.det_pt, "regular", "accent", card.number))
        for font, size, style, _, text in out[len(lines):]:
            if plate.measure(text, font, size, style) > inner:
                raise Fit()
        for extra in self.ctx.marks.get(id(card), []):
            wrapped = plate.wrap(extra, "sans", p.det_pt, inner, max_lines=2)
            if wrapped is None:
                raise Fit()
            out += [("sans", p.det_pt, "regular", "accent", line) for line in wrapped]
        return out

    def shape_kind(self, card: Any) -> Tuple[str, str, str]:
        """(shape kind, bar side, fill) for couple_render."""
        kind = card.kind
        side = branch_side(getattr(card, "branch", -1))
        if kind == "root":
            return "partner", side, "paper-deep"
        if kind == "descendant":
            return "person", side, "paper"
        if kind == "partner":
            return "person", "", "paper"
        if kind == "withheld":
            return "withheld", side if card.gen and card.branch >= 0 else "", "paper-deep"
        if kind == "repeat":
            return "repeat", side, "paper"
        return "unknown", "", "paper"

    # Measuring --------------------------------------------------------------------------------------------------

    def shown(self, node: DNode, g: int) -> List[List[DNode]]:
        return [u.children for u in node.unions] if g < self.depth else [[] for _ in node.unions]

    def width(self, node: DNode, g: int) -> float:
        p = self.p
        n = len(_arrangement(node))
        row = n * p.cw + (n - 1) * p.ug
        blocks = []
        for kids in self.shown(node, g):
            if kids:
                blocks.append(sum(self.width(c, g + 1) for c in kids) + p.sg * (len(kids) - 1))
        band = sum(blocks) + p.gg * max(len(blocks) - 1, 0)
        w = max(row, band)
        self.memo[id(node)] = (w, row, band)
        return w

    def cards_drawn(self) -> List[Any]:
        out: List[Any] = []

        def visit(n: DNode, g: int) -> None:
            out.extend(c for c, _ in _arrangement(n))
            for u, kids in zip(n.unions, self.shown(n, g)):
                for c in kids:
                    visit(c, g + 1)

        for r in self.roots:
            visit(r, 0)
        return out

    # Drawing ----------------------------------------------------------------------------------------------------

    def build(self) -> Page:
        p, f, plate = self.p, self.fmt, self.plate
        title, subtitle = self.header_text
        caption, surnames, notes = self.footer_text
        body_top = plate.header(title, subtitle)
        body_bottom = plate.footer(caption, surnames, notes)
        safe = plate.safe
        widths = [self.width(r, 0) for r in self.roots]
        total_w = sum(widths) + p.gg * (len(widths) - 1)
        if total_w > safe.w + EPS:
            raise Fit()
        cards = self.cards_drawn()
        anc = self.ctx.extended.ancestors if self.ctx.extended is not None and self.first else []
        all_rows = [self.rows(c) for c in cards] + [self.rows(c, ancestor=True) for c in anc]
        ch = max(sum(line_height_mm(r[1]) for r in rows) for rows in all_rows if rows) + 2 * p.pad
        self.ch = ch
        # Ancestor columns beside the couple (extended couple only).
        anc_extent = 0.0
        if anc:
            anc_extent = self.ancestor_extent(anc, ch)
        row0 = max(ch, anc_extent)
        deepest = max(self.max_gen(r, 0) for r in self.roots)
        label_h = line_height_mm(self.label_pt()) + em(p.name_pt) * 0.5 if self.labels else 0.0
        family_h = line_height_mm(self.family_pt()) + em(p.name_pt) * 0.6 if self.labels else 0.0
        natural = row0 + deepest * (ch + p.rg) + (label_h if deepest else 0) + (family_h if deepest else 0)
        body = body_bottom - body_top
        if natural > body + EPS:
            raise Fit()
        extra = body - natural
        rg = p.rg + (min(extra / deepest, p.rg * 2.0) if deepest else 0)
        natural = row0 + deepest * (ch + rg) + (label_h if deepest else 0) + (family_h if deepest else 0)
        top = body_top + (body - natural) / 2
        self.row_top = [top]
        self.row_h = [row0]
        for g in range(1, deepest + 1):
            self.row_top.append(self.row_top[-1] + self.row_h[-1] + rg + (label_h if g == 1 else 0))
            self.row_h.append(ch)
        self.rg_used = rg
        self.label_h = label_h
        x = safe.x + (safe.w - total_w) / 2
        for r, w in zip(self.roots, widths):
            self.place(r, x, 0)
            x += w + p.gg
        if anc:
            self.ancestors(anc, ch)
        if self.labels and deepest:
            self.family_labels(self.row_top[deepest] + ch + em(p.name_pt) * 0.6)
        return plate.page()

    def label_pt(self) -> float:
        return max(self.fmt.min_pt, round(self.p.name_pt * 0.6, 2))

    def family_pt(self) -> float:
        return max(self.fmt.min_pt, round(self.p.name_pt * 1.15, 2))

    def max_gen(self, node: DNode, g: int) -> int:
        kids = [c for ks in self.shown(node, g) for c in ks]
        return max((self.max_gen(c, g + 1) for c in kids), default=g)

    def place(self, node: DNode, left: float, g: int) -> None:
        p, plate = self.p, self.plate
        w, row, band = self.memo[id(node)]
        row_left = left + (w - row) / 2
        band_left = left + (w - band) / 2
        top, h = self.row_top[g], self.row_h[g]
        y = top + (h - self.ch) / 2
        mid = y + self.ch / 2
        arr = _arrangement(node)
        boxes: List[Box] = []
        for i, (card, _) in enumerate(arr):
            box = Box(row_left + i * (p.cw + p.ug), y, p.cw, self.ch)
            boxes.append(box)
            kind, side, fill = self.shape_kind(card)
            plate.card(box, self.rows(card), kind, side, card, fill)
        me = next(i for i, (_, u) in enumerate(arr) if u is None)
        self.self_box[id(node)] = boxes[me]
        starts: Dict[int, Tuple[float, float]] = {}
        size = max(self.fmt.min_pt, round(p.name_pt * 1.1, 2))
        lanes = [j for j, (_, ui) in enumerate(arr) if ui is not None and abs(j - me) > 1]
        for j, (card, ui) in enumerate(arr):
            if ui is None or j in lanes:
                continue
            a, b = (j - 1, j) if j > me else (j, j + 1)
            starts[ui] = plate.union_mark(boxes[a].right, boxes[b].x, mid, size)
        if lanes:
            self.union_lanes(boxes, me, lanes, arr, starts, size)
        blocks = []
        for ui, (u, kids) in enumerate(zip(node.unions, self.shown(node, g))):
            if not kids:
                continue
            start = starts.get(ui, (boxes[me].x + boxes[me].w / 2, boxes[me].bottom))
            blocks.append((start, kids))
        blocks.sort(key=lambda b: b[0][0])
        x = band_left
        color = "gold" if g == 0 and node.card.kind == "root" else branch_color(node.card.branch)
        placed = []
        for start, kids in blocks:
            targets = []
            for c in kids:
                cw = self.memo[id(c)][0]
                self.place(c, x, g + 1)
                cb = self.self_box[id(c)]
                targets.append((cb.x + cb.w / 2, cb.y))
                x += cw + p.sg
            x += p.gg - p.sg
            xs = [tx for tx, _ in targets] + [start[0]]
            placed.append((start, kids, targets, (min(xs), max(xs))))
        # A union whose drop would cross another union's bar gets the higher bar, so no line crosses a bar.
        order = sorted(range(len(placed)), key=lambda i: -sum(
            1 for j, other in enumerate(placed) if j != i and other[3][0] < placed[i][0][0] < other[3][1]))
        for level, i in enumerate(order):
            start, kids, targets, _ = placed[i]
            bar_y = top + h + self.rg_used * (0.4 + 0.3 * level / max(len(placed), 1))
            plate.descent(start, bar_y, targets, color)
            if g == 0 and self.labels:
                for c, (tx, ty) in zip(kids, targets):
                    self.branch_label(c, tx, ty)

    def union_lanes(self, boxes: List[Box], me: int, lanes: List[int], arr, starts, size: float) -> None:
        """Third and later partners stand to the right, past the first partner. Each is joined to the person by its
        own dashed lane above the row, with its own "×": a farther partner takes a higher lane that leaves the
        person's card nearer its centre, so no two lanes cross. That union's children hang from the partner."""
        p, plate, f = self.p, self.plate, self.fmt
        person = boxes[me]
        top = person.y
        step = min(em(p.name_pt) * 0.32, self.rg_used * 0.3 / (len(lanes) + 0.5))
        w = plate.measure("\u00d7", "sans", size)
        gap = em(size) * 0.25
        for t, j in enumerate(lanes, start=1):
            partner = boxes[j]
            x0 = person.right - (person.w / 2) * t / (len(lanes) + 1)
            y = top - step * t
            px = partner.x + partner.w / 2
            cx = partner.x - p.ug / 2
            lh = line_height_mm(size)
            plate.add_text("\u00d7", cx, y - lh / 2, "sans", size, "gold", anchor="middle")
            plate.lines.append(Line([(x0, top), (x0, y), (cx - w / 2 - gap, y)], "gold", f.line_pt, dashed=True))
            plate.lines.append(Line([(cx + w / 2 + gap, y), (px, y), (px, top)], "gold", f.line_pt, dashed=True))
            starts[arr[j][1]] = (px, partner.bottom)

    def branch_label(self, node: DNode, drop_x: float, card_top: float) -> None:
        card = node.card
        if card.kind != "descendant":
            return
        name = card.given.split()[0] if card.given else card.name
        text = branch_text(name, self.ctx.chart.locale).upper()
        size = self.label_pt()
        tracking = size * 0.035
        w = self.plate.measure(text, "sans", size, "bold", tracking)
        node_left = self._node_left(node)
        node_right = node_left + self.memo[id(node)][0]
        gap = em(size) * 0.8
        y = card_top - line_height_mm(size) - em(self.p.name_pt) * 0.25
        h = line_height_mm(size)
        for x in (drop_x + gap, drop_x - gap - w):
            box = Box(x, y, w, h)
            if x < node_left - EPS or x + w > node_right + EPS or any(box.overlaps(t.box) for t in self.plate.texts):
                continue
            self.plate.add_text(text, x, y, "sans", size, branch_color(card.branch), "bold", tracking=tracking)
            return

    def _node_left(self, node: DNode) -> float:
        w, row, _ = self.memo[id(node)]
        arr = _arrangement(node)
        me = next(i for i, (_, u) in enumerate(arr) if u is None)
        row_left = self.self_box[id(node)].x - me * (self.p.cw + self.p.ug)
        return row_left - (w - row) / 2

    def family_labels(self, y: float) -> None:
        for root in self.roots:
            for u in root.unions:
                for c in u.children:
                    if c.card.kind != "descendant" or id(c) not in self.self_box:
                        continue
                    # The surnames of the branch root's drawn children name the families of the branch.
                    names = [k.card.surname for ku in c.unions for k in ku.children
                             if k.card.kind == "descendant" and k.card.surname and id(k) in self.self_box]
                    text = family_text(names, self.ctx.chart.locale)
                    if text is None:
                        continue
                    size = self.family_pt()
                    w = self.plate.measure(text, "serif", size, "italic")
                    left = self._node_left(c)
                    width = self.memo[id(c)][0]
                    if w > width:
                        continue
                    self.plate.add_text(text, left + width / 2, y, "serif", size, branch_color(c.card.branch),
                                        "italic", "middle")

    # Ancestors of the extended couple ---------------------------------------------------------------------------

    def ancestor_extent(self, anc: Sequence[Card], ch: float) -> float:
        vg = em(self.p.name_pt) * 0.7
        best = 0.0
        for side, root in (("a", 2), ("b", 3)):
            cards = {c.pos: c for c in anc if c.side == side}

            def ext(pos: int) -> float:
                ps = [q for q in (2 * pos, 2 * pos + 1) if q in cards]
                inner = sum(ext(q) for q in ps) + vg * max(len(ps) - 1, 0)
                return max(ch if pos in cards else 0.0, inner)

            best = max(best, ext(root))
        return best

    def ancestors(self, anc: Sequence[Card], ch: float) -> None:
        p, plate = self.p, self.plate
        vg = em(p.name_pt) * 0.7
        root_node = self.roots[0]
        arr = _arrangement(root_node)
        first_box = self.self_box[id(root_node)]
        partner_boxes = [Box(first_box.x + i * (p.cw + p.ug), first_box.y, p.cw, ch) for i in range(len(arr))]
        mid = first_box.y + ch / 2
        for side, root, pbox in (("a", 2, partner_boxes[0]), ("b", 3, partner_boxes[-1])):
            cards = {c.pos: c for c in anc if c.side == side}
            ext: Dict[int, float] = {}

            def measure(pos: int) -> float:
                ps = [q for q in (2 * pos, 2 * pos + 1) if q in cards]
                inner = sum(measure(q) for q in ps) + vg * max(len(ps) - 1, 0)
                ext[pos] = max(ch if pos in cards else 0.0, inner)
                return ext[pos]

            measure(root)
            centers: Dict[int, float] = {root: mid}

            def place(pos: int, top: float) -> None:
                ps = [q for q in (2 * pos, 2 * pos + 1) if q in cards]
                inner = sum(ext[q] for q in ps) + vg * max(len(ps) - 1, 0)
                y = top + (ext[pos] - inner) / 2
                for q in ps:
                    centers[q] = y + ext[q] / 2
                    place(q, y)
                    y += ext[q] + vg

            place(root, mid - ext[root] / 2)
            boxes: Dict[int, Box] = {root: pbox}
            for pos, card in sorted(cards.items()):
                k = card.gen
                x = pbox.x - k * (p.cw + p.col) if side == "a" else pbox.right + p.col + (k - 1) * (p.cw + p.col)
                box = Box(x, centers[pos] - ch / 2, p.cw, ch)
                if not plate.safe.contains(box):
                    raise Fit()
                boxes[pos] = box
                kind = {"person": "person", "withheld": "withheld", "repeat": "repeat", "unnamed": "unnamed",
                        "blank": "blank"}.get(card.kind, "unknown")
                fill = "paper-deep" if kind == "withheld" else ("hatch" if kind == "unnamed" else "paper")
                plate.card(box, self.rows(card, ancestor=True), kind, side, card, fill)
            color = "accent" if side == "a" else "gold"
            for pos in [root] + sorted(cards):
                ps = [q for q in (2 * pos, 2 * pos + 1) if q in cards]
                if not ps:
                    continue
                b = boxes[pos]
                cy = mid if pos == root else b.y + b.h / 2
                edge = b.x if side == "a" else b.right
                mid_x = edge - p.col / 2 if side == "a" else edge + p.col / 2
                plate.bracket((edge, cy), mid_x, [((boxes[q].right if side == "a" else boxes[q].x), centers[q])
                                                  for q in ps], color)


# Search -----------------------------------------------------------------------------------------------------------


def _params(ctx: _Ctx, name_pt: float, cw: float) -> _Params:
    f = ctx.fmt
    e = em(name_pt)
    return _Params(name_pt=name_pt, det_pt=detail_pt(f, name_pt), cw=cw, pad=e * 0.42, ug=e * 2.6, sg=e * 1.1,
                   gg=e * 2.0, rg=e * 2.6, col=e * 1.8, max_lines=3 if name_pt <= f.min_pt + 0.6 else 2,
                   places=f.name == "poster")


def _natural_width(ctx: _Ctx, cards: Sequence[Any], name_pt: float) -> Tuple[float, float]:
    """(width with every name on one line, narrowest width that still fits the longest word and extras)."""
    plate = Plate(ctx.fmt, ctx.fonts)
    det = detail_pt(ctx.fmt, name_pt)
    pad = em(name_pt) * 0.42
    frame = 2 * pad + 1.6 + 0.8
    longest, word, extra = 0.0, 0.0, 0.0
    prefix = ctx.extended.prefix + "\u00a0" if ctx.extended is not None else ""
    for c in cards:
        style = "bold" if getattr(c, "kind", "") == "root" else "regular"
        if c.name:
            longest = max(longest, plate.measure(c.name, "serif", name_pt, style))
            word = max(word, max(plate.measure(w, "serif", name_pt, style) for w in _WORDS.findall(c.name)))
        if isinstance(c, DCard):
            ref = c.repeat_of or (c.number if c.show_number or id(c) in ctx.numbered else None)
            ref_text = f"= {ref}" if ref else ""
        else:
            ref = c.repeat_of or (c.number if c.paths > 1 else None)
            ref_text = f"= {prefix}{ref}" if ref else ""
        for text in (*narrow_years(c.years), ref_text):
            if text:
                extra = max(extra, plate.measure(text, "sans", det))
        if c.years:
            longest = max(longest, plate.measure(c.years, "sans", det))
        for text in ctx.marks.get(id(c), []):
            longest = max(longest, plate.measure(text, "sans", det))
            extra = max(extra, max(plate.measure(w, "sans", det) for w in text.split()))
    return max(longest, extra, word) + frame, max(word, extra) + frame


def _attempt(ctx: _Ctx, roots: Sequence[DNode], depth: int, first: bool, header, footer) -> Optional[Page]:
    probe = _Composer(ctx, roots, depth, _params(ctx, ctx.fmt.names_pt[0], 50), first, header, footer)
    cards = probe.cards_drawn() + (list(ctx.extended.ancestors) if ctx.extended is not None and first else [])
    for name_pt in ctx.fmt.sizes():
        natural, narrow = _natural_width(ctx, cards, name_pt)
        tried = set()
        for factor in WIDTH_FACTORS:
            cw = round(max(natural * factor, narrow), 2)
            if cw in tried:
                continue
            tried.add(cw)
            comp = _Composer(ctx, roots, depth, _params(ctx, name_pt, cw), first, header, footer)
            # Cheap width test before any text is measured.
            total = sum(comp.width(r, 0) for r in roots) + comp.p.gg * (len(roots) - 1)
            if total > ctx.fmt.width - 2 * ctx.fmt.margin + EPS:
                continue
            try:
                return comp.build()
            except Fit:
                continue
    return None


def _finish(ctx: _Ctx, pages: List[Page], generations: int, chart_like: Any, warnings: List[str]) -> Sheet:
    f = ctx.fmt
    min_pt = min(t.size_pt for p in pages for t in p.texts)
    return Sheet(f.name, pages, (int(f.width), int(f.height)), f.bleed, generations, min_pt, chart_like, ctx.fonts,
                 list(warnings) + small_tree_warnings(f, pages))


def _surnames(chart: DescendantChart) -> str:
    cards = [chart.root.card] + ([chart.root_partner] if chart.root_partner else [])
    names = [c.surname.upper() for c in cards if c.kind == "root" and c.surname]
    return " / ".join(names)


def _notes(ctx: _Ctx, cut_refs: List[str], see_tree: bool) -> List[str]:
    chart, s, cs = ctx.chart, desc_strings(ctx.chart.locale), chart_strings(ctx.chart.locale)
    out = []
    ext = ctx.extended
    if ext is not None and any(c.kind == "repeat" or c.paths > 1 for c in ext.ancestors):
        out.append(cs["numbers_book"].format(prefix=ext.prefix) if ext.numbering == "book" else cs["numbers_chart"])
    cards = chart.cards()
    if ctx.numbered or any(c.kind == "repeat" or c.show_number for c in cards):
        out.append(s["numbers_person"] if chart.root_partner is None else s["numbers"])
    if any(c.kind == "repeat" for c in cards) or (ext is not None and any(c.kind == "repeat" for c in ext.ancestors)):
        out.append(cs["repeat_note"])
    withheld = chart.privacy.get("withheld") or (ext is not None and ext.privacy.get("withheld"))
    if chart.audience != "shared":
        living = living_shown(chart, cards) or ext is not None and living_shown(ext, ext.cards())
        out += privacy_notes(chart.locale, bool(withheld), ext is not None and ext.name_living, bool(living))
    if cut_refs:
        refs = ", ".join(cut_refs[:12]) + (", \u2026" if len(cut_refs) > 12 else "")
        out.append((s["see_tree"] if see_tree else s["cut"]).format(refs=refs))
    return out


@explains_signs
def layout_descendants(chart: DescendantChart, layout: str = "poster", theme: Optional[str] = None,
                       auto: bool = True, continue_sheets: bool = False,
                       reselect: Optional[Callable[[int], DescendantChart]] = None) -> Sheet:
    """Lay the descendant tree out at final size. Without `continue_sheets` the sheet shows as many generations as
    fit (or exactly the chart's with `auto=False`, else ChartDoesNotFit). With it, subtrees that do not fit are cut
    at a generation boundary and continue on later sheets.

    `reselect(d)` returns the same selection limited to `d` generations. When the sheet keeps fewer generations
    than the chart has, the layout draws that selection instead, so every repeat card points to a full card on the
    sheet: a person whose first place is cut off is drawn in full where they do appear."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    ctx = _Ctx(chart, PLATE_FORMATS[layout], _fonts(theme))
    s = desc_strings(chart.locale)
    want = max(chart.generations, 0)
    loc = chart.locale
    if chart.root_partner is None:
        subtitle = s["subtitle_person"]
    else:
        subtitle = s["subtitle_tree"].format(year=chart.union_year) if chart.union_year else s["subtitle_tree_noyear"]
        if chart.union_place:
            subtitle += " \u00b7 " + chart.union_place
    surnames = _surnames(chart)

    def caption(gens: int) -> str:
        return s["caption_person" if chart.root_partner is None else "caption_tree"].format(
            gens=generations_label(gens + 1, loc))

    def header(sheet_no: int, total: int) -> Tuple[str, str]:
        if total > 1:
            return chart.title, subtitle + " \u00b7 " + s["sheet"].format(n=sheet_no, total=total)
        return chart.title, subtitle

    def mark_cuts(cuts: List[DNode], continued: bool) -> None:
        for n in cuts:
            ctx.numbered.add(id(n.card))
            if continued and _has_children(n):
                ctx.marks[id(n.card)] = [s["continued_on"].format(n=99)]
            else:
                ctx.marks[id(n.card)] = [chart_strings(loc)["more"].format(n=_beyond(n))]

    def fit(roots: List[DNode], first: bool, depths: Sequence[int], continued: bool, header_):
        for d in depths:
            ctx.marks, ctx.numbered = {}, set()
            for r in roots if not first else []:
                ctx.numbered.add(id(r.card))
                ctx.marks[id(r.card)] = [s["continued_from"].format(n=99)]
            cuts = _cut_nodes(roots, d)
            mark_cuts(cuts, continued)
            refs = [n.card.number or "" for n in cuts]
            footer = (caption(d if first else want), surnames, _notes(ctx, [] if continued else refs, False))
            page = _attempt(ctx, roots, d, first, header_, footer)
            if page is not None:
                return d, cuts, page
        return None

    depths = range(want, 0 if want else -1, -1) if auto or continue_sheets else [want]
    found = fit([chart.root], True, list(depths), continue_sheets, header(1, 1))
    if found is None:
        fitting = None
        if not auto:
            for d in range(want - 1, 0, -1):
                if fit([chart.root], True, [d], False, header(1, 1)):
                    fitting = d
                    break
        raise ChartDoesNotFit(
            f"{want} generations of descendants do not fit the {layout} at {ctx.fmt.min_pt} pt or larger. "
            + (f"It holds {fitting} here: use --generations {fitting}, " if fitting else "")
            + "use --continue to carry the rest on further sheets, or chart one branch from its own couple.")
    if not continue_sheets and reselect is not None and found[0] < want:
        for d in range(found[0], 0, -1):
            ctx.chart = reselect(d)
            got = fit([ctx.chart.root], True, [d], False, header(1, 1))
            if got is not None:
                found = got
                break
        else:
            raise ChartDoesNotFit(f"The descendants do not fit the {layout} at {ctx.fmt.min_pt} pt or larger. "
                                  "Use --continue or the poster layout.")
    depth1, cuts1, page1 = found
    warnings: List[str] = []
    if not continue_sheets:
        continued = [{"number": n.card.number, "name": n.card.name, "more": _beyond(n)} for n in cuts1]
        sheet = _finish(ctx, [page1], depth1, PlateChart(chart.title, loc, chart.project_name, chart.audience),
                        warnings + ([f"Showing {depth1} of the {want} generations of descendants so the type stays "
                                     f"at {ctx.fmt.min_pt} pt or larger."] if depth1 < want else []))
        sheet.continued = continued
        sheet.plan = [{"roots": ["1"], "generations": depth1}]
        return sheet

    # Continuation: plan which subtrees go on which sheet, then draw each sheet with the real sheet numbers.
    plan: List[Tuple[List[DNode], int, int]] = [([chart.root], depth1, 0)]   # (roots, depth, start generation)
    queue: List[Tuple[DNode, int, int]] = [(n, depth1, 0) for n in cuts1 if _has_children(n)]
    gen_of: Dict[int, int] = {id(n): depth1 for n in cuts1}
    while queue:
        node, _, _ = queue.pop(0)
        start = gen_of[id(node)]
        remaining = want - start
        got = fit([node], False, list(range(remaining, 0, -1)), True, header(2, 2))
        if got is None:
            raise ChartDoesNotFit(f"The children of {node.card.number} do not fit one {layout} sheet at "
                                  f"{ctx.fmt.min_pt} pt or larger. Use the poster layout.")
        d, cuts, _ = got
        roots = [node]
        # Pack further subtrees from the same generation beside it while they fit at that depth.
        while queue and gen_of[id(queue[0][0])] == start:
            trial = roots + [queue[0][0]]
            if fit(trial, False, [d], True, header(2, 2)) is None:
                break
            roots.append(queue.pop(0)[0])
        cuts = _cut_nodes(roots, d)
        for n in cuts:
            gen_of[id(n)] = start + d
        queue += [(n, d, start + d) for n in cuts if _has_children(n)]
        plan.append((roots, d, start))
    # Sheet numbers.
    sheet_of: Dict[int, int] = {}
    for i, (roots, _, _) in enumerate(plan):
        for r in roots:
            sheet_of[id(r)] = i + 1
    parent_sheet: Dict[int, int] = {}
    for i, (roots, d, _) in enumerate(plan):
        for n in _cut_nodes(roots, d):
            parent_sheet[id(n)] = i + 1
    total = len(plan)
    pages: List[Page] = []
    for i, (roots, d, start) in enumerate(plan):
        first = i == 0
        ctx.marks, ctx.numbered = {}, set()
        if not first:
            for r in roots:
                ctx.numbered.add(id(r.card))
                ctx.marks[id(r.card)] = [s["continued_from"].format(n=parent_sheet[id(r)])]
        for n in _cut_nodes(roots, d):
            ctx.numbered.add(id(n.card))
            if id(n) in sheet_of:
                ctx.marks[id(n.card)] = ctx.marks.get(id(n.card), []) + [
                    s["continued_on"].format(n=sheet_of[id(n)])]
            else:
                ctx.marks[id(n.card)] = ctx.marks.get(id(n.card), []) + [
                    chart_strings(loc)["more"].format(n=_beyond(n))]
        footer = (caption(want), surnames, _notes(ctx, [], False))
        page = _attempt(ctx, roots, d, first, header(i + 1, total), footer)
        if page is None:
            raise ChartDoesNotFit(f"Sheet {i + 1} no longer fits after numbering; use the poster layout.")
        pages.append(page)
    sheet = _finish(ctx, pages, want, PlateChart(chart.title, loc, chart.project_name, chart.audience), warnings)
    # Cut points no later sheet draws (their descendants lie beyond the selected generations) stay in the report.
    sheet.continued = [{"number": n.card.number, "name": n.card.name, "more": _beyond(n)}
                       for roots, d, _ in plan for n in _cut_nodes(roots, d) if id(n) not in sheet_of]
    sheet.plan = [{"roots": [r.card.number for r in roots], "generations": d} for roots, d, _ in plan]
    return sheet


@explains_signs
def layout_extended_couple(con: Any, partner_a: str, partner_b: Optional[str], layout: str = "poster",
                           descendants: int = 2, generations: int = 1, theme: Optional[str] = None,
                           locale: Optional[str] = None, audience: str = "private",
                           name_living: bool = False) -> Sheet:
    """The couple framed by each partner's parents (or `generations` of ancestors), with the union's descendants
    below for up to `descendants` generations. Keeps fewer descendant generations when they do not fit."""
    from .couple_chart import _Tree, build_couple_chart
    from .descendants import build_descendants, choose_partner

    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    if partner_b is None and audience == "shared":
        # Choose among publishable partners by publishable children only (the couple chart counts everyone).
        partner_b = choose_partner(_Tree(con), partner_a, shared=True)
        if partner_b is None:
            raise ValueError(f"{partner_a} has no publishable partner. Pass the partner explicitly.")
    couple = build_couple_chart(con, partner_a, partner_b, generations=generations, locale=locale,
                                audience=audience, name_living=name_living)
    left, right = couple.partner_ids
    chart = build_descendants(con, left, right, generations=descendants, locale=couple.locale, audience=audience,
                              keep_order=True, name_living=name_living)
    ctx = _Ctx(chart, PLATE_FORMATS[layout], _fonts(theme), extended=couple)
    s, cs = desc_strings(couple.locale), chart_strings(couple.locale)
    # The union's date and place come from the descendant selection, which reads a restricted marriage as unknown.
    bits = [chart.union_place, cs["union"].format(year=chart.union_year) if chart.union_year else ""]
    header = (couple.title, " \u00b7 ".join(b for b in bits if b))
    surnames = _surnames(chart)
    want = min(descendants, chart.generations) if chart.generations else 0
    for d in range(want, -1, -1):
        if 1 <= d < want:
            # Select again at the depth drawn, so repeat cards point to full cards on the sheet.
            chart = build_descendants(con, left, right, generations=d, locale=couple.locale, audience=audience,
                                      keep_order=True, name_living=name_living)
            ctx.chart = chart
        ctx.marks, ctx.numbered = {}, set()
        cuts = _cut_nodes([chart.root], d)
        for n in cuts:
            ctx.numbered.add(id(n.card))
            ctx.marks[id(n.card)] = [cs["more"].format(n=_beyond(n))]
        refs = [n.card.number or "" for n in cuts]
        caption = s["caption_extended"].format(gens=generations_label(d, couple.locale)) if d else \
            s["caption_extended_none"]
        footer = (caption, surnames,
                  _notes(ctx, refs, True))
        page = _attempt(ctx, [chart.root], d, True, header, footer)
        if page is None:
            continue
        warnings = list(couple.warnings)
        if d < want:
            warnings.append(f"Showing {d} of the {want} requested generations of descendants so the type stays at "
                            f"{ctx.fmt.min_pt} pt or larger; a descendants chart shows the rest.")
        sheet = _finish(ctx, [page], drawn_depth(couple), PlateChart(couple.title, couple.locale,
                                                                    couple.project_name, audience), warnings)
        sheet.descendant_generations = d
        sheet.continued = [{"number": n.card.number, "name": n.card.name, "more": _beyond(n)} for n in cuts]
        sheet.couple, sheet.descendants = couple, chart
        return sheet
    raise ChartDoesNotFit(f"The couple and their parents do not fit the {layout} at {ctx.fmt.min_pt} pt or larger. "
                          "Use fewer --generations or the poster layout.")
