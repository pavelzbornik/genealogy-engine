"""Render the winged and horizontal kinds of the chart catalogue: `bowtie`, `family-bowtie` and `pedigree`.

`render_wing_chart` is what `charts.render_chart` calls for these kinds. It builds the selection, lays it out,
runs the shared rendition's clearance check on the HTML before anything is written, and returns the catalogue's
report (`report_version` 1 with `kind`).

`generations` counts ancestor generations above the focus person. The bowtie defaults to 3 (four generations with
the focus), the family bowtie to 2, and the pedigree keeps as many as fit.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

WING_KINDS = ("bowtie", "family-bowtie", "pedigree")


def render_wing_chart(con: sqlite3.Connection, out_path: str, kind: str, person: str, partner: Optional[str],
                      layout: str, generations: Optional[int], descendants: Optional[int], variant: Optional[str],
                      audience: str, theme: Optional[str], locale: Optional[str],
                      report: Dict[str, Any], workspace_root: str) -> Dict[str, Any]:
    from .ancestry import MAX_SELECTED, build_ancestry, mark_steps
    from .chart_plate import clearance_check
    from .charts import _merge_people, _privacy
    from .couple_render import write_chart
    from .pedigree_layout import layout_pedigree, lineage_colors
    from .wing_layout import layout_bowtie, layout_family_bowtie

    extra: Dict[str, Any] = {}
    if kind == "bowtie":
        chart = build_ancestry(con, person, generations=generations or 3, locale=locale, audience=audience)
        sheet = layout_bowtie(chart, layout, variant=variant or "rect", theme=theme, auto=generations is None)
        withheld = chart.withheld_people
        extra["variant"] = variant or "rect"
        extra["requested_generations"] = generations or 3
        merged: List[List[str]] = []
    elif kind == "pedigree":
        chart = build_ancestry(con, person, generations=generations or MAX_SELECTED, locale=locale,
                               audience=audience)
        # As many as fit by default: every recorded generation, up to MAX_SELECTED.
        extra["requested_generations"] = generations if generations is not None else \
            min(chart.recorded_generations, MAX_SELECTED)
        mark_steps(con, chart, workspace_root)
        extra["uncertain_ancestors"], extra["line_ends"] = chart.uncertain_people, len(chart.ends)
        sheet = layout_pedigree(chart, layout, theme=theme, auto=generations is None,
                                colors=lineage_colors(con, chart))
        withheld = chart.withheld_people
        merged = []
    else:
        sheet = layout_family_bowtie(con, person, partner, layout, descendants=descendants or 2,
                                     generations=generations, theme=theme, locale=locale, audience=audience)
        chart, dchart = sheet.ancestry, sheet.descendants
        withheld = _merge_people(chart.withheld_people, dchart.withheld_people)
        extra["requested_generations"] = generations or 2
        extra["descendant_generations"] = sheet.descendant_generations
        extra["requested_descendant_generations"] = descendants or 2
        extra["recorded_descendant_generations"] = dchart.recorded_generations
        merged = dchart.merged_unions
        chart.cycles = chart.cycles + [c for c in dchart.cycles if c not in chart.cycles]
    privacy = _privacy(con, withheld)
    privacy["unnamed_parents_hidden"] = chart.privacy.get("unnamed_parents_hidden", 0)
    published = [c.name for c in sheet.people if getattr(c, "person_id", None)]
    check = clearance_check(withheld, published, chart.locale) if audience == "shared" else None
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    report.update({
        "path": paths["pdf"] or paths["html"],
        "html_path": paths["html"],
        "pdf_path": paths["pdf"],
        "generations": sheet.generations,
        "recorded_generations": {"ancestors": chart.recorded_generations},
        "numbering": chart.numbering,
        **extra,
        "audience": audience,
        "clearance": [] if audience == "shared" else None,
        "people_shown": len({c.person_id for c in sheet.people if getattr(c, "person_id", None)}),
        "continued": sheet.continued,
        "withheld": privacy["withheld"],
        "privacy": privacy,
        "warnings": list(sheet.warnings),
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages),
                  "pdf": paths["pdf"]},
        "cycles": chart.cycles,
        "merged_unions": merged,
    })
    return report
