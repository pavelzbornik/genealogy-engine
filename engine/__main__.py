"""CLI entrypoint for genealogy-engine: `python -I -X utf8 -m engine <command> ...`."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from typing import List, Optional

from .adapters.fr import research_cli
from .adapters.common import europe_cli
from .core.calendars import date_text_error, parse_date
from .core.coverage import (ROW_KEYS, PlaceCatalogue, build_coverage, diff_coverage, filter_coverage_queue,
                            format_coverage_markdown)
from .core.db import connect_db, default_db_path, fts_search, sync_db
from .core.edits import (REGISTRIES, clear_boxes, record_media, accept_conflict, add_event_evidence, add_event_participant, add_name_variant,
                         correct_person_event, edit_graph_entry, import_recorded, inspect_registry, link_person_record, merge_events,
                         remove_event_evidence, remove_event_participant, remove_name_variant, remove_record,
                         edit_relationship, remove_relationship, show_relationship, edit_exception, inspect_exception,
                         remove_registry, retarget_relationship, set_boxes, set_fs_id, set_fs_ids,
                         set_participant_age, set_participant_occupation, update_event,
                         set_participant_recorded, set_participant_role,
                         edit_side_note, set_person_living, set_person_name, set_person_note, set_person_privacy, set_person_sex,
                         set_unnamed_parent, show_record, unlink_person_record, update_record,
                         upsert_registry)
from .core import marks
from .core.consistency import export_records
from .core.merge import merge_person, rename_person
from .core.mailto import build_links, parse_addresses, parse_draft
from .core.research import (KINDS, add_item, edit_research, inspect_research, remove_request, request_email, set_request, source_findings, write_event,
                            status as research_status)
from .core.export_gedcom import export_gedcom
from .core.fs_bridge import export_fs_local_view, fs_id_duplicates
from .core.ideas import collect_ideas, format_ideas
from .core.ontology import load_ontology
from .core.reasoner import run_reasoner
from .core.storage import CanonicalStore, read_json
from .core.writer import ValidationError, append_search_log, apply_record_bundle, outside_date_findings, precision_findings
from .core.history import OUTCOMES
from .core.interpreter import git_launch_findings
from .core import audit as audit_mod
from .core import backlog as backlog_mod
from .core import connections_cli
from .core import reports
from .core import web_check as web_check_mod
from .upstream import check_upstream, read_baseline_tag


def _configure_stdio() -> None:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")


def _json_arg(value: str):
    """Read a JSON argument given inline (starts with { or [) or as a path to a JSON file."""
    if value.lstrip().startswith(("{", "[")):
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"The inline JSON argument is not valid JSON ({exc})") from exc
    if not os.path.isfile(value):
        raise ValueError(f"File not found: {value} (give a path to a JSON file, or the JSON object inline)")
    try:
        return read_json(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{value} is not valid JSON ({exc})") from exc


class _RecordCommandParser(argparse.ArgumentParser):
    def parse_known_args(self, args=None, namespace=None):
        # With an optional source, argparse consumes the scan as the ID if an option splits the pair.
        if (self.prog.endswith(" record media") and args and len(args) >= 3
                and not args[0].startswith("-") and args[1] in ("--contrast", "--kontrast")):
            args = [args[1], args[0], *args[2:]]
        return super().parse_known_args(args, namespace)


def _print_git_launch_findings(root: str) -> None:
    for message in git_launch_findings(root):
        print("Warning: " + message, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m engine", description="genealogy-engine CLI")
    parser.add_argument("--root", default=".", help="Workspace root directory containing project.json and data/")
    parser.add_argument("--db", default=None, help="Override SQLite database path")

    sub = parser.add_subparsers(dest="cmd", required=True)

    desk = sub.add_parser("desk", help="Private research dashboard and next-session queue")
    desk_commands = desk.add_subparsers(dest="action", required=True)
    desk.set_defaults(payload=None, port=0)
    serve = desk_commands.add_parser("serve", help="Open the loopback dashboard")
    serve.add_argument("--port", type=int, default=0, help="Local port (default: choose a free port)")
    desk_commands.add_parser("state", help="Read the queue and history without claiming work")
    for action, help_text in (
        ("assess", "Record or replace a source assessment"), ("withdraw", "Withdraw an assessment"),
        ("claim", "Claim the first eligible task"), ("release", "Return an interrupted task"),
        ("result", "Record the result of a claim"), ("correct", "Append a correction to history"),
    ):
        desk_commands.add_parser(action, help=help_text).add_argument("payload", help="JSON file or object")

    # sync
    p_sync = sub.add_parser("sync", help="Incrementally sync canonical data files into SQLite")
    p_sync.add_argument("--force", action="store_true", help="Force full rebuild of SQLite")

    # check
    p_check = sub.add_parser("check", help="Run ontology & graph reasoner checks")
    p_check.add_argument("--main-only", action="store_true", help="Check only main family component")
    p_check.add_argument("--staged", action="store_true", help="Check only staged Git changes (same as `hook check`)")
    p_check.add_argument("--json", dest="as_json", action="store_true", help="Emit full JSON report")
    p_check.add_argument("--audit", action="store_true", help="Also run full quality audit checks")
    p_check.add_argument("--fix-event-copies", action="store_true",
                         help="First delete stale copies of events stored in more than one file, keeping the copy "
                              "in the file its record's volume picks")

    # audit
    p_audit = sub.add_parser("audit", help="Run read-only quality audit checks")
    p_audit.add_argument(
        "--section",
        action="append",
        choices=("all",) + audit_mod.AUDIT_SECTIONS,
        help="Limit audit to one or more sections (default: all)",
    )
    p_audit.add_argument("--main-only", action="store_true", help="Scope person checks to main family component")
    p_audit.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON report")
    p_audit.add_argument("--strict", action="store_true", help="Return exit code 1 if any error-severity finding exists")
    p_audit.add_argument("--no-sync", action="store_true", help="Inspect existing SQLite database without syncing")
    p_audit.add_argument("--accepted", action="store_true",
                         help="With --section consistency: list the conflicts accepted by person accept-conflict")

    # consistency (backfill of what each record says about a participant)
    p_cons = sub.add_parser("consistency", help="Backfill `recorded` (names as each record writes them)")
    cons_sub = p_cons.add_subparsers(dest="cons_cmd", required=True)
    p_cons_exp = cons_sub.add_parser(
        "export", help="Write one JSON line per record: its transcription and participants, for a text model")
    p_cons_exp.add_argument("out", help="Output JSONL file")
    p_cons_exp.add_argument("--persons", choices=("kekule", "all"), default="kekule",
                            help="kekule (default): only records citing a direct-line person's event")
    p_cons_imp = cons_sub.add_parser(
        "import", help="Write filled `recorded` objects back; values not found in the record's text are refused")
    p_cons_imp.add_argument("input", help="JSONL lines {record_id, participants: [{event_id, person_id, recorded}]}")
    p_cons_imp.add_argument("--dry-run", action="store_true", help="Report what would be written and refused")

    # web-check
    p_wchk = sub.add_parser("web-check", help="Crawl a live web server to detect broken internal URLs (and optionally compare against legacy)")
    p_wchk.add_argument("base_url", help="Target base URL (e.g. http://127.0.0.1:4321/)")
    p_wchk.add_argument("--compare", dest="legacy_url", default=None, help="Optional legacy base URL to compare 200 URLs against")
    p_wchk.add_argument("--seed", action="append", default=None, help="Extra seed path(s) to crawl")
    p_wchk.add_argument("--max-pages", type=int, default=2000, help="Maximum URLs to check (default 2000)")
    p_wchk.add_argument("--concurrency", type=int, default=8, help="Parallel HTTP workers (default 8)")
    p_wchk.add_argument("--insecure", action="store_true", help="Skip TLS certificate verification")
    p_wchk.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON report")

    # search
    p_search = sub.add_parser(
        "search", help="Diacritic-insensitive FTS5 search",
        description="Diacritic-insensitive FTS5 search. When no entry has every word, entries with any of them are "
                    "listed, each marked \"match\": \"any_word\".")
    p_search.add_argument("query")
    p_search.add_argument("--type", dest="entity_type", choices=["person", "record", "private_record", "log", "story", "research"])
    p_search.add_argument("-n", "--limit", type=int, default=20)

    # record apply
    p_rec = sub.add_parser("record", help="Record operations")
    rec_sub = p_rec.add_subparsers(dest="rec_cmd", required=True, parser_class=_RecordCommandParser)
    p_apply = rec_sub.add_parser(
        "apply",
        help="Validate and atomically apply a record bundle JSON",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Bundle JSON shape:\n"
            '  {"record": {"id": "<ascii_id>", "volume_id": "<vol>", "kind": "baptism|marriage|death|census|cadastre|succession|fiscal|...",\n'
            '              "date": "YYYY-MM-DD", "title": "...", "summary": "...", "url": "https://...",\n'
            '              "extraction_state": "complete|partial", "transcription": {"orig": "...", "translation": "..."}},\n'
            '   "new_persons": [{"id": "<ascii_id>", "full_name": "...", "sex": "M|F|U"}],\n'
            '   "events": [{"id": "<ascii_id>", "kind": "baptism", "date": {"iso": "1850-05-12", "year": 1850, "month": 5, "day": 12, "precision": "exact"},\n'
            '               "place_id": "pl_...", "address_id": "addr_...", "detail": "...",\n'
            '               "participants": [{"person_id": "...", "role": "principal|father|mother|godparent|witness|heir|...",\n'
            '                                 "occupation": "...", "age_text": "30"}],\n'
            '               "evidence": [{"record_id": "<rec>", "confidence": "doc|prob|fam|mh"}]}],\n'
            '   "relationships": [{"id": "<ascii_id>", "kind": "parent_child|couple", "from_person_id": "...", "to_person_id": "...",\n'
            '                      "role": "father|mother|marriage", "evidence": [{"record_id": "<rec>", "confidence": "doc"}]}]}\n'
            "Run `record coverage <bundle.json>` before applying to verify all ages/occupations/names are extracted."
        ),
    )
    p_apply.add_argument("bundle", help="Path to JSON bundle file")
    p_apply.add_argument("--allow-homonym", action="store_true", help="Allow new person with same name/year as existing")
    p_apply.add_argument(
        "--relocate-events",
        action="store_true",
        help="Replace copies of the supplied event IDs in other shards with the complete bundle versions",
    )
    p_show = rec_sub.add_parser("show", help="Print the canonical record as JSON, including private text")
    p_show.add_argument("id", help="Canonical record ID")
    p_show.add_argument("--media", action="store_true", help="List scan and preview paths and removal blockers")
    p_update = rec_sub.add_parser("update", help="Patch a record without replacing its events")
    p_update.add_argument("id", help="Canonical record ID")
    p_update.add_argument("patch", help="JSON file or inline object with title, summary, url, scan, kind, date, "
                          "private, transcription or extraction_state (complete or partial). Use null to clear "
                          "optional fields.")
    p_update.add_argument("--dry-run", action="store_true", help="Validate and list changes without writing")

    p_rec_rm = rec_sub.add_parser("remove", help="Remove a record; refuses while events, links or exceptions cite it")
    p_rec_rm.add_argument("id", help="Canonical record ID")
    p_rec_rm.add_argument("--cascade", action="store_true",
                          help="Remove events and relationships whose only evidence is this record, detach it from the rest")
    p_rec_rm.add_argument("--keep-media", action="store_true", help="Keep the record's scan and crop (sources/ and crops/, or zdroje/ and vyrezy/)")
    p_rec_rm.add_argument("--reason", default=None, help="Why the record goes; written to the research log")
    p_rec_rm.add_argument("--dry-run", action="store_true", help="Print what would change and write nothing")

    p_extr = sub.add_parser("extraction", help="Extraction quality")
    extr_sub = p_extr.add_subparsers(dest="extr_cmd", required=True)
    p_eval = extr_sub.add_parser("eval", help="Measure the coverage checks on records marked with record verify")
    p_eval.add_argument("--list", dest="list_only", action="store_true", help="List the verified records instead")
    p_eval.add_argument("--json", dest="as_json", action="store_true")

    # log add
    p_log = sub.add_parser("log", help="Research log operations")
    log_sub = p_log.add_subparsers(dest="log_cmd", required=True)
    p_log_add = log_sub.add_parser(
        "add",
        help="Append a log entry from JSON file",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Entry JSON shape:\n"
            '  {"date": "YYYY-MM-DD", "title": "...", "text": "...",\n'
            '   "coverage": [{"repository": "...", "collection": "...", "ref": "...", "years": "1850-1890",\n'
            '                 "checked": "catalog|index|register|compiled", "access": "script|browser|on_request|blocked", "url": "...",\n'
            '                 "purpose": ["birth"],\n'
            '                 "pages": "images 12-48", "gaps": "images 30-31 torn", "query": "surname Carver",\n'
            '                 "control": {"query": "Anna Miller 1850", "found": true},\n'
            '                 "results": 40, "result_limit": 100, "rows_reviewed": 40}]}\n'
            "Use --outcome limited when only part of the source was checked; not_found requires index or register coverage.\n"
            "The fields from purpose on are optional. purpose is a list of birth (or baptism), marriage, death (or burial),\n"
            "parents and other. checked is compiled when only other researchers' notes or trees were read. control is a search for an entry known to be in the index, results the\n"
            "total the site reports, result_limit the most it shows. not_found is refused when the control was not found,\n"
            "when fewer rows were reviewed than there are results, or when the limit was reached and no total is given.\n"
            "Unknown fields are refused.\n"
            "\n"
            "A census attempt adds a census object, with the census volume when there is one:\n"
            '  {"text": "...", "volume_id": "<volume>", "census": {"year": 1900, "place_id": "<place>", "place": "..."}}\n'
            "year is required unless volume_id names a volume with \"kind\": \"census\" and \"year\" (its \"place_id\"\n"
            "fills in the place too). A place text that matches the place catalogue gets its place_id on write.\n"
            "With --person <ID>:searched and --outcome not_found or found_elsewhere, `coverage` lists that year under\n"
            "census_searched for the person instead of scitani_chybi; limited stays missing.\n"
            "A search of some houses only lists them: {\"place_id\": \"<place>\", \"houses\": [\"14\", \"194\"]}. It leaves the year\n"
            "missing and shows the houses as already read; a place text with a house number needs houses. A house check\n"
            "that looked for a family rather than a person can go without --person and --outcome."
        ),
    )
    p_log_add.add_argument("entry", help="Path to JSON log entry file")
    p_log_add.add_argument("--person", action="append", default=[], help="Person ID with optional :searched or :mentioned")
    p_log_add.add_argument("--outcome", choices=sorted(OUTCOMES))
    p_log_add.add_argument("--same-attempt")
    for action, help_text in (("show", "Show the original, corrections and current log entry as JSON"),
                              ("fix", "Append a correction to a search or note"),
                              ("cancel", "Exclude a mistaken search or note from current results")):
        command = log_sub.add_parser(action, help=help_text)
        command.add_argument("log_id")
        if action == "fix":
            command.add_argument("patch", help="JSON object or file of changed fields, null clears an optional field")
        if action != "show":
            command.add_argument("--reason", required=True, help="Why this entry needs correction")
            command.add_argument("--dry-run", action="store_true", help="Validate and preview without appending")
    p_log_cov = log_sub.add_parser("coverage", help="List what logged searches covered (repository, years, how far, access)")
    p_log_cov.add_argument("--access", choices=("script", "browser", "on_request", "blocked"))
    p_log_cov.add_argument("--person", default=None, help="Only searches for this person ID")
    p_log_cov.add_argument("--json", dest="as_json", action="store_true")

    from .core.batch import manifest_help
    p_batch = sub.add_parser(
        "batch",
        help="Run a JSON manifest of write steps; rehearse all on a scratch copy before writing",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Manifest JSON shape:\n"
            '  {"steps": [\n'
            '    {"op": "record apply", "bundle": "work/bundle.json"},\n'
            '    {"op": "record media", "src": "work/scan.jpg", "record_id": "<id>", "crop": "0.1,0.2,0.9,0.6"},\n'
            '    {"op": "record boxes", "record_id": "<id>", "boxes": [[0.1, 0.2, 0.5, 0.4]]},\n'
            '    {"op": "person name-variant", "person_id": "<id>", "name": "<variant>", "record_id": "<rec>"},\n'
            '    {"op": "person name-variant", "person_id": "<id>", "name": "<variant>", "remove": true},\n'
            '    {"op": "log add", "entry": {"text": "..."}, "persons": ["<id>:searched"], "outcome": "found"},\n'
            '    {"op": "research event", "entry": "work/event.json"}\n'
            "  ]}\n"
            + manifest_help()
        ),
    )
    p_batch.add_argument("manifest", help="Path to the manifest JSON (see engine/core/batch.py)")
    p_batch.add_argument("--dry-run", action="store_true", help="Rehearse only; write nothing")
    p_batch.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations in deferred edit steps")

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

    p_relationship = sub.add_parser("relationship", help="Manage parent_child and couple relationships and citations")
    relationship_sub = p_relationship.add_subparsers(dest="relationship_cmd", required=True)
    relationship_sub.add_parser("show", help="Print the canonical relationship and citations").add_argument("id")
    for action, help_text in (("add", "Create a relationship with evidence"),
                              ("update", "Patch kind, role, status, proof or notes"),
                              ("add-evidence", "Cite a record or correct one citation with replace=true"),
                              ("remove-evidence", "Detach one record while retaining at least one source")):
        parser_rel = relationship_sub.add_parser(action, help=help_text, description=help_text)
        if action != "add":
            parser_rel.add_argument("id")
            parser_rel.add_argument("--reason", help="Required for updates, replacements and removals")
        if action == "remove-evidence":
            parser_rel.add_argument("record_id")
        else:
            parser_rel.add_argument("entry", help="JSON object or file")
        parser_rel.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
        parser_rel.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_rel_re = relationship_sub.add_parser(
        "retarget", help="Point a relationship at another person (kind, role and id stay)")
    p_rel_re.add_argument("id")
    p_rel_re.add_argument("--from", dest="from_person", help="The new parent (or first partner)")
    p_rel_re.add_argument("--to", dest="to_person", help="The new child (or second partner)")
    p_rel_re.add_argument("--evidence", help="Record that shows the new link; replaces the old citations")
    p_rel_re.add_argument("--confidence", help="Confidence of --evidence: doc, prob, fam or mh")
    p_rel_re.add_argument("--note", help="Note on --evidence")
    p_rel_re.add_argument("--reason", help="What the sources show; required, written to the research log")
    p_rel_re.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_rel_rm = relationship_sub.add_parser("remove", help="Delete a relationship that should not exist (people stay)")
    p_rel_rm.add_argument("id")
    p_rel_rm.add_argument("--reason", help="Why the relationship is wrong; required, written to the research log")
    p_rel_rm.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")

    for parser_rel in (p_rel_re, p_rel_rm):
        parser_rel.add_argument("--dry-run", action="store_true", help="Preview changes without writing")

    book = sub.add_parser("book", help="Maintain shared book metadata")
    migrate = book.add_subparsers(dest="action", required=True).add_parser("migrate")
    migrate.add_argument("plan", help="Reviewed story and lineage changes as JSON or a file path")
    migrate.add_argument("--dry-run", action="store_true")

    p_registry = sub.add_parser("registry", help="Edit volumes, places, addresses, documents and branches")
    registry_sub = p_registry.add_subparsers(dest="registry_cmd", required=True)
    for action in ("list", "show"):
        inspect = registry_sub.add_parser(action, help=f"{action.capitalize()} canonical entries as JSON")
        inspect.add_argument("kind", choices=REGISTRIES)
        if action == "show":
            inspect.add_argument("id")
    p_reg_rm = registry_sub.add_parser("remove", help="Remove an unreferenced registry entry")
    p_reg_rm.add_argument("kind", choices=REGISTRIES)
    p_reg_rm.add_argument("id")
    p_reg_rm.add_argument("--reason", default=None, help="Why the entry goes; written to the research log")
    p_reg_rm.add_argument("--dry-run", action="store_true", help="Check without writing")
    p_reg_merge = registry_sub.add_parser(
        "merge", help="Move references and merge a duplicate place or address")
    p_reg_merge.add_argument("kind", choices=("places", "addresses"))
    p_reg_merge.add_argument("keep_id", help="The entry that stays")
    p_reg_merge.add_argument("drop_id", help="The duplicate that is folded in and deleted")
    p_reg_merge.add_argument("--reason", default="", help="Why the entries are duplicates; written to the research log")
    p_reg_merge.add_argument("--dry-run", action="store_true", help="Show the plan without writing")
    p_reg_merge.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_upsert = registry_sub.add_parser("upsert", help='Create or patch a registry entry and optionally unset fields')
    p_upsert.add_argument("kind", choices=REGISTRIES)
    p_upsert.add_argument("id")
    p_upsert.add_argument("entry", help="JSON object or file with fields to add or change")
    p_upsert.add_argument("--unset", action="append", default=[], help="Remove a dotted field path (repeatable)")
    p_upsert.add_argument("--dry-run", action="store_true", help="Preview changed fields without writing")

    p_org = sub.add_parser("organization", help="Manage organisations (companies, regiments, factories, schools, guilds)")
    org_sub = p_org.add_subparsers(dest="org_cmd", required=True)
    p_org_list = org_sub.add_parser("list", help="List organisations as JSON")
    p_org_list.add_argument("--kind", default=None, help="Filter by organization kind")
    p_org_list.add_argument("--place", default=None, help="Filter by seat_place_id")
    p_org_show = org_sub.add_parser("show", help="Show one organisation as JSON")
    p_org_show.add_argument("id")
    p_org_add = org_sub.add_parser("add", help="Add a new organisation entry")
    p_org_add.add_argument("id")
    p_org_add.add_argument("entry", help="JSON object or file with organisation fields")
    p_org_add.add_argument("--dry-run", action="store_true", help="Validate without writing")
    p_org_edit = org_sub.add_parser("edit", help="Patch an existing organisation entry")
    p_org_edit.add_argument("id")
    p_org_edit.add_argument("entry", help="JSON object or file with fields to change")
    p_org_edit.add_argument("--unset", action="append", default=[], help="Remove a top-level field (repeatable)")
    p_org_edit.add_argument("--dry-run", action="store_true", help="Preview changed fields without writing")
    p_org_merge = org_sub.add_parser("merge", help="Merge a duplicate organisation into another, keeping both names")
    p_org_merge.add_argument("keep_id", help="Organisation ID that stays")
    p_org_merge.add_argument("drop_id", help="Duplicate organisation ID to fold in and delete")
    p_org_merge.add_argument("--reason", default=None, help="Why the entries are duplicates; written to the research log")
    p_org_merge.add_argument("--dry-run", action="store_true", help="List changes without writing")
    p_org_rm = org_sub.add_parser("remove", help="Remove an organisation (refuses while referenced unless --force)")
    p_org_rm.add_argument("id")
    p_org_rm.add_argument("--force", action="store_true", help="Clear organization_id on referencing events and remove")
    p_org_rm.add_argument("--reason", default=None, help="Why the entry goes; written to the research log")
    p_org_rm.add_argument("--dry-run", action="store_true", help="List changes without writing")
    p_org_link = org_sub.add_parser("link-open-data", help="Link structured open-data organisation references without rewriting records (dry-run by default)")
    p_org_link.add_argument("refs", help="Path to JSON mapping/list of structured open-data organisation references")
    p_org_link.add_argument("--siren-map", default=None, help="Optional JSON mapping commune_code -> 9-digit French SIREN")
    p_org_link.add_argument("--apply", action="store_true", help="Write changes to data/organizations.json and event shards (default is dry-run)")
    p_org_link.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner findings during write check")

    p_od = sub.add_parser("open-data", help="Search local Czech and French official open-data extracts (read-only dry-run by default)")
    od_sub = p_od.add_subparsers(dest="od_cmd", required=True)
    p_od_status = od_sub.add_parser("status", help="Inspect available local open-data cache files and place index")
    p_od_status.add_argument("--country", required=True, choices=["cz", "fr", "CZ", "FR"], help="Country adapter (cz or fr)")
    p_od_status.add_argument("--data-dir", default=None, help="Path to local open-data cache directory")

    p_od_search = od_sub.add_parser("search", help="Search local open-data extracts, classify surnames, validate, deduplicate, and report")
    p_od_search.add_argument("--country", required=True, choices=["cz", "fr", "CZ", "FR"], help="Country adapter (cz or fr)")
    p_od_search.add_argument("--data-dir", required=True, help="Path to local open-data cache directory (read-only)")
    p_od_search.add_argument("--surname", action="append", default=[], help="Target surname to search (repeatable; defaults to workspace surnames)")
    p_od_search.add_argument("--dataset", action="append", default=[], choices=["justice", "ares", "volby", "res", "psp", "udhpsh"], help="Limit CZ datasets (repeatable: justice, ares, volby, res, psp, udhpsh)")
    p_od_search.add_argument("--include-sirene", action="store_true", help="FR opt-in: include INSEE Sirene (statutDiffusion=='O' only)")
    p_od_search.add_argument("--include-elus", action="store_true", help="FR opt-in: include RNE Élus")
    p_od_search.add_argument("--max-national", type=int, default=800, help="Surname national count cutoff for small_local vs common")
    p_od_search.add_argument("--max-radius-km", type=float, default=80.0, help="Median distance cutoff (km) for small_local vs common")
    p_od_search.add_argument("--common-radius-km", type=float, default=15.0, help="Radius in km around non-big-city workspace places for common surnames (default: 15)")
    p_od_search.add_argument("--core-lineages", action="store_true", help="Target only primary lineage surnames (omitting bare fragments of compound lineages)")
    p_od_search.add_argument("--bulk-threshold", type=int, default=25, help="Max new persons emitted without --confirm-bulk (default: 25)")
    p_od_search.add_argument("--confirm-bulk", action="store_true", help="Allow emitting a batch exceeding --bulk-threshold new persons")
    p_od_search.add_argument("--cog-index", default=None, help="Optional path to built fr_cog.sqlite index")
    p_od_search.add_argument("--out-dir", default=None, help="Optional output folder for report.json, batch.json, and org_refs.json (never writes workspace data/)")
    p_od_search.add_argument("--json", dest="as_json", action="store_true", help="Emit full JSON report to stdout")

    p_surname = sub.add_parser("surname", help="Surname section of lineage pages: names, origin text and figures")
    surname_sub = p_surname.add_subparsers(dest="surname_cmd", required=True)
    p_sn_index = surname_sub.add_parser("index-kotik", help="Rebuild the local Czech surname dictionary from OCR")
    p_sn_index.add_argument("directory", help="Folder containing book.xml and supplementary printed pages")
    p_sn_lookup = surname_sub.add_parser("lookup", help="Check local Kotík or Italian surname sources")
    p_sn_lookup.add_argument("name", help="Surname, with or without diacritics")
    p_sn_lookup.add_argument("--source", choices=["kotik", "it"], default="kotik", help="Local source (default: kotik)")
    p_sn_lookup.add_argument("--directory", help="Folder of saved Italian HTML pages (--source it)")
    for command in (p_sn_index, p_sn_lookup):
        command.add_argument("--book", help="Path to the local Kotík SQLite index")
    p_sn_show = surname_sub.add_parser("show", help="Print one entry, or every lineage with its names and figures")
    p_sn_show.add_argument("line", nargs="?")
    p_sn_names = surname_sub.add_parser("names", help="Set the names to look up (default: the lineage forms)")
    p_sn_names.add_argument("line")
    p_sn_names.add_argument("names", nargs="*")
    p_sn_names.add_argument("--clear", action="store_true", help="Go back to the lineage forms")
    p_sn_origin = surname_sub.add_parser("origin", help="Set the cited origin paragraph")
    p_sn_origin.add_argument("line")
    p_sn_origin.add_argument("--text", help="Origin paragraph; *word* is shown in italics")
    p_sn_origin.add_argument("--meaning", help="Short meaning for the card heading")
    p_sn_origin.add_argument("--category", help="Category in the language of the family site")
    p_sn_origin.add_argument("--status", choices=["possible", "reviewed"], help="Editorial assessment of the meaning")
    p_sn_origin.add_argument("--source", action="append", default=[], help="Citation (repeatable, at least one)")
    p_sn_origin.add_argument("--clear", action="store_true", help="Remove the origin text")
    p_sn_import = surname_sub.add_parser("import", help="Import figures or local book evidence")
    sn_import_sub = p_sn_import.add_subparsers(dest="provider", required=True)
    p_sn_fr = sn_import_sub.add_parser("fr-insee", help="INSEE Fichier des noms: births by département, 1891-2000")
    p_sn_fr.add_argument("--dep", required=True, help="noms2008dep.txt (départemental file)")
    p_sn_fr.add_argument("--nat", required=True, help="noms2008nat.txt (national file)")
    p_sn_cz = sn_import_sub.add_parser("cz-mvcr", help="MV ČR surname frequency (2017): residents by ORP")
    p_sn_cz.add_argument("--obec", required=True, help="četnost-příjmení-obec.xls")
    p_sn_cz.add_argument("--dnar", required=True, help="četnost-příjmení-dnar.xls (by year of birth)")
    p_sn_book = sn_import_sub.add_parser("kotik", help="Save evidence from the local 1897 dictionary")
    p_sn_book.add_argument("--book", help="Local Kotík SQLite index")
    p_sn_book.add_argument("--line", action="append", required=True, help="Lineage to import (repeatable)")
    p_sn_forget = surname_sub.add_parser("clear-book", help="Clear saved excerpts, keeping editorial text")
    p_sn_forget.add_argument("line")
    for p_prov in (p_sn_fr, p_sn_cz):
        p_prov.add_argument("--line", action="append", default=[], help="Only this lineage (repeatable)")
    p_sn_clear = surname_sub.add_parser("clear-stats", help="Remove the figures, keep names and origin")
    p_sn_clear.add_argument("line")
    p_sn_rm = surname_sub.add_parser("remove", help="Remove the whole entry")
    p_sn_rm.add_argument("line")
    for p_sn in (p_sn_names, p_sn_origin, p_sn_fr, p_sn_cz, p_sn_clear, p_sn_rm, p_sn_book, p_sn_forget):
        p_sn.add_argument("--dry-run", action="store_true", help="Show the change without writing it")

    p_rec_cov = rec_sub.add_parser("coverage", help="List ages, occupations and names a record's text has and its "
                                   "participants lack (exit 1 when there are some)")
    p_rec_cov.add_argument("target", help="Path to an unapplied bundle JSON, or a stored record ID")
    p_rec_cov.add_argument("--json", dest="as_json", action="store_true")
    p_rec_ver = rec_sub.add_parser("verify", help="Mark a complete record as checked by hand against its scan")
    p_rec_ver.add_argument("id", help="Canonical record ID")
    p_rec_ver.add_argument("--clear", action="store_true", help="Remove the mark")
    p_rec_read = rec_sub.add_parser("reading", help="Set or clear reading confidence and review status on a record")
    p_rec_read.add_argument("id", help="Canonical record ID")
    p_rec_read.add_argument("--confidence", choices=("clear", "uncertain", "illegible"), default=None)
    p_rec_read.add_argument("--review", choices=("none", "needs_review", "council", "reviewed"), default=None)
    p_rec_read.add_argument("--note", default=None, help="What is uncertain or needs re-reading")
    p_rec_read.add_argument("--read-by", dest="read_by", default=None, help="Model or reader identifier")
    p_rec_read.add_argument("--clear", action="store_true", help="Remove all reading status fields")
    p_rec_cause = rec_sub.add_parser("cause", help="Set or clear structured cause_of_death on a record")
    p_rec_cause.add_argument("id", help="Canonical record ID")
    p_rec_cause.add_argument("--status", choices=("stated", "illegible", "blank", "no_column"), default=None)
    p_rec_cause.add_argument("--original", default=None, help="Verbatim historical cause wording")
    p_rec_cause.add_argument("--translation", default=None, help="Localized translation of the historical term")
    p_rec_cause.add_argument("--confidence", choices=("doc", "prob"), default=None)
    p_rec_cause.add_argument("--note", default=None, help="Context or legibility note")
    p_rec_cause.add_argument("--clear", action="store_true", help="Remove cause_of_death")
    p_boxes = rec_sub.add_parser("boxes", help="Set record highlight boxes")
    p_boxes.add_argument("id")
    p_boxes.add_argument("entry", nargs="?", help="JSON file or object with boxes and optional note")
    p_boxes.add_argument("--clear", action="store_true", help="Clear highlights, crop note and status")

    p_mark = sub.add_parser("mark", help="Readings placed on a record's scan, or faces on a family photo")
    mark_sub = p_mark.add_subparsers(dest="mark_cmd", required=True)
    mark_help = {"list": "List the marks in reading order as JSON", "add": "Add a mark, or several from a file",
                 "edit": "Change or move one mark", "remove": "Remove one mark",
                 "preview": "Write a local page with the numbered boxes on the picture"}
    for action, text in mark_help.items():
        p = mark_sub.add_parser(action, help=text)
        p.add_argument("kind", choices=marks.KINDS)
        p.add_argument("id", help="Record ID, or the photo's ID in documents.json")
        if action in ("edit", "remove"):
            p.add_argument("mark_id", help="Mark ID such as m1")
        if action in ("add", "edit"):
            clears = ", or none to clear it" if action == "edit" else ""
            p.add_argument("--box", help="left,top,right,bottom as fractions 0..1 of the picture")
            p.add_argument("--text", help="Record: the reading, as written")
            p.add_argument("--person", dest="person_id", help="ID of the person that the words mean or the face shows" + clears)
            p.add_argument("--name", help="Photo: someone who is not in the tree")
            p.add_argument("--deceased", action="store_true", default=None, help="Photo: the one named has died, so the website may show the name")
            p.add_argument("--unknown", action="store_true", default=None, help="Photo: nobody knows yet who it is")
            p.add_argument("--note", help="Short explanation for visitors" + clears)
            p.add_argument("--uncertain", action="store_true", default=None, help="The reading or the person is not certain")
            if action == "edit":
                p.add_argument("--certain", dest="uncertain", action="store_false", help="Take the uncertainty back")
                p.add_argument("--not-deceased", dest="deceased", action="store_false", help="Photo: take --deceased back")
            else:
                p.add_argument("--file", dest="entry", help='JSON list of marks, or an object {"marks": [...]}')
            p.add_argument("--after", metavar="MARK", help="Record: place it after this mark; first puts it before all")
        if action == "remove":
            p.add_argument("--reason", help="Reason for removal in the research log")
        if action == "preview":
            p.add_argument("-o", "--out", required=True, help="HTML file to write, such as work/marks.html")
        elif action != "list":
            p.add_argument("--dry-run", action="store_true", help="Check and show the result without writing")

    p_media = rec_sub.add_parser("media", help="Save full scan (sources/) and web preview (crops/) for a record")
    p_media.add_argument("src", nargs="?", help="Downloaded source scan (omit to inspect or remove media)")
    p_media.add_argument("--remove", action="store_true", help="Remove only committed scans and previews")
    for removal_parser in (p_boxes, p_media):
        removal_parser.add_argument("--dry-run", action="store_true", help="Preview removal")
        removal_parser.add_argument("--reason", help="Reason for removal in the research log")
    p_media.add_argument("id", help="Canonical record ID (files saved as sources/<id>.jpg and crops/<id>.jpg; zdroje/ and vyrezy/ in an unmigrated workspace)")
    p_media.add_argument("crop", nargs="?", default=None, help="Optional normalized crop x0,y0,x1,y1 in 0..1")
    p_media.add_argument("--contrast", "--kontrast", dest="contrast", action="store_true", help="Enhance contrast on faded scans")

    exceptions = sub.add_parser("exception", help="Inspect and correct confirmed exceptions")
    exception_sub = exceptions.add_subparsers(dest="exception_cmd", required=True)
    exception_sub.add_parser("list", help="List all exceptions as JSON")
    exception_sub.add_parser("show", help="Show one exception as JSON").add_argument("id")
    for action in ("update", "remove"):
        edit = exception_sub.add_parser(action, help=action.capitalize() + " a general exception")
        edit.add_argument("id")
        if action == "update":
            edit.add_argument("patch", help="JSON file or object with reason or record_id")
        else:
            edit.add_argument("--reason", required=True)
            edit.add_argument("--allow-soft", action="store_true", help="Allow a soft finding to reopen")
        edit.add_argument("--dry-run", action="store_true", help="Preview changes without writing")

    p_person = sub.add_parser("person", help="Inspect or edit an existing person")
    person_sub = p_person.add_subparsers(dest="person_cmd", required=True)
    p_event = sub.add_parser("event", help="Inspect, update, merge, supersede or remove a canonical event")
    event_sub = p_event.add_subparsers(dest="event_cmd", required=True)
    event_show = event_sub.add_parser("show", help="Show the full event as JSON, including superseded claims")
    event_show.add_argument("id")
    event_show.add_argument("--json", action="store_true", help="Output JSON (default)")
    event_update = event_sub.add_parser("update", help="Patch one event without changing its evidence or participants")
    event_update.add_argument("id")
    event_update.add_argument("entry", help="JSON file or object with kind, date, place_id, address_id, "
                               "address_unresolved, occupation, status, conflict_note or detail")
    event_update.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    event_update.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    occupation = person_sub.add_parser("set-occupation", help="Correct one participant's occupation")
    occupation.add_argument("event_id")
    occupation.add_argument("id")
    occupation.add_argument("occupation", nargs="?")
    occupation.add_argument("--role")
    occupation.add_argument("--clear", action="store_true")
    occupation.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    for group, action, description in (
        (person_sub, "remove", "Remove an unreferenced person"),
        (event_sub, "remove", "Remove an unreferenced event and keep its sources"),
        (event_sub, "supersede", "Retire a claim and keep its participants and evidence"),
    ):
        edit = group.add_parser(action, help=description)
        edit.add_argument("id")
        edit.add_argument("--reason", required=True, help="Reason to record in the research log")
        edit.add_argument("--dry-run", action="store_true", help="Check references and preview affected files")
        edit.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")

    p_person_show = person_sub.add_parser("show", help="Look up a person by ID, slug, FamilySearch ID, Kekulé or name")
    p_person_show.add_argument("query", help="Person ID, slug, FamilySearch ID, Kekulé number or name substring")
    p_person_show.add_argument("--json", dest="as_json", action="store_true")
    p_person_show.add_argument("--no-sync", action="store_true")
    p_person_fs = person_sub.add_parser(
        "fs-id",
        help="Set or clear FamilySearch ID for one person (<id> [fs_id]) or many (<id>=<fs_id> ... or --batch file.json)",
    )
    p_person_fs.add_argument("items", nargs="*", help="<id> [fs_id] or one or more <id>=<fs_id> pairs (empty value clears)")
    p_person_fs.add_argument("--batch", default=None, help="JSON file (or - for stdin) mapping person_id -> fs_id (or null)")
    p_person_link = person_sub.add_parser("link-record", help='Add a legacy person-record link without changing event evidence')
    p_person_link.add_argument("id")
    p_person_link.add_argument("record_id", help="Existing record to link in legacy_record_links.json")
    p_person_unlink = person_sub.add_parser("unlink-record", help="Remove a legacy person-record link from legacy_record_links.json")
    p_person_unlink.add_argument("id")
    p_person_unlink.add_argument("record_id")
    p_person_nv = person_sub.add_parser(
        "name-variant", help="Record an alternate spelling / name variant for a person, or remove one with --remove")
    p_person_nv.add_argument("id")
    p_person_nv.add_argument("name")
    p_person_nv.add_argument("--record", dest="record_id", default=None,
                             help="Record the variant came from; with --remove, remove only that record's entry")
    p_person_nv.add_argument("--remove", action="store_true",
                             help="Delete the matching variant instead of adding it (error if none matches)")
    p_person_sn = person_sub.add_parser("set-name", help="Update a person's primary given_name, surname, full_name and optional slug")
    p_person_sn.add_argument("id")
    p_person_sn.add_argument("--given", dest="given_name", default=None, help="New primary given name")
    p_person_sn.add_argument("--surname", default=None, help="New primary surname")
    p_person_sn.add_argument("--full-name", dest="full_name", default=None, help="Explicit display full_name (default: derived from given + surname)")
    p_person_sn.add_argument("--maiden-surname", dest="maiden_surname", default=None, help="Maiden/birth surname (empty string clears)")
    keep_grp = p_person_sn.add_mutually_exclusive_group()
    keep_grp.add_argument("--keep-variant", dest="keep_variant", action="store_true", default=None,
                          help="Always preserve the previous primary name in name_variants")
    keep_grp.add_argument("--no-keep-variant", dest="keep_variant", action="store_false",
                          help="Do not add the previous primary name to name_variants")
    slug_grp = p_person_sn.add_mutually_exclusive_group()
    slug_grp.add_argument("--slug", default=None, help="Set a new ASCII URL slug (old slug is kept in legacy_ids)")
    slug_grp.add_argument("--refresh-slug", dest="refresh_slug", action="store_true",
                          help="Regenerate slug from the updated name and birth year (old slug is kept in legacy_ids)")
    p_person_note = person_sub.add_parser("note", help="Replace, append to or clear a person's notes")
    p_person_note.add_argument("id")
    p_person_note.add_argument("text", nargs="?", default=None, help="New note text")
    p_person_note.add_argument("--append", action="store_true", help="Add the text as a new paragraph")
    p_person_note.add_argument("--clear", action="store_true", help="Remove the notes")
    p_person_side = person_sub.add_parser(
        "side-note", help="Correct a passage in a SIDE card (a note on relatives outside the direct line), on the "
                          "person who holds it and in every copy its relatives show")
    p_person_side.add_argument("id", help="The person who holds the card, or a relative who shows it")
    p_person_side.add_argument("--old", required=True, help="Passage to replace, exactly as it reads now; must occur once")
    p_person_side.add_argument("--new", required=True, help="Text to put in its place")
    p_person_side.add_argument("--reason", required=True, help="Why, for the research log")
    p_person_side.add_argument("--card", help="Name of the card, when several of the person's cards hold the passage")
    p_person_side.add_argument("--dry-run", action="store_true", help="List the persons whose card would change")
    p_person_sex = person_sub.add_parser("sex", help="Correct a person's recorded sex (M, F or U)")
    p_person_sex.add_argument("id")
    p_person_sex.add_argument("sex", choices=("M", "F", "U"))
    p_person_living = person_sub.add_parser(
        "living", help="Mark a person living (true) or dead (false), or clear the override (auto) "
                       "so birth and death dates decide")
    p_person_living.add_argument("id")
    p_person_living.add_argument("living", choices=("true", "false", "auto"))
    p_person_privacy = person_sub.add_parser(
        "privacy", help="Hide a person from the website whatever living_policy says (restricted), or lift that (default). "
                        "Lists what disappears and which texts may still name them")
    p_person_privacy.add_argument("id")
    p_person_privacy.add_argument("privacy", choices=("restricted", "default"))
    p_person_privacy.add_argument("--reason", default="", help="Kept in the log, never shown on the site")
    p_person_privacy.add_argument("--dry-run", action="store_true")
    p_person_unp = person_sub.add_parser(
        "unnamed-parent", help="Mark a father or mother the records never name (the fan chart shows the line as ended)")
    p_person_unp.add_argument("id")
    p_person_unp.add_argument("role", choices=("father", "mother"))
    p_person_unp.add_argument("--record", help="Record that leaves the parent out, normally the baptism")
    p_person_unp.add_argument("--note", help="Short explanation")
    p_person_unp.add_argument("--public", action="store_true",
                              help="The family agrees to show it for a child born within the last 100 years")
    p_person_unp.add_argument("--clear", action="store_true", help="Remove the mark")
    p_person_event = person_sub.add_parser("correct-event", help="Change date, place_id, status, conflict_note or detail of one event")
    p_person_event.add_argument("id")
    p_person_event.add_argument("event_id")
    p_person_event.add_argument("entry", help="Path to a JSON file, or an inline JSON object, with any of date, place_id, status (accepted|disputed|superseded), conflict_note, detail (null removes a note or the date)")
    p_person_event.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_add_ev = person_sub.add_parser("add-evidence", help="Cite one record on an existing event")
    p_person_add_ev.add_argument("id")
    p_person_add_ev.add_argument("event_id")
    p_person_add_ev.add_argument("entry", help='Path to a JSON file, or an inline JSON object, '
                                               '{"record_id", "confidence": "doc|prob|fam|mh", "note"}; '
                                               'add "replace": true to change an existing citation')
    p_person_add_ev.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_add_part = person_sub.add_parser("add-participant", help="Add one participant to an existing event")
    p_person_add_part.add_argument("event_id")
    p_person_add_part.add_argument("entry", help='Path to a JSON file, or an inline JSON object, '
                                                 '{"person_id", "role", "occupation", "age_text", "recorded"}; '
                                                 'give "new_person": {"id", "full_name", "sex"} to create the person; '
                                                 '"recorded" is what the record itself says about the person '
                                                 '(given, surname, birth_surname, origin, origin_place_id, house)')
    p_person_add_part.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_accept = person_sub.add_parser(
        "accept-conflict", help="Accept a cross-record conflict checked on the scans (audit --section consistency)")
    p_person_accept.add_argument("id")
    p_person_accept.add_argument("kind", choices=("name", "birth_surname", "birth_year", "origin"))
    p_person_accept.add_argument("--reason", help="What the scans showed; required unless --remove")
    p_person_accept.add_argument("--remove", action="store_true", help="Drop the accepted conflict of this kind")
    p_person_set_rec = person_sub.add_parser(
        "set-recorded", help="Set what one record says about a participant (name, birth surname, origin, house)")
    p_person_set_rec.add_argument("event_id")
    p_person_set_rec.add_argument("id")
    p_person_set_rec.add_argument("recorded", help='Path to a JSON file, or an inline JSON object with any of '
                                                   'given, surname, birth_surname, origin, origin_place_id, house, '
                                                   'copied as written in the record; {} removes it')
    p_person_set_age = person_sub.add_parser(
        "set-age", help="Set, replace or clear one participant's stated age (age_text) on an existing event")
    p_person_set_age.add_argument("event_id")
    p_person_set_age.add_argument("id")
    p_person_set_age.add_argument("age_text", nargs="?", help='The age as the record states it, e.g. "23" or "81 10/12"')
    p_person_set_age.add_argument("--clear", action="store_true", help="Remove the stated age")
    p_person_set_age.add_argument("--role", help="The participant's role, when the person takes part twice")
    p_person_set_age.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_set_role = person_sub.add_parser(
        "set-role", help="Change one participant's role on an existing event (age, occupation and recorded stay)")
    p_person_set_role.add_argument("event_id")
    p_person_set_role.add_argument("id")
    p_person_set_role.add_argument("role", help="The new role, one the event kind allows")
    p_person_set_role.add_argument("--from-role", help="The participant's current role, when the person takes part twice")
    p_person_set_role.add_argument("--reason", help="What the record shows; goes to the research log")
    p_person_set_role.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_rm_part = person_sub.add_parser(
        "remove-participant", help="Remove a participant attached to an event by mistake (the person stays)")
    p_person_rm_part.add_argument("event_id")
    p_person_rm_part.add_argument("id")
    p_person_rm_part.add_argument("--reason", help="Why the person does not belong to the event; required")
    p_person_rm_part.add_argument("--role", help="The participant's role, when the person takes part twice")
    p_person_rm_part.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    for group, command in ((person_sub, "merge-events"), (event_sub, "merge")):
        p_person_merge_ev = group.add_parser(
            command, help="Fold an event recorded twice into one (citations and participants of both)")
        p_person_merge_ev.add_argument("keep_event_id", help="The event that stays")
        p_person_merge_ev.add_argument("drop_event_id", help="The event folded in and deleted")
        p_person_merge_ev.add_argument("--reason", help="Why the two events are one; required")
        p_person_merge_ev.add_argument("--dry-run", action="store_true", help="Show the merged event without writing")
        p_person_merge_ev.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_rm_ev = person_sub.add_parser("remove-evidence", help="Drop one record's citation from an existing event")
    p_person_rm_ev.add_argument("id")
    p_person_rm_ev.add_argument("event_id")
    p_person_rm_ev.add_argument("record_id")
    p_person_rm_ev.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_rename = person_sub.add_parser("rename-id", help="Give a person a new id and move every reference to it")
    p_person_rename.add_argument("old_id")
    p_person_rename.add_argument("new_id", help="Plain ASCII id; the old id is kept in legacy_ids")
    p_person_rename.add_argument("--reason", default="")
    p_person_rename.add_argument("--dry-run", action="store_true")
    p_person_merge = person_sub.add_parser("merge", help='Fold a duplicate person into the retained person and move references')
    p_person_merge.add_argument("keep_id", help="Person to retain")
    p_person_merge.add_argument("drop_id", help="Duplicate to remove")
    p_person_merge.add_argument("--reason", default="", help="Why these people are the same")
    p_person_merge.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    p_person_merge.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")

    # ontology describe
    p_ont = sub.add_parser("ontology", help="Inspect declarative domain ontology")
    ont_sub = p_ont.add_subparsers(dest="ont_cmd", required=True)
    p_desc = ont_sub.add_parser("describe", help="Describe required roles and constraints for an event kind")
    p_desc.add_argument("event_kind")

    # date parse
    p_date = sub.add_parser("date", help="Parse historical date (including French Republican calendar)")
    p_date.add_argument("text")

    # upstream check
    p_up = sub.add_parser("upstream", help="Check upstream sarsonj/rodokmen-skill archive changes")
    up_sub = p_up.add_subparsers(dest="up_cmd", required=True)
    p_up_chk = up_sub.add_parser("check", help="Check for new watched reference/archive tool changes")
    p_up_chk.add_argument("--since", default=None, help="Baseline tag (default from .upstream_archive_ref)")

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
    p_chart = exp_sub.add_parser("chart", help="Export a privacy-filtered chart as a print-ready poster, page or book spread")
    chart_sub = p_chart.add_subparsers(dest="chart_kind", required=True)
    p_couple = chart_sub.add_parser("couple", help="Both partners' ancestors around one union, with its children")
    p_desc = chart_sub.add_parser("descendants", help="A couple's or one person's descendants, family by family")
    p_life = chart_sub.add_parser("lifelines", help="When the couple's family lived, side by side on one time axis")
    p_hour = chart_sub.add_parser("hourglass", help="One person's ancestors above and descendants below")
    p_dfan = chart_sub.add_parser("descendant-fan", help="A couple's descendants as rings around them")
    p_afan = chart_sub.add_parser("fan", help="One person's ancestors as a 360-degree fan")
    p_bowtie = chart_sub.add_parser("bowtie", help="One person's paternal and maternal lines as two wings")
    p_fbowtie = chart_sub.add_parser("family-bowtie",
                                     help="One person's ancestry, plus a partner and their shared descendants")
    p_pedigree = chart_sub.add_parser("pedigree", help="One person's ancestors as a horizontal tree")
    p_btree = chart_sub.add_parser("branch-tree", help="A lineage's branches as one tree, one dot per person")
    p_btree.add_argument("person", metavar="lineage", help="A lineage slug from project.json")
    for p_kind in (p_couple, p_desc, p_life, p_hour, p_dfan, p_afan, p_bowtie, p_fbowtie, p_pedigree):
        p_kind.add_argument("person", help="One partner's person ID")
    for p_kind in (p_couple, p_desc, p_life, p_hour, p_dfan, p_afan, p_bowtie, p_fbowtie, p_pedigree, p_btree):
        p_kind.add_argument("--with", dest="partner", default=None, help="The other partner (default: the partner with the most shared children)")
        p_kind.add_argument("--layout", choices=("poster", "spread", "page", "a3", "a2", "a1", "a0"), default="poster",
                            help="poster: 70 x 50 cm; page: one A4 landscape page; spread: two facing A4 pages (couple "
                                 "only); a3 to a0: landscape sheets, larger ones with more on them (couple and "
                                 "branch-tree; couple with --descendants needs --variant wings, time or tree)")
        p_kind.add_argument("--generations", type=int, default=None,
                            help="couple: ancestor generations per side; descendants: generations below the root "
                                 "(default: as many as stay legible); lifelines: how far --scope reaches (default "
                                 "2); hourglass: ancestor generations (default 2); bowtie, family-bowtie, pedigree: "
                                 "ancestor generations above the person (default: as many as stay legible; bowtie "
                                 "up to 3, family-bowtie up to 2). With --variant wings, time or tree the default is "
                                 "up to 6 for bowtie and 5 for couple and family-bowtie. With --variant canopy "
                                 "1 to 9 (default: as many as stay legible, up to 7)")
        p_kind.add_argument("--descendants", type=int, default=None,
                            help="couple: draw the union's descendants, 1 to 4 generations (the extended couple); "
                                 "hourglass: descendant generations, 0 to 4 (default 2); family-bowtie: descendant "
                                 "generations below the couple (default 2, or 3 with --variant wings, time or tree)")
        p_kind.add_argument("--variant", default=None,
                            help="descendants: couple (default) or person, one person across all their unions; "
                                 "bowtie: rect (default) or curved, the butterfly; couple, family-bowtie: boxed "
                                 "(default); all three also wings, time or tree: dots on coloured branches, placed "
                                 "by generation or by birth year; couple also canopy, for up to 9 generations")
        p_kind.add_argument("--continue", dest="continue_sheets", action="store_true",
                            help="descendants and lifelines: carry what does not fit onto further sheets")
        p_kind.add_argument("--scope", choices=("ancestors", "descendants"), default=None,
                            help="lifelines only: widen the parents, couple and children by --generations of "
                                 "ancestors or descendants")
        p_kind.add_argument("--theme", default="heirloom", help="Book theme name or path to a custom theme JSON")
        p_kind.add_argument("--locale", choices=("cs", "fr", "en"), default=None, help="Default: the workspace locale")
        p_kind.add_argument("--shared", action="store_true",
                            help="Leave every trace of withheld people out, for a rendition others will see")
        p_kind.add_argument("--name-living", action="store_true",
                            help="couple and branch-tree: name living people too, for a sheet that stays in the family "
                                 "(not with --shared)")
        p_kind.add_argument("--preview", action="store_true",
                            help="couple with --variant canopy: write one .html that shows the sheet for each number of "
                                 "generations, to choose from before printing")
        p_kind.add_argument("--no-link-panel", dest="link_panel", action="store_false",
                            help="couple with --variant canopy: leave out the panel that shows how the partners are "
                                 "related")
        p_kind.add_argument("-o", "--out", required=True, help="Output .pdf (rendered with WeasyPrint) or .html")
        p_kind.add_argument("--no-sync", action="store_true", help="Read existing engine.sqlite without running sync_db first")

    # import gedcom
    p_imp = sub.add_parser("import", help="Import external tree data into a canonical workspace")
    imp_sub = p_imp.add_subparsers(dest="imp_cmd", required=True)
    p_imp_ged = imp_sub.add_parser("gedcom", help="Import a GEDCOM 5.5/5.5.1 file into this workspace")
    p_imp_ged.add_argument("gedcom_path", help="Path to a local .ged file, a folder holding one, or a ZIP of one")
    p_imp_ged.add_argument("--approve-media", action="append", default=[], metavar="PATH",
                           help="Copy in this photo, given by its path in the folder or ZIP (repeatable). "
                                "Approved photos stay off the website until reviewed")
    p_imp_ged.add_argument("--root-person", default=None, help="Root person GEDCOM ID or full name (default: auto)")
    p_imp_ged.add_argument("--confidence", choices=("mh", "fam", "prob"), default="mh")
    p_imp_ged.add_argument("--no-auto-lineages", action="store_true")
    p_imp_ged.add_argument("--merge", action="store_true",
                           help="Add to the existing people, relationships and events instead of replacing them. "
                                "Refused when an ID is already in use; keeps the root person")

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

    p_brake = sub.add_parser("brake", help="Shared archive request brake: status, book browser views, stop or unblock a site, braked curl")
    p_brake.add_argument("brake_args", nargs=argparse.REMAINDER,
                         help="status | book <site|url> <views> | stop <site|url> [reason] | unblock [site] | "
                              "curl <arguments>")

    p_access = sub.add_parser("access", help="Shared FIFO ticket queue and status for external sources")
    access_sub = p_access.add_subparsers(dest="access_cmd", required=True)
    p_acc_status = access_sub.add_parser("status", help="Show limits, stops, hourly budget, and queue per source")
    p_acc_status.add_argument("source", nargs="?", default=None, help="Source name, host, or URL (default: all)")
    p_acc_status.add_argument("--json", dest="as_json", action="store_true")
    from .adapters.common import sources as _src_mod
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

    # init (scaffold new canonical workspace)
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

    p_init = sub.add_parser("init", help="Scaffold a new canonical family repository")
    p_init.add_argument("target_dir", help="Target directory for the new workspace")
    p_init.add_argument("--id", dest="project_id", required=True, help="Short project slug (e.g. famille-dupont)")
    p_init.add_argument("--name", required=True, help="Display title of the family tree")
    p_init.add_argument("--locale", choices=("cs", "fr", "en"), default="fr")
    p_init.add_argument("--root-name", default="Probant", help="Root person full name")
    p_init.add_argument("--root-sex", choices=("M", "F", "U"), default="U")
    p_init.add_argument("--root-birth-year", type=int, default=None)
    p_init.add_argument("--overwrite", action="store_true")

    # migrate (Czech folder and file names -> English, issue #17)
    p_mig = sub.add_parser("migrate", help="Move a workspace from pracovni/, zdroje/, vyrezy/, dokumenty/ to work/, "
                                           "sources/, crops/, documents/ (run after a backup, with a clean Git tree)")
    p_mig.add_argument("--dry-run", action="store_true", help="List the steps; change nothing")
    p_mig.add_argument("--force", action="store_true", help="Run although tracked files have uncommitted changes")

    # merge (the records of person, place and address merges)
    p_merge = sub.add_parser("merge", help="List, compact and undo recorded merges and renames")
    merge_sub = p_merge.add_subparsers(dest="merge_cmd", required=True)
    p_merge_list = merge_sub.add_parser("list", help="List merges and renames as JSON, with the ID that undo takes")
    p_merge_list.add_argument("id", nargs="?", help="Only merges that kept or dropped this person, place or address")
    p_compact = merge_sub.add_parser("compact", help="Check old records against Git and report the space saved")
    p_compact.add_argument("--apply", action="store_true", help="Replace only verified records (default: dry run)")
    p_merge_undo = merge_sub.add_parser(
        "undo", help="Put back the entries one merge or rename changed; refuses if one was changed again since")
    p_merge_undo.add_argument("merge_id", help="From `merge list` or the output of the merge")
    p_merge_undo.add_argument("--reason", default="", help="Why the merge was wrong; kept in the merge's record")
    p_merge_undo.add_argument("--dry-run", action="store_true", help="Run every check without writing")
    p_merge_undo.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")

    # merge-driver (Git merge drivers for workspace data)
    p_md = sub.add_parser("merge-driver", help="Install or run the Git merge drivers for data/ JSON, JSONL and news.md")
    md_sub = p_md.add_subparsers(dest="md_cmd", required=True)
    p_md_inst = md_sub.add_parser("install", help="Add merge attributes to .gitattributes and register the drivers in "
                                  ".git/config")
    p_md_inst.add_argument("--subfolder", action="store_true",
                           help="The workspace is meant to be a subfolder of its Git repository")
    for kind in ("json", "jsonl", "news"):
        p_md_run = md_sub.add_parser(kind, help=f"Run the {kind} driver (Git calls this with %%O %%A %%B %%P)")
        p_md_run.add_argument("base")
        p_md_run.add_argument("ours")
        p_md_run.add_argument("theirs")
        p_md_run.add_argument("path", nargs="?", default="")

    p_hook = sub.add_parser("hook", help="Install or run the Git pre-commit data quality guard")
    hook_sub = p_hook.add_subparsers(dest="hook_cmd", required=True)
    p_hook_inst = hook_sub.add_parser("install", help="Install the managed Git pre-commit hook into .git/hooks/pre-commit")
    p_hook_inst.add_argument("--force", action="store_true", help="Overwrite an existing unmanaged pre-commit hook")
    p_hook_inst.add_argument("--subfolder", action="store_true",
                             help="The workspace is meant to be a subfolder of its Git repository")
    hook_sub.add_parser("uninstall", help="Remove the managed Git pre-commit hook")
    p_hook_chk = hook_sub.add_parser("check", help="Run the pre-commit check on staged changes (or --all for the working tree)")
    p_hook_chk.add_argument("--all", dest="check_all", action="store_true", help="Check the whole working tree instead of staged changes")
    p_hook_chk.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON report")

    # fr (French genealogy adapters)
    p_fr = sub.add_parser("fr", help="French archive adapters (IIIF, tables decennales, CGD indexes, Memoire des hommes, mairies, Geneanet GEDCOM diff)")
    fr_sub = p_fr.add_subparsers(dest="fr_cmd", required=True)
    research_cli.register(fr_sub)
    p_fr_td = fr_sub.add_parser("td", help="List Tables decennales & 5-year census windows for a year range")
    p_fr_td.add_argument("year_min", type=int)
    p_fr_td.add_argument("year_max", type=int, nargs="?", default=None)
    p_fr_mil = fr_sub.add_parser("military", help="Compute French military class and Memoire des hommes search URL")
    p_fr_mil.add_argument("surname")
    p_fr_mil.add_argument("birth_year", type=int)
    p_fr_mil.add_argument("--given", default="")
    p_fr_mil.add_argument("--dept", default=None)
    p_fr_cls = fr_sub.add_parser("classe", help="Conscription class and the series to search, for France (birth year + 20) or Italy (birth year)")
    p_fr_cls.add_argument("--born", type=int, default=None, help="Birth year")
    p_fr_cls.add_argument("--age", type=int, default=None, help="Age stated in a record (needs --on)")
    p_fr_cls.add_argument("--on", default=None, help="ISO date the age was stated, e.g. 1911-06-09")
    p_fr_cls.add_argument("--place", default=None, help="Place ID of the birthplace from data/places.json, e.g. pl_lyon")
    p_fr_cls.add_argument("--country", choices=("fr", "it"), default=None, help="Default: the place's country, else fr")
    p_fr_mairie = fr_sub.add_parser("mairie", help="Generate French mairie civil registry request letter")
    p_fr_mairie.add_argument("--commune", required=True)
    p_fr_mairie.add_argument("--departement", default="")
    p_fr_mairie.add_argument("--kind", choices=("birth", "marriage", "death"), default="birth")
    p_fr_mairie.add_argument("--name", dest="full_name", required=True)
    p_fr_mairie.add_argument("--date", dest="date_text", required=True)
    p_fr_mairie.add_argument("--parents", default="")
    p_fr_mairie.add_argument("--spouse", default="")
    p_fr_mairie.add_argument("--requester", default="")
    p_fr_mairie.add_argument("--email", default="")
    p_fr_mairie.add_argument("--json", dest="as_json", action="store_true")
    p_fr_iiif = fr_sub.add_parser("iiif", help="Inspect or politely download canvases from an IIIF manifest")
    p_fr_iiif.add_argument("manifest_url")
    p_fr_iiif.add_argument("--volume-id", default=None, help="Emit canonical volumes.json entry for this volume ID")
    p_fr_iiif.add_argument("--out", default=None, help="Download canvases into this directory")
    p_fr_iiif.add_argument("--start", type=int, default=1)
    p_fr_iiif.add_argument("--end", type=int, default=None)
    p_fr_iiif.add_argument("--delay", type=float, default=3.0)
    p_fr_ligeo = fr_sub.add_parser("ligeo", help="Search, inspect, and politely download views from Ligéo portals (AD69, AD73, etc.)")
    ligeo_sub = p_fr_ligeo.add_subparsers(dest="ligeo_cmd", required=True)
    p_lig_search = ligeo_sub.add_parser("search", help="Build or fetch a Ligéo search URL through the shared brake")
    p_lig_search.add_argument("portal", help="Portal key (ad69, ad73), host, or URL")
    p_lig_search.add_argument("query", help="Search query")
    p_lig_search.add_argument("--fetch", action="store_true", help="Fetch the search page through brake")
    p_lig_rec = ligeo_sub.add_parser("record", help="Fetch /record/<naan>/<ark>/content metadata through brake")
    p_lig_rec.add_argument("target", help="Ligéo ark/record URL or bare arkName")
    p_lig_rec.add_argument("--host", default=None, help="Portal key (ad69, ad73) or host (required for bare arkName)")
    p_lig_rec.add_argument("--naan", default=None, help="ARK NAAN (inferred from URL or known portal)")
    p_lig_views = ligeo_sub.add_parser("views", help="Fetch /visualizer/api views (0-based) or download images through brake")
    p_lig_views.add_argument("target", help="Ligéo ark/record/visualizer URL or bare arkName")
    p_lig_views.add_argument("--host", default=None, help="Portal key (ad69, ad73) or host (required for bare arkName)")
    p_lig_views.add_argument("--start", type=int, default=0, help="First 0-based view index (default 0)")
    p_lig_views.add_argument("--end", type=int, default=None, help="Last 0-based view index inclusive (default = start)")
    p_lig_views.add_argument("--group", type=int, default=0, help="Visualizer group index (default 0)")
    p_lig_views.add_argument("--out", default=None, help="Download view images into this directory")
    p_lig_views.add_argument("--prefix", default="vue", help="Downloaded file prefix (default vue)")
    p_lig_views.add_argument("--volume-id", default=None, help="Emit canonical volumes.json entry for this volume ID")
    p_lig_views.add_argument("--kind", default="cadastre", help="Volume kind for --volume-id (default cadastre)")
    p_fr_arko = fr_sub.add_parser("arko", help="Browser-side downloads from Arkothèque viewers (e.g. AD38 Isère)")
    arko_sub = p_fr_arko.add_subparsers(dest="arko_cmd", required=True)
    p_arko_js = arko_sub.add_parser("js", help="Print a script to run in the open viewer tab; it downloads full-size views")
    p_arko_js.add_argument("viewer_url", help="Viewer URL, e.g. the volume url from data/volumes.json")
    p_arko_js.add_argument("--views", required=True, help="1-based views, e.g. 97-124,130")
    p_arko_js.add_argument("--prefix", required=True, help="Download file name prefix (<prefix>-vue-N.jpg)")
    p_arko_js.add_argument("--delay", type=float, default=6.0, help="Seconds between views (minimum 3)")
    p_arko_js.add_argument("--ticket", default=None, help="Existing granted access ticket id")
    arko_sub.add_parser("status-js", help="Print a script that reports the in-page downloader's progress")
    p_arko_stop = arko_sub.add_parser("stop", help="Record a portal block in brake so every process stops (exit 3)")
    p_arko_stop.add_argument("viewer_url", help="Viewer URL or host name of the portal")
    p_arko_stop.add_argument("reason", nargs="?", default="block page in the browser")
    p_arko_fetch = arko_sub.add_parser("fetch", help="Download full-size views through the workspace browser into a scan "
                                                     "folder (needs the workspace-browser tool and a granted ticket)")
    p_arko_fetch.add_argument("viewer_url", help="Viewer URL, e.g. the volume url from data/volumes.json")
    p_arko_fetch.add_argument("--views", required=True, help="1-based views, at most 20, e.g. 97-116")
    p_arko_fetch.add_argument("--dest", required=True, help="Scan folder; views are written as vue-N.jpg")
    p_arko_fetch.add_argument("--ticket", required=True, help="Granted access ticket (engine access take)")
    p_arko_fetch.add_argument("--delay", type=float, default=6.0, help="Seconds between views (minimum 3)")
    p_arko_fetch.add_argument("--click-gate", action="store_true",
                              help="Click a 'click to continue' gate under a live page gate allowance; pass it only "
                                   "after recording the user's yes in this conversation")
    p_arko_fetch.add_argument("--load-check", action="store_true",
                              help="When the portal answers the image list with its JavaScript check, load that address "
                                   "once in the tab, under a live page load-check allowance; pass it only after "
                                   "recording the user's yes in this conversation")
    p_arko_col = arko_sub.add_parser("collect", help="Copy <prefix>-vue-N.jpg downloads into a scan folder as vue-N.jpg")
    p_arko_col.add_argument("downloads_json", help="Browser download list as JSON ([{fileName, path}, ...] or {downloads: [...]}); - for stdin")
    p_arko_col.add_argument("dest")
    p_arko_col.add_argument("--prefix", required=True)
    p_arko_col.add_argument("--views", required=True, help="The views of the batch, e.g. 97-116")
    p_arko_col.add_argument("--status", default=None, help="Status line from status-js; each file must match the size the server sent")
    p_arko_col.add_argument("--ticket", default=None, help="Access ticket id to release after collecting")
    p_fr_fs = fr_sub.add_parser("fsfilm", help="FamilySearch microfilm helpers (view-only: frame lookup and filing)")
    fs_sub = p_fr_fs.add_subparsers(dest="fsfilm_cmd", required=True)
    p_fs_list = fs_sub.add_parser("list-js", help="Print a script for a www.familysearch.org tab; it returns the image ids of frames")
    p_fs_list.add_argument("dgs", help="DGS film number from the catalog, e.g. 008728734")
    p_fs_list.add_argument("--frames", required=True, help="Frames, e.g. 1200-1210,1300")
    p_fs_stop = fs_sub.add_parser("stop", help="Record a FamilySearch refusal in brake so every process stops (exit 3)")
    p_fs_stop.add_argument("reason", nargs="?", default="refusal in the browser")
    p_fs_col = fs_sub.add_parser("collect", help="File manually saved frames as film<F>-frame<NNNNN>.jpg by their JPEG COM marker")
    p_fs_col.add_argument("downloads", help="Browser download list as JSON ([{fileName, path}, ...] or {downloads: [...]}), - for stdin, or a folder")
    p_fs_col.add_argument("dest")
    p_fs_col.add_argument("--film", default=None, help="Keep only this film (DGS or film number)")
    p_fs_col.add_argument("--frames", default=None, help="Frames you expect, e.g. 1200-1210; missing ones exit 1")
    p_fs_col.add_argument("--ticket", default=None, help="FamilySearch access ticket id to release after collecting")
    p_fr_mdh = fr_sub.add_parser("mdh", help="Offline search of the Memoire des hommes name databases (CSV downloaded once)")
    mdh_sub = p_fr_mdh.add_subparsers(dest="mdh_cmd", required=True)
    p_mdh_list = mdh_sub.add_parser("list", help="List the name databases and which ones are in the cache")
    p_mdh_fetch = mdh_sub.add_parser("fetch", help="Download name databases into the cache (each link once, through the brake)")
    p_mdh_fetch.add_argument("bases", nargs="*", help="Base keys from `fr mdh list` (default: all)")
    p_mdh_search = mdh_sub.add_parser("search", help="Search the cached databases by surname; prints TSV and coverage entries")
    p_mdh_search.add_argument("--surname", action="append", default=None,
                              help="Surname (repeatable; default: every surname of the main family component)")
    p_mdh_search.add_argument("--base", action="append", default=None, help="Only this base key (repeatable)")
    p_mdh_search.add_argument("--place", default="", help="Birthplace or birth department, matched as whole words")
    p_mdh_search.add_argument("--born-from", type=int, default=None)
    p_mdh_search.add_argument("--born-to", type=int, default=None)
    p_mdh_search.add_argument("--json", dest="as_json", action="store_true")
    for p_mdh in (p_mdh_list, p_mdh_fetch, p_mdh_search):
        p_mdh.add_argument("--cache", default=None, help="Cache folder (default: genealogy_documents/mdh in the user cache)")
    p_fr_ged = fr_sub.add_parser("geneanet-diff", help="Safely diff a local Geneanet GEDCOM export against engine.sqlite")
    p_fr_ged.add_argument("gedcom_path")
    p_fr_ged.add_argument("--surname", default=None)
    p_fr_ged.add_argument("--tolerance", type=int, default=2)
    p_fr_ged.add_argument("--json", dest="as_json", action="store_true")
    p_fr_geo = fr_sub.add_parser("geocode", help="Populate GPS coordinates for French places from INSEE codes (geo.api.gouv.fr)")
    p_fr_geo.add_argument("--dry-run", action="store_true")
    p_fr_cgd = fr_sub.add_parser("cgd", help="Search the Centre Genealogique du Dauphine indexes on GeneaBank (bap, mar, dec, sep)")
    p_fr_cgd.add_argument("kind", choices=("bap", "mar", "dec", "sep"), help="baptisms, marriages, deaths or burials")
    p_fr_cgd.add_argument("--from", dest="year_from", type=int, required=True, help="First year")
    p_fr_cgd.add_argument("--to", dest="year_to", type=int, required=True, help="Last year")
    p_fr_cgd.add_argument("--commune", action="append", default=None,
                          help="Commune as CGD writes it, e.g. GONCELIN or 'SAINT PIERRE*' (repeatable; omit for all)")
    p_fr_cgd.add_argument("--surname", default="", help="bap/dec/sep: surname, wildcard * allowed")
    p_fr_cgd.add_argument("--given", default="", help="bap/dec/sep: given names")
    p_fr_cgd.add_argument("--mother", default="", help="bap/dec/sep: mother's surname")
    p_fr_cgd.add_argument("--husband", default="", help="mar: husband's surname")
    p_fr_cgd.add_argument("--husband-given", default="", help="mar: husband's given names")
    p_fr_cgd.add_argument("--wife", default="", help="mar: wife's surname")
    p_fr_cgd.add_argument("--wife-given", default="", help="mar: wife's given names")
    p_fr_cgd.add_argument("--json", dest="as_json", action="store_true")

    # it (Italian genealogy adapters)
    p_it = sub.add_parser("it", help="Italian archive adapters (national archives catalog, IIIF, finding aids, rubriche, name variants)")
    it_sub = p_it.add_subparsers(dest="it_cmd", required=True)
    europe_cli.register(it_sub, "it")
    for code, label in (("cz", "Czech"), ("at", "Austrian")):
        group = sub.add_parser(code, help=label + " archive research")
        europe_cli.register(group.add_subparsers(dest=code + "_cmd", required=True), code)
    p_it_hold = it_sub.add_parser("holdings", help="List a comune's or parish's fonds and series in Portale Archivi Nazionali")
    p_it_hold.add_argument("place", help="Place or archive name, e.g. Introd")
    p_it_hold.add_argument("--match", default=None, help="Regex of series titles to describe in detail, e.g. 'leva|stato civile'")
    p_it_hold.add_argument("--depth", type=int, default=2)
    p_it_hold.add_argument("--max-nodes", type=int, default=60, help="Cap on catalog requests in one run")
    p_it_hold.add_argument("--json", dest="as_json", action="store_true")
    p_it_iiif = it_sub.add_parser("iiif", help="Inspect or politely download an Antenati IIIF manifest copied from the browser")
    p_it_iiif.add_argument("manifest_url")
    p_it_iiif.add_argument("--volume-id", default=None)
    p_it_iiif.add_argument("--archive", default="Portale Antenati", help="Archive named in the volume entry, e.g. 'Archivio di Stato di Bergamo'")
    p_it_iiif.add_argument("--out", default=None)
    p_it_iiif.add_argument("--start", type=int, default=1)
    p_it_iiif.add_argument("--end", type=int, default=None)
    p_it_iiif.add_argument("--delay", type=float, default=3.0)
    p_it_inv = it_sub.add_parser("inventory", help="Search a PDF or text finding aid (downloaded once, then cached)")
    p_it_inv.add_argument("source", help="URL or local path of the inventory")
    p_it_inv.add_argument("terms", nargs="+", help="All terms must occur within --context lines")
    p_it_inv.add_argument("--context", type=int, default=1)
    p_it_inv.add_argument("--json", dest="as_json", action="store_true")
    p_it_rub = it_sub.add_parser("rubrica", help="Pages of a scanned rubrica (Ivrea ruoli matricolari name index) for one letter, as PNG")
    p_it_rub.add_argument("source", help="Class year (Distretto di Ivrea, 1846-1926), or URL or path of a rubrica PDF")
    p_it_rub.add_argument("--letter", required=True, help="Initial of the surname, e.g. T")
    p_it_rub.add_argument("--out", default=None, help="Folder for the PNG pages (default: next to the cached PDF)")
    p_it_rub.add_argument("--zoom", type=float, default=2.0)
    p_it_rub.add_argument("--no-render", action="store_true", help="List the pages only")
    p_it_rub.add_argument("--json", dest="as_json", action="store_true")
    p_it_win = it_sub.add_parser("window", help="Birth window from a stated age, and Italian/Latin given-name search forms")
    p_it_win.add_argument("--age", type=int, default=None)
    p_it_win.add_argument("--on", default=None, help="ISO date the age was stated, e.g. 1911-06-09")
    p_it_win.add_argument("--given", default="", help="French given names, e.g. 'Michel Léonard'")

    # backfill (legacy_backfill -> complete)
    p_bf = sub.add_parser("backfill", help="Inspect or apply deterministic text backfill for legacy_backfill records")
    p_bf.add_argument("--apply", action="store_true", help="Write backfilled events & mark complete (default: dry-run)")
    p_bf.add_argument("--limit", type=int, default=None, help="Limit number of records processed")
    p_bf.add_argument("--kind", action="append", default=None, help="Filter by record kind (baptism, marriage, death, census, other)")
    p_bf.add_argument("--no-reasoner", action="store_true", help="Skip post-apply reasoner rollback check")

    p_bfa = sub.add_parser("backfill-ages", help="Fill participants' stated ages from act transcriptions where "
                                                 "only one reading fits (default: dry-run)")
    p_bfa.add_argument("--apply", action="store_true", help="Write the filled ages (default: dry-run)")
    p_bfa.add_argument("--kind", action="append", choices=("marriage", "death", "burial"), default=None,
                       help="Only events of this kind (repeatable)")

    p_bfp = sub.add_parser("backfill-page-text", help="Turn register pages stored as index records into page_text "
                                                      "(default: dry-run)")
    p_bfp.add_argument("--summary-prefix", required=True,
                       help="How the summary of every such page begins in this workspace; other index records stay")
    p_bfp.add_argument("--review", default=None, metavar="REGEX",
                       help="List pages whose id, title or summary matches this for a check by hand; don't convert them")
    p_bfp.add_argument("--apply", action="store_true", help="Write the new kind (default: dry-run)")

    # skills (list / sync portable engine skills into workspace)
    p_sk = sub.add_parser("skills", help="List or sync portable genealogy-engine skills into a workspace")
    sk_sub = p_sk.add_subparsers(dest="sk_cmd", required=True)
    p_sk_list = sk_sub.add_parser("list", help="List available portable engine skills")
    p_sk_list.add_argument("--adapters", nargs="*", default=None, help="Filter by adapters (e.g. cz fr global)")
    p_sk_sync = sk_sub.add_parser("sync", help="Sync matching engine skills into .agents/skills/ and .claude/skills/")
    p_sk_sync.add_argument("--adapters", nargs="*", default=None, help="Override adapters from project.json")
    p_sk_sync.add_argument("--dry-run", action="store_true", help="Report changes without writing files")
    p_sk_sync.add_argument("--prune", action="store_true", help="Remove previously managed skills no longer in adapters")
    p_sk_sync.add_argument("--no-claude-pointers", action="store_true", help="Do not write .claude/skills/ pointer stubs")
    p_sk_check = sk_sub.add_parser("check", help="Lint AGENTS.md and .agents/.claude skills for frontmatter, parity, broken links, and byte budgets")
    p_sk_check.add_argument("--max-root-bytes", type=int, default=None, help="Fail if AGENTS.md exceeds this byte size")
    p_sk_check.add_argument("--max-skill-bytes", type=int, default=None, help="Fail if any SKILL.md exceeds this byte size")
    p_sk_check.add_argument("--max-total-bytes", type=int, default=None, help="Fail if total agent-facing text exceeds this byte size")
    p_sk_check.add_argument("--no-claude-parity", action="store_true", help="Skip .claude/skills/ parity check")
    p_sk_check.add_argument("--no-paths", action="store_true", help="Skip local file path existence checks")
    p_sk_check.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON lint report")

    connections_cli.register(sub)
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

    # nearby-parishes
    p_near = sub.add_parser(
        "nearby-parishes",
        help="Rank neighboring parishes in expanding rings (0–3) weighted by movement profile, domain, kin, and log coverage",
    )
    p_near.add_argument("--person", dest="person_id", default=None, help="Person ID (auto-derives anchor place, year range, occupations, and kin footprint)")
    p_near.add_argument("--place", default=None, help="Anchor place ID or name")
    p_near.add_argument("--kind", default=None, help="Event kind: B|M|D (or birth|marriage|death)")
    p_near.add_argument("--year", type=int, default=None, help="Single target year")
    p_near.add_argument("--years", default=None, help="Target year range Y1-Y2 (e.g. 1798-1825)")
    p_near.add_argument("--radius-km", type=float, default=None, help="Override max search radius in km")
    p_near.add_argument("--profile", choices=("auto", "settled", "marriage_bride", "mobile", "default"), default="auto",
                        help="Historical movement profile (default: auto-inferred from occupation and kind)")
    p_near.add_argument("--denomination", default="all", help="Filter denomination (catholic|evangelical|jewish|all)")
    p_near.add_argument("--include-searched", action="store_true", help="Include books already exhausted for this person in data/log/")
    p_near.add_argument("--with-matriky-index", action="store_true", help="Enrich CZ parishes with community PERO OCR index (pe-pan/matriky-index)")
    p_near.add_argument("--with-gov", action="store_true", help="Discover unvisited neighboring parishes via CompGen GOV gazetteer")
    p_near.add_argument("--no-sync", action="store_true", help="Query existing SQLite database without syncing")
    p_near.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON output")

    # spatial (bootstrap & geocode)
    p_sp = sub.add_parser("spatial", help="Spatial parish/jurisdiction bootstrapping and country-adapter geocoding")
    sp_sub = p_sp.add_subparsers(dest="sp_cmd", required=True)
    p_sp_boot = sp_sub.add_parser("bootstrap", help="Propose or apply missing parish/estate jurisdictions in data/places.json")
    p_sp_boot.add_argument("--from-parishes", action="store_true", help="Extract parish affiliations and splits from data/parishes.json")
    p_sp_boot.add_argument("--from-records", action="store_true", help="Extract historical domains (panství/Herrschaft) from transcribed records")
    p_sp_boot.add_argument("--apply", action="store_true", help="Write proposed jurisdictions to data/places.json and sync SQLite")
    p_sp_boot.add_argument("--no-sync", action="store_true", help="Skip pre-sync before inspecting SQLite")
    p_sp_boot.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON output")

    p_sp_geo = sp_sub.add_parser("geocode", help="Populate missing lat/lon and admin codes in data/places.json (offline place index first, Nominatim fallback)")
    p_sp_geo.add_argument("--country", default=None, help="Limit to one ISO-2 country code (e.g. CZ, FR, AT)")
    p_sp_geo.add_argument("--dry-run", action="store_true", help="Preview matches, ambiguous candidates, and unmatched places without writing data/places.json")
    p_sp_geo.add_argument("--offline-only", action="store_true", help="Use only built offline country place indexes; make no network requests")
    p_sp_geo.add_argument("--index-dir", default=None, help="Override the offline place-index cache directory")
    p_sp_geo.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON output instead of a table")

    p_sp_idx = sp_sub.add_parser("index", help="Manage offline country place indexes (e.g. Czech ČÚZK RÚIAN)")
    sp_idx_sub = p_sp_idx.add_subparsers(dest="sp_idx_cmd", required=True)
    p_sp_idx_st = sp_idx_sub.add_parser("status", help="Show local offline place index status, date, source, licence, and size")
    p_sp_idx_st.add_argument("--country", default=None, help="Limit to one ISO-2 country code (e.g. CZ)")
    p_sp_idx_st.add_argument("--index-dir", default=None, help="Override the offline place-index cache directory")
    p_sp_idx_st.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON output")

    p_sp_idx_upd = sp_idx_sub.add_parser("update", help="Download or rebuild a country's offline place index")
    p_sp_idx_upd.add_argument("--country", required=True, help="ISO-2 country code to build or refresh (e.g. CZ)")
    p_sp_idx_upd.add_argument("--source", default=None, help="Optional local archive/file path or URL instead of discovering the latest official release")
    p_sp_idx_upd.add_argument("--index-dir", default=None, help="Override the offline place-index cache directory")
    p_sp_idx_upd.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON output")

    p_sp_idx_clr = sp_idx_sub.add_parser("clear", help="Remove a cached offline place index file")
    p_sp_idx_clr.add_argument("--country", required=True, help="ISO-2 country code to remove (e.g. CZ)")
    p_sp_idx_clr.add_argument("--index-dir", default=None, help="Override the offline place-index cache directory")
    p_sp_idx_clr.add_argument("--json", dest="as_json", action="store_true", help="Emit structured JSON output")

    return parser


def _serve_proof(folder: str) -> None:
    """Open the private proof page and keep it running until Ctrl-C."""
    import time
    import webbrowser
    from .core.publication_server import start_proof_server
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
    from .core.publication_approval import answer, approve, shared_files
    from .core.publication_package import package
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


def _main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    db_path = args.db or default_db_path(root)

    if args.cmd == "desk":
        from .core.desk import command
        try:
            command(root, db_path, args.action, _json_arg(args.payload) if args.payload else {}, args.port)
            return 0
        except (ValueError, OSError, sqlite3.Error, TimeoutError) as exc:
            print(str(exc), file=sys.stderr)
            return 2

    if args.cmd == 'connections':
        if not args.no_sync:
            try:
                sync_db(root, db_path=db_path)
            except (sqlite3.Error, ValueError, OSError, KeyError):
                print("Workspace sync failed. Run engine sync to diagnose the workspace.", file=sys.stderr)
                return 2
        try:
            con = connect_db(db_path, read_only=True)
            try:
                result = connections_cli.run(con, args)
            finally:
                con.close()
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else connections_cli.render(result))
            return 0
        except (sqlite3.Error, ValueError, OSError) as exc:
            from .core.connections import INVALID, UNAVAILABLE
            print(INVALID if str(exc) == INVALID else UNAVAILABLE, file=sys.stderr)
            return 2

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

    if args.cmd == "book":
        from .core.book_metadata import migrate_book
        try:
            result = migrate_book(root, _json_arg(args.plan), args.dry_run)
            if not args.dry_run:
                result["sync"] = sync_db(root, db_path=db_path)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2

    if args.cmd == "sync":
        res = sync_db(root, db_path=db_path, force=args.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        _print_git_launch_findings(root)
        return 0

    if args.cmd == "check":
        if args.staged:
            from .core.hooks import check_staged, format_hook_result
            try:
                res = check_staged(root, db_path=db_path)
            except RuntimeError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                out_stream = sys.stdout if res["ok"] else sys.stderr
                print(format_hook_result(res), file=out_stream)
            return 0 if res["ok"] else 1
        from .core.event_copies import copy_message, event_copies, fix_event_copies
        fixed = fix_event_copies(root) if args.fix_event_copies else None
        # The kept copy's file is unchanged, so only a full sync reloads it after its twin is deleted.
        sync_db(root, db_path=db_path, force=bool(fixed and fixed["removed"]))
        con = connect_db(db_path, read_only=False)
        try:
            res = run_reasoner(con, write_results=True, only_main_component=args.main_only)
            audit_res = audit_mod.run_audit(con, root, main_only=args.main_only) if args.audit else None
        finally:
            con.close()
        for eid, rels in event_copies(root).items():
            res["hard"].insert(0, {"severity": "hard", "rule_id": "duplicate_event_copy", "entity_ids": [eid],
                                   "message": copy_message(eid, rels), "explanation_chain": []})
            res["hard_count"] += 1
        bad_sources = (source_findings(root) + outside_date_findings(CanonicalStore(root))
                       + precision_findings(CanonicalStore(root))
                       + [{"severity": "soft", "rule_id": "git_python_missing", "entity_ids": [], "message": message,
                           "explanation_chain": []} for message in git_launch_findings(root)])
        res["soft"][:0] = bad_sources
        res["soft_count"] += len(bad_sources)
        if fixed is not None:
            res["fixed_event_copies"] = fixed
        if audit_res is not None:
            res["audit"] = audit_res
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"Reasoner: hard={res['hard_count']}, soft={res['soft_count']} "
                f"(suppressed={res['suppressed_soft_count']}), info={res['info_count']}"
            )
            if res["missing_place_ids"]:
                count = len(res["missing_place_ids"])
                registers = sum(f["rule_id"] == "register_missing_place" for f in res["info"])
                hint = f" {registers} cite{'s' if registers == 1 else ''} a parish or civil register." if registers else ""
                print(f"  {count} event{'s' if count != 1 else ''} without a place "
                      f"(marriage, baptism or burial).{hint} Use check --json for IDs.")
            for r in (fixed or {}).get("removed", []):
                print(f"  Removed stale copy of {r['id']} from {r['file']} (kept {r['kept']}"
                      + (f"; it differed in {', '.join(r['changed'])})" if r["changed"] else ")"))
            for f in res["hard"][:20]:
                print(f"  [HARD:{f['rule_id']}] {f['message']}")
                for step in f.get("explanation_chain") or []:
                    print(f"      -> {step}")
            for f in res["soft"][:20]:
                print(f"  [SOFT:{f['rule_id']}] {f['message']}")
            if audit_res is not None:
                print(audit_mod.format_audit(audit_res))
        has_audit_err = bool(audit_res and audit_res["summary"]["error"] > 0)
        return 1 if (res["hard_count"] > 0 or has_audit_err) else 0

    if args.cmd == "audit":
        try:
            if not args.no_sync:
                sync_db(root, db_path=db_path)
            con = connect_db(db_path, read_only=True)
            try:
                res = audit_mod.run_audit(con, root, sections=args.section, main_only=args.main_only,
                                          accepted=args.accepted)
            finally:
                con.close()
        except (sqlite3.Error, ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(audit_mod.format_audit(res))
        if args.strict:
            return 1 if (res["summary"]["error"] > 0 or res["summary"]["warning"] > 0) else 0
        return 1 if res["summary"]["error"] > 0 else 0

    if args.cmd == "consistency":
        try:
            if args.cons_cmd == "export":
                sync_db(root, db_path=db_path)
                con = connect_db(db_path, read_only=True)
                try:
                    lines = export_records(con, args.persons)
                finally:
                    con.close()
                with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
                    fh.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
                res = {"out": args.out, "records": len(lines)}
            else:
                with open(args.input, encoding="utf-8") as fh:
                    lines = [json.loads(line) for line in fh if line.strip()]
                res = import_recorded(root, lines, dry_run=args.dry_run, db_path=db_path)
        except (sqlite3.Error, ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "web-check":
        if args.legacy_url:
            res = web_check_mod.compare_sites(
                args.base_url,
                args.legacy_url,
                seeds=args.seed,
                max_pages=args.max_pages,
                concurrency=args.concurrency,
                insecure=args.insecure,
            )
            has_broken = (res["missing_on_new_count"] + res["new_broken_count"]) > 0
        else:
            res = web_check_mod.crawl_site(
                args.base_url,
                seeds=args.seed,
                max_pages=args.max_pages,
                concurrency=args.concurrency,
                insecure=args.insecure,
            )
            has_broken = res["broken_count"] > 0
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(web_check_mod.format_web_check(res))
        return 1 if has_broken else 0

    if args.cmd == "search":
        sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=True)
        try:
            hits = fts_search(con, args.query, entity_type=args.entity_type, limit=args.limit)
        finally:
            con.close()
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record" and args.rec_cmd == "media":
        from .adapters.common.crop import save_record_media
        try:
            if args.src is None:
                if args.contrast or (not args.remove and (args.dry_run or args.reason)):
                    raise ValueError("Use --contrast with a source and --reason or --dry-run with --remove")
                res = record_media(root, args.id, args.remove, args.dry_run, args.reason, db_path)
            elif args.remove or args.reason or args.dry_run:
                raise ValueError("For removal give only the record ID and --remove")
            else:
                res = save_record_media(root, args.src, args.id, crop=args.crop, contrast=args.contrast)
                warnings = marks.scan_warnings(root, args.id)
                if warnings:
                    res = dict(res, warnings=warnings)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "mark":
        try:
            if args.mark_cmd == "list":
                res = marks.list_marks(root, args.kind, args.id)
            elif args.mark_cmd == "preview":
                res = marks.preview_marks(root, args.kind, args.id, args.out)
            elif args.mark_cmd == "remove":
                res = marks.remove_mark(root, args.kind, args.id, args.mark_id, args.reason, args.dry_run, db_path)
            else:
                fields = {k: getattr(args, k) for k in marks.ANY_FIELD if getattr(args, k) is not None}
                if "box" in fields:
                    fields["box"] = marks.parse_box(fields["box"])
                if args.mark_cmd == "edit":
                    fields.update({k: None for k in ("person_id", "note") if fields.get(k) == "none"})
                    res = marks.edit_mark(root, args.kind, args.id, args.mark_id, fields, args.after, args.dry_run, db_path)
                else:
                    if args.entry is not None and fields:
                        raise ValueError("Give one mark, or --file with a list of marks")
                    entries = _json_arg(args.entry) if args.entry is not None else [fields]
                    entries = entries.get("marks") if isinstance(entries, dict) else entries
                    res = marks.add_marks(root, args.kind, args.id, entries, args.after, args.dry_run, db_path)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record" and args.rec_cmd == "coverage":
        from .core.extraction_coverage import format_findings, record_coverage
        try:
            rid, findings = record_coverage(root, args.target, db_path=db_path)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps([f.as_dict() for f in findings], ensure_ascii=False, indent=2))
        else:
            print(format_findings(rid, findings))
        return 1 if findings else 0

    if args.cmd == "record" and args.rec_cmd == "verify":
        from .core.edits import set_verified
        try:
            res = set_verified(root, args.id, clear=args.clear, db_path=db_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record" and args.rec_cmd == "reading":
        from .core.edits import set_reading_status
        try:
            res = set_reading_status(
                root,
                args.id,
                confidence=args.confidence,
                review=args.review,
                note=args.note,
                read_by=args.read_by,
                clear=args.clear,
                db_path=db_path,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        for warning in res.get("warnings") or []:
            print("warning: " + warning, file=sys.stderr)
        return 0

    if args.cmd == "record" and args.rec_cmd == "cause":
        from .core.edits import set_cause_of_death
        try:
            res = set_cause_of_death(
                root,
                args.id,
                status=args.status,
                original=args.original,
                translation=args.translation,
                confidence=args.confidence,
                note=args.note,
                clear=args.clear,
                db_path=db_path,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "case":
        from .core import cases as cases_mod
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

    if args.cmd == "extraction" and args.extr_cmd == "eval":
        from .core.coverage_eval import format_eval, run_eval, verified_records
        if args.list_only:
            rows = verified_records(root)
            if args.as_json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                for r in rows:
                    print(f"{r['id']}  {r['kind']}  verified {r['verified']}")
            return 0
        try:
            res = run_eval(root, db_path=db_path)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else format_eval(res))
        return 0

    if args.cmd == "record" and args.rec_cmd in ("show", "update"):
        try:
            if args.rec_cmd == "show":
                res = record_media(root, args.id) if args.media else show_record(root, args.id)
            else:
                res = update_record(root, args.id, _json_arg(args.patch), dry_run=args.dry_run, db_path=db_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record" and args.rec_cmd == "remove":
        try:
            res = remove_record(root, args.id, cascade=args.cascade, keep_media=args.keep_media,
                                reason=args.reason, dry_run=args.dry_run, db_path=db_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record" and args.rec_cmd == "apply":
        bundle = read_json(args.bundle)
        try:
            res = apply_record_bundle(
                root, bundle, db_path=db_path, allow_homonym=args.allow_homonym,
                relocate_events=args.relocate_events,
            )
        except ValidationError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        for warning in res.get("warnings") or []:
            print("warning: " + warning, file=sys.stderr)
        return 0

    if args.cmd == "log" and args.log_cmd in ("show", "fix", "cancel"):
        from .core.writer import change_search_log, show_search_log
        try:
            if args.log_cmd == "show":
                result = show_search_log(root, args.log_id)
            else:
                patch = None
                if args.log_cmd == "fix":
                    patch = _json_arg(args.patch)
                    if not isinstance(patch, dict):
                        raise ValueError("log fix needs a JSON object")
                result = change_search_log(root, args.log_id, patch, reason=args.reason,
                                           dry_run=args.dry_run, db_path=db_path)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "log" and args.log_cmd == "add":
        from .core.batch import log_entry_with_persons
        entry = log_entry_with_persons(read_json(args.entry), args.person, args.outcome, args.same_attempt)
        try:
            res = append_search_log(root, entry, db_path=db_path)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "batch":
        from .core.batch import ManifestError, run_manifest
        try:
            res = run_manifest(root, read_json(args.manifest), db_path=db_path, dry_run=args.dry_run,
                               allow_soft=args.allow_soft)
        except (ManifestError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res["ok"]:
            print(res["message"], file=sys.stderr)
        return 0 if res["ok"] else 2

    if args.cmd == "research":
        try:
            if args.research_cmd == "status":
                res = research_status(root, args.today)
            elif args.research_cmd == "stale":
                from .core.research import stale_items
                res = stale_items(root, broad=args.all)
            elif args.research_cmd == "add":
                res = add_item(root, read_json(args.entry), db_path=db_path)
            elif args.research_cmd in ("item", "source"):
                if args.action in ("list", "show"):
                    res = inspect_research(root, args.research_cmd, getattr(args, "id", None))
                elif args.action in ("archive", "reopen"):
                    from .core.research import change_item_status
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

    if args.cmd == "relationship":
        try:
            if args.relationship_cmd == "show":
                res = show_relationship(root, args.id)
            elif args.relationship_cmd in ("add", "update", "add-evidence", "remove-evidence"):
                entry = ({"record_id": args.record_id} if args.relationship_cmd == "remove-evidence"
                         else _json_arg(args.entry))
                res = edit_relationship(root, args.relationship_cmd, getattr(args, "id", None), entry,
                                        getattr(args, "reason", None), args.dry_run, db_path, args.allow_soft)
            elif args.relationship_cmd == "retarget":
                if (args.confidence or args.note) and not args.evidence:
                    raise ValueError("--confidence and --note describe --evidence; give --evidence too")
                if args.evidence and not args.confidence:
                    raise ValueError("--evidence needs --confidence (doc, prob, fam or mh)")
                evidence = ({"record_id": args.evidence, "confidence": args.confidence, "note": args.note or ""}
                            if args.evidence else None)
                res = retarget_relationship(root, args.id, from_person=args.from_person, to_person=args.to_person,
                                            reason=args.reason, evidence=evidence, db_path=db_path,
                                            allow_soft=args.allow_soft, dry_run=args.dry_run)
            else:
                res = remove_relationship(root, args.id, args.reason, db_path=db_path, allow_soft=args.allow_soft,
                                          dry_run=args.dry_run)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "surname":
        from .core import surnames
        try:
            if args.surname_cmd == "lookup" and args.source == "it":
                from .adapters.it.surnames import lookup
                if args.book:
                    raise ValueError("--book applies only to Kotík")
                res = lookup(args.name, args.directory)
            elif args.surname_cmd in ("index-kotik", "lookup"):
                if args.surname_cmd == "lookup" and args.directory:
                    raise ValueError("--directory requires --source it")
                from pathlib import Path
                from .adapters.cz import kotik
                book = Path(args.book) if args.book else kotik.default_book()
                if args.surname_cmd == "lookup":
                    res = kotik.lookup(book, args.name)
                else:
                    res = kotik.build(book, *kotik.read_book(Path(args.directory)))
            elif args.surname_cmd == "show":
                res = surnames.show(root, args.line)
            elif args.surname_cmd == "names":
                res = surnames.set_names(root, args.line, args.names, clear=args.clear, dry_run=args.dry_run,
                                         db_path=db_path)
            elif args.surname_cmd == "origin":
                res = surnames.set_origin(root, args.line, args.text, args.source, clear=args.clear,
                                          meaning=args.meaning, category=args.category, status=args.status,
                                          dry_run=args.dry_run, db_path=db_path)
            elif args.surname_cmd == "import" and args.provider == "kotik":
                res = surnames.import_book(root, args.line, args.book, dry_run=args.dry_run, db_path=db_path)
            elif args.surname_cmd == "clear-book":
                res = surnames.clear_book(root, args.line, dry_run=args.dry_run, db_path=db_path)
            elif args.surname_cmd == "clear-stats":
                res = surnames.clear_stats(root, args.line, dry_run=args.dry_run, db_path=db_path)
            elif args.surname_cmd == "remove":
                res = surnames.remove_entry(root, args.line, dry_run=args.dry_run, db_path=db_path)
            else:
                if args.provider == "fr-insee":
                    from .adapters.fr.insee_noms import provider
                    compute = provider(args.dep, args.nat)
                else:
                    from .adapters.cz.mvcr_names import provider
                    compute = provider(args.obec, args.dnar)
                res = surnames.import_stats(root, compute, args.line, dry_run=args.dry_run, db_path=db_path)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "open-data":
        from .adapters.common.open_data_validator import BulkImportBlockedError
        from .core.open_data import open_data_search, open_data_status
        try:
            if args.od_cmd == "status":
                res = open_data_status(args.country, data_dir=args.data_dir)
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            res = open_data_search(
                root,
                country=args.country,
                data_dir=args.data_dir,
                surnames=args.surname or None,
                datasets=args.dataset or None,
                include_sirene=bool(args.include_sirene),
                include_elus=bool(args.include_elus),
                max_national_count=args.max_national,
                max_radius_km=args.max_radius_km,
                common_radius_km=args.common_radius_km,
                core_lineages=bool(args.core_lineages),
                bulk_threshold=args.bulk_threshold,
                confirm_bulk=bool(args.confirm_bulk),
                out_dir=args.out_dir,
                cog_index_path=args.cog_index,
            )
        except (BulkImportBlockedError, ValueError, FileNotFoundError, RuntimeError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"open-data ({res['country']}): datasets={','.join(res['datasets_searched']) or 'none'} "
                f"raw={res['raw_entries_count']} clusters={res['clusters_count']} "
                f"matched_existing={res['matched_existing_count']} maybe_existing={res['maybe_existing_count']} "
                f"new={res['new_candidates_count']} rejected={res['rejected_count']} "
                f"warnings={res['warnings_count']} shared_orgs={len(res['shared_organization_hints'])}"
            )
            if res.get("emitted_files"):
                print(json.dumps(res["emitted_files"], ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "organization":
        from .core.organizations import (
            add_organization,
            edit_organization,
            list_organizations,
            merge_organizations,
            remove_organization,
            show_organization,
        )
        try:
            if args.org_cmd == "list":
                res = list_organizations(root, kind=args.kind, place_id=args.place)
            elif args.org_cmd == "show":
                res = show_organization(root, args.id)
            elif args.org_cmd == "add":
                res = add_organization(root, args.id, _json_arg(args.entry), dry_run=args.dry_run, db_path=db_path)
            elif args.org_cmd == "edit":
                res = edit_organization(root, args.id, _json_arg(args.entry), unset=args.unset,
                                        dry_run=args.dry_run, db_path=db_path)
            elif args.org_cmd == "merge":
                res = merge_organizations(root, args.keep_id, args.drop_id, reason=args.reason,
                                          dry_run=args.dry_run, db_path=db_path)
            elif args.org_cmd == "remove":
                res = remove_organization(root, args.id, force=args.force, reason=args.reason,
                                          dry_run=args.dry_run, db_path=db_path)
            elif args.org_cmd == "link-open-data":
                from .core.org_link import link_open_data_organizations
                res = link_open_data_organizations(
                    root, args.refs, siren_map_path=args.siren_map,
                    apply=args.apply, allow_soft=args.allow_soft, db_path=db_path,
                )
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "registry" and args.registry_cmd in ("remove", "merge"):
        from .core.place_merge import merge_address, merge_place
        try:
            if args.registry_cmd == "merge":
                merge = merge_address if args.kind == "addresses" else merge_place
                res = merge(root, args.keep_id, args.drop_id, args.reason, args.dry_run, db_path=db_path,
                            allow_soft=args.allow_soft)
            else:
                res = remove_registry(root, args.kind, args.id, reason=args.reason, dry_run=args.dry_run,
                                      db_path=db_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "registry" or (args.cmd == "record" and args.rec_cmd == "boxes"):
        try:
            if args.cmd == "registry":
                if args.registry_cmd == "upsert":
                    res = upsert_registry(root, args.kind, args.id, _json_arg(args.entry), db_path=db_path,
                                          unset=args.unset, dry_run=args.dry_run)
                else:
                    res = inspect_registry(root, args.kind, getattr(args, "id", None))
            elif args.clear:
                if args.entry is not None:
                    raise ValueError("Give boxes or --clear")
                res = clear_boxes(root, args.id, args.reason, args.dry_run, db_path)
            else:
                if not args.entry or args.reason or args.dry_run:
                    raise ValueError("Give boxes or use --clear with optional --reason and --dry-run")
                data = _json_arg(args.entry)
                if not isinstance(data, dict):
                    raise ValueError("Expected an object with boxes")
                res = set_boxes(root, args.id, data.get("boxes"), data.get("note", ""), db_path=db_path)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "exception":
        try:
            if args.exception_cmd in ("list", "show"):
                res = inspect_exception(root, getattr(args, "id", None))
            elif args.exception_cmd == "update":
                res = edit_exception(root, args.id, _json_arg(args.patch), dry_run=args.dry_run, db_path=db_path)
            else:
                res = edit_exception(root, args.id, remove=True, reason=args.reason, dry_run=args.dry_run,
                                     allow_soft=args.allow_soft, db_path=db_path)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "event" or (args.cmd == "person" and args.person_cmd == "remove"):
        action = args.event_cmd if args.cmd == "event" else args.person_cmd
        try:
            if action == "show":
                res = reports.show_event(root, args.id)
            elif action == "update":
                res = update_event(root, args.id, _json_arg(args.entry), dry_run=args.dry_run,
                                   db_path=db_path, allow_soft=args.allow_soft)
            elif action == "merge":
                res = merge_events(root, args.keep_event_id, args.drop_event_id, args.reason, dry_run=args.dry_run,
                                   db_path=db_path, allow_soft=args.allow_soft)
            else:
                res = edit_graph_entry(root, args.cmd, args.id, action, args.reason, dry_run=args.dry_run,
                                       db_path=db_path, allow_soft=args.allow_soft)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "person":
        if args.person_cmd == "show":
            try:
                if not args.no_sync:
                    sync_db(root, db_path=db_path)
                con = connect_db(db_path, read_only=True)
                try:
                    result = reports.person_summary(con, args.query)
                finally:
                    con.close()
                locale = CanonicalStore(root).load_project().get("locale") or "cs"
                print(
                    json.dumps(result, ensure_ascii=False, indent=2)
                    if args.as_json
                    else reports.format_report(result, locale=locale)
                )
                return 0
            except (sqlite3.Error, ValueError, OSError) as exc:
                print(str(exc), file=sys.stderr)
                return 2
        try:
            if args.person_cmd == "fs-id":
                if args.batch is not None:
                    if args.items:
                        raise ValueError("Pass either --batch or positional arguments, not both")
                    if args.batch != "-" and not os.path.isfile(args.batch):
                        raise ValueError(f"--batch file not found: {args.batch}")
                    raw_batch = json.load(sys.stdin) if args.batch == "-" else read_json(args.batch)
                    if isinstance(raw_batch, dict):
                        pairs = list(raw_batch.items())
                    elif isinstance(raw_batch, list):
                        pairs = []
                        for item in raw_batch:
                            if isinstance(item, dict) and "id" in item and "fs_id" in item:
                                pairs.append((item["id"], item["fs_id"]))
                            elif isinstance(item, (list, tuple)) and len(item) == 2:
                                pairs.append((item[0], item[1]))
                            else:
                                raise ValueError("Each --batch list item must be {id, fs_id} or [id, fs_id]")
                    else:
                        raise ValueError("--batch JSON must be an object {person_id: fs_id} or a list of pairs")
                    res = set_fs_ids(root, pairs, db_path=db_path)
                elif any("=" in tok for tok in args.items):
                    if not all("=" in tok for tok in args.items):
                        raise ValueError("Cannot mix <id>=<fs_id> pairs with bare positional arguments")
                    pairs = []
                    for tok in args.items:
                        pid, _, fid = tok.partition("=")
                        if not pid:
                            raise ValueError(f"Missing person_id in '{tok}'")
                        pairs.append((pid, fid or None))
                    res = set_fs_ids(root, pairs, db_path=db_path)
                elif len(args.items) in (1, 2):
                    res = set_fs_id(root, args.items[0], args.items[1] if len(args.items) == 2 else None, db_path=db_path)
                else:
                    raise ValueError("Expected `<id> [fs_id]`, one or more `<id>=<fs_id>` pairs, or `--batch <file.json>`")
            elif args.person_cmd == "link-record":
                res = link_person_record(root, args.id, args.record_id, db_path=db_path)
            elif args.person_cmd == "unlink-record":
                res = unlink_person_record(root, args.id, args.record_id, db_path=db_path)
            elif args.person_cmd == "name-variant":
                edit = remove_name_variant if args.remove else add_name_variant
                res = edit(root, args.id, args.name, record_id=args.record_id, db_path=db_path)
            elif args.person_cmd == "set-name":
                res = set_person_name(
                    root,
                    args.id,
                    given_name=args.given_name,
                    surname=args.surname,
                    full_name=args.full_name,
                    maiden_surname=args.maiden_surname,
                    keep_variant=args.keep_variant,
                    slug=args.slug,
                    refresh_slug=args.refresh_slug,
                    db_path=db_path,
                )
            elif args.person_cmd == "note":
                if args.clear == (args.text is not None):
                    raise ValueError("Give the note text, or --clear to remove the notes")
                res = set_person_note(root, args.id, None if args.clear else args.text, append=args.append,
                                      db_path=db_path)
            elif args.person_cmd == "side-note":
                res = edit_side_note(root, args.id, args.old, args.new, args.reason, card=args.card,
                                     dry_run=args.dry_run, db_path=db_path)
            elif args.person_cmd == "sex":
                res = set_person_sex(root, args.id, args.sex, db_path=db_path)
            elif args.person_cmd == "living":
                res = set_person_living(root, args.id, {"true": True, "false": False, "auto": None}[args.living],
                                        db_path=db_path)
            elif args.person_cmd == "privacy":
                res = set_person_privacy(root, args.id, args.privacy, args.reason, args.dry_run, db_path=db_path)
            elif args.person_cmd == "unnamed-parent":
                res = set_unnamed_parent(root, args.id, args.role, record_id=args.record, note=args.note,
                                         public=args.public, clear=args.clear, db_path=db_path)
            elif args.person_cmd == "merge":
                res = merge_person(root, args.keep_id, args.drop_id, args.reason, args.dry_run, db_path=db_path,
                                   allow_soft=args.allow_soft)
            elif args.person_cmd == "rename-id":
                res = rename_person(root, args.old_id, args.new_id, args.reason, args.dry_run, db_path=db_path)
            elif args.person_cmd == "add-evidence":
                res = add_event_evidence(root, args.id, args.event_id, _json_arg(args.entry), db_path=db_path,
                                         allow_soft=args.allow_soft)
            elif args.person_cmd == "add-participant":
                res = add_event_participant(root, args.event_id, _json_arg(args.entry), db_path=db_path,
                                            allow_soft=args.allow_soft)
            elif args.person_cmd == "accept-conflict":
                res = accept_conflict(root, args.id, args.kind, args.reason, args.remove, db_path=db_path)
            elif args.person_cmd == "set-recorded":
                res = set_participant_recorded(root, args.event_id, args.id, _json_arg(args.recorded), db_path=db_path)
            elif args.person_cmd == "set-occupation":
                if args.clear == (args.occupation is not None):
                    raise ValueError("Give either an occupation or --clear")
                res = set_participant_occupation(root, args.event_id, args.id, args.occupation, role=args.role,
                                                 dry_run=args.dry_run, db_path=db_path)
            elif args.person_cmd == "set-age":
                if args.clear and args.age_text is not None:
                    raise ValueError("Give an age_text or --clear, not both")
                if not args.clear and args.age_text is None:
                    raise ValueError("Give an age_text, or --clear to remove the stated age")
                res = set_participant_age(root, args.event_id, args.id, None if args.clear else args.age_text,
                                          role=args.role, db_path=db_path, allow_soft=args.allow_soft)
            elif args.person_cmd == "set-role":
                res = set_participant_role(root, args.event_id, args.id, args.role, from_role=args.from_role,
                                           reason=args.reason, db_path=db_path, allow_soft=args.allow_soft)
            elif args.person_cmd == "remove-participant":
                res = remove_event_participant(root, args.event_id, args.id, args.reason, role=args.role,
                                               db_path=db_path, allow_soft=args.allow_soft)
            elif args.person_cmd == "merge-events":
                res = merge_events(root, args.keep_event_id, args.drop_event_id, args.reason, dry_run=args.dry_run,
                                   db_path=db_path, allow_soft=args.allow_soft)
            elif args.person_cmd == "remove-evidence":
                res = remove_event_evidence(root, args.id, args.event_id, args.record_id, db_path=db_path,
                                            allow_soft=args.allow_soft)
            else:
                res = correct_person_event(root, args.id, args.event_id, _json_arg(args.entry), db_path=db_path,
                                           allow_soft=args.allow_soft)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if isinstance(res, dict):
            for warning in res.get("warnings") or []:
                print("warning: " + warning, file=sys.stderr)
        return 0

    if args.cmd == "ontology" and args.ont_cmd == "describe":
        store = CanonicalStore(root)
        proj = store.load_project()
        ont = load_ontology(proj.get("adapters") or ("cz", "fr"))
        print(json.dumps(ont.describe_event(args.event_kind), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "date":
        print(json.dumps(parse_date(args.text), ensure_ascii=False, indent=2))
        message = date_text_error(args.text)
        if message:
            print(message, file=sys.stderr)
        return 0

    if args.cmd == "upstream" and args.up_cmd == "check":
        since = args.since or read_baseline_tag(root)
        res = check_upstream(since_tag=since)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "export" and args.exp_cmd == "engine-package":
        from .extract import extract_engine_repo
        res = extract_engine_repo(root, args.target_dir, overwrite=args.overwrite)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "import" and args.imp_cmd == "gedcom":
        from .core.import_gedcom import import_gedcom_to_workspace
        try:
            res = import_gedcom_to_workspace(
                args.gedcom_path,
                root,
                root_person=args.root_person,
                confidence=args.confidence,
                auto_lineages=not args.no_auto_lineages,
                replace_existing=not args.merge,
                approved_media=[{"path": p, "rights": "permitted"} for p in args.approve_media],
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "export" and args.exp_cmd == "gedcom":
        from .core.export_gedcom import export_gedcom_bundle
        from .core.gedcom_review import mark_reviewed, reviewed_codes, short_answer, write_findings
        from .core.publication_privacy import SharedEditionBlocked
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
        from .core.export_book import export_book
        from pathlib import Path
        from .core.publication_privacy import SharedEditionBlocked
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
        from .core.charts import render_chart
        from .core.couple_chart import ChartDoesNotFit
        if not args.no_sync:
            sync_db(root, db_path=db_path)
        con = connect_db(db_path, read_only=True)
        try:
            res = render_chart(con, root, args.out, kind=args.chart_kind, person=args.person, partner=args.partner,
                               layout=args.layout, generations=args.generations, descendants=args.descendants,
                               variant=args.variant, continue_sheets=args.continue_sheets, scope=args.scope,
                               theme=args.theme,
                               locale=args.locale, audience="shared" if args.shared else "private",
                               name_living=args.name_living, preview=args.preview, link_panel=args.link_panel)
        except (ChartDoesNotFit, ValueError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
            return 2
        finally:
            con.close()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 2 if res.get("unsupported") else 0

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
                from .core.coverage_archives import format_archives, group_by_archive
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

    if args.cmd == "invites":
        import datetime
        from .core import invites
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
        from .core.deploy import DeployError, deploy_netlify
        try:
            return deploy_netlify(root, os.path.join(os.path.dirname(os.path.abspath(__file__)), "web"),
                                  prod=not args.draft, message=args.message)
        except DeployError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1

    if args.cmd == "downloads":
        from .adapters.common.downloads import format_downloads_list, ingest_downloads, list_downloads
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
        from .adapters.common import credentials as cred_mod, signin as signin_mod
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
        from .adapters.common import workspace_browser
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
        from .adapters.common import page_reader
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

    if args.cmd == "migrate":
        from .core.migrate import migrate_workspace
        try:
            res = migrate_workspace(root, dry_run=args.dry_run, force=args.force)
        except ValueError as exc:
            print(f"migrate: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "publish" and args.input in ("answer", "approve", "package"):
        return _publish_step(args, parser)

    if args.cmd == "publish" and args.input == "mcp":
        if not args.host:
            parser.error("publish mcp needs --host <url>, the host that receives selections")
        from pathlib import Path as _Path
        from .core.publication_mcp import Connector
        workspace = _Path(args.folder or os.getcwd()).resolve()
        Connector(args.host, workspace=workspace if (workspace / "project.json").is_file() else None).serve()
        return 0

    if args.cmd == "publish":
        from .core.publication import build_proof, print_summary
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
            _serve_proof(folder)
        return 0

    if args.cmd == "init":
        from .core.scaffold import init_workspace
        res = init_workspace(
            args.target_dir,
            project_id=args.project_id,
            name=args.name,
            locale=args.locale,
            root_name=args.root_name,
            root_sex=args.root_sex,
            root_birth_year=args.root_birth_year,
            overwrite=args.overwrite,
            merge_drivers=True,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "log" and args.log_cmd == "coverage":
        from .core.history import log_coverage, search_detail_lines
        rows = log_coverage(root, access=args.access, person_id=args.person)
        if args.as_json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                print(f"{r['date']} {r['log_id']} [{r['outcome']}] {r['repository']} – {r.get('collection', '')} "
                      f"{r.get('years', '')} ({r['checked']}, {r['access']}) {r.get('ref', '')}".rstrip())
                for line in search_detail_lines(r):
                    print("    " + line)
        return 0

    if args.cmd == "merge":
        from .core.merge_undo import list_merges, undo_merge
        try:
            if args.merge_cmd == "list":
                res = list_merges(root, args.id)
            elif args.merge_cmd == "compact":
                from .core.merge_compact import compact_merges
                res = compact_merges(root, apply=args.apply)
            else:
                res = undo_merge(root, args.merge_id, args.reason, args.dry_run, db_path=db_path,
                                 allow_soft=args.allow_soft)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "merge-driver":
        from .core.merge_driver import DRIVER_CONFLICT, install_merge_drivers, run_driver
        if args.md_cmd == "install":
            try:
                res = install_merge_drivers(root, subfolder=args.subfolder)
            except RuntimeError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            print(json.dumps(res, ensure_ascii=False, indent=2))
            _print_git_launch_findings(root)
            return 0
        return DRIVER_CONFLICT if run_driver(args.md_cmd, args.base, args.ours, args.theirs, args.path) else 0

    if args.cmd == "hook":
        from .core.hooks import check_staged, check_working_tree, format_hook_result, install_hook, uninstall_hook
        try:
            if args.hook_cmd == "install":
                res = install_hook(root, force=args.force, subfolder=args.subfolder)
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            if args.hook_cmd == "uninstall":
                res = uninstall_hook(root)
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            if os.environ.get("SKIP_GENEALOGY_HOOK") == "1":
                print("genealogy pre-commit: skipped via env var", file=sys.stderr)
                return 0
            res = check_working_tree(root, db_path=db_path) if args.check_all else check_staged(root, db_path=db_path)
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            if not res["ok"] or args.check_all or res.get("warnings"):
                out_stream = sys.stdout if res["ok"] else sys.stderr
                print(format_hook_result(res), file=out_stream)
        return 0 if res["ok"] else 1

    if args.cmd == "brake":
        from .adapters.common import brake as brake_mod
        if not args.brake_args or args.brake_args[0] not in ("status", "book", "stop", "unblock", "curl"):
            print("brake: give status, book <site|url> <views>, stop <site|url> [reason], unblock [site] or curl <arguments>", file=sys.stderr)
            return 2
        return brake_mod.main(args.brake_args) or 0
    if args.cmd == "access":
        from pathlib import Path as _Path
        from .adapters.common import access as access_mod, brake as brake_mod, sources as sources_mod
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
                from .adapters.common import credentials as cred_mod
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
    if args.cmd in ("cz", "at", "it") and hasattr(args, "research_handler"):
        return research_cli.run(args, root, db_path)
    if args.cmd == "fr":
        from .adapters import fr as fr_mod
        if hasattr(args, "research_handler"):
            return research_cli.run(args, root, db_path)
        if args.fr_cmd == "td":
            hi = args.year_max if args.year_max is not None else args.year_min
            print(json.dumps({
                "tables_decennales": fr_mod.tables_decennales_windows(args.year_min, hi),
                "census_years": fr_mod.census_years(args.year_min, hi),
            }, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "military":
            info = fr_mod.military_class_year(args.birth_year)
            info["memoire_des_hommes_url"] = fr_mod.memoire_des_hommes_url(
                args.surname, given_name=args.given, birth_year=args.birth_year, birth_dept=args.dept
            )
            info["francearchives_url"] = fr_mod.francearchives_search_url(
                f"{args.given} {args.surname}".strip(), departement=args.dept
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "classe":
            place = None
            if args.place:
                places = read_json(os.path.join(root, "data", "places.json"), {})
                place = places.get(args.place) if isinstance(places, dict) else None
                if place is None:
                    print(f"{args.place} is not in data/places.json", file=sys.stderr)
                    return 2
                place = dict(place, id=args.place)
            try:
                info = fr_mod.conscription_class(born=args.born, age=args.age, on=args.on, country=args.country,
                                                 place=place)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "mairie":
            res = fr_mod.generate_mairie_letter(
                commune=args.commune,
                departement=args.departement,
                kind=args.kind,
                full_name=args.full_name,
                date_text=args.date_text,
                parents=args.parents,
                spouse=args.spouse,
                requester_name=args.requester,
                requester_email=args.email,
            )
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(res["body"], end="")
            return 0
        if args.fr_cmd == "iiif":
            manifest = fr_mod.fetch_manifest(args.manifest_url)
            out_obj = {
                "title": manifest.title,
                "api_version": manifest.api_version,
                "canvas_count": len(manifest.canvases),
            }
            if args.volume_id:
                out_obj["volume_entry"] = fr_mod.manifest_to_volume_entry(manifest, args.volume_id)
            if args.out:
                out_obj["downloaded"] = fr_mod.download_canvases(
                    manifest, args.out, start=args.start, end=args.end, delay_sec=args.delay
                )
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "ligeo":
            import urllib.error
            from .adapters.fr import ligeo as ligeo_mod
            try:
                if args.ligeo_cmd == "search":
                    if args.fetch:
                        out_obj = ligeo_mod.fetch_search(args.portal, args.query)
                    else:
                        out_obj = {
                            "host": ligeo_mod.resolve_host(args.portal),
                            "url": ligeo_mod.search_url(args.portal, args.query),
                        }
                elif args.ligeo_cmd == "record":
                    parsed = ligeo_mod.parse_ark_url(args.target, host=args.host, naan=args.naan)
                    out_obj = ligeo_mod.fetch_record_content(parsed["host"], parsed["naan"], parsed["ark"])
                else:
                    if args.volume_id:
                        valid_kinds = load_ontology(["fr"]).volume_kinds
                        if valid_kinds and args.kind not in valid_kinds:
                            raise ValueError(f"Unknown volume kind {args.kind!r}; expected one of {', '.join(valid_kinds)}")
                    parsed = ligeo_mod.parse_ark_url(args.target, host=args.host)
                    end_idx = args.end if args.end is not None else args.start
                    if args.out:
                        downloaded = ligeo_mod.download_views(
                            parsed["host"],
                            parsed["ark"],
                            args.out,
                            start=args.start,
                            end=end_idx,
                            group=args.group,
                            prefix=args.prefix,
                        )
                        out_obj = {
                            "host": parsed["host"],
                            "ark": parsed["ark"],
                            "downloaded": downloaded,
                        }
                    else:
                        views = ligeo_mod.fetch_visualizer_views(
                            parsed["host"],
                            parsed["ark"],
                            start=args.start,
                            end=end_idx,
                            group=args.group,
                        )
                        out_obj = {
                            "host": parsed["host"],
                            "ark": parsed["ark"],
                            "views": [
                                {
                                    "index": v.index,
                                    "view_number": v.index + 1,
                                    "uuid": v.uuid,
                                    "label": v.label,
                                    "image_url": v.image_url,
                                    "width": v.width,
                                    "height": v.height,
                                }
                                for v in views
                            ],
                        }
                    if args.volume_id:
                        out_obj["volume_entry"] = ligeo_mod.volume_entry(
                            parsed["host"],
                            parsed["ark"],
                            args.volume_id,
                            naan=parsed["naan"],
                            kind=args.kind,
                        )
            except ligeo_mod.BotCheck as exc:
                print(f"fr ligeo: {exc}", file=sys.stderr)
                return 4
            except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
                print(f"ligeo request failed: {exc}", file=sys.stderr)
                return 1
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "arko":
            from pathlib import Path as _Path
            from urllib.parse import urlsplit
            from .adapters.common import access as access_mod, brake as brake_mod, sources as sources_mod
            from .adapters.fr import arko
            try:
                if args.arko_cmd == "js":
                    views = arko.parse_view_ranges(args.views)
                    js = arko.arko_downloader_js(args.viewer_url, views, args.prefix, delay_sec=args.delay)
                    host = urlsplit(str(arko.parse_arko_viewer_url(args.viewer_url)["origin"])).hostname or ""
                    src = sources_mod.source_for(host)
                    if src is None or src.browser is None:
                        per_hour, pause = brake_mod.BROWSER_LIMITS["archives-isere.fr"]
                        raise ValueError(f"{host}: add this Arkothèque portal to sources.py / BROWSER_LIMITS ({per_hour} views "
                                         f"per hour, {pause} s between batches, like AD38) before downloading from it")
                    if args.ticket:
                        grant = access_mod.require_granted(args.ticket, src.name, count=len(views))
                    else:
                        owner = _Path(args.root).resolve().name
                        res_take = access_mod.take(src.name, count=len(views), owner=owner, wait=0)
                        if isinstance(res_take, access_mod.Waiting):
                            print(access_mod.wait_line(res_take), file=sys.stderr)
                            return 2
                        grant = access_mod.require_granted(res_take.ticket, src.name, count=len(views))
                    print(f"ticket: {grant.ticket} (until {brake_mod._fmt_time(grant.expires_at)})", file=sys.stderr)
                    print(js)
                elif args.arko_cmd == "fetch":
                    code, output = arko.fetch_views(root, args.viewer_url, arko.parse_view_ranges(args.views), args.dest,
                                                    args.ticket, delay=args.delay, click_gate=args.click_gate,
                                                    load_check=args.load_check)
                    error = output.pop("error", None)
                    if output:
                        print(json.dumps(output))
                    if error:
                        print(f"fr arko fetch: {error}", file=sys.stderr)
                    return code
                elif args.arko_cmd == "stop":
                    target = args.viewer_url
                    arko.stop_portal(urlsplit(target).hostname if "://" in target else target, args.reason)
                elif args.arko_cmd == "status-js":
                    print(arko.arko_status_js())
                else:
                    raw = sys.stdin.read() if args.downloads_json == "-" else _Path(args.downloads_json).read_text(encoding="utf-8")
                    listing = json.loads(raw)
                    if isinstance(listing, dict):
                        listing = listing.get("downloads", [])
                    sizes = None
                    if args.status is not None:
                        sizes = arko.parse_status_sizes(args.status)
                        if not sizes:
                            raise ValueError("--status holds no view:size pairs; paste the status line from status-js")
                    res = arko.collect_arko_downloads(listing, args.dest, args.prefix, arko.parse_view_ranges(args.views),
                                                      expected_sizes=sizes)
                    if args.ticket:
                        access_mod.done(args.ticket, used=len(res["copied"]), clamp=True)
                    print(json.dumps(res))
                    if res["missing"] or res.get("size_mismatch"):
                        return 1
            except brake_mod.Stopped as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except SystemExit as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            return 0
        if args.fr_cmd == "fsfilm":
            from pathlib import Path as _Path
            from .adapters.common import access as access_mod, brake as brake_mod
            from .adapters.fr import arko, fsfilm
            try:
                if args.fsfilm_cmd == "list-js":
                    js = fsfilm.film_list_js(args.dgs, arko.parse_view_ranges(args.frames))
                    fsfilm.check_not_stopped()
                    print(js)
                elif args.fsfilm_cmd == "stop":
                    fsfilm.stop(args.reason)
                else:
                    src = args.downloads
                    if src != "-" and _Path(src).is_dir():
                        listing = src
                    else:
                        listing = json.loads(sys.stdin.read() if src == "-" else _Path(src).read_text(encoding="utf-8"))
                        if isinstance(listing, dict):
                            listing = listing.get("downloads", [])
                    wanted = arko.parse_view_ranges(args.frames) if args.frames else None
                    res = fsfilm.collect_frames(listing, args.dest, film=args.film, frames=wanted)
                    if args.ticket:
                        access_mod.done(args.ticket, used=len(res["copied"]), clamp=True)
                    print(json.dumps(res))
                    if res["missing"] or res["truncated"] or not res["copied"]:
                        return 1
            except brake_mod.Stopped as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except SystemExit as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            return 0
        if args.fr_cmd == "mdh":
            import http.client
            from .adapters.fr import mdh
            cache_dir = args.cache or mdh.default_cache_dir()
            if args.mdh_cmd == "list":
                cached = set(mdh.cached_bases(cache_dir))
                for key, (title, urls) in mdh.BASES.items():
                    print(f"{key}\t{'cached' if key in cached else '-'}\t{len(urls)} file(s)\t{title}")
                return 0
            if args.mdh_cmd == "fetch":
                unknown = [k for k in args.bases if k not in mdh.BASES]
                if unknown:
                    print(f"unknown base(s): {', '.join(unknown)}; `fr mdh list` shows the keys", file=sys.stderr)
                    return 2
                try:
                    res = mdh.fetch_bases(cache_dir, args.bases)
                except (OSError, ValueError, http.client.HTTPException) as exc:
                    # urllib errors are OSErrors, a cut-off chunked body is an HTTPException; ValueError: not a base
                    print(f"fr mdh fetch stopped: {exc}", file=sys.stderr)
                    return 1
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            if not mdh.cached_bases(cache_dir):
                print(f"No Memoire des hommes base in {cache_dir}; run `fr mdh fetch [base ...]` first.", file=sys.stderr)
                return 2
            unknown = [k for k in args.base or () if k not in mdh.BASES and k not in mdh.cached_bases(cache_dir)]
            if unknown:
                print(f"unknown base(s): {', '.join(unknown)}; `fr mdh list` shows the keys", file=sys.stderr)
                return 2
            if args.born_from is not None and args.born_to is not None and args.born_from > args.born_to:
                print("--born-from is after --born-to", file=sys.stderr)
                return 2
            surnames = args.surname
            if not surnames:
                sync_db(root, db_path=db_path)
                surnames = mdh.family_surnames(db_path)
            if not any(mdh.normalize_name(s) for s in surnames):
                print("no usable surname to search (give --surname, or check the main family component)", file=sys.stderr)
                return 2
            res = mdh.search(cache_dir, surnames, bases=args.base, place=args.place,
                             born_from=args.born_from, born_to=args.born_to)
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else mdh.format_search(res), end="\n" if args.as_json else "")
            return 0
        if args.fr_cmd == "geneanet-diff":
            sync_db(root, db_path=db_path)
            diff = fr_mod.diff_geneanet_gedcom(
                args.gedcom_path, db_path, surname_filter=args.surname, year_tolerance=args.tolerance
            )
            if args.as_json:
                print(json.dumps(diff, ensure_ascii=False, indent=2))
            else:
                print(fr_mod.format_diff_markdown(diff), end="")
            return 0
        if args.fr_cmd == "cgd":
            from .adapters.fr import cgd as cgd_mod
            names = {k: getattr(args, k) for k in ("surname", "given", "mother", "husband", "husband_given",
                                                     "wife", "wife_given")}
            try:
                res = cgd_mod.search(root, args.kind, communes=args.commune, year_from=args.year_from,
                                     year_to=args.year_to, **names)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            except cgd_mod.CgdRefused as exc:
                print(str(exc), file=sys.stderr)
                return 3
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else cgd_mod.format_search(res), end="" if not args.as_json else "\n")
            return res["exit_code"] or (0 if res["ok"] else 1)
        if args.fr_cmd == "geocode":
            res = fr_mod.geocode_french_places(root, dry_run=args.dry_run)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

    if args.cmd == "it":
        from .adapters import it as it_mod
        if args.it_cmd == "holdings":
            res = it_mod.holdings(args.place, depth=args.depth, match=args.match, max_nodes=args.max_nodes)
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else it_mod.format_holdings(res), end="\n" if args.as_json else "")
            return 0
        if args.it_cmd == "iiif":
            from .adapters.common import brake  # noqa: F401 – manifest and images go through the shared brake
            from .adapters.fr import iiif as iiif_mod
            manifest = iiif_mod.fetch_manifest(args.manifest_url)
            out_obj = {"title": manifest.title, "api_version": manifest.api_version,
                       "canvas_count": len(manifest.canvases)}
            if args.volume_id:
                out_obj["volume_entry"] = iiif_mod.manifest_to_volume_entry(manifest, args.volume_id,
                                                                            archive=args.archive)
            if args.out:
                out_obj["downloaded"] = iiif_mod.download_canvases(
                    manifest, args.out, start=args.start, end=args.end, delay_sec=args.delay)
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0
        if args.it_cmd == "inventory":
            path = it_mod.fetch_document(args.source)
            hits = it_mod.search_pages(it_mod.load_pages(path), args.terms, context=args.context)
            if args.as_json:
                print(json.dumps({"source": args.source, "file": path, "hits": hits}, ensure_ascii=False, indent=2))
            else:
                for h in hits:
                    print(f"--- page {h['page']}, line {h['line']}\n{h['text']}")
                print(f"{len(hits)} hit(s) in {path}")
            return 0
        if args.it_cmd == "rubrica":
            import http.client
            from .adapters.it import rubrica
            try:
                res = rubrica.find(args.source, args.letter, out_dir=args.out, zoom=args.zoom, render=not args.no_render)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            except (OSError, RuntimeError, http.client.HTTPException) as exc:   # download error, damaged PDF
                print(f"it rubrica stopped: {exc}", file=sys.stderr)
                return 1
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                for h, img in zip(res["pages"], res["images"] or [""] * len(res["pages"])):
                    flag = " (unlabelled page, letters inferred)" if h["inferred"] else ""
                    print(f"page {h['page']}\trun {h['run']}\t{'-'.join(h['letters'])}{flag}\t{img}")
                print(f"{len(res['pages'])} page(s) for {res['letter']} in {res['runs']} run(s); {res['page_count']} pages in {res['file']}")
                print(f"status: {res['status']}; letter labels: {res['label_status']}")
                for warning in res["warnings"]:
                    print(f"Warning: {warning}")
                print(res["manual_guidance"])
            return 0
        if args.it_cmd == "window":
            out_obj = {}
            if args.age is not None:
                if not args.on:
                    parser.error("--age needs --on")
                lo, hi = it_mod.birth_window(args.age, args.on)
                out_obj["birth_window"] = {"from": lo, "to": hi}
            if args.given:
                out_obj["given_name_variants"] = it_mod.given_name_variants(args.given)
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0

    if args.cmd == "backfill":
        from .core.backfill import backfill_records
        res = backfill_records(
            root,
            db_path=db_path,
            dry_run=not args.apply,
            limit=args.limit,
            kinds=args.kind,
            verify_reasoner=not args.no_reasoner,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "backfill-ages":
        from .core.backfill_ages import backfill_ages
        res = backfill_ages(root, db_path=db_path, dry_run=not args.apply, kinds=args.kind)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "backfill-page-text":
        from .core.page_text import convert_page_text
        try:
            res = convert_page_text(root, args.summary_prefix, dry_run=not args.apply, db_path=db_path,
                                    review=args.review)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "skills":
        from .core.skills_sync import list_available_skills, sync_skills
        if args.sk_cmd == "list":
            print(json.dumps(list_available_skills(args.adapters), ensure_ascii=False, indent=2))
            return 0
        if args.sk_cmd == "sync":
            res = sync_skills(
                root,
                adapters=args.adapters,
                claude_pointers=not args.no_claude_pointers,
                dry_run=args.dry_run,
                prune=args.prune,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.sk_cmd == "check":
            from .core.docs_lint import format_docs_lint, lint_workspace_docs
            res = lint_workspace_docs(
                root,
                max_root_bytes=args.max_root_bytes,
                max_skill_bytes=args.max_skill_bytes,
                max_total_bytes=args.max_total_bytes,
                check_claude_parity=not args.no_claude_parity,
                check_paths=not args.no_paths,
            )
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(format_docs_lint(res))
            return 0 if res["ok"] else 1

    if args.cmd == "nearby-parishes":
        from .core.spatial import (
            GovGazetteerProvider,
            MatrikyIndexProvider,
            format_nearby_parishes,
            nearby_parishes,
        )
        try:
            if not args.no_sync:
                sync_db(root, db_path=db_path)
            year_range = None
            if args.years:
                parts = [p.strip() for p in args.years.replace("–", "-").split("-") if p.strip()]
                if len(parts) == 2:
                    year_range = (int(parts[0]), int(parts[1]))
                elif len(parts) == 1:
                    year_range = (int(parts[0]), int(parts[0]))
                else:
                    raise ValueError(f"Invalid --years range: {args.years!r} (expected Y1-Y2)")
            elif args.year is not None:
                year_range = (args.year, args.year)
            providers = []
            if args.with_matriky_index:
                providers.append(MatrikyIndexProvider())
            if args.with_gov:
                providers.append(GovGazetteerProvider())
            con = connect_db(db_path, read_only=True)
            try:
                res = nearby_parishes(
                    con,
                    root,
                    person_id=args.person_id,
                    place=args.place,
                    kind=args.kind,
                    year_range=year_range,
                    radius_km=args.radius_km,
                    profile=args.profile,
                    denomination=args.denomination,
                    include_searched=args.include_searched,
                    providers=providers,
                )
            finally:
                con.close()
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(format_nearby_parishes(res), end="")
        return 0

    if args.cmd == "spatial":
        if args.sp_cmd == "bootstrap":
            from .core.spatial import bootstrap_jurisdictions
            if not args.no_sync:
                sync_db(root, db_path=db_path)
            from_p = args.from_parishes or (not args.from_parishes and not args.from_records)
            from_r = args.from_records or (not args.from_parishes and not args.from_records)
            con = connect_db(db_path, read_only=True)
            try:
                res = bootstrap_jurisdictions(con, root, from_parishes=from_p, from_records=from_r, apply=args.apply)
            finally:
                con.close()
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.sp_cmd == "geocode":
            from .core.geocoder import geocode_places
            from .core.place_index import format_geocode_report
            res = geocode_places(
                root,
                country=args.country,
                dry_run=args.dry_run,
                offline_only=args.offline_only,
                index_dir=args.index_dir,
            )
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(format_geocode_report(res), end="")
            return 0
        if args.sp_cmd == "index":
            from .core.place_index import get_place_index_provider, list_place_index_providers
            if args.sp_idx_cmd == "status":
                providers = list_place_index_providers()
                if args.country:
                    key = args.country.strip().upper()
                    if key not in providers:
                        print(f"No offline place index provider registered for country '{key}'.", file=sys.stderr)
                        return 2
                    providers = {key: providers[key]}
                out = {
                    code: prov.status(prov.default_index_path(args.index_dir))
                    for code, prov in sorted(providers.items())
                }
                if args.as_json:
                    print(json.dumps(out, ensure_ascii=False, indent=2))
                else:
                    for code, st in out.items():
                        if st.get("built"):
                            size_mb = st["size_bytes"] / (1024 * 1024)
                            print(
                                f"{code} ({st['provider']}): built — {st['entry_count']} entries "
                                f"({st['municipality_count']} municipalities), data date {st['data_date']}, "
                                f"{size_mb:.2f} MB"
                            )
                            print(f"  path: {st['path']}")
                            print(f"  source: {st['source_name']} ({st['source_url']})")
                            print(f"  licence: {st['licence']} — {st['attribution']}")
                        else:
                            print(f"{code} ({st['provider']}): not built ({st['path']})")
                            print(f"  build with: engine spatial index update --country {code}")
                return 0
            if args.sp_idx_cmd == "update":
                code = args.country.strip().upper()
                prov = get_place_index_provider(code)
                if prov is None:
                    print(f"No offline place index provider registered for country '{code}'.", file=sys.stderr)
                    return 2
                idx_path = prov.default_index_path(args.index_dir)
                meta = prov.build(index_path=idx_path, source=args.source)
                if args.as_json:
                    print(json.dumps(meta.to_dict(), ensure_ascii=False, indent=2))
                else:
                    size_mb = meta.size_bytes / (1024 * 1024)
                    print(
                        f"Built {meta.country} place index ({meta.provider}): "
                        f"{meta.entry_count} entries ({meta.municipality_count} municipalities), "
                        f"data date {meta.data_date}, {size_mb:.2f} MB"
                    )
                    print(f"  path: {meta.path}")
                    print(f"  source: {meta.source_name} ({meta.source_url})")
                    print(f"  licence: {meta.licence} — {meta.attribution}")
                return 0
            if args.sp_idx_cmd == "clear":
                code = args.country.strip().upper()
                prov = get_place_index_provider(code)
                if prov is None:
                    print(f"No offline place index provider registered for country '{code}'.", file=sys.stderr)
                    return 2
                idx_path = prov.default_index_path(args.index_dir)
                removed = False
                if os.path.isfile(idx_path):
                    os.remove(idx_path)
                    removed = True
                res = {"country": code, "provider": prov.provider_name, "path": idx_path, "removed": removed}
                if args.as_json:
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                else:
                    print(f"Removed {idx_path}" if removed else f"No cached index at {idx_path}")
                return 0

    return 0


def main(argv: Optional[List[str]] = None) -> int:
    try:
        return _main(argv)
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyError as exc:
        print('KeyError: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
