"""The shared plate and card style of the chart catalogue, for every kind after the couple chart.

A plate is a paper sheet with a centred serif title, a quiet sans subtitle and a fine gold rule; at the foot another
gold rule, a sans caption on the left and the surnames in tracked gold capitals on the right. Cards are light boxes
with a hairline border, the name centred in serif and the years centred below it in sans, and a narrow bar on the
left edge in the card's branch colour: terracotta for the first line, gold for the second, grey for people who
married in. Partners are joined by a short dashed gold line with a "×"; descent leaves the union from a small dot,
runs to a horizontal bar and drops to each child.

The pieces here produce couple_layout's Text, Shape, Line and Page objects, so couple_render writes them. All
measurements are millimetres at final size, and text is measured with the theme's font widths (chart_text). Type
never goes below the format's minimum: 10 pt on the poster and 7 pt on a page.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .chart_text import PT_MM, family_for, line_height_mm, width_mm, wrap
from .couple_layout import EPS, Box, Line, Page, Shape, Text, _fonts
from .year_text import sign_notes

# Branch colours by card side, as couple_render paints the card bar: "a" terracotta, "b" gold, "" grey.
BRANCH_SIDES = ("a", "b")


def branch_side(branch: int) -> str:
    """Bar colour of a branch: the first and every other line terracotta, the second and every other gold."""
    return "" if branch < 0 else BRANCH_SIDES[branch % 2]


def branch_color(branch: int) -> str:
    return "gold" if branch < 0 else ("accent" if branch % 2 == 0 else "gold")


# A third, quieter branch colour per book theme, for descendants next to the two ancestral lines (lifelines). The
# book themes have no such token, so the charts define it here; a custom theme falls back to its soft ink.
QUIET_COLORS = {"heirloom": "#4F6656", "nocturne": "#55685F", "atlas": "#5D7457"}


def quiet_color(theme: Any) -> str:
    return QUIET_COLORS.get(getattr(theme, "name", ""), theme.css_vars.get("--ink-soft", "#6B635B"))


class Fit(Exception):
    """This attempt does not fit; the caller tries smaller type, narrower cards or fewer generations."""


@dataclass(frozen=True)
class PlateFormat:
    name: str
    width: float
    height: float
    bleed: int
    margin: float
    min_pt: float
    title_pt: float
    title_min: float
    subtitle_pt: float
    caption_pt: float
    label_pt: float
    family_pt: float
    names_pt: Tuple[float, ...]     # candidate name sizes, largest first
    line_pt: float
    rule_pt: float
    dot_r: float
    # Larger name sizes, tried first by kinds that let a small tree grow (as the couple chart does) instead of
    # floating in white space. A full tree does not fit them and keeps names_pt.
    grow_pt: Tuple[float, ...] = ()

    def sizes(self, grow: bool = True) -> Tuple[float, ...]:
        return (self.grow_pt if grow else ()) + self.names_pt


PLATE_FORMATS: Dict[str, PlateFormat] = {
    # 70 × 50 cm landscape, the couple chart's poster.
    "poster": PlateFormat(name="poster", width=700, height=500, bleed=3, margin=16, min_pt=10, title_pt=58,
                          title_min=28, subtitle_pt=18, caption_pt=14, label_pt=13, family_pt=19,
                          names_pt=(32, 29, 26, 23.5, 21, 19, 17, 15.5, 14, 13, 12, 11, 10.5),
                          line_pt=1.3, rule_pt=1.0, dot_r=1.3, grow_pt=(48, 44, 40, 36)),
    # One A4 landscape page, the proportions of the approved designs.
    "page": PlateFormat(name="page", width=297, height=210, bleed=3, margin=10, min_pt=7, title_pt=22,
                        title_min=12, subtitle_pt=9.5, caption_pt=8, label_pt=7, family_pt=9.5,
                        names_pt=(14, 13, 12, 11, 10.2, 9.5, 9, 8.5, 8, 7.5),
                        line_pt=0.7, rule_pt=0.55, dot_r=0.6, grow_pt=(21, 19, 17, 15.5)),
}


SMALL_TREE_NOTE = ("This tree fills a small part of the poster at the largest type the chart uses. The A4 page, or a "
                   "chart with more generations, uses the space better.")


def body_share(page: Any) -> Tuple[float, float]:
    """The figure's share of the plate body, between the header and footer rules: (width, height). The figure is
    the cards and the texts inside the body."""
    ys = sorted(r.points[0][1] for r in page.rules if len(r.points) == 2 and abs(r.points[0][1] - r.points[1][1]) < 1e-6
                and abs(r.points[1][0] - r.points[0][0]) > page.safe.w * 0.5)
    if len(ys) < 2:
        return 1.0, 1.0
    top, bottom = ys[0], min(ys[-1], getattr(page, "legend_top", None) or ys[-1])
    xs: List[float] = []
    yy: List[float] = []
    for c in page.cards:
        xs += [c.box.x, c.box.x + c.box.w]
        yy += [c.box.y, c.box.y + c.box.h]
    for t in page.texts:
        if top < t.y + t.h / 2 < bottom:
            xs += [t.x, t.x + t.w]
            yy += [t.y, t.y + t.h]
    if not xs:
        return 0.0, 0.0
    return (max(xs) - min(xs)) / page.safe.w, (max(yy) - min(yy)) / (bottom - top)


def small_tree_warnings(fmt: PlateFormat, pages: Sequence[Any]) -> List[str]:
    """The couple chart's warning for a poster its tree barely fills, for the plate kinds."""
    if fmt.name != "poster" or len(pages) != 1 or max(body_share(pages[0])) >= 0.5:
        return []
    return [SMALL_TREE_NOTE]

# Narrower cards wrap names onto more lines before the type gets smaller.
WIDTH_FACTORS = (1.0, 0.84, 0.7, 0.58)


def detail_pt(fmt: PlateFormat, name_pt: float) -> float:
    return max(fmt.min_pt, round(name_pt * 0.74, 2))


def em(name_pt: float) -> float:
    return name_pt * PT_MM


Row = Tuple[str, float, str, str, str]   # font, size, style, colour, text


class Plate:
    """Collects the texts, cards and lines of one plate page."""

    def __init__(self, fmt: PlateFormat, fonts: Dict[str, str]):
        self.fmt, self.fonts = fmt, fonts
        self.texts: List[Text] = []
        self.shapes: List[Shape] = []
        self.lines: List[Line] = []
        self.rules: List[Line] = []
        self.dots: List[Tuple[float, float, float, str]] = []
        self.warnings: List[str] = []
        self.safe = Box(fmt.margin, fmt.margin, fmt.width - 2 * fmt.margin, fmt.height - 2 * fmt.margin)
        self.inset = round(fmt.width * 0.06, 2)

    # Text --------------------------------------------------------------------------------------------------------

    def measure(self, text: str, font: str, size: float, style: str = "regular", tracking: float = 0.0) -> float:
        return width_mm(text, family_for(self.fonts[font]), size, style) + tracking * len(text)

    def wrap(self, text: str, font: str, size: float, width: float, style: str = "regular",
             max_lines: int = 2) -> Optional[List[str]]:
        return wrap(text, family_for(self.fonts[font]), size, width, style, max_lines)

    def add_text(self, text: str, x: float, y: float, font: str, size: float, color: str = "ink",
                 style: str = "regular", anchor: str = "start", tracking: float = 0.0) -> Text:
        w = self.measure(text, font, size, style, tracking)
        left = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        t = Text(text, left, y, w, line_height_mm(size), font, size, color, style, tracking)
        self.texts.append(t)
        return t

    # Plate frame -------------------------------------------------------------------------------------------------

    def header(self, title: str, subtitle: str, kicker: str = "") -> float:
        """Title, subtitle and the gold rule; returns the top of the body."""
        f = self.fmt
        cx = f.width / 2
        y = f.margin
        if kicker:
            self.add_text(kicker, cx, y, "sans", f.caption_pt, "gold", "bold", "middle", tracking=f.caption_pt * 0.04)
            y += line_height_mm(f.caption_pt) + 0.6
        size = f.title_pt
        limit = f.width - 2 * f.margin
        while self.measure(title, "serif", size) > limit and size > f.title_min:
            size -= 1
        if self.measure(title, "serif", size) > limit:
            raise Fit()
        if title:
            self.add_text(title, cx, y, "serif", size, "ink", anchor="middle")
            y += line_height_mm(size)
        if subtitle:
            lines = self.wrap(subtitle, "sans", f.subtitle_pt, limit, max_lines=2)
            if lines is None:
                raise Fit()
            for line in lines:
                self.add_text(line, cx, y + 0.5, "sans", f.subtitle_pt, "ink-soft", anchor="middle")
                y += line_height_mm(f.subtitle_pt)
        y += em(f.subtitle_pt) * 0.9
        self.rules.append(Line([(self.inset, y), (f.width - self.inset, y)], "gold", f.rule_pt))
        return y + em(f.subtitle_pt) * 1.1

    def footer(self, caption: str, surnames: str, notes: Sequence[str]) -> float:
        """The gold rule, caption, surnames and notes at the foot; returns the bottom of the body."""
        f = self.fmt
        size = f.caption_pt
        lh = line_height_mm(size)
        left, right = max(self.inset, f.margin), min(f.width - self.inset, f.width - f.margin)
        tracking = size * 0.045
        sur_w = self.measure(surnames, "sans", size, "bold", tracking) if surnames else 0.0
        room = right - left - sur_w - 3 * em(size)
        signs = []
        for note in sign_notes():   # no line of its own where it fits, which could cost a generation
            joined = f"{caption} \u00b7 {note}" if caption else note
            if self.measure(joined, "sans", size) <= room:
                caption = joined
            else:
                signs.append(note)
        cap_lines = self.wrap(caption, "sans", size, room, max_lines=2) \
            if caption else []
        if cap_lines is None:
            raise Fit()
        note_lines: List[str] = []
        for note in (*notes, *signs):
            wrapped = self.wrap(note, "sans", size, right - left, max_lines=4)
            if wrapped is None:
                raise Fit()
            note_lines += wrapped
        rows = max(len(cap_lines), 1 if surnames else 0) + len(note_lines)
        top = f.height - f.margin - rows * lh
        rule_y = top - em(size) * 0.8
        self.rules.append(Line([(self.inset, rule_y), (f.width - self.inset, rule_y)], "gold", f.rule_pt))
        y = top
        if surnames:
            self.add_text(surnames, right, y, "sans", size, "gold", "bold", "end", tracking=tracking)
        for line in cap_lines:
            self.add_text(line, left, y, "sans", size, "ink-soft")
            y += lh
        y = top + max(len(cap_lines), 1 if surnames else 0) * lh
        for line in note_lines:
            self.add_text(line, left, y, "sans", size, "ink-soft")
            y += lh
        return rule_y - em(size) * 1.1

    # Cards -------------------------------------------------------------------------------------------------------

    @staticmethod
    def bar_width(w: float) -> float:
        # couple_render paints the bar 1.6 mm wide on cards wider than 50 mm, 1.0 mm otherwise.
        return 1.6 if w > 50 else 1.0

    def pad(self, name_pt: float) -> float:
        return em(name_pt) * 0.42

    def card(self, box: Box, rows: Sequence[Row], kind: str, side: str, card: Any = None,
             fill: str = "paper", evidence: str = "") -> None:
        """A card with its rows centred; raises Fit when a row is wider than the card."""
        self.shapes.append(Shape(box, kind, evidence, side, card, fill))
        bar = self.bar_width(box.w) if card is not None and kind in ("partner", "person", "child", "withheld",
                                                                       "repeat") else 0.0
        inner_left = box.x + bar
        cx = inner_left + (box.w - bar) / 2
        total = sum(line_height_mm(r[1]) for r in rows)
        y = box.y + (box.h - total) / 2
        for font, size, style, color, text in rows:
            t = self.add_text(text, cx, y, font, size, color, style, "middle")
            if t.x < inner_left + 0.3 - EPS or t.box.right > box.right - 0.3 + EPS:
                raise Fit()
            y += line_height_mm(size)

    def union_mark(self, left: float, right: float, y: float, size: float) -> Tuple[float, float]:
        """The dashed gold line with a "×" between two partner cards; returns the point below the "×"."""
        f = self.fmt
        cx = (left + right) / 2
        w = self.measure("\u00d7", "sans", size)
        gap = em(size) * 0.3
        if right - left < w + 2 * gap + 1.0:
            raise Fit()
        lh = line_height_mm(size)
        self.add_text("\u00d7", cx, y - lh / 2, "sans", size, "gold", anchor="middle")
        self.lines.append(Line([(left, y), (cx - w / 2 - gap, y)], "gold", f.line_pt, dashed=True))
        self.lines.append(Line([(cx + w / 2 + gap, y), (right, y)], "gold", f.line_pt, dashed=True))
        return cx, y + lh / 2

    def descent(self, start: Tuple[float, float], bar_y: float, targets: Sequence[Tuple[float, float]],
                color: str) -> None:
        """From the union down to a dot on the bar, along the bar, and down to each child's card top."""
        f = self.fmt
        x0, y0 = start
        self.lines.append(Line([(x0, y0), (x0, bar_y)], color, f.line_pt))
        xs = [x for x, _ in targets] + [x0]
        if max(xs) - min(xs) > EPS:
            self.lines.append(Line([(min(xs), bar_y), (max(xs), bar_y)], color, f.line_pt))
        for x, top in targets:
            self.lines.append(Line([(x, bar_y), (x, top)], color, f.line_pt))
        self.dots.append((x0, bar_y, f.dot_r, color))

    def bracket(self, start: Tuple[float, float], mid_x: float, targets: Sequence[Tuple[float, float]],
                color: str) -> None:
        """An ancestor bracket: out from a card edge, along a vertical, into each parent card."""
        x0, y0 = start
        for x, y in targets:
            self.lines.append(Line([(x0, y0), (mid_x, y0), (mid_x, y), (x, y)], color, self.fmt.line_pt))

    def curve(self, start: Tuple[float, float], end: Tuple[float, float], bend_x: float, color: str,
              steps: int = 24) -> None:
        """A cubic curve from `start` to `end` that leaves and arrives horizontally, turning around `bend_x`."""
        (x0, y0), (x1, y1) = start, end
        pts = []
        for i in range(steps + 1):
            u = i / steps
            a, b, c, d = (1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3
            pts.append((a * x0 + b * bend_x + c * bend_x + d * x1, a * y0 + b * y0 + c * y1 + d * y1))
        self.lines.append(Line(pts, color, self.fmt.line_pt))

    def page(self) -> Page:
        f = self.fmt
        return Page(f.width, f.height, self.safe, self.texts, self.shapes, [], self.lines, self.rules, list(self.dots))


def clearance_check(withheld_people: Sequence[Dict[str, Any]], published: Sequence[str], locale: str):
    """A check for shared HTML: raise SharedEditionBlocked before anything is written if a withheld person's name,
    anchor or a proof-only label is in it."""
    from .book_model import strings_for
    from .couple_chart import chart_strings
    from .publication_privacy import SharedEditionBlocked, clearance_problems

    t, s = strings_for(locale), chart_strings(locale)
    labels = [t["living_person"], t.get("restricted_person", ""), s["legend_withheld"], s["privacy"],
              s["other_parent_unrecorded"]]

    def check(markup: str) -> None:
        problems = clearance_problems(markup, withheld_people, set(published), labels)
        if problems:
            raise SharedEditionBlocked(problems)

    return check


__all__ = ["PLATE_FORMATS", "Plate", "PlateFormat", "Fit", "branch_side", "branch_color", "detail_pt", "em",
           "clearance_check", "WIDTH_FACTORS", "_fonts"]
