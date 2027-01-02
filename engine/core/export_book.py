"""Fine-press editorial genealogy book HTML and WeasyPrint PDF exporter.

Consumes a canonical BookModel (engine.core.book_model) and a pluggable
ThemeAdapter (engine.core.book_themes) to render a print- or mobile-optimized
HTML/CSS Paged Media book with zero SVG <text> elements.
"""
from __future__ import annotations

import base64
import contextvars
import hashlib
import html as html_mod
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .publication_privacy import PRIVACY_API_VERSION, SharedEditionBlocked, clearance_problems, record_problems
from . import book_branches
from .book_coverage import coverage_text
from .book_reader import reader_pages
from .book_proof import proof_checks
from .book_reading import FAN_CSS, INDEX_CSS, READING_CSS, fan_cover, person_index, prose, reading_pages
from .book_trees import TREE_CSS, render_trees
from .book_register import MEASURE, REGISTER_CSS, generation_label, render_register
from .book_geography import label_positions, project, static_map
from .book_model import (
    ArchivalPlate,
    BioEntry,
    BookChapter,
    BookModel,
    PERSON_ROUTE,
    RECORD_ROUTE,
    STORY_ROUTE,
    PedigreePlate,
    SurnameProfile,
    StoryBlock,
    build_book_model,
    cited_records,
    linked_ids,
    strings_for,
)
from .book_themes import ThemeAdapter, get_theme


def _esc(s: Any) -> str:
    return html_mod.escape(str(s or ""))


def _file_uri(path: str) -> str:
    abs_p = os.path.abspath(path).replace("\\", "/")
    if not abs_p.startswith("/"):
        abs_p = "/" + abs_p
    return f"file://{abs_p}"


# The source files of the images one export prints.
_USED_IMAGES: contextvars.ContextVar[Optional[Set[str]]] = contextvars.ContextVar("book_images", default=None)


def _orientation_segment(tiff: bytes) -> bytes:
    """Rebuild EXIF with just the orientation. Never copy a camera directory or its thumbnail."""
    if tiff[:4] not in (b"II*\0", b"MM\0*"):
        return b""
    order = "<" if tiff[:2] == b"II" else ">"
    try:
        offset, = struct.unpack_from(order + "I", tiff, 4)
        count, = struct.unpack_from(order + "H", tiff, offset)
        for i in range(count):
            tag, kind, n, value = struct.unpack_from(order + "HHIH", tiff, offset + 2 + i * 12)
            if (tag, kind, n) == (0x112, 3, 1) and 2 <= value <= 8:
                entry = struct.pack("<HHIHH", tag, kind, n, value, 0)
                return b"\xff\xe1\x00\x22Exif\0\0II*\0\x08\0\0\0\x01\0" + entry + bytes(4)
    except struct.error:
        pass  # A broken directory carries no usable orientation.
    return b""


def _book_jpeg(data: bytes) -> bytes:
    """Keep the original scans and the display hints that a full metadata strip would lose."""
    # Between scans, even a progressive JPEG can carry more comments or APP segments.
    # Skip stuffed FF bytes, fill bytes and restart markers in the compressed data.
    marker = re.compile(rb"\xff([^\x00\xff\xd0-\xd7])")
    out = bytearray(data[:2])
    start = 2
    while match := marker.search(data, start):
        out.extend(data[start:match.start()])
        code = match[1][0]
        start = match.end()
        if code == 0xD9:
            return bytes(out) + b"\xff\xd9"
        if code in (0x01, 0xD8):
            out.extend(match[0])
            continue
        length = int.from_bytes(data[start:start + 2], "big")
        end = start + length
        if length < 2 or end > len(data):
            raise ValueError("Invalid JPEG segment length")
        payload = data[start + 2:end]
        if code == 0xE1 and payload.startswith(b"Exif\0\0"):
            out.extend(_orientation_segment(payload[6:]))
        elif code == 0xEE and payload.startswith(b"Adobe") and len(payload) == 12:
            # WeasyPrint needs APP14 to interpret inverted CMYK samples.
            out.extend(data[match.start():end])
        elif code == 0xE0 and payload.startswith(b"JFIF\0") and len(payload) >= 14:
            out.extend(b"\xff\xe0\x00\x10" + payload[:12] + b"\0\0")
        elif not (0xE0 <= code <= 0xEF or code == 0xFE):
            out.extend(data[match.start():end])
        start = end
    raise ValueError("Missing JPEG end marker")


def _original_size_uri(src_path: str, thumb_dir: Optional[str]) -> str:
    # WeasyPrint can embed the entire JPEG verbatim. Other formats are decoded to pixels.
    with open(src_path, "rb") as source:
        if source.read(2) != b"\xff\xd8":
            return _file_uri(src_path)
        original = b"\xff\xd8" + source.read()
    clean = _book_jpeg(original)
    if clean == original:
        return _file_uri(src_path)
    if not thumb_dir:
        return "data:image/jpeg;base64," + base64.b64encode(clean).decode("ascii")
    os.makedirs(thumb_dir, exist_ok=True)
    dst = os.path.join(thumb_dir, hashlib.sha256(clean).hexdigest() + ".jpg")
    if not os.path.isfile(dst):
        with tempfile.TemporaryDirectory(dir=thumb_dir) as work:
            new = os.path.join(work, "image.jpg")
            with open(new, "wb") as target:
                target.write(clean)
            os.replace(new, dst)
    return _file_uri(dst)


def _prepare_image_uri(src_path: Optional[str], thumb_dir: Optional[str], max_dim: str = "1100x760>", quality: int = 78) -> str:
    if not src_path or not os.path.isfile(src_path):
        return ""
    used = _USED_IMAGES.get()
    if used is not None:
        used.add(os.path.abspath(src_path))
    if not thumb_dir or not shutil.which("magick"):
        return _original_size_uri(src_path, thumb_dir)
    os.makedirs(thumb_dir, exist_ok=True)
    digest = hashlib.sha1(f"oriented:{src_path}:{max_dim}:{quality}".encode("utf-8")).hexdigest()[:12]
    dst = os.path.join(thumb_dir, f"{digest}.jpg")
    if not os.path.isfile(dst):
        # Other processes may be making the same picture: it appears only when it is complete.
        new = f"{dst}.{os.getpid()}.jpg"
        try:
            res = subprocess.run(
                ["magick", src_path, "-auto-orient", "-strip", "-resize", max_dim, "-quality", str(quality), new],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except OSError:
            res = None
        if res is None or res.returncode != 0 or not os.path.isfile(new):
            if os.path.isfile(new):
                os.unlink(new)
            return _original_size_uri(src_path, thumb_dir)
        os.replace(new, dst)
    return _file_uri(dst)


def _emphasis(text):
    text = _esc(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    return text


def _render_md_inline(text: str, model: BookModel, print_prose=False) -> str:
    """Convert inline markdown (**bold**, *italic*, [label](url)) with internal link rewriting."""
    tokens: List[str] = []

    def repl_link(m: re.Match) -> str:
        label = m.group(1)
        url = m.group(2).strip()
        idx = len(tokens)
        if record := RECORD_ROUTE.fullmatch(url):
            rec_id = record[1]
            sno = model.source_no_by_record.get(rec_id)
            if sno:
                src = model.sources[sno - 1]
                if src.url:
                    tokens.append(
                        f'{_emphasis(label)}<a class="sup-ref" href="{_esc(src.url)}" target="_blank"><sup>{sno}</sup></a>'
                    )
                else:
                    tokens.append(f'{_emphasis(label)}<a class="sup-ref" href="#src-{sno}"><sup>{sno}</sup></a>')
            else:
                tokens.append(_emphasis(label))
        elif person := PERSON_ROUTE.fullmatch(url):
            slug = person[1]
            anchor = model.person_anchor_by_slug.get(slug)
            if anchor:
                tokens.append(f'<a class="in-ref" href="#{_esc(anchor)}">{_emphasis(label)}</a>')
            else:
                tokens.append(_emphasis(label))
        elif story := STORY_ROUTE.fullmatch(url):
            if any(sb.side_key == story[1] for ch in model.chapters for sb in ch.stories):
                tokens.append(f'<a class="story-ref" href="#side-{_esc(story[1])}">{_emphasis(label)}</a>')
            else:
                tokens.append(_emphasis(label))
        elif url.startswith(("http://", "https://")) and url not in model.withheld_urls:
            tokens.append(f'<a class="ext-ref" href="{_esc(url)}" target="_blank">{_emphasis(label)}</a>')
        else:
            tokens.append(_emphasis(label))
        return f"\x00TOK{idx}\x00"

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)
    text = _emphasis(prose(text, model.locale) if print_prose else text)
    for idx, val in enumerate(tokens):
        text = text.replace(f"\x00TOK{idx}\x00", val)
    return text


def _render_choropleth_svg(sp: SurnameProfile, theme: ThemeAdapter) -> str:
    """Render a <path>-only choropleth SVG (zero SVG <text>)."""
    if not sp.geo_file or not os.path.isfile(sp.geo_file):
        return ""
    with open(sp.geo_file, "r", encoding="utf-8") as f:
        geo = json.load(f)
    vb = geo.get("viewBox", "0 0 480 275")
    ramp = theme.map_ramp if len(theme.map_ramp) == 5 else ["#9E3B2B", "#997654", "#C2AA8D", "#DDD3C4", "#EFECE5"]
    # Thresholds per provider
    thresholds = [150, 100, 50, 30] if sp.provider == "fr-insee" else [25, 10, 5, 1]
    top_code = max(sp.regions.items(), key=lambda kv: kv[1])[0] if sp.regions else ""

    paths: List[str] = []
    hi_paths: List[str] = []
    for code, info in (geo.get("regions") or {}).items():
        d = info.get("d") or info.get("path") or ""
        if not d:
            continue
        cnt = int(sp.regions.get(str(code), 0))
        if cnt >= thresholds[0]:
            fill = ramp[0]
        elif cnt >= thresholds[1]:
            fill = ramp[1]
        elif cnt >= thresholds[2]:
            fill = ramp[2]
        elif cnt >= thresholds[3]:
            fill = ramp[3]
        else:
            fill = ramp[4]
        if str(code) == top_code and cnt > 0:
            hi_paths.append(
                f'<path d="{d}" fill="{fill}" stroke="{theme.map_highlight_stroke}" stroke-width="1.5"/>'
            )
        else:
            paths.append(f'<path d="{d}" fill="{fill}" stroke="{theme.map_stroke}" stroke-width="0.55"/>')

    return (
        f'<svg viewBox="{vb}" width="100%" xmlns="http://www.w3.org/2000/svg" class="atlas-svg">'
        + "".join(paths)
        + "".join(hi_paths)
        + "</svg>"
    )


def _render_fan_svg(model: BookModel, theme: ThemeAdapter) -> str:
    """Use the web poster's 360° Kekulé sectors, with selectable HTML labels."""
    paper = theme.css_vars.get("--paper", "#FBF9F5")
    prefix = strings_for(model.locale)["ancestor_prefix"]
    rings = [0, 60, 127, 210, 302, 400]
    shapes, labels = [], []

    def point(radius, degrees):
        rad = math.radians(degrees)
        return 400 + radius * math.cos(rad), 400 + radius * math.sin(rad)

    for slot in model.fan_wedges:
        g = slot.gen - 1
        inner, outer = rings[g:g + 2]
        step = 360 / (2 ** g)
        start = 180 + slot.index * step
        end = start + step
        mid = (start + end) / 2
        if g == 0:
            shapes.append(f'<circle cx="400" cy="400" r="{outer}" fill="{paper}"/>')
            x = y = 400
            angle = 0
        else:
            a, b = point(inner, start)
            c, d = point(outer, start)
            e, f = point(outer, end)
            h, j = point(inner, end)
            path = (f"M{a},{b} L{c},{d} A{outer},{outer} 0 0 1 {e},{f} "
                    f"L{h},{j} A{inner},{inner} 0 0 0 {a},{b} Z")
            opacity = .46 if g == 3 else .29
            shapes.append(f'<path d="{path}" fill="{slot.color}" fill-opacity="{opacity}" stroke="{paper}" stroke-width="3"/>')
            x, y = point((inner + outer) / 2, mid)
            angle = (mid % 180) - 90
        href = f' href="#{_esc(slot.anchor)}"' if slot.anchor else ""
        labels.append(
            f'<a class="fan-person" style="left:{x/8}%;top:{y/8}%;'
            f'transform:translate(-50%, -50%) rotate({angle}deg)"{href}>'
            f'<small>{prefix} {slot.kekule}</small><strong>{_esc(slot.name)}</strong>'
            f'<small>{_esc(slot.years)}</small></a>'
        )
    return ('<div class="fan-wheel"><svg viewBox="0 0 800 800" width="100%" height="100%" '
            'xmlns="http://www.w3.org/2000/svg">' + "".join(shapes) + "</svg>" + "".join(labels) + "</div>")


def _render_4gen_plate(plate: PedigreePlate, prefix: str) -> str:
    cols_html: List[str] = []
    for depth, col in enumerate(plate.columns):
        cells: List[str] = []
        for slot in col:
            if slot.is_empty:
                cells.append(f'<div class="p4-cell d{depth} empty"><span class="p4-k">{prefix} {slot.kekule}</span> —</div>')
                continue
            link_html = (
                f'<a class="p4-link" href="{_esc(slot.link_href)}">{_esc(slot.link_label)}</a>'
                if slot.link_label and slot.link_href
                else ""
            )
            meta = slot.years + (f" · {slot.place}" if slot.place else "")
            cells.append(
                f'<div class="p4-cell d{depth}" style="border-left-color:{_esc(slot.color)}">'
                f'<div class="p4-top"><span class="p4-k">{prefix} {slot.kekule}</span>{link_html}</div>'
                f'<strong class="p4-nm">{_esc(slot.name)}</strong>'
                f'<div class="p4-meta">{_esc(meta)}</div>'
                f"</div>"
            )
        cols_html.append('<div class="p4-col">' + "".join(cells) + "</div>")

    bread = f'<div class="plate-bread">{_esc(plate.breadcrumb)}</div>' if plate.breadcrumb else ""
    return (
        f'<section class="ped-plate" id="{_esc(plate.plate_id)}">'
        f"{bread}"
        f'<h3 class="plate-title">{_esc(plate.title)} <span class="plate-sub">{_esc(plate.subtitle)}</span></h3>'
        f'<div class="p4-grid">{"".join(cols_html)}</div>'
        f"</section>"
    )


MAP_CSS = """
.named-map .map-row {display:block}
.named-map .map-key {display:none}
.named-map .plot {width:160mm;height:96mm;margin:auto}
.named-map .topo {opacity:.78}
.map-label {position:absolute;background:#fffaf0;color:#28231f;font:bold 9.5pt/1.25 var(--sans);
    padding:.3mm 1mm;white-space:nowrap;transform:translateY(-50%)}
.named-map .endpoints {border-top:.65pt solid var(--gold);padding-top:2mm;margin-top:3mm;font-size:10pt}
.historical {text-align:center}
.map-overview {position:relative;display:inline-block;max-width:100%;vertical-align:top}
.map-overview span {position:absolute;left:30%;top:30%;width:40%;height:40%;border:1.3pt solid #fff9db;
    outline:1.1pt solid #773022}
.historical figcaption {display:flex;align-items:center;text-align:left;gap:5mm;font-size:9pt}
.map-detail {width:55%;flex:none;overflow:hidden}
.map-detail img {width:100%;max-height:68mm;object-fit:contain;transform:scale(2.5)}
.historical figcaption>div:last-child {flex:1}
"""


def _render_geography(geo, t, thumb_dir, theme, basemap=False, print_map=False):
    """Return a place introduction, locator and plates to place in the narrative."""
    intro = ""
    if geo.title:
        intro = f'<h3 class="sn-head">{_esc(geo.title)}</h3><p class="story-lead">{_esc(geo.intro)}</p>'
    plates = []
    for key, name, path, caption in geo.plates:
        uri = _prepare_image_uri(path, thumb_dir, max_dim="2000x1500>", quality=91)
        if not uri:
            continue
        overview = f'<img src="{_esc(uri)}" alt="{_esc(name)}"/>'
        credit = f'<strong>{_esc(name)}</strong> · {_esc(caption)}'
        if print_map:
            overview = f'<div class="map-overview">{overview}<span></span></div>'
            credit = (f'<div class="map-detail"><img src="{_esc(uri)}" alt=""/></div>'
                      f'<div>{credit}</div>')
        plate = f'<figure class="historical">{overview}<figcaption>{credit}</figcaption></figure>'
        if key == geo.origin_id:
            intro += plate
        else:
            plates.append((key, name, plate))
    locator = ""
    if len(geo.points) > 1:
        positions, units_per_km, bbox = project(geo.points)
        background = credit = ""
        if basemap:
            uri = static_map(bbox, thumb_dir)
            background = f'<img class="topo" alt="" src="{_esc(uri)}"/>'
            credit = '<div class="map-credit">Esri World Topographic Map · Esri, HERE, Garmin, USGS, © OpenStreetMap contributors</div>'
        ink = theme.css_vars["--accent"]
        marks, legend, paths = [], [], []
        distance = 10 ** math.floor(math.log10(65 / units_per_km))
        distance *= max(n for n in (1, 2, 5) if n * distance * units_per_km <= 65.001)
        bar = 100 * distance * units_per_km / 300
        scale = f'<span class="map-scale" style="width:{bar:.2f}%">{distance:g} km</span>'
        for x in range(50, 300, 50):
            paths.append(f'<path d="M{x},0 v180" stroke="{ink}" stroke-opacity=".13" stroke-width=".6"/>')
        for y in range(30, 180, 30):
            paths.append(f'<path d="M0,{y} h300" stroke="{ink}" stroke-opacity=".13" stroke-width=".6"/>')
        names = {p[0]: p[1] for p in geo.points}
        note = ""
        for person, birth, death, a, b in geo.journeys:
            x, y = positions[a]
            u, v = positions[b]
            paths.append(f'<path class="life-path" d="M{x},{y} L{u},{v}" stroke="{ink}" stroke-dasharray="3 3" fill="none"/>')
            note = (f'<p class="endpoints">{_esc(person)} · * {birth} {_esc(names[a])} &nbsp; '
                    f'† {death} {_esc(names[b])}<br>{_esc(t["endpoints"])}</p>')
        labels = label_positions(geo.points, positions) if print_map else {}
        endpoints = {k for journey in geo.journeys for k in journey[-2:]}
        used = []
        for i, (key, name, _, _) in enumerate(geo.points, 1):
            x, y = positions[key]
            if labels:
                u, v, left = labels[key]
                paths.append(f'<path d="M{x},{y} L{u},{v}" stroke="#723523" stroke-width=".8"/>'
                             f'<circle cx="{x}" cy="{y}" r="2.9" fill="#943720" stroke="white"/>')
                if key in endpoints:
                    paths.append(f'<circle cx="{x}" cy="{y}" r="5" stroke="#943720" fill="none"/>')
                side = f"left:{u/3}%" if left == u else f"right:{100-u/3}%"
                marks.append(f'<span class="map-label" style="{side};top:{v/1.8}%">{_esc(name)}</span>')
                continue
            # Move crowded numbers, keeping the leader anchored to the true position.
            u, v = x, y
            for radius in (0, 20, 40, 60):
                candidates = [(x + radius * math.cos(j * math.pi / 6),
                               y + radius * math.sin(j * math.pi / 6)) for j in range(12)]
                free = [(a, b) for a, b in candidates if 10 <= a <= 290 and 10 <= b <= 170
                        and all(math.hypot(a-c, b-d) >= 19 for c, d in used)]
                if free:
                    u, v = free[0]
                    break
            used.append((u, v))
            paths.append(f'<path d="M{x},{y} L{u},{v}" stroke="{ink}"/><circle cx="{x}" cy="{y}" r="2" fill="{ink}"/>')
            marks.append(f'<b style="left:{u/3}%;top:{v/1.8}%">{i}</b>')
            legend.append(f'<div><strong>{i:02d}</strong> &nbsp; {_esc(name)}</div>')
        locator = (
            f'<section class="locator"><div class="kicker">{_esc(t["places_map"])}</div>'
            f'<div class="map-row"><div class="plot">{background}<svg width="100%" height="100%" viewBox="0 0 300 180">'
            + "".join(paths) + '</svg>' + scale + "".join(marks) + '</div><div class="map-key">'
            + "".join(legend) + '</div></div>' + credit + note + '</section>'
        )
        if labels:
            locator = f'<div class="named-map">{locator}</div>'
    return intro, locator, plates


def _decades(sp, t):
    if not sp.decades:
        return ""
    peak = max(1, max(value for _, value in sp.decades))
    cells = "".join(
        f'<td><span class="decade-count">{value}</span><div style="height:{value / peak * 23:.2f}mm"></div></td>'
        for _, value in sp.decades
    )
    labels = "".join(f'<td>{_esc(year)}</td>' for year, _ in sp.decades)
    caption = t["residents"] if sp.provider == "cz-mvcr" else t["births"]
    return (f'<section class="decades"><div class="kicker">{_esc(caption)} · {_esc(sp.edition)}</div>'
            f'<table><tr>{cells}</tr><tr>{labels}</tr></table></section>')


def _render_surname_spread(sp: SurnameProfile, theme: ThemeAdapter, t: Dict[str, str], model: BookModel) -> str:
    svg = _render_choropleth_svg(sp, theme) if sp.regions else ""
    if not (svg or sp.decades or sp.meaning.strip() or sp.origin_text.strip() or sp.variants):
        return ""
    section_class = "surname-block" if svg or sp.decades else "surname-note"
    labels = ("150+", "100–149", "50–99", "30–49", "0–29") if sp.provider == "fr-insee" else ("25+", "10–24", "5–9", "1–4", "0")
    legend = "".join(f'<span style="border-color:{color}">{label}</span>' for label, color in zip(labels, theme.map_ramp))
    provider = {"cz-mvcr": "MV ČR", "fr-insee": "INSEE"}.get(sp.provider, sp.provider)
    meaning = (t["possible"] + " · " if sp.possible else "") + sp.meaning
    origin = _render_md_inline(sp.origin_text, model)
    total = format(sp.total, ",").replace(",", "\u00a0")
    credit = sp.attribution.replace("Outlines:", t["outlines"] + ":")
    variants = f' <span class="sn-var">({", ".join(_esc(v) for v in sp.variants[:5])})</span>' if sp.variants else ""
    top_str = " · ".join(f"<strong>{_esc(nm)}</strong> ({cnt})" for nm, cnt in sp.top_regions[:4])
    spellings = " · ".join(f"{_esc(name)} ({count})" for name, count in sp.by_name)
    comparison = coverage_text(sp, model.locale)
    coverage_html = ""
    if comparison:
        label, value, note = comparison
        coverage_html = (
            f'<div class="sn-coverage">{_esc(label)} <strong>{_esc(value)}</strong>'
            + (f'<div>{_esc(note)}</div>' if note else "") + "</div>"
        )
    origin_src = f'<div class="sn-src">{_render_md_inline(", ".join(sp.origin_sources), model)}</div>' if sp.origin_sources else ""
    return (
        f'<section class="{section_class}">'
        f'<div class="kicker">{_esc(t["surname_kicker"])}</div>'
        f'<h3 class="sn-head">{_esc(sp.display_name)}{variants}</h3>'
        + (f'<div class="sn-meaning">{_emphasis(meaning)}</div>' if sp.meaning else "")
        + (f'<p class="prose-p">{origin}</p>' if sp.origin_text else "")
        + origin_src
        + (
            f'<div class="atlas-wrap">'
            f'<div class="kicker">{_esc(t["map_kicker"])} · {total} {_esc(t["carriers"]) if sp.provider == "cz-mvcr" else ""} · {_esc(provider)} {_esc(sp.edition)}</div>'
            f'<div class="atlas-top">{spellings}</div>'
            f'{svg}<div class="atlas-key">{legend}</div><div class="atlas-top">{_esc(credit)}</div>'
            + (f'<div class="atlas-top">{top_str}</div>' if top_str else "")
            + "</div>"
            if svg
            else ""
        )
        + coverage_html
        + _decades(sp, t)
        + "</section>"
    )


PLATE_COLUMN_MM = 174.0  # A4 with 18 mm margins
PLATE_MAX_MM = 78.0
PLATE_MAX_MOBILE_MM = 54.0
PLATE_STRIP_DIM = "2050x820>"  # 300 ppi across the column
PLATE_WHOLE_SHARE = 0.85  # a box this large only frames the picture
PLATE_KEEP_CHARS = 900  # a longer text may run on to the next page


def _plate_size(plate: ArchivalPlate) -> Optional[Tuple[int, int]]:
    from .gedcom_package import check_image

    info = check_image(plate.crop_path, profile="local")
    return (info["width"], info["height"]) if info.get("width") and info.get("height") else None


def _mark_html(box: Sequence[float]) -> str:
    left, top, right, bottom = (v * 100 for v in box)
    return (f'<i class="plate-mark" style="left:{left:.4g}%;top:{top:.4g}%;'
            f'width:{right - left:.4g}%;height:{bottom - top:.4g}%"></i>')


def _render_plates_gallery(
    plates: Sequence[ArchivalPlate],
    t: Dict[str, str],
    thumb_dir: Optional[str],
    profile: str,
    *,
    inline: bool = False,
) -> str:
    if not plates:
        return ""
    default_dim = "1200x820>" if profile == "print" else "760x540>"
    qual = 82 if profile == "print" else 72
    cards: List[str] = []
    first_long = False
    for pl in plates:
        size = _plate_size(pl) if pl.boxes or pl.text else None
        ratio = size[0] / size[1] if size else 0.0
        # A strip as wide as the page needs more pixels than a whole register page 78 mm high.
        strip = profile == "print" and ratio > PLATE_COLUMN_MM / PLATE_MAX_MM
        uri = _prepare_image_uri(pl.crop_path, thumb_dir, max_dim=PLATE_STRIP_DIM if strip else default_dim, quality=qual)
        if not uri:
            continue
        link_html = (
            f' · <a class="ext-ref" href="{_esc(pl.url)}" target="_blank">{_esc(pl.portal)} — {_esc(t["open_original"])} ↗</a>'
            if pl.url
            else ""
        )
        src_ref = f" · R {pl.source_no}" if pl.source_no else ""
        long = len(pl.text) > PLATE_KEEP_CHARS
        first_long = first_long or long and not cards
        picture = f'<img class="art-plate" src="{_esc(uri)}" alt="{_esc(pl.title)}"/>'
        marks = [_mark_html(b) for b in pl.boxes if (b[2] - b[0]) * (b[3] - b[1]) < PLATE_WHOLE_SHARE] if size else []
        if marks:
            # The marks are placed in percent, so their frame must be exactly as large as the picture.
            tallest = PLATE_MAX_MOBILE_MM if profile == "mobile" else PLATE_MAX_MM
            width = min(tallest * ratio, size[0] / 96 * 25.4)
            picture = f'<div class="plate-frame" style="max-width:{width:.1f}mm">{picture}{"".join(marks)}</div>'
        cards.append(
            f'<figure class="plate-fig{" plate-long" if long else ""}">{picture}'
            f'<figcaption class="plate-cap">'
            f'<div class="plate-tag">{_esc(t["plate_label"])} {pl.plate_no} · {_esc(pl.title)}</div>'
            + (f'<div class="plate-sum">{_esc(pl.summary)}</div>' if pl.summary else "")
            + (f'<div class="plate-text"><b>{_esc(t["plate_" + pl.text_kind])}</b>{_esc(pl.text)}</div>' if pl.text else "")
            + f'<div class="plate-meta">{_esc(pl.date_str)}{(" · " + _esc(pl.volume)) if pl.volume else ""}{src_ref}{link_html}</div>'
            f"</figcaption></figure>"
        )
    if not cards:
        return ""
    if not inline:
        start = "gallery-start" + (" plate-long" if first_long else "")
        cards[0] = f'<div class="{start}"><div class="kicker">{_esc(t["plates_heading"])}</div>{cards[0]}</div>'
    return '<section class="plates-section">' + "".join(cards) + "</section>"


_PHOTO_HEADINGS = {"cs": "Fotografie", "fr": "Photographies", "en": "Photographs"}


# Pictures inside a story sit in the prose column of the print page (A4, 18 mm margins, 34 mm gutter).
PHOTO_COLUMN_MM = 140.0
PHOTO_GAP_MM = 6.0
PHOTO_MAX_SINGLE_MM = 120.0
PHOTO_MAX_ROW_MM = 95.0
PHOTO_MIN_MM = 50.0
PHOTO_TARGET_PPI = 300
PHOTO_LOW_PPI = 200
# A paragraph this short (about eight lines of print) moves to the next page with the pictures attached to it,
# rather than being left at the foot of a page. Longer prose keeps flowing.
PHOTO_KEEP_CHARS = 700


def photo_layout(photos: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Printed size of pictures shown side by side in one row: one shared height, aspect ratios kept, no wider than
    the prose column, and no larger than 300 effective ppi allows, so a picture is never enlarged past its pixels.
    A picture smaller than the minimum height is printed at that height and flagged as low resolution."""
    known = [p for p in photos if p.get("width_px") and p.get("height_px")]
    if len(known) != len(photos) or not photos:
        return [{"width_mm": None, "height_mm": None, "effective_ppi": None, "low_resolution": False} for _ in photos]
    ratios = [p["width_px"] / p["height_px"] for p in photos]
    cap = PHOTO_MAX_SINGLE_MM if len(photos) == 1 else PHOTO_MAX_ROW_MM
    fit = (PHOTO_COLUMN_MM - PHOTO_GAP_MM * (len(photos) - 1)) / sum(ratios)
    sharp = min(p["height_px"] / PHOTO_TARGET_PPI * 25.4 for p in photos)
    height = max(min(cap, fit, sharp), min(PHOTO_MIN_MM, fit))
    out = []
    for p, ratio in zip(photos, ratios):
        ppi = int(round(p["height_px"] / (height / 25.4)))
        out.append({"width_mm": round(height * ratio, 1), "height_mm": round(height, 1),
                    "effective_ppi": min(ppi, PHOTO_TARGET_PPI), "low_resolution": ppi < PHOTO_LOW_PPI})
    return out


def _render_story_photos(photos: Sequence[Dict[str, Any]], thumb_dir: Optional[str], profile: str) -> str:
    """One row of pictures, each with its caption, kept together on a page."""
    sizes = photo_layout(photos) if profile == "print" else [{"width_mm": None}] * len(photos)
    figures: List[str] = []
    for photo, size in zip(photos, sizes):
        if size["width_mm"]:
            px = int(round(size["width_mm"] / 25.4 * PHOTO_TARGET_PPI))
            uri = _prepare_image_uri(photo.get("path"), thumb_dir, max_dim=f"{px}x{px * 4}>", quality=90)
            style = f' style="width:{size["width_mm"]}mm"'
            # The stored dimensions can precede a quarter turn from the camera orientation.
            img_style = f' style="width:{size["width_mm"]}mm;height:{size["height_mm"]}mm;object-fit:contain"'
        else:
            uri = _prepare_image_uri(photo.get("path"), thumb_dir, max_dim="1600x1600>", quality=88)
            style = img_style = ""
        if not uri:
            continue
        caption = photo.get("caption") or ""
        figures.append(f'<figure class="story-photo"{style}><img src="{_esc(uri)}" alt="{_esc(caption)}"{img_style}/>'
                       + (f'<figcaption class="plate-tag">{_esc(caption)}</figcaption>' if caption else "")
                       + "</figure>")
    return f'<div class="story-photos">{"".join(figures)}</div>' if figures else ""


def _render_photo_gallery(photos: Sequence[Dict[str, Any]], locale: str, thumb_dir: Optional[str], profile: str) -> str:
    """Pictures the owner approved but did not place in a story, one per row, sized like placed pictures."""
    rows = [row for row in (_render_story_photos([photo], thumb_dir, profile) for photo in photos) if row]
    if not rows:
        return ""
    heading = _PHOTO_HEADINGS.get(locale, _PHOTO_HEADINGS["en"])
    return (f'<section class="photos-section"><div class="gallery-start"><div class="kicker">{_esc(heading)}</div>'
            f'{rows[0]}</div>{"".join(rows[1:])}</section>')


def _story_heading(title: str, mobile: bool = False) -> str:
    """Use a marginal locator without duplicating dates in print or bookmarks."""
    cue = re.search(r"\b[12]\d{3}(?:[–-][12]\d{3})?\b|čp\.\s*\d+", title)
    label = f'<span class="story-cue">{_esc(cue.group())}</span>' if cue else ""
    if cue and not mobile:
        shorter = title.removesuffix(f" ({cue.group()})")
        if shorter != title:
            title = shorter
        elif title.startswith(cue.group()) and title != cue.group():
            title = title[cue.end():].lstrip(" ·:–-")
        else:
            label = ""
    else:
        label = ""
    return f'<h4 class="story-h4">{label}{" " if label else ""}{_esc(title)}</h4>'


def _story_trees(
    story: StoryBlock, model: BookModel, entries: Dict[str, BioEntry], shown: Set[str]
) -> Dict[int, str]:
    """Place linked family groups near their introductions, counting only prose for spacing."""
    mentioned: Dict[str, int] = {}
    candidates = []
    prose = 0
    for i, (kind, paragraph) in enumerate(story.paragraphs):
        if kind != "p":
            continue
        prose += 1
        for slug in linked_ids(paragraph, PERSON_ROUTE):
            anchor = model.person_anchor_by_slug.get(slug)
            if anchor and anchor in entries:
                mentioned[anchor] = prose

        # A parent introduced in the previous section can connect two generations.
        mentioned = {a: n for a, n in mentioned.items() if prose - n < 4}
        for parent in mentioned:
            if parent in shown:
                continue
            children = [c for c in mentioned if c in model.registered_children.get(parent, [])]
            if children and max(mentioned[a] for a in [parent] + children) == prose:
                children.sort(key=mentioned.__getitem__, reverse=True)
                candidates.append((prose, i, parent, children[:3]))

    def label(anchor: str) -> str:
        entry = entries[anchor]
        return f'<a href="#{_esc(anchor)}">{_esc(entry.name)} <small>{_esc(entry.number)}</small></a>'

    t = strings_for(model.locale)
    diagrams = {}
    placed = set()
    # Reserve room for sibling groups before filling gaps with single transitions.
    for prose, i, parent, children in sorted(candidates, key=lambda group: -len(group[3])):
        if parent in shown or any(abs(prose - n) < 3 for n in placed):
            continue
        shown.add(parent)
        placed.add(prose)
        diagrams[i] = (
            f'<div class="story-tree-block"><div class="story-tree"><span><small>{_esc(t["story_parent"])}</small>{label(parent)}</span>'
            f'<span><small>{_esc(t["story_children"])}</small>'
            + "".join(label(child) for child in children)
            + "</span></div></div>"
        )
    return diagrams


def _render_bio_entry(entry: BioEntry, t: Dict[str, str], is_ancestors: bool = False, compact: bool = False,
                      lineage: bool = False) -> str:
    st_cls = "st-doc" if entry.status == "doc" else ("st-prob" if entry.status == "prob" else "st-fam")
    indent = 0 if is_ancestors else min(entry.gen - 1, 6) * 10
    if lineage:
        indent = 0 if entry.kekule else 10
    highlight_direct = (entry.is_direct and not is_ancestors)
    refs = ""
    if entry.source_refs:
        parts = []
        for sno, url in entry.source_refs:
            href = url if url else f"#src-{sno}"
            parts.append(f'<a class="sup-ref" href="{_esc(href)}"><sup>{sno}</sup></a>')
        refs = " " + ",".join(parts)
    implex = f' <span class="implex">{_esc(entry.implex_note)}</span>' if entry.implex_note else ""
    parents = ""
    if entry.parent_links:
        links = ", ".join(f'<a href="#{_esc(anchor)}">{_esc(label)}</a>'
                          for anchor, label in entry.parent_links)
        parents = f'<div class="bio-det">{t["parents"]} · {links}</div>'
    liv_note = (
        f'<div class="living-omit">{_esc(t["living_descendants"].format(n=entry.living_children_count))}</div>'
        if entry.living_children_count > 0
        else ""
    ) + (
        f'<div class="living-omit">{_esc(t["restricted_descendants"].format(n=entry.restricted_children_count))}</div>'
        if entry.restricted_children_count > 0
        else ""
    )
    return (
        f'<div class="bio-entry{" direct" if highlight_direct else ""}" id="{_esc(entry.anchor_id)}" style="margin-left:{indent}px">'
        f'<div class="bio-no">{_esc(entry.kekule if compact else entry.number)}</div>'
        f'<div class="bio-body">'
        f'<div class="bio-name"><span class="{st_cls}"></span><span class="sc">{_esc(entry.name)}</span>{implex}{refs}</div>'
        + (f'<div class="bio-vital">{_esc(entry.vital_line)}</div>' if entry.vital_line else "")
        + (f'<div class="bio-det">{_esc(entry.details)}</div>' if entry.details else "")
        + parents + liv_note
        + "</div></div>"
    )


def _build_css(theme: ThemeAdapter, profile: str, duplex: bool, model: BookModel) -> str:
    vars_css = "\n    ".join(f"{k}: {v};" for k, v in theme.css_vars.items())
    is_mobile = profile == "mobile"

    if is_mobile:
        page_block = f"""
  @page {{
    size: 108mm 192mm;
    margin: 10mm 9mm 12mm 9mm;
    background: {theme.css_vars.get("--paper", "#FBF9F5")};
    @bottom-right {{
      content: counter(page);
      font-family: var(--sans);
      font-size: 7.5pt;
      color: var(--ink-faint);
    }}
  }}
  @page cover {{
    margin: 0;
    background: {theme.css_vars.get("--dark-bg", "#1A1714")};
    @bottom-right {{ content: none; }}
  }}
  @page opener {{
    margin: 0;
    background: {theme.css_vars.get("--dark-bg", "#1A1714")};
    @bottom-right {{ content: none; }}
  }}
"""
    else:
        duplex_css = (
            """
  @page :left {
    margin: 18mm 14mm 20mm 22mm;
    @top-left { content: string(book-title); font-family: var(--sans); font-size: 7pt; letter-spacing: 0.1em; text-transform: uppercase; color: var(--ink-faint); }
    @bottom-left { content: counter(page); font-family: var(--sans); font-size: 8pt; color: var(--ink-soft); }
  }
  @page :right {
    margin: 18mm 22mm 20mm 14mm;
    @top-right { content: string(chapter-title); font-family: var(--sans); font-size: 7pt; letter-spacing: 0.1em; text-transform: uppercase; color: var(--ink-faint); }
    @bottom-right { content: counter(page); font-family: var(--sans); font-size: 8pt; color: var(--ink-soft); }
  }
"""
            if duplex
            else """
  @page {
    @top-left { content: string(book-title); font-family: var(--sans); font-size: 7pt; letter-spacing: 0.1em; text-transform: uppercase; color: var(--ink-faint); }
    @top-right { content: string(chapter-title); font-family: var(--sans); font-size: 7pt; letter-spacing: 0.1em; text-transform: uppercase; color: var(--ink-faint); }
    @bottom-center { content: counter(page); font-family: var(--sans); font-size: 8pt; color: var(--ink-soft); }
  }
"""
        )
        page_block = f"""
  @page {{
    size: A4;
    margin: 18mm 18mm 20mm 18mm;
    background: {theme.css_vars.get("--paper", "#FBF9F5")};
  }}
  {duplex_css}
  @page cover {{
    margin: 0;
    background: {theme.css_vars.get("--dark-bg", "#1A1714")};
    @top-left {{ content: none; }}
    @top-right {{ content: none; }}
    @bottom-left {{ content: none; }}
    @bottom-center {{ content: none; }}
    @bottom-right {{ content: none; }}
  }}
  @page opener {{
    margin: 0;
    background: {theme.css_vars.get("--dark-bg", "#1A1714")};
    @top-left {{ content: none; }}
    @top-right {{ content: none; }}
    @bottom-left {{ content: none; }}
    @bottom-center {{ content: none; }}
    @bottom-right {{ content: none; }}
  }}
"""

    body_pt = "11pt" if is_mobile else "10pt"
    p4_cols = "1fr" if is_mobile else "1fr 1.05fr 1.12fr 1.38fr"
    idx_cols = "1" if is_mobile else "2"
    gutter = "0mm" if is_mobile else "34mm"

    return f"""
  :root {{
    {vars_css}
  }}
  {page_block}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--paper);
    color: var(--ink);
    font-family: var(--serif);
    font-size: {body_pt};
    line-height: 1.56;
    hyphens: auto;
    orphans: 3;
    widows: 3;
  }}
  a {{ color: inherit; text-decoration: none; }}
  .ext-ref {{ color: var(--accent); text-decoration: underline; text-decoration-thickness: 0.5pt; }}
  .in-ref {{ border-bottom: 0.5pt dotted var(--gold); }}
  .sup-ref {{ color: var(--accent); font-family: var(--sans); font-size: 7pt; font-weight: 700; margin-left: 1px; }}
  .sc {{ font-variant-caps: small-caps; letter-spacing: 0.04em; }}
  .kicker {{
    font-family: var(--sans);
    font-size: 7pt;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--ink-faint);
    margin-bottom: 6px;
  }}

  /* Cover */
  .cover-page {{
    page: cover;
    position: relative;
    width: 100%;
    min-height: {"190mm" if is_mobile else "295mm"};
    background: var(--dark-bg);
    color: var(--dark-fg);
    display: flex;
    flex-direction: column;
    justify-content: center;
    padding: 18mm 16mm;
    overflow: hidden;
    page-break-after: always;
  }}
  .cover-bg {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    opacity: 0.18;
  }}
  .cover-frame {{
    position: relative;
    z-index: 2;
    border: 0.75pt solid rgba(255,255,255,0.25);
    padding: 24mm 14mm 18mm 14mm;
    text-align: center;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: {"150mm" if is_mobile else "248mm"};
  }}
  .cover-title {{
    font-family: var(--serif);
    font-size: {"28pt" if is_mobile else "42pt"};
    font-weight: 400;
    letter-spacing: 0.08em;
    line-height: 1.08;
    margin: 0;
    string-set: book-title content();
    bookmark-level: none;
  }}
  .cover-orn {{ width: 28mm; height: 1pt; background: var(--gold); margin: 8mm auto; }}
  .cover-sub {{ font-style: italic; font-size: 12pt; color: var(--dark-fg); opacity: 0.9; margin: 0; }}
  .cover-years {{ font-family: var(--sans); font-size: 9pt; letter-spacing: 0.2em; color: var(--gold); margin-top: 6mm; }}
  .cover-foot {{ font-family: var(--sans); font-size: 7.5pt; letter-spacing: 0.16em; text-transform: uppercase; color: var(--dark-muted); }}

  /* Front Matter & TOC */
  .front-matter {{ page-break-after: always; }}
  .epigraph {{
    font-style: italic;
    font-size: 11.5pt;
    line-height: 1.55;
    color: var(--ink-soft);
    border-left: 1.5pt solid var(--gold);
    padding-left: 12px;
    margin: 10mm 0 14mm 0;
  }}
  .epigraph-src {{ font-family: var(--sans); font-style: normal; font-size: 7pt; letter-spacing: 0.12em; text-transform: uppercase; color: var(--ink-faint); margin-top: 5px; }}
  .toc-h {{ font-size: 14pt; font-weight: 400; margin: 0 0 8px 0; bookmark-level: 1; }}
  .toc-part {{ font-family: var(--sans); font-size: 7.2pt; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent); margin: 12px 0 4px 0; }}
  .toc-list {{ list-style: none; margin: 0; padding: 0; }}
  .toc-list li {{ border-bottom: 0.5pt dotted var(--line); padding: 4px 0; font-size: 9.8pt; }}
  .toc-list a {{ display: block; }}
  .toc-list a::after {{
    content: " " leader(dotted) " " target-counter(attr(href url), page);
    font-family: var(--sans);
    font-size: 8.5pt;
    color: var(--ink-soft);
  }}
  .privacy-box {{ font-family: var(--sans); font-size: 7.8pt; color: var(--ink-soft); border-top: 0.6pt solid var(--line); padding-top: 8px; margin-top: 14mm; }}

  /* Visual Overview: Fan, Horizon, River */
  .overview-sec {{ page-break-after: always; }}
  .sec-h2 {{
    font-family: var(--serif);
    font-size: 18pt;
    font-weight: 400;
    margin: 0 0 6px 0;
    color: var(--ink);
    string-set: chapter-title content();
    bookmark-level: 1;
    page-break-after: avoid;
  }}
  .fan-wheel {{ position: relative; margin: 3mm auto; break-inside: avoid;
    width: {"89mm" if is_mobile else "166mm"}; height: {"89mm" if is_mobile else "166mm"}; }}
  .fan-wheel svg {{ display: block; }}
  .fan-person {{ position: absolute; text-align: center; width: 14.5%; line-height: 1.08;
    font: {"4.7pt" if is_mobile else "8.7pt"}/1.06 var(--serif); hyphens: none; overflow-wrap: anywhere; }}
  .fan-person small {{ display: block; font: {"4pt" if is_mobile else "7pt"}/1.25 var(--sans); }}
  .horizon {{ break-before: page; break-inside: avoid; }}
  .horizon h3 {{ string-set: chapter-title content(); }}
  .horizon + .ped-plate {{ page-break-before: auto; margin-top: 6mm; }}
  .fan-legend {{ display: grid; grid-template-columns: {"1fr" if is_mobile else "1fr 1fr"}; gap: 4px 14px; margin-top: 6px; font-family: var(--sans); font-size: 8pt; }}
  .fl-item {{ display: flex; justify-content: space-between; border-bottom: 0.5pt dotted var(--line); padding: 3px 0; }}
  .fl-dot {{ display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 5px; vertical-align: 0.5px; }}

  .hz-row {{ display: grid; grid-template-columns: 26px 54px 1fr 60px {"" if is_mobile else "48mm"}; gap: 6px; align-items: center; padding: 3px 0; font-family: var(--sans); font-size: 7.5pt; }}
  .hz-track {{ height: 7px; background: var(--paper-deep); display: flex; overflow: hidden; }}
  .hz-doc {{ background: var(--ink); height: 100%; }}
  .hz-prob {{ background: var(--gold); height: 100%; }}
  .hz-note {{ font-family: var(--serif); font-style: italic; font-size: 7.4pt; color: var(--accent); overflow-wrap: anywhere; {"grid-column: 2 / -1;" if is_mobile else ""} }}

  .river-axis {{ display: flex; justify-content: space-between; font-family: var(--mono); font-size: 7pt; color: var(--ink-faint); border-bottom: 0.5pt solid var(--line); padding-bottom: 3px; margin-bottom: 6px; }}
  .river-wrap {{ border-left: 2pt solid var(--ink); padding-left: 12px; }}
  .rv-item {{ margin-bottom: 10px; page-break-inside: avoid; }}
  .rv-head {{ display: flex; justify-content: space-between; font-size: 9.5pt; }}
  .rv-track {{ height: 8px; background: var(--paper-deep); position: relative; margin: 3px 0; }}
  .rv-fill {{ position: absolute; top: 0; bottom: 0; background: var(--gold); }}
  .rv-item.direct .rv-fill {{ background: var(--accent); }}
  .rv-sub {{ display: flex; justify-content: space-between; font-family: var(--sans); font-size: 7.5pt; color: var(--ink-soft); }}

  /* Spacious 4-Generation Atlas Plates */
  .ped-plate {{ page-break-before: always; page-break-inside: avoid; }}
  .closing-pedigree .ped-plate {{ break-before: auto; margin-top: 6mm; }}
  .plate-bread {{ font-family: var(--mono); font-size: 7pt; color: var(--accent); margin-bottom: 4px; }}
  .plate-title {{ font-size: 14pt; font-weight: 400; margin: 0 0 8px 0; bookmark-level: 2; }}
  .plate-sub {{ font-family: var(--sans); font-size: 8pt; color: var(--ink-faint); margin-left: 6px; }}
  .p4-grid {{ display: grid; grid-template-columns: {p4_cols}; gap: 6px; align-items: stretch; }}
  .p4-col {{ width: 100%; min-width: 0; hyphens: none; overflow-wrap: anywhere; display: flex; flex-direction: column; justify-content: space-around; gap: 4px; }}
  .p4-cell {{ width: 100%; border-left: 2pt solid var(--gold); padding: 4px 5px 4px 7px; background: var(--paper-deep); line-height: 1.24; page-break-inside: avoid; }}
  .p4-cell.empty {{ opacity: 0.42; border-left-style: dashed; font-family: var(--sans); font-size: 7pt; }}
  .p4-top {{ display: flex; justify-content: space-between; align-items: baseline; gap: 4px; }}
  .p4-k {{ font-family: var(--mono); font-size: 6.5pt; color: var(--ink-soft); font-weight: 700; }}
  .p4-link {{ font-family: var(--mono); font-size: 6.5pt; color: var(--accent); font-weight: 700; }}
  .p4-nm {{ font-family: var(--serif); font-size: 8.6pt; display: block; margin: 1px 0; }}
  .p4-meta {{ font-family: var(--sans); font-size: 6.8pt; color: var(--ink-soft); }}

  /* Chapter Opener (Full-Bleed Plate) & Story */
  .chap-opener {{
    page: opener;
    page-break-before: {"right" if (duplex and not is_mobile) else "always"};
    page-break-after: always;
    position: relative;
    min-height: {"188mm" if is_mobile else "295mm"};
    background: var(--dark-bg);
    color: var(--dark-fg);
    padding: 20mm 18mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    overflow: hidden;
  }}
  .chap-opener-bg {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; opacity: 0.28; }}
  .chap-opener-inner {{ position: relative; z-index: 2; display: flex; flex-direction: column; justify-content: space-between; min-height: {"148mm" if is_mobile else "252mm"}; }}
  .chap-num {{ font-size: {"48pt" if is_mobile else "72pt"}; line-height: 0.85; color: var(--gold); margin-bottom: 4mm; }}
  .chap-title {{
    font-size: {"22pt" if is_mobile else "30pt"};
    font-weight: 400;
    line-height: 1.1;
    margin: 0 0 6mm 0;
    string-set: chapter-title content();
    bookmark-level: 1;
  }}
  .chap-rule {{ width: 26mm; height: 1pt; background: var(--gold); margin-bottom: 5mm; }}
  .chap-meta {{ font-family: var(--sans); font-size: 8pt; letter-spacing: 0.08em; color: var(--dark-muted); }}

  .story-wrap {{ padding-top: 4mm; font-size: {"11pt" if is_mobile else "12pt"}; line-height: 1.43; }}
  .story-h3 {{ font-size: 14pt; font-weight: 400; margin: 14px 0 6px; bookmark-level: 2; break-after: avoid; }}
  .story-wrap > .story-h3 {{ font-size: {"18pt" if is_mobile else "24pt"}; line-height: 1.14; font-weight: 400; margin: 6mm 0 3mm; color: var(--ink); bookmark-level: 2; page-break-after: avoid; }}
  .story-h4 {{ position: relative; font-size: 14pt; line-height: 1.2; margin: 5mm 0 2mm {gutter}; page-break-after: avoid; }}
  .story-cue {{ display: {"none" if is_mobile else "block"}; position: absolute; left: -34mm; width: 30mm;
    border-top: 0.6pt solid var(--gold); padding-top: 1mm; color: var(--accent); font-size: 15pt; font-weight: 400; }}
  .prose-p {{ margin: 0 0 3mm; text-align: left; }}
  .story-ref {{ color: var(--accent); }}
  .story-ref::after {{ content: " → " target-counter(attr(href url), page); font: 8pt var(--sans); }}
  .side-story {{ border-top: 1pt solid var(--gold); margin: 8mm 0 4mm; padding: 5mm 0 0;
    break-inside: avoid; break-after: avoid; }}
  .side-story .kicker {{ color: var(--accent); }}
  .side-story h3 {{ font-size: {"16pt" if is_mobile else "21pt"}; line-height: 1.15;
    font-weight: normal; font-style: italic; margin: 2mm 0; bookmark-level: 2; }}
  .story-opening {{ break-inside: avoid; }}
  .story-opening > .prose-p, .story-wrap > .prose-p, .photo-keep > .prose-p {{ margin-left: {gutter}; position: relative; }}
  .prose-p .story-cue {{ font-size: 11pt; border: 0; padding: 0; }}
  /* Keep the two columns together when the page ends inside a diagram. */
  .story-tree-block {{ break-before: avoid; break-inside: avoid; margin: 5mm 0; }}
  .story-tree {{ display: table; table-layout: fixed; width: 100%;
    padding: 3mm 0; border-block: 0.6pt solid var(--gold); break-inside: avoid; font-size: 11pt; }}
  .story-tree > span {{ display: table-cell; vertical-align: middle; }}
  .story-tree small {{ color: var(--accent); font-family: var(--sans); font-size: 7pt; }}
  .story-tree span > small {{ display: block; text-transform: uppercase; letter-spacing: 0.1em; }}
  .story-tree span:first-child {{ width: 43%; text-align: right; padding-right: 5mm; }}
  .story-tree span + span {{ width: 48%; border-left: 1pt solid var(--gold); }}
  .story-tree span + span > small {{ padding-left: 5mm; }}
  .story-tree span + span a {{ display: block; padding: 1mm 0 1mm 5mm; position: relative; }}
  .story-tree span + span a::before {{ content: ""; position: absolute; left: 0; top: 50%; width: 4mm; border-top: 1pt solid var(--gold); }}
  #sec-deep-plates > .ped-plate:first-of-type {{ page-break-before: auto; }}
  {"#sec-deep-plates > .ped-plate { break-before: auto; margin: 0 0 6mm; break-inside: avoid; }" if not is_mobile else ""}
  {"#sec-deep-plates > .ped-plate:nth-of-type(2n+3) { break-before: page; }" if not is_mobile else ""}
  .story-h4 + .prose-p {{ break-before: avoid; orphans: 3; }}
  .story-photos {{ display: flex; gap: 6mm; align-items: flex-start; margin: 5mm 0 6mm {gutter}; break-inside: avoid; }}
  .story-photo {{ margin: 0; break-inside: avoid; }}
  .story-photo img {{ display: block; max-width: 100%; height: auto; }}
  .story-photo figcaption {{ margin-top: 2mm; }}
  .photo-keep {{ break-inside: avoid; }}
  .story-wrap > .ped-plate {{ break-before: auto; margin: 6mm 0; }}
  .archive-sec[id^="reg-"] + .archive-sec[id^="reg-"] {{ break-before: auto; margin-top: 9mm; }}
  .archive-sec[id^="reg-"] .kicker {{ break-after: avoid; }}
  .story-lead {{ margin: 0 0 4mm; color: var(--ink-soft); font-style: italic; page-break-after: avoid; }}
  .dropcap {{ float: left; font-size: 34pt; line-height: 0.82; padding: 3px {"2px" if model.locale == "fr" else "7px"} 0 0; color: var(--accent); }}
  .pull-quote {{ margin: 12px 0 12px 14px; padding-left: 12px; border-left: 1.5pt solid var(--accent); font-size: 12pt; font-style: italic; line-height: 1.42; color: var(--ink); page-break-inside: avoid; }}

  /* Surname & Atlas */
  .surname-block {{ break-before: page; break-inside: {"auto" if is_mobile else "avoid"}; }}
  .historical {{ margin: 5mm 0; break-inside: avoid; }}
  .historical img {{ display: block; max-width: 100%; max-height: {"90mm" if is_mobile else "110mm"}; margin: auto; }}
  .historical figcaption, .endpoints {{ font: 8.5pt/1.4 var(--sans); color: var(--ink-soft); margin: 2mm 0; }}
  .locator, .decades, .atlas-wrap {{ break-inside: avoid; margin: 6mm 0; }}
  .map-row {{ display: flex; align-items: center; gap: 4mm; }}
  .plot {{ width: {"50mm" if is_mobile else "100mm"}; height: {"30mm" if is_mobile else "60mm"}; position: relative; background: var(--paper-deep); }}
  .map-scale {{ background: var(--paper); position: absolute; bottom: 1mm; left: 2mm; border-bottom: 1pt solid var(--ink); white-space: nowrap; font: 6.5pt var(--sans); }}
  .plot b {{ position: absolute; transform: translate(-50%,-50%); background: var(--accent); color: white; text-align:center;
    border-radius: 50%; width: {"3mm" if is_mobile else "5mm"}; font: {"6pt/3mm" if is_mobile else "8pt/5mm"} var(--sans); }}
  .map-key {{ font: 9pt/1.6 var(--sans); flex: 1; }}
  .map-key strong {{ color: var(--accent); }}
  .sn-coverage {{ border-block: 0.6pt solid var(--line); padding: 2mm 0; text-align: center;
    font: 9pt/1.5 var(--sans); break-inside: avoid; break-after: avoid; }}
  .sn-coverage strong {{ display: inline-block; margin-left: 2mm; color: var(--accent); font-size: 11pt; }}
  .sn-coverage div {{ color: var(--ink-soft); font-size: 8pt; }}
  .atlas-key {{ text-align: center; }}
  .atlas-key span {{ display: inline-block; border-top: 5pt solid; width: 15%; font: 8pt var(--sans); margin: 0 1%; }}
  .decades table {{ width: 100%; table-layout: fixed; border-collapse: collapse; }}
  .decades td {{ text-align: center; vertical-align: bottom; font: {"5.5pt" if is_mobile else "8pt"} var(--sans); }}
  .decades td div {{ background: var(--accent); margin: 1mm auto 0; width: 65%; }}
  .decades tr + tr {{ border-top: 1px solid var(--gold); }}
  .sn-head {{ font-size: {"20pt" if is_mobile else "29pt"}; font-weight: 400; margin: 0 0 4px 0; }}
  .sn-var {{ font-size: 10pt; font-style: italic; color: var(--ink-soft); }}
  .sn-meaning {{ font-style: italic; color: var(--ink-soft); margin-bottom: 6px; }}
  .sn-src {{ font-family: var(--sans); font-size: 7.2pt; color: var(--ink-faint); margin-bottom: 8px; }}
  .atlas-svg {{ display: block; max-height: 75mm; margin: 4mm auto; }}
  .atlas-top {{ font-family: var(--sans); font-size: 8pt; text-align: center; color: var(--ink-soft); margin-top: 4px; }}
  .overview-sec#sec-river {{ break-before: page; }}
  .compact-river, .surname-note {{ break-inside: avoid; margin: 6mm 0; }}
  .surname-note {{ border-bottom: 0.6pt solid var(--gold); padding-bottom: 4mm; }}
  .wide-origin .map-row {{ display: block; }}
  .wide-origin .plot {{ width: 170mm; height: 102mm; }}
  .wide-origin .map-key {{ columns: 2; margin-top: 5mm; font-size: 10pt; }}
  .wide-origin .map-key div {{ break-inside: avoid; }}
  .surname-block + .story-wrap {{ break-before: page; }}
  .plot .topo, .plot svg {{ position: absolute; inset: 0; width: 100%; height: 100%; }}
  .map-credit {{ font: 6.5pt var(--sans); color: var(--ink-soft); margin-top: 1mm; }}
  .plot::before {{ z-index: 1; background: var(--paper); content: "↑ N"; position: absolute; top: 2mm; left: 2mm; font: 8pt var(--sans); }}

  /* Archival Plates */
  .plates-section {{ margin: 14px 0; }}
  .gallery-start, .plate-fig {{ break-inside: avoid; }}
  .plate-fig {{ margin: 0 0 6mm; }}
  .art-plate {{ width: auto; height: auto; max-width: 100%; max-height: {"54mm" if is_mobile else "78mm"}; margin: auto; display: block; }}
  .plate-frame {{ position: relative; margin: auto; }}
  .plate-frame .art-plate {{ width: 100%; max-height: none; }}
  .plate-mark {{ position: absolute; box-sizing: border-box; border: 1.1pt solid var(--accent); outline: 0.6pt solid #FBF9F5; }}
  .plate-long {{ break-inside: auto; }}
  .plate-long > .kicker, .plate-long > img, .plate-long > .plate-frame, .plate-long .plate-tag, .plate-long .plate-sum {{ break-after: avoid; }}
  .plate-cap {{ line-height: 1.35; overflow-wrap: anywhere; margin-top: 6px; padding-left: 8px; border-left: 1.5pt solid var(--gold); }}
  .plate-tag {{ font-family: var(--sans); font-size: 7.5pt; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--accent); }}
  .plate-sum {{ font-size: 8.5pt; margin: 2px 0; }}
  .plate-text {{ font-size: 9.5pt; margin: 1.2mm 0; white-space: pre-line; orphans: 3; widows: 3; }}
  .plate-text b {{ display: block; break-after: avoid; font-family: var(--sans); font-size: 7.2pt; color: var(--ink-soft); }}
  .plate-meta {{ font-family: var(--sans); font-size: 7.2pt; color: var(--ink-soft); }}

  /* Act III: Biographical Register, Questions, Sources, Index */
  .archive-sec {{ page-break-before: always; }}
  .gen-band {{
    font-family: var(--sans);
    font-size: 7.5pt;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--accent);
    background: var(--paper-deep);
    border-top: 1pt solid var(--gold);
    border-bottom: 0.5pt solid var(--line);
    padding: 4px 7px;
    margin: 12px 0 4px 0;
    page-break-after: avoid;
  }}
  .bio-entry {{ display: grid; grid-template-columns: {"25mm" if is_mobile else "44mm"} 1fr; gap: 6px; padding: 4px 0; border-bottom: 0.4pt solid var(--line); page-break-inside: avoid; }}
  .bio-entry.direct {{ border-left: 2pt solid var(--accent); padding-left: 6px; background: var(--accent-soft); }}
  .bio-no {{ overflow-wrap: anywhere; font-family: var(--mono); font-size: 7.5pt; font-weight: 700; color: var(--accent); padding-top: 2px; }}
  .archive-sec .bio-no {{ white-space: {"normal" if is_mobile else "nowrap"}; }}
  .bio-name {{ font-size: 9.8pt; font-weight: 700; }}
  .bio-vital {{ font-style: italic; font-size: 8.5pt; color: var(--ink-soft); }}
  .bio-det {{ font-family: var(--sans); font-size: 7.8pt; color: var(--ink-soft); }}
  .living-omit {{ font-style: italic; font-size: 7.8pt; color: var(--ink-faint); margin-top: 2px; }}
  .implex {{ font-family: var(--mono); font-size: 7pt; color: var(--ink-soft); font-weight: 400; }}
  .st-doc {{ display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #3A7A4C; margin-right: 4px; vertical-align: 1px; }}
  .st-prob {{ display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: linear-gradient(90deg, #B07A1E 50%, transparent 50%); border: 0.8pt solid #B07A1E; margin-right: 4px; vertical-align: 1px; }}
  .st-fam {{ display: inline-block; width: 6px; height: 6px; border-radius: 50%; border: 1pt solid #5E5A78; margin-right: 4px; vertical-align: 1px; }}

  .tail-grid {{ display: grid; grid-template-columns: {"1fr" if is_mobile else "1fr 1fr"}; gap: 8px; }}
  .tail-card {{ background: var(--paper-deep); border-left: 2pt solid var(--gold); padding: 6px 8px; font-size: 8pt; page-break-inside: avoid; }}

  .q-item {{ border-left: 2pt solid var(--gold); padding: 4px 0 4px 10px; margin-bottom: 4px; page-break-inside: avoid; }}
  .q-title {{ font-weight: 700; font-size: 9.5pt; }}
  .q-det {{ font-family: var(--sans); font-size: 8pt; color: var(--ink-soft); }}

  .src-tbl {{ width: 100%; border-collapse: collapse; font-family: var(--sans); font-size: 7.6pt; }}
  .src-tbl tr {{ break-inside: avoid; }}
  .src-tbl tbody tr:nth-last-child(-n+5):not(:last-child) {{ break-after: avoid; }}
  .src-tbl .ext-ref {{ white-space: nowrap; hyphens: none; }}
  .src-tbl th {{ text-align: left; font-size: 6.8pt; letter-spacing: 0.08em; text-transform: uppercase; color: var(--accent); border-bottom: 1pt solid var(--ink); padding: 4px 4px; }}
  .src-tbl td {{ padding: 3.2px 4px; border-bottom: 0.4pt solid var(--line); vertical-align: top; }}

  .idx-cols {{ column-count: {idx_cols}; column-gap: 14px; font-family: var(--sans); font-size: 7.8pt; line-height: 1.39; }}
  .idx-row {{ break-inside: avoid; }}
  .idx-pg::after {{ content: target-counter(attr(href url), page); font-weight: 700; color: var(--accent); }}

  .addenda-page {{ page-break-before: always; }}
  .ruled-line {{ border-bottom: 0.5pt solid var(--line); height: 10mm; }}
  {theme.extra_css}
"""


def build_book_html(
    model: BookModel,
    theme_name: Optional[str] = None,
    profile: str = "print",
    duplex: bool = False,
    thumb_dir: Optional[str] = None,
    basemap: bool = False,
    measure_register: bool = False,
    cover: str = "include",
    photos: Optional[Sequence[Dict[str, Any]]] = None,
) -> str:
    """Render a BookModel into a complete self-contained HTML/CSS Paged Media document.

    `cover` is "include" (default), "omit" for a print interior without the cover, or "only" for the cover alone.
    `photos` are owner-approved pictures, [{"path", "caption"}], shown in a gallery after the chapters.
    """
    if cover not in COVER_CHOICES:
        raise ValueError(f"cover must be one of {', '.join(COVER_CHOICES)}")
    theme = get_theme(theme_name)
    t = strings_for(model.locale)
    prefix = t["ancestor_prefix"]
    css = _build_css(theme, profile=profile, duplex=duplex, model=model)
    if profile == "print":
        css += REGISTER_CSS + READING_CSS + INDEX_CSS + MAP_CSS
    if model.branch_page:
        css += book_branches.css(profile == "mobile")
    tree_print = profile == "print" and measure_register
    if tree_print:
        css += TREE_CSS
        if duplex:
            # Keep all five continuation lanes clear of the binding margin.
            css += ".ft-chart {transform-origin:top left;transform:scaleX(.945)}"

    # Cover
    cover_uri = _prepare_image_uri(model.cover_crop, thumb_dir, max_dim="1400x1000>", quality=75)
    cover_bg = f'<img class="cover-bg" src="{_esc(cover_uri)}" alt=""/>' if cover_uri else ""
    cover_html = (
        f'<section class="cover-page">'
        f"{cover_bg}"
        f'<div class="cover-frame">'
        f'<div class="cover-foot">{_esc(t["book_kicker"])}</div>'
        f"<div>"
        f'<h1 class="cover-title">{_esc(model.title)}</h1>'
        f'<div class="cover-orn"></div>'
        f'<p class="cover-sub">{_esc(model.subtitle)}</p>'
        + (f'<div class="cover-years">{_esc(model.years_span)}</div>' if model.years_span else "")
        + "</div>"
        f'<div class="cover-foot">{_esc(model.cover_crop_caption or model.title)}</div>'
        f"</div></section>"
    )
    if profile == "print" and not model.reading.archival and (model.fan_wedges or model.scope == "lineage"):
        css += FAN_CSS
        cover_html = fan_cover(model, t["book_kicker"])
    if cover == "only":
        return (
            f'<!DOCTYPE html>\n<html lang="{_esc(model.locale)}">\n<head>\n'
            f'<meta charset="utf-8"/>\n'
            f"<title>{_esc(model.title)}</title>\n"
            f"<style>{css}</style>\n"
            f"</head>\n<body>\n{cover_html}\n</body>\n</html>\n"
        )
    if cover == "omit":
        cover_html = ""

    # Front Matter: Epigraph + Interactive TOC
    tree_register = render_trees(model, css) if tree_print else None
    guide_title, guide, glossary_title, glossary, reader_css = reader_pages(model, profile == "mobile", bool(tree_register))
    css += reader_css
    toc_open = [f'<li><a href="#sec-guide">{guide_title}</a></li>']
    if model.fan_wedges:
        toc_open.append(f'<li><a href="#sec-fan">{_esc(t["fan_title"])}</a></li>')
    intro, locator, extra_maps = _render_geography(model.opening_geo, t, thumb_dir, theme, basemap, profile == "print")
    surname = _render_surname_spread(model.opening_surname, theme, t, model) if model.opening_surname else ""
    compact_river = 0 < len(model.river_branches) <= 2 and bool(intro or locator)
    if model.opening_geo.title:
        toc_open.append(f'<li><a href="#sec-origin">{_esc(model.opening_geo.title)}</a></li>')
    if model.river_branches:
        river_link = f'<li><a href="#sec-river">{_esc(t["river_title"])}</a></li>'
        if compact_river:
            toc_open.append(river_link)
    if surname:
        toc_open.append(f'<li><a href="#sec-surname">{_esc(model.opening_surname.display_name)}</a></li>')
    if model.river_branches and not compact_river:
        toc_open.append(river_link)
    if model.branch_page:
        toc_open.append(f'<li><a href="#sec-branches">{_esc(book_branches.heading(model.locale))}</a></li>')
    if model.master_plate:
        toc_open.append(f'<li><a href="#{_esc(model.master_plate.plate_id)}">{_esc(model.master_plate.title)}</a></li>')

    toc_chaps = [
        f'<li><a href="#{_esc(ch.chapter_id)}">{ch.ordinal:02d} · {_esc(ch.title)}</a></li>'
        for ch in model.chapters
    ]
    toc_arch: List[str] = []
    portrait = closing = ""
    if profile == "print":
        (portrait_title, portrait), (closing_title, closing) = reading_pages(
            model, lambda path: _prepare_image_uri(path, thumb_dir, max_dim="1200x900>", quality=88))
        if portrait:
            toc_arch.append(f'<li><a href="#sec-household">{portrait_title}</a></li>')
    for grp in model.register_groups:
        toc_arch.append(f'<li><a href="#{_esc(grp.group_id)}">{_esc(grp.title)}</a></li>')
    if model.deep_plates:
        toc_arch.append(f'<li><a href="#sec-deep-plates">{_esc(t["deep_plates_title"])}</a></li>')
    full_questions = model.research_questions if profile == "mobile" or model.reading.full else []
    if closing or full_questions:
        heading = closing_title if closing else _esc(t["questions_heading"])
        toc_arch.append(f'<li><a href="#sec-questions">{heading}</a></li>')
    if model.sources:
        toc_arch.append(f'<li><a href="#sec-sources">{_esc(t["sources_heading"])}</a></li>')
    if glossary:
        toc_arch.append(f'<li><a href="#sec-glossary">{glossary_title}</a></li>')
    indexes = [("persons", model.person_index), ("places", model.place_index)]
    for key, rows in indexes:
        if rows:
            toc_arch.append(f'<li><a href="#sec-index-{key}">{_esc(t["index_" + key])}</a></li>')

    epigraph_html = (
        f'<blockquote class="epigraph">{t["quote"].format(_esc(model.epigraph_text))}'
        f'<div class="epigraph-src">{_esc(model.epigraph_source)}</div></blockquote>'
        if model.epigraph_text
        else ""
    )

    front_html = (
        f'<section class="front-matter">'
        f"{epigraph_html}"
        f'<h2 class="toc-h">{_esc(t["toc_title"])}</h2>'
        + (f'<div class="toc-part">{_esc(t["act_opening"])}</div><ul class="toc-list">{"".join(toc_open)}</ul>' if toc_open else "")
        + (f'<div class="toc-part">{_esc(t["act_chronicle"])}</div><ul class="toc-list">{"".join(toc_chaps)}</ul>' if toc_chaps else "")
        + (f'<div class="toc-part">{_esc(t["act_archive"])}</div><ul class="toc-list">{"".join(toc_arch)}</ul>' if toc_arch else "")
        + f'<div class="privacy-box">{_esc(t["privacy_note"])}'
        + (f' {_esc(t["restricted_note"])}' if model.restricted_count and model.rendition == "proof" else "")
        + '</div>'
        f"</section>"
    )

    # Act I Visual Overview
    act1_parts: List[str] = []
    if model.fan_wedges:
        fan_svg = _render_fan_svg(model, theme)
        leg = "".join(
            f'<div class="fl-item"><a href="{_esc(href)}"><span class="fl-dot" style="background:{_esc(col)}"></span>'
            f'<strong>{_esc(nm)}</strong></a><span>G{dmax} · {_esc(ey)}</span></div>'
            for nm, col, dmax, ey, href in model.lineages_legend
        )
        hz_rows_html: List[str] = []
        max_k = max((r.known for r in model.horizon_rows), default=1)
        for hr in model.horizon_rows:
            vis_w = max(5, min(100, round(math.log2(hr.known + 1) / math.log2(max_k + 8) * 100)))
            doc_w = round(vis_w * (hr.documented / max(1, hr.known)))
            oth_w = max(0, vis_w - doc_w)
            hz_rows_html.append(
                f'<div class="hz-row"><strong>G{hr.gen}</strong><span>{_esc(hr.earliest_year)}</span>'
                f'<div class="hz-track"><div class="hz-doc" style="width:{doc_w}%"></div>'
                f'<div class="hz-prob" style="width:{oth_w}%"></div></div>'
                f'<span>{hr.known}/{hr.possible}</span>'
                f'<span class="hz-note">{_esc(hr.milestone)}</span></div>'
            )
        act1_parts.append(
            f'<section class="overview-sec" id="sec-fan">'
            f'<h2 class="sec-h2">{_esc(t["fan_title"])}</h2>'
            f'<p class="prose-p" style="color:var(--ink-soft)">{_esc(t["fan_sub"])}</p>'
            f"{fan_svg}"
            f'<div class="fan-legend">{leg}</div>'
            '</section><section class="horizon">'
            f'<h3 class="story-h3">{_esc(t["horizon_title"])}</h3>'
            f'<div class="hz-wrap">{"".join(hz_rows_html)}</div>'
            f"</section>"
        )

    if intro or locator:
        act1_parts.append(f'<section id="sec-origin">{intro}{locator}</section>')
    surname_html = f'<div id="sec-surname">{surname}</div>' if surname else ""
    if not compact_river:
        act1_parts.append(surname_html)
    if model.river_branches:
        span = max(1, model.river_max_year - model.river_min_year)
        rv_items: List[str] = []
        for rb in model.river_branches:
            left = max(0, min(92, round((rb.start_year - model.river_min_year) / span * 100)))
            width = max(6, min(100 - left, round((rb.end_year - rb.start_year) / span * 100)))
            rv_items.append(
                f'<div class="rv-item{" direct" if rb.is_direct else ""}">'
                f'<div class="rv-head"><a href="{_esc(rb.href)}"><strong>{_esc(rb.title)}</strong></a>'
                f'<span class="p4-k">{rb.start_year}–{rb.end_year}</span></div>'
                f'<div class="rv-track"><div class="rv-fill" style="left:{left}%;width:{width}%"></div></div>'
                f'<div class="rv-sub"><span>{_esc(rb.subtitle)}</span><span>{_esc(rb.count_label)}</span></div>'
                f"</div>"
            )
        river_class = "compact-river" if compact_river else "overview-sec"
        act1_parts.append(
            f'<section class="{river_class}" id="sec-river">'
            f'<h2 class="sec-h2">{_esc(t["river_title"])}</h2>'
            f'<div class="river-axis"><span>{model.river_min_year}</span><span>{(model.river_min_year + model.river_max_year) // 2}</span><span>{model.river_max_year}</span></div>'
            f'<div class="river-wrap">{"".join(rv_items)}</div>'
            f"</section>"
        )

    if model.branch_page:
        act1_parts.append(book_branches.render(model.branch_page, theme.css_vars, model.locale, profile == "mobile"))

    if compact_river:
        act1_parts.append(surname_html)

    if model.master_plate:
        act1_parts.append(_render_4gen_plate(model.master_plate, prefix))

    # Act II: Interleaved Chapters
    entries = {e.anchor_id: e for group in model.register_groups for e in group.entries}
    act2_parts: List[str] = []
    placed = [p for p in (photos or []) if p.get("story")]
    used_photos: Set[int] = set()
    for ch in model.chapters:
        op_uri = _prepare_image_uri(ch.opener_crop, thumb_dir, max_dim="1400x1000>", quality=75)
        op_bg = f'<img class="chap-opener-bg" src="{_esc(op_uri)}" alt=""/>' if op_uri else ""
        opener_html = (
            f'<section class="chap-opener" id="{_esc(ch.chapter_id)}">'
            f"{op_bg}"
            f'<div class="chap-opener-inner">'
            f'<div class="chap-meta">{_esc(t["chapter_word"])} {ch.ordinal:02d}{(" · " + _esc(ch.years_span)) if ch.years_span else ""}</div>'
            f"<div>"
            f'<div class="chap-num">{ch.ordinal:02d}</div>'
            f'<h2 class="chap-title">{_esc(ch.title)}</h2>'
            f'<div class="chap-rule"></div>'
            f'<div class="chap-meta">{_esc(ch.opener_caption or ch.subtitle)}</div>'
            f"</div></div></section>"
        )

        intro, locator, maps = _render_geography(ch.geo, t, thumb_dir, theme, basemap, profile == "print")
        if extra_maps and ch is model.chapters[0]:
            maps.extend(extra_maps)
        story_html_parts: List[str] = []
        boundaries: List[int] = []
        shown_parents: Set[str] = set()
        remaining = {pl.record_id: pl for pl in ch.archival_plates}
        first_p_done = False
        side_start = None
        for sb in ch.stories:
            if story_html_parts:
                boundaries.append(len(story_html_parts))
            trees = _story_trees(sb, model, entries, shown_parents)
            placed_here = [p for p in placed if p.get("story") == sb.path]
            section: Optional[str] = None
            in_section = 0

            def emit(at_section: Optional[str], at_paragraph: Optional[int], prose: str = "") -> None:
                row = [p for p in placed_here if p.get("section") == at_section and p.get("paragraph") == at_paragraph
                       and id(p) not in used_photos]
                if not row:
                    return
                used_photos.update(id(p) for p in row)
                html_row = _render_story_photos(row, thumb_dir, profile)
                last = story_html_parts[-1] if story_html_parts else ""
                if prose and len(prose) <= PHOTO_KEEP_CHARS and last.startswith(('<p class="prose-p"',
                                                                                  '<div class="story-opening">')):
                    # Keep a short introducing paragraph on the same page as its pictures and captions.
                    story_html_parts[-1] = f'<div class="photo-keep">{last}{html_row}</div>'
                else:
                    story_html_parts.append(html_row)
            if sb.side_key:
                if side_start is None:
                    side_start = len(story_html_parts)
                story_html_parts.append(
                    f'<header class="side-story" id="side-{_esc(sb.side_key)}">'
                    f'<div class="kicker">{_esc(t["side_story"])} · {_esc(ch.title)}</div>'
                    f'<h3>{_esc(sb.title)}</h3></header>'
                )
            elif sb.title and sb.title != ch.title:
                story_html_parts.append(f'<h3 class="story-h3">{_esc(sb.title)}</h3>')
            if sb.lead:
                story_html_parts.append(f'<p class="story-lead">{_render_md_inline(sb.lead, model, profile == "print")}</p>')
            _, _, story_plates = _render_geography(sb.maps, t, thumb_dir, theme, print_map=profile == "print")
            headings = {text for kind, text in sb.paragraphs if kind == "h2"}
            for key, _, plate in story_plates:
                if sb.map_headings.get(key) not in headings:
                    story_html_parts.append(plate)
            inserted_quote = False
            last_year = ""
            for idx_b, (kind, raw_txt) in enumerate(sb.paragraphs):
                if kind == "h2":
                    if section is not None:
                        emit(section, None)          # pictures placed at the end of the previous section
                    section, in_section = raw_txt, 0
                    if idx_b and sb.paragraphs[idx_b - 1][0] == "p":
                        boundaries.append(len(story_html_parts))
                    story_html_parts.append(_story_heading(raw_txt, profile == "mobile"))
                    for key, _, plate in story_plates:
                        if sb.map_headings.get(key) == raw_txt:
                            story_html_parts.append(plate)
                    last_year = ""
                else:
                    rendered = _render_md_inline(raw_txt, model, profile == "print")
                    opening = not first_p_done and bool(rendered)
                    if opening:
                        first_p_done = True
                        # Keep the initial inside any leading link or emphasis.
                        rendered = re.sub(
                            r"^((?:<[^>]+>)*)([^\W\d_])",
                            r'\1<span class="dropcap">\2</span>', rendered, count=1,
                        )
                    # Only mark years that open a paragraph. A later date may
                    # refer to a different person or a retrospective comment.
                    year = re.match(r"(?:(?:V roce|Roku|En|In) )?([12]\d{3})\b", raw_txt)
                    if year and year[1] != last_year and idx_b and sb.paragraphs[idx_b - 1][0] == "p":
                        last_year = year[1]
                        rendered = f'<span class="story-cue">{last_year}</span>{rendered}'
                    paragraph = f'<p class="prose-p">{rendered}</p>'
                    # A floated initial can defeat break-after on the preceding heading.
                    if (opening and story_html_parts
                            and story_html_parts[-1].startswith('<h4 class="story-h4">')):
                        heading = story_html_parts.pop()
                        paragraph = f'<div class="story-opening">{heading}{paragraph}</div>'
                    story_html_parts.append(paragraph)
                    in_section += 1
                    emit(section, in_section, raw_txt)
                    if idx_b in trees:
                        story_html_parts.append(trees[idx_b])
                    for rid in cited_records(raw_txt):
                        if rid in remaining:
                            story_html_parts.append(_render_plates_gallery(
                                [remaining.pop(rid)], t, thumb_dir, profile, inline=True
                            ))
                    if not inserted_quote and idx_b == 1 and sb.pull_quote:
                        story_html_parts.append(f'<div class="pull-quote">{t["quote"].format(_esc(sb.pull_quote))}</div>')
                        inserted_quote = True

            if section is not None:
                emit(section, None)
            emit(None, None)                         # pictures placed at the end of the chapter's story

        sn_html = _render_surname_spread(ch.surname_profile, theme, t, model) if ch.surname_profile else ""
        ped_html = _render_4gen_plate(ch.pedigree_plate, prefix) if ch.pedigree_plate else ""
        # Pause at section boundaries, never between a heading and its prose.
        if ped_html and side_start is not None:
            story_html_parts.insert(side_start, f'<div class="closing-pedigree">{ped_html}</div>')
        elif ped_html and len(boundaries) >= 2:
            pos = min(boundaries[1:], key=lambda i: abs(i - len(story_html_parts) * 2 / 3))
            story_html_parts.insert(pos, ped_html)
            boundaries = [i for i in boundaries if i < pos]
        elif ped_html:
            story_html_parts.append(ped_html)
        for _, name, plate in maps:
            stem = name.casefold()
            pos = next((i + 1 for i, part in enumerate(story_html_parts)
                        if part.startswith('<p class="prose-p"') and stem in part.casefold()), len(story_html_parts))
            story_html_parts.insert(pos, plate)
        body_html = '<div class="story-wrap">' + "".join(story_html_parts) + "</div>" if story_html_parts else ""
        pl_html = _render_plates_gallery(list(remaining.values()), t, thumb_dir, profile)
        opening = intro + locator
        if locator and not ch.geo.plates and profile != "mobile":
            opening = f'<div class="wide-origin">{opening}</div>'
        act2_parts.append(opener_html + opening + sn_html + body_html + pl_html)

    leftover = [p for p in (photos or []) if id(p) not in used_photos]
    if leftover:
        act2_parts.append(_render_photo_gallery(leftover, model.locale, thumb_dir, profile))

    # Act III: Reference Archive
    act3_parts: List[str] = [portrait, tree_register or ""]
    for grp in (() if tree_register else model.register_groups):
        is_ancestors = grp.kind == "ancestors"
        if is_ancestors and profile == "print" and not tree_print:
            rows = {e.kekule: _render_bio_entry(e, t, is_ancestors=True, compact=True) for e in grp.entries}
            act3_parts.append(render_register(grp, rows, model.locale, css, measure_register))
            continue
        row_parts: List[str] = []
        last_gen = -1
        for e in grp.entries:
            if grp.kind == "lineage" and e.gen != last_gen:
                heading = generation_label(e.gen, model.locale) if e.gen else t["story_children"]
                row_parts.append(f'<div class="gen-band">{heading}</div>')
                last_gen = e.gen
            if is_ancestors and e.gen != last_gen:
                k_lo = 2 ** (e.gen - 1)
                k_hi = (2 ** e.gen) - 1
                row_parts.append(
                    f'<div class="gen-band">{generation_label(e.gen, model.locale)} · {prefix} {k_lo}–{k_hi}</div>'
                )
                last_gen = e.gen
            row_parts.append(_render_bio_entry(e, t, is_ancestors=is_ancestors, lineage=grp.kind == "lineage"))
        act3_parts.append(
            f'<section class="archive-sec" id="{_esc(grp.group_id)}">'
            f'<h2 class="sec-h2">{_esc(grp.title)}</h2>'
            f'<div class="kicker">{_esc(grp.subtitle)}</div>'
            f'{"".join(row_parts)}</section>'
        )

    if model.deep_plates or model.deep_tails:
        dp_html = "".join(_render_4gen_plate(p, prefix) for p in model.deep_plates)
        tails_html = ""
        if model.deep_tails:
            t_cards = []
            for dt in model.deep_tails:
                anc_lines = "<br/>".join(
                    f'<strong>{prefix} {ak}</strong> {_esc(anm)} ({_esc(ayr)}{(", " + _esc(apl)) if apl else ""})'
                    for ak, anm, ayr, apl in dt.ancestors
                )
                t_cards.append(
                    f'<div class="tail-card"><strong>{prefix} {dt.root_kekule} · {_esc(dt.root_name)}</strong> '
                    f'<span style="color:var(--ink-soft)">{_esc(dt.root_years)}</span><br/>{anc_lines}</div>'
                )
            tails_html = (
                f'<h3 class="story-h3">{_esc(t["deep_tails_title"])}</h3>'
                f'<div class="tail-grid">{"".join(t_cards)}</div>'
            )
        act3_parts.append(
            f'<section class="archive-sec" id="sec-deep-plates">'
            f'<h2 class="sec-h2">{_esc(t["deep_plates_title"])}</h2>'
            f"{dp_html}{tails_html}</section>"
        )

    if closing:
        act3_parts.append(closing)
    elif full_questions:
        q_html = "".join(
            f'<div class="q-item"><div class="q-title">Q {q.q_no:02d} · {_esc(q.title)}</div>'
            + (f'<div class="q-det">{_esc(q.detail)}</div>' if q.detail else "")
            + "</div>"
            for q in full_questions
        )
        act3_parts.append(
            f'<section class="archive-sec" id="sec-questions">'
            f'<h2 class="sec-h2">{_esc(t["questions_heading"])}</h2>'
            f"{q_html}</section>"
        )

    if model.sources:
        s_rows = "".join(
            f'<tr id="src-{s.source_no}"><td><strong>R {s.source_no:03d}</strong></td>'
            f"<td>{_esc(s.date_str)}</td>"
            f"<td>{_esc(s.title)}</td>"
            f"<td>{_esc(s.volume or s.archive)}"
            + (" · " if s.url and (s.volume or s.archive) else "")
            + (f'<a class="ext-ref" href="{_esc(s.url)}" target="_blank">{_esc(s.portal)} ↗</a>' if s.url else "")
            + "</td></tr>"
            for s in model.sources
        )
        act3_parts.append(
            f'<section class="archive-sec" id="sec-sources">'
            f'<h2 class="sec-h2">{_esc(t["sources_heading"])}</h2>'
            f'<table class="src-tbl"><thead><tr>'
            f'<th style="width:10%">{_esc(t["col_no"])}</th>'
            f'<th style="width:14%">{_esc(t["col_date"])}</th>'
            f'<th style="width:44%">{_esc(t["col_record"])}</th>'
            f'<th style="width:32%">{_esc(t["col_archive"])}</th>'
            f"</tr></thead><tbody>{s_rows}</tbody></table></section>"
        )

    act3_parts.append(glossary)
    for key, rows in indexes:
        if not rows:
            continue
        if key == "persons" and profile == "print":
            content = person_index(rows, model.locale)
        elif key == "persons":
            content = "".join(
                f'<div class="idx-row">{_esc(disp)} · <a class="idx-pg" href="#{_esc(anc)}"></a></div>'
                for _sort, disp, anc in rows
            )
        else:
            content = "".join(
                f'<div class="idx-row"><strong>{_esc(pl)}</strong> · <span class="place-pages">'
                + ", ".join(f'<a class="idx-pg" href="#{_esc(a)}"></a>' for a in ancs)
                + "</span></div>"
                for pl, ancs in rows
            )
        act3_parts.append(
            f'<section class="archive-sec" id="sec-index-{key}">'
            f'<h2 class="sec-h2">{_esc(t["index_" + key])}</h2>'
            f'<div class="idx-cols">{content}</div></section>'
        )

    if profile == "print" and not closing:
        lines = '<div class="ruled-line"></div>' * 20
        act3_parts.append(
            f'<section class="addenda-page"><h2 class="sec-h2">{_esc(t["addenda_title"])}</h2>{lines}</section>'
        )

    return (
        f'<!DOCTYPE html>\n<html lang="{_esc(model.locale)}">\n<head>\n'
        f'<meta charset="utf-8"/>\n'
        f"<title>{_esc(model.title)}</title>\n"
        f"<style>{css}</style>\n"
        f"</head>\n<body>\n"
        f"{cover_html}\n"
        f"{front_html}{guide}\n"
        f'{"".join(act1_parts)}\n'
        f'{"".join(act2_parts)}\n'
        f'{"".join(act3_parts)}\n'
        f"</body>\n</html>\n"
    )


COVER_CHOICES = ("include", "omit", "only")


def render_pdf_from_html(html_path: str, pdf_path: str) -> None:
    """Render an HTML file to PDF via WeasyPrint (library, CLI, or uvx fallback)."""
    try:
        import weasyprint  # type: ignore

        from .book_pdf import write_book_pdf
        write_book_pdf(html_path, pdf_path)
        return
    except ImportError:
        pass

    if shutil.which("uvx"):
        helper = os.path.join(os.path.dirname(__file__), "book_pdf.py")
        subprocess.run(["uvx", "--with", "weasyprint", "python", "-I", helper, html_path, pdf_path], check=True)
        return

    if shutil.which("weasyprint"):
        subprocess.run(["weasyprint", html_path, pdf_path], check=True)
        return

    raise RuntimeError(
        "WeasyPrint is required to render PDFs. Install `weasyprint` or make `uvx` available, "
        "or export to an .html output path instead."
    )


def export_book(
    con: sqlite3.Connection,
    workspace_root: Any,
    out_path: str,
    scope: str = "family",
    target: Optional[str] = None,
    theme: Optional[str] = None,
    profile: str = "print",
    duplex: bool = False,
    html_out: Optional[str] = None,
    thumb_dir: Optional[str] = None,
    edition: str = "general",
    editorial: Optional[Dict[str, Any]] = None,
    basemap: bool = False,
    cover: str = "include",
    rendition: str = "proof",
    photos: Optional[Sequence[Dict[str, Any]]] = None,
    layout: Any = None,
) -> Dict[str, Any]:
    """Build the BookModel, write HTML, and render PDF when out_path ends with .pdf.

    `layout` is a `book_layout.BookLayout` shared by several books of one build.

    `rendition="shared"` builds the file for other readers and writes nothing when clearance fails.
    """
    model = build_book_model(con, workspace_root, scope=scope, target=target, edition=edition, editorial=editorial,
                             rendition=rendition)
    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
    wants_pdf = out_abs.lower().endswith(".pdf")

    if html_out:
        html_abs = os.path.abspath(html_out)
    elif wants_pdf:
        html_abs = os.path.splitext(out_abs)[0] + ".html"
    else:
        html_abs = out_abs

    if thumb_dir is None:
        thumb_dir = os.path.join(os.path.dirname(html_abs), ".book_thumbs")

    used_images: Set[str] = set()
    token = _USED_IMAGES.set(used_images)
    measure = MEASURE.set(getattr(layout, "measure", None))
    try:
        html_doc = build_book_html(model, theme_name=theme, profile=profile, duplex=duplex, thumb_dir=thumb_dir,
                                   basemap=basemap, measure_register=wants_pdf, cover=cover, photos=photos)
    finally:
        _USED_IMAGES.reset(token)
        MEASURE.reset(measure)
    if model.rendition == "shared":
        t = strings_for(model.locale)
        labels = [t["restricted_person"], t["living_person"], t["restricted_note"],
                  t["restricted_descendants"].split("{")[0].strip(), t["living_descendants"].split("{")[0].strip(),
                  f'>{_esc(t["living_privacy"])}<']
        problems = clearance_problems(html_doc, model.withheld_people, model.published_names, labels)
        printed = {s.record_id for s in model.sources} | {p.record_id for c in model.chapters for p in c.archival_plates}
        problems += record_problems(html_doc, used_images, printed, model.guarded_records, model.published_names)
        if problems:
            raise SharedEditionBlocked(problems)
    os.makedirs(os.path.dirname(html_abs) or ".", exist_ok=True)
    with open(html_abs, "w", encoding="utf-8", newline="\n") as f:
        f.write(html_doc)

    pdf_abs: Optional[str] = None
    if wants_pdf:
        (layout.write if layout is not None else render_pdf_from_html)(html_abs, out_abs)
        pdf_abs = out_abs

    return {
        "scope": model.scope,
        "edition": edition,
        "target": model.target,
        "theme": get_theme(theme).name,
        "profile": profile,
        "cover": cover,
        "persons": model.total_persons_in_scope,
        "years": model.years_span,
        "direct": model.scope != "family" and any(e.is_direct for g in model.register_groups for e in g.entries),
        "chapters": len(model.chapters),
        "sources": len(model.sources),
        "images": sorted(used_images),
        "html_path": html_abs,
        "pdf_path": pdf_abs,
        # A PDF that was taken over was checked when it was printed.
        "proof_checks": None if getattr(layout, "taken", None) else proof_checks(html_abs, pdf_abs),
        "privacy_warnings": model.privacy_warnings,
        "restricted": model.restricted_count,
        "privacy": {
            "version": PRIVACY_API_VERSION,
            "rendition": model.rendition,
            "restricted": model.restricted_count,
            "left_out_ancestors": model.left_out_ancestors,
            "restricted_events": model.restricted_event_count,
            "living_records": model.living_records,
            "plates_without_text": model.plates_without_text,
            "clearance": "passed" if model.rendition == "shared" else "not_checked",
            "needs_owner_review": ["stories", "images"],
        },
    }
