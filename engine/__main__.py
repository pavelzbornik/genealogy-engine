"""CLI entrypoint for genealogy-engine: `python -I -X utf8 -m engine <command> ...`."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from typing import List, Optional

from . import __version__
from .cli import access, archives, desk, publishing, records, research
from .cli import reports as report_commands
from .cli.common import _io_failure, _json_arg
from .cli.publishing import _serve_proof
from .core.calendars import date_text_error, parse_date
from .core.db import SyncInputChanged, connect_db, default_db_path, fts_search, sync_db
from .core.edits import (REGISTRIES, clear_boxes, record_media, accept_conflict, add_event_evidence, add_event_participant, add_name_variant,
                         correct_person_event, edit_graph_entry, import_recorded, inspect_registry, link_person_record, merge_events,
                         remove_event_evidence, remove_event_participant, remove_name_variant, remove_record,
                         edit_relationship, remove_relationship, show_relationship, edit_exception, inspect_exception,
                         remove_registry, retarget_relationship, set_boxes, set_fs_id, set_fs_ids,
                         set_participant_age, set_participant_occupation, update_event,
                         set_participant_recorded, set_participant_role,
                         edit_side_note, set_person_living, set_person_name, set_person_note, set_person_privacy, set_person_sex,
                         set_unnamed_parent, show_record, unlink_person_record, update_record,
                         unknown_volume_refs, upsert_registry)
from .core.consistency import export_records
from .core.merge import merge_person, rename_person
from .core.mailto import build_links
from .core.research import (add_item, edit_research, inspect_research, remove_request, set_request, source_findings,
                            write_event, status as research_status)
from .core.export_gedcom import export_gedcom
from .core.ontology import load_ontology
from .core.reasoner import run_reasoner
from .core.scratch_snapshot import SnapshotTimeout
from .core.storage import CanonicalStore, read_json
from .core.writer import append_search_log, apply_record_bundle, outside_date_findings, precision_findings
from .core.interpreter import git_launch_findings
from .core import audit as audit_mod
from .core import connections_cli
from .core import reports
from .core import web_check as web_check_mod
from .upstream import check_upstream, read_baseline_tag

# Keep the former import paths available to Python callers.
from .cli.access import export_fs_local_view, fs_id_duplicates
from .cli.archives import _iiif, europe_cli, research_cli
from .cli.common import HTTPError, URLError, socket
from .cli.publishing import _publish_step, charts_cli
from .cli.records import OUTCOMES, ValidationError, _RecordCommandParser, _object_file, marks
from .cli.reports import (ROW_KEYS, PlaceCatalogue, backlog_mod, build_coverage, collect_ideas, diff_coverage,
                          filter_coverage_queue, format_coverage_markdown, format_ideas)
from .cli.research import KINDS, parse_addresses, parse_draft, request_email


def _configure_stdio() -> None:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")


def _print_git_launch_findings(root: str) -> None:
    for message in git_launch_findings(root):
        print("Warning: " + message, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m engine", description="genealogy-engine CLI")
    parser.add_argument("--version", action="version", version=f"genealogy-engine {__version__}")
    parser.add_argument("--root", default=".", help="Workspace root directory containing project.json and data/")
    parser.add_argument("--db", default=None, help="Override SQLite database path")

    sub = parser.add_subparsers(dest="cmd", required=True)

    desk.register(sub)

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
        description="Diacritic-insensitive FTS5 search. If no entry has every word, "
                    "search shows partial matches marked \"match\": \"any_word\". "
                    "Without --type, search mixes partial matches across types and "
                    "also shows them after stories when only stories have every word.")
    p_search.add_argument("query")
    p_search.add_argument("--type", dest="entity_type", choices=["person", "record", "private_record", "log", "story", "research"])
    p_search.add_argument("-n", "--limit", type=int, default=20)

    records.register(sub)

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
            "person set-name takes name_status (unknown, never_named or clear) and record_id for never_named.\n"
            "event update takes birth_outcome inside entry. Use null to clear it.\n"
            + manifest_help()
        ),
    )
    p_batch.add_argument("manifest", help="Path to the manifest JSON (see engine/core/batch.py)")
    p_batch.add_argument("--dry-run", action="store_true", help="Rehearse only; write nothing")
    p_batch.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations in deferred edit steps")

    research.register(sub)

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

    publishing.register_book(sub)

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
    p_prefix = registry_sub.add_parser(
        "prefix-volumes", help="Add the missing prefix to outdated volume IDs where exactly one volume matches")
    p_prefix.add_argument("--prefix", action="append", default=[], metavar="NAME",
                          help="Match only volumes with this prefix (repeatable)")
    p_prefix.add_argument("--dry-run", action="store_true", help="List the changes without writing")
    p_prefix.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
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

    records.register_marks(sub)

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
                               "address_unresolved, occupation, status, conflict_note, detail or birth_outcome "
                               "(kind stillborn or live_birth and record_id from the event evidence, null to clear)")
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
    p_person_sn.add_argument("--name-status", choices=("unknown", "never_named", "clear"),
                             help="Mark a missing given name or clear the mark when correcting it")
    p_person_sn.add_argument("--record", dest="record_id", help="Linked record explicitly saying no given name was bestowed")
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
        "side-note", help="Correct a passage or the title of a SIDE card (a note on relatives outside the direct line), on the "
                          "person who holds it and in every copy its relatives show")
    p_person_side.add_argument("id", help="The person who holds the card, or a relative who shows it")
    p_person_side.add_argument("--old", help="Passage to replace, exactly as it reads now; must occur once")
    p_person_side.add_argument("--new", help="Text to put in its place")
    p_person_side.add_argument("--reason", required=True, help="Why, for the research log")
    p_person_side.add_argument("--card", help="Present title of the card; needed when several of the person's cards hold "
                                                     "the passage, and with --rename")
    p_person_side.add_argument("--rename", metavar="TITLE", help="New title for the card named by --card, with or without "
                                                                 "--old and --new")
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
                                                 'give "new_person": {"id", "full_name", "sex"} to create the person. '
                                                 'For a missing name use "name_status": {"kind":"unknown"} or '
                                                 '{"kind":"never_named","record_id":"..."} with explicit evidence. '
                                                 '"recorded" is what the record itself says about the person '
                                                 '(given, surname, birth_surname, origin, origin_place_id, house)')
    p_person_add_part.add_argument("--allow-soft", action="store_true", help="Allow new soft reasoner violations")
    p_person_accept = person_sub.add_parser(
        "accept-conflict", help="Accept a cross-record conflict checked on the scans (audit --section consistency)")
    p_person_accept.add_argument("id")
    p_person_accept.add_argument("kind", choices=("name", "birth_surname", "birth_year", "origin"))
    p_person_accept.add_argument("--part", choices=("given", "surname"), help="Limit a name decision to this part")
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
            command, help="Fold an event recorded twice into one (citations and participants of both)",
            description="Keep both sets of citations. If birth outcomes agree, the first event's source "
                        "stays on the claim. A private source can hide the outcome from readers.")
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

    publishing.register_exports(sub)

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

    report_commands.register_coverage(sub)
    publishing.register_site(sub)
    access.register(sub)
    publishing.register(sub)

    # init (scaffold new canonical workspace)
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

    archives.register(sub)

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
    report_commands.register(sub)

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


def _main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    db_path = args.db or default_db_path(root)

    if args.cmd == "desk":
        return desk.run(args, root, db_path, parser)

    # Forward the original operation bindings for callers that replace them on this module.
    if args.cmd in ("record", "extraction", "log", "mark"):
        return records.run(
            args, root, db_path, parser, record_media=record_media, show_record=show_record,
            update_record=update_record, remove_record=remove_record, clear_boxes=clear_boxes,
            set_boxes=set_boxes, apply_record_bundle=apply_record_bundle, append_search_log=append_search_log,
        )

    if args.cmd in ("case", "research"):
        return research.run(
            args, root, db_path, parser, research_status=research_status, add_item=add_item,
            inspect_research=inspect_research, edit_research=edit_research, set_request=set_request,
            remove_request=remove_request, build_links=build_links, write_event=write_event,
        )

    if args.cmd in ("report", "sql", "coverage", "ideas"):
        return report_commands.run(args, root, db_path, parser, sync_db=sync_db,
                                   connect_db=connect_db, run_reasoner=run_reasoner)

    if args.cmd in ("book", "export", "invites", "deploy", "publish"):
        return publishing.run(args, root, db_path, parser, serve_proof=_serve_proof,
                              export_gedcom=export_gedcom, sync_db=sync_db, connect_db=connect_db)

    if args.cmd in ("brake", "access", "downloads", "fs-local", "signin", "page", "browser"):
        return access.run(args, root, db_path, parser, sync_db=sync_db, connect_db=connect_db)

    if args.cmd in ("fr", "it", "cz", "at"):
        return archives.run(args, root, db_path, parser, sync_db=sync_db)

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
        res["unknown_volume_refs"] = unknown_volume_refs(root)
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
            if res["unknown_volume_refs"]:
                entries = len(res["unknown_volume_refs"])
                count = sum(len(r["volume_ids"]) for r in res["unknown_volume_refs"])
                print(f"  {count} reference{'s' if count != 1 else ''} to unknown volumes in {entries} "
                      f"registry entr{'ies' if entries != 1 else 'y'}. Use check --json for IDs.")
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
                from .adapters.common.countries import surname_statistics
                source = surname_statistics(args.provider)
                compute = source.load(*[getattr(args, name) for name in source.files])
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

    if args.cmd == "registry":
        try:
            if args.registry_cmd == "upsert":
                res = upsert_registry(root, args.kind, args.id, _json_arg(args.entry), db_path=db_path,
                                      unset=args.unset, dry_run=args.dry_run)
            elif args.registry_cmd == "prefix-volumes":
                from .core.volume_prefixes import prefix_volumes
                res = prefix_volumes(root, args.prefix, dry_run=args.dry_run, allow_soft=args.allow_soft,
                                     db_path=db_path)
            else:
                res = inspect_registry(root, args.kind, getattr(args, "id", None))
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
                    name_status=args.name_status,
                    record_id=args.record_id,
                    db_path=db_path,
                )
            elif args.person_cmd == "note":
                if args.clear == (args.text is not None):
                    raise ValueError("Give the note text, or --clear to remove the notes")
                res = set_person_note(root, args.id, None if args.clear else args.text, append=args.append,
                                      db_path=db_path)
            elif args.person_cmd == "side-note":
                res = edit_side_note(root, args.id, args.old, args.new, args.reason, card=args.card,
                                     rename=args.rename, dry_run=args.dry_run, db_path=db_path)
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
                res = accept_conflict(root, args.id, args.kind, args.reason, args.remove, db_path=db_path, part=args.part)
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
        try:
            since = args.since or read_baseline_tag(root)
            res = check_upstream(since_tag=since)
        except OSError as exc:
            return _io_failure("Upstream check", exc)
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
        except FileNotFoundError as exc:
            if exc.filename == args.gedcom_path:
                print(f"GEDCOM input not found: {args.gedcom_path}", file=sys.stderr)
            elif exc.filename is None and not CanonicalStore(root).load_project():
                print("Missing project.json. Run engine init first.", file=sys.stderr)
            else:
                raise
            return 2
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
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

    if args.cmd == "init":
        from .core.scaffold import init_workspace
        project_file = os.path.join(os.path.realpath(args.target_dir), "project.json")
        if not args.overwrite and os.path.exists(project_file):
            print(f"Workspace already initialized: {project_file}", file=sys.stderr)
            return 2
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
    except SnapshotTimeout as exc:
        print(f"{exc}. Wait for the writer to finish and retry.", file=sys.stderr)
        return 1
    except (TimeoutError, SyncInputChanged) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyError as exc:
        print('KeyError: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
