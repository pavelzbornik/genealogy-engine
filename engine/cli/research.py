"""Disambiguation cases, research items, requests and evidence."""
from __future__ import annotations

import argparse
import json
import sys

from ..core import mailto, research
from ..core.mailto import parse_addresses, parse_draft
from ..core.research import KINDS, request_email
from ..core.storage import read_json
from .common import _json_arg


def register(sub) -> None:
    p_case = sub.add_parser("case", help="Homonymous-couple BFS disambiguation cases")
    case_sub = p_case.add_subparsers(dest="case_cmd", required=True)
    case_sub.add_parser("list", help="List disambiguation cases")
    p_case_new = case_sub.add_parser("new", help="Create a new disambiguation case")
    p_case_new.add_argument("id")
    p_case_new.add_argument("--subject", required=True)
    p_case_new.add_argument("--notes", default="")
    case_sub.add_parser("show", help="Show the full case and all outcomes").add_argument("id")
    for action, help_text in (
        ("update", "Patch subject or notes"),
        ("archive", "Pause the case queue"),
        ("reopen", "Resume the case queue"),
        ("remove", "Delete an empty case"),
        ("update-task", "Patch task candidate_id, layer, description or outcome"),
        ("reopen-task", "Return a task to the queue and keep its outcome"),
        ("remove-task", "Remove a task and its outcome"),
        ("update-record", "Patch attachment summary, houses or people"),
        ("detach", "Remove one attachment and keep the source record"),
        ("remove-candidate", "Delete a candidate without records or tasks"),
    ):
        edit = case_sub.add_parser(action, help=help_text)
        edit.add_argument("id")
        if action == "remove-candidate":
            edit.add_argument("candidate_id")
        if action in ("update-record", "detach"):
            edit.add_argument("target", help="'anchor' or candidate_id")
            edit.add_argument("record_id")
            edit.add_argument("--occurrence", type=int, help="1-based match on this target in case show order")
        if action in ("update-task", "reopen-task", "remove-task"):
            edit.add_argument("task_id")
        if action in ("update", "update-record", "update-task"):
            edit.add_argument("patch", help="JSON object or file")
        edit.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    p_case_cand = case_sub.add_parser("candidate", help="Add or update a candidate couple")
    p_case_cand.add_argument("id")
    p_case_cand.add_argument("candidate_id")
    p_case_cand.add_argument("--label", default=None)
    p_case_cand.add_argument("--status", choices=("open", "excluded", "confirmed"), default=None)
    p_case_cand.add_argument("--reason", default=None)
    p_case_rec = case_sub.add_parser("record", help="Attach a record to anchor or a candidate")
    p_case_rec.add_argument("id")
    p_case_rec.add_argument("target", help="'anchor' or candidate_id")
    p_case_rec.add_argument("record_id")
    p_case_rec.add_argument("--summary", default="")
    p_case_rec.add_argument("--house", action="append", default=[])
    p_case_rec.add_argument("--people", default=None, help="JSON list of {name, role}")
    p_case_task = case_sub.add_parser("task", help="Add a BFS layer task (1=own, 2=children/godparents/witnesses, 3=parents)")
    p_case_task.add_argument("id")
    p_case_task.add_argument("candidate_id")
    p_case_task.add_argument("--layer", type=int, choices=(1, 2, 3), required=True)
    p_case_task.add_argument("--desc", required=True)
    p_case_done = case_sub.add_parser("done", help="Mark a BFS task complete")
    p_case_done.add_argument("id")
    p_case_done.add_argument("task_id")
    p_case_done.add_argument("--outcome")
    p_case_st = case_sub.add_parser("status", help="Show current BFS layer and next tasks")
    p_case_st.add_argument("id")
    p_case_ov = case_sub.add_parser("overlap", help="Score shared houses and people between candidates and anchors")
    p_case_ov.add_argument("id")

    p_research = sub.add_parser("research", help="Research evidence")
    research_sub = p_research.add_subparsers(dest="research_cmd", required=True)
    p_res_add = research_sub.add_parser(
        "add",
        help="Add a research item from JSON",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='JSON shape: {"id": "<ascii_id>", "title": "...", "person_ids": ["..."], "extra": {"sources": [{"id": "..."}]}, "reason": "..."}',
    )
    p_res_add.add_argument("entry", help="Path to JSON object")
    for group, action in (("item", "update"), ("source", "set")):
        registry = research_sub.add_parser(group, help=f"Inspect and maintain research {group}s")
        commands = registry.add_subparsers(dest="action", required=True)
        commands.add_parser("list", help=f"Show all {group}s as JSON")
        commands.add_parser("show", help=f"Show a {group} by ID").add_argument("id")
        edit = commands.add_parser(action, help="Patch metadata from JSON" if group == "item"
                                   else "Create or patch a source from JSON")
        edit.add_argument("id")
        edit.add_argument("entry", metavar="PATCH", help="JSON file or object, null clears an optional field")
        remove = commands.add_parser("remove", help=f"Delete an unused {group}")
        writes = [remove]
        if group == "item":
            writes.append(commands.add_parser("archive", help="Close an item as deferred (odlozeno)"))
            writes.append(commands.add_parser("reopen", help="Reopen a closed item"))
        for command in writes:
            command.add_argument("id")
        for command in writes + [edit]:
            command.add_argument("--dry-run", action="store_true", help="Preview without writing")
    p_res_ev = research_sub.add_parser(
        "event",
        help="Append a research event (e.g. dalsi_krok, koncept, odeslani, odpoved, uzavreni)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Example: {"kind": "dalsi_krok", "item_ids": ["A"], "next_step": "Read the index"}\n'
               + "Kinds: " + ", ".join(sorted(KINDS)),
    )
    p_res_ev.add_argument("entry", help="Path to JSON object")
    p_fix = research_sub.add_parser("fix", help='Append a correction to a research event or cancel it with {"cancel": true}')
    p_fix.add_argument("event_id")
    p_fix.add_argument("entry", help='Path to JSON changes or {"cancel": true} in a file')
    research_sub.add_parser("status", help='Show research progress and pending requests').add_argument("--today", help="Reference date YYYY-MM-DD")
    p_stale = research_sub.add_parser(
        "stale", help="List open items whose people gained doc events of the kind the item asks about since it "
                      "last changed, strongest first (reports only)")
    p_stale.add_argument("--all", action="store_true",
                         help="List every newer doc event of every linked person, whatever its kind or role")
    p_req = research_sub.add_parser("request", help="Create, change or remove an outbound request")
    req_sub = p_req.add_subparsers(dest="request_cmd", required=True)
    p_req_set = req_sub.add_parser(
        "set", help="Create a request or change some fields (null removes a field)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='JSON shape: {"source_id": "<source>", "item_ids": ["<item>"], "title": "...", '
               '"channel": {"kind": "email|data_box|post|web_form|in_person", "address": "<the institution\'s>"}, '
               '"waits_on": ["<request>"], "note": "..."}',
    )
    p_req_set.add_argument("id")
    p_req_set.add_argument("entry", help="Path to JSON object")
    req_sub.add_parser("remove", help="Delete a request that has no events and nothing waiting on it").add_argument("id")
    p_mailto = research_sub.add_parser("mailto", help="Turn a request draft into links that open a filled-in email")
    p_mailto.add_argument("draft", help="Draft file: To:, Cc:, Subject: lines, a blank line, then the letter")
    p_mailto.add_argument("--request", help="Take the recipient from this request's email channel")
    p_mailto.add_argument("--gmail", action="store_true",
                          help="Also give a Gmail compose link (for desktop browsers; on a phone use the mailto: link)")
    p_mailto.add_argument("--outlook", action="store_true",
                          help="Also give an Outlook on the web compose link (for desktop browsers)")


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser, *,
        research_status=research.status, add_item=research.add_item, inspect_research=research.inspect_research,
        edit_research=research.edit_research, set_request=research.set_request, remove_request=research.remove_request,
        build_links=mailto.build_links, write_event=research.write_event) -> int:
    if args.cmd == "case":
        from ..core import cases as cases_mod
        try:
            if args.case_cmd == "list":
                res = {"cases": cases_mod.list_cases(root)}
            elif args.case_cmd == "new":
                res = cases_mod.create_case(root, args.id, subject=args.subject, notes=args.notes)
            elif args.case_cmd == "show":
                res = cases_mod.show_case(root, args.id)
            elif args.case_cmd in ("update", "archive", "reopen", "remove"):
                patch = _json_arg(args.patch) if args.case_cmd == "update" else None
                res = cases_mod.change_case(root, args.id, args.case_cmd, patch, args.dry_run)
            elif args.case_cmd == "remove-candidate":
                res = cases_mod.remove_candidate(root, args.id, args.candidate_id, args.dry_run)
            elif args.case_cmd == "candidate":
                res = cases_mod.add_candidate(
                    root, args.id, args.candidate_id, label=args.label, status=args.status, reason=args.reason
                )
            elif args.case_cmd in ("update-record", "detach"):
                patch = _json_arg(args.patch) if args.case_cmd == "update-record" else None
                res = cases_mod.change_record(root, args.id, args.target, args.record_id, args.case_cmd,
                                             args.occurrence, patch, args.dry_run)
            elif args.case_cmd == "record":
                people = json.loads(args.people) if args.people else []
                res = cases_mod.add_record(
                    root, args.id, target=args.target, record_id=args.record_id,
                    summary=args.summary, houses=args.house or [], people=people
                )
            elif args.case_cmd == "task":
                res = cases_mod.add_task(root, args.id, args.candidate_id, layer=args.layer, description=args.desc)
            elif args.case_cmd in ("update-task", "reopen-task", "remove-task"):
                patch = _json_arg(args.patch) if args.case_cmd == "update-task" else None
                res = cases_mod.change_task(root, args.id, args.task_id, args.case_cmd, patch, args.dry_run)
            elif args.case_cmd == "done":
                res = cases_mod.complete_task(root, args.id, args.task_id, outcome=args.outcome)
            elif args.case_cmd == "status":
                res = cases_mod.case_status(root, args.id)
            elif args.case_cmd == "overlap":
                res = cases_mod.case_overlap(root, args.id)
            else:
                raise ValueError(f"Unknown case subcommand: {args.case_cmd}")
        except (ValueError, json.JSONDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "research":
        try:
            if args.research_cmd == "status":
                res = research_status(root, args.today)
            elif args.research_cmd == "stale":
                from ..core.research import stale_items
                res = stale_items(root, broad=args.all)
            elif args.research_cmd == "add":
                res = add_item(root, read_json(args.entry), db_path=db_path)
            elif args.research_cmd in ("item", "source"):
                if args.action in ("list", "show"):
                    res = inspect_research(root, args.research_cmd, getattr(args, "id", None))
                elif args.action in ("archive", "reopen"):
                    from ..core.research import change_item_status
                    res = change_item_status(root, args.id, args.action, dry_run=args.dry_run, db_path=db_path)
                else:
                    remove = args.action == "remove"
                    res = edit_research(root, args.research_cmd, args.id, None if remove else _json_arg(args.entry),
                                        remove=remove, dry_run=args.dry_run, db_path=db_path)
            elif args.research_cmd == "request":
                if args.request_cmd == "set":
                    res = set_request(root, args.id, read_json(args.entry), db_path=db_path)
                else:
                    res = remove_request(root, args.id, db_path=db_path)
            elif args.research_cmd == "mailto":
                try:
                    with open(args.draft, encoding="utf-8-sig") as fh:
                        draft = parse_draft(fh.read())
                except OSError as exc:
                    raise ValueError("Cannot read the draft: %s" % exc)
                if args.request:
                    if draft["to"]:
                        raise ValueError("The draft has a To: line and --request names a recipient; keep one")
                    draft["to"] = parse_addresses(request_email(root, args.request))
                res = {"links": build_links(draft, web=[k for k in ("gmail", "outlook") if getattr(args, k)])}
            else:
                res = write_event(root, read_json(args.entry),
                                  target=args.event_id if args.research_cmd == "fix" else None, db_path=db_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 0
