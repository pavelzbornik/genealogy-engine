"""The printed tree of a lineage's branches: everyone born with the name, one dot each.

The direct line is the trunk in the middle, with its names in a column on the left. Side branches leave it where they
really do, and families without a proven link stand in a column on the right. Positions, colours and counts come from
`branch_layout` and `branches`, so the sheet shows the same numbers as the website and the book.
"""
from __future__ import annotations

import math
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .book_themes import get_theme
from .branch_layout import FAMILY_COLORS, Drawing, groups, layout_families, layout_tree
from .branches import Branch, Inputs, LineageBranches, Person, derive, load_inputs, protected_years
from .chart_plate import PLATE_FORMATS, Fit, Plate, clearance_check
from .chart_text import PT_MM, ellipsize, family_for, line_height_mm
from .couple_chart import ChartDoesNotFit, chart_strings
from .couple_layout import Box, Line, Page, _fonts
from .couple_render import _mix, write_chart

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


_FORMATS = {
    "poster": _Format(82, 100, 8, 17, 14, 11.5, (22, 19, 17, 15), 130, 2),
    "page": _Format(35, 42, 3, 9.5, 8, 7.2, (11, 10, 9, 8), 56, 1),
}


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


class _Free:
    """Which cells of the tree's area are taken, with sums that answer for any rectangle at once."""

    def __init__(self, area: Box, cell: float):
        self.area, self.cell = area, cell
        self.nx, self.ny = int(area.w / cell), int(area.h / cell)
        self.taken = [bytearray(self.nx) for _ in range(self.ny)]
        self.sums: List[List[int]] = []

    def take(self, x0: float, y0: float, x1: float, y1: float) -> None:
        i0, i1 = int((x0 - self.area.x) // self.cell), int((x1 - self.area.x) // self.cell)
        j0, j1 = int((y0 - self.area.y) // self.cell), int((y1 - self.area.y) // self.cell)
        for j in range(max(0, j0), min(self.ny - 1, j1) + 1):
            for i in range(max(0, i0), min(self.nx - 1, i1) + 1):
                self.taken[j][i] = 1
        self.sums = []

    def is_free(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        i0, i1 = int((x0 - self.area.x) // self.cell), int((x1 - self.area.x) // self.cell)
        j0, j1 = int((y0 - self.area.y) // self.cell), int((y1 - self.area.y) // self.cell)
        return (0 <= i0 and i1 < self.nx and 0 <= j0 and j1 < self.ny
                and not any(any(self.taken[j][i0:i1 + 1]) for j in range(j0, j1 + 1)))

    def _sum(self) -> None:
        self.sums = [[0] * (self.nx + 1)]
        for row in self.taken:
            run, above, out = 0, self.sums[-1], [0]
            for i, v in enumerate(row):
                run += v
                out.append(above[i + 1] + run)
            self.sums.append(out)

    def spots(self, w: float, h: float) -> List[Tuple[float, float]]:
        """The top left corners of every free rectangle of this size."""
        if not self.sums:
            self._sum()
        di, dj, s = math.ceil(w / self.cell), math.ceil(h / self.cell), self.sums
        return [(self.area.x + i * self.cell, self.area.y + j * self.cell)
                for j in range(self.ny - dj + 1) for i in range(self.nx - di + 1)
                if s[j + dj][i + di] - s[j][i + di] - s[j + dj][i] + s[j][i] == 0]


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
    return min(math.hypot(max(x - a, 0, a - x - w), max(y - b, 0, b - y - h)) for a, b in dots)


class _Sheet:
    """One attempt at the sheet, with branch names at one size."""

    def __init__(self, tree: LineageBranches, inputs: Inputs, title: str, subtitle: str, surname: str, notes: List[str],
                 withheld: Mapping[str, str], t: Mapping[str, str], layout: str, theme: Optional[str],
                 hidden: Sequence[str], label_pt: float, tree_share: float):
        self.tree, self.inputs, self.t, self.withheld, self.hidden = tree, inputs, t, withheld, set(hidden)
        self.fmt, self.f = PLATE_FORMATS[layout], _FORMATS[layout]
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
        for name_lines, year in rows[:shown]:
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
        colors = {g.key: g.color for g in groups(self.tree)}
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
        found = _put(plate, drawing, x, y, scale, colors, self.paper)
        self.drawn += [d.id for d in drawing.dots]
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
            mx, my = (sum(p[k] for p in own) / len(own) for k in (0, 1))
            spots = sorted((_distance(a, b, w, h, own) + .08 * math.hypot(a + w / 2 - mx, b + h / 2 - my), a, b)
                           for a, b in free.spots(w, h))
            if not spots:
                raise Fit()
            _, a, b = next((s for s in spots if not others or _distance(s[1], s[2], w, h, own)
                            <= _distance(s[1], s[2], w, h, others)), spots[0])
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
        # Rings go under everything and stop where a text stands.
        arcs: List[Line] = []
        for ring in drawing.rings:
            run: List[Tuple[float, float]] = []
            for n in range(181):
                angle = math.radians(-90 - 112 + 224 * n / 180)
                a, b = cx + ring.r * scale * math.cos(angle), cy + ring.r * scale * math.sin(angle)
                clear = not any(o.x - margin < a < o.right + margin and o.y - margin * .3 < b < o.bottom + margin * .3
                                for o in boxes)
                if clear and area.x <= a <= area.right and area.y <= b <= area.bottom:
                    run.append((a, b))
                    if n < 180:
                        continue
                if len(run) > 1:
                    arcs.append(Line(run, "line", fmt.rule_pt * .8))
                run = []
        plate.rules += arcs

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
                _put(plate, drawing, mid - drawing.box[2] * scale / 2, base - drawing.box[3] * scale, scale,
                     {branch.slug: color}, self.paper)
                self.drawn += [d.id for d in drawing.dots]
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


def _private(inputs: Inputs) -> Set[str]:
    return {pid for pid, p in inputs.people.items() if p.living or p.restricted}


def _audience_tree(inputs: Inputs, lineage: str, audience: str) -> Tuple[LineageBranches, LineageBranches]:
    """The lineage as this audience may see it, and the lineage with everyone."""
    private = _private(inputs)
    hidden = protected_years(inputs) | private
    everyone = derive(inputs, hide_year=hidden)[lineage]
    return derive(inputs, exclude=private, hide_year=hidden)[lineage] if audience == "shared" else everyone, everyone


def layout_branch_tree(inputs: Inputs, lineage: str, layout: str, theme: Optional[str] = None,
                       locale: Optional[str] = None, audience: str = "private") -> Optional[BranchSheet]:
    """The sheet of one lineage, or None when it has neither a direct line nor a family large enough to draw."""
    from .book_model import strings_for

    book, t = strings_for(locale or "en"), strings(locale or "en")
    config = next(x for x in inputs.lineages if x.get("slug") == lineage)
    private = _private(inputs)
    hidden = sorted(protected_years(inputs) | private)
    tree, everyone = _audience_tree(inputs, lineage, audience)
    withheld = [inputs.people[pid] for pid in everyone.members if pid in private]
    left_out = [inputs.people[pid] for pid in everyone.members if pid not in tree.members]
    if not tree.line and not layout_families(tree):
        return None
    if audience == "shared":
        labels: Dict[str, str] = {}
        notes = [t["shared"]] if left_out else []
    else:
        labels = {p.id: book["restricted_person" if p.restricted else "living_person"] for p in withheld}
        notes = [chart_strings(locale or "en")["privacy"]] if withheld else []
    name = str(config.get("name") or lineage)
    years = [m.year for m in tree.members.values() if not m.estimated]
    count = people(tree.total, t)
    subtitle = t["span"].format(n=count, a=min(years), b=max(years)) if years else count
    names = Counter(inputs.people[pid].surname for pid in tree.members if inputs.people[pid].sex == "M")
    surname = min(names, key=lambda s: (-names[s], s)).upper() if names else ""
    for share in (1, .92, .84, .76):
        for label_pt in _FORMATS[layout].label:
            try:
                made = _Sheet(tree, inputs, t["title"].format(name=name), subtitle, surname, notes, labels, t, layout,
                              theme, hidden, label_pt, share)
            except Fit:
                continue
            page = made.plate.page()
            fmt = made.fmt
            return BranchSheet(layout, [page], (int(fmt.width), int(fmt.height)), fmt.bleed,
                               min(x.size_pt for x in page.texts), _depth(tree), tree.total, made.drawn, withheld,
                               left_out, made.names,
                               SimpleNamespace(title=t["title"].format(name=name), project_name=name,
                                               locale=(locale or "en")), made.plate.fonts, made.warnings)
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
            if layout_branch_tree(inputs, slug, layout, audience=audience) is None:
                reason = "nothing_to_draw"
        except ChartDoesNotFit:
            reason = "does_not_fit"
        out.append({"slug": slug, "name": str(config.get("name") or slug), "people": tree.total,
                    "side_branches": sum(b.kind == "side" for b in tree.branches),
                    "unlinked_families": sum(b.kind == "unlinked" for b in tree.branches), "reason": reason})
    return out


def render_branch_tree(con: sqlite3.Connection, out_path: str, lineage: str, layout: str, audience: str,
                       theme: Optional[str], locale: Optional[str], report: Dict[str, Any],
                       inputs: Optional[Inputs] = None) -> Dict[str, Any]:
    """Lay out and write the sheet; fills in and returns the chart report. A lineage it
    cannot draw is reported with a sentence in `unsupported` and a stable code in `reason`."""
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
        sheet = layout_branch_tree(inputs, lineage, layout, theme, locale, audience)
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
        check = clearance_check([{"id": p.id, "full_name": p.name} for p in sheet.left_out],
                                sheet.names + [sheet.chart.project_name], locale)
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    withheld = {p.id for p in sheet.withheld}
    report.update({
        "path": paths["pdf"] or paths["html"], "html_path": paths["html"], "pdf_path": paths["pdf"],
        "generations": sheet.generations, "requested_generations": sheet.generations,
        "total": sheet.total, "audience": audience, "clearance": [] if audience == "shared" else None,
        "people_shown": len(set(sheet.drawn) - withheld), "continued": sheet.continued, "withheld": len(withheld),
        "privacy": _privacy(con, [{"id": pid} for pid in sorted(withheld)]), "warnings": sheet.warnings,
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": 1, "pdf": paths["pdf"]},
        "cycles": [list(p.ids) for p in derive(inputs)[lineage].problems if p.code == "cycle"],
    })
    return report
