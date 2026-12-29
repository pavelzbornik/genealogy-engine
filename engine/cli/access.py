"""Archive access, local downloads, FamilySearch and browser commands."""
from __future__ import annotations

import argparse
import json
import os
import sys

from ..core.db import connect_db, sync_db
from ..core.fs_bridge import export_fs_local_view, fs_id_duplicates


def register(sub) -> None:
    p_brake = sub.add_parser("brake", help="Shared archive request brake: status, book browser views, stop or unblock a site, braked curl")
    p_brake.add_argument("brake_args", nargs=argparse.REMAINDER,
                         help="status | book <site|url> <views> | stop <site|url> [reason] | unblock [site] | "
                              "curl <arguments>")

    p_access = sub.add_parser("access", help="Shared FIFO ticket queue and status for external sources")
    access_sub = p_access.add_subparsers(dest="access_cmd", required=True)
    p_acc_status = access_sub.add_parser("status", help="Show limits, stops, hourly budget, and queue per source")
    p_acc_status.add_argument("source", nargs="?", default=None, help="Source name, host, or URL (default: all)")
    p_acc_status.add_argument("--json", dest="as_json", action="store_true")
    from ..adapters.common import sources as _src_mod
    p_acc_take = access_sub.add_parser(
        "take", help="Request or poll a browser-access ticket",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="A ticket is a lock: nothing is sent to the source without a granted one. All uses of a source\n"
                    "share one queue and one hourly budget. Prints \"go <ticket> ...\" (exit 0) or \"wait <ticket> ...\"\n"
                    "(exit 2). The --json fields are described in the genealogy-core skill's tickets.md.",
        epilog="What one item is, per source and --use:\n" + "\n".join(
            f"  {s.name} {u.name}: 1 item = 1 {u.unit}, at most {s.browser.batch_max} per ticket,\n"
            f"      items at least {u.item_gap:g} s apart, requests at least {u.request_gap:g} s apart"
            for s in _src_mod.SOURCES.values() if s.browser is not None for u in s.browser.uses),
    )
    p_acc_take.add_argument("source", help="Source name, host, or URL (e.g. ad38, familysearch)")
    p_acc_take.add_argument("--count", type=int, required=True,
                            help="Number of items for this batch; the list below says what an item is")
    p_acc_take.add_argument("--use", default=None, help="What the ticket is for (default: image; see below)")
    p_acc_take.add_argument("--owner", default=None, help="Caller label (default: workspace folder name)")
    p_acc_take.add_argument("--ticket", default=None, help="Existing ticket id to poll")
    p_acc_take.add_argument("--wait", type=float, default=0.0, help="Seconds to poll before returning wait (capped at 540)")
    p_acc_take.add_argument("--json", dest="as_json", action="store_true")
    p_acc_next = access_sub.add_parser("next", help="Advance a granted ticket by one item, after sleeping the gap of its use")
    p_acc_next.add_argument("ticket", help="Granted ticket id")
    p_acc_done = access_sub.add_parser("done", help="Release a ticket and return unused items to the hourly budget")
    p_acc_done.add_argument("ticket", help="Ticket id")
    p_acc_done.add_argument(
        "--used",
        type=int,
        default=None,
        help="Items actually used, also when that is more than the ticket held (default: tracked items for view "
             "tickets, full ticket count for download tickets)",
    )
    p_acc_block = access_sub.add_parser("block", help="Release any ticket and record a brake stop (exit 3)")
    p_acc_block.add_argument("target", help="Source name, host, URL, or ticket id")
    p_acc_block.add_argument("reason", help="Reason for the stop")
    p_acc_env = access_sub.add_parser("check-env", help="Verify .env holds only op:// references or empty values")
    p_acc_env.add_argument("path", nargs="?", default=None, help="Path to .env file (default: <root>/.env)")

    p_dl = sub.add_parser("downloads", help="Inspect and ingest browser-downloaded archive scans")
    dl_sub = p_dl.add_subparsers(dest="dl_cmd", required=True)
    p_dl_list = dl_sub.add_parser("list", help="List recent completed scan downloads (newest first)")
    p_dl_list.add_argument("--dir", dest="downloads_dir", default=None,
                           help="Downloads directory (default: $GENEALOGY_DOWNLOADS_DIR, T3 browser downloads, or ~/Downloads)")
    p_dl_list.add_argument("--pattern", default=None, help="Filename glob filter (e.g. '*.jpg')")
    p_dl_list.add_argument("--since", type=float, default=None, help="Only files modified within the last N seconds")
    p_dl_list.add_argument("-n", "--limit", type=int, default=20, help="Max files to list (default 20)")
    p_dl_list.add_argument("--all-files", action="store_true", help="Include non-image/PDF files")
    p_dl_list.add_argument("--json", dest="as_json", action="store_true")
    p_dl_ing = dl_sub.add_parser("ingest", help="Copy or move recent downloaded scans into a target file or folder")
    p_dl_ing.add_argument("dest", help="Target file path (single scan) or folder")
    p_dl_ing.add_argument("--dir", dest="downloads_dir", default=None,
                          help="Downloads directory (default: $GENEALOGY_DOWNLOADS_DIR, T3 browser downloads, or ~/Downloads)")
    p_dl_ing.add_argument("--count", type=int, default=None, help="Number of most recent matching files to ingest")
    p_dl_ing.add_argument("--pattern", default=None, help="Filename glob filter")
    p_dl_ing.add_argument("--since", type=float, default=None, help="Only files modified within the last N seconds")
    p_dl_ing.add_argument("--prefix", default=None, help="Rename ingested files as <prefix>-01.<ext>, <prefix>-02.<ext>, ...")
    p_dl_ing.add_argument("--all-files", action="store_true", help="Include non-image/PDF files")
    p_dl_ing.add_argument("--move", action="store_true", help="Move files instead of copying")
    p_dl_ing.add_argument("--overwrite", action="store_true", help="Overwrite existing destination files")
    p_dl_ing.add_argument("--dry-run", action="store_true", help="Show what would be ingested without writing")

    # fs-local bridge
    p_fs = sub.add_parser("fs-local", help="FamilySearch canonical local view and duplicate FS ID check")
    p_fs.add_argument("--duplicates-only", action="store_true", help="Print only duplicate FS IDs")
    # signin (optional agent sign-in to browser-only sources)
    p_si = sub.add_parser("signin", help="Optional agent sign-in to a browser-only source, shared across threads on this machine")
    si_sub = p_si.add_subparsers(dest="si_cmd", required=True)
    p_si_status = si_sub.add_parser("status", help="Show the shared sign-in record and whether a new sign-in may start")
    p_si_status.add_argument("source", help="Source name from sources.py (e.g. familysearch)")
    p_si_start = si_sub.add_parser("start", help="Hand the .env credentials to an open sign-in tab once, over loopback")
    p_si_start.add_argument("source", help="Source name from sources.py (e.g. familysearch)")
    p_si_start.add_argument("--timeout", type=float, default=120.0, help="Seconds to wait for the tab (default 120)")
    p_si_start.add_argument("--force", action="store_true", help="Sign in although another agent reported a recent success")
    p_si_start.add_argument("--owner", default=None, help="Who signs in (default: workspace folder name)")
    p_si_rep = si_sub.add_parser("report", help="Record how the sign-in went after checking the tab")
    p_si_rep.add_argument("source", help="Source name from sources.py (e.g. familysearch)")
    p_si_rep.add_argument("outcome", choices=("ok", "failed", "abandoned"))
    p_si_rep.add_argument("--attempt", required=True, help="The attempt id that signin start printed")

    # page (optional Camoufox page reader)
    p_page = sub.add_parser("page", help='Optional Camoufox page reader for public pages (project.json optional_tools: ["camoufox"])')
    page_sub = p_page.add_subparsers(dest="page_cmd", required=True)
    page_sub.add_parser("setup", help="Install Camoufox into its own virtualenv (about 700 MB)")
    p_page_read = page_sub.add_parser("read", help="Read one public page through the brake and robots.txt; prints JSON")
    p_page_read.add_argument("url", help="Address of the page")
    p_page_read.add_argument("--wait", type=float, default=30.0, help="Seconds to wait for a bot check to clear (default 30)")
    p_page_read.add_argument("--screenshot", default=None, help="Save a full-page screenshot to this path")
    p_page_read.add_argument("--html", action="store_true", help="Include the page HTML in the output")
    p_page_read.add_argument("--route", choices=("direct", "vpn"), default=None,
                             help="Route for this read (default: project.json page_routes, else vpn when GENEALOGY_PAGE_PROXY is set)")
    p_page_ov = page_sub.add_parser("override", help="Open the vpn route for one stopped site for a while, only after "
                                                     "the user confirmed it (project.json vpn_override: ask)")
    p_page_ov.add_argument("site", nargs="?", help="Host or address of the site")
    p_page_ov.add_argument("--hours", type=float, default=2.0, help="How long, 1 to 24 hours (default 2)")
    p_page_ov.add_argument("--reason", default="", help='Required: the user\'s confirmation ("user confirmed: ...")')
    p_page_ov.add_argument("--clear", action="store_true", help="End the site's override now")
    p_page_ov.add_argument("--list", action="store_true", help="List the live overrides")
    p_page_robots = page_sub.add_parser("robots", help="Let the page reader read one site despite its robots.txt for a "
                                                       "while, only after the user said yes (project.json robots_override: ask)")
    p_page_robots.add_argument("site", nargs="?", help="Host or address of the site")
    p_page_robots.add_argument("--allow", action="store_true", help="Record the user's yes from the question dialog")
    p_page_robots.add_argument("--hours", type=float, default=2.0, help="How long, 1 to 24 hours (default 2)")
    p_page_robots.add_argument("--reason", default="", help="Required with --allow: the user's answer, quoted")
    p_page_robots.add_argument("--clear", action="store_true", help="End this workspace's override for the site now")
    p_page_robots.add_argument("--list", action="store_true", help="List this workspace's live overrides")
    p_page_gate = page_sub.add_parser("gate", help='May the agent click a "click to continue" gate in the browser tab? '
                                                   "Needs project.json gate_click: ask and the user's yes (--allow)")
    p_page_gate.add_argument("url", nargs="?", help="Address of the page that shows the gate")
    p_page_gate.add_argument("--allow", action="store_true", help="Record the user's yes from the question dialog")
    p_page_gate.add_argument("--hours", type=float, default=2.0, help="How long the yes holds, 1 to 24 hours (default 2)")
    p_page_gate.add_argument("--reason", default="", help="Required with --allow: the user's answer, quoted")
    p_page_gate.add_argument("--clear", action="store_true", help="End the source's allowance now")
    p_page_gate.add_argument("--list", action="store_true", help="List the live allowances")
    p_page_check = page_sub.add_parser("load-check", help="May `fr arko fetch --load-check` load an Arkothèque portal's "
                                                          "JavaScript check once in the workspace browser? Needs "
                                                          "project.json load_check: ask and the user's yes (--allow)")
    p_page_check.add_argument("url", nargs="?", help="Viewer URL of the portal")
    p_page_check.add_argument("--allow", action="store_true", help="Record the user's yes from the question dialog")
    p_page_check.add_argument("--hours", type=float, default=2.0, help="How long the yes holds, 1 to 24 hours (default 2)")
    p_page_check.add_argument("--reason", default="", help="Required with --allow: the user's answer, quoted")
    p_page_check.add_argument("--clear", action="store_true", help="End the portal's allowance now")
    p_page_check.add_argument("--list", action="store_true", help="List the live allowances")
    p_page_layers = page_sub.add_parser("layers", help="The site's access layers (reader, robots, script, trawl, browser): last "
                                                       "results, stops, the user's allowances and the layer to try next")
    p_page_layers.add_argument("site", nargs="?", help="Host or address of the site")
    p_page_layers.add_argument("--check", metavar="LAYER", help="Exit 0 when the layer may be used now, 2 when it needs "
                                                                "the user's yes or does not apply, 3 when a stop holds it")
    p_page_layers.add_argument("--allow", metavar="LAYER", help="Record the user's yes from the question dialog for a layer")
    p_page_layers.add_argument("--hours", type=float, default=2.0, help="How long the yes holds, 1 to 24 hours (default 2)")
    p_page_layers.add_argument("--reason", default="", help="Required with --allow: the user's answer, quoted")
    p_page_layers.add_argument("--note", nargs=2, metavar=("LAYER", "RESULT"),
                               help="Record a layer's result: worked, failed or refused (refused records a brake stop)")
    p_page_layers.add_argument("--why", default="", help="With --note: what happened (tier, status, what showed)")
    p_page_layers.add_argument("--how", choices=("url", "nav"), default=None,
                               help="With --note browser: the address opened directly (url), or reached through the "
                                    "site's own search box and links (nav)")
    p_page_layers.add_argument("--source", default="dialog",
                               help="With --allow: dialog (question dialog, default) or chat (the user's own words in "
                                    "this conversation, quoted in --reason)")
    p_page_layers.add_argument("--clear", metavar="LAYER", help="Forget this workspace's allowance and the site's result")
    p_page_layers.add_argument("--list", action="store_true", help="List this workspace's allowances and dead layers")
    p_page_read.add_argument("--no-solver", action="store_true",
                             help="Do not hand a lingering bot check to the GENEALOGY_PAGE_SOLVER service")

    # browser (optional workspace browser)
    p_browser = sub.add_parser("browser", help='Optional workspace browser agents may drive (project.json optional_tools: '
                                               '["workspace-browser"] and workspace_browser)')
    browser_sub = p_browser.add_subparsers(dest="browser_cmd", required=True)
    browser_sub.add_parser("setup", help="Install Playwright for the cdp backend into its own virtualenv")
    browser_sub.add_parser("status", help="Backend, reachability, user agent and tab count (never tab URLs)")


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser, *,
        sync_db=sync_db, connect_db=connect_db) -> int:
    if args.cmd == "brake":
        from ..adapters.common import brake as brake_mod
        if not args.brake_args or args.brake_args[0] not in ("status", "book", "stop", "unblock", "curl"):
            print("brake: give status, book <site|url> <views>, stop <site|url> [reason], unblock [site] or curl <arguments>", file=sys.stderr)
            return 2
        return brake_mod.main(args.brake_args) or 0
    if args.cmd == "access":
        from pathlib import Path as _Path
        from ..adapters.common import access as access_mod, brake as brake_mod, sources as sources_mod
        try:
            if args.access_cmd == "status":
                items = access_mod.status(args.source)
                if args.as_json:
                    print(json.dumps(items, ensure_ascii=False, indent=2))
                else:
                    for row in items:
                        parts = [row["source"], row["policy_text"]]
                        if row["script_gaps"] and row["policy"] == "scripts_allowed":
                            parts.append(f"script {row['script_gaps'][0]:g}/{row['script_gaps'][1]:g}s")
                        if row["browser"]:
                            b = row["browser"]
                            parts.append(f"browser:{b['kind']} {row['items_last_hour']}/{b['per_hour']}/h (max {b['batch_max']})")
                        for u in row["uses"]:
                            parts.append(f"{u['name']}: {access_mod.describe_use(sources_mod.TicketUse(**u))}")
                        if row["group"]:
                            parts.append(access_mod.describe_group(row["group"]["name"], row["group"]["members"]))
                        if row["stopped"]:
                            parts.append(f"STOPPED until {brake_mod._fmt_time(row['stopped']['until'])}: {row['stopped']['reason']}")
                        if row["queue"]:
                            q_str = ", ".join(f"{e['ticket']}({e['owner']},{e['count']},{e['state']})" for e in row["queue"])
                            parts.append(f"queue=[{q_str}]")
                        print("  ".join(parts))
                return 0
            if args.access_cmd == "take":
                owner = args.owner or _Path(args.root).resolve().name
                src = sources_mod.source_for(args.source)
                if src is not None and src.browser is not None and src.browser.needs_yes:
                    print(f"note: a ticket is not the user's yes; drive a browser there only while `engine page layers "
                          f"{src.hosts[0]} --check browser` exits 0", file=sys.stderr)
                res = access_mod.take(args.source, count=args.count, owner=owner, ticket=args.ticket, wait=args.wait,
                                      use=args.use)
                if isinstance(res, access_mod.Grant):
                    if args.as_json:
                        print(json.dumps(res.to_dict(), ensure_ascii=False))
                    else:
                        print(access_mod.go_line(res))
                    return 0
                if args.as_json:
                    print(json.dumps(res.to_dict(), ensure_ascii=False))
                else:
                    print(access_mod.wait_line(res))
                return 2
            if args.access_cmd == "next":
                print(access_mod.next_item(args.ticket))
                return 0
            if args.access_cmd == "done":
                overrun = access_mod.done(args.ticket, used=args.used)
                if overrun:
                    print(f"warning: {args.ticket} used {overrun} more than the ticket allowed; all {args.used} items "
                          "are charged to the hourly budget. Stop at the ticket's count and take another one.",
                          file=sys.stderr)
                return 0
            if args.access_cmd == "block":
                access_mod.block(args.target, args.reason)
            if args.access_cmd == "check-env":
                from ..adapters.common import credentials as cred_mod
                env_path = _Path(args.path) if args.path else (_Path(args.root) / ".env")
                if not env_path.exists():
                    if args.path:
                        print(f"File not found: {env_path}", file=sys.stderr)
                        return 2
                    print("ok")
                    return 0
                bad = cred_mod.check_env(env_path)
                if bad:
                    for key in bad:
                        print(key)
                    return 2
                print("ok")
                return 0
        except brake_mod.Stopped as exc:
            return int(exc.code) if isinstance(exc.code, int) else 3
        except SystemExit as exc:
            return int(exc.code) if isinstance(exc.code, int) else 3
        except access_mod.TicketError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0

    if args.cmd == "downloads":
        from ..adapters.common.downloads import format_downloads_list, ingest_downloads, list_downloads
        try:
            if args.dl_cmd == "list":
                items = list_downloads(
                    args.downloads_dir,
                    pattern=args.pattern,
                    since_seconds=args.since,
                    limit=args.limit,
                    all_files=args.all_files,
                )
                print(json.dumps(items, ensure_ascii=False, indent=2) if args.as_json else format_downloads_list(items))
            else:
                res = ingest_downloads(
                    args.dest,
                    downloads_dir=args.downloads_dir,
                    count=args.count,
                    pattern=args.pattern,
                    since_seconds=args.since,
                    prefix=args.prefix,
                    all_files=args.all_files,
                    move=args.move,
                    overwrite=args.overwrite,
                    dry_run=args.dry_run,
                )
                print(json.dumps(res, ensure_ascii=False, indent=2))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0

    if args.cmd == "signin":
        from ..adapters.common import credentials as cred_mod, signin as signin_mod
        owner = getattr(args, "owner", None) or os.path.basename(root)
        try:
            if args.si_cmd == "status":
                print(json.dumps(signin_mod.status(args.source), ensure_ascii=False))
                return 0
            if args.si_cmd == "report":
                signin_mod.finish(args.source, args.attempt, args.outcome)
                print(json.dumps(signin_mod.status(args.source), ensure_ascii=False))
                return 0
            handoff = signin_mod.Handoff(args.source, os.path.join(root, ".env"), timeout=args.timeout)
            attempt = signin_mod.begin(args.source, owner, timeout=args.timeout, force=args.force)
        except (ValueError, cred_mod.CredentialError) as exc:
            print(f"signin: {exc}. Without both slots, the user signs in by hand.", file=sys.stderr)
            return 2
        except signin_mod.SigninBusy as exc:
            print(f"signin: {exc}", file=sys.stderr)
            return 3
        print(json.dumps(dict(handoff.info(), attempt=attempt), ensure_ascii=False), flush=True)
        handoff.serve()
        if not handoff.served:
            try:
                signin_mod.finish(args.source, attempt, "abandoned")
            except signin_mod.SigninBusy:
                pass   # a newer attempt already replaced this one
        print(json.dumps({"served": handoff.served,
                          "next": f"check the tab, then run: engine signin report {args.source} ok|failed --attempt {attempt}"
                          if handoff.served else "the tab never asked; nothing was sent"}), flush=True)
        return 0 if handoff.served else 1

    if args.cmd == "browser":
        from ..adapters.common import workspace_browser
        if args.browser_cmd == "setup":
            code, message = workspace_browser.setup(root)
            print(message, file=sys.stderr if code else sys.stdout)
            return code
        code, output, message = workspace_browser.status(root)
        if output:
            print(json.dumps(output, ensure_ascii=False))
        if message:
            print(f"browser status: {message}", file=sys.stderr)
        return code

    if args.cmd == "page":
        from ..adapters.common import page_reader
        if args.page_cmd == "setup":
            code, message = page_reader.setup(root)
            print(f"page setup: {message}" if code == 2 else message, file=sys.stderr if code else sys.stdout)
            return code
        if args.page_cmd == "override":
            code, message, output = page_reader.override(root, args.site, hours=args.hours, reason=args.reason,
                                                         clear=args.clear, list_only=args.list)
            if output:
                print(json.dumps(output, ensure_ascii=False))
            if message:
                print(f"page override: {message}", file=sys.stderr)
            return code
        if args.page_cmd == "robots":
            code, message, output = page_reader.robots_override(root, args.site, allow=args.allow, hours=args.hours,
                                                                reason=args.reason, clear=args.clear, list_only=args.list)
            if output:
                print(json.dumps(output, ensure_ascii=False))
            if message:
                print(f"page robots: {message}", file=sys.stderr)
            return code
        if args.page_cmd in ("gate", "load-check"):
            step = page_reader.gate if args.page_cmd == "gate" else page_reader.load_check
            code, message, output = step(root, args.url, allow=args.allow, hours=args.hours,
                                                     reason=args.reason, clear=args.clear, list_only=args.list)
            if output:
                print(json.dumps(output, ensure_ascii=False))
            if message:
                print(f"page {args.page_cmd}: {message}", file=sys.stderr)
            return code
        if args.page_cmd == "layers":
            note, result = args.note or (None, None)
            code, message, output = page_reader.layers(root, args.site, check=args.check, allow=args.allow, note=note,
                                                       result=result, why=args.why, hours=args.hours,
                                                       reason=args.reason, clear=args.clear, list_only=args.list,
                                                       how=args.how, source=args.source)
            if output:
                print(json.dumps(output, ensure_ascii=False))
            if message:
                print(f"page layers: {message}", file=sys.stderr)
            if code == 0 and output.get("layers"):
                print(page_reader.layers_table(output), file=sys.stderr)
            return code
        shot = os.path.abspath(args.screenshot) if args.screenshot else None
        res = page_reader.read(root, args.url, wait=args.wait, screenshot=shot, want_html=args.html, route=args.route,
                               solver=not args.no_solver)
        if res.output:
            print(json.dumps(res.output, ensure_ascii=False))
        if res.message:
            print(res.message if res.message.startswith("page ") else f"page read: {res.message}", file=sys.stderr)
        return res.code

    if args.cmd == "fs-local":
        sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=True)
        try:
            if args.duplicates_only:
                print(json.dumps(fs_id_duplicates(con), ensure_ascii=False, indent=2))
            else:
                view = export_fs_local_view(con)
                print(json.dumps({"count": len(view), "duplicates": fs_id_duplicates(con)}, ensure_ascii=False, indent=2))
        finally:
            con.close()
        return 0

    return 0
