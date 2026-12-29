"""Argument registration and dispatch for export chart."""
from __future__ import annotations

import argparse
import json

from .db import connect_db, sync_db


def register(exp_sub) -> None:
    p_chart = exp_sub.add_parser("chart", help="Export a privacy-filtered chart as a print-ready poster, page or book spread")
    chart_sub = p_chart.add_subparsers(dest="chart_kind", required=True)
    p_couple = chart_sub.add_parser("couple", help="Both partners' ancestors around one union, with its children")
    p_desc = chart_sub.add_parser("descendants", help="A couple's or one person's descendants, family by family")
    p_life = chart_sub.add_parser("lifelines", help="When the couple's family lived, side by side on one time axis")
    p_hour = chart_sub.add_parser("hourglass", help="One person's ancestors above and descendants below")
    p_dfan = chart_sub.add_parser("descendant-fan", help="A couple's descendants as rings around them")
    p_afan = chart_sub.add_parser("fan", help="One person's ancestors as a 360-degree fan")
    p_bowtie = chart_sub.add_parser("bowtie", help="One person's paternal and maternal lines as two wings")
    p_fbowtie = chart_sub.add_parser("family-bowtie",
                                     help="One person's ancestry, plus a partner and their shared descendants")
    p_pedigree = chart_sub.add_parser("pedigree", help="One person's ancestors as a horizontal tree")
    p_btree = chart_sub.add_parser("branch-tree", help="A lineage's branches as one tree, one dot per person")
    p_btree.add_argument("person", metavar="lineage", help="A lineage slug from project.json")
    for p_kind in (p_couple, p_desc, p_life, p_hour, p_dfan, p_afan, p_bowtie, p_fbowtie, p_pedigree):
        p_kind.add_argument("person", help="One partner's person ID")
    for p_kind in (p_couple, p_desc, p_life, p_hour, p_dfan, p_afan, p_bowtie, p_fbowtie, p_pedigree, p_btree):
        p_kind.add_argument("--with", dest="partner", default=None, help="The other partner (default: the partner with the most shared children)")
        p_kind.add_argument("--layout", choices=("poster", "spread", "page", "a3", "a2", "a1", "a0"), default="poster",
                            help="poster: 70 x 50 cm; page: one A4 landscape page; spread: two facing A4 pages (couple "
                                 "only); a3 to a0: landscape sheets, larger ones with more on them (couple and "
                                 "branch-tree; couple with --descendants needs --variant wings, time or tree)")
        p_kind.add_argument("--generations", type=int, default=None,
                            help="couple: ancestor generations per side; descendants: generations below the root "
                                 "(default: as many as stay legible); lifelines: how far --scope reaches (default "
                                 "2); hourglass: ancestor generations (default 2); bowtie, family-bowtie, pedigree: "
                                 "ancestor generations above the person (default: as many as stay legible; bowtie "
                                 "up to 3, family-bowtie up to 2). With --variant wings, time or tree the default is "
                                 "up to 6 for bowtie and 5 for couple and family-bowtie. With --variant canopy "
                                 "1 to 9 (default: as many as stay legible, up to 7)")
        p_kind.add_argument("--descendants", type=int, default=None,
                            help="couple: draw the union's descendants, 1 to 4 generations (the extended couple); "
                                 "hourglass: descendant generations, 0 to 4 (default 2); family-bowtie: descendant "
                                 "generations below the couple (default 2, or 3 with --variant wings, time or tree)")
        p_kind.add_argument("--variant", default=None,
                            help="descendants: couple (default) or person, one person across all their unions; "
                                 "bowtie: rect (default) or curved, the butterfly; couple, family-bowtie: boxed "
                                 "(default); all three also wings, time or tree: dots on coloured branches, placed "
                                 "by generation or by birth year; couple also canopy, for up to 9 generations")
        p_kind.add_argument("--continue", dest="continue_sheets", action="store_true",
                            help="descendants and lifelines: carry what does not fit onto further sheets")
        p_kind.add_argument("--scope", choices=("ancestors", "descendants"), default=None,
                            help="lifelines only: widen the parents, couple and children by --generations of "
                                 "ancestors or descendants")
        p_kind.add_argument("--theme", default="heirloom", help="Book theme name or path to a custom theme JSON")
        p_kind.add_argument("--locale", choices=("cs", "fr", "en"), default=None, help="Default: the workspace locale")
        p_kind.add_argument("--shared", action="store_true",
                            help="Leave every trace of withheld people out, for a rendition others will see")
        p_kind.add_argument("--name-living", action="store_true",
                            help="couple and branch-tree: name living people too, for a sheet that stays in the family "
                                 "(not with --shared)")
        p_kind.add_argument("--preview", action="store_true",
                            help="couple with --variant canopy: write one .html that shows the sheet for each number of "
                                 "generations, to choose from before printing")
        p_kind.add_argument("--no-link-panel", dest="link_panel", action="store_false",
                            help="couple with --variant canopy: leave out the panel that shows how the partners are "
                                 "related")
        p_kind.add_argument("-o", "--out", required=True, help="Output .pdf (rendered with WeasyPrint) or .html")
        p_kind.add_argument("--no-sync", action="store_true", help="Read existing engine.sqlite without running sync_db first")


def run(args: argparse.Namespace, root: str, db_path: str) -> int:
    from .charts import render_chart
    from .couple_chart import ChartDoesNotFit
    if not args.no_sync:
        sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        res = render_chart(con, root, args.out, kind=args.chart_kind, person=args.person, partner=args.partner,
                           layout=args.layout, generations=args.generations, descendants=args.descendants,
                           variant=args.variant, continue_sheets=args.continue_sheets, scope=args.scope,
                           theme=args.theme,
                           locale=args.locale, audience="shared" if args.shared else "private",
                           name_living=args.name_living, preview=args.preview, link_panel=args.link_panel)
    except (ChartDoesNotFit, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    finally:
        con.close()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 2 if res.get("unsupported") else 0
