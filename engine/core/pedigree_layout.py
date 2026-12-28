"""The pedigree on the shared plate: one person's ancestors as a horizontal tree, for print.

The focus person stands at the left and each generation of ancestors takes the next column to the right. Cards
follow the book's four-generation plate: the K, Sosa or Ahnentafel number in small bold sans, the name in bold
serif, the years and the place in quiet sans, on the deeper paper with a left bar in the lineage's colour (the
workspace's lineages when the focus person has a book number, otherwise terracotta for the father's line and gold
for the mother's). Every person sits in the middle of the span their ancestors take.

The plate adds what the book's plate does not need: trim and bleed, the plate's header and footer, the minimum
type size and a depth that fits. It keeps as many generations as fit at the format's minimum size, first with full
cards, then with compact cards (the years beside the number, no place); a person whose ancestors go further gets a
"+N" continuation mark. A shared rendition draws an empty slot, with no number, wherever a parent is unknown or
withheld.

When `ancestry.mark_steps` has run, connectors show how well each step is known: a pattern and, where it is not certain,
a word. People behind an uncertain step get a dashed card, and a line that ends says why. All of that gives way before a
generation does: first the words on the connectors, then the reasons, then the legend. The report says what was left out.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from .ancestry import AncestorChart
from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, detail_pt, em
from .chart_text import PT_MM, line_height_mm
from .couple_chart import Card, ChartDoesNotFit, chart_strings
from .couple_layout import EPS, Box, Line, Shape, Sheet, _fonts
from .descendant_layout import PlateChart, generations_label
from .wing_layout import _finish, footer_surnames, notes, stack, wing_strings
from .year_text import explains_signs, fitting_years, short_years

CHART_WORDS: Dict[str, Dict[str, str]] = {
    "en": {
        "doc": "found in a record", "known": "known to the family", "prob": "probable", "fam": "family memory",
        "mh": "from another tree", "mh_short": "other tree", "none": "no source", "behind": "behind an uncertain step",
        "count": "{n} of {all} known ancestors stand behind an uncertain step.",
        "stops": "Line stops here", "unnamed_both": "The records name no parents",
        "unnamed_father": "The records name no father", "unnamed_mother": "The records name no mother",
        "waiting": "Waiting for a reply", "in_progress": "Research in progress",
        "exhausted": "Known sources exhausted", "not_found": "Last search: not found",
        "not_found_years": "Last search {years}: not found", "searched": "Searched, not solved yet",
        "to_check": "On the research list", "no_search": "No search recorded",
    },
    "cs": {
        "doc": "doloženo záznamem", "known": "známo v rodině", "prob": "pravděpodobné", "fam": "rodinná paměť",
        "mh": "z cizího stromu", "mh_short": "cizí strom", "none": "bez zdroje", "behind": "za nejistým krokem",
        "count": "Za nejistým krokem stojí {n} z {all} známých předků.",
        "stops": "Linie zde končí", "unnamed_both": "Záznamy rodiče neuvádějí",
        "unnamed_father": "Záznamy otce neuvádějí", "unnamed_mother": "Záznamy matku neuvádějí",
        "waiting": "Čeká se na odpověď", "in_progress": "Výzkum probíhá",
        "exhausted": "Známé prameny vyčerpány", "not_found": "Poslední hledání: nenalezeno",
        "not_found_years": "Poslední hledání {years}: nenalezeno", "searched": "Hledáno, zatím nevyřešeno",
        "to_check": "Na seznamu k prověření", "no_search": "Bez zapsaného hledání",
    },
    "fr": {
        "doc": "trouvé dans un acte", "known": "connu de la famille", "prob": "probable", "fam": "mémoire familiale",
        "mh": "d\u2019un autre arbre", "mh_short": "autre arbre", "none": "sans source", "behind": "derrière un lien incertain",
        "count": "{n} des {all} ancêtres connus se trouvent derrière un lien incertain.",
        "stops": "La lignée s\u2019arrête ici", "unnamed_both": "Les actes ne nomment pas les parents",
        "unnamed_father": "Les actes ne nomment pas le père", "unnamed_mother": "Les actes ne nomment pas la mère",
        "waiting": "En attente d\u2019une réponse", "in_progress": "Recherche en cours",
        "exhausted": "Sources connues épuisées", "not_found": "Dernière recherche\u00a0: non trouvé",
        "not_found_years": "Dernière recherche {years}\u00a0: non trouvé", "searched": "Cherché, pas encore résolu",
        "to_check": "Sur la liste de recherche", "no_search": "Aucune recherche notée",
    },
}

# Step: colour, dash and gap in line widths, ground and ink of its word. Patterns differ, so colour only repeats them.
_STEPS: Dict[str, Tuple[str, Optional[Tuple[float, float]], str, str]] = {
    "doc": ("#2F6A3B", None, "", ""),
    "known": ("line-strong", None, "", ""),
    "hidden": ("line-strong", None, "", ""),
    "prob": ("#94600F", (4, 2.6), "#F8ECD2", "#7A5410"),
    "fam": ("#3E6488", (1, 1.5), "#E6EEF6", "#3E6488"),
    "mh": ("#7A5410", (1, 3), "#F8ECD2", "#7A5410"),
    "none": ("#5E574E", (1, 5), "#EEEAE3", "#5E574E"),
}
_WORDED = ("prob", "fam", "mh", "none")
# How much of the marking an attempt draws.
_LINES, _LEGEND, _REASONS, _ALL = range(4)

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def lineage_colors(con, chart: AncestorChart) -> Dict[int, str]:
    """Bar colours by chart position from the workspace's lineages, as the book colours its plates. Empty when the
    chart does not use the book's numbers or the workspace names no lineages."""
    from .book_model import _darken_hex, _load_project_config

    if chart.numbering != "book":
        return {}
    lineages = [line for line in (_load_project_config(con).get("lineages") or [])
                if isinstance(line, dict) and line.get("slug")]
    if not lineages:
        return {}
    anchors: List[Tuple[int, Dict[str, Any]]] = []
    for i, line in enumerate(lineages):
        row = con.execute("SELECT primary_kekule FROM person_computed WHERE person_id = ?",
                          (line.get("anchor_person_id"),)).fetchone()
        number = (row and row[0]) or line.get("legacy_k") or line.get("root_kekule") or (8 + i)
        anchors.append((int(number), line))
    out: Dict[int, str] = {}
    for card in chart.cards():
        k = card.number
        while k:
            hit = next((line for n, line in anchors if n == k), None)
            if hit is not None:
                color = _darken_hex(str(hit.get("color") or "#B08D57"), 0.78)
                if _HEX.match(color):
                    out[card.pos] = color
                break
            k //= 2
    return out


class _Pedigree:
    """One attempt with fixed sizes and card form; raises Fit when anything does not fit."""

    def __init__(self, chart: AncestorChart, fmt: PlateFormat, fonts: Dict[str, str], name_pt: float,
                 compact: bool, colors: Dict[int, str], header, footer, marking: int = _LINES):
        self.chart, self.fmt, self.compact, self.colors = chart, fmt, compact, colors
        self.plate = Plate(fmt, fonts)
        self.name_pt, self.det_pt = name_pt, detail_pt(fmt, name_pt)
        self.num_pt = max(fmt.min_pt, round(name_pt * 0.72, 2))
        # Words about the steps stay quiet when a small tree prints its names very large.
        self.chip_pt, self.why_pt = min(self.num_pt, fmt.label_pt), min(self.det_pt, fmt.subtitle_pt)
        e = em(name_pt)
        self.pad = e * 0.4
        self.vg = e * 0.35
        self.gx = e * 0.8
        self.header_text, self.footer_text = header, footer
        self.swatches: List[Shape] = []
        self.legend_top: Optional[float] = None
        self.cs = chart_strings(chart.locale)
        self.words = CHART_WORDS.get(chart.locale, CHART_WORDS["en"])
        self.marking, self.depth = marking, max(c.gen for c in chart.cards())
        worded = {s for s in self.steps().values() if s in _WORDED} if marking == _ALL else ()
        if worded:
            self.gx = max(self.gx, max(self.chip_width(s) for s in worded) + e * 0.5)

    def steps(self) -> Dict[int, str]:
        """The steps this chart draws. A line to an empty slot would show that it hides someone."""
        cards = {c.pos: c for c in self.chart.cards()}
        return {pos: s for pos, s in self.chart.steps.items() if pos in cards and pos // 2 in cards
                and (cards[pos].kind != "blank" or 2 * pos in cards or 2 * pos + 1 in cards)}

    def chip_word(self, step: str) -> str:
        return self.words.get(step + "_short", self.words[step])

    def chip_width(self, step: str) -> float:
        return self.plate.measure(self.chip_word(step), "sans", self.chip_pt, "bold") + em(self.chip_pt) * 0.9

    def reason(self, pos: int) -> str:
        end = self.chart.ends[pos]
        code = end["code"]
        if code == "unnamed":
            code += "_" + (end["missing"][0] if len(end["missing"]) == 1 else "both")
        elif code == "not_found" and end["years"]:
            code += "_years"
        return self.words[code].format(years=end["years"]) if code else ""

    def number(self, card: Card) -> str:
        return f"{self.chart.prefix} {card.number}"

    def top_row(self, card: Card, inner: float) -> Tuple[str, str]:
        left = self.number(card)
        right = self.cs["more"].format(n=card.more) if card.more else ""
        if self.compact and card.years and card.kind != "repeat":
            left = fitting_years(f"{left} \u00b7 {card.years}", lambda t: self.row_width(t, right), inner)
        return left, right

    def row_width(self, left: str, right: str) -> float:
        measure, size = self.plate.measure, self.num_pt
        return measure(left, "sans", size, "bold") + (measure(right, "sans", size, "bold") + em(size) if right else 0.0)

    def meta(self, card: Card, inner: float) -> str:
        if card.kind == "repeat":
            return self.cs["repeat"].format(ref=f"{self.chart.prefix}\u00a0{card.repeat_of}")
        if self.compact:
            return ""
        meta = fitting_years(card.years, lambda t: self.plate.measure(t, "sans", self.det_pt), inner)
        if card.place:
            with_place = (meta + " \u00b7 " if meta else "") + card.place
            if self.plate.measure(with_place, "sans", self.det_pt) <= inner:
                meta = with_place
        return meta

    def lines(self, card: Card, inner: float) -> List[Tuple[str, float, str, str, str]]:
        """(font, size, style, colour, text) below the number row."""
        style, color = "bold", "ink"
        if card.kind in ("withheld", "unknown", "unnamed"):
            style, color = "italic", "ink-soft"
        names = self.plate.wrap(card.name, "serif", self.name_pt, inner, style, 3) if card.name else []
        if names is None:
            raise Fit()
        out = [("serif", self.name_pt, style, color, n) for n in names]
        meta = self.meta(card, inner)
        if meta:
            if self.plate.measure(meta, "sans", self.det_pt) > inner:
                raise Fit()
            out.append(("sans", self.det_pt, "regular", "accent" if card.kind == "repeat" else "ink-soft", meta))
        return out

    def why(self, card: Card, inner: float) -> List[Tuple[str, float, str, str, str]]:
        """Why the line ends, inside the card: in the last column there is no room beside it, and an empty place has
        nothing else to say. Only these cards get taller."""
        if self.marking >= _REASONS and card.pos in self.chart.ends and card.kind != "unnamed" \
                and (card.gen == self.depth or card.kind == "unknown"):
            out: List[Tuple[str, float, str, str, str]] = []
            for text, style, color in ((self.words["stops"] if card.kind != "unknown" else "", "bold", "ink"),
                                       (self.reason(card.pos), "regular", "ink-soft")):
                rows = self.plate.wrap(text, "sans", self.why_pt, inner, style, 3) if text else []
                if rows is None:
                    raise Fit()
                out += [("sans", self.why_pt, style, color, row) for row in rows]
            return out
        return []

    def height(self, cards: List[Card], inner: float) -> float:
        tallest = max(sum(line_height_mm(r[1]) for r in self.lines(c, inner)) for c in cards if c.kind != "blank")
        return line_height_mm(self.num_pt) + tallest + 2 * self.pad

    def build(self, cw: float):
        chart, plate = self.chart, self.plate
        title, subtitle = self.header_text
        caption, surnames, note_lines = self.footer_text
        body_top = plate.header(title, subtitle)
        body_bottom = plate.footer(caption, surnames, note_lines)
        if self.marking >= _LEGEND:
            body_bottom = self.legend(body_bottom)
        bar = plate.bar_width(cw)
        inner = cw - bar - 2 * self.pad
        cards = {c.pos: c for c in chart.cards()}
        ch = self.height(list(cards.values()), inner)
        tall = {pos: ch + sum(line_height_mm(r[1]) for r in self.why(c, inner)) for pos, c in cards.items()}
        ext, place = stack(cards, 1, tall.__getitem__, self.vg)
        avail = body_bottom - body_top
        if ext > avail + EPS:
            raise Fit()
        depth = max(c.gen for c in cards.values())
        safe = plate.safe
        gx = self.gx
        total = (depth + 1) * cw + depth * gx
        if total > safe.w + EPS:
            raise Fit()
        if depth:
            gx += min((safe.w - total) / depth, cw * 0.25)
            total = (depth + 1) * cw + depth * gx
        left = safe.x + (safe.w - total) / 2
        centers = place(body_top + (avail - ext) / 2)
        boxes: Dict[int, Box] = {}
        for pos, card in sorted(cards.items()):
            box = boxes[pos] = Box(left + card.gen * (cw + gx), centers[pos] - tall[pos] / 2, cw, tall[pos])
            if card.kind == "blank":
                plate.shapes.append(Shape(box, "blank", "none", "", card, "paper"))
                continue
            side = self.colors.get(pos) or ("a" if card.side in ("", "a") else "b")
            kind = {"repeat": "repeat", "withheld": "withheld"}.get(card.kind, "person")
            if card.kind in ("unknown", "unnamed"):
                kind, side = card.kind, ""
            evidence, fill = card.evidence, "paper-deep"
            if chart.marked and kind in ("person", "repeat"):   # the steps carry the evidence, not the person's records
                evidence = "uncertain" if pos in chart.uncertain else "doc" if kind == "person" else "certain"
                fill = "paper" if pos in chart.uncertain else fill
            plate.shapes.append(Shape(box, kind, evidence, side, card, fill))
            x = box.x + bar + self.pad
            y = box.y + self.pad
            num, mark = self.top_row(card, inner)
            w_num = plate.measure(num, "sans", self.num_pt, "bold")
            w_mark = plate.measure(mark, "sans", self.num_pt, "bold") if mark else 0.0
            if w_num + (w_mark + em(self.num_pt) if mark else 0.0) > inner + EPS:
                raise Fit()
            plate.add_text(num, x, y, "sans", self.num_pt, "ink-soft", "bold")
            if mark:
                plate.add_text(mark, box.right - self.pad, y, "sans", self.num_pt, "accent", "bold", "end")
            y += line_height_mm(self.num_pt)
            for font, size, style, color, text in self.lines(card, inner) + self.why(card, inner):
                plate.add_text(text, x, y, font, size, color, style)
                y += line_height_mm(size)
        if chart.marked:
            self.connect(cards, boxes, gx)
        for t in plate.texts:
            if not safe.contains(t.box):
                raise Fit()
        page = plate.page()
        page.swatches, page.legend_top = self.swatches, self.legend_top
        return page

    # Steps and line ends -----------------------------------------------------------------------------------------

    @property
    def step_pt(self) -> float:
        return self.fmt.line_pt * 2

    def step_line(self, step: str, points: List[Tuple[float, float]]) -> None:
        color, dash, _, _ = _STEPS[step]
        width = self.step_pt * PT_MM
        # Thinner than a documented step, so that the two solid lines differ without colour.
        self.plate.lines.append(Line(points, color, self.step_pt * (0.5 if step == "known" else 1), dash=dash and (dash[0] * width, dash[1] * width)))

    def chip(self, step: str, x: float, y: float) -> None:
        """The step's word on its line, centred on (x, y)."""
        w, h = self.chip_width(step), line_height_mm(self.chip_pt)
        _, _, ground, ink = _STEPS[step]
        box = Box(x - w / 2, y - h / 2, w, h)
        if any(box.overlaps(s.box) for s in self.swatches if s.kind == "chip"):
            raise Fit()
        self.swatches.append(Shape(box, "chip", "", "", None, ground))
        self.plate.add_text(self.chip_word(step), x, box.y, "sans", self.chip_pt, ink, "bold", "middle")

    def connect(self, cards: Dict[int, Card], boxes: Dict[int, Box], gx: float) -> None:
        steps = self.steps()
        for pos, box in boxes.items():
            x0, y0 = box.right, box.y + box.h / 2
            mid = x0 + gx / 2
            above = {q: steps[q] for q in (2 * pos, 2 * pos + 1) if q in steps}
            shared = len(set(above.values())) == 1
            if above and not shared:
                self.step_line("hidden", [(x0, y0), (mid, y0)])
            for q, step in above.items():
                y = boxes[q].y + boxes[q].h / 2
                self.step_line(step, ([(x0, y0)] if shared else []) + [(mid, y0), (mid, y), (boxes[q].x, y)])
                if self.marking == _ALL and step in _WORDED and not shared:
                    self.chip(step, mid, (y0 + y) / 2)
            if self.marking == _ALL and shared and above[min(above)] in _WORDED:
                self.chip(above[min(above)], mid, y0)
            if pos in self.chart.ends and cards[pos].kind != "unnamed":   # that card brings its own bar
                self.stop(pos, cards[pos], box, gx)

    def stop(self, pos: int, card: Card, box: Box, gx: float) -> None:
        """The mark of a line that ends, with the reason beside it unless the card is in the last column."""
        plate, e, y = self.plate, em(self.name_pt), box.y + box.h / 2
        if card.gen == self.depth or card.kind == "unknown":
            plate.lines.append(Line([(box.right, y - box.h * 0.3), (box.right, y + box.h * 0.3)], "ink-soft", self.step_pt * 2))
            return
        x = box.right + min(gx * 0.5, e * 0.9)
        plate.lines.append(Line([(box.right, y), (x, y)], "ink-soft", self.step_pt))
        plate.lines.append(Line([(x, y - e * 0.35), (x, y + e * 0.35)], "ink-soft", self.step_pt))
        if self.marking < _REASONS:
            return
        left, reason = x + e * 0.35, self.reason(pos)
        room = box.right + gx + box.w - left
        rows = plate.wrap(reason, "sans", self.why_pt, room, "regular", 2) if reason else []
        if rows is None or plate.measure(self.words["stops"], "sans", self.why_pt, "bold") > room:
            raise Fit()
        lh = line_height_mm(self.why_pt)
        if (1 + len(rows)) * lh > box.h + self.vg:
            raise Fit()
        top = y - (1 + len(rows)) * lh / 2
        plate.add_text(self.words["stops"], left, top, "sans", self.why_pt, "ink", "bold")
        for n, row in enumerate(rows, 1):
            plate.add_text(row, left, top + n * lh, "sans", self.why_pt, "ink-soft")

    def legend(self, bottom: float) -> float:
        """What the patterns mean, in rows above the footer, only for those the chart has. Returns the new bottom."""
        plate, size = self.plate, self.fmt.label_pt
        used = set(self.steps().values())
        items = [s for s in _STEPS if s in used and s in self.words]
        if self.chart.uncertain:
            items.append("behind")
        e, lh = em(size), line_height_mm(size)
        left, right = plate.inset, self.fmt.width - plate.inset
        rows: List[List[Tuple[float, str]]] = [[]]
        x = left
        for item in items:
            w = e * 3.2 + plate.measure(self.words[item], "sans", size)
            if x > left and x + w > right:
                rows.append([])
                x = left
            rows[-1].append((x, item))
            x += w + e * 1.6
        if not items:
            return bottom
        top = bottom - len(rows) * lh * 1.15
        for n, row in enumerate(rows):
            y = top + n * lh * 1.15
            for x, item in row:
                if item == "behind":
                    self.swatches.append(Shape(Box(x, y + lh * 0.15, e * 2.6, lh * 0.7), "person", "uncertain", "", None, "paper"))
                else:
                    self.step_line(item, [(x, y + lh / 2), (x + e * 2.6, y + lh / 2)])
                plate.add_text(self.words[item], x + e * 3.2, y, "sans", size, "ink-soft")
        self.legend_top = top
        return top - e

    def natural(self) -> Tuple[float, float]:
        """(one-line card width, narrowest card width) for these sizes."""
        plate = self.plate
        longest = word = 0.0
        for c in self.chart.cards():
            if c.kind == "blank":
                continue
            row, narrow = (self.row_width(*self.top_row(c, room)) for room in (math.inf, 0.0))
            meta = c.years if self.compact or c.kind == "repeat" else \
                (c.years + (" \u00b7 " + c.place if c.place else ""))
            if c.kind == "repeat":
                meta = self.cs["repeat"].format(ref=f"{self.chart.prefix}\u00a0{c.repeat_of}")
            longest = max(longest, row, plate.measure(c.name, "serif", self.name_pt, "bold"),
                          plate.measure(meta, "sans", self.det_pt))
            word = max([word, narrow, plate.measure(self.meta_min(c), "sans", self.det_pt)]
                       + [plate.measure(w, "serif", self.name_pt, "bold") for w in c.name.split()])
        frame = 1.6 + 2 * self.pad + 0.4
        return longest + frame, word + frame

    def meta_min(self, card: Card) -> str:
        if card.kind == "repeat":
            return self.cs["repeat"].format(ref=f"{self.chart.prefix}\u00a0{card.repeat_of}")
        return "" if self.compact else short_years(card.years)


@explains_signs
def layout_pedigree(chart: AncestorChart, layout: str = "poster", theme: Optional[str] = None, auto: bool = True,
                    colors: Optional[Dict[int, str]] = None) -> Sheet:
    """Lay the pedigree out at final size. With `auto` it keeps as many of the chart's generations as fit;
    otherwise exactly the chart's generations, or ChartDoesNotFit naming the depth that fits."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    fmt, fonts = PLATE_FORMATS[layout], _fonts(theme)
    s = wing_strings(chart.locale)
    want = chart.generations

    def attempt(d: int) -> Optional[Tuple[Any, AncestorChart, bool, int, float]]:
        """The most marking that keeps this depth, and type at least three quarters as large as without it."""
        plain = search(d, _LINES)
        if plain is None or not chart.marked:
            return plain
        for marking in (_ALL, _REASONS, _LEGEND):
            found = search(d, marking, plain[2], plain[4] * 0.75)
            if found:
                return found
        return plain

    def search(d: int, marking: int, may_compact: bool = True, smallest: float = 0) -> Optional[Tuple[Any, AncestorChart, bool, int, float]]:
        shown = chart.limited(d)
        gens = generations_label(max(c.gen for c in shown.cards()) + 1, shown.locale)
        header = (s["title_pedigree"].format(name=shown.focus.name) if shown.given else shown.title,
                  s["subtitle_pedigree"].format(gens=gens, prefix=shown.prefix))
        footer = (s["caption_pedigree"].format(gens=gens), footer_surnames(shown), notes(shown, True))
        if marking >= _LEGEND and shown.uncertain_people and shown.audience != "shared":
            words = CHART_WORDS.get(shown.locale, CHART_WORDS["en"])
            footer[2].append(words["count"].format(n=shown.uncertain_people, all=shown.known_people))
        for compact in (False, True) if may_compact else (False,):
            for name_pt in (size for size in fmt.sizes() if size >= smallest):
                probe = _Pedigree(shown, fmt, fonts, name_pt, compact, colors or {}, header, footer, marking)
                natural, narrow = probe.natural()
                room = (fmt.width - 2 * fmt.margin - d * probe.gx) / (d + 1)
                cw = min(room, natural * 1.15)
                if cw < narrow - EPS:
                    continue
                try:
                    return _Pedigree(shown, fmt, fonts, name_pt, compact, colors or {}, header, footer,
                                     marking).build(round(cw, 2)), shown, compact, marking, name_pt
                except Fit:
                    continue
        return None

    want = min(want, max(c.gen for c in chart.cards()))   # no deeper than the recorded ancestors reach
    # Depth 0 only for a person with no recorded parents; parents that do not fit are refused, not dropped.
    for d in range(want, 0 if want else -1, -1) if auto else [want]:
        found = attempt(d)
        if found is None:
            continue
        page, shown, compact, marking, _ = found
        warnings = list(shown.warnings)
        left_out = [text for level, text, there in (
            (_ALL, "the words on the connectors", set(shown.steps.values()) & set(_WORDED)),
            (_REASONS, "the reasons why lines end", shown.ends),
            (_LEGEND, "the legend", shown.steps)) if there and marking < level]
        if left_out:
            warnings.append(f"Left out {', '.join(left_out)} so {d} ancestor generations stay legible. "
                            + ("Patterns still tell the steps apart." if marking >= _LEGEND else "docs/couple-chart.md explains the patterns."))
        if compact:
            warnings.append(f"Using compact cards (years beside the number, no place) so {d} ancestor generations "
                            f"fit at {fmt.min_pt} pt or larger.")
        if d < want:
            warnings.append(f"Showing {d} of the {want} ancestor generations so the type stays at {fmt.min_pt} pt "
                            "or larger.")
        title = s["title_pedigree"].format(name=shown.focus.name) if shown.given else shown.title
        sheet = _finish(fmt, [page], d, PlateChart(title, shown.locale, shown.project_name, shown.audience), fonts,
                        warnings)
        sheet.people = [c for c in shown.cards() if c.kind != "blank"]
        sheet.continued = shown.continued
        sheet.ancestry = shown
        return sheet
    fitting = None
    if not auto:
        for d in range(want - 1, 0, -1):
            if attempt(d) is not None:
                fitting = d
                break
    raise ChartDoesNotFit(
        f"{want} ancestor generations do not fit the {layout} pedigree at {fmt.min_pt} pt or larger. "
        + (f"It holds {fitting} here: use --generations {fitting} " if fitting else "Use ")
        + "or the poster layout.")
