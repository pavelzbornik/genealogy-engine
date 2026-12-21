"""`render_chart` for the slice 3 kinds, lifelines and the hourglass: build, lay out, clear and write, and return the
kind-specific part of the report (report_version 1)."""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from .chart_plate import clearance_check
from .couple_render import write_chart


def render_time_chart(con: sqlite3.Connection, out_path: str, kind: str, person: str, partner: Optional[str],
                      layout: str, generations: Optional[int], descendants: Optional[int], audience: str,
                      theme: Optional[str], locale: Optional[str], continue_sheets: bool,
                      scope: Optional[str]) -> Dict[str, Any]:
    if kind == "lifelines":
        from .lifelines import lifelines_sheet

        chart, sheet = lifelines_sheet(con, person, partner, layout, scope=scope, generations=generations,
                                       theme=theme, locale=locale, audience=audience,
                                       continue_sheets=continue_sheets)
        published = [r.name for r in chart.rows() if r.person_id]
        from .lifelines import DEFAULT_GENERATIONS

        extra: Dict[str, Any] = {"scope": scope, "generations": chart.generations,
                                 "requested_generations": generations if generations is not None else
                                 (DEFAULT_GENERATIONS if scope else 1),
                                 "recorded_generations": {scope or "family": chart.recorded_generations},
                                 "numbering": "none", "cycles": chart.cycles,
                                 "merged_unions": chart.merged_unions}
    else:
        from .hourglass import build_hourglass, layout_hourglass

        chart = build_hourglass(con, person, up=generations, down=descendants, locale=locale, audience=audience)
        sheet = layout_hourglass(chart, layout, theme)
        drawn = [n.card for n in chart.descendants.root.walk() if n is not chart.descendants.root]
        cards = [chart.focus] + list(chart.ancestors) + drawn + [
            u.partner for u in chart.descendants.root.unions if u.partner is not None]
        published = [c.name for c in cards if getattr(c, "person_id", None)]
        from .hourglass import DEFAULT_DOWN, DEFAULT_UP

        extra = {"generations": sheet.generations, "descendant_generations": sheet.descendant_generations,
                 "requested_generations": DEFAULT_UP if generations is None else generations,
                 "requested_descendant_generations": DEFAULT_DOWN if descendants is None else descendants,
                 "recorded_generations": {"ancestors": chart.recorded_up,
                                          "descendants": chart.descendants.recorded_generations},
                 "numbering": chart.numbering, "descendant_numbering": "daboville",
                 "cycles": chart.descendants.cycles, "merged_unions": chart.descendants.merged_unions}
    privacy = dict(chart.privacy)
    check = clearance_check(chart.withheld_people, published, chart.locale) if audience == "shared" else None
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    report: Dict[str, Any] = {
        "path": paths["pdf"] or paths["html"],
        "html_path": paths["html"],
        "pdf_path": paths["pdf"],
        **extra,
        "audience": audience,
        "clearance": [] if audience == "shared" else None,
        "people_shown": len(set(r.person_id for r in chart.rows() if r.person_id)) if kind == "lifelines"
        else len(sheet.people_ids),
        "continued": [],
        "withheld": privacy["withheld"],
        "privacy": privacy,
        "warnings": list(sheet.warnings),
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages),
                  "pdf": paths["pdf"]},
    }
    return report

