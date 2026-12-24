"""Where everybody stands on the organic charts: dots on tapering curves around one person or one marriage.

Ancestors spread outwards from the centre, as two wings (`wings`, `time`) or as a crown (`tree`), and descendants fan
out below. On `wings` the distance from the centre is the generation, on `time` and `tree` the birth year. Every family
line gets its own sector, as wide as the number of its ends asks for, so branches never cross. The butterfly, the
family bowtie and the couple chart draw these positions. Nothing here knows a name or reads the database.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from .branch_layout import Curve, Point
from .couple_layout import Box

SHAPES = ("wings", "time", "tree")
SIDE = 52.0                 # room for names beside the outermost dots, in units of `k` millimetres
BELOW = 27.0                # from the person down to the partner on the family bowtie
_STEP = .012                # least distance between a person and the next one outwards, as a share of the radius


@dataclass(eq=False)
class Node:
    """One place. `kids` are the next ones outwards: the parents of an ancestor, the children of a descendant."""
    id: str
    year: Optional[float]
    gen: int                        # steps from the centre
    group: str
    kids: List["Node"] = field(default_factory=list)
    dashed: bool = False            # the link towards the centre is only probable
    dotted: bool = True             # False: the branch runs through without a dot
    right: bool = False             # next to the centre: this is the mother, or the right partner

    def walk(self) -> Iterator["Node"]:
        todo = [self]
        while todo:
            node = todo.pop()
            yield node
            todo.extend(reversed(node.kids))


@dataclass(frozen=True)
class Tune:
    """One attempt: what the search for a sheet with every name varies."""
    reach: float = 3.2              # how far a name may stand from its dot, in lines
    key: float = 1.0                # share of the larger type for the first generations
    fan: float = 0.0                # degrees by which the descendants spread further on both sides
    fan_even: float = .9            # 1 gives every end the same angle, less favours small branches
    wing: float = 0.0               # degrees by which the wings open further, above descendants only downwards
    wing_even: float = .85


def tunes(descendants: bool) -> List[Tune]:
    """The attempts, plainest first. With descendants the wings open downwards only as far as the fan leaves room."""
    spreads = [dict(fan=0.0, fan_even=.9), dict(fan=8.0, fan_even=.7), dict(fan=14.0, fan_even=1.0),
               dict(fan=0.0, fan_even=.9, wing=9.0), dict(fan=6.0, fan_even=1.0, wing=5.0)] if descendants else \
        [dict(wing=0.0, wing_even=.85), dict(wing=-4.0, wing_even=1.0), dict(wing=4.0, wing_even=.7)]
    return [Tune()] + [Tune(reach=reach, key=key, **spread) for reach in (5.0, 7.0) for key in (1.0, .84)
                       for spread in spreads]


@dataclass(frozen=True)
class Fan:
    """A polar grid on an ellipse, because the sheets are wider than high. Angle 0 points right, 90° down."""
    cx: float
    cy: float
    rx: float
    ry: float

    def at(self, angle: float, r: float) -> Point:
        return self.cx + self.rx * r * math.cos(angle), self.cy + self.ry * r * math.sin(angle)

    def radius(self, p: Point) -> float:
        return math.hypot((p[0] - self.cx) / self.rx, (p[1] - self.cy) / self.ry)


@dataclass(frozen=True)
class Arc:
    year: int
    points: List[Point]
    labels: List[Point]             # where its year may stand, best first


@dataclass
class Arrangement:
    up: Fan
    down: Optional[Fan]
    spots: Dict[str, Point]         # everyone with a dot
    curves: List[Curve]             # widest first, the trunk before all others
    arcs: List[Arc]


def _anchor(node: Node, step: float) -> Optional[float]:
    """The node's year, or one worked out from the people further out."""
    if node.year is not None:
        return node.year
    found = [y for y in (_anchor(k, step) for k in node.kids) if y is not None]
    return (max(found) if step > 0 else min(found)) + step if found else None


def estimate(up: Node, down: Optional[Node] = None) -> None:
    """Fill in missing years for placement only: an ancestor 30 years before the child, a descendant 28 after the
    parent, the people in the centre from whoever is known around them."""
    middle = up.kids if not up.dotted else [up]
    below = _anchor(down, -28) if down else None
    known = [y for y in [_anchor(m, 30) for m in middle] + [below] if y is not None]
    for m in middle:
        if m.year is None:
            own = _anchor(m, 30)
            m.year = own if own is not None else known[0] if known else 1900.0
    if up.year is None:
        up.year = max(m.year for m in middle if m.year is not None)
    if down is not None and down.year is None:
        down.year = up.year
    for root, step in ((up, -30), (down, 28)):
        for node in root.walk() if root else ():
            for kid in node.kids:
                if kid.year is None:
                    kid.year = (node.year or 0) + step


class _Shape:
    """How many lines end above each node, and how many steps follow."""

    def __init__(self, root: Node):
        self.ends: Dict[str, int] = {}
        self.height: Dict[str, int] = {}
        for node in reversed(list(root.walk())):
            self.ends[node.id] = max(1, sum(self.ends[k.id] for k in node.kids))
            self.height[node.id] = 1 + max((self.height[k.id] for k in node.kids), default=-1)


_Places = Dict[str, Tuple[float, float]]            # node -> (angle, radius)


def _spread(shape: _Shape, root: Node, a0: float, a1: float, radius: Callable[[Node], float], least: float,
            even: float, places: _Places) -> None:
    """Share the angle out by the number of ends. Everyone stands further out than the one before, and a long line is
    squeezed instead of leaving the sheet."""
    todo = [(root, a0, a1, least)]
    while todo:
        node, low, high, inner = todo.pop()
        step = min(_STEP, (1 - inner) / (shape.height[node.id] + 1))
        r = min(max(radius(node), inner + step), 1 - shape.height[node.id] * step)
        places[node.id] = ((low + high) / 2, r)
        total = sum(shape.ends[k.id] ** even for k in node.kids) or 1
        at = low
        for kid in node.kids:
            to = at + (high - low) * shape.ends[kid.id] ** even / total
            todo.append((kid, at, to, r))
            at = to


def _curves(shape: _Shape, root: Node, places: _Places, fan: Fan, k: float) -> List[Curve]:
    """One curve per link. Out of the centre it leaves in the direction of `root` when that has a place, as the
    descendants all leave downwards, else straight towards the person it leads to."""
    out = []
    for node in root.walk():
        for kid in node.kids:
            a, r = places[kid.id]
            a0, r0 = places.get(node.id, (a, 0.0))
            bend = r0 + (r - r0) * .55
            width = max(.45, min(9, .55 * shape.ends[kid.id] ** .62)) * k * (1.25 if kid.group == "line" else 1)
            out.append(Curve(kid.id, (fan.at(a0, r0), fan.at(a0, bend), fan.at(a, bend), fan.at(a, r)), width,
                             kid.group, kid.dashed))
    return out


def _arc(fan: Fan, year: int, r: float, low: float, high: float) -> Arc:
    points = [fan.at(low + (high - low) * n / 480, r) for n in range(481)]
    return Arc(year, points, [points[n] for n in (0, 480, 240, 96, 384, 144, *range(24, 480, 24))])


def arrange(up: Node, down: Optional[Node], shape: str, area: Box, k: float, tune: Tune,
            gap: Optional[float] = None) -> Arrangement:
    """Place everybody. `up` is the person in the centre, or a marriage without a dot whose `kids` are the two partners;
    `gap` is then the distance of each partner from the middle, in millimetres. `down` holds the descendants below the
    partner (or below the marriage). `k` is 1 on the poster and smaller on a page. Fills in missing years."""
    estimate(up, down)
    rad = math.radians
    cx, rx = area.x + area.w / 2, area.w / 2 - SIDE * k
    tall = down is not None and bool(down.kids)
    if shape == "tree":
        cy = area.y + area.h * .62 if down is not None else area.bottom - 24 * k
        ry = cy - area.y - 10 * k
        spans = [(rad(-182), rad(-92)), (rad(-88), rad(2))]
    else:
        above, under = (66.0, 24.0) if tall else (62.0 if shape == "time" else 58.0,) * 2
        above, under = (above, under + tune.wing) if tall else (above + tune.wing,) * 2
        cy = area.y + area.h * (.47 if tall else .5)
        ry = min((cy - area.y) * 1.17, (cy - area.y - 5 * k) / math.sin(rad(above)))
        spans = [(rad(180 + above), rad(180 - under)), (rad(-above), rad(under))]
    fan = Fan(cx, cy, rx, ry)
    couple = gap is not None
    first = gap / rx if gap is not None else .06
    size = _Shape(up)
    steps = max(n.gen for n in up.walk())
    start = 1 if couple else 0
    now = up.year or 0
    oldest = min([n.year or 0 for n in up.walk()] + [now - 1])
    full = min(1.0, .35 + .22 * (steps - start))        # a small family stays near the centre

    def by_generation(n: Node) -> float:
        return first + (full - first) * (max(0, n.gen - start) / max(1, steps - start)) ** .9

    def by_year(year: float) -> float:
        inner = first + (.02 if couple else 0)
        return inner + (full - inner) * (max(0.0, now - year) / (now - oldest)) ** .95

    outward: Callable[[Node], float] = by_generation if shape == "wings" else lambda n: by_year(n.year or 0)
    places: _Places = {}
    for kid in up.kids:
        low, high = spans[kid.right]
        _spread(size, kid, low, high, (lambda n: first if n.gen == 1 else outward(n)) if couple else outward, 0.0,
                tune.wing_even, places)
        if couple:                                      # the partners stand level, left and right of the marriage
            places[kid.id] = ((math.pi, 0.0)[kid.right], first)
    curves = _curves(size, up, places, fan, k)
    if couple and shape == "tree":
        curves = [_rising(c, {g.id for p in up.kids for g in p.kids}) for c in curves]
    spots = {n.id: fan.at(*places[n.id]) for n in up.walk() if n.dotted and n is not up}
    if up.dotted:
        spots[up.id] = (cx, cy)
    arcs: List[Arc] = []
    if shape != "wings":
        year = math.floor((now - 1) / 50) * 50
        while year >= oldest:
            if by_year(year) > first + .08:
                around = [(rad(-181), rad(1))] if shape == "tree" else \
                    [(spans[1][0] - .06, spans[1][1] + .06), (spans[0][0] + .06, spans[0][1] - .06)]
                arcs += [_arc(fan, year, by_year(year), low, high) for low, high in around]
            year -= 50

    lower = None
    if down is not None:
        top = cy if couple else cy + BELOW * k
        lower = Fan(cx, top, rx, area.bottom - top - 20 * k)
        if down.dotted:
            spots[down.id] = (cx, top)
    if down is not None and lower is not None and down.kids:
        size = _Shape(down)
        steps, inner = max(n.gen for n in down.walk()), .22 if couple else .1
        born = (down.year or 0) + 18
        latest = max([n.year or 0 for n in down.walk()] + [born + 1])
        wide = min(1.0, .8 + .1 * steps)

        def later(n: Node) -> float:
            t = (n.gen / steps) ** .9 if shape == "wings" else max(0.0, (n.year or 0) - born) / (latest - born)
            return inner + (wide - inner) * t

        half = max(rad(6), rad((14 if shape == "tree" else 42) - tune.fan))
        placed: _Places = {down.id: (rad(90), 0.0)}
        low, total = math.pi - half, sum(size.ends[c.id] ** tune.fan_even for c in down.kids)
        for kid in down.kids:
            high = low - (math.pi - 2 * half) * size.ends[kid.id] ** tune.fan_even / total
            _spread(size, kid, low, high, later, 0.0, tune.fan_even, placed)
            low = high
        curves += _curves(size, down, placed, lower, k)
        spots.update({n.id: lower.at(*placed[n.id]) for n in down.walk() if n is not down and n.dotted})
        if shape != "wings":
            for year in range(math.ceil((born + 5) / 50) * 50, int(latest) + 1, 50):
                r = inner + (wide - inner) * (year - born) / (latest - born)
                arcs.append(_arc(lower, year, r, math.pi - half, half))
    curves.sort(key=lambda c: (c.group != "line", -c.width, c.child))
    return Arrangement(fan, lower, spots, curves, arcs)


def _rising(curve: Curve, parents: set) -> Curve:
    """On the tree a couple's parents grow straight up out of each partner's dot."""
    if curve.child not in parents:
        return curve
    (x0, y0), _, _, (x1, y1) = curve.points
    high = y0 - y1
    return Curve(curve.child, ((x0, y0), (x0, y0 - high * .5), (x1, y1 + high * .45), (x1, y1)), curve.width,
                 curve.group, curve.dashed)
