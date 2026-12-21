"""Measured descendant diagrams for print. Work with the book's filtered entries."""

from collections import Counter
from dataclasses import replace
from html import escape
from itertools import groupby

from .book_model import strings_for
from .book_trees import Block, Cell, _descendant_blocks, _fork, _measure, _path


def _generation(n, lang):
    return f"{n}. generace" if lang == "cs" else f'{strings_for(lang)["generation"]} {n}'


def _columns(gen, lang, labels):
    content = "".join(f"<b>{_generation(gen+i, lang)} · {label}</b>" for i, label in enumerate(labels))
    return Cell("columns", content, box=(0, 174), height=5)


def _horizontal(card, entries, lang, copy, first):
    group, key, focus, sides, _ = card
    start = copy.focus if group.kind != "unlinked" else {"cs": "Osoba", "fr": "Personne"}.get(lang, "Person")
    for block in _descendant_blocks(key, focus, sides, first=first, heading=5):
        labels = [start]
        if sides:
            labels.append(copy.children)
        if any(c.role == "grand" for c in block.cells):
            labels.append(copy.grandchildren)
        for cell in block.cells:
            cell.y += 5
        block.cells.append(_columns(entries[key].gen, lang, labels))
        block.height += 5
        block.drawing = f'<g transform="translate(0 5)">{block.drawing}</g>'
        yield block


def _other_parents(parent, children, entries):
    """Only add a second parent if every displayed child shares that parent."""
    common = set.intersection(*(set(child.tree_parents) for child in children))
    names = []
    for key in sorted(common - {parent.anchor_id}):
        name = escape(children[0].tree_parents[key])
        if key in entries:
            name = f'<a href="#{escape(key)}">{name} ({escape(entries[key].number)})</a>'
        names.append(name)
    return names


def _heading(parent, children, lang, entries, *, link=True):
    names = [escape(parent.name)]
    if parent.tree_years:
        names[0] += " " + escape(parent.tree_years)
    if link:
        names[0] = f'<a href="#{escape(parent.anchor_id)}">{names[0]}</a>'
    names.extend(_other_parents(parent, children, entries))
    label = _generation(parent.gen, lang)
    if len(names) > 1:
        label += " · " + strings_for(lang)["parents"]
    return f'<small>{label} · {escape(parent.number)}<!--page--></small>' + "  &amp;  ".join(names)


def _trunk(start, ends, x=4):
    path = f"M{x} {start:.2f}V{ends[-1]:.2f}"
    path += "".join(f"M{x} {y:.2f}h4" for y in ends)
    return _path(path, "#174a43", .5, kind="sibling-trunk") + "".join(
        f'<circle cx="{x}" cy="{y:.2f}" r=".95" fill="#174a43"/>' for y in ends)


def _path_to(entry, numbers):
    """Keep enough of the preceding line to orient the reader after a page turn."""
    path = []
    while entry and len(path) < 4:
        path.append(f'<a href="#{escape(entry.anchor_id)}">{escape(entry.name)}</a>')
        entry = numbers.get(entry.number.rpartition(".")[0])
    return '<span class="ft-path">' + "  ›  ".join(reversed(path)) + "</span>"


def _siblings(cards, parent, entries, lang, copy, children, numbers):
    members = [entries[card[1]] for card in cards]
    head = Cell("household", _heading(parent, members, lang, entries), target=parent.anchor_id, box=(0, 174))
    head.content = _path_to(parent, numbers) + head.content
    colors = ("#365862", "#983918", "#754b28", "#174a43")
    labels = [replace(focus, role="sibling", box=(8, 40), tone=colors[i % len(colors)], target="")
              for i, (_, key, focus, _, _) in enumerate(cards)]
    middle = {p.anchor: replace(p, role="offspring", box=(54, 54 if gps else 63))
              for _, _, _, sides, _ in cards for p, gps in sides}
    right = {g.anchor: replace(g, box=(114, 60)) for _, _, _, sides, _ in cards for _, gps in sides for g in gps}
    for label, (_, key, _, sides, _) in zip(labels, cards):
        if entries[key].tree_details:
            label.content += f'<span class="ft-info">{escape(entries[key].tree_details)}</span>'
        # Move a repeated link only when it is identical for every child.
        refs = {tuple(p for p, _ in entries[child.anchor].parent_links) for child, _ in sides}
        if len(refs) == 1 and len(next(iter(refs))) == 1:
            other, = refs.pop()
            person = entries[other]
            link = f'<a href="#{escape(other)}">{escape(person.name)} ({escape(person.number)})</a>'
            label.content += f'<span class="ft-info">{_other_label(lang)} · {link}</span>'
            for child, _ in sides:
                middle[child.anchor].parent_note = ""
    # A name alone cannot tell us whether two records refer to one person.
    counts = Counter(c.name for c in children)
    repeated = {m.name for m in members if counts[m.name] > 1}
    duplicates = [child for child in children if child.name in repeated]
    note = None
    if duplicates:
        message = {"cs": "Stejné jméno, samostatné záznamy", "fr": "Même nom, fiches distinctes"}.get(
            lang, "Same name, separate entries")
        refs = ", ".join(f'<a href="#{escape(c.anchor_id)}">{escape(c.name)} ({escape(c.number)})</a>'
                         for c in duplicates)
        note = Cell("notice", message + " · " + refs, box=(0, 174))

    def draw():
        titles = [copy.siblings, copy.children]
        if right:
            titles.append(copy.grandchildren)
        legend = _columns(members[0].gen, lang, titles)
        legend.y = head.height
        cells = [head, legend]
        y = head.height + 7
        drawing, ends = "", []
        for i, ((_, key, _, sides, _), label) in enumerate(zip(cards, labels)):
            if i:
                label.anchor = "tree-" + key
            sides = [(middle[p.anchor], [right[g.anchor] for g in gps]) for p, gps in sides]
            heights = [max(p.height, sum(g.height for g in gps)) for p, gps in sides]
            room = max(label.height + 2, sum(heights))
            center = y + room / 2
            label.y = center - label.height / 2
            ends.append(center)
            cells.append(label)
            pos = y
            tips = []
            for (p, gps), h in zip(sides, heights):
                h += (room - sum(heights)) / len(sides)
                mid = pos + h / 2
                tips.append(mid)
                cells.append(replace(p, y=mid - p.height / 2))
                top = mid - sum(g.height for g in gps) / 2
                points = []
                for g in gps:
                    cells.append(replace(g, y=top))
                    points.append(top + g.height / 2)
                    top += g.height
                drawing += _fork(108, mid, points, label.tone, down=True)
                pos += h
            drawing += _fork(48, center, tips, label.tone, down=True)
            y += room + 1
            drawing += _path(f"M8 {y:.2f}H174", "#cec6b8", .22, kind="peer-rule")
            y += 1
        if note:
            note.y = y
            cells.append(note)
            y += note.height
        return Block(cards[0][1], y, cells, drawing + _trunk(head.height, ends))

    return [head, *labels, *middle.values(), *right.values(), *([note] if note else [])], draw


def _down(x, top, bottom, ends, arrows=True):
    mid = (top + bottom) / 2
    path = f"M{x} {top:.2f}V{mid:.2f} M{min(x,*ends)} {mid:.2f}H{max(x,*ends)}"
    for end in ends:
        path += f"M{end} {mid:.2f}V{bottom:.2f}"
        if arrows:
            path += "m-1-1 1 1 1-1"
    return _path(path, "#174a43", .4, kind="vertical-fork")


def _vertical(card, next_card, entries, lang, numbers):
    """Fold two diagrams into one when one line splits by the other parent."""
    _, key, focus, sides, _ = card
    _, pivot, _, branches, _ = next_card
    paths = [(p, gps) for p, gps in sides if gps]
    tails = [(p, gps) for p, gps in branches if gps]
    if (len(paths) != 1 or len(sides) > 4 or len(paths[0][1]) > 4 or
            not 2 <= len(branches) <= 4 or len(tails) > 1):
        return None
    path, grandchildren = paths[0]
    if not any(g.anchor == pivot for g in grandchildren):
        return None
    by_parent = {}
    for child, _ in branches:
        parents = entries[child.anchor].tree_parents
        other = set(parents) - {pivot}
        if len(other) != 1:
            return None
        by_parent.setdefault(other.pop(), []).append(child)
    if len(by_parent) != 2:
        return None
    gen = entries[key].gen
    people = [entries[p.anchor] for p, _ in sides]
    if focus.anchor:
        top = replace(focus, role="origin", box=(0, 174),
                      content=f'<small>{_generation(gen, lang)}</small>' + focus.content)
        others = _other_parents(entries[key], people, entries)
        if others:
            top.content += f'<span class="ft-info">{_other_label(lang)} · {" &amp; ".join(others)}</span>'
    else:
        top = Cell("household", _heading(entries[key], people, lang, entries), target=key, box=(0, 174))
        top.content = _path_to(entries[key], numbers) + top.content
    rows = [[top]]

    def row(people, main, x=0, width=174):
        step = (width + 3) / len(people)
        return [replace(p, role="branch" if p.anchor == main else "node",
                        target="" if p.anchor == pivot else p.target,
                        box=(x + i*step, step - 3)) for i, p in enumerate(people)]

    rows.append(row([p for p, _ in sides], path.anchor))
    others = _other_parents(entries[path.anchor], [entries[g.anchor] for g in grandchildren], entries)
    if others:
        child = next(c for c in rows[1] if c.anchor == path.anchor)
        child.content += f'<span class="ft-info">{_other_label(lang)} · {" &amp; ".join(others)}</span>'
    rows.append(row(grandchildren, pivot))
    labels, descendants = [], []
    together = _other_label(lang)
    for i, (other, kids) in enumerate(by_parent.items()):
        name = entries[kids[0].anchor].tree_parents[other]
        labels.append(Cell("couple", f"{together} · {escape(name)}", box=(i*88.5, 85.5)))
        descendants.extend(row(kids, tails[0][0].anchor if tails else "", i*88.5, 85.5))
    rows.extend([labels, descendants])
    tail = []
    if tails:
        p, gps = tails[0]
        heading = _heading(entries[p.anchor], [entries[g.anchor] for g in gps], lang, entries, link=False)
        tail.append(Cell("household", heading, box=(0, 174)))
        tail.extend(replace(g, role="list", box=(8, 166)) for g in gps)

    def draw():
        cells = []
        drawing = ""
        y = 0
        for i, current in enumerate(rows):
            if i:
                gap = 10 if i != 3 else 6
                label_x = 0
                if i == 4:
                    for label in labels:
                        x, w = label.box
                        ends = [c.box[0]+c.box[1]/2 for c in current if x <= c.box[0] < x+w]
                        drawing += _down(x+w/2, y, y+gap, ends)
                else:
                    source = top if i == 1 else next(c for c in rows[i-1] if c.role == "branch")
                    x, w = source.box
                    label_x = 134 if x+w/2 < 40 else 0
                    drawing += _down(x+w/2, y, y+gap, [c.box[0]+c.box[1]/2 for c in current], i != 3)
                if i != 3:
                    cells.append(Cell("step", _generation(gen + min(i, 3), lang),
                                      y=y, box=(label_x, 40)))
                y += gap
            height = max(c.height for c in current)
            for c in current:
                c.stretch = height
                c.y = y
                cells.append(c)
            y += height
        if tail:
            source = next(c for c in descendants if c.role == "branch")
            x, w = source.box
            drawing += _path(f"M{x+w/2} {y:.2f}v5", "#983918")
            y += 5
            tail[0].y = y
            cells.append(tail[0])
            y += tail[0].height
            start = y
            cells.append(Cell("step", _generation(gen+4, lang), y=y, box=(8, 166)))
            y += 6
            ends = []
            for child in tail[1:]:
                ends.append(y + child.height/2)
                child.y = y
                cells.append(child)
                y += child.height
                drawing += _path(f"M8 {y:.2f}H174", "#cec6b8", .22, kind="peer-rule")
            drawing += _trunk(start, ends)
        return Block(key, y, cells, drawing)

    return [c for level in rows for c in level] + tail, draw


def _other_label(lang):
    return {"cs": "Druhý rodič", "fr": "Autre parent"}.get(lang, "Other parent")


def descendant_layout(cards, entries, css, lang, copy):
    """Measure candidate layouts together. Keep the ordinary forks for oversize groups."""
    numbers = {e.number: e for e in cards[0][0].entries}
    children = {}
    for number, entry in numbers.items():
        children.setdefault(number.rpartition(".")[0], []).append(entry)

    def parent(card):
        return entries[card[1]].number.rpartition(".")[0]

    candidates, extra = {}, []
    for stem, chunk in groupby(cards, key=parent):
        siblings = list(chunk)
        if stem and len(siblings) > 1:
            cells, draw = _siblings(siblings, numbers[stem], entries, lang, copy, children[stem], numbers)
            extra.extend(cells)
            candidates[siblings[0][1]] = len(siblings), draw
    for i, (card, following) in enumerate(zip(cards, cards[1:])):
        if card[1] not in candidates:
            layout = _vertical(card, following, entries, lang, numbers)
            if layout:
                cells, draw = layout
                extra.extend(cells)
                candidates[card[1]] = 2, draw
                # If the vertical diagram consumes the first sibling, still
                # group the remaining siblings. Keep the full set as fallback.
                count, _ = candidates.get(following[1], (0, None))
                if count > 2:
                    stem = parent(following)
                    rest = cards[i+2:i+1+count]
                    cells, draw = _siblings(rest, numbers[stem], entries, lang, copy, children[stem], numbers)
                    extra.extend(cells)
                    candidates[rest[0][1]] = len(rest), draw
    if extra:
        _measure(extra, css, lang, copy.page)

    blocks = []
    i = 0
    while i < len(cards):
        card = cards[i]
        if card[1] in candidates:
            count, draw = candidates[card[1]]
            block = draw()
            if block.height <= (225 if not blocks else 249):
                blocks.append(block)
                i += count
                continue
        blocks.extend(_horizontal(card, entries, lang, copy, not blocks))
        i += 1
    return blocks
