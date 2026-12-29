"""Argument parsing, text rendering and opt-in navigation for Connections."""

from __future__ import annotations

import argparse
import shlex

from . import connections
from .connection_index import Index, person_scope
from .connection_leads import branch_trees

HELP = {
    "compare": ("Compare identities or proposed parents", "ada --candidate iris --candidate other"),
    "gaps": ("Find missing parent evidence", "--person bram"),
    "explain": ("Explain accepted paths or cited social connections", "ada bram"),
    "person": ("Find leads for one person's connected family", "ada"),
    "between": ("Compare two families or show an accepted path", "ada bram"),
    "record": ("Follow participants in an act to other cited events", "fern_42"),
    "witness": ("List families for whom this person witnessed or sponsored an event", "iris"),
    "branch": ("Find leads outside a named branch and its subdivisions", "first away"),
    "house": ("Trace observations at one address", "east --from-year 1870"),
    "place": ("Trace observations at one place", "fern"),
    "organization": ("Trace observations linked to one organization", "guild"),
    "scan": ("Discover family pairs across the workspace", "--limit 5"),
}


class _QueryParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(connections.INVALID)

    def parse_known_args(self, *args, **kwargs):
        # Don't pass private values back to the top-level parser's diagnostic.
        parsed, extras = super().parse_known_args(*args, **kwargs)
        if extras:
            self.error(connections.INVALID)
        return parsed, extras


def register(sub):
    group = sub.add_parser("connections", help="Follow cited family leads using exact IDs")
    group.error = lambda message: argparse.ArgumentParser.error(group, connections.INVALID)
    commands = group.add_subparsers(dest="mode", required=True, parser_class=_QueryParser)
    for mode, ids in connections.MODES.items():
        description, example = HELP[mode]
        p = commands.add_parser(
            mode,
            help=description,
            description=description,
            allow_abbrev=False,
            argument_default=argparse.SUPPRESS,
            epilog=f"Try engine connections {mode} {example} --json",
        )
        for key in ids:
            p.add_argument(key, metavar=key.upper())
        p.add_argument("--json", action="store_true", default=False, help="Return structured evidence")
        p.add_argument("--no-sync", action="store_true", default=False, help="Use the current projection")
        p.add_argument("--limit", type=int, help="Page size (1 to 100, default 20)")
        p.add_argument("--offset", type=int, help="Skip this many results")
        p.add_argument("--evidence", metavar="GROUP", help="Page through evidence for this result key")
        if mode == "gaps":
            scope = p.add_mutually_exclusive_group()
            scope.add_argument("--person", help="Only evidence about this person")
            scope.add_argument("--record", help="Only evidence in this act")
        if mode == "compare":
            p.add_argument("--candidate", action="append", required=True, help="Give 2 to 10 distinct IDs")
            p.add_argument("--role", choices=("identity", "father", "mother"), help="Default is identity")
        if mode in connections.DISCOVERY:
            p.add_argument(
                "--expand", action="append", metavar="PERSON", help="Include this frequent witness (repeatable)"
            )
            p.add_argument("--frequent-only", action="store_true", help="Page through witnesses set aside")
        if mode in connections.CONTEXT:
            p.add_argument("--from-year", type=int, help="Earliest overlapping year")
            p.add_argument("--to-year", type=int, help="Latest overlapping year")


def run(con, args):
    ids = [getattr(args, key) for key in connections.MODES[args.mode]]
    options = {
        k: v
        for k, v in vars(args).items()
        if k in ("limit", "offset", "evidence", "expand", "frequent_only", "from_year", "to_year")
    }
    if args.mode == "gaps":
        options.update({k: v for k, v in vars(args).items() if k in ("person", "record")})
    if args.mode == "compare":
        options.update(candidate=args.candidate, role=getattr(args, "role", "identity"))
    return connections.query(con, args.mode, ids, **options)


def _details(data, keys):
    fields = []
    for key in keys:
        value = data.get(key)
        if value:
            label = key.replace("_", " ")
            value = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
            fields.append(f"{label} {value}")
    return " · ".join(fields)


def _evidence(group):
    yield f"{' / '.join(group['ids'])} · {group['evidence_count']} observations · --evidence {group['key']}"
    for key in (
        "via",
        "weakest",
        "shared_records",
        "reasons",
        "candidates",
        "support",
        "compatible",
        "differences",
        "conflicts",
        "unknowns",
    ):
        if group.get(key):
            yield "  " + _details(group, [key])
    for row in group["observations"]:
        if row["type"] == "relationship":
            sources = ", ".join(f"{r['record_id']} ({r['confidence']})" for r in row["citations"])
            yield f"  {row['relationship_id']}  {row['from']} ({row['role']}) → {row['to']} · {sources or 'uncited'}"
        else:
            date = connections.display_date(row) if "event_id" in row else ""
            detail = _details(
                row,
                (
                    "event_id",
                    "kind",
                    "record_id",
                    "record_kind",
                    "confidence",
                    "participant_id",
                    "subject_id",
                    "role",
                    "participant_role",
                    "place_id",
                    "address_id",
                    "field",
                    "span",
                    "rule",
                    "candidates",
                    "copy_of",
                    "reason",
                    "death_date",
                    "check",
                ),
            )
            yield "  " + " · ".join(filter(None, [row["type"], date, detail]))
    if "next_check" in group:
        yield "  Next check · " + _details(group["next_check"], group["next_check"])
    yield group["note"]
    for command in group["next_queries"]:
        yield "  engine " + shlex.join(command)


def render(result):
    page = result["page"]
    lines = [
        (
            f"{result['mode']} ({result['status']})  {page['returned']} of {page['total']}  "
            f"offset {page['offset']}  next offset {page['next_offset'] if page['next_offset'] is not None else 'none'}"
        )
    ]
    for group in result["groups"]:
        if "observations" in group:
            lines.extend(["", *_evidence(group)])
            continue
        label = " / ".join(group["ids"])
        if "connections" in group:
            label += f" · {group['connections']} connecting people" + (" (tie)" if group["tied"] else "")
        if group.get("to_line"):
            label += " · direct line"
        if "anchor_roles" in group:
            label += " · " + ", ".join(group["anchor_roles"]) + " · family " + group["family_id"]
        lines.extend(
            [
                "",
                f"{label} · {group['evidence_count']} appearances · --evidence {group['key']}"
                if group["evidence_count"]
                else label,
            ]
        )
        for row in group["appearances"]:
            detail = [
                connections.display_date(row),
                row["event_id"],
                row["record_id"],
                row["confidence"],
                row["participant_id"],
                row["role"],
                row["place_id"],
                row["address_id"],
                row["organization_id"],
                row["organization_role"],
            ]
            if row["subject_id"]:
                detail.append("subject " + row["subject_id"])
            if row["residence"]:
                detail.append("residence")
            lines.append("  " + " · ".join(filter(None, detail)))
        for step in group.get("steps", []):
            lines.append(f"  {step['relationship_id']}  {step['from']} ({step['role']}) → {step['to']}")
        lines.append(group["note"])
        lines.extend("  engine " + shlex.join(q) for q in group["next_queries"])
    frequent = result["frequent"]
    if frequent["total"]:
        lines.append(f"Frequent witnesses set aside ({frequent['total']})")
        lines.extend(f"  {w['name']} ({w['person_id']}) · {w['families']} families" for w in frequent["rows"])
    lines.extend(result["warnings"])
    return "\n".join(lines)


def hints(con, args, result):
    """Attach commands only. An existing report may include people outside the Connections scope."""
    mode = args.report_cmd
    if mode == "handoff":
        result["next_queries"] = [["connections", "scan", "--limit", "5", "--json"]]
        return
    if mode == "branches":
        trees = branch_trees(con, Index(con))
        for line in result:
            slug = line["lineage"]
            if slug not in trees:
                continue
            eligible = {(b.slug, b.root) for b in trees[slug].branches}
            for branch in line["branches"]:
                if (branch["slug"], branch["founder"]) in eligible:
                    branch["next_queries"] = [["connections", "branch", slug, branch["slug"], "--json"]]
    else:
        eligible = person_scope(con)[0] if mode == "person" else Index(con).records
        for row in result:
            if row["id"] == args.query and args.query in eligible:
                row["next_queries"] = [["connections", mode, args.query, "--json"]]
