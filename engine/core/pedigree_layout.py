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
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from .ancestry import AncestorChart
from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, detail_pt, em
from .chart_text import line_height_mm
from .couple_chart import Card, ChartDoesNotFit, chart_strings
from .couple_layout import EPS, Box, Shape, Sheet, _fonts
from .descendant_layout import PlateChart, generations_label
from .wing_layout import _finish, footer_surnames, notes, stack, wing_strings
from .year_text import explains_signs, fitting_years, short_years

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
                 compact: bool, colors: Dict[int, str], header, footer):
        self.chart, self.fmt, self.compact, self.colors = chart, fmt, compact, colors
        self.plate = Plate(fmt, fonts)
        self.name_pt, self.det_pt = name_pt, detail_pt(fmt, name_pt)
        self.num_pt = max(fmt.min_pt, round(name_pt * 0.72, 2))
        e = em(name_pt)
        self.pad = e * 0.4
        self.vg = e * 0.35
        self.gx = e * 0.8
        self.header_text, self.footer_text = header, footer
        self.cs = chart_strings(chart.locale)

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

    def height(self, cards: List[Card], inner: float) -> float:
        tallest = max(sum(line_height_mm(r[1]) for r in self.lines(c, inner)) for c in cards if c.kind != "blank")
        return line_height_mm(self.num_pt) + tallest + 2 * self.pad

    def build(self, cw: float):
        chart, plate = self.chart, self.plate
        title, subtitle = self.header_text
        caption, surnames, note_lines = self.footer_text
        body_top = plate.header(title, subtitle)
        body_bottom = plate.footer(caption, surnames, note_lines)
        bar = plate.bar_width(cw)
        inner = cw - bar - 2 * self.pad
        cards = {c.pos: c for c in chart.cards()}
        ch = self.height(list(cards.values()), inner)
        ext, place = stack(cards, 1, lambda pos: ch, self.vg)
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
        for pos, card in sorted(cards.items()):
            box = Box(left + card.gen * (cw + gx), centers[pos] - ch / 2, cw, ch)
            if card.kind == "blank":
                plate.shapes.append(Shape(box, "blank", "none", "", card, "paper"))
                continue
            side = self.colors.get(pos) or ("a" if card.side in ("", "a") else "b")
            kind = {"repeat": "repeat", "withheld": "withheld"}.get(card.kind, "person")
            if card.kind in ("unknown", "unnamed"):
                kind, side = card.kind, ""
            plate.shapes.append(Shape(box, kind, card.evidence, side, card, "paper-deep"))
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
            for font, size, style, color, text in self.lines(card, inner):
                plate.add_text(text, x, y, font, size, color, style)
                y += line_height_mm(size)
        for t in plate.texts:
            if not safe.contains(t.box):
                raise Fit()
        return plate.page()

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

    def attempt(d: int) -> Optional[Tuple[Any, AncestorChart, bool]]:
        shown = chart.limited(d)
        gens = generations_label(max(c.gen for c in shown.cards()) + 1, shown.locale)
        header = (s["title_pedigree"].format(name=shown.focus.name) if shown.given else shown.title,
                  s["subtitle_pedigree"].format(gens=gens, prefix=shown.prefix))
        footer = (s["caption_pedigree"].format(gens=gens), footer_surnames(shown), notes(shown, True))
        for compact in (False, True):
            for name_pt in fmt.sizes():
                probe = _Pedigree(shown, fmt, fonts, name_pt, compact, colors or {}, header, footer)
                natural, narrow = probe.natural()
                room = (fmt.width - 2 * fmt.margin - d * probe.gx) / (d + 1)
                cw = min(room, natural * 1.15)
                if cw < narrow - EPS:
                    continue
                try:
                    return _Pedigree(shown, fmt, fonts, name_pt, compact, colors or {}, header,
                                     footer).build(round(cw, 2)), shown, compact
                except Fit:
                    continue
        return None

    want = min(want, max(c.gen for c in chart.cards()))   # no deeper than the recorded ancestors reach
    # Depth 0 only for a person with no recorded parents; parents that do not fit are refused, not dropped.
    for d in range(want, 0 if want else -1, -1) if auto else [want]:
        found = attempt(d)
        if found is None:
            continue
        page, shown, compact = found
        warnings = list(shown.warnings)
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
