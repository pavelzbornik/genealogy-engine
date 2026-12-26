"""The hourglass: one person in the middle, their ancestors above and their descendants below.

`build_hourglass` selects `up` generations of ancestors (father's line on the left, mother's on the right, with the
couple chart's positions: the focus person 1, father 2, mother 3, the parents of n at 2n and 2n+1) and `down`
generations of descendants across all the focus person's unions (descendants.py, so children sit under the exact
union they belong to). `layout_hourglass` draws ancestors in generation rows joined by connectors with a dot, the
focus person's card, one labelled band per marriage ("1914 × Léonie Chabert") with that marriage's children
under it in boxes, and the last generation as unboxed first names under their parents.

Privacy follows the couple chart above the focus person and descendants.py below. In a shared rendition a hidden
or unknown parent of a drawn person is the same blank slot; a restricted ancestor's line above them is left out,
a living ancestor's stays. Withheld descendants are left out with everyone below them.
"""
from __future__ import annotations

import datetime
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .book_model import LOCALE_STRINGS, _load_project_config, _print_name, strings_for
from .chart_plate import PLATE_FORMATS, WIDTH_FACTORS, Fit, Plate, PlateFormat, Row, detail_pt, em
from .chart_text import line_height_mm
from .couple_chart import (AUDIENCES, Card, ChartDoesNotFit, _EVIDENCE, _hidden_events, _Tree, _unnamed_visible,
                           _years, chart_strings)
from .couple_layout import EPS, Box, Line, Page, Sheet, _fonts
from .descendant_layout import PlateChart, generations_label
from .descendants import DescendantChart, DNode, build_descendants
from .publication_privacy import is_restricted, is_withheld
from .year_text import explains_signs, fitting_years, short_years

DEFAULT_UP = 2
DEFAULT_DOWN = 2
NAME_CAP = {"poster": 26.0, "page": 11.0}
_WORDS = re.compile(r"\S+?-(?=\S)|\S+")

HOURGLASS_STRINGS: Dict[str, Dict[str, str]] = {
    "cs": {
        "title": "Předkové a potomci: {name}",
        "subtitle": "předkové: {up} \u00b7 potomci: {down}",
        "subtitle_up": "předkové: {up}",
        "subtitle_down": "potomci: {down}",
        "caption_unions": "{given}: každý sňatek je zakreslen zvlášť, se svými dětmi.",
        "caption": "Předkové a potomci: {given}",
        "numbers": "Čísla d\u2019Aboville potomků počítají od středové osoby (1).",
    },
    "fr": {
        "title": "Autour de {name}",
        "subtitle": "{up} d\u2019ancêtres \u00b7 {down} de descendants",
        "subtitle_up": "{up} d\u2019ancêtres",
        "subtitle_down": "{down} de descendants",
        "caption_unions": "Les mariages de {given} sont représentés séparément, chacun avec ses enfants.",
        "caption": "Ascendance et descendance de {given}",
        "numbers": "Les numéros d\u2019Aboville des descendants partent de la personne centrale (1).",
    },
    "en": {
        "title": "Around {name}",
        "subtitle": "{up} of ancestors \u00b7 {down} of descendants",
        "subtitle_up": "{up} of ancestors",
        "subtitle_down": "{down} of descendants",
        "caption_unions": "Each of {given}\u2019s marriages is drawn separately, with its children.",
        "caption": "The ancestors and descendants of {given}",
        "numbers": "Descendants\u2019 d\u2019Aboville numbers count from the person in the middle (1).",
    },
}


def hourglass_strings(locale: str) -> Dict[str, str]:
    return HOURGLASS_STRINGS.get((locale or "en").lower().split("-")[0], HOURGLASS_STRINGS["en"])


@dataclass
class Hourglass:
    locale: str
    prefix: str
    numbering: str                  # book | chart, for the ancestors
    focus: Card
    given: str                      # the focus person's first given name, "" when withheld
    ancestors: List[Card]
    descendants: DescendantChart
    up: int
    down: int
    recorded_up: int
    privacy: Dict[str, int]
    surnames: str
    audience: str = "private"
    project_name: str = ""
    warnings: List[str] = field(default_factory=list)
    withheld_people: List[Dict[str, Any]] = field(default_factory=list, repr=False)

    @property
    def title(self) -> str:
        if self.focus.kind == "withheld":
            return self.project_name
        return hourglass_strings(self.locale)["title"].format(name=self.focus.name)


def build_hourglass(con: sqlite3.Connection, person: str, up: Optional[int] = None, down: Optional[int] = None,
                    locale: Optional[str] = None, audience: str = "private") -> Hourglass:
    """Select `up` generations of ancestors (default 2) and `down` generations of descendants (default 2)."""
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {', '.join(AUDIENCES)}")
    up = DEFAULT_UP if up is None else up
    down = DEFAULT_DOWN if down is None else down
    if up < 0 or down < 0 or up + down < 1:
        raise ValueError("an hourglass needs at least one generation above or below the person")
    shared = audience == "shared"
    cfg = _load_project_config(con)
    loc = (locale or str(cfg.get("locale") or "cs")).lower().split("-")[0]
    loc = loc if loc in LOCALE_STRINGS else "en"
    t, s = strings_for(loc), chart_strings(loc)
    tree = _Tree(con)
    frow = tree.row(person)
    if frow is None:
        raise ValueError(f"Unknown person {person!r}")
    desc = build_descendants(con, person, generations=max(down, 1), locale=loc, audience=audience, all_unions=True)
    if down == 0:
        for u in desc.root.unions:
            u.children = []
    privacy = dict(desc.privacy)
    withheld_people = list(desc.withheld_people)
    counted: Set[str] = {str(p["id"]) for p in withheld_people}
    today = datetime.date.today().year

    def count(row: Dict[str, Any]) -> None:
        if row["id"] in counted or not is_withheld(row):
            return
        counted.add(row["id"])
        withheld_people.append({"id": row["id"], "full_name": row["full_name"]})
        privacy["withheld"] += 1
        privacy["restricted" if is_restricted(row) else "living"] += 1

    k = frow["primary_kekule"]
    book = bool(k)
    prefix = t["ancestor_prefix"] if book else s["chart_prefix"]

    def number(pos: int) -> int:
        if not book:
            return pos
        top = 1 << (pos.bit_length() - 1)
        return int(k) * top + (pos - top)

    def card_for(row: Dict[str, Any], kind: str, side: str, gen: int, pos: int) -> Card:
        card = Card(kind=kind, side=side, gen=gen, pos=pos, number=number(pos))
        if is_withheld(row):
            count(row)
            card.kind = "withheld"
            card.name = t["living_person"] if row["is_living"] else t.get("restricted_person", t["living_privacy"])
            return card
        no_birth, _ = _hidden_events(row)
        card.person_id = row["id"]
        card.name = _print_name(row["full_name"]) or t["unknown_name"]
        card.years = _years(row, t)
        card.evidence = _EVIDENCE.get(row["derived_status"] or "", "unverified")
        return card

    focus = card_for(frow, "partner", "a", 0, 1)
    ancestors: List[Card] = []
    first_pos: Dict[str, int] = {person: 1}
    paths: Dict[str, int] = defaultdict(int)
    full: Dict[str, Card] = {}
    queue: List[Tuple[int, str, str, int]] = [(1, person, "", 0)]
    head = 0
    while head < len(queue):
        pos, pid, side, gen = queue[head]
        head += 1
        if gen >= up:
            continue
        row = tree.row(pid)
        known = tree.parents.get(pid, {})
        for offset, role in ((0, "father"), (1, "mother")):
            ppos, parent = 2 * pos + offset, known.get(role)
            pside = side or ("a" if offset == 0 else "b")
            if parent is None:
                # The flag shows by age; a restricted birth must not decide it, so it reads as unknown here too.
                flag_row = dict(row, birth_year=None) if row and _hidden_events(row)[0] else row
                visible = _unnamed_visible(flag_row, role, today) if flag_row else None
                if shared and not visible:
                    if visible is False:
                        privacy["unnamed_parents_hidden"] += 1
                    if known:
                        ancestors.append(Card(kind="blank", side=pside, gen=gen + 1, pos=ppos, role=role,
                                              evidence="none"))
                    continue
                if visible:
                    ancestors.append(Card(kind="unnamed", side=pside, gen=gen + 1, pos=ppos, number=number(ppos),
                                          name=s[f"{role}_unnamed"], role=role, evidence="none"))
                    continue
                if visible is False:
                    privacy["unnamed_parents_hidden"] += 1
                if known:
                    ancestors.append(Card(kind="unknown", side=pside, gen=gen + 1, pos=ppos, number=number(ppos),
                                          name=s[f"{role}_unknown"], role=role, evidence="none"))
                continue
            prow = tree.row(parent) or {}
            if shared and is_withheld(prow):
                count(prow)
                ancestors.append(Card(kind="blank", side=pside, gen=gen + 1, pos=ppos, role=role, evidence="none"))
                if not is_restricted(prow) and parent not in first_pos:
                    first_pos[parent] = ppos   # a living ancestor's slot is blank; their ancestors stay
                    queue.append((ppos, parent, pside, gen + 1))
                continue
            paths[parent] += 1
            if parent in first_pos:
                ref = full.get(parent)
                ancestors.append(Card(kind="repeat", side=pside, gen=gen + 1, pos=ppos, number=number(ppos),
                                      role=role, repeat_of=number(first_pos[parent]),
                                      name=ref.name if ref else card_for(prow, "person", pside, 0, 1).name,
                                      evidence="repeat"))
                continue
            first_pos[parent] = ppos
            card = card_for(prow, "person", pside, gen + 1, ppos)
            card.role = role
            ancestors.append(card)
            full[parent] = card
            queue.append((ppos, parent, pside, gen + 1))
    for pid, card in full.items():
        card.paths = paths[pid]

    surnames = []
    for role in ("father", "mother"):
        prow = tree.row(tree.parents.get(person, {}).get(role))
        if prow and not is_withheld(prow) and prow["surname"]:
            surnames.append(str(prow["surname"]).upper())
    if not surnames and not is_withheld(frow) and frow["surname"]:
        surnames.append(str(frow["surname"]).upper())
    given = "" if is_withheld(frow) else (str(frow["given_name"] or "").split() or [focus.name])[0]
    drawn_up = max((c.gen for c in ancestors if c.kind not in ("blank",)), default=0)
    return Hourglass(locale=loc, prefix=prefix, numbering="book" if book else "chart", focus=focus, given=given,
                     ancestors=ancestors, descendants=desc, up=min(up, drawn_up) if ancestors else 0,
                     down=min(down, desc.root.depth()), recorded_up=tree.depth(person, shared), privacy=privacy,
                     surnames=" / ".join(surnames), audience=audience, project_name=str(cfg.get("name") or ""),
                     withheld_people=withheld_people)


# Layout ------------------------------------------------------------------------------------------------------------


@dataclass
class _P:
    name_pt: float
    det_pt: float
    cw: float
    pad: float
    ag: float           # between ancestor subtrees
    cg: float           # between the father's and the mother's lines
    sg: float           # between siblings
    gg: float           # between marriage bands and between families
    rg: float           # between rows
    max_lines: int


class _Composer:
    def __init__(self, chart: Hourglass, fmt: PlateFormat, fonts: Dict[str, str], p: _P, up: int, down: int):
        self.chart, self.fmt, self.p, self.up, self.down = chart, fmt, p, up, down
        self.plate = Plate(fmt, fonts)
        self.cs = chart_strings(chart.locale)
        self.anc = {c.pos: c for c in chart.ancestors if c.gen <= up}
        self.band_pt = max(fmt.min_pt, round(p.name_pt * 1.0, 2))
        self.memo: Dict[int, float] = {}
        self.drawn: Set[str] = set()     # person ids the page names

    # Cards --------------------------------------------------------------------------------------------------------

    def rows(self, card: Any, focus: bool = False) -> List[Row]:
        p, plate = self.p, self.plate
        if card.kind == "blank":
            return []
        inner = p.cw - 2 * p.pad - plate.bar_width(p.cw)
        style, color = ("bold", "ink") if focus else ("regular", "ink")
        if card.kind in ("withheld", "unknown", "unnamed", "unrecorded"):
            style, color = "italic", "ink-soft"
        lines = plate.wrap(card.name, "serif", p.name_pt, inner, style, p.max_lines) if card.name else []
        if lines is None:
            raise Fit()
        out: List[Row] = [("serif", p.name_pt, style, color, line) for line in lines]
        if card.years:
            years = fitting_years(card.years, lambda t: plate.measure(t, "sans", p.det_pt), inner)
            out.append(("sans", p.det_pt, "regular", "ink-soft", years))
        ref = self.ref(card)
        if ref:
            out.append(("sans", p.det_pt, "regular", "accent", ref))
        for font, size, st, _, text in out[len(lines):]:
            if plate.measure(text, font, size, st) > inner:
                raise Fit()
        return out

    def ref(self, card: Any) -> str:
        if isinstance(card, Card):
            if card.kind == "repeat":
                return self.cs["repeat"].format(ref=f"{self.chart.prefix}\u00a0{card.repeat_of}")
            if card.paths > 1 and card.number is not None:
                return f"{self.chart.prefix}\u00a0{card.number}"
            return ""
        if card.kind == "repeat":
            return self.cs["repeat"].format(ref=card.repeat_of)
        return card.number if card.show_number and card.number else ""

    def first_name(self, card: Any) -> str:
        if card.kind in ("withheld", "unrecorded") or not getattr(card, "given", ""):
            return card.name
        return card.given.split()[0]

    def unboxed_label(self, card: Any) -> str:
        """The first name in the unboxed last generation, with the person's number when a repeat refers to it."""
        name = self.first_name(card)
        return f"{name} {card.number}" if card.show_number and card.number and card.kind != "repeat" else name

    # Widths -------------------------------------------------------------------------------------------------------

    def parents(self, pos: int) -> List[int]:
        return [q for q in (2 * pos, 2 * pos + 1) if q in self.anc]

    def aw(self, pos: int) -> float:
        ps = self.parents(pos)
        gap = self.p.cg if pos == 1 else self.p.ag
        inner = sum(self.aw(q) for q in ps) + gap * max(len(ps) - 1, 0)
        w = max(self.p.cw, inner)
        self.memo[-pos] = w
        return w

    def unboxed(self, g: int) -> bool:
        return self.down >= 2 and g == self.down

    def kids(self, node: DNode, g: int) -> List[List[DNode]]:
        if g >= self.down:
            return []
        return [u.children for u in node.unions if u.children]

    def name_w(self, node: DNode) -> float:
        style = "italic" if node.card.kind in ("withheld", "unrecorded") else "regular"
        return self.plate.measure(self.unboxed_label(node.card), "serif", self.p.name_pt, style)

    def dw(self, node: DNode, g: int) -> float:
        p = self.p
        if self.unboxed(g):
            w = self.name_w(node)
        else:
            groups = self.kids(node, g)
            span = sum(sum(self.dw(c, g + 1) for c in ks) + p.sg * (len(ks) - 1) for ks in groups) \
                + p.gg * max(len(groups) - 1, 0)
            w = max(p.cw, span)
        self.memo[id(node)] = w
        return w

    def band_label(self, union: Any) -> str:
        bits = []
        if union.year:
            bits.append(str(union.year))
        bits.append("\u00d7")
        if union.partner is not None:
            bits.append(union.partner.name)
        return " ".join(bits)

    def band_w(self, union: Any) -> float:
        label = self.plate.measure(self.band_label(union), "serif", self.band_pt, "italic")
        return max(label + em(self.band_pt) * 3, self.p.cw * 1.15)

    def unions(self) -> List[Any]:
        return list(self.chart.descendants.root.unions) if self.down >= 1 else []

    def block_w(self, union: Any) -> float:
        p = self.p
        ks = union.children
        span = sum(self.dw(c, 1) for c in ks) + p.sg * max(len(ks) - 1, 0)
        w = max(self.band_w(union), span)
        self.memo[id(union)] = w
        return w

    # Drawing ------------------------------------------------------------------------------------------------------

    def build(self) -> Page:
        p, f, plate, chart = self.p, self.fmt, self.plate, self.chart
        hs = hourglass_strings(chart.locale)
        sub = []
        if self.up:
            sub.append(("up", generations_label(self.up, chart.locale)))
        if self.down:
            sub.append(("down", generations_label(self.down, chart.locale)))
        if len(sub) == 2:
            subtitle = hs["subtitle"].format(up=sub[0][1], down=sub[1][1])
        else:
            subtitle = hs[f"subtitle_{sub[0][0]}"].format(**{sub[0][0]: sub[0][1]}) if sub else ""
        top = plate.header(chart.title, subtitle)
        unions = self.unions()
        if chart.given:
            caption = hs["caption_unions" if len(unions) > 1 else "caption"].format(given=chart.given)
        else:
            caption = ""
        bottom = plate.footer(caption, chart.surnames, self.notes())
        # Card height from every boxed card.
        boxed: List[Any] = [chart.focus] + list(self.anc.values())

        def collect(node: DNode, g: int) -> None:
            if not self.unboxed(g):
                boxed.append(node.card)
            for ks in self.kids(node, g):
                for c in ks:
                    collect(c, g + 1)

        for u in unions:
            for c in u.children:
                collect(c, 1)
        heights = [sum(line_height_mm(r[1]) for r in self.rows(c, c is chart.focus)) for c in boxed]
        ch = max(heights) + 2 * p.pad
        self.ch = ch
        bh = line_height_mm(self.band_pt) + 2 * p.pad
        lh = line_height_mm(p.name_pt)
        # Rows from the top: ancestors (oldest first), the focus person, the bands, the descendant generations.
        drawn_down = max((self.depth(c, 1) for u in unions for c in u.children), default=0)
        heights_rows = [ch] * self.up + [ch] + ([bh] if unions else []) + \
            [lh if self.unboxed(g) else ch for g in range(1, drawn_down + 1)]
        n = len(heights_rows)
        natural = sum(heights_rows) + p.rg * (n - 1)
        body = bottom - top
        if natural > body + EPS:
            raise Fit()
        rg = p.rg + min((body - natural) / max(n - 1, 1), p.rg * 3.0)
        y = top + (body - sum(heights_rows) - rg * (n - 1)) / 2
        self.row_top: List[float] = []
        for h in heights_rows:
            self.row_top.append(y)
            y += h + rg
        self.rg = rg
        # Horizontal extents: the ancestors' block with the focus person, and the descendants centred under them.
        aw = self.aw(1)
        blocks = [self.block_w(u) for u in unions]
        dw = sum(blocks) + p.gg * 1.5 * max(len(blocks) - 1, 0)
        centres: Dict[int, float] = {}
        fx = self.place_anc(1, 0.0, centres, dry=True)
        lo, hi = min(0.0, fx - dw / 2), max(aw, fx + dw / 2, fx + p.cw / 2)
        lo = min(lo, fx - p.cw / 2)
        if hi - lo > plate.safe.w + EPS:
            raise Fit()
        shift = plate.safe.x + (plate.safe.w - (hi - lo)) / 2 - lo
        centres.clear()
        fx = self.place_anc(1, shift, centres, dry=False)
        focus_box = Box(fx - p.cw / 2, self.row_top[self.up], p.cw, ch)
        if chart.focus.person_id:
            self.drawn.add(chart.focus.person_id)
        plate.card(focus_box, self.rows(chart.focus, True), "partner" if chart.focus.kind != "withheld"
                   else "withheld", "a", chart.focus, "paper-deep")
        self.anc_connectors(centres, focus_box)
        if unions:
            self.descendants(unions, blocks, fx - dw / 2, focus_box, bh)
        return plate.page()

    def depth(self, node: DNode, g: int) -> int:
        return max((self.depth(c, g + 1) for ks in self.kids(node, g) for c in ks), default=g)

    def notes(self) -> List[str]:
        chart, out = self.chart, []
        cards = [c for c in chart.ancestors if c.gen <= self.up]
        if any(c.kind == "repeat" or c.paths > 1 for c in cards):
            out.append(self.cs["numbers_book"].format(prefix=chart.prefix) if chart.numbering == "book"
                       else self.cs["numbers_chart"])
        dcards = chart.descendants.cards()
        if any(c.kind == "repeat" or c.show_number for c in dcards):
            out.append(hourglass_strings(chart.locale)["numbers"])
        if any(c.kind == "repeat" for c in cards) or any(c.kind == "repeat" for c in dcards):
            out.append(self.cs["repeat_note"])
        if chart.audience != "shared" and chart.privacy.get("withheld"):
            out.append(self.cs["privacy"])
        return out

    def place_anc(self, pos: int, left: float, centres: Dict[int, float], dry: bool) -> float:
        """Place `pos`'s ancestors inside [left, left + width]; returns `pos`'s centre."""
        p = self.p
        w = self.memo[-pos]
        ps = self.parents(pos)
        if not ps:
            cx = left + w / 2
        else:
            gap = p.cg if pos == 1 else p.ag
            inner = sum(self.memo[-q] for q in ps) + gap * (len(ps) - 1)
            x = left + (w - inner) / 2
            xs = []
            for q in ps:
                xs.append(self.place_anc(q, x, centres, dry))
                x += self.memo[-q] + gap
            cx = sum(xs) / len(xs)
        centres[pos] = cx
        if pos != 1 and not dry:
            card = self.anc[pos]
            g = card.gen
            box = Box(cx - p.cw / 2, self.row_top[self.up - g], p.cw, self.ch)
            kind = {"person": "person", "withheld": "withheld", "repeat": "repeat", "unnamed": "unnamed",
                    "blank": "blank"}.get(card.kind, "unknown")
            fill = "paper-deep" if kind == "withheld" else ("hatch" if kind == "unnamed" else "paper")
            self.plate.card(box, self.rows(card), kind, card.side, card, fill)
            if card.person_id:
                self.drawn.add(card.person_id)
        return cx

    def anc_connectors(self, centres: Dict[int, float], focus_box: Box) -> None:
        f, plate = self.fmt, self.plate
        for pos in [1] + sorted(self.anc):
            ps = self.parents(pos)
            if not ps:
                continue
            g = 0 if pos == 1 else self.anc[pos].gen
            child_top = self.row_top[self.up - g]
            parent_bottom = self.row_top[self.up - g - 1] + self.ch
            bar_y = (child_top + parent_bottom) / 2
            color = "line-strong" if pos == 1 else ("accent" if self.anc[pos].side == "a" else "gold")
            xs = [centres[q] for q in ps]
            for x in xs:
                plate.lines.append(Line([(x, parent_bottom), (x, bar_y)], color, f.line_pt))
            cx = centres[pos]
            lo, hi = min(xs + [cx]), max(xs + [cx])
            if hi - lo > EPS:
                plate.lines.append(Line([(lo, bar_y), (hi, bar_y)], color, f.line_pt))
            plate.lines.append(Line([(cx, bar_y), (cx, child_top)], color, f.line_pt))
            plate.dots.append((cx, bar_y, f.dot_r, color))

    def descendants(self, unions: Sequence[Any], blocks: Sequence[float], left: float, focus_box: Box,
                    bh: float) -> None:
        p, plate, f = self.p, self.plate, self.fmt
        band_row = self.up + 1
        band_top = self.row_top[band_row]
        targets = []
        x = left
        placed = []
        for i, (u, w) in enumerate(zip(unions, blocks)):
            cx = x + w / 2
            bw = self.band_w(u)
            box = Box(cx - bw / 2, band_top, bw, bh)
            plate.shapes.append(_band_shape(box))
            label = self.band_label(u)
            lw = plate.measure(label, "serif", self.band_pt, "italic")
            if lw > bw - 2 * p.pad:
                raise Fit()
            plate.add_text(label, cx, band_top + (bh - line_height_mm(self.band_pt)) / 2, "serif", self.band_pt,
                           "ink", "italic", "middle")
            targets.append((cx, band_top))
            placed.append((u, x, w, cx, box))
            if u.partner is not None and u.partner.person_id:
                self.drawn.add(u.partner.person_id)
            x += w + p.gg * 1.5
        bar_y = (focus_box.bottom + band_top) / 2
        plate.descent((focus_box.x + focus_box.w / 2, focus_box.bottom), bar_y, targets, "gold")
        for i, (u, x0, w, cx, box) in enumerate(placed):
            side = "a" if i % 2 == 0 else "b"
            self.place_children([u.children], x0, w, 1, (cx, box.bottom), "line-strong", side)

    def numbered(self) -> Dict[str, str]:
        """Person ids by d'Aboville number, for the repeats the page draws."""
        if not hasattr(self, "_numbered"):
            self._numbered = {n.card.number: n.card.person_id for n in self.chart.descendants.root.walk()
                              if n.card.number and n.card.person_id}
        return self._numbered

    def place_children(self, groups: Sequence[Sequence[DNode]], left: float, width: float, g: int,
                       start: Tuple[float, float], color: str, side: str) -> None:
        """Generation `g` under one parent (a band or a card): families side by side, siblings in order."""
        p, plate = self.p, self.plate
        span = sum(sum(self.memo[id(c)] for c in ks) + p.sg * (len(ks) - 1) for ks in groups) \
            + p.gg * max(len(groups) - 1, 0)
        x = left + (width - span) / 2
        top = self.row_top[self.up + 1 + g]
        by_union: List[List[Tuple[float, float]]] = []
        for ks in groups:
            targets: List[Tuple[float, float]] = []
            by_union.append(targets)
            for c in ks:
                pid = c.card.person_id or self.numbered().get(c.card.repeat_of or "")
                if pid:
                    self.drawn.add(pid)   # a repeat names the person its number points to
                w = self.memo[id(c)]
                cx = x + w / 2
                if self.unboxed(g):
                    style = "italic" if c.card.kind in ("withheld", "unrecorded") else "regular"
                    t = plate.add_text(self.unboxed_label(c.card), cx, top, "serif", p.name_pt,
                                       "ink-soft" if style == "italic" else "ink", style, "middle")
                    targets.append((cx, t.y))
                else:
                    box = Box(cx - p.cw / 2, top, p.cw, self.ch)
                    kind = {"descendant": "person", "withheld": "withheld", "repeat": "repeat"}.get(c.card.kind,
                                                                                                  "unknown")
                    plate.card(box, self.rows(c.card), kind, side, c.card,
                               "paper-deep" if kind == "withheld" else "paper")
                    targets.append((cx, top))
                    sub = self.kids(c, g)
                    if sub:
                        self.place_children(sub, x, w, g + 1, (cx, box.bottom), "accent" if side == "a" else "gold",
                                            side)
                x += w + p.sg
            x += p.gg - p.sg
        # Each union's children hang from their own bar, the unions' bars at different heights.
        # A union whose drop falls inside another union's bar gets the lower bar, so no drop crosses a bar.
        by_union = [t for t in by_union if t]
        spans = [(min([x for x, _ in t] + [start[0]]), max([x for x, _ in t] + [start[0]])) for t in by_union]
        inside = [sum(1 for j, (lo, hi) in enumerate(spans) if j != i and any(lo < x < hi for x, _ in t))
                  for i, t in enumerate(by_union)]
        rank = {i: r for r, i in enumerate(sorted(range(len(by_union)), key=lambda i: (inside[i], i)))}
        for k, targets in enumerate(by_union):
            if len(targets) == 1 and len(by_union) == 1 and abs(targets[0][0] - start[0]) < EPS:
                plate.lines.append(Line([start, targets[0]], color, self.fmt.line_pt))   # one child straight below
                continue
            share = 0.5 if len(by_union) == 1 else 0.3 + 0.4 * rank[k] / (len(by_union) - 1)
            plate.descent(start, start[1] + (top - start[1]) * share, targets, color)


def _band_shape(box: Box):
    from .couple_layout import Shape

    return Shape(box, "band", "", "", None, "paper-deep")


def _params(fmt: PlateFormat, name_pt: float, cw: float) -> _P:
    e = em(name_pt)
    return _P(name_pt=name_pt, det_pt=detail_pt(fmt, name_pt), cw=cw, pad=e * 0.42, ag=e * 1.0, cg=e * 3.0,
              sg=e * 1.6, gg=e * 1.6, rg=e * 1.9, max_lines=3 if name_pt <= fmt.min_pt + 0.6 else 2)


def _natural(plate: Plate, cards: Sequence[Any], name_pt: float, det: float) -> Tuple[float, float]:
    pad = em(name_pt) * 0.42
    frame = 2 * pad + 1.6 + 0.8
    longest = word = extra = 0.0
    for c in cards:
        if c.name:
            longest = max(longest, plate.measure(c.name, "serif", name_pt, "bold"))
            word = max(word, max(plate.measure(w, "serif", name_pt, "bold") for w in _WORDS.findall(c.name)))
        for text in (short_years(c.years), "= 0000.0.0"):
            if text:
                extra = max(extra, plate.measure(text, "sans", det))
        if c.years:
            longest = max(longest, plate.measure(c.years, "sans", det))
    return max(longest, word, extra) + frame, max(word, extra) + frame


@explains_signs
def layout_hourglass(chart: Hourglass, layout: str = "poster", theme: Optional[str] = None) -> Sheet:
    """Lay the hourglass out at final size: the largest type and widest cards that fit, then fewer descendant
    generations, then fewer ancestor generations. Never below the format's minimum type size."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    fmt = PLATE_FORMATS[layout]
    fonts = _fonts(theme)
    # A small tree may grow past the cap into the plate's larger sizes; a full tree does not fit them.
    sizes = list(fmt.grow_pt) + ([s for s in fmt.names_pt if s <= NAME_CAP.get(layout, 99)] or [fmt.min_pt])
    tries = [(chart.up, d) for d in range(chart.down, -1, -1)] + \
        [(u, 0) for u in range(chart.up - 1, -1, -1)]
    tries = [(u, d) for u, d in tries if u + d >= 1] or [(0, 0)]
    for up, down in tries:
        # Only the people this attempt draws set the card width: a long name further down must not stop a
        # shallower attempt from fitting.
        cards = [chart.focus] + [c for c in chart.ancestors if c.gen <= up] + \
            [n.card for n in chart.descendants.root.walk() if n is not chart.descendants.root and n.card.gen <= down]
        probe = Plate(fmt, fonts)
        for name_pt in sizes:
            natural, narrow = _natural(probe, cards, name_pt, detail_pt(fmt, name_pt))
            tried = set()
            for factor in WIDTH_FACTORS:
                cw = round(max(natural * factor, narrow), 2)
                if cw in tried:
                    continue
                tried.add(cw)
                comp = _Composer(chart, fmt, fonts, _params(fmt, name_pt, cw), up, down)
                try:
                    page = comp.build()
                except Fit:
                    continue
                warnings = list(chart.warnings)
                if (up, down) != (chart.up, chart.down):
                    warnings.append(f"Showing {up} generations of ancestors and {down} of descendants of the "
                                    f"{chart.up} and {chart.down} selected, so the type stays at {fmt.min_pt} pt "
                                    "or larger.")
                min_pt = min(t.size_pt for t in page.texts)
                sheet = Sheet(fmt.name, [page], (int(fmt.width), int(fmt.height)), fmt.bleed, up, min_pt,
                              PlateChart(chart.title, chart.locale, chart.project_name, chart.audience), fonts,
                              warnings)
                sheet.descendant_generations = down
                sheet.people_ids = sorted(comp.drawn)
                # The unboxed last generation has first names only.
                sheet.years_left_out = len({n.card.person_id for n in chart.descendants.root.walk()
                                            if down >= 2 and n.card.gen == down and n.card.years and n.card.person_id})
                return sheet
    raise ChartDoesNotFit(f"The hourglass does not fit the {layout} at {fmt.min_pt} pt or larger. "
                          "Use the poster layout or fewer generations.")
