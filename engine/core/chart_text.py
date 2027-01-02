"""Measure and wrap chart text with the book fonts' real advance widths, so layouts know what fits before rendering.

The widths live in chart_metrics.py. Regenerate them after adding a font to a theme:

    uvx --with fonttools python -I engine/core/chart_text.py > engine/core/chart_metrics.py
"""
from __future__ import annotations

from functools import lru_cache
import re
from typing import Dict, List, Optional, Sequence, Tuple

PT_MM = 25.4 / 72

# Families with measured widths; a theme stack falls back to the first family it names that is listed here.
FONT_FAMILIES = ("P052", "C059", "Nimbus Roman", "Nimbus Sans", "Liberation Sans")
# Kerning and rendering differences are not measured, so measured lines keep this much spare width.
SAFETY = 1.03
_FALLBACK_EM = 0.62


_CACHE: List[Tuple[Dict[str, int], Dict[Tuple[str, str], Sequence[int]]]] = []


def _tables() -> Tuple[Dict[str, int], Dict[Tuple[str, str], Sequence[int]]]:
    if not _CACHE:
        from .chart_metrics import CHARS, WIDTHS

        _CACHE.append(({ch: i for i, ch in enumerate(CHARS)}, WIDTHS))
    return _CACHE[0]


def family_for(stack: str) -> str:
    """The first measured family a CSS font stack names, or Nimbus Sans."""
    for name in re.split(r"\s*,\s*", stack or ""):
        name = name.strip().strip("'\"")
        if name in FONT_FAMILIES:
            return name
    return "Nimbus Sans"


_CHAR_WIDTHS: Dict[Tuple[str, str], Dict[str, float]] = {}


def _char_widths(family: str, style: str) -> Dict[str, float]:
    key = (family, style)
    found = _CHAR_WIDTHS.get(key)
    if found is None:
        index, tables = _tables()
        widths = tables.get(key) or tables[("Nimbus Sans", style)]
        fallback = _FALLBACK_EM * 1000
        found = {ch: (widths[i] if widths[i] >= 0 else fallback) for ch, i in index.items()}
        _CHAR_WIDTHS[key] = found
    return found


@lru_cache(maxsize=16384)
def _em_width(text: str, family: str, style: str) -> float:
    widths = _char_widths(family, style)
    fallback = _FALLBACK_EM * 1000
    get = widths.get
    total: float = 0
    for ch in text:
        total += get(ch, fallback)
    return total


def text_width(text: str, family: str, size_pt: float, style: str = "regular") -> float:
    """Advance width of `text` in points, without kerning."""
    return _em_width(text, family, style) * size_pt / 1000


def width_mm(text: str, family: str, size_pt: float, style: str = "regular") -> float:
    return text_width(text, family, size_pt, style) * PT_MM * SAFETY


def wrap(text: str, family: str, size_pt: float, max_mm: float, style: str = "regular",
         max_lines: int = 3) -> Optional[List[str]]:
    """Break `text` at spaces and after hyphens so every line fits `max_mm`; None when it needs more lines or a
    single word is wider than the line."""
    words = re.findall(r"\S+?-(?=\S)|\S+", text.strip())
    lines: List[str] = []
    current = ""
    for word in words:
        joiner = "" if not current or current.endswith("-") else " "
        candidate = current + joiner + word
        if not current or width_mm(candidate, family, size_pt, style) <= max_mm:
            current = candidate
            continue
        lines.append(current)
        current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines or any(width_mm(line, family, size_pt, style) > max_mm for line in lines):
        return None
    return lines


def ellipsize(text: str, family: str, size_pt: float, max_mm: float, style: str = "regular") -> str:
    """`text` cut at a word boundary with an ellipsis so it fits `max_mm`; used only for secondary details."""
    if width_mm(text, family, size_pt, style) <= max_mm:
        return text
    words = text.split()
    while len(words) > 1:
        words.pop()
        candidate = " ".join(words).rstrip(",;-") + "\u2026"
        if width_mm(candidate, family, size_pt, style) <= max_mm:
            return candidate
    chars = text
    while chars and width_mm(chars + "\u2026", family, size_pt, style) > max_mm:
        chars = chars[:-1]
    return chars + "\u2026" if chars else ""


def line_height_mm(size_pt: float, leading: float = 1.18) -> float:
    return size_pt * leading * PT_MM


def _generate() -> str:  # pragma: no cover - development tool, needs fontTools
    from fontTools.ttLib import TTFont

    urw = "/usr/share/fonts/opentype/urw-base35/"
    lib = "/usr/share/fonts/truetype/liberation/"
    files = {
        ("Nimbus Sans", "regular"): urw + "NimbusSans-Regular.otf",
        ("Nimbus Sans", "bold"): urw + "NimbusSans-Bold.otf",
        ("Nimbus Sans", "italic"): urw + "NimbusSans-Italic.otf",
        ("Liberation Sans", "regular"): lib + "LiberationSans-Regular.ttf",
        ("Liberation Sans", "bold"): lib + "LiberationSans-Bold.ttf",
        ("Liberation Sans", "italic"): lib + "LiberationSans-Italic.ttf",
        ("P052", "regular"): urw + "P052-Roman.otf",
        ("P052", "bold"): urw + "P052-Bold.otf",
        ("P052", "italic"): urw + "P052-Italic.otf",
        ("Nimbus Roman", "regular"): urw + "NimbusRoman-Regular.otf",
        ("Nimbus Roman", "bold"): urw + "NimbusRoman-Bold.otf",
        ("Nimbus Roman", "italic"): urw + "NimbusRoman-Italic.otf",
        ("C059", "regular"): urw + "C059-Roman.otf",
        ("C059", "bold"): urw + "C059-Bold.otf",
        ("C059", "italic"): urw + "C059-Italic.otf",
    }
    extra = ("\u00a0\u2009\u2018\u2019\u201a\u201c\u201d\u201e\u2013\u2014\u2026\u2022\u00d7\u2020\u00b0\u2192"
             "\u2197\u25b8\u00b7\u2032\u2033\u2248\u00ab\u00bb\u02c7\u0152\u0153\u2116")
    chars = [chr(c) for c in range(0x20, 0x180)] + list(extra)
    out = ['"""Advance widths of the book fonts, in thousandths of an em, for measuring chart text without a font',
           "library. Generated by chart_text.py from the URW base35 fonts and Liberation Sans; do not edit by hand.",
           "Widths are font metrics, not glyph outlines. -1 marks a missing glyph.", '"""',
           "CHARS = " + repr("".join(chars)), "WIDTHS = {"]
    for (family, style), path in files.items():
        font = TTFont(path)
        cmap, upm, hmtx = font.getBestCmap(), font["head"].unitsPerEm, font["hmtx"]
        widths = [round(hmtx[cmap[ord(ch)]][0] * 1000 / upm) if ord(ch) in cmap else -1 for ch in chars]
        out.append(f"    ({family!r}, {style!r}): {widths!r},")
    out.append("}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":  # pragma: no cover
    import sys

    sys.stdout.write(_generate())
