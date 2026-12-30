"""Strict atomic record-bundle writer and entity mutation commands for agents.

Enforces schema, reference integrity, completeness (no prose-only records without structured events/addresses),
and 3-tier ontology validation (hard blocks accepted, soft requires exception, info passes) BEFORE touching files.
"""
from __future__ import annotations

import datetime
import difflib
import glob
import json
import os
import re
import sqlite3
import tempfile
import unicodedata
import uuid
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from .calendars import (OLD_PRECISIONS, PRECISIONS, date_text_error, fold_ascii, parse_date, read_precision,
                        to_ordinal_date)
from .consistency import new_form_warnings, recorded_error
from .db import _iso_ymd, connect_db, default_db_path, sync_db
from .unnamed import linked_record, name_error, outcome_error, principal
from .ontology import Ontology, load_ontology
from .reasoner import run_reasoner
from .scratch import VALIDATION_PREFIX, scratch_dir
from .scratch_snapshot import snapshot_db
from .stale_copies import record_person_ids, stale_copy_warnings
from .history import LOG_FIELDS, OUTCOMES, apply_log_patch, log_history, validate_coverage
from .storage import (
    CanonicalStore,
    append_jsonl,
    read_json,
    workspace_lock,
    write_json_atomic,
)


READING_CONFIDENCE_VALUES = ("clear", "uncertain", "illegible")
READING_REVIEW_VALUES = ("none", "needs_review", "council", "reviewed")
CAUSE_OF_DEATH_STATUSES = ("stated", "illegible", "blank", "no_column")
CAUSE_OF_DEATH_CONFIDENCES = ("doc", "prob")


def validate_cause_of_death(cause: Any) -> Optional[str]:
    """Return an error message if `cause` is not a valid cause_of_death dict, else None."""
    if cause is None:
        return None
    if not isinstance(cause, dict):
        return "cause_of_death must be a JSON object"
    status = cause.get("status")
    if status not in CAUSE_OF_DEATH_STATUSES:
        return (f"Invalid cause_of_death status '{status}' "
                f"(expected one of {', '.join(CAUSE_OF_DEATH_STATUSES)})")
    orig = (cause.get("original") or "").strip() if isinstance(cause.get("original"), str) else ""
    trans = (cause.get("translation") or "").strip() if isinstance(cause.get("translation"), str) else ""
    conf = cause.get("confidence")
    if status == "stated":
        if not orig:
            return "cause_of_death with status 'stated' requires non-empty 'original'"
        if conf not in (None, "") and conf not in CAUSE_OF_DEATH_CONFIDENCES:
            return (f"Invalid cause_of_death confidence '{conf}' "
                    f"(expected one of {', '.join(CAUSE_OF_DEATH_CONFIDENCES)})")
    elif status in ("blank", "no_column"):
        if orig or trans:
            return f"cause_of_death with status '{status}' must not set 'original' or 'translation'"
    elif status == "illegible":
        if conf not in (None, "") and conf not in CAUSE_OF_DEATH_CONFIDENCES:
            return (f"Invalid cause_of_death confidence '{conf}' "
                    f"(expected one of {', '.join(CAUSE_OF_DEATH_CONFIDENCES)})")
    return None


def validate_cadastral_metadata(val: Any) -> Optional[str]:
    """Return an error string if a `cadastral` metadata block is malformed, else None."""
    if val is None:
        return None
    if not isinstance(val, dict):
        return f"cadastral must be an object (got {type(val).__name__})"
    if "section" in val and val["section"] is not None and not isinstance(val["section"], str):
        return "cadastral.section must be a string"
    if "parcels" in val and val["parcels"] is not None:
        if not isinstance(val["parcels"], list) or any(
            isinstance(p, bool) or not isinstance(p, (str, int)) or not str(p).strip()
            for p in val["parcels"]
        ):
            return "cadastral.parcels must be a list of non-empty parcel numbers"
    if "land_use" in val and val["land_use"] is not None:
        lu = val["land_use"]
        if not isinstance(lu, str) and not (isinstance(lu, list) and all(isinstance(x, str) for x in lu)):
            return "cadastral.land_use must be a string or list of strings"
    if "area" in val and val["area"] is not None and not isinstance(val["area"], (dict, str)):
        return "cadastral.area must be an object (e.g. {'journaux': 2, 'tables': 15}) or string"
    if "tax_assessment" in val and val["tax_assessment"] is not None:
        if isinstance(val["tax_assessment"], bool) or not isinstance(val["tax_assessment"], (dict, str, int, float)):
            return "cadastral.tax_assessment must be an object, string, or number"
    if "indivision" in val and val["indivision"] is not None and not isinstance(val["indivision"], (bool, dict)):
        return "cadastral.indivision must be a boolean or object"
    return None


def validate_estate_metadata(val: Any) -> Optional[str]:
    """Return an error string if an `estate` metadata block is malformed, else None."""
    if val is None:
        return None
    if not isinstance(val, dict):
        return f"estate must be an object (got {type(val).__name__})"
    for money_key in ("movables", "real_estate", "total", "debts", "net", "duty", "tax_paid"):
        if money_key in val and val[money_key] is not None:
            v = val[money_key]
            if isinstance(v, bool) or not isinstance(v, (int, float, str, dict)):
                return f"estate.{money_key} must be a number, string, or object"
    if "currency" in val and val["currency"] is not None and not isinstance(val["currency"], str):
        return "estate.currency must be a string"
    if "indivision" in val and val["indivision"] is not None and not isinstance(val["indivision"], (bool, dict)):
        return "estate.indivision must be a boolean or object"
    return None


ALLOWED_BUNDLE_KEYS = frozenset({"record", "new_persons", "events", "relationships", "exceptions"})
ALLOWED_DATE_KEYS = frozenset({"iso", "year", "year_end", "month", "day", "precision", "orig_calendar", "orig_text"})

_DATE_KEY_HINTS = {
    "raw": "iso",
    "date": "iso",
    "text": "orig_text",
    "calendar": "orig_calendar",
}

_BUNDLE_KEY_HINTS = {
    "persons": "new_persons",
    "people": "new_persons",
    "person": "new_persons",
    "event": "events",
    "relationship": "relationships",
    "rels": "relationships",
    "exception": "exceptions",
}
_EVENT_KIND_HINTS = {
    "christening": "baptism",
    "krest": "baptism",
    "narod": "birth",
    "narozeni": "birth",
    "wedding": "marriage",
    "snatek": "marriage",
    "svatba": "marriage",
    "funeral": "burial",
    "pohreb": "burial",
    "umrti": "death",
    "scitani": "census",
    "cadastre": "property",
    "katastr": "property",
    "grunt": "property",
    "probate": "succession",
    "estate": "succession",
    "inheritance": "succession",
    "tsa": "succession",
}
_ROLE_HINTS = {
    "child": "principal",
    "infant": "principal",
    "baby": "principal",
    "subject": "principal",
    "deceased": "principal",
    "person": "principal",
    "husband": "groom",
    "wife": "bride",
    "godfather": "godparent",
    "godmother": "godparent",
    "sponsor": "godparent",
    "priest": "officiant",
    "minister": "officiant",
    "clergyman": "officiant",
    "heritier": "heir",
    "heritiere": "heir",
    "beneficiary": "heir",
    "legatee": "heir",
}


def _suggest_value(value: Any, allowed: Iterable[str], aliases: Dict[str, str]) -> Optional[str]:
    allowed_list = list(allowed)
    allowed_set = set(allowed_list)
    if not isinstance(value, str) or not value:
        return None
    norm = fold_ascii(value).strip().lower()
    alias = aliases.get(norm)
    if alias and alias in allowed_set:
        return alias
    matches = difflib.get_close_matches(norm, allowed_list, n=1, cutoff=0.6)
    return matches[0] if matches else None


def _has_text(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return any(_has_text(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_text(v) for v in value)
    return value is not None


def _omitted_fields(stored, incoming, prefix=""):
    """An explicit null clears a field. A supplied date replaces one whole parsed value."""
    for key, value in stored.items():
        name = prefix + key
        if key not in incoming:
            if _has_text(value):
                yield name
        elif name != "date" and isinstance(value, dict) and isinstance(incoming[key], dict):
            yield from _omitted_fields(value, incoming[key], name + ".")


# New ids end up in URLs and file names, so they stay plain ASCII.
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]*\Z")
_SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


def ascii_id(value: str) -> str:
    """The id with accents dropped and other characters outside [A-Za-z0-9_.:-] turned into `_`."""
    folded = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", folded).lstrip("_.:-")


def id_error(kind: str, value: Any) -> Optional[Dict[str, Any]]:
    """A hard `invalid_id` error when a new id is not plain ASCII, else None."""
    if isinstance(value, str) and _ID_RE.match(value):
        return None
    hint = f" Use '{ascii_id(value)}'." if isinstance(value, str) and ascii_id(value) else ""
    return {"severity": "hard", "code": "invalid_id",
            "message": f"{kind} id '{value}' must be ASCII letters, digits, '_', '-', '.' or ':', "
                       f"starting with a letter or digit.{hint}"}


def validate_relationship_fields(rel):
    """Check a standalone relationship against the ontology before staging graph changes."""
    ont = load_ontology()
    kind = rel.get("kind")
    if not isinstance(kind, str) or kind not in ont.relationship_kinds:
        raise ValueError("Invalid relationship kind")
    role = rel.get("role")
    roles = ont.relationship_kinds[kind]["roles"]
    if not isinstance(role, str) or role not in roles:
        raise ValueError(f"Invalid role for {kind}: expected {', '.join(roles)}")
    if rel.get("status", "accepted") not in ont.core["event_statuses"]:
        raise ValueError("Invalid relationship status")
    if "notes" in rel and not isinstance(rel["notes"], str):
        raise ValueError("notes must be text")
    # Migrated links store "proof": null for a missing proof.
    if rel.get("proof") is not None and not isinstance(rel["proof"], dict):
        raise ValueError("proof must be an object")
    return roles[role]


def slug_error(person_id: str, slug: Any, taken: Set[str]) -> Optional[str]:
    """Why a given slug can't be used: bad characters, or a token that already opens another person."""
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        return (f"Slug '{slug}' of {person_id} must be ASCII letters, digits, '_', '-' or '.'. "
                "Leave it out and the engine makes one from the name.")
    if slug in taken:
        return f"Slug '{slug}' of {person_id} is already used by another person (an id, slug or legacy id)"
    return None


def person_slug(person: Dict[str, Any], birth_year: Optional[int], taken: Set[str]) -> Optional[str]:
    """A readable URL slug (`francois-bourne-1772`) that is not in `taken`; None for a person with no name."""
    name = person.get("full_name") or f"{person.get('given_name') or ''} {person.get('surname') or ''}"
    base = re.sub(r"[^a-z0-9]+", "-", fold_ascii(name)).strip("-")
    if not base:
        return None
    if birth_year:
        base = f"{base}-{birth_year}"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


def _principal_birth_years(events: List[Dict[str, Any]]) -> Dict[str, Optional[int]]:
    years: Dict[str, Optional[int]] = {}
    for ev in events:
        if ev.get("kind") in ("birth", "baptism"):
            ed = _normalize_date_field(ev.get("date"))
            for part in ev.get("participants") or []:
                if part.get("role") == "principal" and part.get("person_id"):
                    if ev.get("kind") == "birth" or years.get(part["person_id"]) is None:
                        years[part["person_id"]] = ed.get("year")
    return years


def _record_text(rec: Dict[str, Any]) -> str:
    """Summary, original text and translation: French acts often have only `orig`."""
    tr = _normalize_transcription(rec.get("transcription"))
    if not isinstance(tr, dict):
        tr = {}
    return f"{rec.get('summary') or ''}\n{tr.get('orig') or ''}\n{tr.get('translation') or ''}"


def _exception_key(ex: Dict[str, Any]) -> Tuple[str, Tuple[str, ...]]:
    return ex["rule_id"], tuple(sorted(ex.get("entity_ids") or []))


def address_warnings(bundle: Dict[str, Any], rec: Dict[str, Any], addresses: Dict[str, Any],
                     ont: Optional[Ontology] = None, exceptions: Iterable[Dict[str, Any]] = (),
                     places: Optional[Dict[str, Any]] = None) -> List[str]:
    """Warn when the text names a registered address that no event links, unless an `address_not_linked`
    exception names the record and the address. With `places`, a house counts for the place named next to it,
    else for an event's place; without, only an event's place's addresses count."""
    from .extraction import named_addresses, place_name_patterns

    events = bundle.get("events") or []
    home = {e.get("place_id") for e in events if e.get("place_id")}
    linked = {e.get("address_id") for e in events if e.get("address_id")}
    candidates = [(aid, a.get("label") or "", a.get("aliases") or [], a.get("place_id")) for aid, a in addresses.items()
                  if places is not None or a.get("place_id") in home]
    patterns = place_name_patterns(places) if places is not None else None
    dismissed = {_exception_key(ex) for ex in exceptions}
    return [f"Record {rec.get('id')} text names the registered address {aid} ('{name}'), but no event links it. "
            "Set its `address_id` on the event that took place there, or add an `address_not_linked` exception "
            "if the name means something else here."
            for aid, name in named_addresses(_record_text(rec), candidates, linked, ont, patterns, home)
            if ("address_not_linked", tuple(sorted((str(rec.get("id")), aid)))) not in dismissed]


def extraction_warnings(bundle: Dict[str, Any], rec: Dict[str, Any], ont: Ontology,
                        exceptions: Iterable[Dict[str, Any]] = ()) -> List[str]:
    """Warn when a complete act's text names a godparent, witness or officiant that no event in the bundle has, unless
    an `extraction_incomplete` exception names the record and the role."""
    from .extraction import ACT_KINDS, unextracted_roles

    events = bundle.get("events") or []
    if rec.get("extraction_state", "complete") != "complete" or not any(e.get("kind") in ACT_KINDS for e in events):
        return []
    tr = _normalize_transcription(rec.get("transcription"))
    if not isinstance(tr, dict):
        tr = {}
    text = f"{tr.get('orig') or ''}\n{tr.get('translation') or ''}"
    roles = {p.get("role") for e in events for p in e.get("participants") or []}
    dismissed = {_exception_key(ex) for ex in exceptions}
    rid = str(rec.get("id"))
    return [f"Record {rid} text names a {role} ('{word}'), but no event in the bundle has a {role} participant. "
            "Add them, set extraction_state to partial, or add an `extraction_incomplete` exception with entity_ids "
            f"[\"{rid}\", \"{role}\"] if the text gives nobody to name."
            for role, word in unextracted_roles(text, roles, ont)
            if ("extraction_incomplete", tuple(sorted((rid, role)))) not in dismissed]


def coverage_warnings(bundle: Dict[str, Any], rec: Dict[str, Any], ont: Ontology,
                      person: Callable[[str], Optional[Dict[str, Any]]],
                      exceptions: Iterable[Dict[str, Any]] = ()) -> List[str]:
    """Warn when a complete act's text gives an age or an occupation that no participant or event holds, unless an
    `age_not_extracted` or `occupation_not_extracted` exception names the record and the value."""
    from .extraction import ACT_KINDS
    from .extraction_coverage import COVERAGE_RULES, coverage_findings, participants_from_bundle

    events = bundle.get("events") or []
    if rec.get("extraction_state", "complete") != "complete" or not any(e.get("kind") in ACT_KINDS for e in events):
        return []
    tr = _normalize_transcription(rec.get("transcription"))
    if not isinstance(tr, dict):
        tr = {}
    participants, details = participants_from_bundle(bundle, person)
    dismissed = {_exception_key(ex) for ex in exceptions}
    rid = str(rec.get("id"))
    out: List[str] = []
    for f in coverage_findings(tr.get("orig") or "", tr.get("translation") or "", participants, ont,
                               checks=("age", "occupation"), occupation_details=details):
        rule = COVERAGE_RULES[f.check]
        if (rule, tuple(sorted((rid, f.value)))) in dismissed:
            continue
        what = "an age" if f.check == "age" else "an occupation"
        field = "age_text" if f.check == "age" else "occupation"
        out.append(f"{rule}: Record {rid} text gives {what} ('{f.text}', {f.value}) that no participant's {field} "
                   f"holds. Add it to the participant it belongs to, or add a `{rule}` exception with entity_ids "
                   f"[\"{rid}\", \"{f.value}\"] if it belongs to no one the record names.")
    return out


class ValidationError(Exception):
    """Raised when a write bundle violates schema, completeness, or hard/soft ontology rules."""

    def __init__(self, errors: List[Dict[str, Any]]) -> None:
        self.errors = errors
        lines = [f"[{e.get('severity', 'hard')}:{e.get('code')}] {e.get('message')}" for e in errors]
        super().__init__("Write rejected:\n" + "\n".join(lines))


_NON_SIMPLE_NAME_TOKENS = {
    "p", "dr", "ing", "mudr", "judr", "phdr", "ml", "st", "jr", "sr",
    "roz", "geb", "nee", "née", "vd", "von", "van", "de", "du", "la", "le", "del", "della",
}


def _normalize_person_names(np: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure full_name, given_name and surname stay populated without mis-splitting titles or particles."""
    out = dict(np)
    given = (out.get("given_name") or "").strip()
    surname = (out.get("surname") or "").strip()
    full = (out.get("full_name") or "").strip()
    if not full and (given or surname):
        out["full_name"] = f"{given} {surname}".strip()
    elif full and not given and not surname:
        parts = full.split()
        # Only auto-split unambiguous two-word names (never titles/suffixes like "Josef Král ml." or "P. Novotný").
        if len(parts) == 2 and all(
            not tok.endswith(".") and fold_ascii(tok).lower() not in _NON_SIMPLE_NAME_TOKENS
            for tok in parts
        ):
            out["given_name"] = parts[0]
            out["surname"] = parts[1]
    return out


def _normalize_transcription(tr: Any) -> Any:
    """Normalize string transcription to `{"orig": ...}` and legacy `lang` alias to `orig_lang`."""
    if isinstance(tr, str):
        return {"orig": tr}
    if not isinstance(tr, dict):
        return tr
    out = dict(tr)
    if "lang" in out:
        lang = out.pop("lang")
        if not out.get("orig_lang") and lang:
            out["orig_lang"] = lang
    return out


def validate_date_dict(raw: Any, label: str) -> List[Dict[str, Any]]:
    """Reject unknown words in a date text and unknown keys in a structured date object (e.g. `raw` instead of `iso` /
    `orig_text`)."""
    if isinstance(raw, str):
        message = date_text_error(raw)
        return [{"severity": "hard", "code": "unknown_date_word", "message": f"{label[:1].upper()}{label[1:]}: {message}"}
                ] if message else []
    if not isinstance(raw, dict):
        return []
    allowed = sorted(ALLOWED_DATE_KEYS)
    out: List[Dict[str, Any]] = []
    precision = raw.get("precision")
    if precision not in (None, "") and read_precision(precision) not in PRECISIONS:
        out.append({
            "severity": "hard",
            "code": "unknown_precision",
            "message": f"Unknown precision {precision!r} on {label}. Use one of: {', '.join(PRECISIONS)}.",
        })
    for key in sorted(set(raw.keys()) - ALLOWED_DATE_KEYS):
        hint = _suggest_value(key, allowed, _DATE_KEY_HINTS)
        hint_txt = f" (did you mean '{hint}'?)" if hint else ""
        out.append({
            "severity": "hard",
            "code": "unknown_date_key",
            "message": (
                f"Unknown date key '{key}' on {label}{hint_txt}. "
                f"Allowed date keys: {', '.join(allowed)} (or pass a date string like \"1850-05-12\")."
            ),
        })
    return out


def _normalize_date_field(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        if raw.get("orig_calendar") == "republican" and raw.get("orig_text") and not raw.get("iso"):
            parsed = parse_date(raw["orig_text"])
            merged = dict(parsed)
            merged.update({k: v for k, v in raw.items() if v is not None})
            raw = merged
        return dict(raw, precision=read_precision(raw["precision"])) if raw.get("precision") else raw
    if isinstance(raw, str):
        return parse_date(raw)
    return parse_date("")


# Date fields that some bundles put next to `date` instead of in it, where the engine doesn't see them.
OUTSIDE_DATE_KEYS = ("iso", "date_iso", "year", "year_end", "month", "day", "precision")
_EMPTY_DATE = {"precision": "unknown", "orig_calendar": "gregorian"}
_OUTSIDE_PRECISIONS = {**OLD_PRECISIONS, "approx": "approx", "ca": "approx", "before": "before",
                       "after": "after", "range": "range", "exact": None, "year": None, "month": None}


def outside_date_fields(entry: Dict[str, Any]) -> Dict[str, Any]:
    """The date fields an event or record has next to its `date`."""
    return {key: entry[key] for key in OUTSIDE_DATE_KEYS if entry.get(key) is not None}


def _move_outside_date(entry: Dict[str, Any], label: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Move date fields written next to `date` into it. An error when they contradict it or make no clear date."""
    fields = outside_date_fields(entry)
    raw = entry.get("date")
    if not fields or not isinstance(raw, (dict, str, type(None))):
        return entry, []

    def error(why: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        shown = ", ".join(f"{key}={value!r}" for key, value in fields.items())
        return entry, [{"severity": "hard", "code": "date_outside_date_field",
                        "message": f"{label[:1].upper()}{label[1:]} has {shown} next to `date`, and {why}. "
                                   "Put the whole date in `date`, for example \"about 1716\"."}]

    date = _normalize_date_field(raw)
    if date.get("year") is not None or date.get("iso"):
        clash = [key for key, value in fields.items() if date.get("iso" if key == "date_iso" else key) != value
                 and not (key == "precision" and value in _OUTSIDE_PRECISIONS and _OUTSIDE_PRECISIONS[value] is None
                          and date.get(key) in ("exact", "month", "year"))]
        return error(f"`date` says otherwise about {', '.join(clash)}") if clash else (entry, [])
    if any(value not in (None, "", _EMPTY_DATE.get(key)) for key, value in date.items()):
        return error("`date` holds something else without a year")
    parts = re.match(r"(\d{4})(?:-(\d\d)(?:-(\d\d))?)?$", str(fields.get("date_iso", fields.get("iso", ""))))
    from_iso = {key: int(n) for key, n in zip(("year", "month", "day"), parts.groups()) if n} if parts else {}
    year, month, day = (fields.get(key, from_iso.get(key)) for key in ("year", "month", "day"))
    end = fields.get("year_end")
    precision = fields.get("precision", "year")
    if any(type(n) is not int for n in (year, month, day, end) if n is not None) or year is None:
        return error("they make no clear date")
    if not isinstance(precision, str) or precision not in _OUTSIDE_PRECISIONS or (day is not None and month is None):
        return error("they make no clear date")
    precision = _OUTSIDE_PRECISIONS[precision]
    if (precision == "range") != (end is not None) or (end is not None and end < year):
        return error("they make no clear date")
    try:
        datetime.date(year, 1 if month is None else month, 1 if day is None else day)
    except ValueError:
        return error("they make no valid date")
    iso = "-".join([f"{year:04d}"] + [f"{n:02d}" for n in (month, day) if n is not None])
    if any(fields.get(key, iso) != iso for key in ("iso", "date_iso")):
        return error("they contradict each other")
    moved = {key: value for key, value in entry.items() if key not in OUTSIDE_DATE_KEYS}
    moved["date"] = dict(
        date, iso=iso,
        year=year, month=month, day=day, precision=precision or ("exact" if day else "month" if month else "year"),
        **({"year_end": end} if end is not None else {}))
    return moved, []


def precision_findings(store: CanonicalStore) -> List[Dict[str, Any]]:
    """`check` findings for stored dates with a precision outside the list, and for the old words the sync reads as
    approx: one of each kind for the whole workspace. Soft, so existing data does not fail."""
    odd: Dict[str, Dict[str, List[str]]] = {"unknown_precision": {}, "old_precision_word": {}}
    for pattern in (("events", "*"), ("records",)):
        for path in sorted(glob.glob(os.path.join(store.data_dir, *pattern, "*.json"))):
            for eid, entry in (read_json(path, {}) or {}).items():
                date = entry.get("date")
                word = date.get("precision") if isinstance(date, dict) else None
                if word in (None, "") or word in PRECISIONS:
                    continue
                rule = "old_precision_word" if read_precision(word) in PRECISIONS else "unknown_precision"
                odd[rule].setdefault(str(word), []).append(eid)
    texts = {"unknown_precision": "Dates with a precision the engine does not know. Rules, exports and the living rule "
                                  f"can't use it. Set one of {', '.join(PRECISIONS)}",
             "old_precision_word": "Dates with an old word for approx. The engine reads them as approx, and a new write "
                                   "stores approx"}
    return [{"severity": "soft", "rule_id": rule, "entity_ids": sorted({i for ids in words.values() for i in ids}),
             "message": f"{texts[rule]}: {', '.join(f'{word}: {len(ids)}' for word, ids in sorted(words.items()))}. "
                        "`check --json` lists every ID.",
             "explanation_chain": []} for rule, words in odd.items() if words]


def outside_date_findings(store: CanonicalStore) -> List[Dict[str, Any]]:
    """`check` finding for stored events and records with date fields next to an empty `date`. Soft, so existing data
    does not fail."""
    found: Dict[str, List[str]] = {}
    for kind, pattern in (("event", ("events", "*")), ("record", ("records",))):
        ids = [eid for path in glob.glob(os.path.join(store.data_dir, *pattern, "*.json"))
               for eid, entry in (read_json(path, {}) or {}).items()
               if outside_date_fields(entry)
               and not ((entry.get("date") or {}).get("year") or (entry.get("date") or {}).get("iso"))]
        if ids:
            found[kind] = sorted(set(ids))
    if not found:
        return []
    ids = [eid for group in found.values() for eid in group]
    counts = " and ".join(f"{len(group)} {kind}{'s' if len(group) > 1 else ''}" for kind, group in found.items())
    return [{"severity": "soft", "rule_id": "date_outside_date_field", "entity_ids": ids,
             "message": f"Date fields next to an empty `date`, so the engine sees no date: {counts} "
                        f"({', '.join(ids[:10])}{', ...' if len(ids) > 10 else ''}). Set the date with "
                        "`person correct-event` or `record update`. `check --json` lists every ID.",
             "explanation_chain": []}]


def _move_outside_dates(bundle: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The bundle with every misplaced date moved into `date`."""
    errors: List[Dict[str, Any]] = []

    def move(entry: Any, kind: str) -> Any:
        if not isinstance(entry, dict):
            return entry
        moved, found = _move_outside_date(entry, f"{kind} '{entry.get('id')}'")
        errors.extend(found)
        return moved

    out = dict(bundle)
    if "record" in bundle:
        out["record"] = move(bundle["record"], "record")
    if isinstance(bundle.get("events"), list):
        out["events"] = [move(ev, "event") for ev in bundle["events"]]
    return out, errors


def _detect_unresolved_address(bundle: Dict[str, Any], ont: Ontology, places: Dict[str, Any]) -> List[str]:
    """Check if the record text mentions a house, street or hamlet without any address_id or reason."""
    from .extraction import address_mention

    events = bundle.get("events") or []
    if any(e.get("address_id") or e.get("address_unresolved") for e in events):
        return []
    # Quote the mention with the words after it ("hameau de Ruche", "čp. 81"), up to punctuation.
    rec = bundle.get("record") or {}
    tr = _normalize_transcription(rec.get("transcription"))
    if not isinstance(tr, dict):
        tr = {}
    mention = address_mention(f"{rec.get('summary') or ''}\n{tr.get('translation') or ''}", ont, tr.get("orig") or "")
    if not mention:
        return []
    return [
        f"Record text mentions an address ('{mention}'), but no event specifies `address_id`. Register it with "
        "`registry upsert addresses` and set `address_id` on the event, or give `address_unresolved` with the reason."
    ]


def page_text_missing(rec: Dict[str, Any]) -> List[str]:
    """The fields a page_text record needs and this one lacks."""
    tr = _normalize_transcription(rec.get("transcription"))
    text = tr.get("orig") or tr.get("translation") if isinstance(tr, dict) else ""
    values = {"scan": rec.get("scan"), "summary": rec.get("summary"), "transcription": text}
    return [name for name, value in values.items() if not str(value or "").strip()]


def event_place_error(ev, spec):
    if not ev.get("place_id"):
        if spec.get("requires_place"):
            return "requires a place (`place_id`)"
        if spec.get("requires_place_or_year"):
            year, _, _ = _iso_ymd(_normalize_date_field(ev.get("date")))
            if type(year) is not int or not 1 <= year <= 9999:
                return "requires a place (`place_id`) or a date with at least a year"
    return None


def record_event_errors(bundle, ont, places, family):
    """Check record completeness and consistency with its linked events."""
    rec = bundle["record"]
    rec_id = rec["id"]
    rec_kind = rec.get("kind", "other")
    rec_ord = to_ordinal_date(_normalize_date_field(rec.get("date")))
    errors = []
    events = bundle.get("events") or []
    if rec_kind == "page_text":
        # A whole register page kept as text: the people on it stay in the text, and so do their house numbers.
        if any(bundle.get(key) for key in ("events", "new_persons", "relationships")):
            errors.append({
                "severity": "hard",
                "code": "page_text_has_entities",
                "message": f"Record '{rec_id}' is a page_text, which holds no events, persons or relationships. "
                           "Give an act about the family its own record.",
            })
        missing = page_text_missing(rec)
        if missing:
            errors.append({
                "severity": "hard",
                "code": "page_text_incomplete",
                "message": f"Record '{rec_id}' (kind=page_text) needs {', '.join(missing)}.",
            })
        return errors

    # Completeness: non-index records MUST have >= 1 structured event with >= 1 participant (family records may wait)
    if rec_kind != "index" and not events and not family:
        errors.append({
            "severity": "hard",
            "code": "missing_events",
            "message": f"Record '{rec_id}' (kind={rec_kind}) must declare at least one structured event in `events[]`.",
        })

    for msg in ([] if family and not events else _detect_unresolved_address(bundle, ont, places)):
        errors.append({"severity": "hard", "code": "missing_address_id", "message": msg})

    tol_days = int(ont.constraints.get("lifespan", {}).get("record_date_tolerance_days", 31))

    for ev in events:
        eid, ekind = ev.get("id"), ev.get("kind")
        # Check event date vs record date on primary vital event
        ev_date = _normalize_date_field(ev.get("date"))
        ev_ord = to_ordinal_date(ev_date)
        if not family and rec_ord and ev_ord and ekind in ("birth", "baptism", "marriage", "death", "burial"):
            if abs((ev_ord - rec_ord).days) > tol_days and ev.get("status", "accepted") == "accepted":
                if not ev.get("date_mismatch_note"):
                    errors.append({
                        "severity": "hard",
                        "code": "record_date_mismatch", "event_id": eid,
                        "message": f"Event '{eid}' date {ev_ord} differs from record '{rec_id}' date {rec_ord} by >{tol_days}d",
                    })

    return errors


def validate_record_bundle(
    store: CanonicalStore,
    bundle: Dict[str, Any],
    db_path: Optional[str] = None,
    allow_homonym: bool = False,
    relocate_events: bool = False,
) -> Dict[str, Any]:
    """Validate an atomic record bundle against schema, references, completeness, and ontology."""
    proj = store.load_project()
    ont = load_ontology(proj.get("adapters") or ("cz", "fr"))
    errors: List[Dict[str, Any]] = []

    if not isinstance(bundle, dict):
        errors.append({"severity": "hard", "code": "invalid_bundle",
                       "message": f"Bundle must be a JSON object (got {type(bundle).__name__})."})
        raise ValidationError(errors)

    allowed_keys_sorted = sorted(ALLOWED_BUNDLE_KEYS)
    for key in sorted(set(bundle.keys()) - ALLOWED_BUNDLE_KEYS):
        hint = _suggest_value(key, allowed_keys_sorted, _BUNDLE_KEY_HINTS)
        hint_txt = f" (did you mean '{hint}'?)" if hint else ""
        errors.append({
            "severity": "hard",
            "code": "unknown_bundle_key",
            "message": f"Unknown top-level bundle key '{key}'{hint_txt}. Allowed keys: {', '.join(allowed_keys_sorted)}.",
        })

    rec = bundle.get("record")
    if not isinstance(rec, dict) or not rec.get("id"):
        errors.append({"severity": "hard", "code": "missing_record",
                       "message": "Bundle must include record.id. A bundle writes a whole record. To change the date, "
                                  "place, status, conflict_note or detail of one existing event, use "
                                  "`person correct-event <person_id> <event_id> changes.json` instead."})
        raise ValidationError(errors)
    bundle, misplaced = _move_outside_dates(bundle)
    errors.extend(misplaced)
    bundle, _, _, stay, contradictions = _add_to_stored(store, bundle, relocate_events)
    errors.extend(contradictions)
    rec = bundle["record"]
    if "transcription" in rec:
        raw_tr = rec.get("transcription")
        if raw_tr is not None and not isinstance(raw_tr, (dict, str)):
            errors.append({
                "severity": "hard",
                "code": "invalid_transcription",
                "message": f"Record transcription must be an object or string (got {type(raw_tr).__name__})",
            })
        else:
            rec = dict(rec, transcription=_normalize_transcription(raw_tr))

    rec_id = rec["id"]
    vol_id = rec.get("volume_id")
    volumes = read_json(store.volumes_path(), {})
    places = read_json(store.places_path(), {})
    addresses = read_json(store.addresses_path(), {})
    organizations = read_json(store.organizations_path(), {})
    exceptions_list = read_json(store.exceptions_path(), [])
    if isinstance(exceptions_list, dict):
        exceptions_list = list(exceptions_list.values())
    exc_index = {_exception_key(ex): ex["id"] for ex in exceptions_list}
    earlier: List[Dict[str, Any]] = []
    for ex in bundle.get("exceptions") or []:
        known = next((e for e in [*exceptions_list, *earlier] if e["id"] == ex.get("id")), None)
        earlier += [ex] if ex.get("id") else []
        if known and _exception_key(known) != _exception_key(ex):
            errors.append({"severity": "hard", "code": "exception_id_taken",
                           "message": f"Exception {ex['id']} is stored for another finding ({known['rule_id']}: "
                                      f"{', '.join(known.get('entity_ids') or [])}). Give the new one its own ID."})
        exc_index[_exception_key(ex)] = ex.get("id", "bundle_exc")

    stored: Dict[str, Any] = {}
    shards = sorted(glob.glob(os.path.join(store.data_dir, "records", "*.json")))
    own = store.record_shard_path(vol_id) if vol_id else None
    for path in shards:
        records = read_json(path, {}) or {}
        if rec_id not in records:
            continue
        if path != own:
            errors.append({"severity": "hard", "code": "record_shard_conflict",
                           "message": f"Record {rec_id} already exists in {os.path.basename(path)}. "
                                      "Applying to another volume would duplicate it."})
        stored = records[rec_id]
    # Apply supplies the default state and manages the verification mark itself.
    incoming = dict(rec, extraction_verified=None)
    if stored.get("extraction_state") == "complete":
        incoming.setdefault("extraction_state", "complete")
    if stored.get("date") == _normalize_date_field(None):
        incoming.setdefault("date", stored["date"])
    if _normalize_date_field(rec.get("date")).get("year") is not None:   # the bundle's date replaces a misplaced one
        stored = {key: value for key, value in stored.items() if key not in OUTSIDE_DATE_KEYS}
    dropped = list(_omitted_fields(stored, incoming))
    if dropped:
        errors.append({"severity": "hard", "code": "record_fields_dropped",
                       "message": f"Record {rec_id} already exists and this bundle would erase its {', '.join(dropped)}. "
                                  "A bundle replaces the whole record: copy those fields from the stored record, set "
                                  "them to null to clear them on purpose, or "
                                  "change one event with `person correct-event <person_id> <event_id> changes.json`."})

    if not vol_id or vol_id not in volumes:
        errors.append({"severity": "hard", "code": "unknown_volume",
                       "message": f"Unknown volume_id '{vol_id}' (add to data/volumes.json first)"})

    r_conf = rec.get("reading_confidence")
    if r_conf not in (None, "") and r_conf not in READING_CONFIDENCE_VALUES:
        errors.append({"severity": "hard", "code": "invalid_reading_confidence",
                       "message": f"Invalid reading_confidence '{r_conf}' (expected one of {', '.join(READING_CONFIDENCE_VALUES)})"})
    r_rev = rec.get("reading_review")
    if r_rev not in (None, "") and r_rev not in READING_REVIEW_VALUES:
        errors.append({"severity": "hard", "code": "invalid_reading_review",
                       "message": f"Invalid reading_review '{r_rev}' (expected one of {', '.join(READING_REVIEW_VALUES)})"})
    cod_err = validate_cause_of_death(rec.get("cause_of_death"))
    if cod_err:
        errors.append({"severity": "hard", "code": "invalid_cause_of_death", "message": cod_err})
    if "private" in rec and rec["private"] is not None and type(rec["private"]) is not bool:
        errors.append({
            "severity": "hard",
            "code": "invalid_private",
            "message": f"Record '{rec_id}' private flag must be a boolean (got {type(rec['private']).__name__})",
        })
    errors.extend(validate_date_dict(rec.get("date"), f"record '{rec_id}'"))

    # A family record's date is when the family told us, and testimony needs no structured event to be kept.
    family = (volumes.get(vol_id) or {}).get("portal") == "family"

    rec_kind = rec.get("kind", "other")

    # Sync DB to know existing persons & validate graph in an isolated temp DB copy
    target_db = db_path or default_db_path(store.root)
    sync_db(store.root, db_path=target_db)
    con = connect_db(target_db, read_only=True)
    try:
        existing_persons: Dict[str, Dict[str, Any]] = {
            row["id"]: dict(row) for row in con.execute("SELECT id, full_name, sex FROM persons")
        }
        existing_births: Dict[str, Optional[int]] = {}
        existing_living: Dict[str, bool] = {}
        for row in con.execute("SELECT person_id, birth_year, is_living FROM person_computed"):
            existing_births[row["person_id"]] = row["birth_year"]
            existing_living[row["person_id"]] = bool(row["is_living"])
        existing_slugs: Set[str] = {row[0] for row in con.execute("SELECT slug FROM persons WHERE slug IS NOT NULL")}
        # Merged-away ids and slugs still open a person on the web, so a new slug can't take them.
        existing_slugs |= {row[0] for row in con.execute("SELECT legacy_id FROM person_legacy_ids")}
        existing_fs_ids: Dict[str, str] = {
            row["familysearch_id"]: row["id"]
            for row in con.execute("SELECT id, familysearch_id FROM persons WHERE familysearch_id IS NOT NULL")
        }
        existing_events: Set[str] = {row[0] for row in con.execute("SELECT id FROM events")}
        existing_rels: Set[str] = {row[0] for row in con.execute("SELECT id FROM relationships")}
        cited = con.execute("SELECT 1 FROM person_records WHERE record_id = ? LIMIT 1", (rec_id,)).fetchone()
    finally:
        con.close()

    if not stored:
        err = id_error("Record", rec_id)
        if err:
            errors.append(err)

    new_persons: Dict[str, Dict[str, Any]] = {}
    for np in bundle.get("new_persons") or []:
        pid = np.get("id")
        if not pid:
            errors.append({"severity": "hard", "code": "missing_person_id", "message": "Every new_persons item needs `id`"})
            continue
        if pid in existing_persons:
            errors.append({"severity": "hard", "code": "duplicate_person_id", "message": f"Person {pid} already exists"})
            continue
        err = id_error("Person", pid)
        if err:
            errors.append(err)
        problem = name_error(np)
        if problem:
            errors.append({"severity": "hard", "code": "invalid_name_status", "message": f"{pid}: {problem}"})
        new_persons[pid] = np
    new_ids = {np.get("id") for np in bundle.get("new_persons") or [] if np.get("id")}
    for pid, np in new_persons.items():
        if np.get("slug") is None:
            continue
        taken = existing_slugs | set(existing_persons) | (new_ids - {pid}) | {
            o.get("slug") for o_id, o in new_persons.items() if o_id != pid and o.get("slug")}
        msg = slug_error(pid, np["slug"], taken)
        if msg:
            code = "duplicate_slug" if "already used" in msg else "invalid_slug"
            errors.append({"severity": "hard", "code": code, "message": msg})
    from .edits import FS_ID_RE

    seen_new_fs: Dict[str, str] = {}
    for pid, np in new_persons.items():
        ext = np.get("external_ids")
        if ext is None:
            continue
        if not isinstance(ext, dict):
            errors.append({
                "severity": "hard",
                "code": "invalid_external_ids",
                "message": f"Person {pid} external_ids must be an object (got {type(ext).__name__})",
            })
            continue
        fs_id = ext.get("familysearch")
        if fs_id is None:
            continue
        if not isinstance(fs_id, str) or not FS_ID_RE.fullmatch(fs_id):
            errors.append({
                "severity": "hard",
                "code": "invalid_fs_id",
                "message": f"Person {pid} has invalid FamilySearch ID '{fs_id}' (expected format like XXXX-XXX or XXXX-XXXX)",
            })
        elif fs_id in existing_fs_ids:
            errors.append({
                "severity": "hard",
                "code": "duplicate_fs_id",
                "message": f"Person {pid} FamilySearch ID '{fs_id}' is already used by {existing_fs_ids[fs_id]}",
            })
        elif fs_id in seen_new_fs:
            errors.append({
                "severity": "hard",
                "code": "duplicate_fs_id",
                "message": f"Duplicate FamilySearch ID '{fs_id}' in new_persons ({seen_new_fs[fs_id]}, {pid})",
            })
        else:
            seen_new_fs[fs_id] = pid

    known_persons = set(existing_persons.keys()) | set(new_persons.keys())

    errors.extend(record_event_errors(bundle, ont, places, family))
    if rec_kind == "page_text" and cited:
        errors.append({"severity": "hard", "code": "page_text_has_entities",
                       "message": f"Record '{rec_id}' is cited for a person in the tree, so it can't become a page_text."})
    events = bundle.get("events") or []
    for ev in events:
        eid = ev.get("id")
        ekind = ev.get("kind")
        if not eid:
            errors.append({"severity": "hard", "code": "missing_event_id", "message": "Event missing `id`"})
            continue
        if eid not in existing_events:
            err = id_error("Event", eid)
            if err:
                errors.append(err)
        problem = outcome_error(ev)
        if problem:
            errors.append({"severity": "hard", "code": "invalid_birth_outcome", "message": f"{eid}: {problem}"})
        errors.extend(validate_date_dict(ev.get("date"), f"event '{eid}'"))
        if ekind not in ont.event_kinds:
            allowed_kinds = sorted(ont.event_kinds)
            hint = _suggest_value(ekind, allowed_kinds, _EVENT_KIND_HINTS)
            hint_txt = f" (did you mean '{hint}'?)" if hint else ""
            errors.append({
                "severity": "hard",
                "code": "unknown_event_kind",
                "message": f"Unknown event kind '{ekind}'{hint_txt}. Allowed kinds: {', '.join(allowed_kinds)}.",
            })
            continue

        ev_spec = ont.event_kinds[ekind]
        parts = ev.get("participants") or []
        if not parts:
            errors.append({"severity": "hard", "code": "missing_participants",
                           "message": f"Event '{eid}' must have at least one participant"})

        roles_present: Dict[str, int] = {}
        for part in parts:
            pid = part.get("person_id")
            role = part.get("role")
            if pid not in known_persons:
                errors.append({"severity": "hard", "code": "unknown_person",
                               "message": f"Event '{eid}' references unknown person_id '{pid}'"})
            allowed_roles = list(ev_spec.get("allowed_roles", []))
            if role not in allowed_roles:
                hint = _suggest_value(role, allowed_roles, _ROLE_HINTS)
                hint_txt = f" (did you mean '{hint}'?)" if hint else ""
                errors.append({
                    "severity": "hard",
                    "code": "invalid_role",
                    "message": f"Role '{role}' is not allowed on event kind '{ekind}'{hint_txt}. "
                               f"Allowed roles: {', '.join(allowed_roles)}.",
                })
            roles_present[role] = roles_present.get(role, 0) + 1
            if "recorded" in part:
                rec_err = recorded_error(part["recorded"])
                if rec_err:
                    errors.append({"severity": "hard", "code": "invalid_recorded",
                                   "message": f"Event '{eid}' participant '{pid}': {rec_err}"})

        for req_role in ev_spec.get("required_roles", []):
            if roles_present.get(req_role, 0) < 1:
                errors.append({"severity": "hard", "code": "missing_required_role",
                               "message": f"Event '{eid}' ({ekind}) requires participant role '{req_role}'"})
        for role, bounds in (ev_spec.get("role_cardinality") or {}).items():
            cnt = roles_present.get(role, 0)
            if cnt > bounds[1]:
                errors.append({"severity": "hard", "code": "role_cardinality",
                               "message": f"Event '{eid}' ({ekind}) has {cnt} '{role}' participants (max {bounds[1]})"
                                          + "".join(f". {p['person_id']} is stored and {', '.join(p['records'])} also proves "
                                                    f"this event. If the person was misread, first use {_removal_hint(p)}"
                                                    for p in stay if (p["event_id"], p["role"]) == (eid, role))})

        pl_id = ev.get("place_id")
        addr_id = ev.get("address_id")
        place_error = event_place_error(ev, ev_spec)
        if place_error:
            errors.append({"severity": "hard", "code": "missing_place_id",
                           "message": f"Event '{eid}' ({ekind}) {place_error}"})
        if pl_id and pl_id not in places:
            errors.append({"severity": "hard", "code": "unknown_place",
                           "message": f"Event '{eid}' references unknown place_id '{pl_id}'"})
        if addr_id:
            if addr_id not in addresses:
                errors.append({"severity": "hard", "code": "unknown_address",
                               "message": f"Event '{eid}' references unknown address_id '{addr_id}'"})
            elif pl_id and addresses[addr_id].get("place_id") != pl_id:
                errors.append({"severity": "hard", "code": "address_place_mismatch",
                               "message": f"Address '{addr_id}' belongs to '{addresses[addr_id].get('place_id')}', not '{pl_id}'"})
        org_id = ev.get("organization_id")
        org_role = ev.get("organization_role")
        if org_role is not None and (not isinstance(org_role, str) or not org_role.strip()):
            errors.append({"severity": "hard", "code": "invalid_organization_role",
                           "message": f"Event '{eid}' organization_role must be a non-empty string"})
        if org_id is not None:
            if not isinstance(org_id, str) or not org_id.strip():
                errors.append({"severity": "hard", "code": "invalid_organization_id",
                               "message": f"Event '{eid}' organization_id must be a non-empty string"})
            elif org_id not in organizations:
                errors.append({"severity": "hard", "code": "unknown_organization",
                               "message": f"Event '{eid}' references unknown organization_id '{org_id}'"})

        allowed_structured = set(ev_spec.get("structured_fields") or [])
        if "cadastral" in ev and ev["cadastral"] is not None:
            if "cadastral" not in allowed_structured:
                errors.append({"severity": "hard", "code": "invalid_cadastral",
                               "message": f"Event '{eid}' ({ekind}) does not support structured field 'cadastral'"})
            else:
                cad_err = validate_cadastral_metadata(ev["cadastral"])
                if cad_err:
                    errors.append({"severity": "hard", "code": "invalid_cadastral",
                                   "message": f"Event '{eid}': {cad_err}"})
        if "estate" in ev and ev["estate"] is not None:
            if "estate" not in allowed_structured:
                errors.append({"severity": "hard", "code": "invalid_estate",
                               "message": f"Event '{eid}' ({ekind}) does not support structured field 'estate'"})
            else:
                est_err = validate_estate_metadata(ev["estate"])
                if est_err:
                    errors.append({"severity": "hard", "code": "invalid_estate",
                                   "message": f"Event '{eid}': {est_err}"})

    # Validate relationships
    for rel in bundle.get("relationships") or []:
        if not rel.get("id"):
            errors.append({"severity": "hard", "code": "missing_rel_id", "message": "Relationship missing `id`"})
        elif rel["id"] not in existing_rels:
            err = id_error("Relationship", rel["id"])
            if err:
                errors.append(err)
        if rel.get("from_person_id") not in known_persons or rel.get("to_person_id") not in known_persons:
            errors.append({"severity": "hard", "code": "unknown_rel_person",
                           "message": f"Relationship '{rel.get('id')}' references unknown person"})

    # Duplicate/homonym pre-check for new_persons
    if not allow_homonym and new_persons:
        existing_by_name: Dict[str, List[Tuple[str, Optional[int]]]] = {}
        for pid, pdata in existing_persons.items():
            key = fold_ascii(pdata["full_name"])
            if key:
                existing_by_name.setdefault(key, []).append((pid, existing_births.get(pid)))
        new_birth_year: Dict[str, Optional[int]] = {}
        for ev in events:
            if ev.get("kind") in ("birth", "baptism"):
                ed = _normalize_date_field(ev.get("date"))
                for part in ev.get("participants") or []:
                    if part.get("role") == "principal" and part.get("person_id") in new_persons:
                        new_birth_year[part["person_id"]] = ed.get("year")
        for npid, npdata in new_persons.items():
            if npdata.get("name_status"):
                continue
            fn = npdata.get("full_name") or f"{npdata.get('given_name', '')} {npdata.get('surname', '')}".strip()
            ny = new_birth_year.get(npid)
            for ep_id, ey in existing_by_name.get(fold_ascii(fn), []):
                if ny is not None and ey is not None and abs(ny - ey) <= 2:
                    errors.append({
                        "severity": "soft",
                        "code": "possible_duplicate_person",
                        "message": f"New person '{fn}' ({npid}, *{ny}) matches existing {ep_id} (*{ey}); merge or pass allow_homonym=True",
                    })

    if errors:
        raise ValidationError(errors)

    # Dry-run ontology reasoner on a temporary copy of engine.sqlite with bundle applied!
    with scratch_dir(VALIDATION_PREFIX) as tmp_dir:
        tmp_db = os.path.join(tmp_dir, "val.sqlite")
        snapshot_db(target_db, tmp_db)
        con = connect_db(tmp_db, read_only=False)
        try:
            baseline = run_reasoner(con, ont=ont, write_results=False)
            base_keys = {(f["rule_id"], tuple(f["entity_ids"])) for f in baseline["hard"] + baseline["soft"]}

            with con:
                for pid, raw_np in new_persons.items():
                    np = _normalize_person_names(raw_np)
                    fn = np.get("full_name") or f"{np.get('given_name', '')} {np.get('surname', '')}".strip()
                    ext = np.get("external_ids") if isinstance(np.get("external_ids"), dict) else {}
                    lov = np.get("living_override")
                    lov_int = None if lov is None else (1 if lov else 0)
                    con.execute(
                        """INSERT INTO persons(
                            id, slug, given_name, surname, full_name, sex, living_override,
                            familysearch_id, external_ids_json, source_file
                        ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (pid, np.get("slug"), np.get("given_name", ""), np.get("surname", ""), fn,
                         np.get("sex", "U"), lov_int, ext.get("familysearch"),
                         json.dumps(ext, ensure_ascii=False), "__bundle__"),
                    )
                for ex in bundle.get("exceptions") or []:
                    con.execute(
                        """INSERT OR REPLACE INTO exceptions(id, rule_id, entity_ids_json, record_id, reason, approved_at, source_file)
                           VALUES (?,?,?,?,?,?,?)""",
                        (ex["id"], ex["rule_id"], json.dumps(sorted(ex.get("entity_ids") or [])),
                         ex.get("record_id") or rec_id, ex.get("reason", ""), ex.get("approved_at", ""), "__bundle__"),
                    )
                con.execute(
                    "INSERT OR REPLACE INTO records(id, volume_id, kind, title, source_file) VALUES (?,?,?,?,?)",
                    (rec_id, vol_id, rec_kind, rec.get("title", rec_id), "__bundle__"),
                )
                for ev in events:
                    ed = _normalize_date_field(ev.get("date"))
                    con.execute(
                        """INSERT OR REPLACE INTO events(
                            id, kind, status, date_iso, year, year_end, month, day, precision,
                            orig_calendar, orig_date, place_id, address_id, organization_id,
                            organization_role, detail, source_file
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (ev["id"], ev["kind"], ev.get("status", "accepted"), ed.get("iso"), ed.get("year"),
                         ed.get("year_end"), ed.get("month"), ed.get("day"), ed.get("precision", "unknown"),
                         ed.get("orig_calendar", "gregorian"), ed.get("orig_text", ""),
                         ev.get("place_id"), ev.get("address_id"), ev.get("organization_id"),
                         ev.get("organization_role"), ev.get("detail", ""), "__bundle__"),
                    )
                    con.execute("DELETE FROM event_participants WHERE event_id=?", (ev["id"],))
                    con.execute("DELETE FROM event_evidence WHERE event_id=?", (ev["id"],))
                    for part in ev.get("participants") or []:
                        con.execute(
                            "INSERT INTO event_participants(event_id, person_id, role, occupation, age_text, recorded_json, source_file) VALUES (?,?,?,?,?,?,?)",
                            (ev["id"], part["person_id"], part["role"], part.get("occupation"), part.get("age_text"),
                             json.dumps(part["recorded"], ensure_ascii=False) if part.get("recorded") else None, "__bundle__"),
                        )
                    for src in ev["evidence"]:   # complete since _add_to_stored
                        con.execute(
                            "INSERT INTO event_evidence(event_id, record_id, confidence, source_file) VALUES (?,?,?,?)",
                            (ev["id"], src.get("record_id", rec_id), src.get("confidence", "doc"), "__bundle__"),
                        )
                for rel in bundle.get("relationships") or []:
                    con.execute(
                        """INSERT OR REPLACE INTO relationships(
                            id, kind, from_person_id, to_person_id, role, status, source_file
                        ) VALUES (?,?,?,?,?,?,?)""",
                        (rel["id"], rel["kind"], rel["from_person_id"], rel["to_person_id"],
                         rel["role"], rel.get("status", "accepted"), "__bundle__"),
                    )
                    con.execute("DELETE FROM relationship_evidence WHERE relationship_id=?", (rel["id"],))
                    for src in rel["evidence"]:   # complete since _add_to_stored
                        con.execute(
                            "INSERT INTO relationship_evidence(relationship_id, record_id, confidence, source_file) VALUES (?,?,?,?)",
                            (rel["id"], src.get("record_id"), src.get("confidence", "doc"), "__bundle__"),
                        )
                from .db import _recompute_derived
                _recompute_derived(con, ont)
                for pid, person in new_persons.items():
                    rid = (person.get("name_status") or {}).get("record_id")
                    if rid and not linked_record(con, pid, rid):
                        errors.append({"code": "invalid_name_status", "message": f"{pid}: name_status needs a linked record"})
                for ev in events:
                    if ev.get("birth_outcome") and not con.execute(
                            "SELECT 1 FROM records WHERE id=?", (ev["birth_outcome"]["record_id"],)).fetchone():
                        errors.append({"code": "invalid_birth_outcome", "message": "Unknown birth_outcome record"})
                if errors:
                    raise ValidationError(errors)

            after = run_reasoner(con, ont=ont, write_results=False)
            new_violations = []
            for f in after["hard"]:
                k = (f["rule_id"], tuple(f["entity_ids"]))
                if k not in base_keys:
                    new_violations.append({"severity": "hard", "code": f["rule_id"], "message": f["message"],
                                           "explanation_chain": f["explanation_chain"]})
            for f in after["soft"]:
                k = (f["rule_id"], tuple(f["entity_ids"]))
                if k not in base_keys:
                    new_violations.append({"severity": "soft", "code": f["rule_id"],
                                           "message": f["message"] + " (add confirmed exception in `exceptions[]` if genuine)"})
            if new_violations:
                raise ValidationError(new_violations)
            return {"valid": True, "new_persons": len(new_persons), "events": len(events),
                    "relationships": len(bundle.get("relationships") or [])}
        finally:
            con.close()


def _retains_claims(previous, incoming):
    for item in previous:
        if not isinstance(item, dict):
            return False
        claim = {key: value for key, value in item.items() if value is not None and value != ""}
        if not any(claim.items() <= replacement.items() for replacement in incoming):
            return False
    return True


_EMPTY = (None, "", [], {})
_UNLINKED = "evidence without a record"


def _merge_evidence(stored: Any, new: Any, record: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """Stored evidence with the bundle's entries added, and the records added and replaced. An entry replaces the one of
    the same record, but what it leaves out stays. An entry that names no record means the bundle's record. One with
    `record_id: null` is evidence without a record."""
    rec_id = record["id"]
    is_index = record.get("kind") == "index"
    out = [dict(entry) for entry in stored or [] if isinstance(entry, dict)]
    added, replaced = [], []
    cited = any(entry.get("record_id") == rec_id for entry in out)
    implicit = {"record_id": rec_id, "confidence": "prob" if is_index else "doc", "note": ""}
    for entry in new or ([] if cited else [implicit]):
        if "record_id" in entry and entry["record_id"] is None:
            if entry not in out:
                out.append(dict(entry))
                added.append(_UNLINKED)
            continue
        entry = dict(entry, record_id=entry.get("record_id") or rec_id)
        old = next((e for e in out if e.get("record_id") == entry["record_id"]), None)
        if old is None:
            if is_index and entry["record_id"] == rec_id and not entry.get("confidence"):
                entry["confidence"] = "prob"
            out.append(entry)
            added.append(entry["record_id"])
            continue
        update = {key: value for key, value in entry.items() if value not in _EMPTY and old.get(key) != value}
        if update:
            old.update(update)
            replaced.append(entry["record_id"])
    return out, added, replaced


def _merge_relationship(stored: Dict[str, Any], rel: Dict[str, Any], record: Dict[str, Any]
                        ) -> Tuple[Dict[str, Any], Dict[str, Any], List[Tuple[str, str]]]:
    """A stored relationship with what the bundle adds, a report, and the fields in which the two contradict each other.

    The bundle can't change what the relationship says: who, which kind, role and status. A differing proof or another
    field stays as stored and is reported. Notes are joined.
    """
    merged, clashes = dict(stored), []
    ends = ("from_person_id", "to_person_id")
    same_pair = stored.get("kind") != "parent_child" and {stored.get(k) for k in ends} == {rel.get(k) for k in ends}
    report: Dict[str, Any] = {"id": stored.get("id") or rel.get("id"), "action": "unchanged"}
    filled, kept = [], []
    for key, value in rel.items():
        old = stored.get(key) if key != "status" else stored.get("status") or "accepted"
        if key in ("id", "evidence") or value in _EMPTY or value == old or (key in ends and same_pair):
            continue
        if old in _EMPTY:
            merged[key] = value
            filled.append(key)
        elif key in ("kind", "role", "status", *ends):
            clashes.append((key, "relationship retarget" if key in ends else "relationship update"))
        elif key == "notes" and isinstance(old, str) and isinstance(value, str):
            if value.strip() not in old:
                merged[key] = f"{old}\n\n{value}"
                filled.append(key)
        else:
            kept.append(key)
    merged["evidence"], added, replaced = _merge_evidence(stored.get("evidence"), rel.get("evidence"), record)
    if merged != stored:
        report["action"] = "updated"
    if (stored.get("status") or "accepted") != "accepted":
        report["status"] = stored["status"]
    report.update({key: value for key, value in (("evidence_added", added), ("evidence_replaced", replaced),
                                                 ("filled", filled), ("kept", kept)) if value})
    return merged, report, clashes


def _merge_event(stored: List[Dict[str, Any]], raw: Dict[str, Any], record: Dict[str, Any]
                 ) -> Tuple[Dict[str, Any], List[str], List[Dict[str, Any]]]:
    """The bundle's event with what it leaves out of the stored one, what was kept, and the participants kept.

    `stored` holds every copy, the one that counts last. A field the bundle omits stays, null clears it. A participant's
    omitted details stay as well. While another source proves the event, no bundle takes a participant away. The only
    record of an event can, because it lists them all again.
    """
    rec_id = record["id"]
    old, ev, kept, stay = stored[-1], dict(raw), [], []
    # Some fields only describe another one. They go when the bundle changes that one.
    changed = {key for key in ("date", "organization_id", "place_id") if key in ev and ev[key] not in ("", old.get(key))}
    stale = {key for of, keys in (("date", OUTSIDE_DATE_KEYS), ("organization_id", ("organization_role",)),
                                  ("place_id", ("address_id", "address_unresolved"))) if of in changed for key in keys}
    for key, value in old.items():
        if key in ("id", "participants", "evidence") or value in _EMPTY or key in stale or (key in ev and ev[key] != ""):
            continue
        if key in ("address_id", "address_unresolved") and any(
                ev.get(k) not in _EMPTY for k in ("address_id", "address_unresolved")):
            continue
        ev[key] = value
        if (key, value) not in (("status", "accepted"), ("date", _EMPTY_DATE), ("date", _normalize_date_field(None))):
            kept.append(key)
    others = _other_sources(stored, rec_id)
    parts = [dict(p) if isinstance(p, dict) else p for p in ev.get("participants") or []]
    for was in old.get("participants") or []:
        if not isinstance(was, dict):
            continue
        now = next((p for p in parts if isinstance(p, dict) and p.get("person_id") == was.get("person_id")
                    and p.get("role") == was.get("role")), None)
        if now is not None:
            for key, value in was.items():
                if value not in _EMPTY and (key not in now or now[key] == ""):
                    now[key] = value
                    kept.append(f"{key} of {was.get('person_id')}")
        elif others:
            parts.append(dict(was))
            kept.append(f"participant {was.get('person_id')}")
            stay.append({"event_id": old.get("id") or ev.get("id"), "person_id": was.get("person_id"), "role": was.get("role"),
                         "records": others, "alone": len(old["participants"]) == 1})
    if "participants" in ev or parts:
        ev["participants"] = parts
    for p in stay:
        p["joined"] = len(parts) > 1
    given = {(e.get("record_id") or rec_id) if e.get("record_id", rec_id) is not None else _UNLINKED for e in ev.get("evidence") or [{}] if isinstance(e, dict)}
    ev["evidence"], _, _ = _merge_evidence(_stored_proofs(stored), ev.get("evidence"), record)
    kept += [r if r == _UNLINKED else f"evidence {r}" for r in others if r not in given]
    return ev, kept, stay


def _stored_proofs(stored: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The evidence of all copies of an event. The last copy counts, for its entries and for their order."""
    proofs: Dict[Any, Dict[str, Any]] = {}
    for copy_ in reversed(stored):
        for e in copy_.get("evidence") or []:
            if isinstance(e, dict):
                proofs.setdefault(e.get("record_id") or json.dumps(e, sort_keys=True), e)
    return list(proofs.values())


def _other_sources(stored: List[Dict[str, Any]], rec_id: str) -> List[str]:
    """What proves a stored event besides this record. Evidence without a record counts too."""
    return sorted({e.get("record_id") or _UNLINKED for e in _stored_proofs(stored)} - {rec_id})


def _removal_hint(p: Dict[str, Any]) -> str:
    """How to take a kept participant out of its event. The last participant of an event can't be removed."""
    if p["alone"]:
        return (f"`person set-role {p['event_id']} {p['person_id']} <other role>`, apply the bundle again, then "
                f"`person remove-participant {p['event_id']} {p['person_id']} --reason \"...\"`")
    return f"`person remove-participant {p['event_id']} {p['person_id']} --role {p['role']} --reason \"...\"`"


def _stored_events(store: CanonicalStore, ids: Set[str], volumes: Dict[str, str]
                   ) -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
    """Every stored copy of these events, with its file. The one in the file its evidence picks comes last."""
    found: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for rel, path, kind in store.iter_canonical_files() if ids else []:
        if kind == "events":
            for eid, event in (read_json(path, {}) or {}).items():
                if eid in ids:
                    found.setdefault(eid, []).append((rel, event))
    cited = {e.get("record_id") for copies in found.values() for _, ev in copies for e in _stored_proofs([ev])}
    volumes.update({rid: vol for rid, vol in _record_volumes(store, cited - set(volumes)).items()})

    def order(copy_: Tuple[str, Dict[str, Any]]) -> Tuple[bool, bool, str]:
        rel, event = copy_
        home = os.path.relpath(store.event_shard_path(event, volumes), store.root).replace("\\", "/")
        return not rel.startswith("data/events/unlinked/"), rel == home, rel

    return {eid: sorted(copies, key=order) for eid, copies in found.items()}


def _record_volumes(store: CanonicalStore, ids: Set[Any]) -> Dict[str, str]:
    """The volumes of stored records."""
    wanted, out = {rid for rid in ids if rid}, {}
    for _, path, kind in store.iter_canonical_files() if wanted else []:
        if kind == "records":
            records = read_json(path, {}) or {}
            for rid in wanted & records.keys():
                if isinstance(records[rid], dict) and records[rid].get("volume_id"):
                    out[rid] = records[rid]["volume_id"]
            wanted -= records.keys()
            if not wanted:
                break
    return out


def _add_to_stored(store: CanonicalStore, bundle: Dict[str, Any], relocate: bool
                   ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, List[str]], List[Dict[str, Any]],
                              List[Dict[str, Any]]]:
    """The bundle as it will be written next to what is stored: (bundle, relationship reports, what events keep,
    participants kept, errors).

    A bundle describes one record. It adds to relationships and events that other records have proved, and never takes
    their proofs away. Relocation has its own rules for events.
    """
    record = bundle["record"]
    rec_id = record["id"]
    out, errors = dict(bundle), []
    reports: Dict[str, Dict[str, Any]] = {}
    rels: Dict[str, Dict[str, Any]] = {}
    volumes = {rec_id: bundle["record"]["volume_id"]} if bundle["record"].get("volume_id") else {}
    loose = []
    for raw in bundle.get("relationships") or []:
        rid = raw.get("id") if isinstance(raw, dict) else None
        if not isinstance(rid, str) or not rid:
            loose.append(raw)
            continue
        stored = rels.get(rid) or (read_json(store.relationship_shard_path(rid), {}) or {}).get(rid)
        if stored is None:
            rel = dict(raw)
            rel["evidence"], added, _ = _merge_evidence([], rel.get("evidence"), record)
            rel.setdefault("status", "accepted")
            rels[rid], reports[rid] = rel, {"id": rid, "action": "created", "evidence_added": added}
            continue
        rels[rid], report, clashes = _merge_relationship(stored, raw, record)
        before = reports.get(rid)
        if before and before["action"] != "unchanged":   # listed twice in this bundle
            report = {**before, **{k: [*before.get(k, []), *v] for k, v in report.items() if isinstance(v, list)}}
        reports[rid] = report
        errors += [{"severity": "hard", "code": "relationship_contradiction",
                    "message": f"Relationship '{rid}' is stored with {field} {stored.get(field)!r}, but the bundle says "
                               f"{raw.get(field)!r}. A bundle adds proofs and can't change that. Leave the field out, or "
                               f"correct it first with `{command} {rid}`."} for field, command in clashes]
    if bundle.get("relationships"):
        out["relationships"] = [*rels.values(), *loose]
    kept: Dict[str, List[str]] = {}
    stay: List[Dict[str, Any]] = []
    events = [ev for ev in bundle.get("events") or []]
    if events:
        ids = {ev.get("id") for ev in events if isinstance(ev, dict) and ev.get("id")}
        copies = _stored_events(store, ids, volumes)
        for n, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue
            if relocate and ev.get("id") in copies and "birth_outcome" not in ev:
                for _, old in copies[ev["id"]]:
                    if old.get("birth_outcome"):
                        ev = events[n] = dict(ev, birth_outcome=old["birth_outcome"])
            if not relocate and ev.get("id") in copies:
                events[n], kept[ev["id"]], more = _merge_event([e for _, e in copies[ev["id"]]], ev, record)
                stay += more
                known = [e for _, e in copies[ev["id"]]]
                if (known[-1].get("birth_outcome") and events[n].get("birth_outcome")
                        and principal(known[-1]) != principal(events[n])):
                    errors.append({"severity": "hard", "code": "invalid_birth_outcome",
                                   "message": f"Clear birth_outcome before changing the principal of {ev['id']}"})
                if ev.get("kind") and ev["kind"] != known[-1].get("kind") and _other_sources(known, rec_id):
                    errors.append({"severity": "hard", "code": "event_contradiction",
                                   "message": f"Event '{ev['id']}' is stored as {known[-1].get('kind')!r}, and another source "
                                              f"proves it, but the bundle says {ev['kind']!r}. Give a new event its own ID, or "
                                              f"correct the stored one first with `event update {ev['id']}`."})
            elif not relocate or not ev.get("evidence"):
                evidence, _, _ = _merge_evidence([], ev.get("evidence"), record)
                events[n] = dict(ev, evidence=evidence)
        for n, event in enumerate(events):
            if isinstance(event, dict) and "birth_outcome" in event and event["birth_outcome"] is None:
                events[n] = {k: v for k, v in event.items() if k != "birth_outcome"}
        out["events"] = events
    return out, list(reports.values()), {eid: names for eid, names in kept.items() if names}, stay, errors


def _relationship_warnings(reports: List[Dict[str, Any]]) -> List[str]:
    out = []
    for r in reports:
        if r["action"] == "updated":
            parts = [f"{what} {', '.join(r[key])}".replace(f"the evidence of {_UNLINKED}", _UNLINKED) for key, what in (
                ("evidence_added", "added the evidence of"), ("evidence_replaced", "corrected the evidence of"),
                ("filled", "added")) if r.get(key)]
            out.append(f"Relationship {r['id']} was already stored: {'; '.join(parts)}. Its other evidence stays."
                       + (f" The relationship is still {r['status']}." if r.get("status") else ""))
        if r.get("kept"):
            out.append(f"Relationship {r['id']} keeps its stored {', '.join(r['kept'])}; the bundle says otherwise. To "
                       f"change it on purpose, use `relationship update {r['id']}`.")
    return out


def _plan_event_relocation(store, record, events_by_shard):
    """Validate the replacement events before any canonical files are written."""
    record_id = record["id"]
    record_path = store.record_shard_path(record["volume_id"])
    stored = read_json(record_path, {}).get(record_id)
    # record apply gives a record without extraction_state "complete"; compare the stored one the same way. The
    # verified mark is not part of the bundle (record verify sets it), and relocation keeps it.
    def unmarked(rec: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in rec.items() if k != "extraction_verified"}

    if stored is not None and "date" in stored:
        stored = dict(stored, date=_normalize_date_field(stored["date"]))
    if stored is None or unmarked(dict(stored, extraction_state=stored.get("extraction_state", "complete"))) != \
            unmarked(record):
        raise ValidationError([{
            "code": "relocation_record_changed",
            "message": f"Relocation requires the unchanged stored record '{record_id}'.",
        }])

    destination = store.event_shard_path({"volume_id": record["volume_id"]})
    replacements = events_by_shard.get(destination, {})
    if set(events_by_shard) - {destination} or any(
        not any(e.get("record_id") == record_id for e in event["evidence"])
        for event in replacements.values()
    ):
        raise ValidationError([{
            "code": "relocation_wrong_volume",
            "message": f"Relocation requires every event to cite record '{record_id}'.",
        }])
    copies = []
    for rel_path, path, kind in store.iter_canonical_files():
        if kind != "events":
            continue
        existing = read_json(path, {})
        ids = sorted(existing.keys() & replacements.keys())
        for event_id in ids:
            old, new = existing[event_id], replacements[event_id]
            # Null notes and other empty values carry no additional information.
            if (
                old.get("kind") != new["kind"]
                or (old.get("birth_outcome") and old["birth_outcome"] != new.get("birth_outcome"))
                or not _retains_claims(old.get("evidence") or [], new["evidence"])
                or not _retains_claims(old.get("participants") or [], new["participants"])
            ):
                raise ValidationError([{
                    "code": "relocation_incomplete_event",
                    "message": f"Relocation would drop evidence or participants, change birth_outcome or change the kind of '{event_id}' in {rel_path}.",
                }])
        if ids and path != destination:
            copies.append((rel_path, path, ids))
    return copies


def apply_record_bundle(
    root: str,
    bundle: Dict[str, Any],
    db_path: Optional[str] = None,
    allow_homonym: bool = False,
    relocate_events: bool = False,
) -> Dict[str, Any]:
    """Validate and apply a bundle, optionally removing older copies of its event IDs."""
    store = CanonicalStore(root)
    target_db = db_path or default_db_path(root)

    with workspace_lock(root):
        if relocate_events:
            if any(bundle.get(key) for key in ("new_persons", "relationships", "exceptions")):
                raise ValidationError([{
                    "code": "relocation_mixed_bundle",
                    "message": "Relocation only accepts an unchanged record and its replacement events.",
                }])
            event_ids = [event.get("id") for event in bundle.get("events") or []]
            if len(event_ids) != len(set(event_ids)):
                raise ValidationError([{
                    "code": "duplicate_event_id",
                    "message": "Relocation requires one complete bundle entry for each event ID.",
                }])
        validate_record_bundle(store, bundle, db_path=target_db, allow_homonym=allow_homonym,
                               relocate_events=relocate_events)
        bundle, _ = _move_outside_dates(bundle)
        bundle, relationship_reports, kept_in_events, stay, _ = _add_to_stored(store, bundle, relocate_events)

        rec = dict(bundle["record"])
        rec["date"] = _normalize_date_field(rec.get("date"))
        if "transcription" in rec:
            rec["transcription"] = _normalize_transcription(rec.get("transcription"))
        rec.setdefault("extraction_state", "complete")
        vol_id = rec["volume_id"]
        rec_id = rec["id"]
        # A new extraction is no longer the one checked by hand, so a re-apply drops the verified mark and says so.
        # Relocation keeps the record unchanged, so it keeps the mark.
        # The mark never comes from the bundle: only record verify sets it.
        old_rec = read_json(store.record_shard_path(vol_id), {}).get(rec_id)
        was_verified = (old_rec or {}).get("extraction_verified")
        old_text = _record_text(old_rec) if old_rec else None
        new_text = _record_text(rec)
        rec.pop("extraction_verified", None)
        verified_cleared = bool(was_verified and not relocate_events)
        if was_verified and relocate_events:
            rec["extraction_verified"] = was_verified

        # An event id already stored is replaced whole, so report what changed. Relocation overwrites or removes
        # every copy in the canonical event files, so it reports each one of those that differs, with its file.
        canonical_events = {rel for rel, _, kind in store.iter_canonical_files() if kind == "events"}
        volumes = {rec_id: vol_id}
        stored_events = _stored_events(store, {e.get("id") for e in bundle.get("events") or []}, volumes)
        replaced: List[Dict[str, Any]] = []
        ev_by_shard: Dict[str, Dict[str, Any]] = {}
        unlinked_copies: Dict[str, List[str]] = {}
        for raw_ev in bundle.get("events") or []:
            ev = dict(raw_ev)
            ev["date"] = _normalize_date_field(ev.get("date"))
            stored_copies = stored_events.get(ev["id"], [])
            ev.setdefault("status", "accepted")
            # A stored event stays in the volume its first record picks, where `check` expects it.
            ep = store.event_shard_path(ev, volumes if stored_copies and not relocate_events else {rec_id: vol_id})
            ep_rel = os.path.relpath(ep, store.root).replace("\\", "/")
            # A copy in unlinked/ is the event from before its record linked it to a volume: it moves, not stays.
            moved = [(rel, old_ev) for rel, old_ev in stored_copies if rel in canonical_events and rel != ep_rel
                     and rel.startswith("data/events/unlinked/")] if not relocate_events else []
            if relocate_events:
                stored_copies = [(rel, old_ev) for rel, old_ev in stored_copies if rel in canonical_events]
            else:
                stored_copies = [c for c in stored_copies if c not in moved][-1:]
            for rel, old_ev in stored_copies + moved:
                changed = sorted(k for k in set(old_ev) | set(ev) if old_ev.get(k) != ev.get(k))
                if changed:
                    shown = relocate_events or (rel, old_ev) in moved
                    replaced.append({"id": ev["id"], "changed": changed, **({"file": rel} if shown else {}),
                                     **({"kept": kept_in_events[ev["id"]]} if ev["id"] in kept_in_events else {})})
            for rel, _ in moved:
                unlinked_copies.setdefault(rel, []).append(ev["id"])
            ev_by_shard.setdefault(ep, {})[ev["id"]] = ev
        copies = _plan_event_relocation(store, rec, ev_by_shard) if relocate_events else [
            (rel, os.path.join(store.root, *rel.split("/")), ids) for rel, ids in sorted(unlinked_copies.items())]

        written_files: Set[str] = set()

        # 1. Write new persons by bucket, each with a readable slug unless the bundle gives one
        con = connect_db(target_db, read_only=True)
        try:
            taken = {row[0] for row in con.execute("SELECT slug FROM persons WHERE slug IS NOT NULL")}
            taken |= {row[0] for row in con.execute("SELECT id FROM persons")}
            taken |= {row[0] for row in con.execute("SELECT legacy_id FROM person_legacy_ids")}
        finally:
            con.close()
        births = _principal_birth_years(bundle.get("events") or [])
        new_list = [_normalize_person_names(np) for np in bundle.get("new_persons") or []]
        taken |= {np["slug"] for np in new_list if np.get("slug")} | {np["id"] for np in new_list}
        for np in new_list:
            if not np.get("slug"):
                slug = person_slug(np, births.get(np["id"]), taken)
                if slug:
                    np["slug"] = slug
                    taken.add(slug)
        by_p_shard: Dict[str, Dict[str, Any]] = {}
        for np in new_list:
            sp = store.person_shard_path(np["id"])
            by_p_shard.setdefault(sp, {})[np["id"]] = np
        for sp, items in by_p_shard.items():
            store.upsert_sharded_dict(sp, items)
            written_files.add(os.path.relpath(sp, store.root).replace("\\", "/"))

        # 2. Write record into its volume shard
        rec_path = store.record_shard_path(vol_id)
        store.upsert_sharded_dict(rec_path, {rec_id: rec})
        written_files.add(os.path.relpath(rec_path, store.root).replace("\\", "/"))

        # 3. Write events into volume shard
        for ep, items in ev_by_shard.items():
            store.upsert_sharded_dict(ep, items)
            written_files.add(os.path.relpath(ep, store.root).replace("\\", "/"))

        for rel_path, path, event_ids in copies:
            store.delete_from_sharded_dict(path, event_ids)
            written_files.add(rel_path)

        # 4. Write relationships by bucket
        rel_by_shard: Dict[str, Dict[str, Any]] = {}
        unchanged = {r["id"] for r in relationship_reports if r["action"] == "unchanged"}
        for rel in bundle.get("relationships") or []:
            if rel["id"] not in unchanged:
                rel_by_shard.setdefault(store.relationship_shard_path(rel["id"]), {})[rel["id"]] = rel
        for rp, items in rel_by_shard.items():
            store.upsert_sharded_dict(rp, items)
            written_files.add(os.path.relpath(rp, store.root).replace("\\", "/"))

        # 5. Append any confirmed exceptions
        if bundle.get("exceptions"):
            ex_path = store.exceptions_path()
            existing_ex = read_json(ex_path, [])
            if isinstance(existing_ex, dict):
                existing_ex = list(existing_ex.values())
            by_ex_id = {x["id"]: x for x in existing_ex}
            for ex in bundle["exceptions"]:
                ex_copy = {**by_ex_id.get(ex["id"], {}), **{k: v for k, v in ex.items() if v not in _EMPTY}}
                ex_copy.setdefault("record_id", rec_id)
                ex_copy.setdefault("approved_at", datetime.date.today().isoformat())
                by_ex_id[ex_copy["id"]] = ex_copy
            write_json_atomic(ex_path, [by_ex_id[k] for k in sorted(by_ex_id)])
            written_files.add(os.path.relpath(ex_path, store.root).replace("\\", "/"))

        # 6. Incrementally sync SQLite & refresh reasoner
        # A retry may find no copies left to remove but still need to reload the retained shard.
        sync_res = sync_db(root, db_path=target_db, force=relocate_events or bool(unlinked_copies), refresh=True)
        con = connect_db(target_db, read_only=False)
        try:
            proj = store.load_project()
            ont = load_ontology(proj.get("adapters") or ("cz", "fr"))
            stale_warnings = (stale_copy_warnings(con, rec_id, record_person_ids(con, rec_id), old_text, new_text)
                              if old_text is not None and old_text != new_text else [])
            # Collect affected URLs
            touched_pids: Set[str] = {np["id"] for np in (bundle.get("new_persons") or [])}
            for ev in bundle.get("events") or []:
                for part in ev.get("participants") or []:
                    touched_pids.add(part["person_id"])
            form_warnings = new_form_warnings(con, ont, rec_id, touched_pids)
            urls: List[str] = []
            url_pol = proj.get("url_policy") or {}
            urls.append(f"{url_pol.get('record_prefix', '/zapis/')}{rec_id}/")
            for pid in sorted(touched_pids):
                row = con.execute("SELECT profile_url FROM person_computed WHERE person_id=?", (pid,)).fetchone()
                if row and row["profile_url"]:
                    urls.append(row["profile_url"])
        finally:
            con.close()

        stored_exc = read_json(store.exceptions_path(), [])
        stored_exc = list(stored_exc.values()) if isinstance(stored_exc, dict) else stored_exc
        all_exc = [*stored_exc, *(bundle.get("exceptions") or [])]
        warnings = extraction_warnings(bundle, rec, ont, all_exc)
        if verified_cleared:
            warnings.append(f"Record {rec_id} was marked verified on {was_verified}; re-applying its bundle cleared "
                            f"the mark. Check the new extraction against the scan and run record verify {rec_id} "
                            "again.")
        warnings += coverage_warnings(bundle, rec, ont,
                                      lambda pid: read_json(store.person_shard_path(pid), {}).get(pid), all_exc)
        volume = read_json(store.volumes_path(), {}).get(rec.get("volume_id")) or {}
        if volume.get("portal") != "family" and rec.get("kind") != "page_text":
            warnings += address_warnings(bundle, rec, read_json(store.addresses_path(), {}), ont, all_exc,
                                         read_json(store.places_path(), {}))
        warnings += [f"Replaced existing event {r['id']}{' in ' + r['file'] if r.get('file') else ''}; changed: {', '.join(r['changed'])}. "
                     + (f"Kept what the bundle leaves out: {', '.join(r['kept'])}. " if r.get("kept") else "")
                     + "Check the changed fields (to change one event, use person correct-event or "
                     "person add-participant)." for r in replaced]
        warnings += [f"{p['person_id']} stays in event {p['event_id']} as {p['role']}, though the bundle leaves them out: "
                     f"{', '.join(p['records'])} also proves this event. If the person was misread, use {_removal_hint(dict(p, alone=p['alone'] and not p['joined']))}."
                     for p in stay]
        warnings += _relationship_warnings(relationship_reports)
        warnings += stale_warnings
        warnings += form_warnings
        return {
            "record_id": rec_id,
            "written_files": sorted(written_files),
            "sync": sync_res,
            "affected_urls": urls,
            "replaced_events": replaced,
            "relationships": relationship_reports,
            "kept_participants": [{k: p[k] for k in ("event_id", "person_id", "role")} for p in stay],
            "warnings": warnings,
        }


def _validate_search_log(con, row, outcome):
    persons = row.get('persons', [])
    if not isinstance(persons, list) or any(not isinstance(p, dict) for p in persons):
        raise ValueError('persons must be a list of objects')
    if any(not isinstance(p.get('id'), str) for p in persons):
        raise ValueError('each person needs a string ID')
    if outcome and outcome not in OUTCOMES:
        raise ValueError('unknown research outcome')
    validate_coverage(row)
    if 'census' in row:
        from .coverage import check_census
        row['census'] = check_census(con, row)
    for person in persons:
        if person.get('role') not in ('searched', 'mentioned') or person.get('how') not in ('id', 'name'):
            raise ValueError(f"person {person.get('id')!r} has role {person.get('role')!r} and how "
                             f"{person.get('how')!r}; role must be 'searched' or 'mentioned' and how "
                             "'id' or 'name'")
    searched = any(p.get('role') == 'searched' for p in persons)
    if (outcome or searched or row.get('kind') == 'search') and (not outcome or not searched):
        if not outcome:
            raise ValueError("a search needs an outcome: add --outcome with one of "
                             + ", ".join(sorted(OUTCOMES)) + ". A note that searched nobody needs neither.")
        hint = str(persons[0].get('id')) if persons else '<person_id>'
        listed = ", ".join(f"{p.get('id')} ({p.get('role')})" for p in persons)
        raise ValueError(f"outcome {outcome!r} needs at least one person with role 'searched': add "
                         f"--person {hint}:searched, or give that person \"role\": \"searched\" in persons."
                         + (f" Listed now: {listed}." if listed else ""))
    for person in persons:
        if not con.execute('SELECT 1 FROM persons WHERE id=?', (person.get('id'),)).fetchone():
            pid = str(person.get('id'))
            base = pid.rsplit(":", 1)[0] if ":" in pid else ""
            known = base and con.execute('SELECT 1 FROM persons WHERE id=?', (base,)).fetchone()
            hint = (f" {base} is a person; the text after ':' must be ':searched' or ':mentioned'."
                    if known else "")
            raise ValueError('unknown person ID: ' + pid + hint)


def append_search_log(root: str, entry: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Append a structured research log entry into data/log/YYYY-MM.jsonl and sync SQLite."""
    store = CanonicalStore(root)
    log_date = entry.get("date") or datetime.date.today().isoformat()
    ym = log_date[:7] if len(log_date) >= 7 and log_date[4] == "-" else datetime.date.today().strftime("%Y-%m")
    row = dict(entry)
    row["date"] = log_date
    row.setdefault("persons", [])
    row.setdefault("outcome", "unspecified")
    if "log_target" in row:
        raise ValueError("log_target is reserved for log fix and cancel")
    unknown = set(row) - LOG_FIELDS
    if unknown:
        raise ValueError("unknown log field: " + ", ".join(sorted(unknown)))
    if not row.get("id"):
        row["id"] = f"log_{datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%S%f')}"
    with workspace_lock(root):
        sync_db(root, db_path=db_path)
        con = connect_db(db_path or default_db_path(root), read_only=True)
        try:
            _validate_search_log(con, row, entry.get('outcome'))
            if row['id'] in log_history(root, row.get('same_attempt'))[1]:
                raise ValueError('log ID already exists: ' + str(row['id']))
            if row.get('same_attempt'):
                target = con.execute('SELECT id, same_attempt FROM search_log WHERE id=?',
                                     (row['same_attempt'],)).fetchone()
                if not target:
                    raise ValueError('unknown same_attempt: ' + str(row['same_attempt']))
                # Point at the chain's root so COALESCE(same_attempt, id) counts one attempt.
                row['same_attempt'] = target[1] or target[0]
        finally:
            con.close()
        path = store.log_month_path(ym)
        append_jsonl(path, row)
        sync_res = sync_db(root, db_path=db_path)
    return {"id": row["id"], "file": os.path.relpath(path, store.root).replace("\\", "/"), "sync": sync_res}


def show_search_log(root, log_id):
    entries, _ = log_history(root, log_id)
    if log_id not in entries:
        raise ValueError(f"unknown log ID: {log_id}")
    return entries[log_id]


def _corrected_log(con, current, patch):
    if not isinstance(patch, dict) or not patch:
        raise ValueError("log fix needs a nonempty JSON object")
    strings = {"date", "text", "title", "volume_id", "scans", "result", "outcome"}
    unknown = set(patch) - strings - {"persons", "person_ids", "record_ids", "coverage", "census", "matches_complete"}
    if unknown:
        raise ValueError("unknown log field: " + ", ".join(sorted(unknown)))
    if isinstance(patch.get("census"), dict):
        from .coverage import CENSUS_FIELDS
        if set(patch["census"]) - set(CENSUS_FIELDS):
            raise ValueError("unknown census field")
        # Save the resolved field so replay also preserves explicit removals.
        patch = dict(patch, census=apply_log_patch(current.get("census") or {}, patch["census"]))
    row = apply_log_patch(current, patch)
    for key in strings & patch.keys() & row.keys():
        if not isinstance(row[key], str):
            raise ValueError(f"{key} must be a string")
    if "date" in patch:
        datetime.date.fromisoformat(row.get("date", ""))
    if "matches_complete" in row and not isinstance(row["matches_complete"], bool):
        raise ValueError("matches_complete must be boolean")
    if row.get("volume_id") is not None and not con.execute("SELECT 1 FROM volumes WHERE id=?", (row["volume_id"],)).fetchone():
        raise ValueError("unknown volume ID")
    for key, table in (("person_ids", "persons"), ("record_ids", "records")):
        ids = row.get(key, [])
        if not isinstance(ids, list) or any(not isinstance(i, str) or not con.execute(
                f"SELECT 1 FROM {table} WHERE id=?", (i,)).fetchone() for i in ids):
            raise ValueError(f"invalid {key}")
    persons = row.get("persons", [])
    if not isinstance(persons, list) or any(not isinstance(p, dict) or set(p) - {"id", "role", "how"}
                                            for p in persons):
        raise ValueError("persons must list objects with id, role and how")
    outcome = row.get("outcome")
    if outcome == "unspecified" and not any(p.get("role") == "searched" for p in persons):
        outcome = None  # log add stores this default on notes
    _validate_search_log(con, row, outcome)
    return row


def change_search_log(root, log_id, patch, *, reason, dry_run=False, db_path=None):
    """Append a correction, or cancel with patch=None. The original ID remains reserved."""
    if not (reason or "").strip():
        raise ValueError("a reason is required")
    with workspace_lock(root):
        entry = show_search_log(root, log_id)
        current = entry["current"]
        if current is None:
            raise ValueError(f"log {log_id} was already cancelled")
        if (current.get("kind") not in (None, "search", "note")
                or log_id.startswith(("fs_sync_", "fs_profile_search_"))):
            raise ValueError(f"cannot change audit log {log_id}")
        today = datetime.date.today().isoformat()
        path = CanonicalStore(root).log_month_path(today[:7])
        change = {"id": "log_" + uuid.uuid4().hex, "log_target": log_id, "revision": len(entry["history"]) + 1,
                  "kind": "log_cancel" if patch is None else "log_fix", "date": today, "reason": reason.strip()}
        if patch is not None:
            sync_db(root, db_path=db_path)
            con = connect_db(db_path or default_db_path(root), read_only=True)
            try:
                updated = _corrected_log(con, current, patch)
            finally:
                con.close()
            change["patch"] = {key: updated.get(key) for key in patch if current.get(key) != updated.get(key)}
            if not change["patch"]:
                raise ValueError("log fix would change nothing")
        result = {"id": log_id, "action": change["kind"], "fields": sorted(change.get("patch", {})),
                  "files": [f"data/log/{today[:7]}.jsonl"], "dry_run": dry_run}
        if not dry_run:
            append_jsonl(path, change)
            result["sync"] = sync_db(root, db_path=db_path)
        return result
