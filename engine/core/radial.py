"""Radial geometry for the fan charts: ring wedges, rotated labels and the checks that keep them legible.

Angles are degrees in page coordinates (y grows downwards), so 0° points right, 90° down and 180° left, and a
growing angle turns clockwise on the page. A wedge spans [a0, a1] between radii r0 and r1 around (cx, cy); a span of
360° is a full ring, and r0 = 0 makes it a disc or a pie slice.

A label is one or more lines set as a block, either along the ring (the text runs across the radius) or across it
(the text runs along the radius), and turned so it never reads upside down. `fit_label` measures each line at final
size and accepts the block only when every corner of every line box, and every edge, stays inside the wedge with a
margin, so the type never runs over a wedge boundary at the minimum size.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Sequence, Tuple

from .chart_text import line_height_mm
from .couple_layout import Text

EPS = 1e-6
Point = Tuple[float, float]
# (text, font, size_pt, style, colour, tracking)
LabelRow = Tuple[str, str, float, str, str, float]


@dataclass
class Wedge:
    """One ring segment of a fan. `color` is a theme token and `tint` the share of that colour over the paper
    (1.0 is the full colour), so any book theme restyles the fan. `labels` are the texts drawn inside it."""

    cx: float
    cy: float
    r0: float
    r1: float
    a0: float
    a1: float
    kind: str                       # centre | person | withheld | repeat | empty | blank
    color: str = "paper-deep"
    tint: float = 1.0
    card: Any = None
    pos: int = 0
    gen: int = 0
    labels: List[Text] = field(default_factory=list)
    dashed: bool = False

    @property
    def span(self) -> float:
        return self.a1 - self.a0

    @property
    def full(self) -> bool:
        return self.span >= 360 - 1e-6

    @property
    def mid(self) -> float:
        return (self.a0 + self.a1) / 2

    def point(self, r: float, a: float) -> Point:
        return polar(self.cx, self.cy, r, a)

    def path(self) -> str:
        """SVG path data in millimetres."""
        f = _f
        cx, cy, r0, r1 = self.cx, self.cy, self.r0, self.r1
        if self.full:
            outer = (f"M{f(cx + r1)},{f(cy)} A{f(r1)},{f(r1)} 0 1 1 {f(cx - r1)},{f(cy)} "
                     f"A{f(r1)},{f(r1)} 0 1 1 {f(cx + r1)},{f(cy)} Z")
            if r0 <= EPS:
                return outer
            return outer + (f" M{f(cx + r0)},{f(cy)} A{f(r0)},{f(r0)} 0 1 0 {f(cx - r0)},{f(cy)} "
                            f"A{f(r0)},{f(r0)} 0 1 0 {f(cx + r0)},{f(cy)} Z")
        large = 1 if self.span > 180 else 0
        x1, y1 = self.point(r1, self.a0)
        x2, y2 = self.point(r1, self.a1)
        if r0 <= EPS:
            return (f"M{f(cx)},{f(cy)} L{f(x1)},{f(y1)} A{f(r1)},{f(r1)} 0 {large} 1 {f(x2)},{f(y2)} Z")
        x3, y3 = self.point(r0, self.a1)
        x4, y4 = self.point(r0, self.a0)
        return (f"M{f(x4)},{f(y4)} L{f(x1)},{f(y1)} A{f(r1)},{f(r1)} 0 {large} 1 {f(x2)},{f(y2)} "
                f"L{f(x3)},{f(y3)} A{f(r0)},{f(r0)} 0 {large} 0 {f(x4)},{f(y4)} Z")


def _f(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


def polar(cx: float, cy: float, r: float, a: float) -> Point:
    rad = math.radians(a)
    return cx + r * math.cos(rad), cy + r * math.sin(rad)


def upright(rotation: float) -> float:
    """The same text direction turned by 180° when needed, so it never reads upside down; in (-90, 90]."""
    r = (rotation + 180) % 360 - 180
    if r > 90 + EPS:
        r -= 180
    elif r <= -90 + EPS:
        r += 180
    return r


def text_polygon(t: Text) -> List[Point]:
    """The four corners of a text's line box after its rotation about the box centre."""
    rot = getattr(t, "rotate", 0.0) or 0.0
    cx, cy = t.x + t.w / 2, t.y + t.h / 2
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    out = []
    for dx, dy in ((-t.w / 2, -t.h / 2), (t.w / 2, -t.h / 2), (t.w / 2, t.h / 2), (-t.w / 2, t.h / 2)):
        out.append((cx + dx * c - dy * s, cy + dx * s + dy * c))
    return out


def polygons_overlap(a: Sequence[Point], b: Sequence[Point], eps: float = 0.01) -> bool:
    """Whether two convex polygons overlap by more than `eps` (separating axis test)."""
    for poly in (a, b):
        n = len(poly)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            nx, ny = y1 - y2, x2 - x1
            length = math.hypot(nx, ny)
            if length < EPS:
                continue
            nx, ny = nx / length, ny / length
            pa = [x * nx + y * ny for x, y in a]
            pb = [x * nx + y * ny for x, y in b]
            if max(pa) <= min(pb) + eps or max(pb) <= min(pa) + eps:
                return False
    return True


def _angle_in(a: float, a0: float, a1: float) -> Optional[float]:
    """The angle `a` expressed inside [a0, a1] (turning by whole circles), or None when it is outside."""
    k = math.floor((a - a0) / 360)
    for cand in (a - 360 * k, a - 360 * (k + 1), a - 360 * (k - 1)):
        if a0 - 1e-7 <= cand <= a1 + 1e-7:
            return cand
    return None


def _segment_min_dist(p: Point, q: Point, c: Point) -> float:
    (x1, y1), (x2, y2), (cx, cy) = p, q, c
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 < EPS else max(0.0, min(1.0, ((cx - x1) * dx + (cy - y1) * dy) / length2))
    return math.hypot(x1 + t * dx - cx, y1 + t * dy - cy)


def sector_contains(w: Wedge, poly: Sequence[Point], pad: float = 0.0) -> bool:
    """Whether a convex polygon lies inside the wedge, `pad` millimetres away from every edge."""
    c = (w.cx, w.cy)
    for x, y in poly:
        r = math.hypot(x - w.cx, y - w.cy)
        if r > w.r1 - pad + 1e-6:
            return False
        if w.full:
            continue
        if r < EPS:
            return False
        a = _angle_in(math.degrees(math.atan2(y - w.cy, x - w.cx)), w.a0, w.a1)
        if a is None:
            return False
        for edge in (a - w.a0, w.a1 - a):
            if edge < 90 and r * math.sin(math.radians(edge)) < pad - 1e-6:
                return False
    if w.r0 > EPS:
        n = len(poly)
        for i in range(n):
            if _segment_min_dist(poly[i], poly[(i + 1) % n], c) < w.r0 + pad - 1e-6:
                return False
    return True


Measure = Callable[[str, str, float, str, float], float]


def block(rows: Sequence[LabelRow], measure: Measure, centre: Point, rotation: float,
          leading: float = 1.12) -> List[Text]:
    """Lines centred on `centre`, stacked in reading order and turned by `rotation` degrees."""
    heights = [line_height_mm(r[2], leading) for r in rows]
    total = sum(heights)
    rad = math.radians(rotation)
    vx, vy = -math.sin(rad), math.cos(rad)      # the block's "down" direction
    out, y = [], -total / 2
    for (text, font, size, style, color, tracking), h in zip(rows, heights):
        w = measure(text, font, size, style, tracking)
        off = y + h / 2
        mx, my = centre[0] + vx * off, centre[1] + vy * off
        out.append(Text(text, mx - w / 2, my - h / 2, w, h, font, size, color, style, tracking, rotate=rotation))
        y += h
    return out


def fit_label(w: Wedge, rows: Sequence[LabelRow], measure: Measure, pad: float,
              orientations: Sequence[str] = ("along", "across")) -> Optional[List[Text]]:
    """The label set inside the wedge in the first orientation that fits, or None. "level" sets it horizontally,
    "along" runs the text across the radius (along the ring), "across" runs it along the radius."""
    if not rows:
        return []
    if w.full and w.r0 <= EPS:
        texts = block(rows, measure, (w.cx, w.cy), 0.0)
        return texts if all(sector_contains(w, text_polygon(t), pad) for t in texts) else None
    mid = w.mid if not w.full else -90.0
    depth = w.r1 - w.r0
    for orientation in orientations:
        rotation = 0.0 if orientation == "level" else upright(mid + 90 if orientation == "along" else mid)
        # Along the ring the arc is longer further out, so try the outer part of the ring too.
        fractions = (0.5, 0.62, 0.38) if orientation == "along" else (0.5,)
        for frac in fractions:
            centre = w.point(w.r0 + depth * frac, mid)
            texts = block(rows, measure, centre, rotation)
            if all(sector_contains(w, text_polygon(t), pad) for t in texts):
                return texts
    return None


def min_span(w: Wedge, rows: Sequence[LabelRow], measure: Measure, pad: float, limit: float = 360.0,
             orientations: Sequence[str] = ("along", "across")) -> Optional[float]:
    """The narrowest angular span (degrees, to 0.1°) in which `rows` fit the ring of `w`, or None above `limit`."""
    probe = Wedge(w.cx, w.cy, w.r0, w.r1, -90.0, -90.0 + limit, w.kind)
    if fit_label(probe, rows, measure, pad, orientations) is None:
        return None
    lo, hi = 0.0, limit
    while hi - lo > 0.1:
        m = (lo + hi) / 2
        probe.a1 = probe.a0 + m
        if fit_label(probe, rows, measure, pad, orientations) is None:
            lo = m
        else:
            hi = m
    return hi


def allocate(weights: Sequence[float], minimums: Sequence[float], total: float) -> Optional[List[float]]:
    """Spans proportional to `weights`, each at least its minimum, summing to `total`; None when the minimums do
    not fit."""
    n = len(weights)
    if n == 0:
        return []
    if sum(minimums) > total + 1e-6:
        return None
    fixed = [False] * n
    spans = [0.0] * n
    while True:
        free_total = total - sum(minimums[i] for i in range(n) if fixed[i])
        free_weight = sum(weights[i] for i in range(n) if not fixed[i])
        changed = False
        for i in range(n):
            if fixed[i]:
                spans[i] = minimums[i]
                continue
            share = free_total * weights[i] / free_weight if free_weight > 0 else free_total / max(
                1, sum(1 for f in fixed if not f))
            if share < minimums[i] - 1e-9:
                fixed[i] = True
                changed = True
            spans[i] = share
        if not changed:
            return spans


__all__ = ["Wedge", "polar", "upright", "text_polygon", "polygons_overlap", "sector_contains", "block", "fit_label",
           "min_span", "allocate"]
