"""Turn register pages that were stored as `index` records into `page_text` records.

Before `page_text` existed, a page of strangers' entries could only be kept as an `index` record, the one kind that
needs no event. Real index entries have the same fields, so the caller names how the summaries of the pages begin.
A record with that summary is left alone, and listed with the reason, when:

- `cited`: an event, a relationship or a person link names it, so it is about someone in the tree;
- `index_volume`: its volume is itself an index;
- `incomplete`: it lacks the scan or the text that `page_text` needs;
- `names_an_index`: its id, title or summary mentions an index or a table of names;
- `single_entry`: its text has one line, so it may be an excerpt and not the page;
- `review_pattern`: its id, title or summary matches the caller's pattern for records to check by hand.

After reading one of the last three, `record update <id> '{"kind": "page_text"}'` converts it.
"""
from __future__ import annotations

import glob
import os
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Set

from .numbers import _fold
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes, refresh_reasoner
from .writer import _normalize_transcription, page_text_missing

# Folded words for a name index or table in the languages of the adapters.
_INDEX = re.compile(r"\b(?:ind(?:ex|ice|ici)\w*|rejstrik\w*|repertoires?|tables? (?:decennale|annuelle|alphabetique)s?"
                    r"|(?:namens)?verzeichnis\w*|namensregister|rubric(?:a|he))\b")


def _cited_records(store: CanonicalStore) -> Set[str]:
    items: List[Any] = list(read_json(store.legacy_record_links_path(), []))
    for pattern in (("events", "*", "*.json"), ("relationships", "*.json")):
        for path in glob.glob(os.path.join(store.data_dir, *pattern)):
            for entry in read_json(path, {}).values():
                items += entry.get("evidence") or []
    return {str(item["record_id"]) for item in items if isinstance(item, dict) and item.get("record_id")}


def _lines(rec: Dict[str, Any]) -> int:
    tr = _normalize_transcription(rec.get("transcription")) or {}
    return max(sum(1 for line in str(tr.get(key) or "").splitlines() if line.strip()) for key in ("orig", "translation"))


def _why_not(rec: Dict[str, Any], rid: str, cited: Set[str], volume: Dict[str, Any],
             review: Optional[re.Pattern]) -> str:
    """The reason to leave a marked record alone, or "" to convert it."""
    label = f"{rid}\n{rec.get('title') or ''}\n{rec.get('summary') or ''}"
    if rid in cited:
        return "cited"
    if volume.get("kind") == "index":
        return "index_volume"
    if page_text_missing(rec):
        return "incomplete"
    if _INDEX.search(_fold(label.replace("_", " "))):
        return "names_an_index"
    if review and review.search(label):
        return "review_pattern"
    return "single_entry" if _lines(rec) < 2 else ""


def convert_page_text(root: str, summary_prefix: str, dry_run: bool = True,
                      db_path: Optional[str] = None, review: Optional[str] = None) -> Dict[str, Any]:
    """Change the kind of the marked index records (see the module docstring); a dry run writes nothing."""
    prefix = (summary_prefix or "").strip()
    if not prefix:
        raise ValueError("The summary prefix is empty; every index record would match")
    try:
        pattern = re.compile(review, re.I) if review else None
    except re.error as exc:
        raise ValueError(f"Invalid review pattern: {exc}") from None
    store = CanonicalStore(root)
    converted: List[str] = []
    skipped: List[Dict[str, str]] = []
    by_volume: Counter = Counter()
    changes: Dict[str, Any] = {}
    other = 0
    with workspace_lock(root):
        cited = _cited_records(store)
        volumes = read_json(store.volumes_path(), {})
        for path in sorted(glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
            records = read_json(path, {})
            for rid, rec in records.items():
                if rec.get("kind") != "index":
                    continue
                if not str(rec.get("summary") or "").startswith(prefix):
                    other += 1
                    continue
                volume = rec.get("volume_id") or ""
                reason = _why_not(rec, rid, cited, volumes.get(volume) or {}, pattern)
                if reason:
                    skipped.append({"id": rid, "reason": reason, "title": rec.get("title") or "",
                                    "summary": rec["summary"]})
                    continue
                converted.append(rid)
                by_volume[volume] += 1
                rec["kind"] = "page_text"
                changes[path] = records
        result: Dict[str, Any] = {
            "dry_run": dry_run,
            "counts": {"converted": len(converted), "skipped": len(skipped), "other_index_records": other},
            "skipped_by_reason": dict(Counter(row["reason"] for row in skipped)), "by_volume": dict(by_volume), "converted": converted, "skipped": skipped,
        }
        if dry_run or not changes:
            return result
        check_changes(root, changes, db_path=db_path)
        for path, records in changes.items():
            write_json_atomic(path, records)
    try:
        result["sync"] = refresh_reasoner(root, db_path=db_path)
    except Exception as exc:  # the kinds are written; a failed refresh is reported, not raised
        result["sync_error"] = str(exc)
    return result
