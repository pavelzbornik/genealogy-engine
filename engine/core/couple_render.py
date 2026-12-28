"""Write a laid-out couple chart as HTML (one page box per sheet page) and, for .pdf paths, render it with WeasyPrint.

Cards, rules and connectors are an SVG layer; text is absolutely positioned HTML at the positions and sizes the
layout measured, one line per element, so the PDF keeps real, selectable text with the theme's fonts embedded.
Colours and font stacks come from the book theme.
"""
from __future__ import annotations

import html
import os
from typing import Callable, Dict, List, Optional

from .book_themes import get_theme
from .chart_plate import quiet_color
from .couple_layout import Line, Page, Shape, Sheet

UNCERTAIN = "#94600F"
_DASH = {"prob": "1.6 1.0", "fam": "0.35 0.7", "repeat": "1.2 0.8", "unknown": "0.9 0.9"}


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _colors(theme) -> Dict[str, str]:
    v = theme.css_vars
    return {
        "paper": v.get("--paper", "#FBF9F5"), "paper-deep": v.get("--paper-deep", "#F3EFE7"),
        "ink": v.get("--ink", "#1C1917"), "ink-soft": v.get("--ink-soft", "#6B635B"),
        "ink-faint": v.get("--ink-faint", "#9E958A"), "line": v.get("--line", "#D8D0C4"),
        "line-strong": v.get("--ink-faint", "#9E958A"), "accent": v.get("--accent", "#9E3B2B"),
        "gold": v.get("--gold", "#B08D57"),
        "quiet": quiet_color(theme),
        # Further branch and lineage colours of the radial charts, after the accent and gold.
        **{f"branch-{i}": v.get(f"--branch-{i}", d) for i, d in enumerate(_BRANCHES, start=3)},
    }


# Muted companions to the Heirloom terracotta and gold; a theme may set --branch-3 to --branch-8.
_BRANCHES = ("#5F7480", "#6F8466", "#7D5A78", "#A0763A", "#4F7C7A", "#A8656A")


def _mix(color: str, paper: str, share: float) -> str:
    """`share` of `color` over `paper`, as a solid colour for print."""
    if share >= 1 or not (color.startswith("#") and paper.startswith("#") and len(color) == len(paper) == 7):
        return color
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(paper[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(q + (p - q) * share):02X}" for p, q in zip(a, b))


def _named(color: str, c: Dict[str, str], default: str) -> str:
    """A theme colour by name, or a colour a chart brings itself."""
    return color if color.startswith("#") else c.get(color, c[default])


def _wedge_svg(w, c: Dict[str, str], sep: float) -> str:
    fill = _mix(c.get(w.color, c["paper-deep"]), c["paper"], w.tint)
    out = f'<path d="{w.path()}" fill="{fill}" fill-rule="evenodd" stroke="{c["paper"]}" stroke-width="{_f(sep)}"/>'
    if w.dashed:
        out += (f'<path d="{w.path()}" fill="none" stroke="{c["accent"]}" stroke-width="{_f(sep * 0.45)}" '
                f'stroke-dasharray="{_f(sep * 2)} {_f(sep * 1.5)}"/>')
    return out


def _side_color(side: str, c: Dict[str, str]) -> str:
    if side.startswith("#"):
        return side   # a lineage colour (the pedigree's bars)
    return c["accent"] if side == "a" else (c["gold"] if side == "b" else c["ink-faint"])


def _shape_svg(sh: Shape, c: Dict[str, str], sw: float, scale: float = 1.0) -> str:
    b = sh.box
    kind, ev = sh.kind, sh.evidence
    fill = "url(#hatch)" if sh.fill == "hatch" else c.get(sh.fill, c["paper"])
    stroke, width, dash = c["line"], sw * 0.7, ""
    if ev == "uncertain":   # someone behind an uncertain step
        stroke, width, dash = UNCERTAIN, sw * 1.6, f"{_f(sw * 11)} {_f(sw * 7)}"
    elif kind in ("partner", "person", "child") and ev == "doc":
        stroke, width = c["ink-soft"], sw
    elif ev in ("prob", "fam"):
        stroke, width, dash = c["ink-soft"], sw, _DASH[ev]
    elif kind == "repeat" or ev == "repeat":   # where dashes mean an uncertain step, a certain person has none
        stroke, width, dash = c["accent"], sw, "" if ev == "certain" else _DASH["repeat"]
    elif kind in ("unknown", "blank") or ev == "unknown":
        stroke, dash = c["ink-faint"], _DASH["unknown"]
    if kind == "chip":      # the ground of a word that stands on a connector
        return (f'<rect x="{_f(b.x)}" y="{_f(b.y)}" width="{_f(b.w)}" height="{_f(b.h)}" rx="{_f(b.h / 2)}" '
                f'fill="{sh.fill}"/>')
    if kind == "band":
        return (f'<rect x="{_f(b.x)}" y="{_f(b.y)}" width="{_f(b.w)}" height="{_f(b.h)}" '
                f'fill="{c.get(sh.fill, c["paper-deep"])}"/>')
    out = [f'<rect x="{_f(b.x)}" y="{_f(b.y)}" width="{_f(b.w)}" height="{_f(b.h)}" rx="{_f(min(0.8, b.h / 6))}" '
           f'fill="{fill}" stroke="{stroke}" stroke-width="{_f(width)}"'
           + (f' stroke-dasharray="{dash}"' if dash else "") + "/>"]
    if kind in ("partner", "person", "child", "withheld", "repeat") and sh.card is not None and ev != "uncertain":
        bar = (1.6 if b.w / scale > 50 else 1.0) * scale
        out.append(f'<rect x="{_f(b.x)}" y="{_f(b.y)}" width="{_f(bar)}" height="{_f(b.h)}" '
                   f'fill="{_side_color(sh.side, c)}"/>')
    if kind == "unnamed" or ev == "unnamed":
        out.append(f'<line x1="{_f(b.x)}" y1="{_f(b.y + 0.5)}" x2="{_f(b.x)}" y2="{_f(b.bottom - 0.5)}" '
                   f'stroke="#8A8278" stroke-width="{_f(sw * 3)}" stroke-linecap="round"/>' if sh.side == "a" else
                   f'<line x1="{_f(b.right)}" y1="{_f(b.y + 0.5)}" x2="{_f(b.right)}" y2="{_f(b.bottom - 0.5)}" '
                   f'stroke="#8A8278" stroke-width="{_f(sw * 3)}" stroke-linecap="round"/>')
    return "".join(out)


def _line_svg(ln: Line, c: Dict[str, str]) -> str:
    pts = " ".join(f"{_f(x)},{_f(y)}" for x, y in ln.points)
    width = ln.width_pt * 25.4 / 72
    dash = f' stroke-dasharray="{_f(width * 4)} {_f(width * 3)}"' if ln.dashed else ""
    if ln.dash:
        dash = f' stroke-dasharray="{_f(ln.dash[0])} {_f(ln.dash[1])}"'
    return (f'<polyline points="{pts}" fill="none" stroke="{_named(ln.color, c, "line")}" '
            f'stroke-width="{_f(width)}" stroke-linejoin="round"{dash}/>')


def _page_html(page: Page, sheet: Sheet, c: Dict[str, str], index: int) -> str:
    bleed = sheet.bleed_mm
    w, h = page.trim_w + 2 * bleed, page.trim_h + 2 * bleed
    scale = getattr(sheet, "paper_scale", None)      # an A size of the couple poster keeps its proportions
    sw = 0.25 * scale if scale else 0.25 if sheet.layout == "poster" else 0.18
    svg = [f'<svg class="sheet-art" xmlns="http://www.w3.org/2000/svg" width="{_f(w)}mm" height="{_f(h)}mm" '
           f'viewBox="{_f(-bleed)} {_f(-bleed)} {_f(w)} {_f(h)}">',
           '<defs><pattern id="hatch" patternUnits="userSpaceOnUse" width="1.6" height="1.6" '
           'patternTransform="rotate(45)"><rect width="1.6" height="1.6" fill="#EFE9DF"/>'
           '<line x1="0" y1="0" x2="0" y2="1.6" stroke="#A89B86" stroke-width="0.5"/></pattern></defs>',
           f'<rect x="{_f(-bleed)}" y="{_f(-bleed)}" width="{_f(w)}" height="{_f(h)}" fill="{c["paper"]}"/>']
    sep = 0.9 if sheet.layout == "poster" else 0.45
    svg += [_wedge_svg(wd, c, sep) for wd in getattr(page, "wedges", [])]
    svg += [_line_svg(ln, c) for ln in page.rules]
    svg += [_line_svg(ln, c) for ln in page.lines]
    svg += [f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(r)}" fill="{_named(color, c, "gold")}"/>'
            for x, y, r, color in page.dots]
    svg += [_shape_svg(sh, c, sw, scale or 1.0) for sh in page.cards + page.swatches]
    svg.append("</svg>")
    spans = []
    for t in page.texts:
        style = (f"left:{_f(t.x + bleed)}mm;top:{_f(t.y + bleed)}mm;font-size:{_f(t.size_pt)}pt;"
                 f"line-height:{_f(t.h)}mm;color:{_named(t.color, c, 'ink')};font-family:var(--{t.font})")
        if t.style == "bold":
            style += ";font-weight:700"
        elif t.style == "italic":
            style += ";font-style:italic"
        if t.tracking:
            style += f";letter-spacing:{_f(t.tracking)}mm"
        if t.rotate:
            # The box is the measured width, centred, so the rotation turns about the centre the layout measured.
            style += (f";width:{_f(t.w)}mm;text-align:center;transform-origin:50% 50%;"
                      f"transform:rotate({_f(t.rotate)}deg)")
        spans.append(f'<span style="{style}">{_esc(t.text)}</span>')
    side = " left" if sheet.layout == "spread" and index == 0 else (" right" if sheet.layout == "spread" else "")
    return (f'<section class="sheet-page{side}"><div class="sheet-bleed">' + "".join(svg) + "".join(spans)
            + "</div></section>")


def chart_html(sheet: Sheet, theme: Optional[str] = None) -> str:
    th = get_theme(theme)
    c = _colors(th)
    page = sheet.pages[0]
    bleed = sheet.bleed_mm
    trim_w, trim_h = _f(page.trim_w), _f(page.trim_h)
    full_w, full_h = _f(page.trim_w + 2 * bleed), _f(page.trim_h + 2 * bleed)
    chart = sheet.chart
    title = chart.title or chart.project_name
    # The page box is the trim, so the PDF's TrimBox is the trim and its MediaBox and BleedBox add the bleed. The
    # artwork is drawn at trim plus bleed and shifted out into the bleed.
    css = f"""
  @page {{ size: {trim_w}mm {trim_h}mm; margin: 0; bleed: {_f(bleed)}mm; }}
  :root {{ --serif: {sheet.fonts['serif']}; --sans: {sheet.fonts['sans']}; --mono: {sheet.fonts['mono']}; }}
  html, body {{ margin: 0; padding: 0; background: {c['paper']}; }}
  .sheet-page {{ position: relative; width: {trim_w}mm; height: {trim_h}mm; page-break-after: always;
    break-after: page; }}
  .sheet-page:last-child {{ page-break-after: auto; break-after: auto; }}
  .sheet-bleed {{ position: absolute; left: -{_f(bleed)}mm; top: -{_f(bleed)}mm; width: {full_w}mm; height: {full_h}mm;
    overflow: hidden; }}
  .sheet-art {{ position: absolute; left: 0; top: 0; }}
  .sheet-page span {{ position: absolute; white-space: pre; font-kerning: none; }}
  @media screen {{ body {{ background: #ddd; }} .sheet-page {{ width: {full_w}mm; height: {full_h}mm; margin: 8mm auto;
    box-shadow: 0 1mm 4mm #0003; }} .sheet-bleed {{ left: 0; top: 0; }} }}
"""
    pages: List[str] = [_page_html(p, sheet, c, i) for i, p in enumerate(sheet.pages)]
    return (f'<!doctype html><html lang="{_esc(chart.locale)}"><head><meta charset="utf-8">'
            f"<title>{_esc(title)}</title><style>{css}</style></head><body>" + "".join(pages) + "</body></html>")


def write_chart(sheet: Sheet, out_path: str, theme: Optional[str] = None,
                check: Optional[Callable[[str], None]] = None) -> Dict[str, Optional[str]]:
    """Write HTML next to (or as) `out_path`, then a PDF when `out_path` ends in .pdf. `check` sees the markup
    first and may raise to stop the export before anything is written."""
    markup = chart_html(sheet, theme)
    if check is not None:
        check(markup)
    out_abs = os.path.abspath(out_path)
    wants_pdf = out_abs.lower().endswith(".pdf")
    html_path = os.path.splitext(out_abs)[0] + ".html" if wants_pdf else out_abs
    os.makedirs(os.path.dirname(html_path) or ".", exist_ok=True)
    with open(html_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(markup)
    if not wants_pdf:
        return {"html": html_path, "pdf": None}
    from .export_book import render_pdf_from_html

    render_pdf_from_html(html_path, out_abs)
    return {"html": html_path, "pdf": out_abs}
