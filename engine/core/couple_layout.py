"""Geometry for the couple chart: the same composition as a 70 × 50 cm poster or a two-page A4 book spread.

The couple sit in the middle, the left partner's ancestors spread to the left in generation columns and the right
partner's to the right. The children of the union are listed under the couple. All measurements are millimetres
at final size, and every text is measured with the theme's real font widths (chart_text), so the layout knows
the smallest type it prints. When the requested generations do not fit at the format's minimum type size, the
layout drops generations (auto) or refuses with the choices (explicit), and never shrinks type below it.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .book_themes import get_theme
from .chart_text import ellipsize, family_for, line_height_mm, width_mm, wrap
from .couple_chart import (Card, ChartDoesNotFit, CoupleChart, chart_strings, children_label, generations_label,
                           living_shown, privacy_notes)
from .year_text import add_legend, explains_signs, fitting_years

EPS = 0.01


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def contains(self, other: "Box") -> bool:
        return (other.x >= self.x - EPS and other.y >= self.y - EPS and other.right <= self.right + EPS
                and other.bottom <= self.bottom + EPS)

    def overlaps(self, other: "Box") -> bool:
        return (self.x < other.right - EPS and other.x < self.right - EPS and self.y < other.bottom - EPS
                and other.y < self.bottom - EPS)

    def moved(self, dx: float) -> "Box":
        return Box(self.x + dx, self.y, self.w, self.h)


@dataclass
class Text:
    text: str
    x: float          # left edge of the text
    y: float          # top of the line box
    w: float
    h: float
    font: str         # serif | sans | mono
    size_pt: float
    color: str = "ink"
    style: str = "regular"
    tracking: float = 0.0
    rotate: float = 0.0   # degrees about the box centre; radial charts only

    @property
    def box(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)


@dataclass
class Shape:
    box: Box
    kind: str                       # card kind, or a legend swatch kind
    evidence: str = ""
    side: str = ""
    card: Optional[Card] = None
    fill: str = "paper"


@dataclass
class Line:
    points: List[Tuple[float, float]]
    color: str = "line-strong"
    width_pt: float = 0.6
    dashed: bool = False
    dash: Optional[Tuple[float, float]] = None   # explicit dash and gap in mm, for thick bars


@dataclass
class Page:
    trim_w: float
    trim_h: float
    safe: Box
    texts: List[Text] = field(default_factory=list)
    cards: List[Shape] = field(default_factory=list)
    swatches: List[Shape] = field(default_factory=list)
    lines: List[Line] = field(default_factory=list)
    rules: List[Line] = field(default_factory=list)
    dots: List[Tuple[float, float, float, str]] = field(default_factory=list)   # (x, y, radius, colour)
    wedges: List[Any] = field(default_factory=list)   # radial.Wedge, drawn under the rules


@dataclass
class Sheet:
    layout: str
    pages: List[Page]
    trim_mm: Tuple[int, int]
    bleed_mm: int
    generations: int            # ancestor generations drawn
    min_pt: float
    chart: CoupleChart
    fonts: Dict[str, str]
    warnings: List[str] = field(default_factory=list)
    spacing: str = "compact"
    paper_scale: Optional[float] = None     # against the 70 x 50 cm poster, for an A size


def _figure_height(page: "Page") -> float:
    boxes = [c.box for c in page.cards]
    return (max(b.bottom for b in boxes) - min(b.y for b in boxes)) if boxes else 0.0


def drawn_depth(chart: CoupleChart) -> int:
    """Ancestor generations that hold someone on the chart; empty and unknown slots do not count."""
    return max([c.gen for c in chart.ancestors if c.kind in ("person", "withheld", "repeat")] or [0])


@dataclass(frozen=True)
class Format:
    name: str
    width: float              # whole composition (both pages for a spread)
    height: float
    page_w: float
    bleed: int
    margin: float             # outer and top safe margin
    bottom: float
    gutter: float             # text keep-out on each side of the fold (spread only)
    header: float
    footer: float
    center_gap: float
    partner_w: float
    col_gap: float
    vgap: float
    pad: float
    bar: float
    partner_pt: float
    gen_pt: Tuple[float, ...]
    min_name: float
    min_detail: float
    detail_ratio: float
    title_pt: float
    kicker_pt: float
    subtitle_pt: float
    note_pt: float
    child_pt: float
    max_generations: int
    line_pt: float
    # A small tree grows instead of floating in white space: the partners' type may reach this multiple of
    # partner_pt, their cards widen up to partner_grow times, and a generation column is at most max_col wide.
    max_partner_scale: float = 1.45
    partner_grow: float = 1.0
    max_col: float = 1000.0
    # Spacing profile. The defaults reproduce the compact layout; a sparse poster tries airier profiles first.
    spacing: str = "compact"
    leading: float = 1.0          # line height multiplier
    label_ratio: float = 1.0      # register-number size against the detail size
    note_gap: float = 1.2         # partner card to the other-union note
    section_gap: float = 7.0      # notes to the children's rule
    head_gap: float = 2.0         # children's heading to their cards
    head_offset: float = 0.0      # union rule to the children's heading
    child_row_gap: float = -1.0   # between rows of children; -1 means twice vgap


FORMATS: Dict[str, Format] = {
    "poster": Format(
        name="poster", width=700, height=500, page_w=700, bleed=3, margin=14, bottom=14, gutter=0,
        header=54, footer=36, center_gap=20, partner_w=82, col_gap=5.5, vgap=2.4, pad=2.0, bar=1.6,
        partner_pt=19, gen_pt=(16, 14, 12.5, 11.5, 11, 10.5, 10.5), min_name=10.5, min_detail=10.0,
        detail_ratio=0.84, title_pt=54, kicker_pt=12, subtitle_pt=16, note_pt=11, child_pt=13,
        max_generations=7, line_pt=0.8, max_partner_scale=2.6, partner_grow=1.7, max_col=130),
    "spread": Format(
        name="spread", width=420, height=297, page_w=210, bleed=3, margin=13, bottom=14, gutter=14,
        header=21, footer=27, center_gap=28, partner_w=41, col_gap=3.4, vgap=1.2, pad=1.1, bar=1.0,
        partner_pt=10.5, gen_pt=(9.2, 8.6, 8.0, 7.6, 7.4), min_name=7.4, min_detail=7.0,
        detail_ratio=0.88, title_pt=19, kicker_pt=7, subtitle_pt=8.5, note_pt=7.0, child_pt=8.8,
        max_generations=4, line_pt=0.5, max_partner_scale=1.8, partner_grow=1.3, max_col=62, section_gap=4.0),
}

# A sparse poster takes the airiest profile that still fits at standard type size or larger: the airy profile has
# the approved spacing for a one- or two-generation sheet, the roomy one sits between it and the compact layout.
# A dense tree falls back to compact, so it keeps its depth and its type floors. The spread has one profile.
_PROFILES: Dict[str, Tuple[Format, ...]] = {
    "poster": (
        replace(FORMATS["poster"], spacing="airy", center_gap=44, col_gap=26, vgap=25, pad=8, bar=1.0,
                max_partner_scale=2.09, detail_ratio=0.72, child_pt=13.45, footer=61, line_pt=1.5, max_col=135,
                leading=1.16, label_ratio=0.78, note_gap=5, section_gap=18, head_gap=12, head_offset=8,
                child_row_gap=6),
        replace(FORMATS["poster"], spacing="roomy", center_gap=32, col_gap=15, vgap=12, pad=5, bar=1.2,
                max_partner_scale=2.3, detail_ratio=0.78, footer=48, line_pt=1.1, max_col=132,
                leading=1.08, label_ratio=0.88, note_gap=3, section_gap=12, head_gap=6, head_offset=4,
                child_row_gap=5),
        FORMATS["poster"],
    ),
    "spread": (FORMATS["spread"],),
}

# The A sizes are the poster drawn for other paper: laid out in the poster's own units on a sheet of the paper's
# shape, with the type floor that is legible at that size, and then scaled. A large sheet therefore holds more people.
PAPER: Dict[str, Tuple[int, int, float]] = {"a3": (420, 297, 8.0), "a2": (594, 420, 9.0), "a1": (841, 594, 10.0),
                                            "a0": (1189, 841, 11.0)}


def _paper(layout: str) -> Tuple[Tuple[Format, ...], float]:
    """The poster's profiles for this paper, in the poster's units, and the scale to the real size."""
    width, height, floor = PAPER[layout]
    scale = min(width / FORMATS["poster"].width, height / FORMATS["poster"].height)
    least = floor / scale
    return tuple(replace(
        p, width=width / scale, page_w=width / scale, height=height / scale, min_name=least, min_detail=least,
        partner_pt=max(p.partner_pt, least), gen_pt=tuple(max(pt, least) for pt in p.gen_pt),
        kicker_pt=max(p.kicker_pt, least), subtitle_pt=max(p.subtitle_pt, least), note_pt=max(p.note_pt, least),
        child_pt=max(p.child_pt, least)) for p in _PROFILES["poster"]), scale


def _scaled(sheet: "Sheet", layout: str, scale: float) -> "Sheet":
    """The finished sheet at the size of its paper."""
    width, height, _ = PAPER[layout]

    def box(b: Box) -> Box:
        return Box(b.x * scale, b.y * scale, b.w * scale, b.h * scale)

    def line(ln: Line) -> Line:
        return replace(ln, points=[(x * scale, y * scale) for x, y in ln.points], width_pt=ln.width_pt * scale)

    page, = sheet.pages
    drawn = Page(width, height, box(page.safe),
                 [replace(t, x=t.x * scale, y=t.y * scale, w=t.w * scale, h=t.h * scale, size_pt=t.size_pt * scale,
                          tracking=t.tracking * scale) for t in page.texts],
                 [replace(s, box=box(s.box)) for s in page.cards], [replace(s, box=box(s.box)) for s in page.swatches],
                 [line(ln) for ln in page.lines], [line(ln) for ln in page.rules])
    return replace(sheet, layout=layout, pages=[drawn], trim_mm=(width, height), min_pt=sheet.min_pt * scale,
                   paper_scale=scale)


# Largest first: a sparse tree gets larger type, a dense one shrinks until the outer generations hit the minimum.
_SCALES = (3.2, 2.9, 2.6, 2.35, 2.1, 1.9, 1.7, 1.6, 1.5, 1.42, 1.34, 1.26, 1.19, 1.12, 1.06, 1.0, 0.94, 0.88, 0.82, 0.77, 0.72, 0.68, 0.64, 0.6,
           0.56, 0.52, 0.48, 0.45)


class _Fit(Exception):
    pass


class _Builder:
    def __init__(self, chart: CoupleChart, fmt: Format, fonts: Dict[str, str], scale: float, drop_places: bool):
        self.chart, self.fmt, self.fonts = chart, fmt, fonts
        self.s = chart_strings(chart.locale)
        self.scale, self.drop_places = scale, drop_places
        self.texts: List[Text] = []
        self.shapes: List[Shape] = []
        self.swatches: List[Shape] = []
        self.lines: List[Line] = []
        self.rules: List[Line] = []
        self.warnings: List[str] = []
        f = fmt
        self.body_top = f.margin + f.header
        self.body_bottom = f.height - f.bottom - f.footer
        self.cx = f.width / 2

    # Sizes ---------------------------------------------------------------------------------------------------

    def name_pt(self, gen: int) -> float:
        base = self.fmt.gen_pt[min(gen, len(self.fmt.gen_pt)) - 1]
        # Outer generations reach the minimum first and stay there while inner ones keep shrinking. Ancestors
        # never print larger than the couple: each generation stays below the partners' size.
        cap = self.partner_size() * (0.86 ** gen)
        return max(self.fmt.min_name, round(min(base * self.scale, cap), 2))

    def lh(self, size: float) -> float:
        return line_height_mm(size) * self.fmt.leading

    def label_pt(self, det: float) -> float:
        """Register numbers sit quieter than names on an airy sheet, never below the detail minimum."""
        return max(self.fmt.min_detail, round(det * self.fmt.label_ratio, 2))

    def partner_size(self) -> float:
        size = round(self.fmt.partner_pt * min(max(self.scale, 0.7), self.fmt.max_partner_scale), 2)
        return max(self.fmt.min_name, size) if self.fmt.name == "poster" else size

    def partner_w(self) -> float:
        return self.fmt.partner_w * min(max(self.scale, 1.0), self.fmt.partner_grow)

    def detail_pt(self, name_pt: float) -> float:
        return max(self.fmt.min_detail, round(name_pt * self.fmt.detail_ratio, 2))

    def ref(self, number: Optional[int]) -> str:
        return f"{self.chart.prefix}\u00a0{number}" if number is not None else ""

    # Text helpers ---------------------------------------------------------------------------------------------

    def measure(self, text: str, font: str, size: float, style: str = "regular") -> float:
        return width_mm(text, family_for(self.fonts[font]), size, style)

    def wrapped(self, text: str, font: str, size: float, width: float, style: str = "regular",
                max_lines: int = 3) -> List[str]:
        fam = family_for(self.fonts[font])
        lines = wrap(text, fam, size, width, style, max_lines)
        if lines is None:
            if size > self.fmt.min_name + EPS:
                raise _Fit()   # try smaller type before taking more lines
            # At the minimum size a long name may take extra lines; a word is broken only when it alone is wider
            # than the card.
            lines = wrap(text, fam, size, width, style, max_lines + 3)
            if lines is not None:
                return lines
            lines, current = [], ""
            for ch in text:
                if current and width_mm(current + ch, fam, size, style) > width:
                    lines.append(current)
                    current = ch.lstrip()
                else:
                    current += ch
            lines.append(current)
            if len(lines) > max_lines + 1:
                raise _Fit()
        return lines

    def add_text(self, text: str, x: float, y: float, font: str, size: float, color: str = "ink",
                 style: str = "regular", anchor: str = "start", tracking: float = 0.0) -> Text:
        w = self.measure(text, font, size, style) + tracking * len(text)
        left = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        t = Text(text, left, y, w, self.lh(size), font, size, color, style, tracking)
        self.texts.append(t)
        return t

    # Cards ----------------------------------------------------------------------------------------------------

    def card_lines(self, card: Card, width: float, name_pt: float, partner: bool = False):
        """(font, size, style, color, text, align) rows for a card, top to bottom."""
        det = self.detail_pt(name_pt) if not partner else max(self.fmt.min_detail, round(name_pt * 0.6, 2))
        inner = width - 2 * self.fmt.pad - self.fmt.bar
        rows = []
        tag = f"\u00d7{card.paths}" if card.paths > 1 and card.kind in ("person", "partner") else ""
        # Compact cards (dense trees): number and years share the top line, places and the "+N" line go.
        compact = self.drop_places and not partner
        if compact and card.more:
            tag = (tag + " " if tag else "") + f"+{card.more}"
        if card.kind == "blank":
            return [("sans", det, "regular", "ink-soft", "", "start", "")]   # a slot with nothing to say
        if card.kind in ("unknown", "unnamed"):
            if compact:
                rows.append(("sans", det, "italic", "ink-soft", f"{self.ref(card.number)} \u00b7 {card.name}", "start",
                             ""))
                return rows
            rows.append(("mono", self.label_pt(det), "regular", "ink-soft", self.ref(card.number), "start", ""))
            for line in self.wrapped(card.name, "sans", det, inner, "italic", 2):
                rows.append(("sans", det, "italic", "ink-soft", line, "start", ""))
            return rows
        if card.number is not None:
            top = self.ref(card.number)
            if compact and card.years and card.kind == "person":
                room = inner - (self.measure(tag + " ", "sans", det) if tag else 0.0)
                text = fitting_years(f"{top} \u00b7 {card.years}", lambda t: self.measure(t, "sans", det), room)
                if text != f"{top} \u00b7 {card.years}" and self.measure(text, "sans", det) > room:
                    text = text.replace(" \u00b7 ", "\u00b7")   # a last millimetre for a rough year
                rows.append(("sans", det, "regular", "ink-soft", text, "start", tag))
            else:
                rows.append(("mono", self.label_pt(det), "regular", "ink-soft", top, "start", tag))
        if card.kind == "withheld":
            for line in self.wrapped(card.name, "serif", name_pt, inner, "italic", 2):
                rows.append(("serif", name_pt, "italic", "ink-soft", line, "start", ""))
            if card.more and not compact:
                rows.append(("sans", det, "regular", "accent", self.s["more"].format(n=card.more), "start", ""))
            return rows
        style = "bold" if partner else "regular"
        for line in self.wrapped(card.name, "serif", name_pt, inner, style, 4 if self.fmt.name == "poster" else 3):
            rows.append(("serif", name_pt, style, "ink", line, "start", ""))
        if card.kind == "repeat":
            rows.append(("sans", det, "regular", "accent",
                         self.s["repeat"].format(ref=self.ref(card.repeat_of)), "start", ""))
            return rows
        if card.years and not (compact and card.number is not None):
            rows.append(("sans", det, "regular", "ink", fitting_years(card.years, lambda t: self.measure(t, "sans", det), inner),
                         "start", ""))
        if card.place and not compact:
            fam = family_for(self.fonts["sans"])
            lines = wrap(card.place, fam, det, inner, max_lines=3)
            if lines is None:
                lines = [ellipsize(card.place, fam, det, inner)]
                self.warnings.append(f"Shortened place on {self.ref(card.number) or card.name}: {card.place}")
            rows += [("sans", det, "regular", "ink-soft", line, "start", "") for line in lines]
        if card.more and not compact:
            rows.append(("sans", det, "regular", "accent", self.s["more"].format(n=card.more), "start", ""))
        return rows

    def card_height(self, rows) -> float:
        return 2 * self.fmt.pad + sum(self.lh(r[1]) for r in rows)

    def place_card(self, card: Optional[Card], box: Box, rows, kind: str, side: str, fill: str = "paper") -> None:
        self.shapes.append(Shape(box, kind, card.evidence if card else "", side, card, fill))
        x = box.x + self.fmt.bar + self.fmt.pad
        y = box.y + self.fmt.pad
        inner = box.w - 2 * self.fmt.pad - self.fmt.bar
        for font, size, style, color, text, _, tag in rows:
            placed = self.add_text(text, x, y, font, size, color, style)
            if placed.box.right > box.right - self.fmt.pad + EPS:
                raise _Fit()   # a line wider than its card: try smaller type or fewer generations
            if tag:
                tagged = self.add_text(tag, box.right - self.fmt.pad, y, "sans", size, "accent", "bold", "end")
                if tagged.x < x + self.measure(text, font, size) + 0.8:
                    raise _Fit()
            y += self.lh(size)
        if y > box.bottom - self.fmt.pad + EPS or inner <= 0:
            raise _Fit()

    # Composition ----------------------------------------------------------------------------------------------

    def build(self) -> None:
        f, chart = self.fmt, self.chart
        G = max([c.gen for c in chart.ancestors] or [0])
        G = max(G, 1)
        pw = self.partner_w()
        partner_left_a = self.cx - f.center_gap / 2 - pw
        partner_right_b = self.cx + f.center_gap / 2 + pw
        col_w = min((partner_left_a - f.margin - G * f.col_gap) / G, f.max_col)
        if col_w < 18:
            raise _Fit()
        self.header()
        self.footer()
        center = self.center_block(partner_left_a, partner_right_b)
        for side in ("a", "b"):
            self.side_tree(side, col_w, partner_left_a, partner_right_b, center)

    def header(self) -> None:
        f, s, chart = self.fmt, self.s, self.chart
        recorded = max(chart.recorded_generations.values() or [0])
        shown = drawn_depth(chart)   # what the sheet holds, not the capacity that was requested
        gens = s["generations_of"].format(n=shown, total=recorded) if recorded > shown \
            else generations_label(shown, chart.locale, of="ancestors")
        bits = [s["union"].format(year=chart.union_year) if chart.union_year else "", chart.union_place, gens]
        subtitle = " \u00b7 ".join(b for b in bits if b)
        kicker = s["kicker"].upper()
        top = f.margin
        if f.name == "poster":
            self.add_text(kicker, self.cx, top, "sans", f.kicker_pt, "gold", "bold", "middle", tracking=0.9)
            size = f.title_pt
            while self.measure(chart.title, "serif", size) > f.width - 2 * f.margin - 40 and size > 28:
                size -= 2
            self.add_text(chart.title, self.cx, top + 7, "serif", size, "ink", anchor="middle")
            self.add_text(subtitle, self.cx, top + 7 + self.lh(size) + 1.5, "sans", f.subtitle_pt, "ink-soft",
                          anchor="middle")
            y = f.margin + f.header - 5
            self.rules.append(Line([(f.margin, y), (f.width - f.margin, y)], "gold", 0.6))
        else:
            left, right_edge = f.margin, f.width - f.margin
            self.add_text(kicker, left, top, "sans", f.kicker_pt, "gold", "bold", tracking=0.5)
            size = f.title_pt
            limit = f.page_w - f.margin - f.gutter
            while self.measure(chart.title, "serif", size) > limit and size > 12:
                size -= 1
            self.add_text(chart.title, left, top + 4, "serif", size, "ink")
            for line_no, line in enumerate(self.wrapped(subtitle, "sans", f.subtitle_pt, limit, max_lines=2)):
                self.add_text(line, right_edge, top + 4 + line_no * self.lh(f.subtitle_pt) + 3, "sans",
                              f.subtitle_pt, "ink-soft", anchor="end")
            y = f.margin + f.header - 3
            self.rules.append(Line([(f.margin, y), (f.page_w - f.gutter, y)], "gold", 0.5))
            self.rules.append(Line([(f.page_w + f.gutter, y), (f.width - f.margin, y)], "gold", 0.5))

    def notes(self) -> List[str]:
        s, chart = self.s, self.chart
        out = [s["numbers_book"].format(prefix=chart.prefix) if chart.numbering == "book" else s["numbers_chart"]]
        if any(c.kind == "repeat" for c in chart.ancestors):
            out.append(s["repeat_note"])
        if chart.audience != "shared":
            out += privacy_notes(chart.locale, bool(chart.privacy.get("withheld")), chart.name_living,
                                 bool(living_shown(chart, chart.cards()) or chart.living_spouses))
        cont = chart.continued
        if cont:
            refs = ", ".join(f"{self.ref(c['number'])} (+{c['more']})" for c in cont[:10])
            out.append(s["continued"].format(refs=refs + (", \u2026" if len(cont) > 10 else "")))
        return out

    def legend_items(self) -> List[Tuple[str, str]]:
        s, kinds = self.s, {(c.kind, c.evidence) for c in self.chart.cards()}
        evid = {e for _, e in kinds}
        items = [("doc", s["legend_doc"]), ("prob", s["legend_prob"]), ("fam", s["legend_fam"]),
                 ("unverified", s["legend_unverified"])]
        items = [i for i in items if i[0] in evid] or items[:1]
        if any(k == "repeat" for k, _ in kinds):
            items.append(("repeat", s["legend_repeat"]))
        if any(k == "unknown" for k, _ in kinds):
            items.append(("unknown", s["legend_unknown"]))
        if any(k == "unnamed" for k, _ in kinds):
            items.append(("unnamed", s["legend_unnamed"]))
        if "withheld" in evid:
            items.append(("withheld", s["legend_withheld"]))
        if any(c.uncertain_link for c in self.chart.ancestors):
            items.append(("uncertain", s["legend_uncertain"]))
        return items

    def legend(self, x: float, y: float, max_x: float) -> float:
        f = self.fmt
        size = f.note_pt
        sw, sh = (9.0, 5.2) if f.name == "poster" else (5.6, 3.4)
        line_h = max(sh, self.lh(size)) + (2.6 if f.name == "poster" else 1.4)
        cx, cy = x, y
        for kind, label in self.legend_items():
            need = sw + 1.8 + self.measure(label, "sans", size) + (8 if f.name == "poster" else 4.5)
            if cx + need > max_x and cx > x:
                cx, cy = x, cy + line_h
            box = Box(cx, cy + (self.lh(size) - sh) / 2, sw, sh)
            if kind == "uncertain":
                self.rules.append(Line([(cx, box.y + sh / 2), (cx + sw, box.y + sh / 2)], "line-strong",
                                       f.line_pt, dashed=True))
            else:
                self.swatches.append(Shape(box, kind, kind, "", None, "paper-deep" if kind == "withheld" else
                                           "paper"))
            self.add_text(label, cx + sw + 1.8, cy, "sans", size, "ink-soft")
            cx += need
        return cy + self.lh(size)

    def footer(self) -> None:
        f = self.fmt
        top = f.height - f.bottom - f.footer + (4 if f.name == "poster" else 3)
        size = f.note_pt
        if f.name == "poster":
            self.rules.append(Line([(f.margin, top - 2.5), (f.width - f.margin, top - 2.5)], "gold", 0.6))
            notes_x = f.width / 2 + 10
            self.legend(f.margin, top + 1, notes_x - 14)
            width = f.width - f.margin - notes_x
        else:
            self.rules.append(Line([(f.margin, top - 1.5), (f.page_w - f.gutter, top - 1.5)], "gold", 0.5))
            self.rules.append(Line([(f.page_w + f.gutter, top - 1.5), (f.width - f.margin, top - 1.5)], "gold", 0.5))
            self.legend(f.page_w + f.gutter, top + 0.5, f.width - f.margin)
            notes_x = f.margin
            width = f.page_w - f.gutter - f.margin
        y = top + 1 if f.name == "poster" else top + 0.5
        lines = [line for note in self.notes() for line in self.wrapped(note, "sans", size, width, max_lines=4)]
        for line in add_legend(lines, lambda t: self.measure(t, "sans", size) <= width):
            self.add_text(line, notes_x, y, "sans", size, "ink-soft")
            y += self.lh(size)
        if y > f.height - f.bottom + EPS:
            raise _Fit()

    def center_block(self, left_a: float, right_b: float) -> float:
        f, chart, s = self.fmt, self.chart, self.s
        pw = self.partner_w()
        size = self.partner_size()
        rows = {side: self.card_lines(card, pw, size, partner=True)
                for side, card in (("a", chart.partner_a), ("b", chart.partner_b))}
        ph = max(self.card_height(r) for r in rows.values())
        child_pt = max(f.min_name, round(f.child_pt * min(max(self.scale, 0.75), f.max_partner_scale * 0.9), 2))
        child_det = self.detail_pt(child_pt)
        note_rows = {}
        for side in ("a", "b"):
            lines = []
            for name, year, n in chart.other_unions.get(side, []):
                text = s["also_married"].format(name=name) + (f" {year}" if year else "")
                if n:
                    text += " \u00b7 " + children_label(n, chart.locale)
                lines += self.wrapped(text, "sans", child_det, pw, "italic", 3)
            note_rows[side] = lines
        notes_h = max(len(v) for v in note_rows.values()) * self.lh(child_det)
        # Children: two columns under the partners, in reading order.
        kid_rows = [self.card_lines(c, pw, child_pt) for c in chart.children]
        kid_rows = [[r for r in rows_ if r[0] != "mono"] for rows_ in kid_rows]
        heights = [self.card_height(r) for r in kid_rows]
        pairs = [heights[i:i + 2] for i in range(0, len(heights), 2)]
        row_gap = f.child_row_gap if f.child_row_gap >= 0 else 2 * f.vgap
        kids_h = sum(max(p) for p in pairs) + row_gap * max(len(pairs) - 1, 0)
        head_size = child_det
        union_bits = [s["union"].format(year=chart.union_year) if chart.union_year else "", chart.union_place]
        union_text = " \u00b7 ".join(b for b in union_bits if b)
        head_lines = {"a": self.wrapped(s["children"].upper(), "sans", head_size, pw, "bold", 2),
                      "b": self.wrapped(union_text, "sans", head_size, pw, "regular", 2) if union_text else []}
        head_h = max(len(v) for v in head_lines.values()) * self.lh(head_size) + f.head_gap + f.head_offset
        # Withheld children are neither drawn nor counted on the chart; the author's report has the counts.
        has_kids = bool(chart.children)
        gap = f.section_gap + (f.note_gap - 1.2)   # the compact profile keeps its earlier 1.2 mm note offset
        below = notes_h + ((gap + head_h + kids_h) if has_kids else 0)
        block = ph + below
        body = self.body_bottom - self.body_top
        if block > body:
            raise _Fit()
        top = self.body_top + (body - block) / 2
        union_y = top + ph / 2
        boxes = {"a": Box(left_a, top, pw, ph), "b": Box(right_b - pw, top, pw, ph)}
        for side, card in (("a", chart.partner_a), ("b", chart.partner_b)):
            self.place_card(card, boxes[side], rows[side], "partner", side, "paper-deep")
        self.lines.append(Line([(boxes["a"].right, union_y), (boxes["b"].x, union_y)], "gold", f.line_pt * 1.6))
        if f.name == "poster":
            self.add_text("\u00d7", self.cx, union_y - self.lh(16) - 0.6, "serif", 16, "gold", anchor="middle")
        y = top + ph + f.note_gap
        for side in ("a", "b"):
            yy = y
            for line in note_rows[side]:
                self.add_text(line, boxes[side].x, yy, "sans", child_det, "ink-soft", "italic")
                yy += self.lh(child_det)
        if not has_kids:
            return union_y
        y = top + ph + notes_h + gap
        if f.gutter == 0:
            # On a spread this drop would sit in the fold, so the union line and the rule carry the link alone.
            self.lines.append(Line([(self.cx, union_y), (self.cx, y - 1.2)], "gold", f.line_pt))
        self.rules.append(Line([(boxes["a"].x, y - 1.2), (boxes["b"].right, y - 1.2)], "gold", f.line_pt))
        for side in ("a", "b"):
            yy = y + f.head_offset
            for line in head_lines[side]:
                self.add_text(line, boxes[side].x, yy, "sans", head_size, "gold" if side == "a" else "ink-soft",
                              "bold" if side == "a" else "regular")
                yy += self.lh(head_size)
        y += head_h
        for i, pair in enumerate(pairs):
            row_h = max(pair)
            for j, h in enumerate(pair):
                idx = 2 * i + j
                box = Box(boxes["a" if j == 0 else "b"].x, y, pw, heights[idx])
                self.place_card(chart.children[idx], box, kid_rows[idx], "child", "")
            y += row_h + (f.child_row_gap if f.child_row_gap >= 0 else 2 * f.vgap)
        return union_y

    def side_tree(self, side: str, col_w: float, left_a: float, right_b: float, union_y: float) -> None:
        f, chart = self.fmt, self.chart
        cards = {c.pos: c for c in chart.ancestors if c.side == side}
        root = 2 if side == "a" else 3
        partner = chart.partner_a if side == "a" else chart.partner_b
        rows: Dict[int, list] = {}
        heights: Dict[int, float] = {}
        for pos, card in cards.items():
            r = self.card_lines(card, col_w, self.name_pt(card.gen))
            rows[pos], heights[pos] = r, self.card_height(r)
        ext: Dict[int, float] = {}

        def parents(p: int) -> List[int]:
            return [q for q in (2 * p, 2 * p + 1) if q in cards]

        def extent(p: int) -> float:
            ps = parents(p)
            total = sum(extent(q) for q in ps) + f.vgap * max(len(ps) - 1, 0)
            ext[p] = max(heights.get(p, 0), total)
            return ext[p]

        top_parents = parents(root)
        if not top_parents:
            return
        total = sum(extent(q) for q in top_parents) + f.vgap * (len(top_parents) - 1)
        body = self.body_bottom - self.body_top
        if total > body + EPS:
            raise _Fit()
        start = min(max(union_y - total / 2, self.body_top), self.body_bottom - total)
        centers: Dict[int, float] = {}

        def place(p: int, top: float) -> None:
            ps = parents(p)
            if ps:
                inner_total = sum(ext[q] for q in ps) + f.vgap * (len(ps) - 1)
                y = top + (ext[p] - inner_total) / 2
                for q in ps:
                    place(q, y)
                    y += ext[q] + f.vgap
                c = (centers[ps[0]] + centers[ps[-1]]) / 2
            else:
                c = top + ext[p] / 2
            h = heights[p]
            centers[p] = min(max(c, top + h / 2), top + ext[p] - h / 2)

        y = start
        for q in top_parents:
            place(q, y)
            y += ext[q] + f.vgap

        def column_x(gen: int) -> float:
            if side == "a":
                return left_a - f.col_gap - (gen - 1) * (col_w + f.col_gap) - col_w
            return right_b + f.col_gap + (gen - 1) * (col_w + f.col_gap)

        boxes: Dict[int, Box] = {}
        for pos, card in cards.items():
            box = Box(column_x(card.gen), centers[pos] - heights[pos] / 2, col_w, heights[pos])
            boxes[pos] = box
            fill = "paper-deep" if card.kind == "withheld" else ("hatch" if card.kind == "unnamed" else "paper")
            self.place_card(card, box, rows[pos], card.kind, side, fill)
        partner_box = next(s.box for s in self.shapes if s.card is partner)
        boxes[root] = Box(partner_box.x, union_y - 0.01, partner_box.w, 0.02)
        for child_pos in [root] + sorted(cards):
            ps = parents(child_pos)
            if not ps:
                continue
            child = boxes[child_pos]
            cy = union_y if child_pos == root else child.y + child.h / 2
            edge = child.x if side == "a" else child.right
            mid = edge - f.col_gap / 2 if side == "a" else edge + f.col_gap / 2
            for q in ps:
                pb = boxes[q]
                pin = pb.right if side == "a" else pb.x
                self.lines.append(Line([(edge, cy), (mid, cy), (mid, centers[q]), (pin, centers[q])],
                                       "line-strong", f.line_pt, dashed=cards[q].uncertain_link))


def _paginate(builder: _Builder, fmt: Format) -> List[Page]:
    if fmt.name == "poster":
        safe = Box(fmt.margin, fmt.margin, fmt.width - 2 * fmt.margin, fmt.height - 2 * fmt.margin)
        return [Page(fmt.width, fmt.height, safe, builder.texts, builder.shapes, builder.swatches, builder.lines,
                     builder.rules)]
    pages = []
    for i in range(2):
        x0 = i * fmt.page_w
        inner, outer = fmt.gutter, fmt.margin
        safe = Box(outer if i == 0 else inner, fmt.margin, fmt.page_w - inner - outer, fmt.height - fmt.margin - fmt.bottom)
        on_page = (lambda b, x0=x0: x0 - EPS <= b.x and b.right <= x0 + fmt.page_w + EPS)
        page = Page(fmt.page_w, fmt.height, safe)
        for t in builder.texts:
            if on_page(t.box) or (i == 0 and t.box.x < fmt.page_w and t.box.right > fmt.page_w):
                page.texts.append(Text(t.text, t.x - x0, t.y, t.w, t.h, t.font, t.size_pt, t.color, t.style,
                                       t.tracking))
        for collection, target in ((builder.shapes, page.cards), (builder.swatches, page.swatches)):
            for sh in collection:
                if on_page(sh.box):
                    target.append(Shape(sh.box.moved(-x0), sh.kind, sh.evidence, sh.side, sh.card, sh.fill))
        for collection, target in ((builder.lines, page.lines), (builder.rules, page.rules)):
            for ln in collection:
                xs = [p[0] for p in ln.points]
                if min(xs) < x0 + fmt.page_w + fmt.bleed and max(xs) > x0 - fmt.bleed:
                    target.append(Line([(px - x0, py) for px, py in ln.points], ln.color, ln.width_pt, ln.dashed))
        pages.append(page)
    return pages


def _fonts(theme: Optional[str]) -> Dict[str, str]:
    t = get_theme(theme)
    return {"serif": t.css_vars.get("--serif", "P052"), "sans": t.css_vars.get("--sans", "Nimbus Sans"),
            "mono": t.css_vars.get("--mono", "Noto Sans Mono")}


def _attempt(chart: CoupleChart, fmt: Format, fonts: Dict[str, str],
             profiles: Optional[Tuple[Format, ...]] = None) -> Optional[Sheet]:
    profiles = profiles or (_PROFILES.get(fmt.name, (fmt,)) if FORMATS.get(fmt.name) is fmt else (fmt,))
    compact = profiles[-1]
    # Airier profiles only at standard type size or larger: air never costs legibility or depth.
    candidates = [(p, False, [x for x in _SCALES if x >= 1.0]) for p in profiles[:-1]]
    candidates += [(compact, False, _SCALES), (compact, True, _SCALES)]
    for prof, drop_places, scales in candidates:
        for scale in scales:
            builder = _Builder(chart, prof, fonts, scale, drop_places)
            try:
                builder.build()
            except _Fit:
                continue
            if prof is not compact and any(w.startswith("Shortened place") for w in builder.warnings):
                continue   # air never costs content: a shortened place means this profile does not fit
            pages = _paginate(builder, prof)
            if prof.name == "spread" and any(not p.safe.contains(t.box) for p in pages for t in p.texts):
                continue
            min_pt = min(t.size_pt for p in pages for t in p.texts)
            trim = (int(prof.width), int(prof.height)) if prof.name == "poster" else (int(prof.page_w), int(prof.height))
            warnings = sorted(set(builder.warnings))
            if drop_places:
                warnings.append("Compact cards: places are left out so the names stay legible at this depth.")
            used = _figure_height(pages[0]) / (prof.height - prof.margin - prof.header - prof.bottom - prof.footer)
            if prof.name == "poster" and used < 0.5:
                warnings.append("This tree fills a small part of the poster at the largest type the chart uses. "
                                "The A4 spread, or the extended couple with descendants, uses the space better.")
            return Sheet(prof.name, pages, trim, prof.bleed, drawn_depth(chart), min_pt, chart, fonts, warnings,
                         spacing=prof.spacing)
    return None


@explains_signs
def layout_chart(chart: CoupleChart, layout: str = "poster", theme: Optional[str] = None,
                 auto: bool = True) -> Sheet:
    """Lay the chart out at final size. With `auto`, use the most generations (up to the chart's) that fit at the
    format's minimum type size; otherwise fit exactly the chart's generations or raise ChartDoesNotFit."""
    if layout not in FORMATS and layout not in PAPER:
        raise ValueError(f"Unknown layout {layout!r}")
    profiles, scale = _paper(layout) if layout in PAPER else (None, 1.0)
    fmt, fonts = profiles[-1] if profiles else FORMATS[layout], _fonts(theme)
    legible = f"{fmt.min_detail * scale:g} pt" if profiles else f"{fmt.min_detail} pt"
    want = chart.generations
    start = min(want, fmt.max_generations)
    for g in range(start, 0, -1):
        if not auto and g != want:
            break
        sheet = _attempt(chart.limited(g), fmt, fonts, profiles)
        if sheet:
            if profiles:
                sheet = _scaled(sheet, layout, scale)
            if g < want:
                sheet.warnings.append(f"Showing {g} of the {want} requested generations so the type stays at "
                                      f"{legible} or larger.")
            return sheet
    best = None
    for g in range(min(want, fmt.max_generations), 0, -1):
        if _attempt(chart.limited(g), fmt, fonts, profiles):
            best = g
            break
    other = "poster" if layout == "spread" else "spread"
    raise ChartDoesNotFit(
        f"{want} generations of ancestors do not fit the {layout} at {legible} or larger. "
        + (f"It holds {best} generations here: use --generations {best}, " if best else "Use fewer --generations, ")
        + ("the poster layout, " if other == "poster" else "")
        + "or a chart for one of the partners' parents to continue a line.")
