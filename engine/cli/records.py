"""Record, extraction, search log and scan mark commands."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys

from ..core import edits, marks, writer
from ..core.history import OUTCOMES
from ..core.storage import read_json
from ..core.writer import ValidationError
from .common import _json_arg


def _object_file(path: str) -> dict:
    """Read a file-only argument before passing it to a workspace writer."""
    missing = object()
    try:
        value = read_json(path, missing)
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON ({exc})") from exc
    if value is missing:
        raise ValueError(f"File not found: {path}")
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


class _RecordCommandParser(argparse.ArgumentParser):
    def parse_known_args(self, args=None, namespace=None):
        # With an optional source, argparse consumes the scan as the ID if an option splits the pair.
        if (self.prog.endswith(" record media") and args and len(args) >= 3
                and not args[0].startswith("-") and args[1] in ("--contrast", "--kontrast")):
            args = [args[1], args[0], *args[2:]]
        return super().parse_known_args(args, namespace)


def register(sub) -> None:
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
            'Without a name, supply name_status {"kind":"unknown"}. Keep a known surname.\n'
            'Use {"kind":"never_named","record_id":"..."} only if a linked record explicitly says so.\n'
            'A birth, baptism, death or burial with one principal can carry birth_outcome\n'
            '{"kind":"stillborn","record_id":"..."} or live_birth. Cite an event source. Use null to clear.\n'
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

    p_media = rec_sub.add_parser("media", help="Save full scan (sources/) and web preview (crops/) for a record")
    p_media.add_argument("src", nargs="?", help="Downloaded source scan (omit to inspect or remove media)")
    p_media.add_argument("--remove", action="store_true", help="Remove only committed scans and previews")
    for removal_parser in (p_boxes, p_media):
        removal_parser.add_argument("--dry-run", action="store_true", help="Preview removal")
        removal_parser.add_argument("--reason", help="Reason for removal in the research log")
    p_media.add_argument("id", help="Canonical record ID (files saved as sources/<id>.jpg and crops/<id>.jpg; zdroje/ and vyrezy/ in an unmigrated workspace)")
    p_media.add_argument("crop", nargs="?", default=None, help="Optional normalized crop x0,y0,x1,y1 in 0..1")
    p_media.add_argument("--contrast", "--kontrast", dest="contrast", action="store_true", help="Enhance contrast on faded scans")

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


def register_marks(sub) -> None:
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


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser, *,
        record_media=edits.record_media, show_record=edits.show_record, update_record=edits.update_record,
        remove_record=edits.remove_record, clear_boxes=edits.clear_boxes, set_boxes=edits.set_boxes,
        apply_record_bundle=writer.apply_record_bundle, append_search_log=writer.append_search_log) -> int:
    if args.cmd == "record" and args.rec_cmd == "media":
        from ..adapters.common.crop import save_record_media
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
        from ..core.extraction_coverage import format_findings, record_coverage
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
        from ..core.edits import set_verified
        try:
            res = set_verified(root, args.id, clear=args.clear, db_path=db_path)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record" and args.rec_cmd == "reading":
        from ..core.edits import set_reading_status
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
        from ..core.edits import set_cause_of_death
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

    if args.cmd == "record" and args.rec_cmd == "boxes":
        try:
            if args.clear:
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

    if args.cmd == "extraction" and args.extr_cmd == "eval":
        from ..core.coverage_eval import format_eval, run_eval, verified_records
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
        try:
            bundle = _object_file(args.bundle)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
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
        from ..core.writer import change_search_log, show_search_log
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
        from ..core.batch import log_entry_with_persons
        try:
            data = _object_file(args.entry)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        entry = log_entry_with_persons(data, args.person, args.outcome, args.same_attempt)
        try:
            res = append_search_log(root, entry, db_path=db_path)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "log" and args.log_cmd == "coverage":
        from ..core.history import log_coverage, search_detail_lines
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

    return 0
