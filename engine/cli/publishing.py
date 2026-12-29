"""Book metadata, exports, website deployment and publication proofs."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from ..core import charts_cli
from ..core.db import connect_db, sync_db
from ..core.export_gedcom import export_gedcom
from .common import _json_arg


def register_book(sub) -> None:
    book = sub.add_parser("book", help="Maintain shared book metadata")
    migrate = book.add_subparsers(dest="action", required=True).add_parser("migrate")
    migrate.add_argument("plan", help="Reviewed story and lineage changes as JSON or a file path")
    migrate.add_argument("--dry-run", action="store_true")


def register_exports(sub) -> None:
    # export gedcom
    p_exp = sub.add_parser("export", help="Export tree to standard formats")
    exp_sub = p_exp.add_subparsers(dest="exp_cmd", required=True)
    p_ged = exp_sub.add_parser("gedcom", help="Export GEDCOM 5.5.1 with QUAY, PAGE, ASSO, and living redaction")
    p_ged.add_argument("-o", "--out", default=None, help="Output .ged file path (default stdout)")
    p_ged.add_argument("--all", dest="all_persons", action="store_true", help="Include persons outside main component")
    p_ged.add_argument("--no-redact", action="store_true", help="Do not redact living persons")
    p_ged.add_argument("--profile", choices=("web", "private", "full"))
    p_ged.add_argument("--root", dest="ged_root", help="Export this person and their ancestors")
    p_ged.add_argument("--house-in-place", action="store_true")
    p_ged.add_argument("--bundle", choices=("zip", "dir"))
    p_ged.add_argument("--full-res", action="store_true")
    p_ged.add_argument("--overwrite", action="store_true", help="Replace an existing bundle or --findings file")
    p_ged.add_argument("--findings", metavar="FILE", help="When texts name withheld people, write all of them to this private file")
    p_ged.add_argument("--mark-reviewed", metavar="FILE", help="Store the reviewed marks of a --findings file, without exporting")
    p_pkg = exp_sub.add_parser("engine-package", help="Extract privacy-verified standalone genealogy-engine repository")
    p_pkg.add_argument("target_dir", help="Destination directory for standalone repository")
    p_pkg.add_argument("--overwrite", action="store_true")
    p_book = exp_sub.add_parser("book", help="Export a privacy-filtered genealogy book as HTML or WeasyPrint PDF")
    p_book.add_argument("-o", "--out", required=True, help="Output .pdf or .html file path")
    p_book.add_argument("--scope", choices=("family", "lineage", "surname", "branch"), default="family")
    p_book.add_argument("--target", default=None, help="Lineage slug, surname, or branch id/slug (required unless --scope family)")
    p_book.add_argument("--edition", choices=("general", "personal"), default="general")
    p_book.add_argument("--rendition", choices=("proof", "shared"), default="proof",
                        help="proof: private review that labels what was withheld; shared: for other readers, "
                             "refused when clearance fails")
    p_book.add_argument("--basemap", action="store_true", help="Fetch and cache Esri topographic map backgrounds by geographical extent")
    p_book.add_argument("--editorial", help="Private JSON file with book origins and story settings")
    p_book.add_argument("--theme", default="heirloom", help="Design adapter name (heirloom, nocturne, atlas) or path to custom theme JSON")
    p_book.add_argument("--profile", choices=("print", "mobile"), default="print")
    p_book.add_argument("--duplex", action="store_true", help="Mirror margins and start chapters on right-hand pages (print profile)")
    p_book.add_argument("--html-out", default=None, help="Optional explicit path for the generated HTML alongside PDF")
    p_book.add_argument("--no-sync", action="store_true", help="Read existing engine.sqlite without running sync_db first")
    p_book.add_argument("--cover", choices=("include", "omit", "only"), default="include",
                        help="omit: print interior without the cover; only: the cover alone")
    charts_cli.register(exp_sub)


def register_site(sub) -> None:
    p_inv = sub.add_parser("invites", help="Personal invite links to the family website (Netlify gate)")
    inv_sub = p_inv.add_subparsers(dest="inv_cmd", required=True)
    inv_sub.add_parser("add", help="New link for a relative; the link is printed once").add_argument("name")
    inv_sub.add_parser("list", help="Who has a link")
    p_inv_ren = inv_sub.add_parser("rename", help="Change the name on a link")
    p_inv_ren.add_argument("id")
    p_inv_ren.add_argument("name")
    inv_sub.add_parser("renew", help="Replace a lost link; the old one stops working").add_argument("id")
    inv_sub.add_parser("revoke", help="Remove a link").add_argument("id")

    p_deploy = sub.add_parser("deploy", help="Publish the static website build")
    deploy_sub = p_deploy.add_subparsers(dest="deploy_cmd", required=True)
    p_dn = deploy_sub.add_parser("netlify", help="Rebuild invite-only sites with books and deploy with NETLIFY_AUTH_TOKEN and "
                                                 "NETLIFY_SITE_ID from the workspace .env")
    p_dn.add_argument("--draft", action="store_true", help="Draft deploy on its own URL instead of production")
    p_dn.add_argument("--message", help="Note shown in the Netlify deploy log")


def register(sub) -> None:
    p_pub = sub.add_parser(
        "publish", help="Build a private book proof from a GEDCOM, ZIP or workspace without changing it",
        description="Builds a private proof in a new folder: the book interior and cover as PDFs, and a report of "
                    "what is included, left out, estimated and withheld. The input is never changed.")
    p_pub.add_argument("input", help="A .ged file, a ZIP exported by a genealogy program or an engine workspace; "
                                     "or answer, approve or package followed by a publishing folder, or mcp to run the local connector")
    p_pub.add_argument("folder", nargs="?", help="Publishing folder (default: <input name>-publication beside it)")
    p_pub.add_argument("--decision", help="answer: the decision id from the report")
    p_pub.add_argument("--choice", help="answer: one of the answers the decision allows")
    p_pub.add_argument("--dest", help="package: where to write the edition (default: <folder>/editions)")
    p_pub.add_argument("--host", help="mcp: the host that receives selections (set by the person, not the agent)")
    p_pub.add_argument("--focus", help="A family (@F1@) or a person (@I3@) from the GEDCOM")
    p_pub.add_argument("--generations", type=int, help="Generations to keep, counting the focus as 1")
    p_pub.add_argument("--language", choices=("cs", "fr", "en"))
    p_pub.add_argument("--edition", choices=("general", "personal"), default="general")
    p_pub.add_argument("--title")
    p_pub.add_argument("--profile", choices=("publication", "local"), default="publication",
                       help="local: tolerant checks for your own use; publication: the strict checks for sharing")
    p_pub.add_argument("--no-browser", action="store_true", help="Do not open the proof in a browser")
    p_pub.add_argument("--json", action="store_true", help="Print the full report as JSON")


def _serve_proof(folder: str) -> None:
    """Open the private proof page and keep it running until Ctrl-C."""
    import time
    import webbrowser
    from ..core.publication_server import start_proof_server
    server = start_proof_server(folder)
    print(f"Private proof page: {server.url}")
    print("It runs on this computer only. Press Ctrl-C to stop it.")
    webbrowser.open(server.url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


def _publish_step(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    from ..core.publication_approval import answer, approve, shared_files
    from ..core.publication_package import package
    if not args.folder:
        parser.error(f"publish {args.input} needs a publishing folder")
    folder = os.path.abspath(args.folder)
    report = json.loads(open(os.path.join(folder, "proof", "report.json"), encoding="utf-8").read())
    if args.input == "answer":
        if not (args.decision and args.choice):
            parser.error("publish answer needs --decision and --choice")
        try:
            report = answer(folder, args.decision, args.choice)
        except ValueError as exc:
            print(str(exc))
            return 1
        if report.get("verdict") == "refused":
            print(report["refusals"][0]["message"])
            return 1
        left = [d for d in report["decisions"] if d["blocking"]]
        print(f"Recorded. {len(left)} question{'s' if len(left) != 1 else ''} left before approval.")
        return 0
    if args.input == "approve":
        open_ = [d for d in report["decisions"] if d["blocking"]]
        if open_:
            print(f"{len(open_)} question{'s are' if len(open_) != 1 else ' is'} still open. Answer them first:")
            for d in open_:
                print(f"  {d['id']}: {d['message']}")
            return 2
        if not sys.stdin.isatty():
            print("Approval needs a person at a terminal, or the Approve edition button on the proof page.")
            return 2
        files = shared_files(report)
        for path in sorted(files):
            print(f"  {path}  {files[path][:12]}")
        if input("Approve these exact files? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Not approved.")
            return 2
        result = approve(folder, files)
        if not result["approved"]:
            print(f"Not approved: {result['reason']}")
            return 2
        print(f"Approved on this device as edition {result['edition_version']}. Nothing uploaded.")
        return 0
    result = package(folder, args.dest or os.path.join(folder, "editions"))
    if not result["packaged"]:
        print(f"Not packaged: {result['reason']}. Approve the edition first.")
        return 2
    print(f"Edition written to {result['path']} ({', '.join(result['print_items'])}). Nothing uploaded.")
    return 0


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser, *,
        serve_proof=_serve_proof, export_gedcom=export_gedcom, sync_db=sync_db, connect_db=connect_db) -> int:
    if args.cmd == "book":
        from ..core.book_metadata import migrate_book
        try:
            result = migrate_book(root, _json_arg(args.plan), args.dry_run)
            if not args.dry_run:
                result["sync"] = sync_db(root, db_path=db_path)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2

    if args.cmd == "export" and args.exp_cmd == "engine-package":
        from ..extract import extract_engine_repo
        if not args.overwrite and os.path.exists(args.target_dir):
            print(f"Target directory already exists: {args.target_dir}", file=sys.stderr)
            return 2
        res = extract_engine_repo(root, args.target_dir, overwrite=args.overwrite)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "export" and args.exp_cmd == "gedcom":
        from ..core.export_gedcom import export_gedcom_bundle
        from ..core.gedcom_review import mark_reviewed, reviewed_codes, short_answer, write_findings
        from ..core.publication_privacy import SharedEditionBlocked
        if args.mark_reviewed:
            try:
                count = mark_reviewed(root, args.mark_reviewed)
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
            print(f"Marked {count} findings as reviewed. Nothing was exported.")
            return 0
        if args.findings and os.path.exists(args.findings) and not args.overwrite:
            parser.error(f"{args.findings} exists and may hold your marks. Choose another file or add --overwrite.")
        if args.no_redact and args.profile and args.profile != 'full':
            parser.error('--no-redact conflicts with the selected profile')
        if args.bundle and not args.out:
            parser.error('--bundle requires --out')
        sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=True)
        try:
            options = dict(only_main_component=not args.all_persons,
                           privacy='full' if args.no_redact else args.profile,
                           root_person_id=args.ged_root, house_in_place=args.house_in_place,
                           reviewed=lambda: reviewed_codes(root))
            if args.bundle:
                export_gedcom_bundle(con, args.out, root, bundle_mode=args.bundle,
                                     full_res=args.full_res, overwrite=args.overwrite, **options)
                print(f"Wrote GEDCOM bundle to {args.out}")
                return 0
            ged_text = export_gedcom(con, **options)
        except SharedEditionBlocked as exc:
            if args.findings:
                os.makedirs(os.path.dirname(os.path.abspath(args.findings)), exist_ok=True)
                write_findings(args.findings, exc.review)
                where = f"All of them are in {args.findings}."
            else:
                where = "Add --findings FILE to get all of them in a private file."
            answer = {"clearance": "blocked", **short_answer(exc.review)}
            if len(exc.problems) <= 20:
                answer["problems"] = exc.problems
            answer["next"] = (f"Nothing was exported. {where} Edit the entries. Where a text means somebody else, set reviewed "
                              "to true in that file and run export gedcom --mark-reviewed FILE.")
            # Without --out the GEDCOM goes to stdout, which is often redirected into the file.
            print(json.dumps(answer, ensure_ascii=False, indent=2), file=sys.stdout if args.out else sys.stderr)
            return 2
        finally:
            con.close()
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "w", encoding="utf-8", newline="\n") as f:
                f.write(ged_text)
            print(f"Wrote GEDCOM to {args.out} ({len(ged_text)} bytes)")
        else:
            print(ged_text, end="")
        return 0

    if args.cmd == "export" and args.exp_cmd == "book":
        from ..core.export_book import export_book
        from ..core.publication_privacy import SharedEditionBlocked
        if args.scope != "family" and not args.target:
            parser.error(f"--target is required for --scope {args.scope}")
        if not args.no_sync:
            sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=True)
        project = Path(root) / "project.json"
        if args.no_sync and project.is_file():
            row = con.execute("SELECT value FROM _meta WHERE key = 'project_json'").fetchone()
            if row and json.loads(row[0]) != json.loads(project.read_text(encoding="utf-8-sig")):
                con.close()
                print("project.json has changed since the last sync, so --no-sync would ignore its book and privacy settings. "
                      "Nothing was exported. Run the command without --no-sync.", file=sys.stderr)
                return 2
        try:
            res = export_book(
                con,
                root,
                out_path=args.out,
                scope=args.scope,
                target=args.target,
                theme=args.theme,
                profile=args.profile,
                duplex=args.duplex,
                html_out=args.html_out,
                edition=args.edition,
                rendition=args.rendition,
                basemap=args.basemap,
                editorial=json.loads(Path(args.editorial).read_text(encoding="utf-8")) if args.editorial else None,
                cover=args.cover,
            )
        except SharedEditionBlocked as exc:
            print(json.dumps({"rendition": "shared", "clearance": "blocked", "problems": exc.problems},
                             ensure_ascii=False, indent=2))
            return 2
        finally:
            con.close()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "export" and args.exp_cmd == "chart":
        return charts_cli.run(args, root, db_path)

    if args.cmd == "invites":
        import datetime
        from ..core import invites
        today = datetime.date.today().isoformat()
        deploy_note = "Takes effect on the invite-only website after `deploy netlify`."
        try:
            if args.inv_cmd == "list":
                entries = invites.load(root)
                if not entries:
                    print('No invites yet. Add one: invites add "Name"')
                for e in entries:
                    print(f"{e['id']:>4}  {e['created']}  {e['name']}")
                return 0
            if args.inv_cmd in ("add", "renew"):
                entry, key = (invites.add(root, args.name, today) if args.inv_cmd == "add"
                              else invites.renew(root, args.id, today))
                base = invites.site_url(root)
                print(f"Link for {entry['name']} ({entry['id']}); keep it, it is not shown again:")
                print(f"  {base}/?k={key}")
                if not base:
                    print("WARNING: project.json has no site.url; put the website address in front of the link.")
                if args.inv_cmd == "renew":
                    print("The old link stops working.")
            elif args.inv_cmd == "rename":
                entry = invites.rename(root, args.id, args.name)
                print(f"{entry['id']} is now {entry['name']}.")
            else:
                entry = invites.revoke(root, args.id)
                print(f"Revoked {entry['id']} ({entry['name']}). Older deploys keep their own URLs with the old list: "
                      "delete them in the Netlify UI if the link was misused.")
        except ValueError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(deploy_note)
        return 0

    if args.cmd == "deploy" and args.deploy_cmd == "netlify":
        from ..core.deploy import DeployError, deploy_netlify
        try:
            return deploy_netlify(root, str(Path(__file__).absolute().parents[1] / "web"),
                                  prod=not args.draft, message=args.message)
        except DeployError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1

    if args.cmd == "publish" and args.input in ("answer", "approve", "package"):
        return _publish_step(args, parser)

    if args.cmd == "publish" and args.input == "mcp":
        if not args.host:
            parser.error("publish mcp needs --host <url>, the host that receives selections")
        from ..core.publication_mcp import Connector
        workspace = Path(args.folder or os.getcwd()).resolve()
        Connector(args.host, workspace=workspace if (workspace / "project.json").is_file() else None).serve()
        return 0

    if args.cmd == "publish":
        from ..core.publication import build_proof, print_summary
        source = os.path.abspath(args.input)
        folder = args.folder or os.path.join(os.path.dirname(source),
                                             os.path.splitext(os.path.basename(source.rstrip(os.sep)))[0]
                                             + "-publication")
        settings = {"edition": args.edition, "profile": args.profile}
        if args.focus:
            settings["focus"] = {"family" if args.focus.strip("@").upper().startswith("F") else "person": args.focus}
        for key in ("generations", "language", "title"):
            if getattr(args, key) is not None:
                settings[key] = getattr(args, key)
        report = build_proof(source, folder, settings)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print_summary(report, folder)
        if report["verdict"] == "refused":
            return 1
        if not (args.json or args.no_browser):
            serve_proof(folder)
        return 0

    return 0
