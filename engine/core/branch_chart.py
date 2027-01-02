"""The printed tree of a lineage's branches: everyone born with the name, one dot each.

The direct line is the trunk in the middle, with its names in a column on the left. Side branches leave it where they
really do, and families without a proven link stand in a column on the right. Positions, colours and counts come from
`branch_layout` and `branches`, so the sheet shows the same numbers as the website and the book. Names stand beside the
dots where there is room, with more detail on larger paper, and "Who is who" sheets after the tree list every family.
"""
from __future__ import annotations

import heapq
import math
import sqlite3
from collections import Counter
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .book_themes import get_theme
from . import branch_names
from .branch_layout import FAMILY_COLORS, Drawing, groups, layout_families, layout_tree
from .branch_names import Free as _Free
from .branches import Branch, Inputs, LineageBranches, Person, derive, load_inputs, protected_years
from .chart_plate import PLATE_FORMATS, Fit, Plate, PlateFormat, clearance_check
from .chart_text import PT_MM, ellipsize, family_for, line_height_mm, width_mm
from .couple_chart import ChartDoesNotFit, chart_strings
from .couple_layout import Box, Line, Page, _fonts
from .couple_render import _mix, chart_html, write_chart
from .year_text import left_out_note

TEXT: Dict[str, Dict[str, str]] = {
    "en": {
        "title": "The {name} family tree", "span": "{n}, {a} to {b}", "line": "Direct line",
        "people_1": "{n} person", "people_2": "{n} people", "people_5": "{n} people", "probable": "{n}, probable link",
        "small": "{n} in smaller branches", "families": "Families without a proven link",
        "rest": "and {n} in smaller groups", "rest_alone": "{n} in smaller groups without a proven link",
        "more": "and {n} more",
        "caption": "Each dot is one person. The further from the root, the later the birth. Dashed: the link is only "
                   "probable.",
        "shared": "Living and protected people and their descendants are not included.",
        "protected": "Protected people appear without names or dates.",
        "living": "This sheet names living people. It is for the family only.",
        "who": "Who is who", "sheet": "{title}, {n} of {total}",
        "who_caption": "Each parent in bold, then their children from left to right as they stand on the tree.",
        "small_title": "Smaller branches", "rest_title": "Smaller groups without a proven link",
    },
    "cs": {
        "title": "{name}: strom rodu", "span": "{n}, {a} až {b}", "line": "Přímá linie",
        "people_1": "{n} člověk", "people_2": "{n} lidé", "people_5": "{n} lidí", "probable": "{n}, vazba pravděpodobná",
        "small": "{n} v menších větvích", "families": "Rodiny bez doložené vazby",
        "rest": "a {n} v menších skupinách", "rest_alone": "{n} v menších skupinách bez doložené vazby",
        "more": "a další: {n}",
        "caption": "Každá tečka je jeden člověk. Čím dál od kořene, tím později se narodil. Čárkovaně: vazba je jen "
                   "pravděpodobná.",
        "shared": "Žijící a chránění lidé ani jejich potomci tu nejsou zahrnuti.",
        "protected": "Chránění lidé jsou bez jmen a dat.",
        "living": "Tento list uvádí jména žijících lidí. Je jen pro rodinu.",
        "who": "Kdo je kdo", "sheet": "{title}, {n} z {total}",
        "who_caption": "Tučně rodič, za ním jeho děti zleva doprava, jak stojí na stromě.",
        "small_title": "Menší větve", "rest_title": "Menší skupiny bez doložené vazby",
    },
    "fr": {
        "title": "L\u2019arbre de la famille {name}", "span": "{n}, de {a} à {b}", "line": "Lignée directe",
        "people_1": "{n} personne", "people_2": "{n} personnes", "people_5": "{n} personnes",
        "probable": "{n}, lien probable",
        "small": "{n} dans de petites branches", "families": "Familles sans lien prouvé",
        "rest": "et {n} dans de petits groupes", "rest_alone": "{n} dans de petits groupes sans lien prouvé",
        "more": "et {n} de plus",
        "caption": "Chaque point est une personne. Plus on s\u2019éloigne de la racine, plus la naissance est récente. "
                   "En pointillé\u00a0: le lien est seulement probable.",
        "shared": "Les personnes vivantes ou protégées et leurs descendants ne sont pas compris.",
        "protected": "Les personnes protégées figurent sans nom ni date.",
        "living": "Cette feuille nomme des personnes vivantes. Elle est réservée à la famille.",
        "who": "Qui est qui", "sheet": "{title}, {n} sur {total}",
        "who_caption": "Chaque parent en gras, puis ses enfants de gauche à droite comme sur l\u2019arbre.",
        "small_title": "Petites branches", "rest_title": "Petits groupes sans lien prouvé",
    },
}


def strings(locale: str) -> Dict[str, str]:
    return TEXT.get((locale or "en").lower().split("-")[0], TEXT["en"])


def people(n: int, t: Mapping[str, str]) -> str:
    return t["people_1" if n == 1 else "people_2" if 1 < n < 5 else "people_5"].format(n=n)


@dataclass(frozen=True)
class _Format:
    left: float             # width of the column with the direct line
    right: float            # width of the column with the unlinked families
    gap: float
    head: float             # type sizes in points
    name: float
    note: float
    label: Tuple[float, ...]
    label_w: float
    cell: float             # grid of the search for free space, in mm
    detail: int = 1         # how much a name says, see branch_names.texts
    key: float = 0          # type size of the direct line and the people the family branches from


_FORMATS = {
    "poster": _Format(82, 100, 8, 17, 14, 11.5, (22, 19, 17, 15), 130, 2, 1, 10),
    "page": _Format(35, 42, 3, 9.5, 8, 7.2, (11, 10, 9, 8), 56, 1, 1, 7),
}
_PLATES = {name: PLATE_FORMATS[name] for name in _FORMATS}


def _paper(name: str, width: float, height: float, k: float, floor: float, margin: float, detail: int,
           key: float) -> None:
    """An A size of this chart: the poster scaled by `k`, with no type below `floor`."""
    def pt(size: float) -> float:
        return max(floor, round(size * k, 1))

    p, f = PLATE_FORMATS["poster"], _FORMATS["poster"]
    _PLATES[name] = replace(
        p, name=name, width=width, height=height, margin=margin, min_pt=floor, title_pt=pt(p.title_pt),
        title_min=pt(p.title_min), subtitle_pt=pt(p.subtitle_pt), caption_pt=pt(p.caption_pt), label_pt=pt(p.label_pt),
        family_pt=pt(p.family_pt), line_pt=p.line_pt * k, rule_pt=p.rule_pt * k, dot_r=p.dot_r * k)
    _FORMATS[name] = _Format(f.left * k, f.right * k, f.gap * k, pt(f.head), pt(f.name), pt(f.note),
                             tuple(pt(x) for x in f.label), f.label_w * k, f.cell * k, detail, key)


_paper("a3", 420, 297, .6, 8, 12, 1, 8)
_paper("a2", 594, 420, .9, 9, 14, 1, 10)
_paper("a1", 841, 594, 1.2, 10, 20, 2, 13)
_paper("a0", 1189, 841, 1.6, 11, 26, 3, 16)
LAYOUTS = tuple(_FORMATS)
# The list on its own: A4 portrait for a home printer, so without bleed.
_LIST_PLATE = replace(PLATE_FORMATS["page"], name="list", width=210, height=297, bleed=0)


@dataclass
class BranchSheet:
    layout: str
    pages: List[Page]
    trim_mm: Tuple[int, int]
    bleed_mm: int
    min_pt: float
    generations: int
    total: int
    drawn: List[str]                                    # everyone with a dot
    withheld: List[Person]                              # drawn without a name, or left out of a shared sheet
    left_out: List[Person]                              # withheld people and their descendants, shared sheets only
    names: List[str]
    chart: Any
    fonts: Dict[str, str]
    warnings: List[str] = field(default_factory=list)
    continued: List[Dict[str, Any]] = field(default_factory=list)
    named: List[str] = field(default_factory=list)      # everyone with a name beside their dot
    living_named: int = 0
    years_left_out: int = 0
    list_pages: List[Page] = field(default_factory=list)   # "Who is who", when it is kept apart


def _put(plate: Plate, drawing: Drawing, x: float, y: float, scale: float, colors: Mapping[str, str],
         paper: str) -> Dict[str, List[Tuple[float, float]]]:
    """Draw a tree with its box at (x, y); returns the dots of each group in sheet coordinates."""
    ox, oy = x - drawing.box[0] * scale, y - drawing.box[1] * scale
    for curve in drawing.curves:
        w = curve.width * scale
        plate.lines.append(Line([(ox + a * scale, oy + b * scale) for a, b in curve.sample(24)],
                                _mix(colors[curve.group], paper, .6), w / PT_MM,
                                dash=(w + 2 * scale, w * .4 + 3 * scale) if curve.dashed else None))
    found: Dict[str, List[Tuple[float, float]]] = {}
    for d in drawing.dots:
        at = (ox + d.x * scale, oy + d.y * scale)
        plate.dots.append((*at, (d.r + .5) * scale, "paper"))
        plate.dots.append((*at, d.r * scale, colors[d.group]))
        found.setdefault(d.group, []).append(at)
    return found


def _thin(dots: Sequence[Tuple[float, float]], most: int = 40) -> Sequence[Tuple[float, float]]:
    return dots[::max(1, math.ceil(len(dots) / most))]


def _distance(x: float, y: float, w: float, h: float, dots: Sequence[Tuple[float, float]]) -> float:
    hypot = math.hypot
    best = math.inf
    for a, b in dots:
        dx = x - a if a < x else (a - x - w if a - x - w > 0 else 0.0)
        if dx >= best:
            continue
        dy = y - b if b < y else (b - y - h if b - y - h > 0 else 0.0)
        if dy >= best:
            continue
        d = hypot(dx, dy)
        if d < best:
            best = d
    return best


def nearest_spot(free: _Free, w: float, h: float, own: Sequence[Tuple[float, float]],
                 others: Sequence[Tuple[float, float]]) -> Optional[Tuple[float, float]]:
    """Where a branch's name stands: the free place nearest to its own dots, not nearer to another branch if there is a
    choice. None when the sheet has no free place of this size."""
    c, ax, ay = free.cell, free.area.x, free.area.y
    di, dj = math.ceil(w / c), math.ceil(h / c)
    ni, nj = free.nx - di + 1, free.ny - dj + 1
    if ni <= 0 or nj <= 0:
        return None
    if not free.sums:
        free._sum()
    s = free.sums
    if s[free.ny][free.nx] == free.nx * free.ny:
        return None

    mx = sum(p[0] for p in own) / len(own)
    my = sum(p[1] for p in own) / len(own)
    xs, ys = zip(*own)
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    hypot = math.hypot
    half_w, half_h = w / 2, h / 2

    # 1D lower bounds per column and row: every free cell outside the current radius has lb > radius.
    a_vals = [ax + i * c for i in range(ni)]
    dx_box = [max(a - right, 0.0, left - a - w) for a in a_vals]
    dx_m = [a + half_w - mx for a in a_vals]
    hx = [dx_box[i] + .08 * abs(dx_m[i]) - 2e-6 for i in range(ni)]

    b_vals = [ay + j * c for j in range(nj)]
    dy_box = [max(b - bottom, 0.0, top - b - h) for b in b_vals]
    dy_m = [b + half_h - my for b in b_vals]
    hy = [dy_box[j] + .08 * abs(dy_m[j]) - 2e-6 for j in range(nj)]

    cols_by_h = sorted(range(ni), key=hx.__getitem__)
    rows_by_h = sorted(range(nj), key=hy.__getitem__)
    max_bound = max(hx[cols_by_h[-1]], hy[rows_by_h[-1]])

    heap: List[Tuple[float, bool, float, float]] = []
    heappush, heappop, heapreplace = heapq.heappush, heapq.heappop, heapq.heapreplace
    first: Optional[Tuple[float, float]] = None
    ci_done = 0
    rj_done = 0
    radius = max(hx[cols_by_h[0]], hy[rows_by_h[0]]) + 12.0 * c
    while True:
        prev_ci, prev_rj = ci_done, rj_done
        while ci_done < ni and hx[cols_by_h[ci_done]] <= radius:
            ci_done += 1
        while rj_done < nj and hy[rows_by_h[rj_done]] <= radius:
            rj_done += 1
        new_cols = cols_by_h[prev_ci:ci_done]
        all_cols = cols_by_h[:ci_done]
        new_rows = rows_by_h[prev_rj:rj_done]
        old_rows = rows_by_h[:prev_rj]
        for j in new_rows:
            s0, s1 = s[j], s[j + dj]
            b, dyb, dym = b_vals[j], dy_box[j], dy_m[j]
            for i in all_cols:
                if s1[i + di] - s0[i + di] - s1[i] + s0[i] == 0:
                    heappush(heap, (hypot(dx_box[i], dyb) + .08 * hypot(dx_m[i], dym) - 1e-6, False, a_vals[i], b))
        if new_cols and old_rows:
            for j in old_rows:
                s0, s1 = s[j], s[j + dj]
                b, dyb, dym = b_vals[j], dy_box[j], dy_m[j]
                for i in new_cols:
                    if s1[i + di] - s0[i + di] - s1[i] + s0[i] == 0:
                        heappush(heap, (hypot(dx_box[i], dyb) + .08 * hypot(dx_m[i], dym) - 1e-6, False, a_vals[i], b))
        all_added = ci_done == ni and rj_done == nj
        while heap and (all_added or heap[0][0] <= radius):
            _, measured, a, b = heap[0]
            if not measured:
                cost = _distance(a, b, w, h, own) + .08 * hypot(a + half_w - mx, b + half_h - my)
                heapreplace(heap, (cost, True, a, b))
                continue
            heappop(heap)
            first = first or (a, b)
            if not others or _distance(a, b, w, h, own) <= _distance(a, b, w, h, others):
                return a, b
        if all_added:
            return first
        next_h = math.inf
        if ci_done < ni:
            next_h = min(next_h, hx[cols_by_h[ci_done]])
        if rj_done < nj:
            next_h = min(next_h, hy[rows_by_h[rj_done]])
        radius = max(radius * 2.0, next_h + 4.0 * c)
        if radius >= max_bound:
            radius = max_bound + 1.0


def visible_runs(points: Sequence[Tuple[float, float]], boxes: Sequence[Box], area: Box,
                 clear: float) -> List[List[Tuple[float, float]]]:
    """The parts of a line inside the area that keep away from the texts in `boxes`."""
    if not points:
        return []
    ax0, ax1, ay0, ay1 = area.x, area.right, area.y, area.bottom
    px0 = min(p[0] for p in points)
    px1 = max(p[0] for p in points)
    py0 = min(p[1] for p in points)
    py1 = max(p[1] for p in points)
    cy = clear * .3
    padded = []
    for o in boxes:
        bx0, bx1 = o.x - clear, o.x + o.w + clear
        if bx1 <= px0 or bx0 >= px1:
            continue
        by0, by1 = o.y - cy, o.y + o.h + cy
        if by1 <= py0 or by0 >= py1:
            continue
        padded.append((bx0, bx1, by0, by1))
    runs: List[List[Tuple[float, float]]] = []
    run: List[Tuple[float, float]] = []
    for a, b in points:
        if ax0 <= a <= ax1 and ay0 <= b <= ay1:
            for bx0, bx1, by0, by1 in padded:
                if bx0 < a < bx1 and by0 < b < by1:
                    break
            else:
                run.append((a, b))
                continue
        if len(run) > 1:
            runs.append(run)
        run = []
    return runs + [run] if len(run) > 1 else runs


class _Sheet:
    """One attempt at the sheet, with branch names at one size."""

    def __init__(self, tree: LineageBranches, inputs: Inputs, title: str, subtitle: str, surname: str, notes: List[str],
                 withheld: Mapping[str, str], t: Mapping[str, str], layout: str, theme: Optional[str],
                 hidden: Sequence[str], label_pt: float, tree_share: float):
        self.tree, self.inputs, self.t, self.withheld, self.hidden = tree, inputs, t, withheld, set(hidden)
        self.fmt, self.f = _PLATES[layout], _FORMATS[layout]
        self.dots: List[branch_names.DotAt] = []            # everyone's place on the sheet
        self.drawings: List[Drawing] = []
        self.colors = {g.key: g.color for g in groups(tree)}
        self.arcs: List[Tuple[Tuple[float, float], float]] = []         # centre and radius of each ring
        self.named: List[str] = []
        self.missing_years: Set[str] = set()
        self.paper = get_theme(theme).css_vars.get("--paper", "#FBF9F5")
        self.plate = Plate(self.fmt, _fonts(theme))
        self.drawn: List[str] = []
        self.warnings: List[str] = []
        self.names: List[str] = []
        self.label_pt, self.share = label_pt, tree_share
        self.plate.inset = self.fmt.margin          # the rules end where the two columns do
        top = self.plate.header(title, subtitle)
        bottom = self.plate.footer(t["caption"], surname, notes)
        safe, f = self.plate.safe, self.f
        self.body = Box(safe.x, top, safe.w, bottom - top)
        families = layout_families(tree, [(150, 92)], dot=1.7, scale=.6)
        linked = len(tree.subtree(tree.line[0])) if tree.line else 0
        rest = len(tree.members) - linked - sum(len(x.dots) for x in families)
        if tree.line:
            left = Box(safe.x, top, f.left, bottom - top)
            end = safe.right - (f.right + f.gap if families else 0)
            self.line_column(left, 0 if families else rest)
            area = Box(left.right + f.gap, top, end - left.right - f.gap, bottom - top)
            self.tree_in(area)
            if families:
                self.families(Box(end + f.gap, top, f.right, bottom - top), families, rest, 1)
        else:
            self.families(Box(safe.x, top, safe.w, bottom - top), families, rest, min(3, len(families)))

    def put(self, drawing: Drawing, x: float, y: float, scale: float,
            colors: Mapping[str, str]) -> Dict[str, List[Tuple[float, float]]]:
        ox, oy = x - drawing.box[0] * scale, y - drawing.box[1] * scale
        self.drawings.append(drawing)
        self.drawn += [d.id for d in drawing.dots]
        self.dots += [(d.id, ox + d.x * scale, oy + d.y * scale, d.r * scale, d.group) for d in drawing.dots]
        return _put(self.plate, drawing, x, y, scale, colors, self.paper)

    def lines(self, text: str, font: str, size: float, width: float, most: int) -> List[str]:
        found = self.plate.wrap(text, font, size, width, max_lines=most)
        if found is not None:
            return found
        return [ellipsize(text, family_for(self.plate.fonts[font]), size, width)]

    def name_of(self, branch: Branch) -> str:
        return self.withheld[branch.root] if branch.auto_name and branch.root in self.withheld else branch.name

    def line_column(self, box: Box, rest: int) -> None:
        plate, f, t = self.plate, self.f, self.t
        small = next((g for g in groups(self.tree) if g.key == "small"), None)
        notes = []
        if small:
            notes.append((t["small"].format(n=people(small.people, t)), _mix(small.color, "#000000", .72)))
        if rest:
            notes.append((t["rest_alone"].format(n=people(rest, t)), "ink-soft"))
        foot = [(self.lines(text, "sans", f.note, box.w, 3), color) for text, color in notes]
        lh, nh = line_height_mm(f.name, 1.3), line_height_mm(f.note)
        room = box.h - sum(len(x) * nh + nh * .6 for x, _ in foot)
        rows: List[Tuple[List[str], str]] = []
        for pid in self.tree.line:
            p, year = self.inputs.people[pid], ""
            if pid in self.withheld:
                name = self.withheld[pid]
            else:
                given = " ".join(w for w in p.name.split() if w != p.surname)
                name = given or p.name
                self.names.append(p.name)
                if p.year is not None and pid not in self.hidden:
                    year = str(p.year)
            yw = plate.measure(" " + year, "sans", f.note) + 1 if year else 0
            rows.append((self.lines(name, "serif", f.name, box.w - yw, 2), year))
        y = box.y
        for text in self.lines(t["line"], "serif", f.head, box.w, 2):
            plate.add_text(text, box.x, y, "serif", f.head)
            y += line_height_mm(f.head)
        y += lh * .3
        # A line longer than the column keeps its beginning and says how many follow.
        last = box.y + room - lh * .5
        shown, at = 0, y
        while shown < len(rows) and at + lh * len(rows[shown][0]) <= last - (lh if shown < len(rows) - 1 else 0):
            at += lh * len(rows[shown][0])
            shown += 1
        for pid, (name_lines, year) in zip(self.tree.line, rows[:shown]):
            if pid not in self.withheld and branch_names.years(self.inputs.people[pid], self.hidden)[1] is not None:
                self.missing_years.add(pid)
            for n, text in enumerate(name_lines):
                item = plate.add_text(text, box.x, y, "serif", f.name)
                if year and n == len(name_lines) - 1:
                    drop = (line_height_mm(f.name) - line_height_mm(f.note)) * .7
                    plate.add_text(year, item.box.right + .9 * f.name * PT_MM * .4, y + drop, "sans", f.note, "ink-soft")
                y += lh
        if shown < len(rows):
            plate.add_text(t["more"].format(n=len(rows) - shown), box.x, y, "sans", f.note, "ink-soft")
            y += lh
            self.warnings.append(f"The direct line has {len(rows)} people. The column names the first {shown}; the "
                                 "tree shows them all.")
        for text_lines, color in foot:
            y += nh * .6
            for text in text_lines:
                plate.add_text(text, box.x, y, "sans", f.note, color)
                y += nh

    def tree_in(self, area: Box) -> None:
        plate, f, fmt, t = self.plate, self.f, self.fmt, self.t
        high = 1008 * area.h / area.w
        drawing = layout_tree(self.tree, 1008, max(480, min(1000, high * 1.02)), 3.1, 26)
        assert drawing is not None
        colors = self.colors
        bx, by, bw, bh = drawing.box
        scale = min(area.w / bw, area.h / bh) * self.share
        x, y = area.x + (area.w - bw * scale) / 2, area.bottom - bh * scale
        cx, cy = x + (drawing.center[0] - bx) * scale, y + (drawing.center[1] - by) * scale
        free = _Free(area, f.cell)
        margin = f.cell * .8
        for curve in drawing.curves:
            half = curve.width * scale / 2 + margin
            for a, b in curve.sample(40):
                a, b = x + (a - bx) * scale, y + (b - by) * scale
                free.take(a - half, b - half, a + half, b + half)
        found = self.put(drawing, x, y, scale, colors)
        for d in drawing.dots:
            a, b, r = x + (d.x - bx) * scale, y + (d.y - by) * scale, d.r * scale + margin
            free.take(a - r, b - r, a + r, b + r)

        # Branch names: the free place nearest to the branch, never nearer to another one.
        boxes: List[Box] = []
        size, sub = self.label_pt, max(fmt.min_pt, min(f.note, self.label_pt * .75))
        for g in groups(self.tree):
            if g.key in ("line", "small"):
                continue
            branch = g.branches[0]
            name = self.lines(self.name_of(branch), "serif", size, f.label_w, 3)
            count = people(g.people, t)
            count = t["probable"].format(n=count) if branch.probable else count
            h = len(name) * line_height_mm(size) + line_height_mm(sub)
            w = max([plate.measure(n, "serif", size) for n in name] + [plate.measure(count, "sans", sub)])
            own = _thin(found[g.key])
            others = [p for key, dots in found.items() if key not in (g.key, "line") for p in _thin(dots)]
            spot = nearest_spot(free, w, h, own, others)
            if spot is None:
                raise Fit()
            a, b = spot
            free.take(a - margin, b - margin, a + w + margin, b + h + margin)
            boxes.append(Box(a, b, w, h))
            for text in name:
                plate.add_text(text, a + w / 2, b, "serif", size, _mix(g.color, "#000000", .72), anchor="middle")
                b += line_height_mm(size)
            plate.add_text(count, a + w / 2, b, "sans", sub, "ink-soft", anchor="middle")
            if branch.root not in self.withheld:
                self.names.append(self.inputs.people[branch.root].name)

        # Years: beside the trunk where there is room.
        lh = line_height_mm(fmt.min_pt, 1.0)
        for ring in drawing.rings:
            if not ring.label:
                continue
            w, b = plate.measure(str(ring.year), "sans", fmt.min_pt), cy - ring.r * scale - lh - .2
            for a in (cx + 1.6 * margin + 3.5 * scale, cx - 1.6 * margin - 3.5 * scale - w):
                spot = Box(a, b, w, line_height_mm(fmt.min_pt))
                if any(spot.x < p + r and p - r < spot.right and spot.y < q + r and q - r < spot.bottom
                       for p, q, r, _ in plate.dots) or any(
                        spot.x < o.right and o.x < spot.right and spot.y < o.bottom and o.y < spot.bottom for o in boxes):
                    continue
                plate.add_text(str(ring.year), a, b, "sans", fmt.min_pt, "ink-faint")
                boxes.append(spot)
                break
        self.arcs = [((cx, cy), ring.r * scale) for ring in drawing.rings]
        self.area = area

    def finish(self, names: bool, thorough: bool = False) -> None:
        """Name the dots where there is room, then draw the rings, which stop where a text stands. `thorough` tries the
        names that found no place again, and keeps their hairlines off other people's branches unless that costs a
        name."""
        plate, fmt, f = self.plate, self.fmt, self.f
        if names and self.dots:
            lh = line_height_mm(fmt.min_pt, 1.0)
            free, margin = _Free(self.body, lh / 8), lh * .08
            for line in plate.lines:
                free.take_line(line.points, line.width_pt * PT_MM / 2 + margin)
            for x, y, r, _ in plate.dots:
                free.take(x - r - margin, y - r - margin, x + r + margin, y + r + margin)
            for t in plate.texts:
                free.take(t.x - margin, t.y, t.box.right + margin, t.box.bottom)
            sans = family_for(plate.fonts["sans"])
            people = self.inputs.people
            def place(**how: Any) -> List[branch_names.Name]:
                return branch_names.place(
                    branch_names.asks(self.tree, people, self.dots, self.hidden, self.withheld, f.detail),
                    free, self.dots,
                    lambda text, size, bold: width_mm(text, sans, size, "bold" if bold else "regular"),
                    lambda size: line_height_mm(size, 1.0), fmt.min_pt, f.key, **how)

            placed = place(retry=thorough)
            if thorough:
                tidy = place(retry=True, branches=[line.points for line in plate.lines])
                placed = tidy if len(tidy) >= len(placed) else placed
            for name in placed:
                color = _mix(self.colors[name.ask.group], "#000000", .6)
                for text, x, y, bold in name.lines:
                    plate.add_text(text, x, y, "sans", name.size, color,
                                   "bold" if bold else "regular").h = line_height_mm(name.size, 1.0)
                if name.leader:
                    plate.rules.append(Line([(name.ask.x, name.ask.y), name.leader], color, .5))
                # Every dot label gives the birth if known. Only the longer forms include a death.
                pid = name.ask.id
                if branch_names.years(people[pid], self.hidden)[1] is not None:
                    if tuple(line[0] for line in name.lines) == name.ask.texts[-1]:
                        self.missing_years.add(pid)
                    else:
                        self.missing_years.discard(pid)
                self.named.append(pid)
                self.names.append(people[pid].name)
        clear = line_height_mm(fmt.min_pt) * .25
        boxes = [t.box for t in plate.texts]
        arcs: List[Line] = []
        for (cx, cy), radius in self.arcs:
            near = [o for o in boxes if math.hypot(max(o.x - cx, 0, cx - o.right), max(o.y - cy, 0, cy - o.bottom))
                    - clear <= radius <= max(math.hypot(x - cx, y - cy) for x in (o.x, o.right)
                                             for y in (o.y, o.bottom)) + clear]
            points = []
            for n in range(721):
                angle = math.radians(-90 - 112 + 224 * n / 720)
                points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
            arcs += [Line(run, "line", fmt.rule_pt * .8) for run in visible_runs(points, near, self.area, clear)]
        plate.rules[:0] = arcs

    def families(self, box: Box, drawings: Sequence[Drawing], rest: int, columns: int) -> None:
        plate, f, t = self.plate, self.f, self.t
        y = box.y
        for text in self.lines(t["families"], "serif", f.head, box.w, 2):
            plate.add_text(text, box.x + box.w / 2, y, "serif", f.head, anchor="middle")
            y += line_height_mm(f.head)
        nh = line_height_mm(f.note)
        closing = self.lines(t["rest"].format(n=people(rest, t)), "sans", f.note, box.w, 2) if rest else []
        bottom = box.bottom - len(closing) * nh - (nh * .8 if closing else 0)
        by_slug = {b.slug: b for b in self.tree.branches}
        width = (box.w - f.gap * (columns - 1)) / columns
        rows = math.ceil(len(drawings) / columns)
        size = f.name if columns == 1 else self.label_pt
        items = []
        for drawing, color in zip(drawings, FAMILY_COLORS):
            branch = by_slug[drawing.dots[0].group]
            items.append((drawing, color, branch, self.lines(self.name_of(branch), "serif", size, width, 3)))
        gap = nh * .9
        for r in range(rows):
            row = items[r * columns:(r + 1) * columns]
            # Every row gets the same share of what is left, so many families shrink together.
            share = (bottom - y) / (rows - r)
            text_h = max(len(i[3]) for i in row) * line_height_mm(size) + nh + gap
            tree_h = share - text_h
            if tree_h < 4 * nh:
                raise Fit()
            scale = min([tree_h / i[0].box[3] for i in row] + [width / i[0].box[2] for i in row])
            base = y + max(i[0].box[3] for i in row) * scale
            for n, (drawing, color, branch, name) in enumerate(row):
                mid = box.x + n * (width + f.gap) + width / 2
                self.colors[branch.slug] = color
                self.put(drawing, mid - drawing.box[2] * scale / 2, base - drawing.box[3] * scale, scale,
                         {branch.slug: color})
                at = base + nh * .2
                for text in name:
                    plate.add_text(text, mid, at, "serif", size, _mix(color, "#000000", .72), anchor="middle")
                    at += line_height_mm(size)
                plate.add_text(people(branch.people, t), mid, at, "sans", f.note, "ink-soft", anchor="middle")
                if branch.root not in self.withheld:
                    self.names.append(self.inputs.people[branch.root].name)
            y = base + text_h
        for text in closing:
            plate.add_text(text, box.x + box.w / 2, y, "sans", f.note, "ink-soft", anchor="middle")
            y += nh


Run = Tuple[str, bool]          # text, bold


class _List:
    """The "Who is who" sheets: every family of the tree in columns, as many sheets as it takes."""

    def __init__(self, made: _Sheet, title: str, surname: str, notes: List[str], fmt: Optional[PlateFormat] = None):
        self.made, self.title, self.surname, self.notes = made, title, surname, notes
        self.fmt = fmt or made.fmt
        self.count = 1

    def pages(self) -> List[Page]:
        """The largest type that keeps the list on one sheet, else the smallest."""
        floor = self.fmt.min_pt
        for size in (floor * 1.4, floor * 1.2, floor):
            plates = self.sheets(size)
            if len(plates) == 1:
                break
        if len(plates) > 1:
            self.count = len(plates)        # now the subtitles can say how many there are
            plates = self.sheets(floor)
        return [p.page() for p in plates]

    def plate(self, n: int) -> Tuple[Plate, Box]:
        t, fmt = self.made.t, self.fmt
        plate = Plate(fmt, self.made.plate.fonts)
        plate.inset = fmt.margin
        subtitle = t["sheet"].format(title=self.title, n=n, total=self.count) if self.count > 1 else self.title
        top = plate.header(t["who"], subtitle)
        bottom = plate.footer(t["who_caption"], self.surname, self.notes)
        return plate, Box(plate.safe.x, top, plate.safe.w, bottom - top)

    def sheets(self, size: float) -> List[Plate]:
        lh = line_height_mm(size, 1.25)
        plate, body = self.plate(1)
        gap = 1.4 * lh
        columns = max(1, round((body.w + gap) / (17.6 * size * PT_MM + gap)))
        width = (body.w - gap * (columns - 1)) / columns
        blocks = self.blocks(size, width)
        plates = []
        while blocks:
            if plates:
                plate, body = self.plate(len(plates) + 1)
            found, left = self.flow(blocks, body.h, lh, columns)
            if not left:
                # The last sheet fills its columns evenly.
                low = body.h / columns
                while low < body.h:
                    even, over = self.flow(blocks, low, lh, columns)
                    if not over:
                        found = even
                        break
                    low += lh
            for n, column in enumerate(found):
                y = body.y
                for before, runs, color, indent, font in column:
                    y += before
                    x = body.x + n * (width + gap) + indent
                    pt = size * 1.15 if font == "serif" else size
                    for text, bold in runs:
                        style = "bold" if bold else "regular"
                        if text.strip():
                            plate.add_text(text.strip(), x + (len(text) - len(text.lstrip())) * plate.measure(" ", font, pt, style),
                                           y, font, pt, color, style)
                        x += plate.measure(text, font, pt, style)
                    y += line_height_mm(pt, 1.25)
            plates.append(plate)
            blocks = left
        return plates

    @staticmethod
    def flow(blocks: List[Any], height: float, lh: float, columns: int) -> Tuple[List[Any], List[Any]]:
        """Fill the columns; returns them and the lines left over. A line that must stay with the next one moves with it."""
        out: List[List[Any]] = [[]]
        y, n = 0.0, 0
        while n < len(blocks):
            group = [blocks[n]]
            while group[-1][5] and n + len(group) < len(blocks):
                group.append(blocks[n + len(group)])
            high = sum(before + lh * (1.15 if font == "serif" else 1) for before, _, _, _, font, _ in group)
            first = 0.0 if out[-1] else group[0][0]
            if out[-1] and y + high > height + 1e-6:
                if len(out) == columns:
                    return out, blocks[n:]
                out.append([])
                y, first = 0.0, group[0][0]
            for i, (before, runs, color, indent, font, _) in enumerate(group):
                out[-1].append((0.0 if i == 0 and first else before, runs, color, indent, font))
            y += high - first
            n += len(group)
        return out, []

    def blocks(self, size: float, width: float) -> List[Any]:
        """The list as lines: (space before, runs, colour, indent, font, keep with the next line)."""
        made, t = self.made, self.made.t
        lh, indent = line_height_mm(size, 1.25), size * PT_MM * .9
        out: List[Any] = []
        titles = {b.slug: made.name_of(b) for b in made.tree.branches}
        titles.update(line=t["line"], small=t["small_title"], rest=t["rest_title"])
        for section in branch_names.who_is_who(made.tree, made.drawings, made.colors, frozenset(made.withheld)):
            color = _mix(section.color, "#000000", .72) if section.color.startswith("#") else section.color
            for n, text in enumerate(made.lines(titles[section.key], "serif", size * 1.15, width, 3)):
                out.append((0.0 if n else lh * 1.1, [(text, False)], color, 0.0, "serif", True))
            listed = {h.parent for h in section.households}
            for house in section.households:
                parent = self.wrap(self.person(house.parent, True), size, width, indent)
                for n, runs in enumerate(parent):
                    out.append((0.0 if n else lh * .3, runs, "ink", indent if n else 0.0, "sans", True))
                kids: List[Run] = []
                unnamed = Counter(made.withheld[c] for c in house.children if c in made.withheld)
                shown = [c for c in house.children if c not in made.withheld]
                tokens = [self.person(c, c in listed or c in made.tree.line, False) for c in shown]
                tokens += [[(label + (f" ({k})" if k > 1 else ""), False)] for label, k in unnamed.items()]
                for n, token in enumerate(tokens):
                    kids += token[:-1] + [(token[-1][0] + ("," if n < len(tokens) - 1 else ""), token[-1][1])]
                for n, runs in enumerate(self.wrap(kids, size, width - indent, 0.0)):
                    out.append((0.0, runs, "ink-soft", indent, "sans", False))
            singles: List[Run] = []
            for n, pid in enumerate(section.singles):
                token = self.person(pid, False)
                singles += token[:-1] + [(token[-1][0] + ("," if n < len(section.singles) - 1 else ""), False)]
            for n, runs in enumerate(self.wrap(singles, size, width, 0.0) if singles else []):
                out.append((0.0 if n else lh * .3, runs, "ink-soft", 0.0, "sans", False))
        return out

    def person(self, pid: str, bold: bool, place: bool = True) -> List[Run]:
        made = self.made
        if pid in made.withheld:
            return [(made.withheld[pid], bold)]
        p = made.inputs.people[pid]
        made.names.append(p.name)
        rest = (branch_names.full_line if place else branch_names.life)(p, made.hidden)
        name = branch_names.given_names(p)
        if not bold:
            return [(f"{name} {rest}".strip(), False)]
        return [(name, True)] + ([(rest, False)] if rest else [])

    def wrap(self, runs: Sequence[Run], size: float, width: float, hang: float) -> List[List[Run]]:
        """Break runs into lines; every line after the first is narrower by `hang`. Runs stay apart, so that a small
        error in the measured width does not add up along the line."""
        plate = self.made.plate
        lines: List[List[Run]] = [[]]
        x = 0.0
        for text, bold in runs:
            style = "bold" if bold else "regular"
            for n, word in enumerate(text.split()):
                room = width - (hang if len(lines) > 1 else 0.0)
                w = plate.measure(word, "sans", size, style)
                space = plate.measure(" ", "sans", size, style) if lines[-1] else 0.0
                if lines[-1] and x + space + w > room:
                    lines.append([])
                    x, space = 0.0, 0.0
                if w > width - hang:
                    word = ellipsize(word, family_for(plate.fonts["sans"]), size, width - hang)
                    w = plate.measure(word, "sans", size, style)
                piece = (" " if space else "") + word
                if lines[-1] and n:
                    lines[-1][-1] = (lines[-1][-1][0] + piece, bold)
                else:
                    lines[-1].append((piece, bold))
                x += space + w
        return lines


def _depth(tree: LineageBranches) -> int:
    level: Dict[str, int] = {}
    for pid in tree.members:                # parents may come later, so walk up from each person
        trail, cur = [], pid
        while cur and cur not in level:
            trail.append(cur)
            cur = tree.members[cur].parent or ""
        n = level.get(cur, 0)
        for at in reversed(trail):
            n += 1
            level[at] = n
    return max(level.values(), default=0)


def _private(inputs: Inputs, name_living: bool = False) -> Set[str]:
    return {pid for pid, p in inputs.people.items() if p.restricted or (p.living and not name_living)}


def _audience_tree(inputs: Inputs, lineage: str, audience: str, name_living: bool = False) -> Tuple[LineageBranches, LineageBranches]:
    """The lineage as this audience may see it, and the lineage with everyone."""
    private = _private(inputs, name_living)
    hidden = protected_years(inputs) | private
    everyone = derive(inputs, hide_year=hidden)[lineage]
    return derive(inputs, exclude=private, hide_year=hidden)[lineage] if audience == "shared" else everyone, everyone


def layout_branch_tree(inputs: Inputs, lineage: str, layout: str, theme: Optional[str] = None,
                       locale: Optional[str] = None, audience: str = "private", name_living: bool = False,
                       names: bool = True, separate_list: bool = False) -> Optional[BranchSheet]:
    """The sheets of one lineage, or None when it has neither a direct line nor a family large enough to draw.
    `separate_list` puts the list on A4 pages of its own, in `list_pages`, instead of on sheets after the tree.
    `names=False` leaves out the names beside the dots and the list, for a caller that only asks whether it fits."""
    from .book_model import strings_for

    book, t = strings_for(locale or "en"), strings(locale or "en")
    config = next(x for x in inputs.lineages if x.get("slug") == lineage)
    private = _private(inputs, name_living)
    hidden = sorted(protected_years(inputs) | private)
    tree, everyone = _audience_tree(inputs, lineage, audience, name_living)
    withheld = [inputs.people[pid] for pid in everyone.members if pid in private]
    left_out = [inputs.people[pid] for pid in everyone.members if pid not in tree.members]
    if not tree.line and not layout_families(tree):
        return None
    living_named = sum(inputs.people[pid].living for pid in tree.members if pid not in private) if name_living else 0
    if audience == "shared":
        labels: Dict[str, str] = {}
        notes = [t["shared"]]      # always, so that it does not tell whether anyone is
    else:
        labels = {p.id: book["restricted_person" if p.restricted else "living_person"] for p in withheld}
        notes = [t["protected"] if name_living else chart_strings(locale or "en")["privacy"]] if withheld else []
        if living_named:
            notes.append(t["living"])
    name = str(config.get("name") or lineage)
    years = [m.year for m in tree.members.values() if not m.estimated]
    count = people(tree.total, t)
    subtitle = t["span"].format(n=count, a=min(years), b=max(years)) if years else count
    spelled = Counter(inputs.people[pid].surname for pid in tree.members if inputs.people[pid].sex == "M")
    surname = min(spelled, key=lambda s: (-spelled[s], s)).upper() if spelled else ""
    title = t["title"].format(name=name)
    for share in (1, .92, .84, .76):
        for label_pt in _FORMATS[layout].label:
            try:
                made = _Sheet(tree, inputs, title, subtitle, surname, notes, labels, t, layout, theme, hidden, label_pt,
                              share)
                made.finish(names, thorough=separate_list)
            except Fit:
                continue
            if names and made.missing_years:
                # Count again with the extra line. Keep the original drawing if the footer would displace it.
                note = left_out_note(len(made.missing_years), locale)
                try:
                    revised = _Sheet(tree, inputs, title, subtitle, surname, [*notes, note], labels, t, layout, theme,
                                     hidden, label_pt, share)
                    revised.finish(names, thorough=separate_list)
                    footer = next((line for line in revised.plate.texts if line.text == note), None)
                    if footer is None:
                        raise Fit()
                except Fit:
                    made.warnings.append("The footer has no room to explain the signs and missing years.")
                else:
                    made = revised
                    if made.missing_years:
                        footer.text = left_out_note(len(made.missing_years), locale)
                        footer.w = made.plate.measure(footer.text, footer.font, footer.size_pt)
                    else:
                        made.plate.texts.remove(footer)
            pages = [made.plate.page()]
            listed = _List(made, title, surname, notes, _LIST_PLATE if separate_list else None).pages() if names else []
            if not separate_list:
                pages, listed = pages + listed, []
            elif names and not listed:      # everyone is withheld: a page that says so, not a missing file
                listed = [_List(made, title, surname, notes, _LIST_PLATE).plate(1)[0].page()]
            if living_named:
                made.warnings.append(f"The sheets name {living_named} living "
                                     f"{'person' if living_named == 1 else 'people'}. Share them with the family only.")
            fmt = made.fmt
            return BranchSheet(layout, pages, (int(fmt.width), int(fmt.height)), fmt.bleed,
                               min(x.size_pt for page in pages for x in page.texts), _depth(tree), tree.total,
                               made.drawn, withheld, left_out, made.names,
                               SimpleNamespace(title=title, project_name=name, locale=(locale or "en")),
                               made.plate.fonts, made.warnings, named=made.named, living_named=living_named,
                               years_left_out=len(made.missing_years), list_pages=listed)
    raise ChartDoesNotFit(f"The branches of {name} do not fit the {layout} at a legible size.")


def drawable_lineages(con: sqlite3.Connection, audience: str = "private", layout: str = "poster",
                      inputs: Optional[Inputs] = None) -> List[Dict[str, Any]]:
    """Every configured lineage with the counts its branch-tree chart shows this audience.

    `reason` is None when the chart can be drawn, else the code `render_chart` would report. It lays each sheet out,
    so it takes about as long as drawing them."""
    if audience not in ("private", "shared"):
        raise ValueError(f"Unsupported audience: {audience!r}")
    if layout not in _FORMATS:
        raise ValueError(f"The branch-tree chart has no {layout!r} layout.")
    inputs = inputs or load_inputs(con)
    out = []
    for config in inputs.lineages:
        slug = config.get("slug")
        if not slug:
            continue
        tree, _ = _audience_tree(inputs, slug, audience)
        reason = None
        try:
            if layout_branch_tree(inputs, slug, layout, audience=audience, names=False) is None:
                reason = "nothing_to_draw"
        except ChartDoesNotFit:
            reason = "does_not_fit"
        out.append({"slug": slug, "name": str(config.get("name") or slug), "people": tree.total,
                    "side_branches": sum(b.kind == "side" for b in tree.branches),
                    "unlinked_families": sum(b.kind == "unlinked" for b in tree.branches), "reason": reason})
    return out


def render_branch_tree(con: sqlite3.Connection, out_path: str, lineage: str, layout: str, audience: str,
                       theme: Optional[str], locale: Optional[str], report: Dict[str, Any],
                       inputs: Optional[Inputs] = None, name_living: bool = False,
                       list_path: Optional[str] = None) -> Dict[str, Any]:
    """Lay out and write the sheet; fills in and returns the chart report. A lineage it
    cannot draw is reported with a sentence in `unsupported` and a stable code in `reason`.
    With `list_path` the chart is the tree alone, and "Who is who" is written there as A4 pages."""
    from .charts import _privacy

    inputs = inputs or load_inputs(con)
    known = [str(x["slug"]) for x in inputs.lineages if x.get("slug")]
    if lineage not in known:
        report["reason"] = "unknown_lineage"
        report["unsupported"] = (f"There is no lineage {lineage!r}. The branch-tree chart takes a lineage from "
                                 f"project.json: {', '.join(known) or 'none is configured'}.")
        return report
    if locale is None:
        row = con.execute("SELECT json_extract(value, '$.locale') FROM _meta WHERE key='project_json'").fetchone()
        locale = (row and row[0]) or "en"
    try:
        sheet = layout_branch_tree(inputs, lineage, layout, theme, locale, audience, name_living,
                                   separate_list=list_path is not None)
    except ChartDoesNotFit as exc:
        report.update(reason="does_not_fit", unsupported=str(exc))
        return report
    if sheet is None:
        report["reason"] = "nothing_to_draw"
        report["unsupported"] = (f"The lineage {lineage!r} has nothing to draw: no direct line and no family of the "
                                 "name that is large enough.")
        return report
    check = None
    if audience == "shared":
        # A branch or lineage name is written by hand and may mention anyone, so everyone withheld is looked for.
        kept_out = {p.id: p for p in sheet.left_out}
        kept_out.update((pid, inputs.people[pid]) for pid in _private(inputs))
        check = clearance_check([{"id": pid, "full_name": p.name} for pid, p in kept_out.items()], sheet.names, locale)
    listed = None
    if list_path is not None:
        listed = replace(sheet, pages=sheet.list_pages, trim_mm=(int(_LIST_PLATE.width), int(_LIST_PLATE.height)),
                         bleed_mm=_LIST_PLATE.bleed)
        if check is not None:
            check(chart_html(listed, theme))        # before the tree is written, so that a problem stops both
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    if listed is not None and list_path is not None:
        written = write_chart(listed, list_path, theme=theme)
        report["list"] = {"path": written["pdf"] or written["html"], "trim_mm": list(listed.trim_mm),
                          "pages": len(listed.pages)}
    withheld = {p.id for p in sheet.withheld}
    report.update({
        "path": paths["pdf"] or paths["html"], "html_path": paths["html"], "pdf_path": paths["pdf"],
        "generations": sheet.generations, "requested_generations": sheet.generations,
        "total": sheet.total, "audience": audience, "clearance": [] if audience == "shared" else None,
        "people_shown": len(set(sheet.drawn) - withheld), "named_on_tree": len(sheet.named),
        "years_left_out": sheet.years_left_out,
        "living_named": sheet.living_named, "continued": sheet.continued, "withheld": len(withheld),
        "privacy": _privacy(con, [{"id": pid} for pid in sorted(withheld)]), "warnings": sheet.warnings,
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages), "pdf": paths["pdf"]},
        "cycles": [list(p.ids) for p in derive(inputs)[lineage].problems if p.code == "cycle"],
    })
    return report
