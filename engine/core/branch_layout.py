"""Where everybody stands in the drawing of a lineage's branches.

The direct line is a straight trunk, side branches leave it at their real ancestor, and the distance from the root is
the birth year. The website, the printed chart and the book draw these positions, so they cannot drift apart. Nothing
here reads the database or a person's name.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .branches import LARGE_MIN, UNLINKED_MIN, Branch, LineageBranches

COLORS = {"line": "#3b2e22", "small": "#A8862F", "rest": "#B9AB97"}
BRANCH_COLORS = ("#E39A35", "#C8643C", "#5B7FA6", "#A84F6B", "#5E9A7E", "#7F68A8")
FAMILY_COLORS = ("#4F8587", "#8A9C5B", "#8C6F8E", "#B07A5E", "#6B7C9E", "#9C8B4E")

WIDE = dict(width=1008, height=760, dot=3.3, r0=26)
NARROW = dict(width=358, height=420, dot=2, r0=14)
FAMILY_SIZES = ((380, 215), (310, 190), (250, 150))

SPAN = math.radians(112)        # each side of the trunk
GAP = math.radians(5)           # free on both sides of the trunk
UP = -math.pi / 2
STEP = 6                        # least distance between a parent and a child

Point = Tuple[float, float]


@dataclass(frozen=True)
class Dot:
    id: str
    x: float
    y: float
    r: float
    group: str


@lru_cache(maxsize=32)
def _bezier_weights(n: int) -> Tuple[Tuple[float, float, float, float], ...]:
    out = []
    for i in range(n + 1):
        t = i / n
        mt = 1 - t
        out.append((mt ** 3, 3 * t * mt ** 2, 3 * t * t * mt, t ** 3))
    return tuple(out)


@dataclass(frozen=True)
class Curve:
    child: str
    points: Tuple[Point, Point, Point, Point]    # a cubic Bézier curve from the parent to the child
    width: float
    group: str
    dashed: bool = False

    def sample(self, n: int) -> List[Point]:
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = self.points
        return [(sum((k0 * ax, k1 * bx, k2 * cx, k3 * dx)),
                 sum((k0 * ay, k1 * by, k2 * cy, k3 * dy)))
                for k0, k1, k2, k3 in _bezier_weights(n)]


@dataclass(frozen=True)
class Ring:
    year: int
    r: float
    label: bool
    label_x: float
    label_y: float


@dataclass
class Drawing:
    box: Tuple[float, float, float, float]       # x, y, width, height
    center: Point
    dots: List[Dot]
    curves: List[Curve] = field(default_factory=list)      # widest first, the trunk before all others
    rings: List[Ring] = field(default_factory=list)


@dataclass(frozen=True)
class Group:
    """What one button highlights."""
    key: str                    # line, small, or the branch's slug
    color: str
    people: int
    branches: Tuple[Branch, ...] = ()


def groups(tree: LineageBranches) -> List[Group]:
    """The direct line, up to six large side branches, and everyone else who descends from the line as one group."""
    side = [b for b in tree.branches if b.kind == "side"]
    large = [b for b in side if b.people >= LARGE_MIN][:len(BRANCH_COLORS)]
    small = tuple(b for b in side if b not in large)
    twigs = sum(m.part == "twig" for m in tree.members.values())
    out = [Group("line", COLORS["line"], len(tree.line))] if tree.line else []
    out += [Group(b.slug, color, b.people, (b,)) for b, color in zip(large, BRANCH_COLORS)]
    if small or twigs:
        out.append(Group("small", COLORS["small"], twigs + sum(b.people for b in small), small))
    return out


class _Shape:
    """Weights and heights below each person, without recursion, because a line can be long."""

    def __init__(self, tree: LineageBranches, roots: Sequence[str]):
        self.children, self.members = tree.children, tree.members
        self.leaves: Dict[str, int] = {}
        self.people: Dict[str, int] = {}
        self.height: Dict[str, int] = {}
        self.latest: Dict[str, int] = {}
        for root in roots:
            for pid in reversed(tree.subtree(root)):
                kids = self.children.get(pid, ())
                self.leaves[pid] = max(1, sum(self.leaves[c] for c in kids))
                self.people[pid] = 1 + sum(self.people[c] for c in kids)
                self.height[pid] = 1 + max((self.height[c] for c in kids), default=-1)
                self.latest[pid] = max([self.members[pid].year] + [self.latest[c] for c in kids])


def _middle(kids: Sequence[str], weight: Mapping[str, int]) -> List[str]:
    """The heaviest in the middle, the others alternating around it."""
    out: List[str] = []
    for n, pid in enumerate(sorted(kids, key=lambda c: -weight[c])):
        out.insert(len(out) if n % 2 else 0, pid)
    return out


_Places = Dict[str, Tuple[float, float]]        # person -> (angle, radius)


def _spread(shape: _Shape, root: str, a0: float, a1: float, radius: Callable[[int], float], limit: float, start: float,
            step: float, places: _Places, toward: int = 0) -> None:
    """Fan a family out between two angles. Children always stand further out than their parent, and a long chain is
    squeezed instead of growing past `limit`."""
    limit = max(limit, start + 2 * (shape.height[root] + 1))
    step = min(step, (limit - start) / (shape.height[root] + 1))
    todo = [(root, a0, a1, start)]
    while todo:
        pid, low, high, least = todo.pop()
        r = min(max(radius(shape.members[pid].year), least), limit - shape.height[pid] * step)
        places[pid] = ((low + high) / 2, r)
        kids = shape.children.get(pid, ())
        if toward:
            kids = sorted(kids, key=lambda c: (toward * shape.latest[c], c))
        else:
            kids = _middle(kids, shape.leaves)
        total = sum(shape.leaves[c] for c in kids) or 1
        at = low
        for c in kids:
            width = (high - low) * shape.leaves[c] / total
            todo.append((c, at, at + width, r + step))
            at += width


def _draw(tree: LineageBranches, shape: _Shape, places: _Places, center: Point, size: Tuple[float, float], dot: float,
          group: Callable[[str], str], dashed: Callable[[str], bool], scale: float = 1,
          stub: Optional[Curve] = None) -> Drawing:
    cx, cy = center

    def at(angle: float, r: float) -> Point:
        return round(cx + r * math.cos(angle), 2), round(cy + r * math.sin(angle), 2)

    spots: Dict[str, Point] = {}
    taken = set()
    for pid, (angle, r) in places.items():
        spot = at(angle, r)
        while spot in taken:
            spot = (round(spot[0] + dot / 2, 2), spot[1])
        taken.add(spot)
        spots[pid] = spot
    curves = [stub] if stub else []
    dots = []
    for pid, (angle, r) in places.items():
        key = group(pid)
        dots.append(Dot(pid, *spots[pid], round(dot * (1.75 if key == "line" else 1), 2), key))
        parent = tree.members[pid].parent
        if parent in places:
            a, r1 = places[parent]
            bend = r1 + (r - r1) * .55
            width = 7 if key == "line" else max(.8, min(13, .8 * shape.leaves[pid] ** .6))
            curves.append(Curve(pid, (spots[parent], at(a, bend), at(angle, bend), spots[pid]),
                                round(width * scale, 2), key, dashed(pid)))
    curves.sort(key=lambda c: (c.group != "line", -c.width, c.child))
    # The sheet grows when a family needs more room, so nothing is ever cut off.
    left, top, right, bottom = 0.0, 0.0, float(size[0]), float(size[1])
    marks = [(d.x, d.y, d.r + 1) for d in dots]
    marks += [(x, y, c.width / 2 + 1) for c in curves for x, y in c.sample(24)]
    for x, y, r in marks:
        left, top, right, bottom = min(left, x - r), min(top, y - r), max(right, x + r), max(bottom, y + r)
    box = (math.floor(left), math.floor(top), math.ceil(right) - math.floor(left), math.ceil(bottom) - math.floor(top))
    return Drawing(box, (round(cx, 2), round(cy, 2)), dots, curves)


def layout_tree(tree: LineageBranches, width: float, height: float, dot: float, r0: float) -> Optional[Drawing]:
    """The direct line with everyone who descends from it, or None when no direct line is known."""
    line = tree.line
    if not line:
        return None
    members, on_line = tree.members, set(line)
    shape = _Shape(tree, line[:1])
    outer = min(height * .77, width * (.62 if width > 600 else .565))
    cx, cy = width / 2, outer + 34
    bottom = cy + outer * .27
    first = min(members[p].year for p in shape.leaves)
    last = max(members[p].year for p in shape.leaves)
    end = max(last + (last - first) * .05, first + 30)

    def radius(year: float) -> float:
        return r0 + (outer - r0) * ((year - first) / (end - first)) ** .94

    places: _Places = {}
    step, least = min(STEP, (outer - r0) / len(line)), 0.0
    for n, pid in enumerate(line):
        r = min(max(radius(members[pid].year), least), outer - (len(line) - 1 - n) * step)
        places[pid] = (UP, r)
        least = r + step

    # Large branches first: the largest left, the next right, then always the lighter side. Small ones fill up.
    leaving = [(n, c) for n, pid in enumerate(line) for c in tree.children.get(pid, ()) if c not in on_line]
    key_of = {b.root: g.key for g in groups(tree) for b in g.branches if g.key != "small"}
    side: Dict[int, List[Tuple[bool, int, str]]] = {-1: [], 1: []}
    load = {-1: 0, 1: 0}
    for n, c in sorted((x for x in leaving if x[1] in key_of), key=lambda x: (-shape.people[x[1]], x[1])):
        s = -1 if load[-1] <= load[1] else 1
        side[s].append((False, n, c))
        load[s] += shape.leaves[c]
    few = {-1: 0, 1: 0}
    for n, c in sorted((x for x in leaving if x[1] not in key_of), key=lambda x: (x[0], -shape.leaves[x[1]], x[1])):
        s = 1 if few[1] <= few[-1] else -1
        side[s].append((True, n, c))
        few[s] += shape.leaves[c]
    group = {pid: "line" for pid in line}
    for s, found in side.items():
        total = sum(shape.leaves[c] ** .93 for _, _, c in found)
        a = UP + s * SPAN
        # From the outside in: large branches by the point where they leave the trunk, then the small ones.
        for _, n, c in sorted(found):
            b = a - s * (SPAN - GAP) * shape.leaves[c] ** .93 / total
            _spread(shape, c, min(a, b), max(a, b), radius, outer, places[line[n]][1] + 9, STEP, places,
                    s if shape.leaves[c] > 40 else 0)
            for pid in tree.subtree(c):
                group[pid] = key_of.get(c, "small")
            a = b

    doubtful = {b.root for b in tree.branches if b.kind == "side" and b.probable}
    foot = round(cy - places[line[0]][1], 2)
    stub = Curve("", ((round(cx, 2), foot), (round(cx, 2), round(cy + 20, 2)), (round(cx - 3, 2), round(cy + 30, 2)),
                      (round(cx - 3, 2), round(bottom - 6, 2))), 9, "line")
    drawing = _draw(tree, shape, places, (cx, cy), (width, bottom), dot, group.__getitem__,
                    lambda pid: members[pid].prob or pid in doubtful, stub=stub)
    head = cy - places[line[-1]][1]
    for year in range(-(-first // 50) * 50, last + 1, 50):
        r = radius(year)
        y = cy - r - 3
        free = not head - 26 <= y <= head + 6
        drawing.rings.append(Ring(year, round(r, 2), free and (width > 600 or year % 100 == 0), round(cx + 8, 2),
                                  round(y, 2)))
    return drawing


def layout_families(tree: LineageBranches, sizes: Sequence[Tuple[float, float]] = FAMILY_SIZES, dot: float = 3,
                    scale: float = .8) -> List[Drawing]:
    """The largest families without a link to the line, each as a small tree of its own."""
    found = [b for b in tree.branches if b.kind == "unlinked" and b.people >= UNLINKED_MIN][:len(FAMILY_COLORS)]
    out = []
    for n, branch in enumerate(found):
        width, height = sizes[min(n, len(sizes) - 1)]
        shape = _Shape(tree, [branch.root])
        years = [tree.members[p].year for p in shape.leaves]
        first, last = min(years), max(years)
        cx, cy = width / 2, height - 14
        outer = min(height - 24, width * .47)
        inner = 6 + (outer - 6) * .04

        def radius(year: float) -> float:
            return inner + (year - first) / max(1, last - first) * (outer - inner)

        places: _Places = {}
        _spread(shape, branch.root, math.radians(-168), math.radians(-12), radius, outer, inner, 4, places)
        x, y = round(cx, 2), round(cy, 2)
        stub = Curve("", ((x, y - 6), (x, y), (x, y), (x, height - 2)), round(6 * scale, 2), branch.slug)
        out.append(_draw(tree, shape, places, (cx, cy), (width, height), dot, lambda pid: branch.slug,
                         lambda pid: tree.members[pid].prob, scale, stub))
    return out


def layout_clusters(tree: LineageBranches, families: Sequence[Drawing], dot: float = 2.8) -> List[Drawing]:
    """Everyone the other drawings leave out, one cluster of dots for each group of relatives."""
    drawn = {d.id for x in families for d in x.dots}
    found: Dict[str, List[str]] = defaultdict(list)
    for pid, m in tree.members.items():
        if m.part in ("rest", "unlinked") and pid not in drawn:
            top = pid
            while tree.members[top].parent:
                top = tree.members[top].parent or ""
            found[top].append(pid)
    out = []
    pitch = dot * 5.2 / 2.8
    for _, ids in sorted(found.items(), key=lambda x: (-len(x[1]), tree.members[x[0]].year, x[0])):
        ids.sort(key=lambda p: (tree.members[p].year, p))
        r = pitch * math.sqrt(len(ids)) + dot + .2
        spots = [(pitch * math.sqrt(n + .3) * math.cos(n * 2.39996), pitch * math.sqrt(n + .3) * math.sin(n * 2.39996))
                 for n in range(len(ids))]
        size = round(2 * r, 1)
        out.append(Drawing((0, 0, size, size), (round(r, 2), round(r, 2)),
                           [Dot(p, round(r + x, 2), round(r + y, 2), dot, "rest") for p, (x, y) in zip(ids, spots)]))
    return out


def to_json(drawing: Optional[Drawing]) -> Optional[Dict[str, Any]]:
    """The compact form the website reads."""
    if drawing is None:
        return None
    return {
        "box": list(drawing.box), "center": list(drawing.center),
        "dots": [[d.id, d.x, d.y, d.r, d.group] for d in drawing.dots],
        "curves": [[c.group, c.width, int(c.dashed), [v for p in c.points for v in p]] for c in drawing.curves],
        "rings": [[r.year, r.r, int(r.label), r.label_x, r.label_y] for r in drawing.rings],
    }


def drawings(tree: LineageBranches, names: Callable[[Drawing], List[List[Any]]] = lambda _: []) -> Dict[str, Any]:
    """Everything the website draws for one lineage. `names` places the names on the drawing for wide screens."""
    wide = layout_tree(tree, **WIDE)
    families = layout_families(tree)
    found = [b for b in tree.branches if b.kind == "unlinked" and b.people >= UNLINKED_MIN]
    return {
        "wide": dict(to_json(wide) or {}, names=names(wide)) if wide else None,
        "narrow": to_json(layout_tree(tree, **NARROW)),
        "trees": [to_json(x) for x in families],
        "clusters": [to_json(x) for x in layout_clusters(tree, families)],
        "groups": [{"key": g.key, "color": g.color, "people": g.people, "branches": [b.slug for b in g.branches]}
                   for g in groups(tree)],
        "families": [{"key": b.slug, "color": color, "people": b.people} for b, color in zip(found, FAMILY_COLORS)],
    }
