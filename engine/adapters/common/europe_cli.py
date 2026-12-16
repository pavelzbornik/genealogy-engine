"""Read-only Central European archive reports."""
import json
from contextlib import closing
from pathlib import Path

from ...core.db import connect_db
from ..fr.routes import compare
from . import europe


def register(sub, country):
    for name in ("sources", "coverage", "explain", *europe.STEPS):
        parser = sub.add_parser(name, help="Archive " + name)
        parser.set_defaults(research_handler=report, operation=name)
        if name == "explain":
            parser.add_argument("text")
            continue
        parser.add_argument("place" if name == "coverage" else "--place", **({"required": True} if name in ("succession", "property") else {}))
        parser.add_argument("--district")
        parser.add_argument("--from", type=int, dest="start")
        parser.add_argument("--to", type=int, dest="end")
        if name in europe.STEPS:
            parser.add_argument("--surname")
        if name == "succession":
            parser.add_argument("--person")
            parser.add_argument("--transcription")
        elif name == "property":
            parser.add_argument("--parcel")
            parser.add_argument("--owner")
        elif name == "emigration":
            parser.add_argument("--port")
            parser.add_argument("--destination")
        else:
            parser.add_argument("--kind")


def report(args, root, db_path):
    if args.operation == "explain":
        return europe.explain(args.cmd, args.text)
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
