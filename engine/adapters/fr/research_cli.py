"""French offline research commands."""
import json
import sqlite3
import sys

from . import catalogue, geneabank_catalog, insee, routes


def period(parser):
    parser.add_argument("--dept", help="Department code")
    parser.add_argument("--from", type=int, dest="start")
    parser.add_argument("--to", type=int, dest="end")


def register(sub):
    p = sub.add_parser("insee", help="Manage and search a private offline INSEE death index")
    p.set_defaults(research_handler=insee.handle)
    actions = p.add_subparsers(dest="insee_cmd", required=True)
    imp = actions.add_parser("import", help="Index local fixed-width death files")
    imp.add_argument("files", nargs="+")
    imp.add_argument("--period", help="Registration period, default from filename")
    imp.add_argument("--replace", action="store_true", help="Rebuild from only the specified files")
    actions.add_parser("status", help="List files and record count")
    actions.add_parser("clear", help="Remove only the index").add_argument("--confirm", action="store_true")
    search = actions.add_parser("search", help="Search by surname and optional birth year")
    search.add_argument("surname")
    search.add_argument("--birth", type=int)
    actions.add_parser("match", help="Compare candidates with a synced tree").add_argument(
        "--tree", action="store_true", required=True)
    p = sub.add_parser("geneabank", help="Manage and search a local cached GeneaBank coverage catalog")
    p.set_defaults(research_handler=geneabank_catalog.handle)
    gbk_actions = p.add_subparsers(dest="geneabank_cmd", required=True)
    gbk_ref = gbk_actions.add_parser("refresh", help="Fetch or import the GeneaBank coverage catalog into SQLite")
    gbk_ref.add_argument("--file", default=None, help="Local HTML file to import instead of fetching live")
    gbk_actions.add_parser("status", help="Show whether the local GeneaBank catalog is cached")
    gbk_search = gbk_actions.add_parser("search", help="Search the local GeneaBank coverage catalog")
    period(gbk_search)
    gbk_search.add_argument("--country", default=None, help="Country name (e.g. France, Belgique)")
    gbk_search.add_argument("--place", default=None, help="Place or notary substring (accent-insensitive)")
    gbk_search.add_argument("--type", dest="record_type", default=None,
                            help="Record type substring (e.g. mariages, contrats, testaments)")
    gbk_search.add_argument("--year", type=int, default=None, help="Point-in-time year overlap")
    gbk_search.add_argument("--association", default=None, help="Association substring")
    gbk_search.add_argument("--limit", type=int, default=50, help="Maximum rows to return (default 50)")
    for kind in routes.STEPS:
        p = sub.add_parser(kind, help="Find sources and steps for " + kind + " research")
        period(p)
        p.add_argument("--variant", action="append", default=[])
        if kind == "emigration":
            p.add_argument("--port")
            p.add_argument("--destination")
        else:
            p.add_argument("--place", required=True)
        if kind == "property":
            p.add_argument("--owner", dest="surname")
            p.add_argument("--parcel")
        else:
            p.add_argument("--surname", required=True)
        if kind == "succession":
            p.add_argument("--person")
            p.add_argument("--transcription", help="Local JSON file with an heirs array")
        p.set_defaults(research_handler=routes.guide)
    p = sub.add_parser("coverage", help="Check census holdings in Isère (38), Rhône (69) and Savoie (73)")
    p.add_argument("place")
    p.add_argument("--kind", choices=["census"], default="census")
    period(p)
    p.set_defaults(research_handler=lambda a, *_: catalogue.coverage(a.place, a.dept, a.start, a.end))
    p = sub.add_parser("sources", help="Filter French finding aids by jurisdiction and access")
    period(p)
    for field in ("place", "holder", "kind", "indexed", "images"):
        p.add_argument("--"+field)
    p.set_defaults(research_handler=lambda a, *_: list(catalogue.sources(
        a.place, a.dept, a.start, a.end, holder=a.holder, kind=a.kind, indexed=a.indexed, images=a.images)))
    p = sub.add_parser("explain", help="Explain French citation abbreviations")
    p.add_argument("text")
    p.set_defaults(research_handler=lambda a, *_: catalogue.explain(a.text))


def run(args, root, db_path):
    try:
        if getattr(args, "start", None) and args.end and args.end < args.start:
            raise ValueError("--to precedes --from")
        print(json.dumps(args.research_handler(args, root, db_path), ensure_ascii=False, indent=2))
        return 0
    except geneabank_catalog.GeneaBankRefused as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
