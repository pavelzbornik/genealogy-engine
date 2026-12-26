"""Paginate the print ancestor register in two family columns on A4."""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from contextvars import ContextVar
from itertools import groupby
from pathlib import Path

from .book_model import RegisterGroup, strings_for


def generation_label(generation, locale):
    if locale == "fr":
        return f"{generation}{'ʳᵉ' if generation == 1 else 'ᵉ'} génération"
    return f"{strings_for(locale)['generation']} {generation}"


def _family(k, families):
    # The two parents share the closest configured lineage of their child.
    k //= 2
    while k and k not in families:
        k //= 2
    return k or None


def _side(k):
    return (k >> (k.bit_length() - 2)) - 2 if k > 1 else None


def paginate(numbers, heights, families):
    """Yield columns of ancestor numbers, keeping the parents of k together."""
    sides = [[], []]
    root = 1 in numbers
    for _, members in groupby(sorted(k for k in numbers if k > 1), lambda k: k // 2):
        pair = list(members)
        side = _side(pair[0])
        sides[side].append(pair)

    def fit(pairs, room):
        previous = None
        for i, pair in enumerate(pairs):
            k = pair[0]
            key = (k.bit_length(), _family(k, families))
            # Millimetres, including the group padding and the optional rule.
            room -= sum(heights[n] for n in pair) + 1.1
            if previous is None or previous[0] != key[0]:
                room -= 6.5
            if key != previous and key[1]:
                room -= 5.7
            if key == previous:
                room -= 0.18
            if room < 0:
                return i
            previous = key
        return len(pairs)

    def fits_in(pairs, slots, room):
        for _ in range(slots):
            size = fit(pairs, room)
            if size == len(pairs):
                return True
            if not size:
                return False
            pairs = pairs[size:]
        return False

    # A4 has 259 mm of printable height. Reserve the running column heading,
    # first-page title, and a small allowance for rounding at page boundaries.
    room = 235 - (heights[1] + 9 if root else 0)
    if root and not any(sides):
        yield [(None, [1])]
    while any(sides):
        page = [(None, [1])] if root else []
        root = False
        for column in range(2):
            if not any(sides):
                break
            side = column if all(sides) else int(bool(sides[1]))
            pairs = sides[side]
            size = fit(pairs, room)
            if not size:
                raise ValueError(f"Ancestor group {pairs[0]} exceeds the printable column height")
            # Balance the last two spreads. Once one side ends, the other
            # continues left to right with its own heading above both columns.
            slots = None
            if not sides[1 - side]:
                slots = next((n for n in (2 - column, 4 - column) if fits_in(pairs, n, room)), None)
            elif size < len(pairs) and fits_in(pairs, 2, room):
                slots = 2
            if slots and slots > 1:
                low, high = 0, room
                for _ in range(12):
                    middle = (low + high) / 2
                    if fits_in(pairs, slots, middle):
                        high = middle
                    else:
                        low = middle
                size = fit(pairs, high)
            keys = [k for pair in pairs[:size] for k in pair]
            page.append((side, keys))
            del pairs[:size]
        yield page
        room = 247


MEASURE = ContextVar("measure", default=None)  # a library build measures through its `BookLayout`


def _measure(markup):
    """Use the same renderer as the PDF. Only the register text goes to stdin."""
    if MEASURE.get():
        return MEASURE.get()(markup)
    try:
        import weasyprint
    except ImportError:
        if not shutil.which("uvx"):
            return {}
        result = subprocess.run(
            ["uvx", "--with", "weasyprint", "python", "-I", str(Path(__file__).with_name("book_measure.py"))],
            input=markup.encode(), stdout=subprocess.PIPE, check=True,
        )
        return json.loads(result.stdout)
    from .book_measure import row_heights
    return row_heights(weasyprint, markup)


def render_register(group: RegisterGroup, rows, locale, css, measure):
    t = strings_for(locale)
    sizes = {}
    if measure:
        sample = (f'<!doctype html><html lang="{html.escape(locale)}"><style>{css}</style>'
                  '<body><div class="kr"><div class="krcol">' + "".join(rows.values()) + '</div></div></body></html>')
        sizes = _measure(sample)
    # Standalone HTML is also available on machines without a PDF renderer.
    heights = {e.kekule: sizes.get(e.anchor_id, 9 + 3 * bool(e.vital_line) + 3 * bool(e.details))
               for e in group.entries}

    def column(side, keys, continued):
        side_label = "" if side is None else t["maternal_side" if side else "paternal_side"]
        if continued:
            side_label += f" ({t['continued']})"
        name = group.side_names.get(side, "")
        parts = [f'<div class="krcol {"mat" if side else "pat"}">',
                 f'<div class="krhead"><span>{side_label}</span>{html.escape(name)}</div>']
        for generation, members in groupby(keys, int.bit_length):
            members = list(members)
            label = f"{t['ancestor_prefix']} {members[0]}"
            if len(members) > 1:
                label += f"–{members[-1]}"
            parts.append(f'<div class="gen-band"><span>{label}</span>{generation_label(generation, locale)}</div>')
            last = None
            for _, parents in groupby(members, lambda k: k // 2):
                parents = list(parents)
                family = _family(parents[0], group.families)
                title, color = group.families.get(family, ("", ""))
                if not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
                    color = "var(--gold)" if side else "var(--accent)"
                if family != last and title:
                    parts.append(f'<div class="family"><strong><i style="background:{color}"></i>'
                                 f'{html.escape(title)}</strong></div>')
                parts.append(f'<div class="kin" style="--tone:{color}">' +
                             "".join(rows[k] for k in parents) + "</div>")
                last = family
        return "".join(parts) + "</div>"

    result = [f'<section id="{html.escape(group.group_id)}">']
    for i, page in enumerate(paginate(rows, heights, group.families)):
        result.append('<div class="kr">')
        if not i:
            note = f'<small>{t["register_privacy"]}</small>' if min(rows) > 1 else ""
            result.append(f'<h2 class="krTitle">{html.escape(group.title)}</h2>{note}')
        if page[0][0] is None:
            result.append(f'<div class="gen-band"><span>{t["ancestor_prefix"]} 1</span>'
                          f'{generation_label(1, locale)}</div>{rows[1]}')
        result.append('<div class="duo">' + "".join(column(side, keys, j > 0 and page[j-1][0] == side)
                                                    for j, (side, keys) in enumerate(page)
                                                    if side is not None) + "</div></div>")
    return "".join(result) + "</section>"


REGISTER_CSS = """
.kr {break-before:page}
.krTitle + small {display:block;margin:-3mm 0 2mm;font:italic 8pt var(--serif);color:var(--ink-soft)}
.krTitle{font: 19pt/1.1 var(--serif);margin:0 0 4mm;string-set:chapter-title content();bookmark-level:1}
.duo {display:flex;justify-content:space-between}
.krcol{width:83.8mm;flex:none}
.krhead{height:9mm;border-top:1.3pt solid var(--accent);padding-top:1.5mm;font: bold 13pt/1.15 var(--serif);box-sizing:border-box}
.krhead span{float:right; font: bold 7pt/1.5 var(--sans);text-transform:uppercase;letter-spacing:.07em;color:var(--ink-soft);padding-top:1mm}
.mat .krhead{border-color:var(--gold)}
.kr .gen-band{margin:0;box-sizing:border-box;height:6.5mm;line-height:4mm; padding:1.2mm 1.5mm;border-top:0;font-size:7.3pt;letter-spacing:.065em}
.kr .gen-band span{float:right;letter-spacing:0;font:7.2pt/4mm var(--mono);color:var(--ink-soft)}
.kr .bio-entry{display:block;position:relative;border:none;padding:.62mm 0 .62mm 12mm;line-height:1.15}
.kr .bio-no{position:absolute;left:1.55mm;top:.95mm;color:var(--ink-soft);padding:0;white-space:nowrap; font: bold 7pt/1.15 var(--mono)}
.kr .bio-name{font: bold 9.5pt/1.15 var(--serif)}
.kr .sc{font-variant-caps:normal;letter-spacing:0}
.kr .bio-vital{font-size:8.5pt;line-height:1.15}
.kr .bio-det{font-size:7.6pt;line-height:1.15}
.kr sup{font-size:6.5pt;vertical-align:1.8pt;line-height:0}
.kr .st-doc,.kr .st-prob,.kr .st-fam{width:4px;height:4px}
.kr .family {height:5.7mm;line-height:5.7mm;position:relative}
.kr .family:before {content:"";position:absolute;left:0;right:0;top:2.9mm;border-top:.55pt solid var(--line)}
.kr .family strong {position:relative;background:var(--paper);padding-right:2mm;font: bold 8.6pt/5.7mm var(--serif);color:var(--ink);letter-spacing:.025em;vertical-align:top}
.kr .family i {display:inline-block;width:2mm;height:2mm;margin:0 1.4mm 0 0}
.kr .kin {position:relative;padding:.55mm 0;break-inside:avoid}
.kr .kin+.kin {border-top:.5pt solid var(--line)}
.kr .kin:before {position:absolute;content:"";left:0;top:1.45mm;bottom:1.45mm;width:.65mm;background:var(--tone)}
.kr .duo{position:relative}
.kr .duo:before{content:"";position:absolute;top:0;bottom:0;left:50%;border-left:.45pt solid var(--line)}
"""
