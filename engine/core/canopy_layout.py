"""Where everybody stands on the canopy, the couple chart for many generations.

The couple sinks as generations are added, so that the ancestors get the room above it. They spread over the upper part
of the sheet, one step outwards per generation. Each line gets its share of the outer edge by the number of its ends.
Descendants stand in level rows below. Nothing here knows a name or reads the database.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .branch_layout import Curve, Point
from .couple_layout import Box
from .organic_layout import Node

GAP = 25.0                      # from the middle of the marriage to a partner, in units of `k` millimetres
COLUMN = 47.0                   # widest place of a descendant without children, on A0
_NARROW = 20.0                  # and on small paper, in millimetres, because type shrinks less than paper
_PARTING = 20.0                 # room between the two partners' ancestors, on the outer edge
_EVEN = .7                      # 0 gives both partners half of the edge, 1 a share by the number of their ends


@dataclass
class Canopy:
    """Everything the chart draws. Angles are the ellipse's own, 0 to the right and negative upwards."""
    cx: float
    cy: float
    rx: float
    high: float                     # vertical radius above the couple
    low: float                      # and below it
    spots: Dict[str, Point] = field(default_factory=dict)
    curves: List[Curve] = field(default_factory=list)
    angles: Dict[str, float] = field(default_factory=dict)
    edges: Dict[str, Tuple[float, float]] = field(default_factory=dict)     # everybody's stretch of the outer edge
    length: float = 0.0             # of the outer edge
    room: float = 0.0               # of one end on the outer edge
    column: float = 0.0             # width of a descendant's place

    def at(self, angle: float, r: float) -> Point:
        s = math.sin(angle)
        return self.cx + self.rx * r * math.cos(angle), self.cy + (self.high if s < 0 else self.low) * r * s


def _sink(generations: int) -> float:
    return min(1.0, max(0.0, (generations - 3) / 6)) ** .9


def _radius(generation: int, generations: int) -> float:
    """0 at the partners, 1 at the last generation. The first step is shorter, because the parents need less room."""
    return 0.0 if generation <= 0 else .165 + .835 * (generation - .35) / (generations - .35) if generations > 1 else .5


def _edge(canopy: Canopy, sweep: float) -> Tuple[List[float], List[float]]:
    """Points along the outer edge from the lower left to the lower right: their angles and the length up to each."""
    steps = 2400
    angles = [-math.pi - sweep + (math.pi + 2 * sweep) * i / steps for i in range(steps + 1)]
    points = [canopy.at(a, 1.0) for a in angles]
    lengths = [0.0]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    return angles, lengths


def branch_width(ends: int, all_ends: int, k: float) -> float:
    """By the number of lines that end in the branch, thinner on a full sheet."""
    full = max(.55, min(1.5, 1.2 / max(all_ends / 60, .1) ** .35))
    return max(.55, min(9.0, 1.15 * ends ** .52 * full)) * k


def arrange(up: Node, down: Optional[Node], generations: int, area: Box, k: float,
            span: Optional[Tuple[float, float]] = None, dot: float = 0.0) -> Canopy:
    """Place everybody. `up` is the marriage without a dot, whose `kids` are the partners, and `down` holds the couple's
    descendants. `k` is 1 on A0 and smaller on smaller paper. `span` limits the descendants to a part of the width,
    and `dot` is the radius of the largest dot at the edge."""
    below = down is not None and bool(down.kids)
    sink = _sink(generations)
    share = .5 + .215 * sink if below else .72 + .1 * sink
    cx, cy = area.x + area.w / 2, area.y + area.h * share
    places = _places(down) if below and down is not None else {}
    start, end = span or (area.x, area.right)
    # A wide family below takes the room under the ancestors, who then stay higher.
    if below and down is not None:
        column = min(max(COLUMN * k, _NARROW), (end - start) / places[down.id])
        wide = column * places[down.id] > .55 * area.w
    else:
        column, wide = 0.0, False
    sweep = math.radians((26 - 14 * sink) * (.3 if wide else 1.0))
    edge = max(3 * k, dot * 1.05)
    low = min(430 * k, (area.bottom - cy - max(4 * k, edge)) / math.sin(sweep))
    got = Canopy(cx, cy, area.w / 2 - edge, cy - area.y - edge, low, column=column)

    # Ancestors: an end near the centre needs a wider angle for the same room.
    need: Dict[str, float] = {}
    ends: Dict[str, int] = {}
    order = list(up.walk())
    for node in reversed(order):
        own = 1 / max(.2, _radius(node.gen - 1, generations))
        need[node.id] = max(own, sum(need[n.id] for n in node.kids))
        ends[node.id] = sum(ends[n.id] for n in node.kids) or 1
    angles, lengths = _edge(got, sweep)
    got.length = lengths[-1]

    def angle(s: float) -> float:
        i = min(len(lengths) - 1, max(1, bisect_left(lengths, s)))
        step = lengths[i] - lengths[i - 1]
        return angles[i - 1] + (angles[i] - angles[i - 1]) * (s - lengths[i - 1]) / step if step else angles[i]

    all_ends = sum(ends[n.id] for n in up.kids) or 1
    # Two wide sides differ in ends more than in the room their names need.
    root = [math.sqrt(need[n.id]) for n in up.kids]
    left = (root[0] / sum(root) if len(root) == 2 else .5) * _EVEN + (1 - _EVEN) / 2
    parting = got.length * left
    got.room = (got.length - 2 * _PARTING * k) / (sum(need[n.id] for n in up.kids) or 1)
    for kid in up.kids:
        first, last = (parting + _PARTING * k, got.length) if kid.right else (0.0, parting - _PARTING * k)
        x = cx + (GAP if kid.right else -GAP) * k
        got.spots[kid.id], got.edges[kid.id] = (x, cy), (first, last)
        todo = [(kid, first, last)]
        while todo:
            node, a, b = todo.pop()
            # The left side runs from the lower left upwards, so there the father, nearest the middle, comes last.
            kids = node.kids if kid.right else node.kids[::-1]
            total, at = sum(need[n.id] for n in kids) or 1, a
            r0 = _radius(node.gen - 1, generations)
            for n in kids:
                to = at + (b - a) * need[n.id] / total
                t, r1 = angle((at + to) / 2), _radius(n.gen - 1, generations)
                spot = got.at(t, r1)
                got.angles[n.id], got.edges[n.id] = t, (at, to)
                if n.dotted:
                    got.spots[n.id] = spot
                if node is kid:
                    dx, dy = spot[0] - x, spot[1] - cy
                    bends = ((x + dx * .55, cy), (spot[0] - dx * .12, spot[1] - dy * .5))
                    begin = (x, cy)
                else:
                    turn = r0 + (r1 - r0) * .25
                    begin, bends = got.at(got.angles[node.id], r0), (got.at(got.angles[node.id], turn), got.at(t, turn))
                got.curves.append(Curve(n.id, (begin, *bends, spot), branch_width(ends[n.id], all_ends, k), n.group,
                                        n.dashed))
                todo.append((n, at, to))
                at = to
    if below and down is not None:
        _rows(got, down, places, area, k, (start, end), low * math.sin(sweep) if wide else 0.0)
    got.curves.sort(key=lambda c: (-c.width, c.child))
    return got


def _places(down: Node) -> Dict[str, int]:
    """How many descendants without children stand below each one, itself included when there is nobody."""
    places: Dict[str, int] = {}
    for node in reversed(list(down.walk())):
        places[node.id] = sum(places[n.id] for n in node.kids) or 1
    return places


def _rows(got: Canopy, down: Node, places: Dict[str, int], area: Box, k: float, span: Tuple[float, float],
          under: float) -> None:
    """The descendants, one level row per generation, centred under the couple as far as `span` allows. `under` is how far
    the ancestors reach below the couple where a wide family has to stay clear of them."""
    depth = max(n.gen for n in down.walk())
    height = area.bottom - got.cy
    first = max(height * (.5 if depth == 1 else .36), under + 14 * k if under else 0.0)
    last = max(first, height * {1: .5, 2: .74, 3: .86}.get(depth, .88))
    levels = [0.0] + [first + (last - first) * i / max(1, depth - 1) for i in range(depth)]
    width = got.column * places[down.id]
    left = min(max(got.cx - width / 2, span[0]), span[1] - width)
    todo = [(down, left, (got.cx, got.cy))]
    while todo:
        node, x, (px, py) = todo.pop()
        for kid in node.kids:
            cx, cy = x + got.column * places[kid.id] / 2, got.cy + levels[kid.gen]
            got.spots[kid.id] = (cx, cy)
            fall = cy - py
            got.curves.append(Curve(kid.id, ((px, py), (px, py + fall * .55), (cx, cy - fall * .6), (cx, cy)),
                                    (1 + .42 * places[kid.id]) * k, kid.group, kid.dashed))
            todo.append((kid, x, (cx, cy)))
            x += got.column * places[kid.id]
