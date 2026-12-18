"""Pluggable Design Guide Adapters for the genealogy book exporter.

Each ThemeAdapter defines palette tokens, choropleth ramp, typography stacks,
and optional section CSS overrides while keeping the Book IR identical.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ThemeAdapter:
    name: str
    label: str
    description: str
    css_vars: Dict[str, str]
    extra_css: str = ""
    # Choropleth ramp: [highest (25+), high (10-24), mid (5-9), low (1-4), empty (0)]
    map_ramp: List[str] = field(default_factory=list)
    map_stroke: str = "#FBF9F5"
    map_highlight_stroke: str = "#1C1917"


BUILTIN_THEMES: Dict[str, ThemeAdapter] = {
    "heirloom": ThemeAdapter(
        name="heirloom",
        label="Heirloom Fine-Press",
        description="Warm ivory book paper, deep espresso cover and chapter plates, antique gold rules, and terracotta accents.",
        css_vars={
            "--paper": "#FBF9F5",
            "--paper-deep": "#F3EFE7",
            "--ink": "#1C1917",
            "--ink-soft": "#6B635B",
            "--ink-faint": "#9E958A",
            "--line": "#D8D0C4",
            "--accent": "#9E3B2B",
            "--accent-soft": "#F7ECE9",
            "--gold": "#B08D57",
            "--dark-bg": "#1A1714",
            "--dark-panel": "#26211C",
            "--dark-fg": "#FAF6EE",
            "--dark-muted": "#BEB3A6",
            "--serif": "'P052', 'Nimbus Roman', 'Liberation Serif', Georgia, serif",
            "--sans": "'Nimbus Sans', 'Liberation Sans', sans-serif",
            "--mono": "'Noto Sans Mono', 'Liberation Mono', monospace",
        },
        map_ramp=["#9E3B2B", "#997654", "#C2AA8D", "#DDD3C4", "#EFECE5"],
        map_stroke="#FBF9F5",
        map_highlight_stroke="#1C1917",
    ),
    "nocturne": ThemeAdapter(
        name="nocturne",
        label="Nocturne & Light-Table",
        description="Museum photography monograph: obsidian full-bleed plates and brass hairlines alternating with gallery white.",
        css_vars={
            "--paper": "#FFFFFF",
            "--paper-deep": "#F5F6F7",
            "--ink": "#141517",
            "--ink-soft": "#5E6268",
            "--ink-faint": "#9A9FA6",
            "--line": "#D4D7DC",
            "--accent": "#C34232",
            "--accent-soft": "#FDF4F3",
            "--gold": "#C9A66B",
            "--dark-bg": "#101113",
            "--dark-panel": "#1C1E21",
            "--dark-fg": "#FFFFFF",
            "--dark-muted": "#A3A6AA",
            "--serif": "'Nimbus Roman', 'Liberation Serif', Georgia, serif",
            "--sans": "'Nimbus Sans', 'Liberation Sans', sans-serif",
            "--mono": "'Noto Sans Mono', 'Liberation Mono', monospace",
        },
        map_ramp=["#C34232", "#595955", "#999993", "#D0D0CC", "#EFEFED"],
        map_stroke="#FFFFFF",
        map_highlight_stroke="#101113",
    ),
    "atlas": ThemeAdapter(
        name="atlas",
        label="Indigo Cartographic Atlas",
        description="European military-survey aesthetic: deep Prussian blue cover and plates, map-linen paper, and survey terracotta.",
        css_vars={
            "--paper": "#FAFBF9",
            "--paper-deep": "#EFF3F6",
            "--ink": "#0F253A",
            "--ink-soft": "#526A80",
            "--ink-faint": "#8DA0B2",
            "--line": "#C5D1DC",
            "--accent": "#D94E2A",
            "--accent-soft": "#FDF0EC",
            "--gold": "#4A7C9B",
            "--dark-bg": "#0F253A",
            "--dark-panel": "#173552",
            "--dark-fg": "#F8FAFC",
            "--dark-muted": "#9CB4CA",
            "--serif": "'C059', 'Liberation Serif', Georgia, serif",
            "--sans": "'Liberation Sans', 'Nimbus Sans', sans-serif",
            "--mono": "'Noto Sans Mono', 'Liberation Mono', monospace",
        },
        map_ramp=["#D94E2A", "#27587E", "#5B8FB3", "#B8D2E3", "#E9EEF2"],
        map_stroke="#FAFBF9",
        map_highlight_stroke="#0F253A",
    ),
}

_CUSTOM_THEMES: Dict[str, ThemeAdapter] = {}


def list_themes() -> List[str]:
    names = list(BUILTIN_THEMES.keys())
    for k in _CUSTOM_THEMES:
        if k not in names:
            names.append(k)
    return names


def register_theme(adapter: ThemeAdapter) -> None:
    _CUSTOM_THEMES[adapter.name] = adapter


def get_theme(name: Optional[str] = None) -> ThemeAdapter:
    key = (name or "heirloom").strip().lower()
    if key in _CUSTOM_THEMES:
        return _CUSTOM_THEMES[key]
    if key in BUILTIN_THEMES:
        return BUILTIN_THEMES[key]
    if os.path.isfile(name or ""):
        return load_custom_theme(str(name))
    raise ValueError(f"Unknown book theme {name!r}. Available: {', '.join(list_themes())}")


def load_custom_theme(path: str) -> ThemeAdapter:
    """Load a workspace-defined theme adapter JSON file (with optional sibling CSS)."""
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    base = get_theme(raw.get("extends", "heirloom"))
    merged_vars = dict(base.css_vars)
    merged_vars.update(raw.get("css_vars") or {})
    extra_css = raw.get("extra_css") or ""
    css_file = raw.get("css_file")
    if css_file:
        css_path = css_file if os.path.isabs(css_file) else os.path.join(os.path.dirname(path), css_file)
        if os.path.isfile(css_path):
            with open(css_path, "r", encoding="utf-8") as cf:
                extra_css = (extra_css + "\n" + cf.read()).strip()
    return ThemeAdapter(
        name=raw.get("name") or os.path.splitext(os.path.basename(path))[0],
        label=raw.get("label") or raw.get("name") or "Custom",
        description=raw.get("description") or "",
        css_vars=merged_vars,
        extra_css=extra_css,
        map_ramp=list(raw.get("map_ramp") or base.map_ramp),
        map_stroke=raw.get("map_stroke") or base.map_stroke,
        map_highlight_stroke=raw.get("map_highlight_stroke") or base.map_highlight_stroke,
    )
