"""Bit-exact parity and invariant tests for chart layout and local server speedups. All people and places are invented."""
from __future__ import annotations

import hashlib
import math
import random
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT, ROOT / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import couple_fixture as fx  # noqa: E402
from engine.core import branch_chart, branch_layout, branch_names, canopy_chart, chart_text, organic_chart  # noqa: E402
from engine.core.branch_layout import Curve  # noqa: E402
from engine.core.branch_names import ANGLES, AT_DOT, LEADER, NEAREST, REACH, REACH_KEY, Ask, Free, Name, _Counts  # noqa: E402
from engine.core.canopy_chart import Block, Room, layout_canopy  # noqa: E402
from engine.core.chart_metrics import CHARS, WIDTHS  # noqa: E402
from engine.core.couple_layout import Box  # noqa: E402
from engine.core.couple_render import chart_html  # noqa: E402
from engine.core.publication_mcp import _Picker  # noqa: E402
from engine.core.publication_selection import SelectionScreen  # noqa: E402
from engine.core.publication_server import start_proof_server  # noqa: E402
from engine.core.publication_upload import HostClient, QuietServer  # noqa: E402
from publication_test_host import LocalHost  # noqa: E402


# Plain reference implementations ---------------------------------------------------------------------------------

def _plain_sample(curve: Curve, n: int):
    a, b, c, d = curve.points
    out = []
    for i in range(n + 1):
        t = i / n
        k = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
        out.append((sum(f * p[0] for f, p in zip(k, (a, b, c, d))), sum(f * p[1] for f, p in zip(k, (a, b, c, d)))))
    return out


def _plain_visible_runs(points, boxes, area, clear):
    runs, run = [], []
    for a, b in points:
        if (not any(o.x - clear < a < o.right + clear and o.y - clear * .3 < b < o.bottom + clear * .3 for o in boxes)
                and area.x <= a <= area.right and area.y <= b <= area.bottom):
            run.append((a, b))
            continue
        if len(run) > 1:
            runs.append(run)
        run = []
    return runs + [run] if len(run) > 1 else runs


def _plain_text_width(text: str, family: str, size_pt: float, style: str = "regular") -> float:
    index = {ch: i for i, ch in enumerate(CHARS)}
    widths = WIDTHS.get((family, style)) or WIDTHS[("Nimbus Sans", style)]
    total = 0
    for ch in text:
        i = index.get(ch)
        w = widths[i] if i is not None else -1
        total += w if w >= 0 else chart_text._FALLBACK_EM * 1000
    return total * size_pt / 1000


def _plain_take_line(free: Free, points, half: float) -> None:
    for (a, b), (c, d) in zip(points, points[1:]):
        n = max(1, math.ceil(math.hypot(c - a, d - b) / free.cell))
        for i in range(n + 1):
            x, y = a + (c - a) * i / n, b + (d - b) * i / n
            free.take(x - half, y - half, x + half, y + half)


def _plain_spots(free: Free, w: float, h: float):
    sums = [[0] * (free.nx + 1)]
    for row in free.taken:
        run, above, out = 0, sums[-1], [0]
        for i, v in enumerate(row):
            run += v
            out.append(above[i + 1] + run)
        sums.append(out)
    di, dj = math.ceil(w / free.cell), math.ceil(h / free.cell)
    return [(free.area.x + i * free.cell, free.area.y + j * free.cell)
            for j in range(free.ny - dj + 1) for i in range(free.nx - di + 1)
            if sums[j + dj][i + di] - sums[j][i + di] - sums[j + dj][i] + sums[j][i] == 0]


def _plain_block_near(block: Block, x: float, y: float, r: float) -> bool:
    dx, dy = x - block.x, y - block.y
    a = max(0.0, abs(dx * block.cos + dy * block.sin) - block.w)
    b = max(0.0, abs(dy * block.cos - dx * block.sin) - block.h)
    return a * a + b * b < r * r


def _plain_block_meets(one: Block, other: Block) -> bool:
    for a, b in ((one, other), (other, one)):
        points = [((x - a.x) * a.cos + (y - a.y) * a.sin, (y - a.y) * a.cos - (x - a.x) * a.sin)
                  for x, y in b.corners()]
        if min(p[0] for p in points) >= a.w or max(p[0] for p in points) <= -a.w or \
                min(p[1] for p in points) >= a.h or max(p[1] for p in points) <= -a.h:
            return False
    return True


def _plain_room_free(area: Box, dots, lines, blocks, block: Block, check_branches: bool) -> bool:
    x0, y0, x1, y1 = block.bounds()
    slack = 1e-6
    if x0 < area.x - slack or y0 < area.y - slack or x1 > area.right + slack or y1 > area.bottom + slack:
        return False
    if any(_plain_block_near(block, *d) for d in dots):
        return False
    if check_branches and any(_plain_block_near(block, *d) for d in lines):
        return False
    if any(_plain_block_meets(block, b) for b in blocks):
        return False
    return True


# Geometry and text parity ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("n", (1, 16, 24, 28, 40))
def test_curve_sample_matches_plain(n):
    rng = random.Random(n)
    for _ in range(15):
        pts = tuple((rng.uniform(-50, 500), rng.uniform(-50, 500)) for _ in range(4))
        curve = Curve("c", pts, 1.5, "g0")
        assert curve.sample(n) == _plain_sample(curve, n)


def test_visible_runs_matches_plain():
    rng = random.Random(7)
    area = Box(10.0, 15.0, 200.0, 120.0)
    boxes = [Box(rng.uniform(0, 210), rng.uniform(0, 140), rng.uniform(4, 25), rng.uniform(2, 10)) for _ in range(35)]
    for _ in range(20):
        pts = [(rng.uniform(0, 220), rng.uniform(0, 145)) for _ in range(60)]
        clear = rng.uniform(0.2, 2.5)
        assert branch_chart.visible_runs(pts, boxes, area, clear) == _plain_visible_runs(pts, boxes, area, clear)


def test_text_width_matches_plain():
    samples = ["", "Camille Vaubrun", "Étienne-François 1842–1910", "≈ 1790 · < 1850 · n° 12",
               "Předkové: Jiří Dvořák", "Unknown glyph ☺ 漢字"]
    for family in (*chart_text.FONT_FAMILIES, "Missing Font"):
        for style in ("regular", "bold", "italic"):
            for size in (7.0, 10.0, 15.5):
                for text in samples:
                    assert chart_text.text_width(text, family, size, style) == _plain_text_width(text, family, size, style)


@pytest.mark.parametrize("seed", range(10))
def test_free_take_line_and_spots_match_plain(seed):
    rng = random.Random(seed)
    area = Box(3.5, -2.0, 60.0, 40.0)
    cell = rng.choice((0.5, 1.25, 2.0))
    got, plain = Free(area, cell), Free(area, cell)
    for _ in range(8):
        pts = [(rng.uniform(-5, 68), rng.uniform(-6, 44)) for _ in range(rng.randint(2, 6))]
        half = rng.uniform(0.1, 2.5)
        got.take_line(pts, half)
        _plain_take_line(plain, pts, half)
    assert got.taken == plain.taken
    assert got.spots(6.0, 4.0) == _plain_spots(plain, 6.0, 4.0)
    for _ in range(30):
        x, y = rng.uniform(-2, 64), rng.uniform(-4, 40)
        box = (x, y, x + rng.uniform(0, 12), y + rng.uniform(0, 8))
        assert got.is_free(*box) == plain.is_free(*box)


@pytest.mark.parametrize("seed", range(10))
def test_canopy_room_and_blocks_match_plain(seed):
    rng = random.Random(seed)
    area = Box(10.0, 10.0, 200.0, 140.0)
    room = Room(area, rng.choice((6.0, 14.0)))
    dots, lines, blocks = [], [], []
    for _ in range(12):
        d = (rng.uniform(12, 205), rng.uniform(12, 145), rng.uniform(0.5, 3.0))
        room.take_point(*d)
        dots.append(d)
    for _ in range(8):
        pts = [(rng.uniform(15, 200), rng.uniform(15, 140)) for _ in range(4)]
        half = rng.uniform(0.3, 1.8)
        room.take_line(pts, half)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / max(.4, half)))
            for i in range(n):
                lines.append((x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n, half))
    for _ in range(15):
        angle = 0.0 if rng.random() < 0.5 else rng.uniform(-math.pi, math.pi)
        b = Block(rng.uniform(20, 190), rng.uniform(20, 130), rng.uniform(2, 15), rng.uniform(1, 5),
                  math.cos(angle), math.sin(angle))
        room.take(b)
        blocks.append(b)
    for _ in range(60):
        angle = 0.0 if rng.random() < 0.4 else rng.uniform(-math.pi, math.pi)
        cand = Block(rng.uniform(5, 215), rng.uniform(5, 155), rng.uniform(2, 18), rng.uniform(1, 6),
                     math.cos(angle), math.sin(angle))
        for check_branches in (True, False):
            assert room.free(cand, check_branches) == _plain_room_free(area, dots, lines, blocks, cand, check_branches)
        assert room.on_a_branch(cand) == any(_plain_block_near(cand, *d) for d in lines)
        for existing in blocks:
            assert cand.meets(existing) == _plain_block_meets(cand, existing)


# Canopy _draw base reuse invariant -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con, fx.person_id(con, "fr", "A")
    con.close()


def test_canopy_draw_reuses_branch_drawing_across_shrink_steps(fr, monkeypatch):
    """When years are left out, trying smaller shrink steps reuses the branch/frame canvas instead of redrawing it."""
    _, con, person = fr
    # Force years_left_out > 0 so _draw tries all four shrink steps (1.0, 0.9, 0.8, 0.7).
    orig_ancestors = canopy_chart._Canvas.ancestors

    def mark_missing_year(self):
        orig_ancestors(self)
        self.years_left_out += 1

    monkeypatch.setattr(canopy_chart._Canvas, "ancestors", mark_missing_year)
    calls = []
    orig_draw_branches = canopy_chart._Canvas.draw_branches

    def spied_branches(self):
        calls.append(self.signs)
        return orig_draw_branches(self)

    monkeypatch.setattr(canopy_chart._Canvas, "draw_branches", spied_branches)
    sheet = layout_canopy(con, person, layout="poster", generations=3, descendants=1)
    assert sheet.generations == 3
    assert calls == [False], f"expected draw_branches once across shrink steps, got {len(calls)}"


def test_canopy_draw_reuses_branch_drawing_for_rough_years_too(fr, monkeypatch):
    _, con, person = fr
    con.execute("UPDATE person_computed SET birth_precision='approx', death_precision='before'")
    try:
        orig_ancestors = canopy_chart._Canvas.ancestors

        def mark_missing_year(self):
            orig_ancestors(self)
            self.years_left_out += 1

        monkeypatch.setattr(canopy_chart._Canvas, "ancestors", mark_missing_year)
        calls = []
        orig_draw_branches = canopy_chart._Canvas.draw_branches

        def spied_branches(self):
            calls.append(self.signs)
            return orig_draw_branches(self)

        monkeypatch.setattr(canopy_chart._Canvas, "draw_branches", spied_branches)
        sheet = layout_canopy(con, person, layout="poster", generations=3, descendants=1)
        assert sheet.generations == 3
        # One base canvas for plain words (False) and one for signs (True), reused across all four shrink steps.
        assert calls == [False, True], f"expected one build per signs mode, got {calls}"
    finally:
        con.rollback()


def test_organic_attempts_reuse_free_grid_for_same_spread(fr, monkeypatch):
    _, con, person = fr
    family, _ = organic_chart._Selection(con, "couple", person, None, "wings", 3, 1, None, "private").family(3, 1)
    fmt = organic_chart.PLATE_FORMATS["poster"]
    built = []
    orig_free = organic_chart._Attempt.free

    def spy_free(self, cell, margin):
        built.append((self.tune.fan, self.tune.fan_even, self.tune.wing, self.tune.wing_even))
        return orig_free(self, cell, margin)

    monkeypatch.setattr(organic_chart._Attempt, "free", spy_free)
    monkeypatch.setattr(organic_chart.branch_names, "place", lambda *a, **k: [])
    # _fit runs all 21 tunes (only 5 unique spreads) when patient=True and every attempt leaves names unnamed.
    assert organic_chart._fit(family, fmt, None, "wings", patient=True) is None
    assert len(built) == 5


# Independent plain reference for branch_names.place --------------------------------------------------------------

def _plain_gap(x: float, y: float, w: float, h: float, a: float, b: float) -> float:
    return math.hypot(max(x - a, 0, a - x - w), max(y - b, 0, b - y - h))


def _plain_from_line(x: float, y: float, a: float, b: float, c: float, d: float) -> float:
    dx, dy = c - a, d - b
    t = max(0.0, min(1.0, ((x - a) * dx + (y - b) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(x - a - t * dx, y - b - t * dy)


def _plain_place(wanted, fixed, dots, measure, leading, base, key, reach=REACH, retry=False, branches=(), reserved=()):
    """Standalone reference copy of the original branch_names.place search."""
    lh = leading(base)
    margin, step = .08 * lh, fixed.cell * 2
    names = _Counts(fixed.area, fixed.cell)
    widest = max((measure(line, max(base, key), a.key) for a in wanted for t in a.texts for line in t), default=0)
    around = {}
    for a in wanted:
        far = (REACH_KEY if a.key else reach) * lh + widest + 2 * leading(max(base, key))
        around[a.id] = [d for d in dots if d[0] != a.id and abs(d[1] - a.x) < far and abs(d[2] - a.y) < far]
    bounds = []
    for line in branches if wanted else ():
        xs, ys = zip(*line)
        bounds.append((min(xs), max(xs), min(ys), max(ys), line))
    near = {}
    for a in wanted if branches else ():
        far = ((REACH_KEY if a.key else reach) + 1) * lh + a.r
        near[a.id] = [(p, q) for left, right, top, bottom, line in bounds
                      if left < a.x + far and right > a.x - far and top < a.y + far and bottom > a.y - far
                      if min(math.dist((a.x, a.y), line[0]), math.dist((a.x, a.y), line[-1])) > .01
                      for p, q in zip(line, line[1:])
                      if min(p[0], q[0]) < a.x + far and max(p[0], q[0]) > a.x - far
                      and min(p[1], q[1]) < a.y + far and max(p[1], q[1]) > a.y - far]

    def along(a, px, py):
        n = max(1, math.ceil(math.hypot(px - a.x, py - a.y) / fixed.cell * 2))
        return [(a.x + (px - a.x) * i / n, a.y + (py - a.y) * i / n) for i in range(n + 1)]

    def clear(a, px, py):
        return (all(_plain_from_line(d[1], d[2], a.x, a.y, px, py) > d[3] + margin for d in around[a.id])
                and all(names.is_free(x, y, x, y) for x, y in along(a, px, py)))

    def search(a, text, size, limit):
        wide = [measure(line, size, a.key and n == 0) for n, line in enumerate(text)]
        w, h = max(wide), leading(size) * len(text)
        best = None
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
                    mine = _plain_gap(x, y, w, h, a.x, a.y)
                    if any(_plain_gap(x, y, w, h, d[1], d[2]) < mine for d in around[a.id]):
                        continue
                if dist > LEADER * lh and not clear(a, px, py):
                    continue
                if branches and dist > LEADER * lh and (
                        any(_plain_gap(x, y, w, h, d[1], d[2]) < AT_DOT * lh for d in around[a.id])
                        or any(branch_names._cross((a.x, a.y), (px, py), p, q) for p, q in near[a.id])):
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

    def mark(name, by):
        b = name.box
        names.add([(b.x - margin, b.y - margin, b.right + margin, b.bottom + margin)]
                  + ([(x, y, x, y) for x, y in along(name.ask, *name.leader)] if name.leader else []), by)

    for name in reserved:
        mark(name, 1)
    placed = {}
    for a in wanted:
        far = (REACH_KEY if a.key else reach) * lh
        name = (search(a, a.texts[-1], key, far) if a.rank == 0 and key > base else None) or search(a, a.texts[-1], base, far)
        if name:
            placed[a.id] = name
            mark(name, 1)
    for a in wanted:
        old = placed.get(a.id)
        if old is None:
            continue
        options = [(t, s) for s in ((key, base) if a.key and key > base else (base,)) for t in a.texts]
        options = options[:options.index((a.texts[-1], old.size))]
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


@pytest.mark.parametrize("seed", range(6))
def test_place_matches_plain_reference(seed):
    rng = random.Random(seed)
    area = Box(5.0, 5.0, 120.0, 80.0)
    fixed = Free(area, 0.75)
    branches = []
    for _ in range(5):
        pts = [(rng.uniform(12, 118), rng.uniform(12, 78)) for _ in range(4)]
        fixed.take_line(pts, 0.6)
        branches.append(pts)
    dots = []
    asks = []
    for i in range(18):
        x, y, r = rng.uniform(15, 115), rng.uniform(15, 75), rng.uniform(0.9, 1.8)
        fixed.take(x - r - 0.3, y - r - 0.3, x + r + 0.3, y + r + 0.3)
        dots.append((f"n{i}", x, y, r, "g0"))
        rank = i % 4
        texts = [(f"Anne-Marie Name{i}", "1840–1910"), (f"Anne Name{i}", "1840"), (f"N{i}",)]
        asks.append(Ask(f"n{i}", x, y, r, "g0", rank, texts))
    measure = lambda text, size, bold: len(text) * size * (0.19 if bold else 0.17)
    leading = lambda size: size * 0.36
    got = branch_names.place(asks, fixed, dots, measure, leading, 7.0, 9.0, reach=4.5, retry=True, branches=branches)
    ref = _plain_place(asks, fixed, dots, measure, leading, 7.0, 9.0, reach=4.5, retry=True, branches=branches)
    assert got == ref


def test_organic_sheet_matches_plain_place(fr, monkeypatch):
    _, con, person = fr
    got = chart_html(organic_chart.layout_organic(con, "couple", person, "time", layout="page"))
    monkeypatch.setattr(organic_chart.branch_names, "place", _plain_place)
    ref = chart_html(organic_chart.layout_organic(con, "couple", person, "time", layout="page"))
    assert got == ref


def test_canopy_rough_sheet_matches_golden_hash(fr):
    """Golden HTML digest recorded on origin/main before canopy layout and Room optimizations."""
    _, con, person = fr
    con.execute("UPDATE person_computed SET birth_precision='approx', death_precision='before'")
    try:
        sheet = layout_canopy(con, person, layout="page", descendants=2)
    finally:
        con.rollback()
    assert hashlib.sha256(chart_html(sheet).encode()).hexdigest() == \
        "8dba2c0db803563752e21fc0acdf3d6e52d44194f0bb1b6bdd0b0e75d4e8ee36"


# Local HTTP server poll_interval invariant -----------------------------------------------------------------------

def test_local_http_servers_use_short_poll_interval(tmp_path):
    """All five local loopback servers pass a short poll_interval to serve_forever so shutdown does not stall."""
    intervals = []
    real_serve = ThreadingHTTPServer.serve_forever

    def spy_serve(self, poll_interval=0.5):
        intervals.append(poll_interval)
        return real_serve(self, poll_interval=poll_interval)

    with patch.object(ThreadingHTTPServer, "serve_forever", spy_serve):
        host = LocalHost()
        try:
            picker = _Picker(tmp_path)
            picker.stop()

            source = {"kind": "gedcom", "root": tmp_path, "gedcom": "f.ged", "people": {}, "families": {},
                      "chapters": [], "media": [], "manifest": {}, "focus": None}
            screen = SelectionScreen(source, "127.0.0.1", "d_1", tmp_path / "screen")
            screen.stop()

            proof = start_proof_server(tmp_path)
            proof.stop()

            import urllib.request
            client = HostClient(host.url(), store_dir=tmp_path / "tokens")
            client.sign_in(open_url=lambda url: urllib.request.urlopen(url, timeout=10).read(), timeout=10)
        finally:
            host.stop()

    assert len(intervals) == 5
    assert all(0 < val <= 0.05 for val in intervals), intervals
