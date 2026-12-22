"""Lifelines: one row per person, a bar from the printable birth year to the printable death year on a shared decade
axis, with a dashed marker at the couple's marriage.

`build_lifelines` selects the rows and `layout_lifelines` lays them out on the shared plate. By default the rows are
the couple's parents, the couple and the union's children, each group in tree order. `scope="ancestors"` adds the
couple's ancestors generation by generation (oldest first, the left partner's line before the right partner's), and
`scope="descendants"` adds the union's descendants family by family in d'Aboville order. `generations` sets how
far either scope reaches.

Only printable dates take part in the geometry. A withheld person's dates are never read; a restricted birth or
death reads as unknown with no estimate. An estimated birth (a person with no recorded birth year but an estimate,
whose birth is not restricted) draws a dashed bar start marked "~". The axis covers the printable years and the
marriage year, rounded out to the decade. A shared rendition leaves withheld rows out; a private draft keeps them as
labelled rows without a bar.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .book_model import LOCALE_STRINGS, _load_project_config, _print_name, strings_for
from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, detail_pt, em
from .chart_text import line_height_mm
from .couple_chart import AUDIENCES, ChartDoesNotFit, _hidden_events, _Tree, chart_strings
from .couple_layout import EPS, Line, Page, Sheet, _fonts
from .descendant_layout import PlateChart, generations_label
from .descendants import DNode, build_descendants, choose_partner
from .publication_privacy import is_restricted, is_withheld

SCOPES = ("ancestors", "descendants")
DEFAULT_GENERATIONS = 2
# Lifelines read best at a moderate size; larger names only stretch the rows.
NAME_CAP = {"poster": 26.0, "page": 11.0}

LIFE_STRINGS: Dict[str, Dict[str, str]] = {
    "cs": {
        "title": "Rodina v proudu času",
        "subtitle_marriage": "Životy, které se potkaly kolem sňatku roku {year}",
        "subtitle_couple": "Životy kolem páru: {names}",
        "subtitle_person": "Životy kolem osoby: {names}",
        "scope_ancestors": "předkové: {gens}",
        "scope_descendants": "potomci: {gens}",
        "marriage": "Sňatek \u00b7 {year}",
        "caption": "Výběr: {people} \u00b7 roky narození a úmrtí",
        "people_1": "{n} osoba", "people_2": "{n} osoby", "people_5": "{n} osob",
        "estimate": "Znak ~ a čárkovaný začátek označují odhadnutý rok narození.",
        "sheet": "list {n} z {total}",
    },
    "fr": {
        "title": "Une famille au fil du temps",
        "subtitle_marriage": "Les vies qui se croisent autour du mariage de {year}",
        "subtitle_couple": "Les vies qui se croisent autour de {names}",
        "subtitle_person": "Les vies qui se croisent autour de {names}",
        "scope_ancestors": "ascendance sur {gens}",
        "scope_descendants": "descendance sur {gens}",
        "marriage": "Mariage \u00b7 {year}",
        "caption": "Sélection de {people} \u00b7 Années de naissance et de décès",
        "people_1": "{n} personne", "people_2": "{n} personnes", "people_5": "{n} personnes",
        "estimate": "Le signe ~ et un début en pointillé marquent une année de naissance estimée.",
        "sheet": "feuille {n} sur {total}",
    },
    "en": {
        "title": "A family through time",
        "subtitle_marriage": "The lives that met around the {year} marriage",
        "subtitle_couple": "The lives around {names}",
        "subtitle_person": "The lives around {names}",
        "scope_ancestors": "ancestors over {gens}",
        "scope_descendants": "descendants over {gens}",
        "marriage": "Marriage \u00b7 {year}",
        "caption": "{people} selected \u00b7 Years of birth and death",
        "people_1": "{n} person", "people_2": "{n} people", "people_5": "{n} people",
        "estimate": "A ~ and a dashed start mark an estimated year of birth.",
        "sheet": "sheet {n} of {total}",
    },
}


def life_strings(locale: str) -> Dict[str, str]:
    return LIFE_STRINGS.get((locale or "en").lower().split("-")[0], LIFE_STRINGS["en"])


def people_label(n: int, locale: str) -> str:
    s = life_strings(locale)
    return s["people_1" if n == 1 else ("people_2" if 2 <= n <= 4 else "people_5")].format(n=n)


@dataclass
class LifeRow:
    name: str
    color: str                      # accent (left partner's side), gold (right partner's side), quiet (descendants)
    bold: bool = False
    person_id: Optional[str] = None
    birth: Optional[int] = None     # printable birth year, or the estimate when `estimated`
    death: Optional[int] = None
    estimated: bool = False
    withheld: bool = False


@dataclass
class Lifelines:
    locale: str
    title: str
    subtitle: str
    groups: List[List[LifeRow]]
    marriage_year: Optional[int]
    scope: Optional[str]
    generations: int
    recorded_generations: int
    privacy: Dict[str, int]
    surnames: str
    audience: str = "private"
    project_name: str = ""
    warnings: List[str] = field(default_factory=list)
    cycles: List[List[str]] = field(default_factory=list)
    merged_unions: List[List[str]] = field(default_factory=list)
    withheld_people: List[Dict[str, Any]] = field(default_factory=list, repr=False)

    def rows(self) -> List[LifeRow]:
        return [r for g in self.groups for r in g]


def printable_years(row: Dict[str, Any]) -> Tuple[Optional[int], Optional[int], bool]:
    """(birth, death, birth is an estimate) as a chart may print them. A withheld person has none; a restricted
    event reads as unknown, and an estimate never stands in for a restricted birth."""
    if is_withheld(row):
        return None, None, False
    no_birth, no_death = _hidden_events(row)
    birth = None if no_birth else row.get("birth_year")
    estimated = False
    if not birth and not no_birth and row.get("est_birth_min"):
        birth, estimated = row["est_birth_min"], True
    death = None if no_death else row.get("death_year")
    return (int(birth) if birth else None), (int(death) if death else None), estimated


def axis_limits(chart: Lifelines) -> Optional[Tuple[int, int]]:
    """The first and last decade of the axis: printable years and the marriage year, rounded out to the decade."""
    years = [y for r in chart.rows() for y in (r.birth, r.death) if y]
    if chart.marriage_year:
        years.append(chart.marriage_year)
    if not years:
        return None
    start, end = min(years) // 10 * 10, -(-max(years) // 10) * 10
    return start, max(end, start + 10)


def build_lifelines(con: sqlite3.Connection, person: str, partner: Optional[str] = None, scope: Optional[str] = None,
                    generations: Optional[int] = None, locale: Optional[str] = None,
                    audience: str = "private") -> Lifelines:
    """Select the rows: the couple's parents, the couple and the union's children, widened by `scope`."""
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {', '.join(AUDIENCES)}")
    if scope is not None and scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
    gens = generations if generations is not None else (DEFAULT_GENERATIONS if scope else 1)
    if gens < 1:
        raise ValueError("generations must be at least 1")
    shared = audience == "shared"
    cfg = _load_project_config(con)
    loc = (locale or str(cfg.get("locale") or "cs")).lower().split("-")[0]
    loc = loc if loc in LOCALE_STRINGS else "en"
    t, ls = strings_for(loc), life_strings(loc)
    tree = _Tree(con)
    if tree.row(person) is None:
        raise ValueError(f"Unknown person {person!r}")
    if partner is None:
        partner = choose_partner(tree, person, shared)
    elif tree.row(partner) is None:
        raise ValueError(f"Unknown person {partner!r}")
    roots = [person] + ([partner] if partner else [])
    if len(roots) == 2 and tree.row(roots[0])["sex"] == "F" and tree.row(roots[1])["sex"] == "M":
        roots.reverse()
    desc = build_descendants(con, roots[0], roots[1] if len(roots) == 2 else None, locale=loc, audience=audience,
                             generations=gens if scope == "descendants" else 1, all_unions=len(roots) == 1,
                             keep_order=True)
    privacy = dict(desc.privacy)
    withheld_people = list(desc.withheld_people)
    counted: Set[str] = {str(p["id"]) for p in withheld_people}

    def count(row: Dict[str, Any]) -> None:
        if row["id"] in counted or not is_withheld(row):
            return
        counted.add(row["id"])
        withheld_people.append({"id": row["id"], "full_name": row["full_name"]})
        privacy["withheld"] += 1
        privacy["restricted" if is_restricted(row) else "living"] += 1

    def life_row(row: Dict[str, Any], color: str, bold: bool = False) -> LifeRow:
        if is_withheld(row):
            count(row)
            return LifeRow(name=t["living_person"] if row["is_living"] else t.get("restricted_person", ""),
                           color=color, bold=bold, withheld=True)
        birth, death, estimated = printable_years(row)
        return LifeRow(name=_print_name(row["full_name"]) or t["unknown_name"], color=color, bold=bold,
                       person_id=row["id"], birth=birth, death=death, estimated=estimated)

    # Ancestors, breadth first by chart position (left partner 2, right partner 3, parents of n at 2n and 2n+1).
    up = gens if scope == "ancestors" else 1
    seen: Set[str] = set(roots)
    by_gen: Dict[int, List[Tuple[int, LifeRow]]] = {}
    frontier = [(2 + i, pid, ("accent", "gold")[i]) for i, pid in enumerate(roots)]
    for g in range(1, up + 1):
        nxt = []
        for pos, pid, color in frontier:
            for offset, role in ((0, "father"), (1, "mother")):
                parent = tree.parents.get(pid, {}).get(role)
                if parent is None or parent in seen:
                    continue   # unknown, or a repeated ancestor drawn once
                seen.add(parent)
                prow = tree.row(parent) or {}
                if shared and is_withheld(prow):
                    count(prow)
                    if not is_restricted(prow):
                        nxt.append((2 * pos + offset, parent, color))   # a living person's ancestors stay
                    continue
                by_gen.setdefault(g, []).append((2 * pos + offset, life_row(prow, color)))
                nxt.append((2 * pos + offset, parent, color))
        frontier = nxt
    groups: List[List[LifeRow]] = [[r for _, r in sorted(by_gen[g], key=lambda x: x[0])]
                                   for g in sorted(by_gen, reverse=True)]

    couple = [life_row(tree.row(pid) or {}, ("accent", "gold")[i], bold=True) for i, pid in enumerate(roots)]
    groups.append(couple)

    # Descendants: the union's children, then (descendants scope) each drawn person's children as a family.
    families: List[Tuple[Tuple[int, ...], List[LifeRow]]] = []

    def number(n: DNode) -> Tuple[int, ...]:
        return tuple(int(x) for x in (n.card.number or "0").split("."))

    def visit(node: DNode) -> None:
        kids = [c for u in node.unions for c in u.children if c.card.kind != "repeat"]
        if not kids:
            return
        rows = []
        for c in kids:
            if c.card.kind == "withheld":
                rows.append(LifeRow(name=c.card.name, color="quiet", withheld=True))
            else:
                rows.append(life_row(tree.row(c.card.person_id) or {}, "quiet"))
        families.append((number(node), rows))
        for c in kids:
            if c.card.kind != "withheld":
                visit(c)

    visit(desc.root)
    groups += [rows for _, rows in sorted(families, key=lambda f: f[0])]
    groups = [g for g in groups if g]

    names = [r.name for r in couple if not r.withheld]
    if desc.union_year:
        subtitle = ls["subtitle_marriage"].format(year=desc.union_year)
    elif names:
        subtitle = ls["subtitle_couple" if len(roots) == 2 else "subtitle_person"].format(
            names=chart_strings(loc)["title_pair"].format(a=names[0], b=names[1]) if len(names) == 2 else names[0])
    else:
        subtitle = ""
    if scope == "ancestors":
        recorded = max((tree.depth(pid, shared) for pid in roots), default=0)
    elif scope == "descendants":
        recorded = desc.recorded_generations
    else:
        recorded = 1
    drawn = min(gens, max(recorded, 1))
    if scope:
        # The depth drawn, not the depth asked for: a small family asked for three generations shows one.
        subtitle += (" \u00b7 " if subtitle else "") + ls[f"scope_{scope}"].format(gens=generations_label(drawn, loc))
    surnames = " / ".join(str(tree.row(pid)["surname"] or "").upper() for pid, r in zip(roots, couple)
                          if not r.withheld and tree.row(pid)["surname"])
    return Lifelines(locale=loc, title=ls["title"], subtitle=subtitle, groups=groups,
                     marriage_year=desc.union_year, scope=scope, generations=drawn,
                     recorded_generations=recorded, privacy=privacy, surnames=surnames, audience=audience,
                     project_name=str(cfg.get("name") or ""), cycles=desc.cycles,
                     merged_unions=desc.merged_unions, withheld_people=withheld_people)


# Layout ------------------------------------------------------------------------------------------------------------


class _Page:
    """Draws one lifelines page."""

    def __init__(self, chart: Lifelines, fmt: PlateFormat, fonts: Dict[str, str], name_pt: float,
                 limits: Optional[Tuple[int, int]], groups: Sequence[Sequence[LifeRow]], sheet: Tuple[int, int],
                 people: int):
        self.chart, self.fmt, self.fonts, self.name_pt = chart, fmt, fonts, name_pt
        self.limits, self.groups, self.sheet, self.people = limits, groups, sheet, people
        self.plate = Plate(fmt, fonts)
        self.det = detail_pt(fmt, name_pt)
        self.ls = life_strings(chart.locale)

    def notes(self) -> List[str]:
        out = []
        rows = self.chart.rows()
        if any(r.estimated for r in rows):
            out.append(self.ls["estimate"])
        if self.chart.audience != "shared" and any(r.withheld for r in rows):
            out.append(chart_strings(self.chart.locale)["privacy"])
        return out

    def build(self) -> Page:
        f, plate, chart = self.fmt, self.plate, self.chart
        n, total = self.sheet
        subtitle = chart.subtitle
        if total > 1:
            subtitle += (" \u00b7 " if subtitle else "") + self.ls["sheet"].format(n=n, total=total)
        top = plate.header(chart.title, subtitle)
        caption = self.ls["caption"].format(people=people_label(self.people, chart.locale))
        bottom = plate.footer(caption, chart.surnames, self.notes())
        name_pt, det = self.name_pt, self.det
        lhn, lhd = line_height_mm(name_pt), line_height_mm(det)
        e = em(name_pt)
        bar_h = e * 0.62
        gap = e * 0.45
        left, right = max(plate.inset, f.margin), min(f.width - plate.inset, f.width - f.margin)
        rows = [r for g in self.groups for r in g]
        name_w = max(plate.measure(r.name, "serif", name_pt, "bold" if r.bold else
                                   ("italic" if r.withheld else "regular")) for r in rows)
        year_w = plate.measure("~0000", "sans", det)
        ax0 = left + name_w + e * 1.2 + year_w + gap
        ax1 = right - year_w - 2 * gap
        if ax1 - ax0 < (right - left) * 0.4:
            raise Fit()
        marker = self.chart.marriage_year if self.limits else None
        marker_pt = max(f.min_pt, round(name_pt * 0.9, 2))
        head = (line_height_mm(marker_pt) + e * 0.25 if marker else 0.0) + lhd + e * 0.6
        min_pitch = max(lhn * 1.12, bar_h / 2 + 0.3 + 1.5 * lhd + 0.4)
        group_gap = 0.55
        units = len(rows) + group_gap * (len(self.groups) - 1)
        available = bottom - top - head
        if units * min_pitch > available + EPS:
            raise Fit()
        pitch = min(available / units, lhn * 3.0)
        used = head + units * pitch
        y = top + (bottom - top - used) / 2

        def X(year: float) -> float:
            start, end = self.limits  # type: ignore[misc]
            return ax0 + (year - start) / (end - start) * (ax1 - ax0)

        grid_bottom = y + used
        marker_x = X(marker) if marker else None
        if marker:
            label = self.ls["marriage"].format(year=marker)
            w = plate.measure(label, "serif", marker_pt, "bold")
            x = min(max(marker_x - w / 2, ax0 - year_w), right - w)
            plate.add_text(label, x, y, "serif", marker_pt, "ink", "bold")
            y += line_height_mm(marker_pt) + e * 0.25
        grid_top = y + lhd + e * 0.15
        if self.limits:
            start, end = self.limits
            label_w = plate.measure("0000", "sans", det)
            step = next((s for s in (10, 20, 25, 50, 100, 200, 500)
                         if (X(start + s) - X(start)) >= label_w * 2.4), 1000)
            year = start
            while year <= end:
                x = X(year)
                plate.add_text(str(year), x, y, "sans", det, "ink-soft", anchor="middle")
                plate.lines.append(Line([(x, grid_top), (x, grid_bottom)], "line", f.rule_pt * 0.7))
                year += step
            if marker_x is not None:
                plate.lines.append(Line([(marker_x, grid_top), (marker_x, grid_bottom)], "ink",
                                        f.line_pt, dash=(e * 0.25, e * 0.2)))
        y += lhd + e * 0.6
        for gi, group in enumerate(self.groups):
            if gi:
                y += pitch * group_gap
            for r in group:
                cy = y + pitch / 2
                style = "bold" if r.bold else ("italic" if r.withheld else "regular")
                plate.add_text(r.name, left, cy - lhn / 2, "serif", name_pt, "ink-soft" if r.withheld else "ink",
                               style)
                if self.limits:
                    self.bar(r, cy, X, bar_h, gap, lhd, marker_x)
                y += pitch
        return plate.page()

    def bar(self, r: LifeRow, cy: float, X, bar_h: float, gap: float, lhd: float, marker_x: Optional[float]) -> None:
        plate, det = self.plate, self.det
        width_pt = bar_h * 72 / 25.4
        start_label = (("~" if r.estimated else "") + str(r.birth)) if r.birth else ""
        end_label = str(r.death) if r.death else ""

        def crosses(x: float, w: float) -> bool:
            return marker_x is not None and x - 0.4 < marker_x < x + w + 0.4

        if r.birth and r.death:
            x0, x1 = X(r.birth), X(max(r.death, r.birth))
            solid = x0
            if r.estimated:
                solid = min(X(r.birth + 8), (x0 + x1) / 2)
                plate.lines.append(Line([(x0, cy), (solid, cy)], r.color, width_pt, dash=(bar_h * 0.8, bar_h * 0.5)))
            if x1 > solid:
                plate.lines.append(Line([(solid, cy), (x1, cy)], r.color, width_pt))
            w = plate.measure(start_label, "sans", det)
            if crosses(x0 - gap - w, w + gap):
                plate.add_text(start_label, x0, cy - bar_h / 2 - 0.3 - lhd, "sans", det, "ink-soft")
            else:
                plate.add_text(start_label, x0 - gap, cy - lhd / 2, "sans", det, "ink-soft", anchor="end")
            w = plate.measure(end_label, "sans", det)
            x = x1 + gap
            if crosses(x1, w + gap):
                x = marker_x + gap   # type: ignore[operator]
            plate.add_text(end_label, x, cy - lhd / 2, "sans", det, "ink-soft")
            return
        year = r.birth or r.death
        if not year:
            return   # no printable dates: a name row without a bar
        t = strings_for(self.chart.locale)
        label = start_label if r.birth else f"{t['died']}\u00a0{end_label}"
        if r.birth and not r.estimated:
            label = f"{t['born']}\u00a0{start_label}"
        x = X(year)
        plate.dots.append((x, cy, bar_h * 0.6, r.color))
        w = plate.measure(label, "sans", det)
        lx = x + bar_h * 0.6 + gap
        if crosses(lx, w):
            lx = marker_x + gap   # type: ignore[operator]
        plate.add_text(label, lx, cy - lhd / 2, "sans", det, "ink-soft")


def _sizes(fmt: PlateFormat) -> List[float]:
    return [p for p in fmt.names_pt if p <= NAME_CAP.get(fmt.name, 99)] or [fmt.min_pt]


def layout_lifelines(chart: Lifelines, layout: str = "poster", theme: Optional[str] = None,
                     continue_sheets: bool = False) -> Sheet:
    """Lay the rows out at final size: the largest name size that fits, down to the format's minimum. With
    `continue_sheets`, rows that do not fit one sheet continue on further sheets with the same axis; without it,
    ChartDoesNotFit."""
    if layout not in PLATE_FORMATS:
        raise ValueError(f"Unknown layout {layout!r}")
    fmt = PLATE_FORMATS[layout]
    fonts = _fonts(theme)
    limits = axis_limits(chart)
    people = sum(1 for r in chart.rows() if not r.withheld)

    def attempt(groups: Sequence[Sequence[LifeRow]], sheet: Tuple[int, int], sizes: Sequence[float]) -> Optional[Page]:
        for name_pt in sizes:
            try:
                return _Page(chart, fmt, fonts, name_pt, limits, groups, sheet, people).build()
            except Fit:
                continue
        return None

    page = attempt(chart.groups, (1, 1), _sizes(fmt))
    if page is not None:
        return _sheet(chart, fmt, fonts, [page])
    if not continue_sheets:
        raise ChartDoesNotFit(f"{len(chart.rows())} lifelines do not fit the {layout} at {fmt.min_pt} pt or larger. "
                              "Use --continue to carry them onto further sheets, fewer --generations or the poster.")
    # Continuation: fill each sheet at the minimum size, splitting a family across sheets only when it must.
    rows = [(gi, r) for gi, g in enumerate(chart.groups) for r in g]
    sheets: List[List[List[LifeRow]]] = []
    i = 0
    while i < len(rows):
        lo, hi = 1, len(rows) - i
        while lo < hi:   # the most rows that fit one sheet (marked as one of many, so the subtitle is final)
            mid = (lo + hi + 1) // 2
            if attempt(_regroup(rows[i:i + mid]), (2, 2), [fmt.min_pt]) is not None:
                lo = mid
            else:
                hi = mid - 1
        if attempt(_regroup(rows[i:i + lo]), (2, 2), [fmt.min_pt]) is None:
            raise ChartDoesNotFit(f"A lifeline row does not fit the {layout} at {fmt.min_pt} pt or larger.")
        sheets.append(_regroup(rows[i:i + lo]))
        i += lo
    pages = []
    for n, groups in enumerate(sheets):
        page = attempt(groups, (n + 1, len(sheets)), [fmt.min_pt])
        if page is None:
            raise ChartDoesNotFit(f"Lifelines sheet {n + 1} no longer fits after numbering; use the poster layout.")
        pages.append(page)
    return _sheet(chart, fmt, fonts, pages)


def _regroup(rows: Sequence[Tuple[int, LifeRow]]) -> List[List[LifeRow]]:
    out: List[List[LifeRow]] = []
    last = None
    for gi, r in rows:
        if gi != last:
            out.append([])
            last = gi
        out[-1].append(r)
    return out


def _sheet(chart: Lifelines, fmt: PlateFormat, fonts: Dict[str, str], pages: List[Page]) -> Sheet:
    min_pt = min(t.size_pt for p in pages for t in p.texts)
    return Sheet(fmt.name, pages, (int(fmt.width), int(fmt.height)), fmt.bleed, chart.generations, min_pt,
                 PlateChart(chart.title, chart.locale, chart.project_name, chart.audience), fonts,
                 list(chart.warnings))


def lifelines_sheet(con: sqlite3.Connection, person: str, partner: Optional[str], layout: str,
                    scope: Optional[str] = None, generations: Optional[int] = None, theme: Optional[str] = None,
                    locale: Optional[str] = None, audience: str = "private",
                    continue_sheets: bool = False) -> Tuple[Lifelines, Sheet]:
    """Build and lay out lifelines. A widened scope that does not fit one sheet keeps fewer generations, unless
    `continue_sheets` carries the rows onto further sheets."""
    want = generations if generations is not None else (DEFAULT_GENERATIONS if scope else 1)
    chart = build_lifelines(con, person, partner, scope, want, locale, audience)
    if continue_sheets or not scope:
        return chart, layout_lifelines(chart, layout, theme, continue_sheets)
    want = chart.generations
    for g in range(want, 0, -1):
        if g < want:
            chart = build_lifelines(con, person, partner, scope, g, locale, audience)
        try:
            sheet = layout_lifelines(chart, layout, theme)
        except ChartDoesNotFit:
            continue
        if g < want:
            sheet.warnings.append(f"Showing {g} of the {want} generations so the type stays at "
                                  f"{PLATE_FORMATS[layout].min_pt} pt or larger; use --continue for the rest.")
        return chart, sheet
    raise ChartDoesNotFit(f"The lifelines do not fit the {layout} at {PLATE_FORMATS[layout].min_pt} pt or larger. "
                          "Use --continue or the poster layout.")
