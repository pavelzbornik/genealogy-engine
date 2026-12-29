"""Reports, read-only SQL, coverage and ideas."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

from ..core import backlog as backlog_mod
from ..core import connections_cli, reports
from ..core.coverage import (ROW_KEYS, PlaceCatalogue, build_coverage, diff_coverage, filter_coverage_queue,
                            format_coverage_markdown)
from ..core.db import connect_db, sync_db
from ..core.ideas import collect_ideas, format_ideas
from ..core.reasoner import run_reasoner
from ..core.storage import CanonicalStore, read_json


def register(sub) -> None:
    p_report = sub.add_parser('report', help='Read-only reports')
    report_sub = p_report.add_subparsers(dest='report_cmd', required=True)
    for name in ('person', 'record', 'volume', 'log', 'place', 'line', 'missing', 'status', 'conflicts', 'missing-parents',
                 'uncertain', 'handoff', 'backlog', 'branches', 'weak-links',
                 'line-ends'):
        p = report_sub.add_parser(name)
        p.add_argument('--json', action='store_true')
        p.add_argument('--no-sync', action='store_true')
        if name in ('person', 'record', 'branches', 'handoff', 'backlog'):
            p.add_argument('--connections', action='store_true', help='Suggest follow-up Connections queries')
        if name == 'log':
            p.add_argument('refs', nargs='*')
            p.add_argument('--last', type=int)
            p.add_argument('--full', action='store_true')
        elif name in ('person', 'record', 'volume', 'place', 'line'):
            p.add_argument('query')
            if name == 'volume':
                p.add_argument('--scan', help='Also check offline whether this scan was already read: its records, '
                                              'log entries and working files under pracovni/')
        elif name == 'uncertain':
            p.add_argument('--review', choices=('none', 'needs_review', 'council', 'reviewed'), default=None)
            p.add_argument('--confidence', choices=('clear', 'uncertain', 'illegible'), default=None)
            p.add_argument('--direct-only', action='store_true', help='Only records linked to direct ancestors')
            p.add_argument('--detect', action='store_true', help='Also detect unflagged records with uncertain wording')
        elif name == 'handoff':
            p.add_argument('--today', help='Reference date YYYY-MM-DD for overdue requests')
        elif name == 'branches':
            p.add_argument('lineage', nargs='?', help='Only this lineage (slug)')
        elif name == 'weak-links':
            p.add_argument('-n', '--limit', type=int, default=None,
                           help='Max links per list (default: 20 as text, all with --json)')
        elif name == 'backlog':
            p.add_argument('--tier', choices=backlog_mod.TIERS, default=None, help='Show only one priority tier (P0..P4)')
            p.add_argument('--kind', default=None, help='Filter to one backlog item kind (e.g. fs_missing_direct_ancestor)')
            p.add_argument('-n', '--limit', type=int, default=10, help='Max items to print per tier (default 10)')
            p.add_argument('--out', default=None, help='Write full JSON backlog snapshot to file')
            p.add_argument('--diff', default=None, help='Compare against a previous JSON backlog snapshot')
            p.add_argument('--today', help='Reference date YYYY-MM-DD for overdue requests')
    p_sql = sub.add_parser('sql', help='Run a read-only SQL query')
    p_sql.add_argument('query')
    p_sql.add_argument('--json', action='store_true')
    p_sql.add_argument('--no-sync', action='store_true')


def register_coverage(sub) -> None:
    # coverage (pokryti)
    p_cov = sub.add_parser(
        "coverage", help="Prioritized research worklist over connected family",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Census years per person: scitani_ctena (read), census_searched ([year, place, log_id], logged with\n"
            "outcome not_found or found_elsewhere, see `log add --help`), census_not_online ([year, place], the\n"
            "place has \"census_not_online\": true or a list of years, or a census volume for it has\n"
            "\"online\": false, or the census year's name lists are lost), and scitani_chybi ([year, place], still\n"
            "missing). Which years apply follows the country of the person's place in that year\n"
            "(engine/ontology/census_years.json: US federal years, Sardinian censuses in Savoy before 1861); with no\n"
            "known place the workspace's list applies. Only scitani_chybi counts toward\n"
            "step 3. census_houses_read ([year, place, [houses]]) lists houses already read for a missing year, from census\n"
            "records whose title names a house and from logged house checks. Places are shown under their place catalogue\n"
            "name; --place also matches any alias.\n\n"
            "FamilySearch snapshots (step 2) come from the work folder's fs_sync/, and in a Git worktree also\n"
            "from the main checkout's (read only; stderr names the folders). With none, \"snapshots\": {\"step_2\":\n"
            "\"unknown\"} and by_step 2 is null.\n\n"
            "--by archive counts each person once, under the archive of one place (row key place_id). The archive is\n"
            "the portal with most volumes catalogued for that place (other_archives has the rest), else that of its\n"
            "parish. Places without one are listed by country and region, or under \"unknown\". `source` is the name\n"
            "`access status` uses.\n\n"
            "Keys of every --json queue row (null when there is no value):\n"
            + "".join(f"  {key:<19} {text}\n" for key, text in ROW_KEYS.items())
        ),
    )
    p_cov.add_argument("-n", "--limit", type=int, default=None,
                       help="Max queue rows to return (default 30), or max archives with --by (default all)")
    p_cov.add_argument("--out", default=None, help="Write full JSON snapshot to file")
    p_cov.add_argument("--json", action="store_true", help="Print the complete JSON snapshot")
    p_cov.add_argument("--markdown", "--md", dest="markdown", action="store_true", help="Render filtered worklist as Markdown")
    p_cov.add_argument("--surname", "--prijmeni", dest="surname", default=None, help="Filter by surname substring")
    p_cov.add_argument("--step", "--krok", dest="step", type=int, choices=(1, 2, 3, 4, 5), default=None, help="Filter by step number (1..5)")
    p_cov.add_argument("--place", "--obec", dest="place", action="append", default=None,
                       help="Filter by place substring; a catalogue place matches under any of its names. Repeat it for "
                            "several places in one call (place_totals counts the rows of each)")
    p_cov.add_argument("--by", choices=["archive"], default=None,
                       help="Group the filtered worklist: people per archive, their places and lowest ancestor number")
    p_cov.add_argument("--diff", dest="diff_snapshot", default=None, help="Compare against a previous JSON snapshot (alias for `rozdil <file>`)")
    p_cov.add_argument("--snapshots", default=None, help="Glob for FamilySearch snapshots (relative to workspace root)")
    p_cov.add_argument("operation", nargs="?", choices=["rozdil"], help="Compare against a previous snapshot")
    p_cov.add_argument("snapshot", nargs="?", help="Previous JSON snapshot for rozdil")

    p_ideas = sub.add_parser("ideas", help="Suggest highlights (fun facts) from the direct line to verify and write up")
    p_ideas.add_argument("--json", action="store_true", help="Print every suggestion as JSON")


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser, *,
        sync_db=sync_db, connect_db=connect_db, run_reasoner=run_reasoner) -> int:
    if args.cmd in ('report', 'sql'):
        try:
            if not args.no_sync:
                sync_db(root, db_path=db_path)
            if args.cmd == 'sql':
                result = reports.run_readonly_sql(db_path, args.query)
            else:
                con = connect_db(db_path, read_only=True)
                try:
                    functions = {'person': reports.person_report, 'record': reports.record_report,
                                 'volume': reports.volume_report, 'place': reports.place_report,
                                 'line': reports.line_report, 'missing': reports.missing_report,
                                 'status': reports.status_report, 'conflicts': reports.date_conflicts_report,
                                 'missing-parents': reports.missing_parents_report}
                    if args.report_cmd == 'handoff':
                        result = reports.handoff_report(con, root, today=args.today)
                        if args.connections:
                            connections_cli.hints(con, args, result)
                        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                              else reports.format_handoff(result), end='\n' if args.json else '')
                        return 0
                    if args.report_cmd == 'branches':
                        result = reports.branches_report(con, args.lineage)
                        if args.connections:
                            connections_cli.hints(con, args, result)
                        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                              else reports.format_branches(result))
                        return 0
                    if args.report_cmd == 'weak-links':
                        limit = 20 if args.limit is None and not args.json else args.limit
                        result = reports.weak_links_report(con, limit=limit)
                        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                              else reports.format_weak_links(result))
                        return 0
                    if args.report_cmd == 'line-ends':
                        result = reports.line_ends_report(con, root)
                        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                              else reports.format_line_ends(result))
                        return 0
                    if args.report_cmd == 'backlog':
                        result = backlog_mod.build_backlog(con, root, today=args.today, connections=args.connections)
                        if args.out:
                            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
                            with open(args.out, 'w', encoding='utf-8') as fh:
                                json.dump(result, fh, ensure_ascii=False, indent=2)
                                fh.write('\n')
                        locale = CanonicalStore(root).load_project().get('locale') or 'en'
                        if args.diff:
                            prev = read_json(args.diff)
                            diff_res = backlog_mod.diff_backlog(prev, result)
                            print(json.dumps(diff_res, ensure_ascii=False, indent=2) if args.json
                                  else backlog_mod.format_backlog_diff(diff_res, locale=locale))
                            return 0
                        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                              else backlog_mod.format_backlog(
                                  result,
                                  tier=args.tier,
                                  kind=args.kind,
                                  limit=args.limit,
                                  locale=locale,
                              ))
                        return 0
                    if args.report_cmd == 'log':
                        result = reports.log_report(con, args.refs, args.last, args.full)
                    elif args.report_cmd == 'uncertain':
                        result = reports.uncertain_readings_report(
                            con,
                            review=args.review,
                            confidence=args.confidence,
                            direct_only=args.direct_only,
                            detect=args.detect,
                        )
                    elif args.report_cmd == 'volume':
                        result = reports.volume_report(con, args.query, scan=args.scan, root=root)
                    elif args.report_cmd in ('person', 'record', 'place', 'line'):
                        result = functions[args.report_cmd](con, args.query)
                        if getattr(args, 'connections', False):
                            connections_cli.hints(con, args, result)
                    else:
                        result = functions[args.report_cmd](con)
                finally:
                    con.close()
            locale = CanonicalStore(root).load_project().get('locale') or 'cs'
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                  else reports.format_report(result, locale=locale))
            return 0
        except (sqlite3.Error, ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2

    if args.cmd == "coverage":
        if bool(args.operation) != bool(args.snapshot):
            parser.error("coverage rozdil requires a snapshot path")
        diff_path = args.diff_snapshot or args.snapshot
        limit = 30 if args.limit is None and not args.by else args.limit
        if args.by and diff_path:
            parser.error("--by cannot be combined with a snapshot comparison")
        base_cov = None
        if diff_path:
            with open(diff_path, encoding="utf-8") as f:
                base_cov = json.load(f)
        if args.out and isinstance(base_cov, list):
            parser.error("--out cannot be combined with a legacy list baseline")
        sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=False)
        try:
            run_reasoner(con, write_results=True, only_main_component=True)
            full_cov = build_coverage(con, limit=None, root=root, snapshots=args.snapshots,
                                      legacy_before=base_cov if isinstance(base_cov, list) else None)
            catalogue = PlaceCatalogue.from_db(con)
            filtered = [] if diff_path else filter_coverage_queue(
                full_cov["queue"], surname=args.surname, step=args.step, place=args.place, places=catalogue)
            if args.by:
                from ..core.coverage_archives import format_archives, group_by_archive
                grouped = {"summary": full_cov["summary"], "snapshots": full_cov["snapshots"],
                           "queue_total": len(filtered), "archives": group_by_archive(con, root, filtered)}
        finally:
            con.close()
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(full_cov, f, ensure_ascii=False, indent=2)
        if diff_path:
            print(json.dumps(diff_coverage(base_cov, full_cov), ensure_ascii=False, indent=2))
        elif args.by:
            print(json.dumps(grouped, ensure_ascii=False, indent=2) + "\n" if args.json and not args.markdown
                  else format_archives(grouped, markdown=args.markdown, limit=limit), end="")
        else:
            shown = dict(full_cov)
            shown["queue_total"] = len(filtered)
            if len(args.place or ()) > 1:
                shown["place_totals"] = {q: len(filter_coverage_queue(filtered, place=q, places=catalogue))
                                         for q in args.place}
            shown["queue"] = filtered if args.json else filtered[:limit]
            if args.markdown:
                print(format_coverage_markdown(dict(full_cov, queue=filtered), limit=limit), end="")
            else:
                print(json.dumps(shown, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "ideas":
        sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=True)
        try:
            found = collect_ideas(con, CanonicalStore(root).load_project())
        finally:
            con.close()
        print(json.dumps(found, ensure_ascii=False, indent=2) if args.json else format_ideas(found), end="" if not args.json else "\n")
        return 0

    return 0
