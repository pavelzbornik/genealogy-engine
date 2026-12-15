"""French offline research commands."""
import json
import sqlite3
import sys

from . import catalogue, routes


def period(parser):
    parser.add_argument("--dept", help="Department code")
    parser.add_argument("--from", type=int, dest="start")
    parser.add_argument("--to", type=int, dest="end")


def register(sub):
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
    p = sub.add_parser("coverage", help="Check AD38 census holdings for a historical commune")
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
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
