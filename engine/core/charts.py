"""The chart catalogue: one entry point for every printed chart kind.

`render_chart(kind=...)` builds, lays out and writes a chart and returns the report the couple chart introduced
(`report_version` 1) plus `kind`. A kind, layout or option the engine cannot draw is reported in `unsupported` with a
plain reason, never raised. `CHART_KINDS` lists each kind's layouts and the options it uses.

* `couple`: the couple chart (`couple_chart.render_couple_chart`, poster or spread). With `descendants=N` (1 to 4)
  it becomes the extended couple: each partner's parents frame the couple and the union's descendants fill the
  sheet below (poster or page). `name_living` names living people, for the family only.
* `descendants`: a top-down descendant tree from a couple, or from one person across all their unions
  (`variant="person"`), as a poster or one page; `continue_sheets` carries subtrees that do not fit onto further
  sheets of the same PDF.
* `lifelines`: one row per person with a bar from birth to death on a shared decade axis and the couple's marriage
  marked. By default the couple's parents, the couple and their children; `scope="ancestors"` or
  `scope="descendants"` widens it by `generations`. `continue_sheets` carries rows onto further sheets.
* `hourglass`: one person between their ancestors (`generations` up, default 2) and their descendants
  (`descendants` down, default 2), each marriage a labelled band with its children under it.
* `descendant-fan`: a couple's descendants as rings around them, with a generation key (poster or page).
* `fan`: one person's ancestors as a 360° fan, the print export of the book's fan (poster or page).
* `bowtie`: one person's paternal and maternal lines as two wings, `variant="rect"` (bracket connectors, the
  default), `"curved"` (the butterfly) or an organic one. `family-bowtie`: the same person's boxed wings with the chosen partner
  below and their shared descendants. `pedigree`: one person's ancestors as a horizontal tree for print. These
  live in wing_charts, wing_layout and pedigree_layout.
* The organic variants of `couple`, `bowtie` and `family-bowtie` (`variant="wings"`, `"time"` or `"tree"`, poster or
  page, `couple` also A3 to A0) draw people as dots on coloured branches. They live in organic_chart and organic_layout.
* `couple` with `variant="canopy"` holds up to nine generations of ancestors, with names along the branches. `preview`
  writes one HTML file with a sheet for each number of generations. It lives in canopy_chart and canopy_layout.
* `branch-tree`: everyone born with a lineage's surname, one dot each, with the direct line as the trunk (poster,
  page or A3 to A0, larger paper with more detail). It takes a lineage slug instead of a person. "Who is who" sheets
  follow the tree. `name_living` names living people, for the family only. It lives in branch_chart.
"""
from __future__ import annotations

import functools
import sqlite3
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from .couple_chart import REPORT_VERSION, living_shown, render_couple_chart, report_living

# Variants drawn as dots on coloured branches (organic_chart), with a sentence for a program that offers the choice.
ORGANIC = {
    "wings": "Dots on coloured branches, one step outwards per generation",
    "time": "Dots on coloured branches, placed by birth year with an arc every 50 years",
    "tree": "Dots on coloured branches that rise like a crown, placed by birth year",
}

CANOPY = {"canopy": "Dots on coloured branches for up to nine generations, with names along the branches"}

CHART_KINDS: Dict[str, Dict[str, Any]] = {
    "couple": {
        "summary": "Both partners' ancestors around one union; with descendants, the union's family below",
        "layouts": ("poster", "spread", "page", "a3", "a2", "a1", "a0"),
        "options": ("partner", "generations", "descendants", "variant", "name-living", "preview", "no-link-panel"),
        "variants": ("boxed", *ORGANIC, *CANOPY),
        "variant_summaries": {"boxed": "Cards joined by lines", **ORGANIC, **CANOPY},
    },
    "descendants": {
        "summary": "A couple's or one person's descendants, family by family",
        "layouts": ("poster", "page"),
        "options": ("partner", "generations", "variant", "continue"),
        "variants": ("couple", "person"),
    },
    "lifelines": {
        "summary": "When the couple's family lived, side by side on one time axis",
        "layouts": ("poster", "page"),
        "options": ("partner", "generations", "scope", "continue"),
        "scopes": ("ancestors", "descendants"),
    },
    "hourglass": {
        "summary": "One person's ancestors above and descendants below, marriage by marriage",
        "layouts": ("poster", "page"),
        "options": ("generations", "descendants"),
    },
    "descendant-fan": {
        "summary": "A couple's descendants as rings around them, with a generation key",
        "layouts": ("poster", "page"),
        "options": ("partner", "generations"),
    },
    "fan": {
        "summary": "One person's ancestors as a 360° fan, father above and mother below",
        "layouts": ("poster", "page"),
        "options": ("generations",),
    },
    "bowtie": {
        "summary": "One person's paternal and maternal lines as two wings, rectangular or curved",
        "layouts": ("poster", "page"),
        "options": ("generations", "variant"),
        "variants": ("rect", "curved", *ORGANIC),
        "variant_summaries": {"rect": "Names joined by square brackets", "curved": "Names joined by curves", **ORGANIC},
    },
    "family-bowtie": {
        "summary": "One person's ancestry, plus a partner and their shared descendants",
        "layouts": ("poster", "page"),
        "options": ("partner", "generations", "descendants", "variant"),
        "variants": ("boxed", *ORGANIC),
        "variant_summaries": {"boxed": "Cards joined by lines", **ORGANIC},
    },
    "pedigree": {
        "summary": "One person's ancestors as a horizontal tree",
        "layouts": ("poster", "page"),
        "options": ("generations",),
    },
    "branch-tree": {
        "summary": "A lineage's branches as one tree, one dot per person",
        "layouts": ("poster", "page", "a3", "a2", "a1", "a0"),
        "options": ("name-living",),
    },
}

_OPTION_FLAGS = {"descendants": "--descendants", "variant": "--variant", "continue": "--continue", "scope": "--scope",
                 "partner": "--with", "generations": "--generations",
                 "name-living": "--name-living", "preview": "--preview", "no-link-panel": "--no-link-panel"}


def _users(option: str) -> str:
    return ", ".join(k for k, spec in CHART_KINDS.items() if option in spec["options"])


def _validate(kind: str, layout: str, descendants: Optional[int], variant: Optional[str],
              continue_sheets: bool, scope: Optional[str] = None, partner: Optional[str] = None,
              generations: Optional[int] = None, name_living: bool = False,
              audience: str = "private", preview: bool = False, link_panel: bool = True) -> Optional[str]:
    if kind not in CHART_KINDS:
        return f"The {kind!r} chart is not available yet. Available kinds: {', '.join(CHART_KINDS)}."
    spec = CHART_KINDS[kind]
    for option, given in (("descendants", descendants is not None), ("variant", variant is not None),
                          ("continue", continue_sheets), ("scope", scope is not None),
                          ("partner", partner is not None), ("generations", generations is not None),
                          ("name-living", name_living), ("preview", preview), ("no-link-panel", not link_panel)):
        if given and option not in spec["options"]:
            return f"{_OPTION_FLAGS[option]} does not apply to the {kind} chart. It is used by: {_users(option)}."
    if layout not in spec["layouts"]:
        return (f"The {kind} chart has no {layout!r} layout. Its layouts: {', '.join(spec['layouts'])}.")
    organic = [la for la in spec["layouts"] if la != "spread"]
    dots = (*ORGANIC, *CANOPY)
    if variant in dots and variant in spec.get("variants", ()) and layout not in organic:
        return f"The {variant} variant of the {kind} chart has no {layout!r} layout. Its layouts: {', '.join(organic)}."
    if name_living and audience == "shared":
        return "--name-living does not go with --shared: a sheet for others never names living people."
    if kind == "couple":
        for flag, given in (("--preview", preview), ("--no-link-panel", not link_panel)):
            if given and variant not in CANOPY:
                return f"{flag} belongs to the canopy: add --variant canopy."
        if variant in CANOPY and generations is not None and not 1 <= generations <= 9:
            return "--generations takes 1 to 9 generations of ancestors with --variant canopy."
        if descendants is None and layout == "page" and variant not in dots:
            return ("The couple chart prints as a poster or a book spread. The page layout is for the extended "
                    "couple: add --descendants N.")
        if descendants is not None:
            if not 1 <= descendants <= 4:
                return "--descendants takes 1 to 4 generations below the couple."
            if layout not in ("poster", "page") and variant not in dots:
                return ("The extended couple (--descendants) prints as a poster or one page. The variants "
                        f"{', '.join(dots)} also print as a3 to a0.")
    if kind == "lifelines" and scope is not None and scope not in spec["scopes"]:
        return f"The lifelines chart has no {scope!r} scope. Its scopes: {', '.join(spec['scopes'])}."
    if kind == "lifelines" and generations is not None and scope is None:
        return "--generations widens lifelines only with --scope ancestors or --scope descendants."
    if kind == "hourglass" and descendants is not None and not 0 <= descendants <= 4:
        return "--descendants takes 0 to 4 generations below the person on the hourglass."
    if variant is not None and variant not in spec["variants"]:
        return f"The {kind} chart has no {variant!r} variant. Its variants: {', '.join(spec['variants'])}."
    if kind == "family-bowtie" and descendants is not None and not 1 <= descendants <= 4:
        return "--descendants takes 1 to 4 generations below the couple."
    return None


def continuation_warning(continued: Sequence[Dict[str, Any]]) -> str:
    """A plain sentence for the report naming each person whose line continues beyond the sheet."""
    people = ", ".join(f"{c['name']} ({c['number']}, +{c['more']})" if c.get("more") else f"{c['name']} ({c['number']})"
                       for c in continued)
    return f"The lines of {len(continued)} people continue beyond the sheet: {people}." if len(continued) > 1 else \
        f"The line of 1 person continues beyond the sheet: {people}."


def _report_contract(render: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
    """Every kind's report states its fit decisions in `warnings` as sentences: this adds the cut points that a
    kind lists in `continued`."""
    @functools.wraps(render)
    def wrapped(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        report = render(*args, **kwargs)
        if report.get("continued"):
            report["warnings"] = list(report.get("warnings") or []) + [continuation_warning(report["continued"])]
        return report
    return wrapped


@_report_contract
def render_chart(con: sqlite3.Connection, workspace_root: Any, out_path: str, kind: str = "couple",
                 person: Optional[str] = None, partner: Optional[str] = None, layout: str = "poster",
                 generations: Optional[int] = None, descendants: Optional[int] = None, variant: Optional[str] = None,
                 audience: str = "private", theme: Optional[str] = None, locale: Optional[str] = None,
                 continue_sheets: bool = False, scope: Optional[str] = None, name_living: bool = False,
                 preview: bool = False, link_panel: bool = True) -> Dict[str, Any]:
    """Build, lay out and write one chart. `out_path` ending in .pdf renders through WeasyPrint; anything else
    writes the HTML only. Returns the author's report."""
    report: Dict[str, Any] = {"report_version": REPORT_VERSION, "kind": kind, "layout": layout, "unsupported": None,
                              "path": None, "warnings": []}
    problem = _validate(kind, layout, descendants, variant, continue_sheets, scope, partner, generations,
                        name_living, audience, preview, link_panel)
    if problem is None and preview and str(out_path).lower().endswith(".pdf"):
        problem = "--preview writes a web page: give -o a name that ends in .html."
    if problem:
        report["unsupported"] = problem
        return report
    if person is None:
        raise ValueError("A chart needs a person.")
    if kind == "branch-tree":
        from .branch_chart import render_branch_tree

        return render_branch_tree(con, out_path, person, layout, audience, theme, locale, report,
                                  name_living=name_living)
    if variant in CANOPY:
        from .canopy_chart import render_canopy

        return render_canopy(con, out_path, person, partner, layout, generations, descendants, audience, theme, locale,
                             report, name_living=name_living, link_panel=link_panel, preview=preview)
    if variant in ORGANIC:
        from .organic_chart import render_organic

        return render_organic(con, out_path, kind, person, partner, layout, generations, descendants, variant,
                              audience, theme, locale, report, name_living=name_living)
    from .wing_charts import WING_KINDS, render_wing_chart

    if kind in WING_KINDS:
        return render_wing_chart(con, out_path, kind, person, partner, layout, generations, descendants, variant,
                                 audience, theme, locale, report, str(workspace_root))
    if kind == "couple" and descendants is None:
        result = render_couple_chart(con, workspace_root, out_path, partner_a=person, partner_b=partner,
                                     layout=layout, generations=generations, theme=theme, locale=locale,
                                     audience=audience, name_living=name_living)
        return {"report_version": result.pop("report_version"), "kind": kind, **result}
    if kind in ("lifelines", "hourglass"):
        from .time_charts import render_time_chart

        report.update(render_time_chart(con, out_path, kind, person, partner, layout, generations, descendants,
                                        audience, theme, locale, continue_sheets, scope))
        return report

    from .couple_render import write_chart
    from .chart_plate import clearance_check

    if kind in ("descendant-fan", "fan"):
        return _render_radial(con, out_path, report, kind, person, partner, layout, generations, audience, theme,
                              locale)
    from .descendant_layout import layout_descendants, layout_extended_couple
    from .descendants import build_descendants

    if kind == "couple":
        sheet = layout_extended_couple(con, person, partner, layout, descendants=descendants or 1,
                                       generations=generations or 1, theme=theme, locale=locale, audience=audience,
                                       name_living=name_living)
        couple, chart = sheet.couple, sheet.descendants
        withheld = _merge_people(couple.withheld_people, chart.withheld_people)
        privacy = _privacy(con, withheld)
        privacy["unnamed_parents_hidden"] = couple.privacy.get("unnamed_parents_hidden", 0)
        extra = {"generations": sheet.generations, "requested_generations": generations or 1,
                 "descendant_generations": sheet.descendant_generations,
                 "requested_descendant_generations": descendants or 1,
                 "recorded_generations": {**couple.recorded_generations,
                                          "descendants": chart.recorded_generations},
                 "numbering": couple.numbering}
    else:
        def select(limit: Optional[int]) -> Any:
            return build_descendants(con, person, partner, generations=limit, locale=locale, audience=audience,
                                     all_unions=variant == "person")

        chart = select(generations)
        sheet = layout_descendants(chart, layout, theme=theme, auto=generations is None,
                                   continue_sheets=continue_sheets, reselect=select)
        withheld = chart.withheld_people
        privacy = dict(chart.privacy)
        extra = {"generations": sheet.generations,
                 # The depth asked for, or the depth selected by default (every recorded generation).
                 "requested_generations": generations if generations is not None else chart.generations,
                 "recorded_generations": {"descendants": chart.recorded_generations},
                 "numbering": "daboville", "sheets": sheet.plan}
    published = _published(sheet)
    check = clearance_check(withheld, published, chart.locale) if audience == "shared" else None
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    report.update({
        "path": paths["pdf"] or paths["html"],
        "html_path": paths["html"],
        "pdf_path": paths["pdf"],
        **extra,
        "audience": audience,
        "clearance": [] if audience == "shared" else None,
        "people_shown": len({s.card.person_id for p in sheet.pages for s in p.cards
                             if s.card is not None and getattr(s.card, "person_id", None)}),
        "continued": sheet.continued,
        "withheld": privacy["withheld"],
        "privacy": privacy,
        "warnings": list(chart.warnings) + list(sheet.warnings),
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages),
                  "pdf": paths["pdf"]},
        "cycles": chart.cycles,
        "merged_unions": chart.merged_unions,
    })
    if name_living:
        drawn = [s.card for p in sheet.pages for s in p.cards if hasattr(s.card, "person_id")]
        report_living(report, living_shown(couple, drawn) | living_shown(chart, drawn))
    return report


def _render_radial(con: sqlite3.Connection, out_path: str, report: Dict[str, Any], kind: str, person: str,
                   partner: Optional[str], layout: str, generations: Optional[int], audience: str,
                   theme: Optional[str], locale: Optional[str]) -> Dict[str, Any]:
    """The descendant fan and the ancestor fan: the same report, with wedges instead of cards."""
    from .chart_plate import clearance_check
    from .couple_render import write_chart

    if kind == "descendant-fan":
        from .descendant_fan import layout_descendant_fan
        from .descendants import build_descendants

        # Three descendant generations on a page; as many as fit on the poster.
        wanted = generations if generations is not None else (3 if layout == "page" else None)
        model = build_descendants(con, person, partner, generations=wanted, locale=locale, audience=audience)
        sheet = layout_descendant_fan(model, layout, theme=theme, auto=generations is None)
        extra = {"generations": sheet.generations,
                 "requested_generations": wanted if wanted is not None else model.generations,
                 "recorded_generations": {"descendants": model.recorded_generations},
                 "numbering": "daboville", "merged_unions": model.merged_unions}
    else:
        from .ancestor_fan import build_ancestor_fan, layout_fan

        wanted = generations if generations is not None else (5 if layout == "poster" else 4)
        model = build_ancestor_fan(con, person, generations=wanted, locale=locale, audience=audience)
        sheet = layout_fan(model, layout, theme=theme, auto=generations is None)
        extra = {"generations": sheet.generations, "requested_generations": wanted,
                 "recorded_generations": {"ancestors": model.recorded_generations},
                 "numbering": model.numbering}
    wedges = [w for p in sheet.pages for w in p.wedges]
    shown = [w.card for w in wedges if w.card is not None and w.kind in ("centre", "person")
             and getattr(w.card, "person_id", None)]
    # The descendant fan's centre names both partners of the couple.
    partner_card = getattr(model, "root_partner", None)
    if partner_card is not None and partner_card.person_id:
        shown.append(partner_card)
    published = [c.name for c in shown]
    check = clearance_check(model.withheld_people, published, model.locale) if audience == "shared" else None
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    report.update({
        "path": paths["pdf"] or paths["html"],
        "html_path": paths["html"],
        "pdf_path": paths["pdf"],
        **extra,
        "audience": audience,
        "clearance": [] if audience == "shared" else None,
        "people_shown": len({c.person_id for c in shown}),
        "continued": [],
        "withheld": model.privacy["withheld"],
        "privacy": dict(model.privacy),
        "warnings": list(model.warnings) + list(sheet.warnings),
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages),
                  "pdf": paths["pdf"]},
        "cycles": model.cycles,
    })
    return report


def _published(sheet: Any) -> List[str]:
    return [s.card.name for p in sheet.pages for s in p.cards
            if s.card is not None and getattr(s.card, "person_id", None)]


def _merge_people(*groups: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Dict[str, Dict[str, Any]] = {}
    for group in groups:
        for person in group:
            seen.setdefault(str(person["id"]), person)
    return list(seen.values())


def _privacy(con: sqlite3.Connection, people: List[Dict[str, Any]]) -> Dict[str, int]:
    from .publication_privacy import is_restricted

    privacy = {"withheld": len(people), "restricted": 0, "living": 0, "unnamed_parents_hidden": 0}
    for person in people:
        row = con.execute("SELECT privacy FROM persons WHERE id = ?", (person["id"],)).fetchone()
        privacy["restricted" if row is not None and is_restricted({"privacy": row[0]}) else "living"] += 1
    return privacy
