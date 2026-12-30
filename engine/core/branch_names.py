"""Names beside the dots of a branch tree: what they say, where they fit, and the "Who is who" list.

The printed chart, the book page and the website name people through this module. It works in whatever unit the caller
draws in, millimetres on paper and pixels on the screen. The direct line is named first, then the people the family
branches from, then everyone else for whom a free place remains near the dot.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import AbstractSet, Any, Callable, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .branch_layout import Drawing, groups
from .branches import LineageBranches, Person
from .chart_text import text_width
from .couple_layout import Box

DotAt = Tuple[str, float, float, float, str]        # person, x, y, radius, group
Measure = Callable[[str, float, bool], float]       # text, size, bold

ANGLES = [(math.cos(2 * math.pi * n / 24), math.sin(2 * math.pi * n / 24)) for n in range(24)]
# Distances in lines of the smallest type.
REACH_KEY, REACH = 7.0, 3.2     # how far a name may stand from its dot
LEADER = .35                    # from here a hairline joins the name to its dot
NEAREST = .7                    # up to here no other dot may be nearer to the name
AT_DOT = .6                     # a name this near to a dot looks like that dot's name


class Free:
    """Which cells of an area are taken, with sums that answer for any rectangle at once."""

    def __init__(self, area: Box, cell: float):
        self.area, self.cell = area, cell
        self.nx, self.ny = int(area.w / cell), int(area.h / cell)
        self.taken = [bytearray(self.nx) for _ in range(self.ny)]
        self.sums: List[List[int]] = []

    def _cells(self, x0: float, y0: float, x1: float, y1: float) -> Tuple[int, int, int, int]:
        a, c = self.area, self.cell
        return int((x0 - a.x) // c), int((y0 - a.y) // c), int((x1 - a.x) // c), int((y1 - a.y) // c)

    def take(self, x0: float, y0: float, x1: float, y1: float) -> None:
        i0, j0, i1, j1 = self._cells(x0, y0, x1, y1)
        i0, i1 = max(0, i0), min(self.nx - 1, i1)
        if i1 >= i0:
            full = b"\x01" * (i1 - i0 + 1)
            for j in range(max(0, j0), min(self.ny - 1, j1) + 1):
                self.taken[j][i0:i1 + 1] = full
        self.sums = []

    def is_free(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        i0, j0, i1, j1 = self._cells(x0, y0, x1, y1)
        if i0 < 0 or j0 < 0 or i1 >= self.nx or j1 >= self.ny:
            return False
        for j in range(j0, j1 + 1):
            if self.taken[j].find(1, i0, i1 + 1) >= 0:
                return False
        return True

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

    def take_line(self, points: Sequence[Tuple[float, float]], half: float) -> None:
        """Everything within `half` of a line through these points."""
        for (a, b), (c, d) in zip(points, points[1:]):
            n = max(1, math.ceil(math.hypot(c - a, d - b) / self.cell))
            for i in range(n + 1):
                x, y = a + (c - a) * i / n, b + (d - b) * i / n
                self.take(x - half, y - half, x + half, y + half)


# What a name says -------------------------------------------------------------------------------------------------

def given_names(p: Person) -> str:
    """The person's name without the family name, or the whole name when the record has nothing else."""
    if p.description:
        return p.description
    given = p.given.strip() or " ".join(w for w in p.name.split() if w not in (p.surname, p.maiden))
    return given or p.name.strip() or "?"


def first_name(p: Person) -> str:
    if p.description:
        return p.description
    given = given_names(p)
    # A description such as "(daughter)" or "stillborn son" stays whole.
    return given.split()[0] if given[0].isalpha() and given[0].isupper() else given


def years(p: Person, hidden: Collection[str]) -> Tuple[Optional[int], Optional[int]]:
    """The birth and death year that may be shown."""
    if p.restricted:
        return None, None
    return (None if p.id in hidden or "birth" in p.hidden_events else p.year,
            None if "death" in p.hidden_events else p.death)


def life(p: Person, hidden: Collection[str]) -> str:
    born, died = years(p, hidden)
    if died is None:
        return "" if born is None else str(born)
    return f"†{died}" if born is None else f"{born}–{died}" if str(died)[0].isdigit() else f"{born}\u00a0– {died}"


def full_line(p: Person, hidden: Collection[str]) -> str:
    """Life span and birthplace, as the most detailed texts give them."""
    place = "" if p.restricted or p.id in hidden or "birth" in p.hidden_events else p.place
    return ", ".join(x for x in (life(p, hidden), place) if x)


def texts(p: Person, hidden: Collection[str], detail: int) -> List[Tuple[str, ...]]:
    """What may stand beside the dot, the most detailed first and the shortest last. Detail 1 is the first name and
    birth year, 2 adds the death year, 3 has all given names, both years and the birthplace on two lines."""
    born = years(p, hidden)[0]
    name, span = first_name(p), life(p, hidden)
    out: List[Tuple[str, ...]] = []
    if detail >= 3:
        for second in (full_line(p, hidden), span):
            out.append((given_names(p), second) if second else (given_names(p),))
    if detail >= 2:
        out.append((f"{name} {span}".strip(),))
    out.append((f"{name} {'' if born is None else born}".strip(),))
    return list(dict.fromkeys(out))


# Where it stands --------------------------------------------------------------------------------------------------

@dataclass
class Ask:
    """One dot that wants a name."""
    id: str
    x: float
    y: float
    r: float
    group: str
    rank: int                       # 0 direct line, 1 two or more children, 2 one child, 3 none
    texts: List[Tuple[str, ...]]

    @property
    def key(self) -> bool:
        return self.rank < 2


@dataclass
class Name:
    ask: Ask
    box: Box
    size: float
    lines: List[Tuple[str, float, float, bool]]     # text, x, y of its top, bold
    leader: Optional[Tuple[float, float]]           # where a hairline from the dot ends
    distance: float


def asks(tree: LineageBranches, people: Mapping[str, Person], dots: Sequence[DotAt], hidden: Collection[str],
         skip: Collection[str], detail: int = 1, only_key: bool = False) -> List[Ask]:
    """Everyone with a dot who may be named, in the order they get their places."""
    size: Dict[str, int] = {}
    for pid, m in tree.members.items():
        cur: Optional[str] = pid
        while cur:
            size[cur] = size.get(cur, 0) + 1
            cur = tree.members[cur].parent
    line = set(tree.line)
    found = []
    for pid, x, y, r, group in dots:
        if pid in skip:
            continue
        n = len(tree.children.get(pid, ()))
        rank = 0 if pid in line else 1 if n > 1 else 2 if n else 3
        if rank < 2 or not only_key:
            found.append(Ask(pid, x, y, r, group, rank, texts(people[pid], hidden, detail)))
    return sorted(found, key=lambda a: (a.rank, -size[a.id], a.id))


def place(wanted: Sequence[Ask], fixed: Free, dots: Sequence[DotAt], measure: Measure, leading: Callable[[float], float],
          base: float, key: float, reach: float = REACH, retry: bool = False,
          branches: Sequence[Sequence[Tuple[float, float]]] = (), reserved: Sequence[Name] = ()) -> List[Name]:
    """Give each name a free place near its dot. `fixed` holds what is already on the sheet. Everyone first gets the
    shortest text in the `base` size, the direct line in the `key` size where it fits. What room is left then goes to
    the `key` size for the people the family branches from, and to longer texts. `reach` is how far a name of the
    others may stand from its dot. With `retry`, dots still without a name then get another chance with every text they
    have, because a longer text on two lines is narrower and other names may have left room. With `branches`, the lines
    of the drawing, no hairline crosses the branch of somebody else, and no name on a hairline stands at another dot."""
    lh = leading(base)
    margin, step = .08 * lh, fixed.cell * 2
    names = _Counts(fixed.area, fixed.cell)
    widest = max((measure(line, max(base, key), a.key) for a in wanted for t in a.texts for line in t), default=0)
    around: Dict[str, List[DotAt]] = {}
    for a in wanted:
        far = (REACH_KEY if a.key else reach) * lh + widest + 2 * leading(max(base, key))
        around[a.id] = [d for d in dots if d[0] != a.id and abs(d[1] - a.x) < far and abs(d[2] - a.y) < far]

    # Bound each sampled curve once so a distant branch costs no segment checks per name.
    bounds = []
    for line in branches if wanted else ():
        xs, ys = zip(*line)
        bounds.append((min(xs), max(xs), min(ys), max(ys), line))
    near: Dict[str, List[Tuple[Tuple[float, float], Tuple[float, float]]]] = {}
    for a in wanted if branches else ():
        far = ((REACH_KEY if a.key else reach) + 1) * lh + a.r      # a longer text may stand one line further out
        near[a.id] = [(p, q) for left, right, top, bottom, line in bounds
                      if left < a.x + far and right > a.x - far and top < a.y + far and bottom > a.y - far
                      if min(math.dist((a.x, a.y), line[0]), math.dist((a.x, a.y), line[-1])) > .01
                      for p, q in zip(line, line[1:])
                      if min(p[0], q[0]) < a.x + far and max(p[0], q[0]) > a.x - far
                      and min(p[1], q[1]) < a.y + far and max(p[1], q[1]) > a.y - far]

    def search(a: Ask, text: Tuple[str, ...], size: float, limit: float) -> Optional[Name]:
        wide = [measure(line, size, a.key and n == 0) for n, line in enumerate(text)]
        w, h = max(wide), leading(size) * len(text)
        best: Optional[Tuple[float, float, float, float, float, float]] = None
        n = 1
        while n * step <= limit and (best is None or best[0] > n * step):
            dist = n * step
            for ca, sa in ANGLES:
                cost = dist + .23 * lh * abs(sa)
                if best is not None and cost >= best[0]:
                    continue
                px, py = a.x + (a.r + dist) * ca, a.y + (a.r + dist) * sa
                x, y = px - w / 2 + ca * w / 2, py - h / 2 + sa * h / 2
                if not fixed.is_free(x, y, x + w, y + h) or not names.is_free(x, y, x + w, y + h):
                    continue
                if dist <= NEAREST * lh:
                    mine = _gap(x, y, w, h, a.x, a.y)
                    if any(_gap(x, y, w, h, d[1], d[2]) < mine for d in around[a.id]):
                        continue
                if dist > LEADER * lh and not clear(a, px, py):
                    continue
                if branches and dist > LEADER * lh and (
                        any(_gap(x, y, w, h, d[1], d[2]) < AT_DOT * lh for d in around[a.id])
                        or any(_cross((a.x, a.y), (px, py), p, q) for p, q in near[a.id])):
                    continue
                best = (cost, x, y, px, py, dist)
            n += 1
        if best is None:
            return None
        _, x, y, px, py, dist = best
        lean = (px - a.x) / (a.r + dist)
        lines = [(line, x + (w - lw) * (0 if lean > .3 else 1 if lean < -.3 else .5), y + n * leading(size),
                  a.key and n == 0) for n, (line, lw) in enumerate(zip(text, wide))]
        return Name(a, Box(x, y, w, h), size, lines, (px, py) if dist > LEADER * lh else None, dist)

    def clear(a: Ask, px: float, py: float) -> bool:
        """True when a hairline to this point touches no name, no other hairline and no other dot."""
        return (all(_from_line(d[1], d[2], a.x, a.y, px, py) > d[3] + margin for d in around[a.id])
                and all(names.is_free(x, y, x, y) for x, y in along(a, px, py)))

    def along(a: Ask, px: float, py: float) -> List[Tuple[float, float]]:
        n = max(1, math.ceil(math.hypot(px - a.x, py - a.y) / fixed.cell * 2))
        return [(a.x + (px - a.x) * i / n, a.y + (py - a.y) * i / n) for i in range(n + 1)]

    def mark(name: Name, by: int) -> None:
        b = name.box
        names.add([(b.x - margin, b.y - margin, b.right + margin, b.bottom + margin)]
                  + ([(x, y, x, y) for x, y in along(name.ask, *name.leader)] if name.leader else []), by)

    # A second pass must keep both labels and hairlines clear of the first pass.
    for name in reserved:
        mark(name, 1)
    placed: Dict[str, Name] = {}
    for a in wanted:
        far = (REACH_KEY if a.key else reach) * lh
        # Nothing stands beside the trunk yet, so the direct line can have its size at once.
        name = (search(a, a.texts[-1], key, far) if a.rank == 0 and key > base else None) or \
            search(a, a.texts[-1], base, far)
        if name:
            placed[a.id] = name
            mark(name, 1)
    for a in wanted:
        old = placed.get(a.id)
        if old is None:
            continue
        options = [(t, s) for s in ((key, base) if a.key and key > base else (base,)) for t in a.texts]
        options = options[:options.index((a.texts[-1], old.size))]      # only what is better than now
        if not options:
            continue
        mark(old, -1)
        new = next((x for x in (search(a, t, s, old.distance + lh) for t, s in options) if x), old)
        placed[a.id] = new
        mark(new, 1)
    for a in wanted if retry else ():
        if a.id not in placed:
            far = (REACH_KEY if a.key else reach) * lh
            name = next((x for x in (search(a, t, base, far) for t in a.texts) if x), None)
            if name:
                placed[a.id] = name
                mark(name, 1)
    return [placed[a.id] for a in wanted if a.id in placed]


WEB_SIZE, WEB_SPARE = 11.5, 1.12       # pixels, and room for system fonts wider than the one measured here


def web_names(tree: LineageBranches, people: Mapping[str, Person], drawing: Drawing,
              hidden: Collection[str]) -> List[List[Any]]:
    """The names always visible on the website: the direct line and everyone the family branches from. Each is
    [person, group, x, baseline, SVG text anchor, text], with the end of a hairline when the name stands further away."""
    def width(text: str, size: float, bold: bool) -> float:
        return text_width(text, "Nimbus Sans", size, "bold" if bold else "regular") * WEB_SPARE

    free = Free(Box(*drawing.box), 1.5)
    dots = [(d.id, d.x, d.y, d.r, d.group) for d in drawing.dots]
    for curve in drawing.curves:
        free.take_line(curve.sample(40), curve.width / 2 + 1)
    for _, x, y, r, _ in dots:
        free.take(x - r - 1, y - r - 1, x + r + 1, y + r + 1)
    for ring in drawing.rings:
        if ring.label:
            free.take(ring.label_x - 2, ring.label_y - 11, ring.label_x + 28, ring.label_y + 3)
    # The website writes the end of the line in large type above its dot: "You", or that person's whole name.
    top = min((d for d in dots if d[0] in set(tree.line)), key=lambda d: d[2], default=None)
    if top:
        half = max(20, text_width(people[top[0]].name, "Nimbus Sans", 17) * WEB_SPARE / 2)
        free.take(top[1] - half, top[2] - 29, top[1] + half, top[2] - 8)
    out: List[List[Any]] = []
    for n in place(asks(tree, people, dots, hidden, [top[0]] if top else [], only_key=True), free, dots, width,
                   lambda size: size, WEB_SIZE, WEB_SIZE):
        b = n.box
        x, anchor = ((b.x, "start") if b.x >= n.ask.x else (b.right, "end") if b.right <= n.ask.x
                     else (b.x + b.w / 2, "middle"))
        out.append([n.ask.id, n.ask.group, round(x, 1), round(b.y + .8 * n.size, 1), anchor, n.lines[0][0],
                    *([round(v, 1) for v in n.leader] if n.leader else [])])
    return out


_ONE_MORE = bytes((n + 1) % 256 for n in range(256))
_ONE_LESS = bytes((n - 1) % 256 for n in range(256))


class _Counts(Free):
    """The names and hairlines so far. Cells count how many take them, so that one name can move again."""

    def add(self, boxes: Sequence[Tuple[float, float, float, float]], by: int) -> None:
        """Count each cell once, however many of the boxes cover it. The first box is the name, the others are its
        hairline."""
        table, last = (_ONE_MORE, 255) if by > 0 else (_ONE_LESS, 0)
        i0, j0, i1, j1 = self._inside(boxes[0])
        if i1 >= i0:
            for j in range(j0, j1 + 1):             # empty for a name above the sheet, where a slice would wrap
                row = self.taken[j]
                if row.find(last, i0, i1 + 1) >= 0:
                    raise ValueError("a cell counts from 0 to 255 names")
                row[i0:i1 + 1] = row[i0:i1 + 1].translate(table)
        cells: Set[Tuple[int, int]] = set()
        for box in boxes[1:]:
            a0, b0, a1, b1 = self._inside(box)
            cells.update((j, i) for j in range(b0, b1 + 1) for i in range(a0, a1 + 1)
                         if not (i0 <= i <= i1 and j0 <= j <= j1))
        for j, i in cells:
            self.taken[j][i] += by

    def _inside(self, box: Tuple[float, float, float, float]) -> Tuple[int, int, int, int]:
        i0, j0, i1, j1 = self._cells(*box)
        return max(0, i0), max(0, j0), min(self.nx - 1, i1), min(self.ny - 1, j1)

    def is_free(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        i0, j0, i1, j1 = self._cells(x0, y0, x1, y1)
        if i0 < 0 or j0 < 0 or i1 >= self.nx or j1 >= self.ny:
            return False
        for row in self.taken[j0:j1 + 1]:
            if row[i0:i1 + 1].strip(b"\0"):
                return False
        return True


def _gap(x: float, y: float, w: float, h: float, a: float, b: float) -> float:
    return math.hypot(max(x - a, 0, a - x - w), max(y - b, 0, b - y - h))


def _cross(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float], d: Tuple[float, float]) -> bool:
    def turn(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0


def _from_line(x: float, y: float, a: float, b: float, c: float, d: float) -> float:
    """The distance of a point from the line between two others."""
    dx, dy = c - a, d - b
    t = max(0.0, min(1.0, ((x - a) * dx + (y - b) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(x - a - t * dx, y - b - t * dy)


# Who is who -------------------------------------------------------------------------------------------------------

@dataclass
class Household:
    parent: str
    children: List[str]


@dataclass
class Section:
    key: str                        # line, small, a branch's slug, or rest
    color: str
    households: List[Household] = field(default_factory=list)
    singles: List[str] = field(default_factory=list)       # people with neither a parent nor a child on the sheet


def who_is_who(tree: LineageBranches, drawings: Sequence[Drawing], colors: Mapping[str, str],
               withheld: AbstractSet[str] = frozenset()) -> List[Section]:
    """Every parent with their children, in the order they stand on the tree from left to right. A withheld parent
    whose children are all withheld says nothing and is left out."""
    turn: Dict[str, float] = {}
    for drawing in drawings:
        cx, cy = drawing.center
        for d in drawing.dots:          # degrees from straight up, so that the root's two sides do not swap
            turn[d.id] = math.degrees(math.atan2(d.x - cx, cy - d.y))
    order = {pid: n for n, pid in enumerate(tree.members)}

    def children(pid: str) -> List[str]:
        kids = tree.children.get(pid, [])
        return sorted(kids, key=lambda c: turn[c]) if all(c in turn for c in kids) else list(kids)

    done: Set[str] = set()

    def households(root: str) -> List[Household]:
        out, stack = [], [root]
        while stack:
            pid = stack.pop()
            done.add(pid)
            kids = children(pid)
            stack.extend(reversed(kids))
            if kids and not withheld.issuperset([pid, *kids]):
                out.append(Household(pid, kids))
        return out

    sections = []
    if tree.line:
        own = Section("line", colors.get("line", "ink"), [Household(p, children(p)) for p in tree.line
                                                          if children(p) and not withheld.issuperset([p, *children(p)])])
        done.update(tree.line)
        for p in tree.line:             # brothers and sisters without children stand with their parent
            done.update(c for c in children(p) if not tree.children.get(c))
        if not own.households:
            own.singles = [p for p in tree.line if p not in withheld]
        if own.households or own.singles:
            sections.append(own)
    for g in groups(tree):
        if g.key != "line":
            found = [h for b in g.branches for h in households(b.root)]
            if found:
                sections.append(Section(g.key, g.color, found))
    by_slug = {b.slug: b for b in tree.branches}
    for drawing in drawings:
        slug = drawing.dots[0].group
        if slug in by_slug and by_slug[slug].kind == "unlinked":
            found = households(by_slug[slug].root)
            if found:
                sections.append(Section(slug, colors.get(slug, "ink"), found))
    rest = Section("rest", colors.get("rest", "ink-soft"))
    tops = [pid for pid, m in tree.members.items() if pid not in done and (m.parent is None or m.parent not in tree.members)]
    for pid in sorted(tops, key=lambda p: (tree.members[p].year, order[p])):
        if pid in done:
            continue
        if tree.children.get(pid):
            rest.households += households(pid)
        elif pid not in withheld:
            rest.singles.append(pid)
    if rest.households or rest.singles:
        sections.append(rest)
    return sections
