"""Read-only Central European archive reports."""
from . import europe


def register(sub, country):
    for name in ("sources", "coverage", "explain"):
        parser = sub.add_parser(name, help="Archive " + name)
        parser.set_defaults(research_handler=report, operation=name)
        if name == "explain":
            parser.add_argument("text")
            continue
        parser.add_argument("place" if name == "coverage" else "--place")
        parser.add_argument("--district")
        parser.add_argument("--from", type=int, dest="start")
        parser.add_argument("--to", type=int, dest="end")
        parser.add_argument("--kind")


def report(args, root, db_path):
    if args.operation == "explain":
        return europe.explain(args.cmd, args.text)
    return europe.lookup(args.cmd, args.place, args.start, args.end, args.kind, args.district)
