"""Measure the extraction coverage checks on records a user checked by hand (`extraction_verified`).

On a verified record every finding is a false positive, because its extraction is known to be complete. Recall
comes from removing one item at a time from the stored participants (an age, an occupation, a whole person)
and rerunning the matching check: the share of removals the check reports. Every stored item counts, so an age
phrasing the patterns miss lowers recall. `not_found_in_text` counts the items the text check found no trace of
(a phrasing it misses, or a value taken from another source). Nothing is written.
"""
from __future__ import annotations

import dataclasses
import glob
import os
from typing import Any, Dict, List, Optional, Sequence

from .db import connect_db, default_db_path, sync_db
from .extraction_coverage import (CHECKS, Participant, _name_keys, _workspace_names, coverage_findings, name_key,
                                  names_match, occupations_for, participants_from_db)
from .numbers import parse_ages
from .ontology import load_ontology
from .storage import CanonicalStore, read_json


def verified_records(root: str) -> List[Dict[str, str]]:
    """Records with `extraction_verified`, as {id, verified, kind}, sorted by id."""
    store = CanonicalStore(root)
    out = []
    for path in glob.glob(os.path.join(store.data_dir, "records", "*.json")):
        for rid, rec in (read_json(path, {}) or {}).items():
            if rec.get("extraction_verified"):
                out.append({"id": rid, "verified": str(rec["extraction_verified"]), "kind": rec.get("kind") or ""})
    return sorted(out, key=lambda r: r["id"])


def _without(participants: Sequence[Participant], i: int, **changes: Any) -> List[Participant]:
    out = list(participants)
    if changes:
        out[i] = dataclasses.replace(out[i], **changes)
    else:
        del out[i]
    return out


def run_eval(root: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    verified = verified_records(root)
    if not verified:
        raise ValueError("No verified records. Mark some with record verify <id>.")
    store = CanonicalStore(root)
    ont = load_ontology(store.load_project().get("adapters") or ("cz", "fr"))
    units = ont.age_units()
    occupations = occupations_for(ont)
    db_path = db_path or default_db_path(root)
    sync_db(root, db_path=db_path)
    stats = {c: {"false_positives": 0, "records_with_false_positives": 0, "removals": 0, "caught": 0,
                 "not_found_in_text": 0} for c in CHECKS}
    con = connect_db(db_path, read_only=True)
    try:
        known, given = _workspace_names(con)
        for rec in verified:
            row = con.execute("SELECT orig_text, translation_text FROM records WHERE id = ?", (rec["id"],)).fetchone()
            if not row:
                continue
            orig, translation = row[0] or "", row[1] or ""
            parts, details = participants_from_db(con, rec["id"])

            def run(people: Sequence[Participant], checks: Sequence[str]) -> set:
                return {(f.check, f.value) for f in coverage_findings(
                    orig, translation, people, ont, checks=checks, occupation_details=details, extra_names=known,
                    given_names=given)}

            base = run(parts, CHECKS)
            for check in CHECKS:
                n = sum(1 for c, _ in base if c == check)
                stats[check]["false_positives"] += n
                stats[check]["records_with_false_positives"] += 1 if n else 0
            in_text = run([], CHECKS)
            text_ages = {v for c, v in in_text if c == "age"}
            text_terms = {v for c, v in in_text if c == "occupation"}
            text_names = [[name_key(w) for w in v.split()] for c, v in in_text if c == "name"]
            for i, p in enumerate(parts):
                if p.age_text.strip():
                    stats["age"]["removals"] += 1
                    if not {f"{n} {u}" for n, u in parse_ages(p.age_text, units)} & text_ages:
                        stats["age"]["not_found_in_text"] += 1
                    stats["age"]["caught"] += bool(run(_without(parts, i, age_text=""), ("age",)) - base)
                if p.occupation.strip():
                    stats["occupation"]["removals"] += 1
                    if not occupations.terms_in(p.occupation) & text_terms:
                        stats["occupation"]["not_found_in_text"] += 1
                    stats["occupation"]["caught"] += bool(run(_without(parts, i, occupation=""), ("occupation",))
                                                         - base)
                if p.names:
                    stats["name"]["removals"] += 1
                    keys = _name_keys(p.names)
                    # Found when one name finding is mostly this person's words, the rule the name check uses.
                    if not any(2 * sum(1 for w in words if any(names_match(w, k) for k in keys)) > len(words)
                               for words in text_names if words):
                        stats["name"]["not_found_in_text"] += 1
                    stats["name"]["caught"] += bool(run(_without(parts, i), ("name",)) - base)
    finally:
        con.close()
    for s in stats.values():
        s["recall"] = round(s["caught"] / s["removals"], 3) if s["removals"] else None
    return {"verified_records": len(verified), "checks": stats}


def format_eval(res: Dict[str, Any]) -> str:
    lines = [f"{res['verified_records']} verified record(s).",
             f"{'check':<11}{'false pos.':>11}{'in records':>11}{'removals':>10}{'caught':>8}{'recall':>8}"
             f"{'not in text':>13}"]
    for check, s in res["checks"].items():
        recall = "-" if s["recall"] is None else f"{s['recall']:.0%}"
        lines.append(f"{check:<11}{s['false_positives']:>11}{s['records_with_false_positives']:>11}"
                     f"{s['removals']:>10}{s['caught']:>8}{recall:>8}{s['not_found_in_text']:>13}")
    return "\n".join(lines)
