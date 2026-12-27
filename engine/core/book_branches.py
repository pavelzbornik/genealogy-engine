"""The "Family branches" page of a printed book and the "Who is who" list after it.

The tree with names at its dots, a table of its branches with page references, and the families without a proven link.
The list has every parent with their children in the order they stand on the tree. Positions, colours, counts and names
come from `branch_layout`, `branches` and `branch_names`, as on the website and the printed chart.
"""
from __future__ import annotations

import html
import math
from dataclasses import dataclass, field
from typing import AbstractSet, Callable, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from . import branch_names
from .branch_chart import _distance, _thin, people, strings
from .branch_layout import FAMILY_COLORS, Drawing, groups, layout_families, layout_tree
from .branch_names import Free as _Free
from .branches import Branch, Inputs, LineageBranches, Person, derive, protected_years
from .chart_text import ellipsize, family_for, line_height_mm, width_mm
from .couple_layout import Box
from .couple_render import _mix

TEXT: Dict[str, Dict[str, str]] = {
    "en": {
        "heading": "Family branches", "page": "p.", "line": "Direct line", "line_general": "Main line",
        "small": "Smaller branches",
        "intro": "Each dot is one person born with the family name, {n} in all.",
        "trunk": "The dark trunk is the direct line.", "trunk_general": "The dark trunk is the main line.",
        "dashed": "A dashed start means the link is only probable.",
    },
    "cs": {
        "heading": "Větve rodu", "page": "str.", "line": "Přímá linie", "line_general": "Hlavní linie",
        "small": "Menší větve",
        "intro": "Každá tečka je jeden člověk, který se narodil s příjmením rodu. Celkem {n}.",
        "trunk": "Tmavý kmen je přímá linie.", "trunk_general": "Tmavý kmen je hlavní linie.",
        "dashed": "Čárkovaný začátek znamená, že vazba je jen pravděpodobná.",
    },
    "fr": {
        "heading": "Les branches de la famille", "page": "p.", "line": "Lignée directe",
        "line_general": "Lignée principale", "small": "Petites branches",
        "intro": "Chaque point est une personne née avec le nom de la famille, {n} en tout.",
        "trunk": "Le tronc foncé est la lignée directe.", "trunk_general": "Le tronc foncé est la lignée principale.",
        "dashed": "Un départ en pointillé signifie que le lien est seulement probable.",
    },
}

LABEL_PT, NOTE_PT, NAME_PT = 9.5, 7.5, 7.0


@dataclass
class BranchRow:
    key: str                    # the group in the drawing: line, small or the branch's slug
    color: str
    name: str
    people: int
    years: str = ""
    href: str = ""              # empty when the book prints nothing about the branch
    probable: bool = False


@dataclass
class BranchPage:
    tree: LineageBranches
    line: Optional[BranchRow]
    rows: List[BranchRow]
    families: List[BranchRow]
    rest: int                   # people in groups too small to draw
    general: bool
    people: Mapping[str, Person] = field(default_factory=dict)
    hidden: AbstractSet[str] = frozenset()                  # people whose birth year stays out
    printed: AbstractSet[str] = frozenset()                 # people with an entry in the book

    @property
    def line_people(self) -> int:
        return self.line.people if self.line else 0


def _families(tree: LineageBranches) -> List[Drawing]:
    return layout_families(tree, [(150, 92)], dot=1.7, scale=.6)


def branch_page(inputs: Inputs, lineage: str, withheld: Collection[str], general: bool,
                href: Callable[[Branch], str], line_href: Callable[[Sequence[str]], str],
                title: Callable[[Branch], str], locale: str,
                printed: AbstractSet[str] = frozenset()) -> Optional[BranchPage]:
    """The page of one lineage without the withheld people and their descendants; None when it is too small for one."""
    hidden = protected_years(inputs) | set(withheld)
    tree = derive(inputs, exclude=withheld, hide_year=hidden).get(lineage)
    if tree is None or not tree.fills_a_page:
        return None
    t = TEXT.get(locale, TEXT["en"])

    def span(ids: Sequence[str]) -> str:
        years = [tree.members[p].year for p in ids if not tree.members[p].estimated]
        return "" if not years else str(min(years)) if min(years) == max(years) else \
            f"{min(years)}–{max(years)}" if str(max(years))[0].isdigit() else f"{min(years)}\u00a0– {max(years)}"

    def row(branch: Branch, color: str) -> BranchRow:
        return BranchRow(branch.slug, color, title(branch), branch.people, span(tree.subtree(branch.root)),
                         href(branch), branch.probable)

    line, rows = None, []
    for g in groups(tree):
        if g.key == "line":
            line = BranchRow("line", g.color, t["line_general" if general else "line"], g.people, span(tree.line),
                             line_href(tree.line))
        elif g.key == "small":
            ids = [p for b in g.branches for p in tree.subtree(b.root)]
            ids += [p for p, m in tree.members.items() if m.part == "twig"]
            rows.append(BranchRow("small", g.color, t["small"], g.people, span(ids)))
        else:
            rows.append(row(g.branches[0], g.color))
    by_slug = {b.slug: b for b in tree.branches}
    found = [by_slug[d.dots[0].group] for d in _families(tree)]
    families = [row(b, color) for b, color in zip(found, FAMILY_COLORS)]
    linked = len(tree.subtree(tree.line[0])) if tree.line else 0
    return BranchPage(tree, line, rows, families, tree.total - linked - sum(f.people for f in families),
                      general,
                      {pid: inputs.people[pid] for pid in tree.members}, hidden, printed)


def _svg(drawing: Drawing, colors: Mapping[str, str], paper: str, width: float, height: float) -> str:
    rings = "".join(
        f'<path d="M{drawing.center[0] - r.r * math.sin(math.radians(112)):.1f} '
        f'{drawing.center[1] - r.r * math.cos(math.radians(112)):.1f}A{r.r} {r.r} 0 1 1 '
        f'{drawing.center[0] + r.r * math.sin(math.radians(112)):.1f} '
        f'{drawing.center[1] - r.r * math.cos(math.radians(112)):.1f}" stroke="{_mix("#000000", paper, .13)}" '
        'stroke-width=".7"/>' for r in drawing.rings)
    curves = "".join(
        f'<path d="M{a[0]} {a[1]}C{b[0]} {b[1]} {c[0]} {c[1]} {d[0]} {d[1]}" stroke="{_mix(colors[k.group], paper, .6)}" '
        f'stroke-width="{k.width}"' + (f' stroke-dasharray="{k.width + 2:.1f} {k.width * .4 + 3:.1f}"' if k.dashed else "")
        + "/>" for k in drawing.curves for a, b, c, d in [k.points])
    dots = "".join(f'<circle cx="{d.x}" cy="{d.y}" r="{d.r}" fill="{colors[d.group]}"/>' for d in drawing.dots)
    box = " ".join(str(v) for v in drawing.box)
    return (f'<svg viewBox="{box}" style="width:{width:.2f}mm;height:{height:.2f}mm" aria-hidden="true">'
            f'<g fill="none">{rings}{curves}</g><g stroke="{paper}" stroke-width=".5">{dots}</g></svg>')


def _reference(row: BranchRow, t: Mapping[str, str]) -> str:
    return f'<a class="br-page" href="{html.escape(row.href)}">{t["page"]} </a>' if row.href else ""


def _drawing(page: BranchPage, width: float, height: float) -> Optional[Drawing]:
    unit = 700 if width > 100 else 358
    return layout_tree(page.tree, unit, max(unit * .5, (height / width * unit - 34) / .978), 2.5 if unit == 700 else 2,
                       20 if unit == 700 else 14) if page.line else None


def _names(placed: Sequence[branch_names.Name], colors: Mapping[str, str], width: float, high: float) -> str:
    leaders, out = [], []
    for name in placed:
        color = _mix(colors[name.ask.group], "#000000", .6)
        for text, x, y, bold in name.lines:
            out.append(f'<span class="br-name" style="left:{x:.2f}mm;top:{y:.2f}mm;color:{color}'
                       f'{";font-weight:700" if bold else ""}">{html.escape(text)}</span>')
        if name.leader:
            leaders.append(f'<path d="M{name.ask.x:.2f} {name.ask.y:.2f}L{name.leader[0]:.2f} {name.leader[1]:.2f}" '
                           f'stroke="{color}"/>')
    if leaders:
        out.insert(0, f'<svg class="br-leaders" viewBox="0 0 {width:.2f} {high:.2f}" style="width:{width:.2f}mm;'
                      f'height:{high:.2f}mm" fill="none" stroke-width=".16" aria-hidden="true">{"".join(leaders)}</svg>')
    return "".join(out)


def _tree(page: BranchPage, drawing: Optional[Drawing], css: Mapping[str, str], t: Mapping[str, str],
          c: Mapping[str, str], width: float) -> str:
    """The drawing with a label at each large branch where there is room; the table below names them all."""
    if drawing is None or page.line is None:
        return ""
    paper = css.get("--paper", "#FBF9F5")
    bx, by, bw, bh = drawing.box
    scale = width / bw
    high = bh * scale
    colors = {r.key: r.color for r in [page.line, *page.rows]}
    free = _Free(Box(0, 0, width, high), 1)
    margin = 1.0
    for curve in drawing.curves:
        half = curve.width * scale / 2 + margin
        for x, y in curve.sample(40):
            x, y = (x - bx) * scale, (y - by) * scale
            free.take(x - half, y - half, x + half, y + half)
    found: Dict[str, List[Tuple[float, float]]] = {}
    for d in drawing.dots:
        x, y, r = (d.x - bx) * scale, (d.y - by) * scale, d.r * scale + margin
        free.take(x - r, y - r, x + r, y + r)
        found.setdefault(d.group, []).append((x, y))

    out = []
    serif, sans = family_for(css.get("--serif", "P052")), family_for(css.get("--sans", "Nimbus Sans"))
    lh = line_height_mm(NAME_PT, 1.0)
    pad = .08 * lh
    dots = [(d.id, (d.x - bx) * scale, (d.y - by) * scale, d.r * scale, d.group) for d in drawing.dots]
    space = _Free(free.area, lh / 8)
    for _, x, y, r, _ in dots:
        space.take(x - r - pad, y - r - pad, x + r + pad, y + r + pad)
    for curve in drawing.curves:
        space.take_line([((x - bx) * scale, (y - by) * scale) for x, y in curve.sample(40)],
                        curve.width * scale / 2 + pad)
    wanted = branch_names.asks(page.tree, page.people, dots, page.hidden, ())

    def place(asks, grid, retry=False, reserved=()):
        return branch_names.place(asks, grid, dots,
                                  lambda text, size, bold: width_mm(text, sans, size, "bold" if bold else "regular"),
                                  lambda size: line_height_mm(size, 1.0), NAME_PT, NAME_PT, retry=retry, reserved=reserved)

    # Reserve the main line before the branch headings and years. Its paper-backed labels may cover a curve,
    # but never another dot. Other names must fit between the curves.
    trunk = [a for a in wanted if a.rank == 0]
    main = place(trunk, space)
    if len(main) < len(trunk):
        clear = _Free(free.area, lh / 8)
        for _, x, y, r, _ in dots:
            clear.take(x - r - pad, y - r - pad, x + r + pad, y + r + pad)
        for ask in trunk:
            person = page.people[ask.id]
            born, _ = branch_names.years(person, page.hidden)
            if born is not None:
                ask.texts.append((branch_names.first_name(person), str(born)))
        fallback = place(trunk, clear, retry=True)
        if len(fallback) > len(main):
            main = fallback
    for name in main:
        b = name.box
        free.take(b.x - pad, b.y - pad, b.right + pad, b.bottom + pad)
        if name.leader:
            free.take_line([(name.ask.x, name.ask.y), name.leader], pad)
    name_h, note_h = line_height_mm(LABEL_PT), line_height_mm(NOTE_PT)
    for row in page.rows:
        if row.key == "small":
            continue
        name = ellipsize(row.name, serif, LABEL_PT, width * .32)
        note = people(row.people, c)
        w = 1.5 + max(width_mm(name, serif, LABEL_PT),
                      width_mm(note + (f' · {t["page"]} 000' if row.href else ""), sans, NOTE_PT))
        h = name_h + note_h
        own = _thin(found[row.key])
        others = [p for key, dots in found.items() if key not in (row.key, "line") for p in _thin(dots)]
        mx, my = (sum(p[k] for p in own) / len(own) for k in (0, 1))
        spots = sorted((_distance(x, y, w, h, own) + .08 * math.hypot(x + w / 2 - mx, y + h / 2 - my), x, y)
                       for x, y in free.spots(w, h))
        spot = next((s for s in spots if not others or _distance(s[1], s[2], w, h, own)
                     <= _distance(s[1], s[2], w, h, others)), None)
        if spot is None:
            continue
        _, x, y = spot
        free.take(x - margin, y - margin, x + w + margin, y + h + margin)
        space.take(x - pad, y - pad, x + w + pad, y + h + pad)
        out.append(f'<div class="br-label" style="left:{x:.2f}mm;top:{y:.2f}mm;width:{w:.2f}mm;height:{h:.2f}mm">'
                   f'<b style="color:{_mix(row.color, "#000000", .72)}">{html.escape(name)}</b>'
                   f'<span>{note}{" · " if row.href else ""}{_reference(row, t)}</span></div>')
    year_h = line_height_mm(7)
    for ring in drawing.rings:
        w = width_mm(str(ring.year), sans, 7) + .3
        x, y = (ring.label_x - bx) * scale + .4, (ring.label_y - by) * scale - year_h * .8
        if ring.label and free.is_free(x, y, x + w, y + year_h):
            space.take(x - pad, y - pad, x + w + pad, y + year_h + pad)
            out.append(f'<span class="br-year" style="left:{x:.2f}mm;top:{y:.2f}mm">{ring.year}</span>')
    out.append(_names(main + place([a for a in wanted if a.rank], space, reserved=main), colors, width, high))
    return (f'<div class="br-tree" style="width:{width:.2f}mm;height:{high:.2f}mm">'
            f'{_svg(drawing, colors, paper, width, high)}{"".join(out)}</div>')


def _who(page: BranchPage, drawings: Sequence[Drawing], c: Mapping[str, str]) -> str:
    """Every parent with their children in the order they stand on the tree, linked to the entries the book prints."""
    rows = {r.key: r for r in [page.line, *page.rows, *page.families] if r}
    titles = dict({key: r.name for key, r in rows.items()}, small=c["small_title"], rest=c["rest_title"])

    def person(pid: str, bold: bool, place: bool) -> str:
        p = page.people[pid]
        name = html.escape(branch_names.given_names(p))
        if pid in page.printed:
            name = f'<a href="#p-{html.escape(pid)}">{name}</a>'
        rest = (branch_names.full_line if place else branch_names.life)(p, page.hidden)
        return (f"<b>{name}</b>" if bold else name) + (f" {html.escape(rest)}" if rest else "")

    out = []
    for section in branch_names.who_is_who(page.tree, drawings, {key: r.color for key, r in rows.items()}):
        color = _mix(section.color, "#000000", .72) if section.color.startswith("#") else f"var(--{section.color})"
        out.append(f'<h3 class="br-h3" style="color:{color}">{html.escape(titles[section.key])}</h3>')
        parents = {h.parent for h in section.households} | set(page.tree.line)
        for house in section.households:
            out.append(f'<p class="br-parent">{person(house.parent, True, True)}</p><p class="br-children">'
                       + ", ".join(person(x, x in parents, False) for x in house.children) + "</p>")
        if section.singles:
            out.append('<p class="br-children">' + ", ".join(person(x, False, False) for x in section.singles) + "</p>")
    return (f'<section class="overview-sec" id="sec-who"><h2 class="sec-h2">{c["who"]}</h2>'
            f'<p class="prose-p">{c["who_caption"]}</p><div class="br-who">{"".join(out)}</div></section>')


def render(page: BranchPage, css: Mapping[str, str], locale: str, mobile: bool) -> str:
    t, c = TEXT.get(locale, TEXT["en"]), strings(locale)
    paper = css.get("--paper", "#FBF9F5")
    width, columns = (88.0, 2) if mobile else (174.0, 3)
    rows = [r for r in [page.line, *page.rows] if r]
    drawings = _families(page.tree)
    cell = (width - 6 * (columns - 1)) / columns
    family_h = cell * 92 / 150
    # What the tree leaves for the rest of the page, so that everything stands on one A4 sheet.
    family_rows = math.ceil(len(page.families) / columns)
    used = 44 + 6.4 * len(rows) + (14 if family_rows else 0) + family_rows * (family_h + 13)
    if not mobile and page.line and used + 90 > 255 and family_rows > 1:
        # Even the shortest tree would overflow. Shrink the miniatures and allow for the closing note.
        family_h = 19
        used = 50 + 6.8 * len(rows) + 14 + family_rows * (family_h + 13)
    drawing = _drawing(page, width, 84 if mobile else min(142, max(90, 255 - used)))
    tree = _tree(page, drawing, css, t, c, width)

    intro = [t["intro"].format(n=people(page.tree.total, c))]
    if page.line:
        intro.append(t["trunk_general" if page.general else "trunk"])
    if any(m.prob for m in page.tree.members.values()):
        intro.append(t["dashed"])

    def count(row: BranchRow) -> str:
        n = people(row.people, c)
        return c["probable"].format(n=n) if row.probable else n

    table = "".join(
        f'<tr><td><i style="background:{r.color}"></i>{html.escape(r.name)}</td><td>{r.years}</td><td>{count(r)}</td>'
        f"<td>{_reference(r, t)}</td></tr>" for r in rows)
    families = "".join(
        f'<div class="br-family">{_svg(d, {d.dots[0].group: r.color}, paper, cell, family_h)}'
        f'<b style="color:{_mix(r.color, "#000000", .72)}">{html.escape(r.name)}</b>'
        f'<span>{people(r.people, c)}{" · " if r.href else ""}{_reference(r, t)}</span></div>'
        for d, r in zip(drawings, page.families))
    rest = c["rest" if page.families else "rest_alone"].format(n=people(page.rest, c)) if page.rest else ""
    notes = " · ".join(x for x in (rest, c["shared"]) if x)
    return (
        '<section class="overview-sec" id="sec-branches">'
        f'<h2 class="sec-h2">{t["heading"]}</h2><p class="prose-p">{" ".join(intro)}</p>{tree}'
        + (f'<table class="br-table">{table}</table>' if table else "")
        + (f'<h3 class="br-h3">{c["families"]}</h3><div class="br-families">{families}</div>' if families else "")
        + (f'<p class="br-note">{notes}</p>' if notes else "")
        + "</section>" + _who(page, [*([drawing] if drawing else []), *drawings], c))


def heading(locale: str) -> str:
    return TEXT.get(locale, TEXT["en"])["heading"]


BRANCH_CSS = """
  #sec-branches { break-before: page; }
  .br-tree { position: relative; margin: 1mm 0 2mm; break-inside: avoid; }
  .br-tree svg, .br-family svg { display: block; }
  .br-label { position: absolute; text-align: center; line-height: 1.18; white-space: nowrap; }
  .br-label b, .br-family b { display: block; font: 400 9.5pt/1.18 var(--serif); }
  .br-label span, .br-family span { display: block; font: 7.5pt/1.18 var(--sans); color: var(--ink-soft); }
  .br-year { position: absolute; font: 7pt/1.18 var(--sans); color: var(--ink-faint); }
  .br-name { position: absolute; font: 7pt/1 var(--sans); white-space: nowrap; background: var(--paper); }
  .br-tree svg.br-leaders { position: absolute; left: 0; top: 0; }
  .br-page { white-space: nowrap; }
  .br-page::after { content: target-counter(attr(href url), page); }
  .br-table { width: 100%; border-collapse: collapse; font-size: 9.5pt; line-height: 1.25; }
  .br-table tr { break-inside: avoid; }
  .br-table td { border-top: .5pt solid var(--line); padding: 1.2mm 2mm 1.2mm 0; vertical-align: baseline; }
  .br-table td:nth-child(n+2) { white-space: nowrap; color: var(--ink-soft); }
  .br-table td:last-child { text-align: right; padding-right: 0; }
  .br-table i { display: inline-block; width: 2.4mm; height: 2.4mm; border-radius: 50%; margin-right: 2mm; }
  .br-h3 { font-size: 12pt; font-weight: 400; margin: 4mm 0 2mm; break-after: avoid; }
  .br-families { display: flex; flex-wrap: wrap; gap: 2mm 6mm; }
  .br-family { text-align: center; break-inside: avoid; width: %s; }
  #sec-who { break-before: page; }
  .br-who { columns: %c; column-gap: 6mm; font: 8pt/1.3 var(--sans); }
  .br-who .br-h3:first-child { margin-top: 0; }
  .br-who p { margin: 0; text-align: left; text-indent: 0; hyphens: none; }
  .br-who .br-parent { break-after: avoid; padding-left: 2.5mm; text-indent: -2.5mm; margin-top: 1mm; }
  .br-who .br-children { padding-left: 2.5mm; color: var(--ink-soft); }
  .br-who a { color: inherit; text-decoration: none; }
  .br-note { font: 8pt/1.3 var(--sans); color: var(--ink-soft); margin: 2mm 0 0; }
"""


def css(mobile: bool) -> str:
    phone = "  .br-table td:first-child { width: 40%; }\n  .br-table td:nth-child(3) { white-space: normal; }\n"
    return BRANCH_CSS.replace("%s", "41mm" if mobile else "54mm").replace("%c", "1" if mobile else "3") + (phone if mobile else "")
