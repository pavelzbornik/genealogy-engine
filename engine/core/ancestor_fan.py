"""The ancestor fan as a print chart: one person's ancestors in rings, at poster or page size.

It follows the book's fan (export_book `_render_fan_svg`): a full circle with the person in the centre, the father's
half above and the mother's below, each ring one generation further back, and each wedge with its K, Sosa or
Ahnentafel number, the name and the years. Wedges are tinted by lineage: the inner rings share the accent, and from
the great-grandparents outward each of the eight lineages takes its own colour, lighter in each further ring. This
module adds what print needs: final-size measurement at the format's minimum type, a depth that fits, the shared
plate's header and footer, trim and bleed, and a shared rendition.

Numbers. When the person has a number in the workspace's ancestor numbering, every wedge carries the book's number
(the person k, their parents 2k and 2k+1). Otherwise the chart numbers from the person (1).

The ancestors are selected by the couple chart's walk (`couple_chart.walk_ancestors`), as for the bowtie and the
pedigree. A person reached on several lines is drawn once, at the lowest number; the other wedges refer to it
("= Sosa 72"), and the positions above a reference stay open. A cycle in the recorded parentage ends at the second
visit with such a reference and is listed in `cycles`, including a loop between the father's and the mother's
lines.

Privacy. A private draft keeps every position: a withheld person's wedge is hatched with a "living" or "protected"
label, and an unknown parent's position is an empty wedge with its number. A shared rendition follows the couple
chart's slot rule: every position without a printable person is the same blank wedge, with no name, number, date,
label or colour, whether the person is unknown, living or restricted. A restricted person's ancestors are left out;
a living person's ancestors stay. Restricted events read as unknown in both audiences.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .book_model import LOCALE_STRINGS, _load_project_config, _print_name, strings_for
from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, em
from .chart_text import line_height_mm
from .couple_chart import (AUDIENCES, ChartDoesNotFit, _hidden_events, _Tree, _years, chart_strings, generations_label,
                           walk_ancestors)
from .couple_layout import Page, Sheet, _fonts
from .descendant_fan import _pack
from .descendant_layout import PlateChart
from .publication_privacy import is_restricted, is_withheld
from .radial import EPS, LabelRow, Wedge, fit_label
from .year_text import count_years, explains_signs, narrow_years, short_years

MAX_GENERATIONS = 12
FAN_LINEAGES = ("accent", "gold", "branch-3", "branch-4", "branch-5", "branch-6", "branch-7", "branch-8")
# Share of the colour over the paper: the inner rings, then the lineage rings outward.
INNER_TINT = 0.3
LINEAGE_TINTS = (0.5, 0.36, 0.25, 0.18, 0.13, 0.1)

ANCESTOR_FAN_STRINGS: Dict[str, Dict[str, str]] = {
    "fr": {
        "subtitle": "Ascendance sur {n} générations \u00b7 le père en haut, la mère en bas",
        "subtitle_1": "Les parents \u00b7 le père en haut, la mère en bas",
        "caption": "Chaque anneau remonte d\u2019une génération.",
        "numbers_chart": "Numéros comptés depuis la personne au centre (1)\u00a0: père 2, mère 3, parents de n en 2n "
                         "et 2n+1.",
        "more_gens": "Les générations plus anciennes figurent sur la table d\u2019ascendance.",
        "empty": "\u2014",
    },
    "en": {
        "subtitle": "Ancestors over {n} generations \u00b7 father above, mother below",
        "subtitle_1": "The parents \u00b7 father above, mother below",
        "caption": "Each ring goes back one generation.",
        "numbers_chart": "Numbers count from the person in the centre (1): father 2, mother 3, and the parents of n are "
                         "2n and 2n+1.",
        "more_gens": "Earlier generations continue in the ancestor register.",
        "empty": "\u2014",
    },
    "cs": {
        "subtitle": "Předkové: {gens} \u00b7 otec nahoře, matka dole",
        "subtitle_1": "Rodiče \u00b7 otec nahoře, matka dole",
        "caption": "Každý prstenec je o generaci starší.",
        "numbers_chart": "Čísla počítají od osoby uprostřed (1): otec 2, matka 3, rodiče osoby n jsou 2n a 2n+1.",
        "more_gens": "Starší generace pokračují ve vývodu.",
        "empty": "\u2014",
    },
}


def fan_strings(locale: str) -> Dict[str, str]:
    return ANCESTOR_FAN_STRINGS.get((locale or "en").lower().split("-")[0], ANCESTOR_FAN_STRINGS["en"])


@dataclass
class FanSlot:
    """One position of the fan. `pos` counts from the person (1), `number` is what prints."""

    pos: int
    gen: int
    kind: str                       # root | person | withheld | repeat | empty | blank | open
    number: Optional[int] = None
    name: str = ""
    years: str = ""
    surname: str = ""
    person_id: Optional[str] = None
    repeat_of: Optional[int] = None
    paths: int = 1


@dataclass
class AncestorFan:
    locale: str
    prefix: str
    numbering: str                  # book | chart
    title: str
    root: FanSlot
    slots: List[FanSlot]            # every position of generations 1..`generations`, by position
    generations: int
    recorded_generations: int
    privacy: Dict[str, int]
    audience: str = "private"
    project_name: str = ""
    cycles: List[List[str]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    withheld_people: List[Dict[str, Any]] = field(default_factory=list, repr=False)

    def slot(self, pos: int) -> Optional[FanSlot]:
        if pos == 1:
            return self.root
        g = pos.bit_length() - 1
        if g > self.generations:
            return None
        return self.slots[pos - 2]

    def limited(self, generations: int) -> "AncestorFan":
        from dataclasses import replace

        return replace(self, slots=[s for s in self.slots if s.gen <= generations],
                       generations=min(generations, self.generations))


def build_ancestor_fan(con: Any, person: str, generations: int = 5, locale: Optional[str] = None,
                       audience: str = "private") -> AncestorFan:
    """Select `person` and their ancestors over `generations` rings."""
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {', '.join(AUDIENCES)}")
    if generations < 1:
        raise ValueError("generations must be at least 1")
    # No format prints a twelfth ring at the minimum type size (2,048 wedges), so deeper positions are not built.
    generations = min(generations, MAX_GENERATIONS)
    shared = audience == "shared"
    cfg = _load_project_config(con)
    loc = (locale or str(cfg.get("locale") or "cs")).lower().split("-")[0]
    loc = loc if loc in LOCALE_STRINGS else "en"
    t, s = strings_for(loc), chart_strings(loc)
    tree = _Tree(con)
    row = tree.row(person)
    if row is None:
        raise ValueError(f"Unknown person {person!r}")
    if shared and is_withheld(row):
        raise ValueError("The person is withheld (living or restricted), so this fan has no shared rendition.")
    k = row["primary_kekule"]
    book = k is not None and int(k) >= 1
    prefix = t["ancestor_prefix"] if book else s["chart_prefix"]

    def number(pos: int) -> int:
        if not book:
            return pos
        top = 1 << (pos.bit_length() - 1)
        return int(k) * top + (pos - top)

    privacy = {"withheld": 0, "restricted": 0, "living": 0, "unnamed_parents_hidden": 0}
    counted: Set[str] = set()
    withheld_people: List[Dict[str, Any]] = []

    def count(r: Dict[str, Any]) -> None:
        if r["id"] in counted or not is_withheld(r):
            return
        counted.add(r["id"])
        withheld_people.append({"id": r["id"], "full_name": r["full_name"]})
        privacy["withheld"] += 1
        privacy["restricted" if is_restricted(r) else "living"] += 1

    def person_slot(r: Dict[str, Any], pos: int, gen: int) -> FanSlot:
        if is_withheld(r):
            count(r)
            return FanSlot(pos, gen, "withheld", number(pos),
                           name=t["living_person"] if r["is_living"] else t.get("restricted_person", ""))
        return FanSlot(pos, gen, "person", number(pos), name=_print_name(r["full_name"]) or t["unknown_name"],
                       years=_years(r, t), surname=str(r["surname"] or ""), person_id=r["id"])

    root = person_slot(row, 1, 0)
    root.kind = "root" if root.kind == "person" else root.kind
    # The couple chart's walk selects the ancestors, so repeats, privacy and cycles follow the same rules. Its
    # unknown and unnamed parents are the fan's empty wedge (blank when shared), and the unnamed-parent count stays
    # out of the fan's report because the fan draws every unknown position the same way.
    cards, _, cycles = walk_ancestors(tree, [(1, person, "")], generations, shared, number,
                                      lambda r, _kind, _side, gen, pos: person_slot(r, pos, gen), count,
                                      dict(privacy), t, s, datetime.date.today().year, drawn={person: root})
    full = {root.number: root}
    full.update((c.number, c) for c in cards if isinstance(c, FanSlot))
    slots: Dict[int, FanSlot] = {}
    for c in cards:
        if isinstance(c, FanSlot):
            slots[c.pos] = c
        elif c.kind == "repeat":
            ref = full.get(c.repeat_of)
            slots[c.pos] = FanSlot(c.pos, c.gen, "repeat", number(c.pos), name=ref.name if ref else "",
                                   years=ref.years if ref else "", repeat_of=c.repeat_of)
        elif c.kind == "blank" or shared:
            slots[c.pos] = FanSlot(c.pos, c.gen, "blank")
        else:   # an unknown or unnamed parent in a private draft
            slots[c.pos] = FanSlot(c.pos, c.gen, "empty", number(c.pos))
    # Every position is drawn: above a reference it stays open, above an empty or blank wedge it is empty too.
    for pos in range(2, 2 ** (generations + 1)):
        if pos not in slots:
            below = slots.get(pos // 2, root)
            if below.kind in ("repeat", "open"):
                slots[pos] = FanSlot(pos, pos.bit_length() - 1, "open")
            else:
                slots[pos] = FanSlot(pos, pos.bit_length() - 1, "blank" if shared else "empty",
                                     None if shared else number(pos))
    ordered = [slots[p] for p in range(2, 2 ** (generations + 1))]
    recorded = tree.depth(person, shared)
    if any(is_withheld(r) for r in [row]):
        title = str(cfg.get("name") or "")
    else:
        title = root.name
    return AncestorFan(locale=loc, prefix=prefix, numbering="book" if book else "chart", title=title, root=root,
                       slots=ordered, generations=generations, recorded_generations=recorded, privacy=privacy,
                       audience=audience, project_name=str(cfg.get("name") or ""), cycles=cycles,
                       withheld_people=withheld_people)


# Layout ---------------------------------------------------------------------------------------------------------


def _lineage(pos: int) -> int:
    """The great-grandparent (generation 3) a position descends from, 0 to 7; -1 inside it."""
    g = pos.bit_length() - 1
    if g < 3:
        return -1
    return (pos >> (g - 3)) - 8


class _FanLayout:
    def __init__(self, fan: AncestorFan, fmt: PlateFormat, fonts: Dict[str, str], depth: int):
        self.fan, self.fmt, self.fonts, self.depth = fan, fmt, fonts, depth
        self.plate = Plate(fmt, fonts)
        self.pad = em(fmt.min_pt) * 0.35
        self.number_only: List[FanSlot] = []
        self.years_left_out = 0

    def number_text(self, slot: FanSlot) -> str:
        return f"{self.fan.prefix}\u00a0{slot.number}" if slot.number is not None else ""

    def variants(self, slot: FanSlot, size: float, dated_only: bool = False) -> List[List[LabelRow]]:
        """Labels from the fullest to the barest, at name size `size`."""
        det = max(self.fmt.min_pt, round(size * 0.74, 2))
        num = (self.number_text(slot), "sans", det, "regular", "ink-soft", 0.0)
        if slot.kind == "empty":
            return [[num, (fan_strings(self.fan.locale)["empty"], "sans", det, "regular", "ink-soft", 0.0)]]
        if slot.kind == "withheld":
            return [[num, (slot.name, "serif", size, "italic", "ink-soft", 0.0)]]
        ref = (f"= {self.fan.prefix}\u00a0{slot.repeat_of}", "sans", det, "regular", "accent", 0.0)
        out: List[List[LabelRow]] = []
        undated: List[List[LabelRow]] = []
        style = "regular" if slot.kind == "repeat" else "bold"
        for lines in (1, 2, 3):
            wrapped = self.plate.wrap(slot.name, "serif", size, 1e9 if lines == 1 else self._wrap_width(slot, size,
                                                                                                         lines),
                                      style, max_lines=lines)
            if not wrapped:
                continue
            names = [(line, "serif", size, style, "ink", 0.0) for line in wrapped]
            tail = [ref] if slot.kind == "repeat" else ([(slot.years, "sans", det, "regular", "ink-soft", 0.0)]
                                                         if slot.years else [])
            out.append([num] + names + tail)
            if slot.kind != "repeat" and narrow_years(slot.years) != [slot.years]:
                for rows in ([short_years(slot.years)], narrow_years(slot.years)):
                    out.append([num] + names + [(row, "sans", det, "regular", "ink-soft", 0.0) for row in rows])
            if slot.kind != "repeat" and slot.years:
                undated.append([num] + names)
                if narrow_years(slot.years) == [slot.years]:
                    out.append(undated.pop())
        out += undated if not dated_only else []
        if slot.kind == "repeat":
            out.append([num, ref])
        return out

    def bare(self, slot: FanSlot) -> Tuple[List[LabelRow], bool]:
        """The smallest label at the minimum size, and whether the legend must resolve it: the reference for a
        repeat, the number for everyone else (an empty position has nothing to resolve)."""
        size = self.fmt.min_pt
        if slot.kind == "repeat":
            return [(f"= {self.fan.prefix}\u00a0{slot.repeat_of}", "sans", size, "regular", "accent", 0.0)], False
        return [(self.number_text(slot), "sans", size, "regular", "ink-soft", 0.0)], slot.kind != "empty"

    def _wrap_width(self, slot: FanSlot, size: float, lines: int) -> float:
        full = self.plate.measure(slot.name, "serif", size, "bold")
        return full / lines * 1.25

    def build(self, notes: Sequence[str], legend: bool) -> Page:
        f, plate, fan, depth = self.fmt, self.plate, self.fan, self.depth
        s = fan_strings(fan.locale)
        subtitle = s["subtitle_1"] if depth == 1 else ""
        if depth > 1:
            subtitle = s["subtitle"].format(n=depth, gens=generations_label(depth, fan.locale))
        top = plate.header(fan.title, subtitle)
        bottom = plate.footer(s["caption"], _surnames(fan), notes)
        body_h = bottom - top
        inner_w = f.width - 2 * f.margin
        legend_w = inner_w * 0.24 if legend else 0.0
        gap = inner_w * 0.04 if legend else 0.0
        R = min(body_h / 2, (inner_w - legend_w - gap) / 2)
        left = (f.width - (2 * R + gap + legend_w)) / 2
        cx, cy = left + R, top + body_h / 2
        # Rings widen outward, where the names have the least angle: the centre, then 1 : 1.15 : 1.3 ...
        weights = [1.25] + [1.0 + 0.15 * g for g in range(depth)]
        unit = R / sum(weights)
        radii = [0.0]
        for wgt in weights:
            radii.append(radii[-1] + unit * wgt)
        wedges: List[Wedge] = []
        centre = Wedge(cx, cy, 0.0, radii[1], 0.0, 360.0, "centre", "paper", 1.0, card=fan.root, pos=1)
        wedges.append(centre)
        for slot in fan.slots:
            if slot.gen > depth or slot.kind == "open":
                continue
            g = slot.gen
            step = 360.0 / (2 ** g)
            a0 = (180.0 + (slot.pos - 2 ** g) * step) % 360.0
            kind = {"person": "person", "repeat": "repeat", "withheld": "withheld"}.get(slot.kind, slot.kind)
            if kind in ("empty", "blank"):
                color, tint = "paper-deep", 1.0
            else:
                lin = _lineage(slot.pos)
                color = "accent" if lin < 0 else FAN_LINEAGES[lin]
                tint = INNER_TINT if lin < 0 else LINEAGE_TINTS[min(g - 3, len(LINEAGE_TINTS) - 1)]
            wedges.append(Wedge(cx, cy, radii[g], radii[g + 1], a0, a0 + step, kind, color, tint,
                                card=None if kind == "blank" else slot, pos=slot.pos, gen=g,
                                dashed=kind == "repeat"))
        sizes = list(f.names_pt)
        for w in wedges:
            slot = w.card
            if slot is None:
                continue
            cap = sizes[min(len(sizes) - 1, 4 + w.gen)]
            placed = None
            # A rough year is wider. It goes only when no size of type leaves room for it.
            rough = w.kind != "centre" and slot.kind != "repeat" and narrow_years(slot.years) != [slot.years]
            tries = [(x, dated) for dated in ((True, False) if rough else (False,)) for x in sizes if x <= cap + EPS]
            for size, dated in tries:
                variants = self.variants(slot, size, dated) if w.kind != "centre" else self.centre_rows(slot, size)
                for rows in variants:
                    placed = fit_label(w, rows, plate.measure, self.pad)
                    if placed:
                        break
                if placed:
                    break
            if not placed and w.kind != "centre":
                rows, resolve = self.bare(slot)
                placed = fit_label(w, rows, plate.measure, self.pad)
                if placed and resolve:
                    self.number_only.append(slot)
            if not placed:
                raise Fit()
            w.labels = placed
            if slot.kind != "repeat" and slot.years and slot not in self.number_only:
                self.years_left_out += not any(count_years(t.text) for t in placed)
        if self.number_only and not legend:
            raise _NeedLegend()
        if self.number_only:
            self.legend(left + 2 * R + gap, legend_w, top, bottom)
        for w in wedges:
            plate.texts.extend(w.labels)
        page = plate.page()
        page.wedges = wedges
        return page

    def centre_rows(self, slot: FanSlot, size: float) -> List[List[LabelRow]]:
        det = max(self.fmt.min_pt, round(size * 0.74, 2))
        num = (self.number_text(slot), "sans", det, "regular", "ink-soft", 0.0)
        out = []
        for lines in (1, 2, 3):
            wrapped = self.plate.wrap(slot.name, "serif", size, self._wrap_width(slot, size, lines) if lines > 1
                                      else 1e9, "bold", max_lines=lines)
            if wrapped:
                rows = [num] + [(line, "serif", size, "bold", "ink", 0.0) for line in wrapped]
                for years in dict.fromkeys(((slot.years,), (short_years(slot.years),), tuple(narrow_years(slot.years)))):
                    out.append(rows + [(row, "sans", det, "regular", "ink-soft", 0.0) for row in years if row])
        return out

    def legend(self, x: float, width: float, top: float, bottom: float) -> None:
        """Numbers whose wedge was too narrow for the name, resolved beside the fan."""
        f, plate = self.fmt, self.plate
        size = f.min_pt
        lines: List[str] = []
        for slot in sorted(self.number_only, key=lambda sl: sl.number or 0):
            text = f"{self.number_text(slot)}\u2002{slot.name}"
            if slot.kind == "repeat":
                text += f" (= {slot.repeat_of})"
            elif slot.years:
                text += f", {slot.years}"
            wrapped = plate.wrap(text, "sans", size, width, max_lines=2)
            if wrapped is None:
                raise Fit()
            lines += wrapped
        lh = line_height_mm(size)
        if len(lines) * lh > bottom - top:
            raise Fit()
        y = (top + bottom) / 2 - len(lines) * lh / 2
        for line in lines:
            plate.add_text(line, x, y, "sans", size, "ink-soft")
            y += lh


class _NeedLegend(Exception):
    pass


def _surnames(fan: AncestorFan) -> str:
    names = []
    for pos in (2, 3):
        slot = fan.slot(pos) if fan.generations >= 1 else None
        if slot is not None and slot.kind == "person" and slot.surname:
            names.append(slot.surname.upper())
    if not names and fan.root.surname:
        names = [fan.root.surname.upper()]
    return " / ".join(dict.fromkeys(names))


def _notes(fan: AncestorFan, depth: int) -> List[str]:
    cs, s = chart_strings(fan.locale), fan_strings(fan.locale)
    out = [cs["numbers_book"].format(prefix=fan.prefix) if fan.numbering == "book" else s["numbers_chart"]]
    shown = [sl for sl in fan.slots if sl.gen <= depth]
    if any(sl.kind == "repeat" for sl in shown):
        out.append(cs["repeat_note"])
    if fan.audience != "shared" and any(sl.kind == "withheld" for sl in shown + [fan.root]):
        out.append(cs["privacy"])
    if depth < fan.recorded_generations:
        out.append(s["more_gens"])
    return out


@explains_signs
def layout_fan(fan: AncestorFan, layout: str = "poster", theme: Optional[str] = None, auto: bool = True) -> Sheet:
    """Lay the ancestor fan out at final size: as many of its generations as fit at the minimum type size with
    `auto`, else exactly its generations or ChartDoesNotFit."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    fmt, fonts = PLATE_FORMATS[layout], _fonts(theme)
    want = fan.generations
    if fan.audience == "shared":
        want = min(want, max(fan.recorded_generations, 0))
    depths = list(range(want, -1, -1)) if auto else [want]
    for depth in depths:
        page = None
        for legend in (False, True):
            try:
                made = _FanLayout(fan, fmt, fonts, depth)
                page = made.build(_notes(fan, depth), legend)
                break
            except _NeedLegend:
                continue
            except Fit:
                break
        if page is None:
            continue
        warnings = []
        if depth < fan.generations and fan.audience != "shared" or depth < want:
            warnings.append(f"Showing {depth} of the {fan.generations} generations of ancestors so the type stays at "
                            f"{fmt.min_pt} pt or larger.")
        min_pt = min(t.size_pt for t in page.texts)
        sheet = Sheet(fmt.name, [page], (int(fmt.width), int(fmt.height)), fmt.bleed, depth, min_pt,
                      PlateChart(fan.title, fan.locale, fan.project_name, fan.audience), fonts, warnings)
        sheet.years_left_out = made.years_left_out
        return sheet
    fitting = None
    if not auto:
        for d in range(want - 1, 0, -1):
            try:
                layout_fan(fan.limited(d), layout, theme, auto=False)
                fitting = d
                break
            except ChartDoesNotFit:
                continue
    raise ChartDoesNotFit(
        f"{want} generations of ancestors do not fit the {layout} fan at {fmt.min_pt} pt or larger. "
        + (f"It holds {fitting} here: use --generations {fitting}." if fitting else "Use fewer --generations."))
