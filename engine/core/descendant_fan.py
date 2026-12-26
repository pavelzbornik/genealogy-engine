"""The descendant fan: a couple's descendants as rings around them, on the shared plate.

The centre holds the couple's surnames. Each ring is one generation, read outwards. A child of the couple and
everyone below them share one branch colour, as tints that lighten outward: the first child's branch takes the
accent, the second gold, and further branches the theme's other branch colours. Partners are not drawn.

A person's angular span follows the number of drawn descendants they lead to (people at the outer edge count one),
with at least the span their label needs. Children fill their parent's span, grouped by union in the order the
selection gives (marriage order, then printable birth year and name). Labels are first names, set along or across
the ring, whichever fits at the larger size; a wedge too narrow for its name at the minimum size shows the
d'Aboville number only, and the generation key beside the fan resolves it. The key names each generation with a
roman numeral and lists its people, or counts the people drawn when the list is too long. It never counts withheld
people.

When the requested generations do not fit at the format's minimum type size, the fan keeps fewer generations
(automatic depth) or refuses (explicit depth). Type never shrinks below the minimum.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, em
from .chart_text import line_height_mm
from .couple_chart import ChartDoesNotFit, chart_strings
from .couple_layout import Line, Page, Sheet, _fonts
from .descendant_layout import PlateChart, desc_strings, generations_label
from .descendants import DCard, DescendantChart, DNode
from .radial import EPS, LabelRow, Wedge, allocate, fit_label, min_span, text_polygon
from .year_text import explains_signs

ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII")
# Share of the branch colour over the paper, ring by ring from the centre.
TINTS = (0.4, 0.27, 0.17, 0.11, 0.08, 0.06)

FAN_STRINGS: Dict[str, Dict[str, Any]] = {
    "fr": {
        "title": "Les branches de la famille",
        "subtitle": "Du centre vers le bord \u00b7 {gens}",
        "caption": "Chaque anneau correspond à une génération.",
        "titles": ("Les enfants", "Les petits-enfants", "Les arrière-petits-enfants",
                   "Les arrière-arrière-petits-enfants"),
        "title_n": "La {n}e génération",
        "nouns": (("enfant", "enfants"), ("petit-enfant", "petits-enfants"),
                  ("arrière-petit-enfant", "arrière-petits-enfants"),
                  ("arrière-arrière-petit-enfant", "arrière-arrière-petits-enfants")),
        "noun_n": ("descendant", "descendants"),
        "words": ("un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze"),
        "and": "et",
        "more_gens": "Les générations suivantes figurent sur le tableau de descendance.",
    },
    "en": {
        "title": "The branches of the family",
        "subtitle": "From the centre outwards \u00b7 {gens}",
        "caption": "Each ring is one generation.",
        "titles": ("The children", "The grandchildren", "The great-grandchildren", "The great-great-grandchildren"),
        "title_n": "Generation {n}",
        "nouns": (("child", "children"), ("grandchild", "grandchildren"), ("great-grandchild", "great-grandchildren"),
                  ("great-great-grandchild", "great-great-grandchildren")),
        "noun_n": ("descendant", "descendants"),
        "words": ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"),
        "and": "and",
        "more_gens": "A descendant chart shows the later generations.",
    },
    "cs": {
        "title": "Větve rodu",
        "subtitle": "Od středu k okraji \u00b7 {gens}",
        "caption": "Každý prstenec je jedna generace.",
        "titles": ("Děti", "Vnoučata", "Pravnoučata", "Prapravnoučata"),
        "title_n": "{n}. generace",
        # Czech counts take three forms: 1, 2 to 4, 5 and more.
        "nouns": (("dítě", "děti", "dětí"), ("vnouče", "vnoučata", "vnoučat"), ("pravnouče", "pravnoučata", "pravnoučat"),
                  ("prapravnouče", "prapravnoučata", "prapravnoučat")),
        "noun_n": ("potomek", "potomci", "potomků"),
        "words": (),
        "and": "a",
        "more_gens": "Další generace ukáže graf potomků.",
    },
}


def fan_strings(locale: str) -> Dict[str, Any]:
    return FAN_STRINGS.get((locale or "en").lower().split("-")[0], FAN_STRINGS["en"])


def generation_title(g: int, locale: str) -> str:
    s = fan_strings(locale)
    return s["titles"][g - 1] if g <= len(s["titles"]) else s["title_n"].format(n=g)


def _plural_noun(g: int, s: Dict[str, Any]) -> Sequence[str]:
    return s["nouns"][g - 1] if g <= len(s["nouns"]) else s["noun_n"]


def count_phrase(n: int, g: int, locale: str) -> str:
    """"Huit arrière-petits-enfants": a plain-language count of the people drawn in generation `g`."""
    s = fan_strings(locale)
    forms = _plural_noun(g, s)
    if len(forms) == 3:
        noun = forms[0] if n == 1 else (forms[1] if 2 <= n <= 4 else forms[2])
    else:
        noun = forms[0] if n == 1 else forms[1]
    number = s["words"][n - 1] if 1 <= n <= len(s["words"]) else str(n)
    text = f"{number} {noun}"
    return text[0].upper() + text[1:]


def join_names(names: Sequence[str], locale: str) -> str:
    """"Jules, Anne, Lucie et Paul"."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + f" {fan_strings(locale)['and']} " + names[-1]


def _subtitle(depth: int, locale: str) -> str:
    s = fan_strings(locale)
    if not depth:
        return ""
    if depth > len(s["nouns"]):
        # Beyond the named generations a list would repeat itself: say how many generations the rings hold.
        return s["subtitle"].format(gens=generations_label(depth, locale))
    gens = join_names([_plural_noun(g, s)[1] for g in range(1, depth + 1)], locale)
    return s["subtitle"].format(gens=gens[0].upper() + gens[1:])


def first_name(card: DCard) -> str:
    if card.given:
        return card.given
    return (card.name or "").split()[0] if card.name else ""


def _kids(node: DNode, g: int, depth: int) -> List[DNode]:
    if g >= depth:
        return []
    return [c for u in node.unions for c in u.children]


def _leaves(node: DNode, g: int, depth: int) -> int:
    kids = _kids(node, g, depth)
    return sum(_leaves(c, g + 1, depth) for c in kids) if kids else 1


class _Fan:
    """One attempt at a given depth and format."""

    def __init__(self, chart: DescendantChart, fmt: PlateFormat, fonts: Dict[str, str], depth: int):
        self.chart, self.fmt, self.fonts, self.depth = chart, fmt, fonts, depth
        self.loc = chart.locale
        self.plate = Plate(fmt, fonts)
        self.pad = em(fmt.min_pt) * 0.35
        self.det = fmt.min_pt
        self._min_cache: Dict[Tuple[int, str, str], Optional[float]] = {}
        self.number_only = False

    # Labels ------------------------------------------------------------------------------------------------------

    def name_rows(self, card: DCard, size: float) -> List[LabelRow]:
        if card.kind == "withheld":
            return [(card.name, "serif", size, "italic", "ink-soft", 0.0)]
        rows: List[LabelRow] = [(first_name(card), "serif", size, "bold" if card.kind != "repeat" else "regular",
                                 "ink", 0.0)]
        if card.kind == "repeat" and card.repeat_of:
            rows.append((f"= {card.repeat_of}", "sans", max(self.det, round(size * 0.74, 2)), "regular", "accent",
                         0.0))
        elif card.show_number and card.number:
            rows.append((card.number, "sans", max(self.det, round(size * 0.74, 2)), "regular", "ink-soft", 0.0))
        return rows

    def number_rows(self, card: DCard) -> List[LabelRow]:
        return [(card.number or "", "sans", self.det, "regular", "ink", 0.0)]

    def ring(self, g: int) -> Tuple[float, float]:
        return self.rc + (g - 1) * self.dr, self.rc + g * self.dr

    def need(self, card: DCard, g: int, numbers: bool) -> Optional[float]:
        rows = self.number_rows(card) if numbers else self.name_rows(card, self.fmt.min_pt)
        key = (g, "|".join(r[0] for r in rows), rows[0][3])
        if key not in self._min_cache:
            r0, r1 = self.ring(g)
            probe = Wedge(0.0, 0.0, r0, r1, -90.0, 270.0, "person")
            self._min_cache[key] = min_span(probe, rows, self.plate.measure, self.pad,
                                            orientations=self.orientations(g))
        return self._min_cache[key]

    @staticmethod
    def orientations(g: int) -> Tuple[str, ...]:
        """The inner rings read level, as in the approved design; further out the text follows the ring."""
        return ("level", "along", "across") if g <= 2 else ("along", "across")

    def ring_cap(self, g: int) -> float:
        sizes = self.fmt.names_pt
        return sizes[min(len(sizes) - 1, 2 + g)]

    # Geometry ----------------------------------------------------------------------------------------------------

    def spans(self, numbers: bool) -> Optional[List[Tuple[DNode, int, float, float]]]:
        depth = self.depth
        required: Dict[int, float] = {}

        def req(node: DNode, g: int) -> float:
            own = self.need(node.card, g, numbers)
            if own is None:
                raise Fit()
            kids = _kids(node, g, depth)
            value = max(own, sum(req(c, g + 1) for c in kids))
            required[id(node)] = value
            return value

        out: List[Tuple[DNode, int, float, float]] = []

        def place(nodes: List[DNode], g: int, start: float, total: float) -> bool:
            spans = allocate([_leaves(n, g, depth) for n in nodes], [required[id(n)] for n in nodes], total)
            if spans is None:
                return False
            a = start
            for n, span in zip(nodes, spans):
                out.append((n, g, a, a + span))
                kids = _kids(n, g, depth)
                if kids and not place(kids, g + 1, a, span):
                    return False
                a += span
            return True

        top = _kids(self.chart.root, 0, depth)
        try:
            for n in top:
                req(n, 1)
        except Fit:
            return None
        return out if place(top, 1, -90.0, 360.0) else None

    # Composition -------------------------------------------------------------------------------------------------

    def empty_bands(self, layout: Sequence[Tuple[DNode, int, float, float]], cx: float,
                    cy: float) -> List[Wedge]:
        """Every ring is closed: beyond a person with no drawn children, each further ring gets an empty segment
        over their span. Neighbouring empty segments in a ring are joined, so they read as one empty band."""
        gaps: Dict[int, List[Tuple[float, float]]] = {}
        for node, g, a0, a1 in layout:
            if not _kids(node, g, self.depth):
                for outer in range(g + 1, self.depth + 1):
                    gaps.setdefault(outer, []).append((a0, a1))
        out = []
        for g, spans in sorted(gaps.items()):
            r0, r1 = self.ring(g)
            merged: List[List[float]] = []
            for a0, a1 in sorted(spans):
                if merged and abs(merged[-1][1] - a0) < 1e-6:
                    merged[-1][1] = a1
                else:
                    merged.append([a0, a1])
            out += [Wedge(cx, cy, r0, r1, a0, a1, "empty", "paper-deep", 1.0, gen=g) for a0, a1 in merged]
        return out

    def centre_rows(self, size: float) -> List[LabelRow]:
        chart = self.chart
        root, partner = chart.root.card, chart.root_partner
        if root.kind == "withheld" or (partner is not None and partner.kind == "withheld"):
            label = chart.project_name or root.name
            return [(label, "serif", size, "bold", "ink", 0.0)]
        if partner is None:
            return [(w, "serif", size, "bold", "ink", 0.0) for w in (root.given or root.name, root.surname) if w]
        a = root.surname or root.name
        b = partner.surname or partner.name
        return [(a, "serif", size, "bold", "ink", 0.0), (f"& {b}", "serif", size, "italic", "ink", 0.0)]

    def build(self, notes: Sequence[str]) -> Optional[Page]:
        f, plate, chart, depth = self.fmt, self.plate, self.chart, self.depth
        s = fan_strings(self.loc)
        top = plate.header(fan_strings(self.loc)["title"], _subtitle(depth, self.loc))
        bottom = plate.footer(s["caption"], _surnames(chart), notes)
        body_h = bottom - top
        inner_w = f.width - 2 * f.margin
        key_w = inner_w * 0.3 if depth else 0.0
        gap = inner_w * 0.06 if depth else 0.0
        R = min(body_h / 2, (inner_w - key_w - gap) / 2)
        if R <= 0:
            raise Fit()
        left = (f.width - (2 * R + gap + key_w)) / 2
        cx, cy = left + R, top + body_h / 2

        # The centre: the largest size up to the first ring's that fits a disc of at most a third of the radius.
        centre_texts = None
        for size in [x for x in f.names_pt if x <= self.ring_cap(0) + EPS] or [f.min_pt]:
            rows = self.centre_rows(size)
            texts = fit_label(Wedge(cx, cy, 0.0, R, 0.0, 360.0, "centre"), rows, plate.measure, 0.0)
            if texts is None:
                continue
            need = max(((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 for t in texts for x, y in text_polygon(t))
            if need + self.pad * 2 <= R / 3 or size <= f.min_pt + EPS:
                centre_texts = texts
                self.rc = max(R * (0.24 if depth else 1.0), need + self.pad * 2)
                break
        if centre_texts is None or (depth and self.rc > R * 0.5):
            raise Fit()
        self.dr = (R - self.rc) / depth if depth else 0.0
        if depth and self.dr < line_height_mm(f.min_pt) + 2 * self.pad:
            raise Fit()

        layout = self.spans(numbers=False) or self.spans(numbers=True)
        if depth and layout is None:
            raise Fit()
        wedges: List[Wedge] = [Wedge(cx, cy, 0.0, self.rc, 0.0, 360.0, "centre", "paper-deep", 1.0,
                                     card=chart.root.card, labels=centre_texts)]
        by_gen: Dict[int, List[Wedge]] = {}
        for node, g, a0, a1 in layout or []:
            card = node.card
            r0, r1 = self.ring(g)
            kind = card.kind if card.kind in ("withheld", "repeat") else "person"
            branch = max(card.branch, 0)
            color, tint = ((_branch_token(branch), TINTS[min(g - 1, len(TINTS) - 1)]) if kind != "withheld"
                           else ("paper-deep", 1.0))
            w = Wedge(cx, cy, r0, r1, a0, a1, kind, color, tint, card=card, gen=g, dashed=kind == "repeat")
            wedges.append(w)
            by_gen.setdefault(g, []).append(w)
        wedges += self.empty_bands(layout or [], cx, cy)

        numbered: Dict[int, List[Wedge]] = {}
        for g, ring in by_gen.items():
            sizes = [x for x in f.names_pt if x <= self.ring_cap(g) + EPS and x >= f.min_pt - EPS] or [f.min_pt]
            orient = self.orientations(g)
            # One name size per ring, the largest most of its people fit; the rest step down on their own.
            people = [w for w in ring if w.kind == "person"] or ring
            chosen = sizes[-1]
            for size in sizes:
                fits = sum(1 for w in people
                           if fit_label(w, self.name_rows(w.card, size), plate.measure, self.pad, orient))
                if fits >= 0.8 * len(people):
                    chosen = size
                    break
            for w in ring:
                for size in [x for x in sizes if x <= chosen + EPS]:
                    texts = fit_label(w, self.name_rows(w.card, size), plate.measure, self.pad, orient)
                    if texts:
                        w.labels = texts
                        break
                if not w.labels:
                    texts = fit_label(w, self.number_rows(w.card), plate.measure, self.pad)
                    if texts is None:
                        raise Fit()
                    w.labels = texts
                    numbered.setdefault(g, []).append(w)
                    self.number_only = True

        self.key(left + 2 * R + gap, key_w, cy, by_gen, numbered, top, bottom)
        for w in wedges:
            plate.texts.extend(w.labels)
        page = plate.page()
        page.wedges = wedges
        return page

    def key(self, x: float, width: float, cy: float, by_gen: Dict[int, List[Wedge]],
            numbered: Dict[int, List[Wedge]], top: float, bottom: float) -> None:
        """The generation key: a roman numeral, the generation's name and its people, entry by entry."""
        if not by_gen:
            return
        f, plate, loc = self.fmt, self.plate, self.loc
        for scale in (1.0, 0.9, 0.8, 0.7, 0.6):
            title_pt = max(f.min_pt, round(f.family_pt * 1.3 * scale, 2))
            people_pt = max(f.min_pt, round(f.subtitle_pt * scale, 2))
            num_pt = people_pt
            indent = max(plate.measure("VIII", "sans", num_pt) + em(num_pt), width * 0.12)
            entries = []
            for g in sorted(by_gen):
                ring = by_gen[g]
                people = [w for w in ring if w.kind == "person"]
                listed = [first_name(w.card) for w in people]
                lines: List[str] = []
                if people:
                    named = not any(w.kind == "person" for w in numbered.get(g, []))
                    text = join_names(listed, loc) if named else ""
                    wrapped = plate.wrap(text, "sans", people_pt, width - indent, max_lines=2) if text else None
                    lines = wrapped or [count_phrase(len(people), g, loc)]
                refs = [_key_entry(w) for w in numbered.get(g, [])]
                ref_lines = _pack(refs, lambda t: plate.measure(t, "sans", people_pt), width - indent)
                entries.append((g, lines + ref_lines))
            lh_title, lh_people = line_height_mm(title_pt), line_height_mm(people_pt)
            gap = em(people_pt) * 1.6
            heights = [lh_title + len(lines) * lh_people for _, lines in entries]
            total = sum(heights) + gap * 2 * (len(entries) - 1) + gap * len(entries)
            if total <= bottom - top:
                break
        else:
            raise Fit()
        y = max(top, cy - total / 2)
        for (g, lines), h in zip(entries, heights):
            numeral = ROMAN[g - 1] if g <= len(ROMAN) else str(g)
            plate.add_text(numeral, x, y + (lh_title - line_height_mm(num_pt)) / 2 + em(num_pt) * 0.1, "sans",
                           num_pt, "gold")
            t = plate.add_text(generation_title(g, loc), x + indent, y, "serif", title_pt, "ink")
            if t.box.right > x + width + EPS:
                raise Fit()
            yy = y + lh_title + em(people_pt) * 0.25
            for line in lines:
                plate.add_text(line, x + indent, yy, "sans", people_pt, "ink-soft")
                yy += lh_people
            rule_y = yy + gap * 0.6
            plate.lines.append(Line([(x, rule_y), (x + width, rule_y)], "line", f.rule_pt * 0.8))
            y = rule_y + gap * 1.4


def _key_entry(w: Wedge) -> str:
    """How the key resolves a wedge that shows only its number: the name, or the reference of a repeat."""
    card = w.card
    if w.kind == "repeat" and card.repeat_of:
        return f"{card.number}\u00a0= {card.repeat_of}"
    return f"{card.number}\u00a0{first_name(card) if w.kind != 'withheld' else card.name}"


def _pack(items: Sequence[str], measure, width: float, sep: str = " \u00b7 ") -> List[str]:
    """Items joined with `sep` into lines no wider than `width`; an item is never split."""
    lines: List[str] = []
    current = ""
    for item in items:
        candidate = current + sep + item if current else item
        if current and measure(candidate) > width:
            lines.append(current)
            current = item
        else:
            current = candidate
    if current:
        lines.append(current)
    if any(measure(line) > width for line in lines):
        raise Fit()
    return lines


def _branch_token(branch: int) -> str:
    """The accent, gold, then the theme's further branch colours, in turn."""
    tokens = ("accent", "gold", "branch-3", "branch-4", "branch-5", "branch-6", "branch-7", "branch-8")
    return tokens[branch % len(tokens)]


def _surnames(chart: DescendantChart) -> str:
    cards = [chart.root.card] + ([chart.root_partner] if chart.root_partner else [])
    return " / ".join(c.surname.upper() for c in cards if c.kind == "root" and c.surname)


def _notes(chart: DescendantChart, depth: int) -> List[str]:
    s, cs, fs = desc_strings(chart.locale), chart_strings(chart.locale), fan_strings(chart.locale)
    out: List[str] = []
    cards = []

    def visit(n: DNode, g: int) -> None:
        cards.append(n.card)
        for c in _kids(n, g, depth):
            visit(c, g + 1)

    visit(chart.root, 0)
    if any(c.kind == "repeat" or c.show_number for c in cards):
        out.append(s["numbers_person"] if chart.root_partner is None else s["numbers"])
        out.append(cs["repeat_note"])
    if chart.audience != "shared" and any(c.kind == "withheld" for c in cards):
        out.append(cs["privacy"])
    if depth < chart.recorded_generations:
        out.append(fs["more_gens"])
    return out


@explains_signs
def layout_descendant_fan(chart: DescendantChart, layout: str = "poster", theme: Optional[str] = None,
                          auto: bool = True) -> Sheet:
    """Lay the descendant fan out at final size. With `auto` the fan keeps as many of the chart's generations as
    fit at the minimum type size; without it, exactly the chart's generations or ChartDoesNotFit."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    fmt, fonts = PLATE_FORMATS[layout], _fonts(theme)
    want = max(chart.generations, 0)
    depths = list(range(want, -1, -1)) if auto else [want]
    numbers_note = desc_strings(chart.locale)["numbers_person" if chart.root_partner is None else "numbers"]

    def attempt(depth: int, notes: List[str]) -> Tuple[Optional[Page], bool]:
        fan = _Fan(chart, fmt, fonts, depth)
        try:
            return fan.build(notes), fan.number_only
        except Fit:
            return None, False

    for depth in depths:
        notes = _notes(chart, depth)
        page, number_only = attempt(depth, notes)
        if page is not None and number_only and numbers_note not in notes:
            # A wedge shows its d'Aboville number only, so the footer says where the numbers start.
            page, _ = attempt(depth, [numbers_note] + notes)
        if page is not None:
            warnings = []
            if depth < want:
                warnings.append(f"Showing {depth} of the {want} generations of descendants so the type stays at "
                                f"{fmt.min_pt} pt or larger.")
            min_pt = min(t.size_pt for t in page.texts)
            sheet = Sheet(fmt.name, [page], (int(fmt.width), int(fmt.height)), fmt.bleed, depth, min_pt,
                          PlateChart(fan_strings(chart.locale)["title"], chart.locale, chart.project_name,
                                     chart.audience), fonts, warnings)
            # This fan has first names only. The couple in its centre is named by surname.
            sheet.years_left_out = len({n.card.person_id for n in chart.root.walk()
                                        if (n is not chart.root or chart.root_partner is None) and n.card.gen <= depth
                                        and n.card.years and n.card.person_id})
            return sheet
    raise ChartDoesNotFit(
        f"{want} generations of descendants do not fit the {layout} fan at {fmt.min_pt} pt or larger. "
        "Use fewer --generations or the poster layout.")
