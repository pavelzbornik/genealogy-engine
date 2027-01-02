"""Family groups for the printed register. Work only with published biographies."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from html import escape
from itertools import groupby
from typing import NamedTuple

from . import book_register
from .book_model import strings_for


class Labels(NamedTuple):
    focus: str
    grandparents: str
    siblings: str
    children: str
    partner: str
    guide: str
    sources: str
    page: str
    ancestors: str
    descendants: str
    younger: str
    grandchildren: str
    down: str


_COPY = {
    "fr": Labels("Dans la lignée", "Grands-parents", "Fratrie", "Enfants", "Union",
           "Suivez les traits vers les parents. Une flèche relie deux mentions de la même personne. "
           "Pour changer de page, suivez le renvoi.", "Actes par personne", "p.",
           "G1 désigne la personne de départ, G2 ses parents et G3 ses grands-parents.",
           "Chaque arbre commence à la génération 1 (G1).",
           "G0 désigne les enfants de la personne de départ.", "Petits-enfants",
           "Suivez les traits depuis les parents vers les enfants, à droite ou en dessous. Le numéro de page indique où la branche continue."),
    "cs": Labels("Výchozí osoba", "Prarodiče", "Sourozenci", "Děti", "Partnerství",
           "Čáry vedou k rodičům. Šipka spojuje dva výskyty téže osoby. "
           "Na další stranu vás odkáže číslo stránky.", "Prameny podle osob", "str.",
           "G1 označuje výchozí osobu, G2 její rodiče a G3 prarodiče.",
           "Každý strom začíná první generací (G1).",
           "G0 označuje děti výchozí osoby.", "Vnoučata",
           "Od rodičů vedou čáry k dětem vpravo nebo níže. Číslo stránky ukazuje, kde větev pokračuje."),
    "en": Labels("Family member", "Grandparents", "Siblings", "Children", "Partner",
           "Follow the lines to the parents. An arrow connects two appearances of the same person. "
           "A page number points to a different page.", "Sources by person", "p.",
           "G1 marks the starting person, G2 their parents and G3 their grandparents.",
           "Each tree starts with a founder in generation 1 (G1).",
           "G0 marks the starting person’s children.", "Grandchildren",
           "Read from left to right or down the page, following the lines from parents to children. A page number marks a continuation."),
}


@dataclass
class Family:
    focus: str
    sides: list = field(default_factory=list)  # (next generation, their relatives one generation further)
    relatives: list = field(default_factory=list)  # (relationship, subjects, people)


def _descendants(group):
    """Follow the published d'Aboville path. Other parents have cross-references."""
    by_number = {e.number: e.anchor_id for e in group.entries}
    children = defaultdict(list)
    for entry in group.entries:
        parent = by_number.get(entry.number.rpartition(".")[0])
        if parent:
            children[parent].append(entry.anchor_id)
    # The model already orders the trees by founder, then by child. Each
    # grandchild with children starts the next three-generation diagram.
    return [Family(e.anchor_id, [(k, children[k]) for k in children[e.anchor_id]])
            for e in group.entries if e.gen == 1 or (e.gen % 2 and children[e.anchor_id])]


def families(group, parents):
    """Walk two generations at a time, continuing at each grandparent or grandchild.

    Start a new tree at every visible boundary, including disconnected relatives.
    A shared ancestor can appear on several paths but expands only once.
    """
    if group.kind in ("descendants", "unlinked"):
        return _descendants(group)
    entries = {e.anchor_id: e for e in group.entries}
    core = {k for k, e in entries.items() if group.kind != "lineage" or e.kekule}
    order = {k: i for i, k in enumerate(entries)}
    up = {k: sorted(core.intersection(parents[k]), key=order.get) for k in core}
    has_child = {p for ids in up.values() for p in ids}
    roots = [k for k in entries if k in core and k not in has_child]
    expanded, printed = set(), set()
    groups = []
    # The second pass covers components without a leaf and isolated entries.
    for seed in roots + list(entries):
        if seed not in core or seed in printed:
            continue
        pending = [seed]
        while pending:
            k = pending.pop()
            if k in expanded or (k in printed and not up[k]):
                continue
            card = Family(k, [(p, up[p]) for p in up[k]])
            groups.append(card)
            expanded.update([k, *up[k]])
            printed.update([k, *up[k]])
            further = [g for _, gps in card.sides for g in gps]
            printed.update(further)
            pending.extend(reversed(further))

    # Attach each additional relative once. Never infer a second parent
    # from a union, or identify siblings from matching names.
    homes = {card.focus: card for card in groups}
    siblings = {}
    forks = {}
    for card in groups:
        for person in [card.focus, *(p for p, _ in card.sides)]:
            homes.setdefault(person, card)
            if len(up[person]) == 2:
                siblings.setdefault(frozenset(up[person]), person)
            elif len(up[person]) == 1 and len(card.sides) == 1 and len(card.sides[0][1]) <= 1:
                forks.setdefault(up[person][0], card)
    for card in groups:
        for _, gps in card.sides:
            for g in gps:
                homes.setdefault(g, card)
    for k, entry in entries.items():
        if k in core:
            continue
        known = sorted(core.intersection(parents[k]), key=order.get)
        partner = sorted(core.intersection(entry.partners), key=order.get)
        if frozenset(known) in siblings:
            kind, subjects = "siblings", [siblings[frozenset(known)]]
        elif known:
            kind, subjects = "children", known
        elif partner:
            kind, subjects = "partner", partner
        else:
            groups.append(Family(k))
            continue
        card = homes[subjects[0]]
        if kind == "children" and len(subjects) == 1:
            card = forks.get(subjects[0], card)
        for label, who, relatives in card.relatives:
            if (label, who) == (kind, subjects):
                relatives.append(k)
                break
        else:
            card.relatives.append((kind, subjects, [k]))
    return groups


# Coordinates are millimetres in the 174 x 259 mm A4 print area, including
# duplex. Keep the two wiring gutters out of the measured text columns.
_COLUMNS = {"focus": (0, 42), "parent": (48, 52), "grand": (106, 68),
            "peer-left": (0, 42), "peer-middle": (48, 52),
            "relation": (0, 42), "relative": (48, 126), "single": (0, 174)}
_ROUTES = (("#a23c1c", ""), ("#11669c", "2.4 1.2"), ("#754781", ".18 1.25"),
           ("#006b60", "2.7 1 .3 1"), ("#945c06", "1 .9 1 1.9"))


@dataclass
class Cell:
    role: str
    content: str
    anchor: str = ""
    target: str = ""
    height: float = 0
    y: float = 0
    tone: str = ""
    union: bool = False
    peers: list[Cell] = field(default_factory=list)
    repeat: Cell | None = None
    box: tuple | None = None
    stretch: float = 0
    parent_note: str = ""

    def markup(self, page, label):
        x, width = self.box or _COLUMNS[self.role]
        style = f"left:{x}mm;top:{self.y:.3f}mm;width:{width}mm"
        if self.stretch:
            style += f";min-height:{self.stretch:.3f}mm"
        if self.tone:
            style += f";--route:{self.tone}"
        anchor = f' id="{escape(self.anchor)}"' if self.anchor else ""
        link = ""
        if self.target and self.target not in page:
            link = f'<a class="ft-page" href="#{escape(self.target)}">{label} </a>'
        elif self.target.startswith("tree-"):
            link = f'<a class="ft-next" href="#{escape(self.target)}"> ↓</a>'
        return (f'<div class="ft-cell ft-{self.role}"{anchor} style="{style}">'
                + self.content.replace("<!--page-->", link) + self.parent_note + '</div>')


def _number(entry):
    return str(entry.kekule or entry.number)


def _biography(entry, role, first, target, entries, t, highlight_direct, unions, down=False):
    number = entry.number if role in ("focus", "single") else _number(entry)
    badge = f'<span class="ft-no">{escape(number)}<!--page--></span>'
    if not down:
        badge += f'<span class="ft-gen">G{entry.gen}</span>'
    if role == "parent" and len(number) >= 15:
        badge += "<br>"
    marker = "" if entry.status == "doc" else ("≈" if entry.status == "prob" else "*")
    name = escape(entry.name) + (f"<sup>{marker}</sup>" if marker else "")
    if highlight_direct and entry.is_direct:
        name = f'<span class="ft-direct">{name}</span>'
    if not first:
        name = f'<a href="#{escape(entry.anchor_id)}">{name}</a>'
    content = badge + name
    if not first and entry.tree_years:
        content += f'<span class="ft-info">{escape(entry.tree_years)}</span>'
    if first:
        bits = [entry.implex_note, entry.vital_line]
        if entry.tree_details is None:
            bits.append(entry.details)
        else:
            for p in entry.partners:
                if p not in unions[entry.anchor_id]:
                    bits.append(t["married"] + " " + entries[p].name)
            bits.append(entry.tree_details)
        for key, n in (("living_descendants", entry.living_children_count),
                       ("restricted_descendants", entry.restricted_children_count)):
            if n:
                bits.append(t[key].format(n=n))
        info = " · ".join(escape(s) for s in bits if s)
        if info:
            content += f'<span class="ft-info">{info}</span>'
    return Cell(role, content, entry.anchor_id if first else "", target)


def _cells(groups, entries, t, copy, highlight_direct, parents):
    """Give each biography one destination even when several trees refer to it."""
    seen = set()
    for group, cards in groups:
        down = group.kind in ("descendants", "unlinked")
        focuses = {f.focus for f in cards}
        local = {e.anchor_id for e in group.entries}

        unions = defaultdict(set)

        def remember_couple(ids):
            if len(ids) == 2 and ids[1] in entries[ids[0]].partners:
                unions[ids[0]].add(ids[1])
                unions[ids[1]].add(ids[0])

        # Do not repeat the partner in prose when the diagram names both.
        # A descendant column contains siblings, never a couple.
        for card in (() if down else cards):
            remember_couple([p for p, _ in card.sides])
            for _, gps in card.sides:
                remember_couple(gps)
            for kind, people, ids in card.relatives:
                if kind == "partner":
                    for p in people:
                        for k in ids:
                            remember_couple([p, k])

        def cell(k, role):
            target = ""
            if role == "grand" and k in focuses and k not in seen:
                target = "tree-" + k
            elif k in seen:
                target = k
            result = _biography(entries[k], role, k not in seen, target, entries, t, highlight_direct, unions, down)
            if down and role in ("focus", "parent"):
                result.repeat = _biography(entries[k], role, False, k, entries, t, highlight_direct, unions, down)
            if k not in seen:
                # A child can be in a different descendant section from a parent.
                if down:
                    other = [p for p, _ in entries[k].parent_links]
                else:
                    other = [p for p in parents[k] if p not in local or (group.kind == "lineage" and not entries[p].kekule)]
                if other:
                    refs = ", ".join(f'<a href="#{escape(p)}">{escape(entries[p].number)}</a>' for p in other)
                    result.parent_note = f'<span class="ft-info">{t["parents"]} · {refs}</span>'
            seen.add(k)
            return result

        def reference(k):
            entry = entries[k]
            years = f" ({escape(entry.tree_years)})" if entry.tree_years else ""
            return f'<a href="#{escape(k)}">{escape(entry.name)}</a>{years}'

        for card in cards:
            focus = cell(card.focus, "focus" if card.sides else "single")
            focus.union = len(card.sides) == 2 and card.sides[1][0] in unions[card.sides[0][0]]
            sides = []
            for p, gps in card.sides:
                parent = cell(p, "parent")
                parent.union = len(gps) == 2 and gps[1] in unions[gps[0]]
                sides.append((parent, [cell(g, "grand") for g in gps]))
            relatives = []
            # Partners may have separate trees when no shared child is
            # published. Link them without creating a placeholder child.
            for person in [focus, *(p for p, _ in sides), *(g for _, gps in sides for g in gps)]:
                if not person.anchor or group.kind != "ancestors":
                    continue
                entry = entries[person.anchor]
                for mate in entry.partners:
                    if mate in unions[entry.anchor_id]:
                        continue
                    remember_couple([entry.anchor_id, mate])
                    who = reference(entry.anchor_id)
                    label = Cell("relation", f"{copy.partner}<br>{who}")
                    partner = _biography(entries[mate], "relative", False, mate, entries, t, False, unions)
                    relatives.append((label, [partner]))
            for kind, people, ids in card.relatives:
                # Stack short sibling lists in the column of the child they
                # accompany. Multi-parent forks keep explicit labels below.
                if kind == "children" and len(sides) == 1 and len(sides[0][1]) <= 1:
                    p, gps = card.sides[0]
                    if people == [p] or people == gps:
                        owner, role = (focus, "peer-left") if people == [p] else (sides[0][0], "peer-middle")
                        owner.peers.extend(cell(k, role) for k in ids[:4])
                        ids = ids[4:]
                who = " &amp; ".join(reference(k) for k in people)
                for i in range(0, len(ids), 5):
                    label = Cell("relation", f"{getattr(copy, kind)}<br>{who}")
                    relatives.append((label, [cell(k, "relative") for k in ids[i:i+5]]))
            if sides and sides[0][0].peers and not focus.peers:
                parent = entries[card.sides[0][0]]
                peers = sides[0][0].peers
                if all(entries[c.anchor].gen == parent.gen for c in peers):
                    focus.content += f'<span class="ft-peer-label">{copy.siblings} · G{parent.gen}</span>'
            yield group, card.focus, focus, sides, relatives


def _measure(cells, css, locale, page_label):
    sample = []
    for i, cell in enumerate(cells):
        markup = cell.markup(set(), page_label)
        sample.append(markup.replace('<div class="ft-cell', f'<div data-tree-measure="{i}" class="ft-cell', 1))
    sizes = book_register._measure(
        f'<!doctype html><html lang="{escape(locale)}"><style>{css}'
        '.ft-cell {position:static;break-inside:avoid}.ft-page:after{content:"8888"}'
        '</style><body>' + "".join(sample) + '</body></html>')
    for i, cell in enumerate(cells):
        # Reserve extra space for executable-only installations without a
        # measurement API. The sample includes a four-digit page placeholder.
        cell.height = sizes.get(str(i), 12 + len(cell.content) / 20) + .25


def _path(d, color, width=.36, dash="", kind="family-fork"):
    pattern = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<path class="{kind}" d="{d}" fill="none" stroke="{color}" stroke-width="{width}"'
            f' stroke-linecap="round" stroke-linejoin="round"{pattern}/>')


def _fork(x, y, ends, color="#415e59", union=False, reverse=False, down=False):
    if not ends:
        return ""
    mid = x + 3
    d = f"M{x} {y:.2f}h3 M{mid} {min(y, *ends):.2f}V{max(y, *ends):.2f}"
    d += "".join(f"M{mid} {v:.2f}h3" for v in ends)
    points = [(x, y)] + [(x + 6, v) for v in ends]
    marker = ""
    if union:
        center = (ends[0] + ends[1]) / 2
        marker = (f'<circle cx="{mid}" cy="{center:.2f}" r="1.5" fill="#fff"/>' +
                  _path(f"M{mid-0.8} {center-.8:.2f}l1.6 1.6m-1.6 0l1.6-1.6", color, .4, kind="tree-union"))
    if down:
        points = points[:1]
        marker = "".join(_path(f"M{x+5} {v-.76:.2f}l.85 .76-.85 .76", color, .4,
                               kind="ft-child-arrow") for v in ends)
    drawing = _path(d, color) + marker + "".join(
        f'<circle cx="{left}" cy="{top:.2f}" r=".53" fill="{color}"/>' for left, top in points)
    if reverse:
        return f'<g transform="translate({2*mid} 0) scale(-1 1)">{drawing}</g>'
    return drawing


@dataclass
class Block:
    key: str
    height: float
    cells: list
    drawing: str
    y: float = 0


def _sibling_forks(focus, parent, grandparents):
    """Only the main person in each stack links to a child on the left."""
    columns = [[focus, *focus.peers], [parent, *parent.peers]]
    if grandparents:
        columns.append(grandparents)
    height = max(sum(c.height for c in column) for column in columns)
    drawing = ""
    cells = []
    centers = []
    for column in columns:
        x, width = _COLUMNS[column[0].role]
        top = (height - sum(c.height for c in column)) / 2
        if column[0] is focus and parent.peers and not focus.peers:
            top = max(0, (parent.height - focus.height) / 2)
        tips = []
        for i, c in enumerate(column):
            if i:
                drawing += _path(f"M{x+1} {top:.2f}h{width-2}", "#d9d6ce", .22, kind="peer-rule")
            c.y = top
            tips.append(top + c.height / 2)
            cells.append(c)
            top += c.height
        if centers:
            drawing += _fork(x - 6, tips[0], centers, reverse=True)
        centers = tips
    return height, cells, drawing


def _descendant_blocks(key, focus, sides, *, first, heading=0):
    """Repeat the parent context when a family spans more than one sheet."""
    room = (225 if first else 249) - heading
    rows = []
    height = 0
    focus_ref = focus.repeat
    for child, grandchildren in sides:
        child_ref = child.repeat
        batch = []
        subtotal = 0
        for person in grandchildren or [None]:
            extra = person.height if person else 0
            if height + max(child.height, subtotal + extra) > room and (rows or batch):
                if batch:
                    rows.append((child, batch))
                    child = replace(child_ref)
                    batch, subtotal = [], 0
                yield from _blocks(key, focus, rows, [], down=True)
                room = 249 - heading
                key, focus = "", replace(focus_ref)
                height, rows = 0, []
            if person:
                batch.append(person)
                subtotal += extra
        rows.append((child, batch))
        height += max(child.height, subtotal)
    yield from _blocks(key, focus, rows, [], down=True)


def _blocks(key, focus, sides, relatives, down=False):
    heights = [max(p.height, sum(g.height for g in gps)) for p, gps in sides]
    height = max(focus.height, sum(heights))
    cells = [focus]
    focus.y = (height - focus.height) / 2
    drawing = ""
    if focus.peers or any(p.peers for p, _ in sides):
        height, cells, drawing = _sibling_forks(focus, *sides[0])
    elif sides:
        pos, ends = 0, []
        for (parent, grandparents), size in zip(sides, heights):
            size += (height - sum(heights)) / len(sides)
            if pos:
                drawing += _path(f"M49 {pos:.2f}H172", "#ccc7be", .21, kind="peer-rule")
            parent.y = pos + (size - parent.height) / 2
            cells.append(parent)
            ends.append(pos + size / 2)
            top = pos
            tips = []
            for gp in grandparents:
                room = gp.height + (size - sum(g.height for g in grandparents)) / len(grandparents)
                gp.y = top + (room - gp.height) / 2
                cells.append(gp)
                tips.append(top + room / 2)
                top += room
            drawing += _fork(100, ends[-1], tips, union=parent.union, down=down)
            pos += size
        drawing += _fork(42, height / 2, ends, union=focus.union, down=down)
    if sides:
        drawing = (f'<rect width="42" height="{height:.2f}" fill="#f8f2ea"/>'
                   f'<rect width=".65" height="{height:.2f}" fill="#883e27"/>') + drawing
    for label, people in relatives:
        size = max(label.height, sum(p.height for p in people))
        if height + size > 209:
            yield Block(key, height, cells, drawing)
            key, height, cells, drawing = "", 0, [], ""
        if height:
            drawing += _path(f"M0 {height:.2f}H174", "#d9d6ce", .22)
        label.y = height + (size - label.height) / 2
        cells.append(label)
        top = height + (size - sum(p.height for p in people)) / 2
        tips = []
        for p in people:
            p.y = top
            cells.append(p)
            tips.append(top + p.height / 2)
            top += p.height
        drawing += _fork(42, height + size / 2, tips, "#987152")
        height += size
    yield Block(key, height, cells, drawing)


def _pages(blocks):
    page = []
    top = 0
    room = 225
    for block in blocks:
        if page and top + block.height > room:
            yield page
            room = 249
            page, top = [], 0
        block.y = top
        page.append(block)
        top += block.height + 3.65
    if page:
        yield page


def _routes(page):
    """Allocate margin lanes only while a route is active. Always leave a
    printed page reference for a sixth overlap or a backward cross-reference.
    """
    starts = {"tree-" + b.key: b for b in page if b.key}
    here = {cell.anchor for b in page for cell in b.cells if cell.anchor}
    active, paths, reached = {}, [], set()
    for block in page:
        for cell in block.cells:
            dest = starts.get(cell.target)
            if not dest or dest.y <= block.y or cell.role != "grand" or cell.target in reached:
                continue
            y = block.y + cell.y + 2.95
            active = {lane: route for lane, route in active.items() if route[0] > y}
            if len(active) == len(_ROUTES):
                continue
            lane = next(i for i in range(len(_ROUTES)) if i not in active)
            reached.add(cell.target)
            used = {style for _, style in active.values()}
            style = next(i % len(_ROUTES) for i in range(len(paths), len(paths) + len(_ROUTES))
                         if i % len(_ROUTES) not in used)
            active[lane] = (dest.y, style)
            color, dash = _ROUTES[style]
            cell.tone = dest.cells[0].tone = color
            cell.target = ""
            x = 176 + lane * 1.65
            end = dest.y - 1.82
            d = f"M173 {y:.2f}H{x}V{end:.2f}H8v1.82"
            paths.append(_path(d, "#fff", 1.05) + _path(d, color, .46, dash, "tree-route")
                         + _path(f"M7 {end+.82:.2f}l1 1 1-1 M8 {end+.52:.2f}v1.3", color, .45))
    return here, "".join(paths)


def _sheet(page, label):
    here, routes = _routes(page)
    height = page[-1].y + page[-1].height
    drawings, cells = [], []
    for block in page:
        top = block.y
        if block.key:
            cells.append(f'<span id="tree-{escape(block.key)}" style="position:absolute;top:{top:.2f}mm"></span>')
        drawings.append(f'<g transform="translate(0 {top:.2f})">{block.drawing}'
                        f'<rect width="174" height="{block.height:.2f}" fill="none" stroke="#bdb6ac" stroke-width=".23"/></g>')
        for cell in block.cells:
            cell.y += top
            cells.append(cell.markup(here, label))
    return (f'<div class="ft-chart" style="height:{height:.2f}mm">'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="184mm" height="{height:.2f}mm" '
            f'viewBox="0 0 184 {height:.2f}">{"".join(drawings)}{routes}</svg>{"".join(cells)}</div>')


def _source_key(entries, title):
    rows = []
    for e in sorted(entries, key=lambda e: (not e.kekule, e.kekule)):
        if not e.source_refs:
            continue
        links = []
        for n, url in e.source_refs:
            href = url or f"#src-{n}"
            links.append(f'<a href="{escape(href)}">{n}</a>')
        rows.append(f'<div><a href="#{escape(e.anchor_id)}">{escape(_number(e))}</a>{", ".join(links)}</div>')
    if not rows:
        return ""
    return (f'<section class="archive-sec" id="tree-sources"><h2 class="sec-h2">{title}</h2>'
            f'<div class="ft-key">{"".join(rows)}</div></section>')


def render_trees(model, css):
    """Return None if a diagram needs the ordinary flowing register instead."""
    lang = model.locale.lower().split("-")[0]
    t = strings_for(model.locale)
    copy = _COPY.get(lang, _COPY["en"])
    entries = {e.anchor_id: e for g in model.register_groups for e in g.entries}
    parents = defaultdict(list)
    for p, children in model.registered_children.items():
        for k in children:
            parents[k].append(p)
    groups = [(g, families(g, parents)) for g in model.register_groups if g.entries]
    cards = list(_cells(groups, entries, t, copy, model.scope != "family", parents))
    cells = []
    for _, _, focus, sides, relatives in cards:
        cells.extend([focus, *focus.peers])
        for label, others in sides + relatives:
            cells.extend([label, *label.peers, *others])
    if not cells:
        return ""
    _measure(cells, css, lang, copy.page)
    # Only a family that spans sheets needs compact copies of the parents.
    repeats = []
    for _, _, focus, sides, _ in cards:
        if focus.repeat and sum(max(p.height, sum(g.height for g in gps)) for p, gps in sides) > 220:
            repeats.append(focus.repeat)
            repeats.extend(p.repeat for p, gps in sides if gps)
    if repeats:
        _measure(repeats, css, lang, copy.page)
    out = []
    for group, chunk in groupby(cards, key=lambda row: row[0]):
        down = group.kind in ("descendants", "unlinked")
        generations = copy.descendants if down else copy.ancestors
        if any(e.gen == 0 for e in group.entries):
            generations += " " + copy.younger
        if down:
            from .book_descendants import descendant_layout
            legend = ""
            blocks = descendant_layout(list(chunk), entries, css, lang, copy)
        else:
            legend = f'<div class="ft-legend"><b>{copy.focus}</b><b>{t["parents"]}</b><b>{copy.grandparents}</b></div>'
            blocks = [b for _, k, cell, sides, relative in chunk for b in _blocks(k, cell, sides, relative)]
        # A rare overlong biography must not prevent publication of every
        # book in the library. Let the text renderer break it across pages.
        if any(b.height > (225 if i == 0 else 249) for i, b in enumerate(blocks)):
            return None
        for i, page in enumerate(_pages(blocks)):
            out.append('<section class="tree-sheet">')
            if not i:
                out.append(f'<h2 id="{escape(group.group_id)}" class="ft-title">{escape(group.title)}</h2>'
                           f'<div class="ft-guide">{generations} {copy.down if down else copy.guide} &nbsp; × {copy.partner} · * {t["unverified_status"]} · ≈ {t["prob_status"]}</div>')
            out.extend((legend, _sheet(page, copy.page), "</section>"))
    out.append(_source_key(entries.values(), copy.sources))
    return "".join(out)


TREE_CSS = """
.tree-sheet {break-before:page}
.ft-title{font:19pt/1.1 var(--serif);margin:0 0 2mm;string-set:chapter-title content();bookmark-level:1}
.ft-guide {font:9.5pt/1.25 var(--serif);margin-bottom:3mm}
.ft-legend{font:7.6pt/1.2 var(--sans);text-transform:uppercase;letter-spacing:.08em;color:#253f3b;margin-bottom:2mm}
.ft-legend b{display:inline-block;padding-left:1.6mm;width:48mm}
.ft-legend b+b{width:58mm}
.ft-chart{position:relative;width:174mm}
.ft-chart svg{position:absolute;left:0;top:0}
.ft-cell{position:absolute;overflow-wrap:anywhere;hyphens:none;font:10.7pt/1.12 "Liberation Serif",var(--serif);padding:.88mm 1.65mm}
.ft-no{float:right;max-width:72%;font:7.4pt/1.2 var(--sans);color:var(--route,var(--ink-soft));margin-left:1mm}
.ft-no:after{content:"";clear:both}
.ft-cell:after{content:"";display:block;clear:both}
.ft-page{white-space:nowrap;margin-left:1mm;color:var(--accent)}
.ft-page:after{content:target-counter(attr(href url),page)}
.ft-focus,.ft-single{font:bold 12.5pt/1.08 "Liberation Serif",var(--serif);color:var(--accent);padding:1mm 2mm}
.ft-gen{display:inline-block;background:var(--route,#214d46);color:white;font:bold 8pt/1.18 var(--sans);padding:0 1mm;margin-right:1mm;vertical-align:1pt}
.ft-focus .ft-gen,.ft-peer-left .ft-gen,.ft-peer-middle .ft-gen{display:block;width:9mm;text-align:center;margin-bottom:.3mm}
.ft-peer-left,.ft-peer-middle{padding:.55mm 1.65mm;font-weight:bold;font-size:10pt}
.ft-peer-left .ft-gen,.ft-peer-middle .ft-gen{background:#e2ece9;color:#214d46;font-size:7.6pt}
.ft-peer-left .ft-info,.ft-peer-middle .ft-info{margin-top:0}
.ft-peer-label{display:block;font:bold 8.5pt/1.2 var(--sans);color:#214d46;border-top:.5pt solid #ccc7be;margin-top:3mm;padding-top:1.6mm}
.ft-parent{font:bold 11.4pt/1.12 "Liberation Serif",var(--serif);color:#253f3b}
.ft-direct{border-bottom:.65pt solid var(--accent)}
.ft-info{display:block;font:8.2pt/1.16 var(--sans);color:#525853;margin-top:.4mm}
.ft-cell sup{font:7pt/0 var(--sans);color:var(--accent)}
.ft-relation{font:bold 8.3pt/1.2 var(--sans);color:#253f3b}
.ft-relative{padding-top:.65mm;padding-bottom:.65mm;font-size:10pt}
.ft-relative .ft-info,.ft-single .ft-info{display:inline;margin-left:2mm}
.ft-columns{font:bold 7.6pt/1.1 var(--sans);color:#214d46;background:#eef2ed;padding:.7mm 1.65mm}
.ft-columns b{display:inline-block;width:48mm}
.ft-columns b+b{width:58mm}
.ft-household,.ft-origin{background:#174a43;color:#fffaf0;font:bold 13pt/1.18 "Liberation Serif",var(--serif);padding:2mm 3mm}
.ft-household a,.ft-household .ft-page,.ft-origin a,.ft-origin .ft-info,.ft-origin .ft-no,.ft-origin .ft-page{color:inherit}
.ft-household small,.ft-origin small{display:block;font:bold 8pt/1.3 var(--sans);margin-bottom:1mm}
.ft-path{display:block;font:9pt/1.25 var(--sans);margin-bottom:1.5mm;color:#e3ebe5}
.ft-household+.ft-columns b:first-child{width:53mm;padding-left:7mm}
.ft-household+.ft-columns b:nth-child(2){width:60mm}
.ft-household+.ft-columns b:nth-child(3){width:56mm}
.ft-sibling{font:bold 11.9pt/1.12 "Liberation Serif",var(--serif);background:#f6efe5;border-left:2pt solid var(--route);color:var(--route);padding:2mm 1.65mm}
.ft-sibling .ft-no,.ft-node .ft-no,.ft-branch .ft-no{float:none;display:block;margin:0 0 .6mm;max-width:none}
.ft-sibling a{color:inherit}
.ft-offspring{font:bold 11pt/1.12 "Liberation Serif",var(--serif);color:#253f3b}
.ft-offspring .ft-no{font-size:7.1pt}
.ft-node,.ft-branch{background:#eef2ed;border-top:1pt solid #214d46;font:bold 11pt/1.1 "Liberation Serif",var(--serif);padding:1.75mm 1.65mm}
.ft-branch{color:#983918;background:#f6efe5;border-color:#983918}
.ft-couple{background:#e5eee7;font:bold 10.5pt/1.15 "Liberation Serif",var(--serif);text-align:center;color:#174a43}
.ft-list{font:bold 10.7pt/1.15 "Liberation Serif",var(--serif);padding:2.1mm 1.65mm}
.ft-list .ft-info{display:inline;margin-left:2mm}
.ft-step{font:bold 7.8pt/1.1 var(--sans);color:#214d46}
.ft-notice{font:9.5pt/1.18 "Liberation Serif",var(--serif);color:#63381f;background:#f6efe5}
.ft-key{column-count:4;column-gap:4mm;font:8pt/1.22 var(--sans)}
.ft-key div{break-inside:avoid;overflow-wrap:anywhere}
.ft-key div:nth-child(5n){border-bottom:.45pt solid var(--line)}
.ft-key div a:first-child{display:inline-block;color:var(--accent);font-weight:bold;min-width:10mm;margin-right:1mm}
"""
