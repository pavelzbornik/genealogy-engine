"""Winged views on the shared plate: the bowtie (rect and curved) and the family bowtie.

The bowtie puts one focus person in a centre box with the father's line to the left and the mother's line to the
right. The parents are boxed beside the focus, the father with the terracotta bar and the mother with the gold
bar. Older generations are unboxed centred names with years, joined by square brackets (`rect`) or by curves
that fan out (`curved`, the butterfly). Both variants place every name in the same spot; only the connectors
differ. The surnames of the two lines stand above the wings in tracked capitals in the branch colours.

The family bowtie boxes the wings (two generations by default), puts the chosen partner below the focus joined by
"× year", and hangs the couple's shared descendants below in the descendant tree's band. The partner's own
ancestors are not drawn; the footer says where they are.

Both pick the largest type and widest columns that fit, then narrower columns, then smaller type down to the
format's minimum, and only then fewer generations. Type never goes below 10 pt on the poster or 7 pt on a page.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .ancestry import AncestorChart, build_ancestry
from .chart_plate import (PLATE_FORMATS, WIDTH_FACTORS, Fit, Plate, PlateFormat, Row, detail_pt, em,
                          small_tree_warnings)
from .chart_text import line_height_mm
from .couple_chart import Card, ChartDoesNotFit, chart_strings
from .couple_layout import EPS, Box, Line, Sheet, _fonts
from .descendant_layout import (_WORDS, PlateChart, _Composer, _Ctx, _arrangement, _natural_width, _params,
                                generations_label)
from .descendants import DCard, DNode, build_descendants
from .year_text import explains_signs, fitting_years, short_years

VARIANTS = ("rect", "curved")

WING_STRINGS: Dict[str, Dict[str, str]] = {
    "cs": {
        "title_bowtie": "Otcovská a mateřská linie: {given}",
        "subtitle_bowtie": "Otcovská větev vlevo \u00b7 mateřská větev vpravo",
        "caption_bowtie": "Otcovská a mateřská linie \u00b7 {gens}",
        "title_family": "Rodina: {name}",
        "subtitle_family": "Předkové: {given} \u00b7 potomci ze sňatku: {given} × {partner}",
        "subtitle_family_noname": "Předkové a potomci jednoho sňatku",
        "partner_note": "{partner}: předky ukazuje graf manželského páru.",
        "caption_family": "Předkové a potomci \u00b7 {gens}",
        "numbers_focus": "Číslo 1 je {given}: otec 2, matka 3, rodiče osoby n jsou 2n a 2n+1.",
        "title_pedigree": "Vývod z předků: {name}",
        "subtitle_pedigree": "{gens} \u00b7 čísla {prefix}",
        "caption_pedigree": "Vývod z předků \u00b7 {gens}",
    },
    "fr": {
        "title_bowtie": "Les deux lignées de {given}",
        "subtitle_bowtie": "Branche paternelle à gauche \u00b7 Branche maternelle à droite",
        "caption_bowtie": "Lignées paternelle et maternelle \u00b7 {gens}",
        "title_family": "La famille de {name}",
        "subtitle_family": "Ascendance de {given} et descendance de son mariage avec {partner}",
        "subtitle_family_noname": "Ascendance et descendance d\u2019un mariage",
        "partner_note": "Les ascendants de {partner} figurent sur le tableau du couple.",
        "caption_family": "Ascendance et descendance \u00b7 {gens}",
        "numbers_focus": "Numéros comptés depuis {given} (1)\u00a0: père 2, mère 3, parents de n en 2n et 2n+1.",
        "title_pedigree": "Ascendance de {name}",
        "subtitle_pedigree": "{gens} \u00b7 numéros {prefix}",
        "caption_pedigree": "Tableau d\u2019ascendance \u00b7 {gens}",
    },
    "en": {
        "title_bowtie": "Both lines of {given}",
        "subtitle_bowtie": "Father\u2019s line on the left \u00b7 mother\u2019s line on the right",
        "caption_bowtie": "Paternal and maternal lines \u00b7 {gens}",
        "title_family": "The family of {name}",
        "subtitle_family": "{given}\u2019s ancestors and the descendants of the marriage with {partner}",
        "subtitle_family_noname": "Ancestors and descendants of one marriage",
        "partner_note": "{partner}\u2019s ancestors are on the couple chart.",
        "caption_family": "Ancestors and descendants \u00b7 {gens}",
        "numbers_focus": "Numbers count from {given} (1): father 2, mother 3, and the parents of n are 2n and 2n+1.",
        "title_pedigree": "Ancestors of {name}",
        "subtitle_pedigree": "{gens} \u00b7 {prefix} numbers",
        "caption_pedigree": "Pedigree \u00b7 {gens}",
    },
}


def wing_strings(locale: str) -> Dict[str, str]:
    return WING_STRINGS.get((locale or "en").lower().split("-")[0], WING_STRINGS["en"])


# Cards -----------------------------------------------------------------------------------------------------------


def ref(chart: AncestorChart, number: Optional[int]) -> str:
    return f"{chart.prefix}\u00a0{number}"


def card_rows(plate: Plate, chart: AncestorChart, card: Card, width: float, name_pt: float, det_pt: float,
              max_lines: int, bold: bool = False, places: bool = False) -> List[Row]:
    """The rows of an ancestor card, centred: name (wrapped), years, the place when it fits, and the number on a
    repeated person or a reference to it. Raises Fit when a row is wider than `width`."""
    if card.kind == "blank":
        return []
    cs = chart_strings(chart.locale)
    style, color = ("bold" if bold else "regular"), "ink"
    if card.kind in ("withheld", "unknown", "unnamed"):
        style, color = "italic", "ink-soft"
    lines = plate.wrap(card.name, "serif", name_pt, width, style, max_lines) if card.name else []
    if lines is None:
        raise Fit()
    extras: List[Row] = []
    if card.years:
        years = fitting_years(card.years, lambda t: plate.measure(t, "sans", det_pt), width)
        extras.append(("sans", det_pt, "regular", "ink-soft", years))
    if places and card.place and plate.measure(card.place, "sans", det_pt) <= width:
        extras.append(("sans", det_pt, "regular", "ink-soft", card.place))
    if card.kind == "repeat":
        extras.append(("sans", det_pt, "regular", "accent", cs["repeat"].format(ref=ref(chart, card.repeat_of))))
    elif card.paths > 1 and card.number is not None and card.kind != "withheld":
        extras.append(("sans", det_pt, "regular", "accent", ref(chart, card.number)))
    if card.more:
        extras.append(("sans", det_pt, "regular", "accent", cs["more"].format(n=card.more)))
    for font, size, st, _, text in extras:
        if plate.measure(text, font, size, st) > width:
            raise Fit()
    return [("serif", name_pt, style, color, line) for line in lines] + extras


def rows_height(rows: Sequence[Row]) -> float:
    return sum(line_height_mm(r[1]) for r in rows)


def rows_width(plate: Plate, rows: Sequence[Row]) -> float:
    return max((plate.measure(r[4], r[0], r[1], r[2]) for r in rows), default=0.0)


def draw_rows(plate: Plate, rows: Sequence[Row], cx: float, top: float) -> None:
    y = top
    for font, size, style, color, text in rows:
        plate.add_text(text, cx, y, font, size, color, style, "middle")
        y += line_height_mm(size)


def shape_of(card: Card) -> Tuple[str, str]:
    """(shape kind, fill) of a boxed ancestor card for couple_render."""
    kind = {"person": "person", "withheld": "withheld", "repeat": "repeat", "unnamed": "unnamed",
            "blank": "blank", "focus": "focus"}.get(card.kind, "unknown")
    fill = "paper-deep" if kind in ("withheld", "focus") else ("hatch" if kind == "unnamed" else "paper")
    return kind, fill


def side_cards(chart: AncestorChart, side: str) -> Dict[int, Card]:
    return {c.pos: c for c in chart.ancestors if c.side == side}


def kids(cards: Dict[int, Card], pos: int) -> List[int]:
    return [q for q in (2 * pos, 2 * pos + 1) if q in cards]


def stack(cards: Dict[int, Card], root: int, height: Callable[[int], float], gap: float
          ) -> Tuple[float, Callable[[float], Dict[int, float]]]:
    """Extent of the subtree at `root` and a function placing it from a top edge: {position: centre y}. Each
    person sits in the middle of the span their ancestors take."""
    ext: Dict[int, float] = {}

    def measure(pos: int) -> float:
        ks = kids(cards, pos)
        inner = sum(measure(q) for q in ks) + gap * max(len(ks) - 1, 0)
        ext[pos] = max(height(pos), inner)
        return ext[pos]

    measure(root)

    def place(top: float) -> Dict[int, float]:
        centers: Dict[int, float] = {}

        def visit(pos: int, y0: float) -> None:
            centers[pos] = y0 + ext[pos] / 2
            ks = kids(cards, pos)
            inner = sum(ext[q] for q in ks) + gap * max(len(ks) - 1, 0)
            y = y0 + (ext[pos] - inner) / 2
            for q in ks:
                visit(q, y)
                y += ext[q] + gap

        visit(root, top)
        return centers

    return ext[root], place


def notes(chart: AncestorChart, numbers_shown: bool) -> List[str]:
    s, cs = wing_strings(chart.locale), chart_strings(chart.locale)
    out = []
    if numbers_shown:
        out.append(cs["numbers_book"].format(prefix=chart.prefix) if chart.numbering == "book"
                   else s["numbers_focus"].format(given=chart.given or chart.focus.name))
    if any(c.kind == "repeat" for c in chart.ancestors):
        out.append(cs["repeat_note"])
    if chart.privacy.get("withheld") and chart.audience != "shared":
        out.append(cs["privacy"])
    cont = [c for c in chart.ancestors if c.more]
    if cont:
        refs = ", ".join(ref(chart, c.number) for c in cont[:12]) + (", \u2026" if len(cont) > 12 else "")
        out.append(cs["continued"].format(refs=refs))
    return out


def _natural(plate: Plate, chart: AncestorChart, cards: Sequence[Card], name_pt: float, det_pt: float,
             bold_focus: bool = True) -> Tuple[float, float]:
    """(width with every name on one line, narrowest width that still fits the longest word and extras)."""
    cs = chart_strings(chart.locale)
    longest = word = extra = 0.0
    for c in cards:
        if c.name:
            style = "italic" if c.kind in ("withheld", "unknown", "unnamed") else "regular"
            longest = max(longest, plate.measure(c.name, "serif", name_pt, style))
            word = max(word, max(plate.measure(w, "serif", name_pt, style) for w in _WORDS.findall(c.name)))
        for text in (short_years(c.years), cs["repeat"].format(ref=ref(chart, c.repeat_of)) if c.repeat_of else "",
                     ref(chart, c.number) if c.number is not None else "",
                     cs["more"].format(n=c.more) if c.more else ""):
            if text:
                extra = max(extra, plate.measure(text, "sans", det_pt))
        if c.years:
            longest = max(longest, plate.measure(c.years, "sans", det_pt))
    return max(longest, extra), max(word, extra)


def _focus_width(plate: Plate, chart: AncestorChart, name_pt: float, det_pt: float) -> Tuple[float, float]:
    """(natural, narrowest) width for the focus card alone, whose name prints bold at 1.22 times the name size."""
    focus, size = chart.focus, round(name_pt * 1.22, 2)
    style = "italic" if focus.kind == "withheld" else "bold"
    longest = plate.measure(focus.name, "serif", size, style) if focus.name else 0.0
    word = max((plate.measure(w, "serif", size, style) for w in _WORDS.findall(focus.name or "")), default=0.0)
    # The place is optional on the focus card (printed on the poster only when it fits), so it sets no width.
    natural, narrow = (plate.measure(years, "sans", det_pt) if years else 0.0
                       for years in (focus.years, short_years(focus.years)))
    return max(longest, natural), max(word, narrow)


def _finish(fmt: PlateFormat, plate_pages, generations: int, chart_like: Any, fonts, warnings) -> Sheet:
    min_pt = min(t.size_pt for p in plate_pages for t in p.texts)
    return Sheet(fmt.name, plate_pages, (int(fmt.width), int(fmt.height)), fmt.bleed, generations, min_pt,
                 chart_like, fonts, list(warnings) + small_tree_warnings(fmt, plate_pages))


def _label(plate: Plate, text: str, cx: float, y: float, size: float, color: str) -> None:
    tracking = size * 0.035
    w = plate.measure(text, "sans", size, "bold", tracking)
    left = max(plate.safe.x, min(cx - w / 2, plate.safe.right - w))
    plate.add_text(text, left, y, "sans", size, color, "bold", tracking=tracking)


# Bowtie ----------------------------------------------------------------------------------------------------------


class _Bowtie:
    """One attempt at the bowtie with fixed sizes; raises Fit when anything does not fit."""

    def __init__(self, chart: AncestorChart, fmt: PlateFormat, fonts: Dict[str, str], variant: str,
                 name_pt: float, cw: float, header, footer):
        self.chart, self.fmt, self.variant = chart, fmt, variant
        self.plate = Plate(fmt, fonts)
        self.name_pt, self.det_pt = name_pt, detail_pt(fmt, name_pt)
        self.focus_pt = round(name_pt * 1.22, 2)
        self.cw = cw
        e = em(name_pt)
        self.pad = e * 0.42
        # Parent boxes keep their names on one line when that costs less than 1.6 columns.
        parents = [c for c in chart.ancestors if c.gen == 1 and c.name]
        one_line = max([self.plate.measure(c.name, "serif", name_pt) for c in parents] + [0.0])
        self.pw = max(cw, min(one_line, cw * 1.6)) + 2 * self.pad + 1.6
        self.fw = round(self.pw * 1.3, 2)
        self.g0 = e * 1.1
        self.gc = e * 2.6
        self.vg = e * 0.9
        self.max_lines = 3 if name_pt <= fmt.min_pt + 0.6 else 2
        self.header_text, self.footer_text = header, footer
        self.people: List[Card] = []

    def rows(self, card: Card, boxed: bool) -> List[Row]:
        width = self.pw - 2 * self.pad - self.plate.bar_width(self.pw) if boxed else self.cw
        # Unboxed names may take a third line, so one long name does not shrink the whole chart.
        return card_rows(self.plate, self.chart, card, width, self.name_pt, self.det_pt,
                         self.max_lines if boxed else 3, places=boxed and self.fmt.name == "poster")

    def build(self):
        chart, plate, fmt = self.chart, self.plate, self.fmt
        title, subtitle = self.header_text
        caption, surnames, note_lines = self.footer_text
        body_top = plate.header(title, subtitle)
        body_bottom = plate.footer(caption, surnames, note_lines)
        label_pt = max(fmt.min_pt, round(self.name_pt * 0.62, 2))
        label_h = line_height_mm(label_pt) + em(self.name_pt) * 0.9 if chart.line_surnames else 0.0
        tree_top = body_top + label_h
        avail = body_bottom - tree_top
        # Focus box.
        focus = chart.focus
        inner_f = self.fw - 2 * self.pad
        name_lines = plate.wrap(focus.name, "serif", self.focus_pt, inner_f,
                                "italic" if focus.kind == "withheld" else "bold", 2)
        if name_lines is None:
            raise Fit()
        style = "italic" if focus.kind == "withheld" else "bold"
        frows: List[Row] = [("serif", self.focus_pt, style, "ink", line) for line in name_lines]
        if focus.years:
            years = fitting_years(focus.years, lambda t: plate.measure(t, "sans", self.det_pt), inner_f)
            frows.append(("sans", self.det_pt, "regular", "ink-soft", years))
        if fmt.name == "poster" and focus.place and plate.measure(focus.place, "sans", self.det_pt) <= inner_f:
            frows.append(("sans", self.det_pt, "regular", "ink-soft", focus.place))
        if focus.paths > 1 and focus.number is not None:
            frows.append(("sans", self.det_pt, "regular", "accent", ref(chart, focus.number)))
        fh = rows_height(frows) + 2 * self.pad
        # Parent boxes share one height; older generations are unboxed blocks.
        sides = {side: side_cards(chart, side) for side in ("a", "b")}
        rows: Dict[Tuple[str, int], List[Row]] = {}
        for side, cards in sides.items():
            for pos, card in cards.items():
                rows[(side, pos)] = self.rows(card, card.gen == 1)
        blank_h = line_height_mm(self.name_pt) + line_height_mm(self.det_pt)
        ph = max([rows_height(rows[(sd, p)]) for sd, cards in sides.items() for p, c in cards.items()
                  if c.gen == 1] + [0.0]) + 2 * self.pad
        ph = max(ph, blank_h + 2 * self.pad)

        def height(side: str) -> Callable[[int], float]:
            def h(pos: int) -> float:
                card = sides[side][pos]
                if card.gen == 1:
                    return ph
                return rows_height(rows[(side, pos)]) if card.kind != "blank" else blank_h
            return h

        def stacks_for(vg: float):
            return {side: stack(sides[side], root, height(side), vg)
                    for side, root in (("a", 2), ("b", 3)) if root in sides[side]}

        stacks = stacks_for(self.vg)
        tallest = max([fh] + [ext for ext, _ in stacks.values()])
        if tallest > avail + EPS:
            raise Fit()
        # Open the wings up to most of the height, as the plate does, with at most five times the gap.
        wide = stacks_for(self.vg * 2)
        grows = max([ext for ext, _ in wide.values()] + [0.0]) - max([ext for ext, _ in stacks.values()] + [0.0])
        if grows > EPS:
            vg = self.vg + self.vg * min((avail * 0.86 - tallest) / grows, 4.0)
            if vg > self.vg:
                stacks = stacks_for(vg)
        mid = tree_top + avail / 2
        # Columns from the centre outward: the focus, the parent box, then one column per older generation.
        depth = max([c.gen for c in chart.ancestors] + [0])
        cols = max(depth - 1, 0)
        total = self.fw + 2 * (self.g0 + self.pw) + 2 * cols * (self.gc + self.cw) if depth else self.fw
        safe = plate.safe
        if total > safe.w + EPS:
            raise Fit()
        gc = self.gc + (min((safe.w - total) / (2 * cols), self.gc * 2.5) if cols else 0.0)
        cx = fmt.width / 2
        fbox = Box(cx - self.fw / 2, mid - fh / 2, self.fw, fh)
        plate.card(fbox, frows, "focus", "", focus, "paper-deep")
        self.people.append(focus)
        for side in ("a", "b"):
            if side not in stacks:
                continue
            sign = -1 if side == "a" else 1
            pbox_x = fbox.x - self.g0 - self.pw if side == "a" else fbox.right + self.g0
            col_center = {1: pbox_x + self.pw / 2}
            col_edges = {1: (pbox_x, pbox_x + self.pw)}
            for k in range(2, depth + 1):
                c = cx + sign * (self.fw / 2 + self.g0 + self.pw + (k - 2) * (gc + self.cw) + gc + self.cw / 2)
                col_center[k] = c
                col_edges[k] = (c - self.cw / 2, c + self.cw / 2)
            ext, place = stacks[side]
            centers = place(mid - ext / 2)
            attach: Dict[int, Tuple[float, float]] = {}   # pos -> (inner x, outer x)
            cards = sides[side]
            color = "accent" if side == "a" else "gold"
            for pos, card in cards.items():
                k = card.gen
                y = centers[pos]
                r = rows[(side, pos)]
                if k == 1:
                    box = Box(pbox_x, y - ph / 2, self.pw, ph)
                    kind, fill = shape_of(card)
                    plate.card(box, r, kind, side, card, fill)
                    attach[pos] = (box.right, box.x) if side == "a" else (box.x, box.right)
                else:
                    h = rows_height(r) if card.kind != "blank" else blank_h
                    if card.kind != "blank":
                        draw_rows(plate, r, col_center[k], y - h / 2)
                    half = rows_width(plate, r) / 2 + em(self.det_pt) * 0.5 if r else 0.0
                    c = col_center[k]
                    attach[pos] = (c + half, c - half) if side == "a" else (c - half, c + half)
                if card.kind != "blank":
                    self.people.append(card)
            # The focus to each parent box.
            root = 2 if side == "a" else 3
            if cards[root].kind != "blank":
                edge = fbox.x if side == "a" else fbox.right
                plate.lines.append(Line([(edge, mid), (attach[root][0], mid)], color, fmt.line_pt))
            # Each person to their parents.
            for pos, card in sorted(cards.items()):
                targets = [q for q in kids(cards, pos) if cards[q].kind != "blank"]
                if not targets:
                    continue
                k = card.gen
                outer_edge = col_edges[k][0] if side == "a" else col_edges[k][1]
                kid_edge = col_edges[k + 1][1] if side == "a" else col_edges[k + 1][0]
                bend = (outer_edge + kid_edge) / 2
                start = (attach[pos][1], centers[pos])
                for q in targets:
                    end = (attach[q][0], centers[q])
                    if self.variant == "curved":
                        plate.curve(start, end, bend, color)
                    else:
                        plate.lines.append(Line([start, (bend, start[1]), (bend, end[1]), end], color, fmt.line_pt))
            if side in chart.line_surnames:
                _label(plate, chart.line_surnames[side].upper(), col_center[1], body_top, label_pt, color)
        for t in plate.texts:
            if not safe.contains(t.box):
                raise Fit()
        return plate.page()


def _search(make: Callable[[float, float], Any], cards_for_width: Callable[[float], Tuple[float, float]],
            fmt: PlateFormat):
    for name_pt in fmt.sizes():
        natural, narrow = cards_for_width(name_pt)
        tried = set()
        # Narrower columns wrap names onto more lines before the type gets smaller.
        steps, cw = [], natural
        while cw > narrow:
            steps.append(cw)
            cw *= 0.9
        for cw in steps + [narrow]:
            cw = round(max(cw, narrow), 2)
            if cw in tried:
                continue
            tried.add(cw)
            try:
                return make(name_pt, cw)
            except Fit:
                continue
    return None


def footer_surnames(chart: AncestorChart, partner_surname: str = "") -> str:
    names: List[str] = []
    for name in (chart.surname, partner_surname or chart.partner_surname):
        if name and name.upper() not in names:
            names.append(name.upper())
    return " / ".join(names)


def _deepest(chart: AncestorChart) -> int:
    """The deepest generation that holds an ancestor card (0 for a person without recorded parents)."""
    return max((c.gen for c in chart.ancestors), default=0)


def _drawable(chart: AncestorChart) -> int:
    """The ancestor generations the layout tries: those asked for, but no deeper than the recorded ancestors, so a
    small family leaves no empty columns. At least 1, the depth the layouts search from; captions and the report
    use `_deepest` to state the depth drawn."""
    return max(1, min(chart.generations, _deepest(chart)))


@explains_signs
def layout_bowtie(chart: AncestorChart, layout: str = "poster", variant: str = "rect", theme: Optional[str] = None,
                  auto: bool = True) -> Sheet:
    """Lay the bowtie out at final size. With `auto` it keeps fewer generations when the chart's do not fit;
    otherwise it raises ChartDoesNotFit."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    if variant not in VARIANTS:
        raise ValueError(f"Unknown bowtie variant {variant!r}")
    fmt, fonts = PLATE_FORMATS[layout], _fonts(theme)
    s = wing_strings(chart.locale)
    want = _drawable(chart)
    for d in range(want, 0, -1) if auto else [want]:
        shown = chart.limited(d)
        title = s["title_bowtie"].format(given=shown.given) if shown.given else shown.title
        drawn = min(d, _deepest(chart))
        caption = s["caption_bowtie"].format(gens=generations_label(drawn + 1, shown.locale))
        numbered = any(c.kind == "repeat" or (c.paths > 1 and c.kind != "withheld") for c in shown.cards())
        footer = (caption, footer_surnames(shown), notes(shown, numbered))
        probe = Plate(fmt, fonts)

        def widths(name_pt: float) -> Tuple[float, float]:
            cards = [c for c in shown.ancestors if c.gen >= 2]
            if cards or shown.ancestors:
                return _natural(probe, shown, cards or shown.ancestors, name_pt, detail_pt(fmt, name_pt))
            # A person without recorded parents: the focus box alone sets the width, at the focus's larger size.
            return _focus_width(probe, shown, name_pt, detail_pt(fmt, name_pt))

        built: Dict[str, Any] = {}

        def make(name_pt: float, cw: float):
            b = _Bowtie(shown, fmt, fonts, variant, name_pt, cw, (title, s["subtitle_bowtie"]), footer)
            page = b.build()
            built["b"] = b
            return page

        page = _search(make, widths, fmt)
        if page is None:
            continue
        warnings = list(shown.warnings)
        if d < want:
            warnings.append(f"Showing {d} of the {want} ancestor generations so the type stays at {fmt.min_pt} pt "
                            "or larger.")
        sheet = _finish(fmt, [page], drawn, PlateChart(title, shown.locale, shown.project_name, shown.audience),
                        fonts, warnings)
        sheet.people = built["b"].people
        sheet.continued = shown.continued
        sheet.ancestry = shown
        return sheet
    raise ChartDoesNotFit(f"{want} ancestor generations do not fit the {layout} bowtie at {fmt.min_pt} pt or larger. "
                          "Use fewer --generations or the poster layout.")


# Family bowtie ---------------------------------------------------------------------------------------------------


class _FamilyBowtie(_Bowtie):
    """The bowtie with boxed wings, the partner below the focus and the union's descendants in a band below."""

    def __init__(self, chart: AncestorChart, ctx: _Ctx, union_kids: Sequence[DNode], partner: Optional[DCard],
                 depth: int, year: Optional[int], name_pt: float, cw: float, header, footer):
        super().__init__(chart, ctx.fmt, ctx.fonts, "rect", name_pt, cw, header, footer)
        self.ctx, self.union_kids, self.partner, self.depth, self.year = ctx, list(union_kids), partner, depth, year
        self.fw = self.pw

    def build(self):
        chart, plate, fmt = self.chart, self.plate, self.fmt
        title, subtitle = self.header_text
        caption, surnames, note_lines = self.footer_text
        body_top = plate.header(title, subtitle)
        body_bottom = plate.footer(caption, surnames, note_lines)
        e = em(self.name_pt)
        label_pt = max(fmt.min_pt, round(self.name_pt * 0.62, 2))
        label_h = line_height_mm(label_pt) + e * 0.7 if chart.line_surnames else 0.0
        inner = self.pw - 2 * self.pad - plate.bar_width(self.pw)
        # The focus and the partner, in the same deeper paper with bold names.
        frows = self.couple_rows(chart.focus.name, chart.focus.years, chart.focus.kind == "withheld", inner)
        if chart.focus.paths > 1 and chart.focus.number is not None:
            frows.append(("sans", self.det_pt, "regular", "accent", ref(chart, chart.focus.number)))
        prows = self.couple_rows(self.partner.name, self.partner.years, self.partner.kind == "withheld", inner) \
            if self.partner is not None else []
        sides = {side: side_cards(chart, side) for side in ("a", "b")}
        rows = {(sd, p): self.rows(c, True) for sd, cards in sides.items() for p, c in cards.items()}
        bh = max([rows_height(r) for r in rows.values()] + [rows_height(frows), rows_height(prows),
                                                           line_height_mm(self.name_pt)]) + 2 * self.pad
        stacks = {side: stack(sides[side], root, lambda pos: bh, self.vg)
                  for side, root in (("a", 2), ("b", 3)) if root in sides[side]}
        wing = max([bh] + [ext for ext, _ in stacks.values()])
        union_lh = line_height_mm(self.det_pt)
        ugap = union_lh * 1.8
        # The descendant band: slice 1's composer draws the union's children and their families, in the wings'
        # card width when it fits, else in narrower cards.
        safe = plate.safe
        drawn: List[Any] = []

        def walk(n: DNode, g: int) -> None:
            drawn.extend(c for c, _ in _arrangement(n))
            for ks in (u.children for u in n.unions) if g < self.depth else ():
                for c in ks:
                    walk(c, g + 1)

        for k in self.union_kids:
            walk(k, 1)
        natural, narrow = _natural_width(self.ctx, drawn, self.name_pt) if drawn else (self.pw, self.pw)
        widths: List[float] = []
        for cw in sorted({self.pw} | {round(max(natural * f, narrow), 2) for f in WIDTH_FACTORS
                                      if max(natural * f, narrow) < self.pw}, reverse=True):
            p = _params(self.ctx, self.name_pt, cw)
            comp = _Composer(self.ctx, self.union_kids, self.depth, p, False, ("", ""), ("", "", []))
            comp.plate = plate
            widths = [comp.width(k, 1) for k in self.union_kids]
            band_w = sum(widths) + p.gg * max(len(widths) - 1, 0)
            if band_w <= safe.w + EPS:
                break
        else:
            raise Fit()
        ch = max([rows_height(comp.rows(c)) for c in drawn] + [0.0]) + 2 * p.pad
        deepest = max([comp.max_gen(k, 1) for k in self.union_kids] + [0])
        # Heights: the wings around the focus, the partner below it, then the descendant rows.
        top_band = max(wing, wing / 2 + bh / 2 + ugap + bh) if self.partner is not None else wing
        rg = p.rg
        band2 = deepest * ch + (deepest - 1) * rg if deepest else 0.0
        natural = label_h + top_band + (rg * 1.2 + band2 if deepest else 0.0)
        body = body_bottom - body_top
        if natural > body + EPS:
            raise Fit()
        extra = body - natural
        if deepest:
            grow = min(extra / (deepest + 0.2), rg * 1.5)
            rg += grow
            extra -= grow * (deepest + 0.2)
        top = body_top + extra / 2
        mid = top + label_h + wing / 2
        # Columns.
        gens = max([c.gen for c in chart.ancestors] + [0])
        total = self.pw + 2 * gens * (self.g0 + self.pw) if gens else self.pw
        if total > safe.w + EPS:
            raise Fit()
        g0 = self.g0 + (min((safe.w - total) / (2 * gens), self.gc * 2) if gens else 0.0)
        cx = fmt.width / 2
        fbox = Box(cx - self.pw / 2, mid - bh / 2, self.pw, bh)
        plate.card(fbox, frows, "focus", "", chart.focus, "paper-deep")
        self.people.append(chart.focus)
        for side, (ext, place) in stacks.items():
            cards = sides[side]
            centers = place(mid - ext / 2)
            color = "accent" if side == "a" else "gold"
            boxes: Dict[int, Box] = {}
            for pos, card in cards.items():
                k = card.gen
                x = fbox.x - k * (g0 + self.pw) if side == "a" else fbox.right + g0 + (k - 1) * (g0 + self.pw)
                box = Box(x, centers[pos] - bh / 2, self.pw, bh)
                boxes[pos] = box
                kind, fill = shape_of(card)
                plate.card(box, rows[(side, pos)], kind, side, card, fill)
                if card.kind != "blank":
                    self.people.append(card)
            root = 2 if side == "a" else 3
            if cards[root].kind != "blank":
                edge = fbox.x if side == "a" else fbox.right
                rb = boxes[root]
                plate.lines.append(Line([(edge, mid), (rb.right if side == "a" else rb.x, mid)], color, fmt.line_pt))
            for pos in sorted(cards):
                targets = [q for q in kids(cards, pos) if cards[q].kind != "blank"]
                if not targets:
                    continue
                b = boxes[pos]
                edge = b.x if side == "a" else b.right
                bend = edge - g0 / 2 if side == "a" else edge + g0 / 2
                plate.bracket((edge, centers[pos]), bend, [((boxes[q].right if side == "a" else boxes[q].x),
                                                            centers[q]) for q in targets], color)
            if side in chart.line_surnames:
                _label(plate, chart.line_surnames[side].upper(), cx + (-1 if side == "a" else 1) * (
                    self.pw / 2 + g0 + self.pw / 2), top, label_pt, color)
        if self.partner is not None:
            pbox = Box(fbox.x, fbox.bottom + ugap, self.pw, bh)
            plate.card(pbox, prows, "partner", "b", self.partner, "paper-deep")
            self.people.append(self.partner)
            plate.lines.append(Line([(cx, fbox.bottom), (cx, pbox.y)], "gold", fmt.line_pt))
            union = "\u00d7" + (f" {self.year}" if self.year else "")
            plate.add_text(union, cx + e * 0.6, fbox.bottom + (ugap - union_lh) / 2, "sans", self.det_pt, "gold")
            if deepest:
                band_top = top + label_h + top_band + rg * 1.2
                comp.ch, comp.rg_used, comp.label_h = ch, rg, 0.0
                comp.row_top = [band_top + (g - 1) * (ch + rg) for g in range(deepest + 1)]
                comp.row_h = [ch] * (deepest + 1)
                x = safe.x + (safe.w - band_w) / 2
                for k, w in zip(self.union_kids, widths):
                    comp.place(k, x, 1)
                    x += w + p.gg
                targets = [(comp.self_box[id(k)].x + comp.self_box[id(k)].w / 2, comp.self_box[id(k)].y)
                           for k in self.union_kids]
                plate.descent((cx, pbox.bottom), band_top - rg * 0.55, targets, "gold")
                self.people.extend(drawn)
        for t in plate.texts:
            if not safe.contains(t.box):
                raise Fit()
        boxes_all = [sh.box for sh in plate.shapes]
        for i, a in enumerate(boxes_all):
            for b in boxes_all[i + 1:]:
                if a.overlaps(b):
                    raise Fit()
        return plate.page()

    def couple_rows(self, name: str, years: str, withheld: bool, width: float) -> List[Row]:
        style = "italic" if withheld else "bold"
        size = round(self.name_pt * 1.08, 2)
        lines = self.plate.wrap(name, "serif", size, width, style, 2)
        if lines is None:
            raise Fit()
        out: List[Row] = [("serif", size, style, "ink-soft" if withheld else "ink", line) for line in lines]
        if years:
            years = fitting_years(years, lambda t: self.plate.measure(t, "sans", self.det_pt), width)
            out.append(("sans", self.det_pt, "regular", "ink-soft", years))
        return out


@explains_signs
def layout_family_bowtie(con, person: str, partner: Optional[str] = None, layout: str = "poster",
                         descendants: int = 2, generations: Optional[int] = None, theme: Optional[str] = None,
                         locale: Optional[str] = None, audience: str = "private") -> Sheet:
    """The focus person's bowtie with boxed wings (`generations` of ancestors, default 2), the partner below and
    the union's descendants for up to `descendants` generations. Keeps fewer descendant generations, then fewer
    ancestor generations, when they do not fit at the minimum type size."""
    from .couple_chart import _Tree
    from .descendants import choose_partner

    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    if not 1 <= descendants <= 4:
        raise ValueError("descendants takes 1 to 4 generations below the couple")
    shared = audience == "shared"
    chart = build_ancestry(con, person, generations=generations or 2, locale=locale, audience=audience)
    if partner is None:
        partner = choose_partner(_Tree(con), person, shared)
        if partner is None:
            raise ValueError(f"{person} has no {'publishable ' if shared else ''}partner. Pass the partner "
                             "explicitly.")
    dchart = build_descendants(con, person, partner, generations=descendants, locale=chart.locale,
                               audience=audience, keep_order=True)
    partner_card = dchart.root_partner
    fmt, fonts = PLATE_FORMATS[layout], _fonts(theme)
    ctx = _Ctx(dchart, fmt, fonts)
    s = wing_strings(chart.locale)
    partner_given = (partner_card.given.split(" ")[0] if partner_card is not None and partner_card.given else "")
    if chart.given and partner_given:
        title = s["title_family"].format(name=chart.focus.name)
        subtitle = s["subtitle_family"].format(given=chart.given, partner=partner_given)
    else:
        title, subtitle = chart.title, s["subtitle_family_noname"]
    surnames = footer_surnames(chart, partner_card.surname if partner_card is not None and partner_card.person_id
                               else "")
    want_d = min(descendants, dchart.generations) if dchart.generations else 0
    want_a = _drawable(chart)
    for a in range(want_a, 0, -1) if generations is None else [want_a]:
        shown = chart.limited(a)
        for d in range(want_d, -1, -1):
            # Below the depth selected, select again at the depth drawn, as the extended couple does, so repeat
            # cards point to full cards on the sheet.
            dsel = dchart if not 1 <= d < want_d else build_descendants(
                con, person, partner, generations=d, locale=chart.locale, audience=audience, keep_order=True)
            ctx.chart = dsel
            kids_d = dsel.root.unions[0].children if dsel.root.unions else []
            ctx.marks, ctx.numbered = {}, set()
            from .descendant_layout import _beyond, _cut_nodes, desc_strings
            cuts = [n for k in kids_d for n in _cut_nodes([k], d - 1)] if d else []
            for n in cuts:
                ctx.numbered.add(id(n.card))
                ctx.marks[id(n.card)] = [chart_strings(chart.locale)["more"].format(n=_beyond(n))]
            numbered = any(c.kind == "repeat" or (c.paths > 1 and c.kind != "withheld") for c in shown.cards())
            note_list = notes(shown, numbered)
            if cuts or any(c.kind == "repeat" or c.show_number for n in kids_d for c in
                           [x.card for x in n.walk()]):
                note_list.append(desc_strings(chart.locale)["numbers"])
            caption = s["partner_note"].format(partner=partner_given) if partner_given else \
                s["caption_family"].format(gens=generations_label(min(a, _deepest(chart)) + 1 + d, chart.locale))
            footer = (caption, surnames, note_list)
            kids_shown = kids_d if d else []
            probe = Plate(fmt, fonts)
            built: Dict[str, Any] = {}

            def widths(name_pt: float) -> Tuple[float, float]:
                return _natural(probe, shown, shown.cards() + ([partner_card] if partner_card else []), name_pt,
                                detail_pt(fmt, name_pt))

            def make(name_pt: float, cw: float):
                b = _FamilyBowtie(shown, ctx, kids_shown, partner_card, d, dchart.union_year, name_pt, cw,
                                  (title, subtitle), footer)
                page = b.build()
                built["b"] = b
                return page

            page = _search(make, widths, fmt)
            if page is None:
                continue
            warnings = list(shown.warnings) + list(dchart.warnings)
            if d < want_d:
                warnings.append(f"Showing {d} of the {want_d} requested generations of descendants so the type stays "
                                f"at {fmt.min_pt} pt or larger; a descendants chart shows the rest.")
            if a < want_a:
                warnings.append(f"Showing {a} of the {want_a} ancestor generations so the type stays at "
                                f"{fmt.min_pt} pt or larger.")
            drawn = min(a, _deepest(chart))
            sheet = _finish(fmt, [page], drawn, PlateChart(title, chart.locale, chart.project_name, audience), fonts,
                            warnings)
            sheet.people = built["b"].people
            sheet.descendant_generations = d
            sheet.continued = shown.continued + [{"number": n.card.number, "name": n.card.name, "more": _beyond(n)}
                                                 for n in cuts]
            sheet.ancestry, sheet.descendants = shown, dchart
            return sheet
    raise ChartDoesNotFit(f"The family bowtie does not fit the {layout} at {fmt.min_pt} pt or larger. Use the poster "
                          "layout or fewer --generations.")
