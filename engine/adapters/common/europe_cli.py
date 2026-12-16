"""Read-only Central European archive reports."""
import json
from contextlib import closing
from pathlib import Path

from ...core.db import connect_db
from ..fr.routes import compare
from . import europe, europe_tree, europe_index


def register(sub, country):
    index = sub.add_parser("index", help="Search or match a local CSV or Vienna directory")
    index.set_defaults(research_handler=report, operation="index", lehmann=None, person=[])
    actions = index.add_subparsers(dest="action", required=True)
    for mode in ("search", "match"):
        p = actions.add_parser(mode)
        p.add_argument("path")
        p.add_argument("--surname")
        p.add_argument("--limit", type=int, default=100)
        if mode == "match":
            p.add_argument("--person", action="append", default=[])
        if country == "at":
            p.add_argument("--lehmann", type=int, metavar="YEAR")
    names = ["sources", "coverage", "explain", "residence", *europe.STEPS]
    if country == "it":
        names.append("military")
    for name in names:
        parser = sub.add_parser(name, help="Archive " + name)
        parser.set_defaults(research_handler=report, operation=name)
        if name == "explain":
            parser.add_argument("text")
            continue
        if name == "coverage":
            parser.add_argument("place")
        else:
            parser.add_argument("--place", required=name in ("succession", "property", "residence"))
        parser.add_argument("--district")
        parser.add_argument("--from", type=int, dest="start")
        parser.add_argument("--to", type=int, dest="end")
        if name in europe.STEPS:
            parser.add_argument("--surname")
        if name == "residence":
            parser.add_argument("--tree", action="store_true")
            parser.add_argument("--household", help="Compare local CSV household snapshots")
            parser.set_defaults(draft=False)
            if country == "it":
                parser.add_argument("--draft", action="store_true")
        elif name == "succession":
            parser.add_argument("--person")
            parser.add_argument("--transcription")
        elif name == "property":
            parser.add_argument("--parcel")
            parser.add_argument("--owner")
        elif name == "emigration":
            parser.add_argument("--port")
            parser.add_argument("--destination")
        elif name == "military":
            parser.add_argument("--class", dest="birth_class", type=int, help="Look up a birth class without a tree")
        else:
            parser.add_argument("--kind")


def report(args, root, db_path):
    if args.operation == "index":
        return europe_index.run(args, db_path)
    if args.operation == "explain":
        return europe.explain(args.cmd, args.text)
    if args.operation == "military":
        if args.birth_class is not None:
            if not args.place or not 1 <= args.birth_class <= 9999:
                raise ValueError("Supply --place and a valid --class year")
            if args.start is not None or args.end is not None:
                raise ValueError("Use --class without --from or --to")
            return europe.lookup("it", args.place, args.birth_class, args.birth_class, "military", args.district)
        with closing(connect_db(db_path, read_only=True)) as db:
            return europe_tree.military(args, db)
    if args.operation == "residence":
        if not args.tree:
            result = europe_tree.residence(args, None)
        else:
            with closing(connect_db(db_path, read_only=True)) as db:
                result = europe_tree.residence(args, db)
        if args.household:
            result.update(europe_index.households(args.household))
        return result
    if args.operation in europe.STEPS:
        result = europe.guide(args)
        if args.operation == "succession" and (args.person or args.transcription):
            if not args.person or not args.transcription:
                raise ValueError("Supply both --person and --transcription")
            data = json.loads(Path(args.transcription).read_text(encoding="utf-8"))
            with closing(connect_db(db_path, read_only=True)) as db:
                result["comparison"] = compare(db, args.person, data)
        return result
    return europe.lookup(args.cmd, args.place, args.start, args.end, args.kind, args.district)
