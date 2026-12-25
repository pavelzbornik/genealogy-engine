"""Structured election party, nomination, and candidate-list formatting.

Canonical election records keep their stored title, summary, and candidacy event
detail neutral (place, year, occupation, mandate). Party membership, party
nomination, and candidate list names live in `record.extra.election_party` so
`living_policy.sensitive_organizations.party = "hide"` can strip all party and
list facts for living people while keeping the candidacy itself intact.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

_VALID_AFFILIATIONS = frozenset({"member", "nominated", "independent_list"})
_TRAILING_PAREN_RE = re.compile(r"\s*(\([^()]+\))\s*$")
_PORTAL_HINT_RE = re.compile(r"\s+(Na portálu volby\.gov\.cz\b|Na stránce vyhledejte\b)")


def _clean_str(val: Any) -> Optional[str]:
    if not isinstance(val, str):
        return None
    s = re.sub(r"\s+", " ", val).strip()
    return s or None


def _clean_int(val: Any) -> Optional[int]:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            return int(s)
        except ValueError:
            return None
    return None


def extract_election_party(extra_or_json: Any) -> Optional[Dict[str, Any]]:
    """Parse and validate `extra.election_party` from a dict or JSON string."""
    extra = extra_or_json
    if isinstance(extra, str):
        try:
            extra = json.loads(extra or "{}")
        except (TypeError, ValueError):
            return None
    if not isinstance(extra, dict):
        return None
    raw = extra.get("election_party")
    if not isinstance(raw, dict):
        return None
    list_name = _clean_str(raw.get("list_name"))
    affiliation = str(raw.get("affiliation") or "").strip().lower()
    if not list_name or affiliation not in _VALID_AFFILIATIONS:
        return None
    title_list_label = _clean_str(raw.get("title_list_label")) or list_name
    party_name = _clean_str(raw.get("party_name"))
    nomination_name = _clean_str(raw.get("nomination_name"))
    party_code = _clean_int(raw.get("party_code"))
    nomination_code = _clean_int(raw.get("nomination_code"))
    election_year = _clean_int(raw.get("election_year"))
    sex = str(raw.get("sex") or "").strip().upper()
    if sex not in ("M", "F"):
        sex = ""
    return {
        "list_name": list_name,
        "title_list_label": title_list_label,
        "party_code": party_code,
        "party_name": party_name,
        "nomination_code": nomination_code,
        "nomination_name": nomination_name,
        "affiliation": affiliation,
        "no_party_affiliation": raw.get("no_party_affiliation") is True,
        "election_year": election_year,
        "sex": sex,
    }


def _truncate_label(label: str, max_chars: int) -> str:
    if max_chars <= 1:
        return "…"
    if len(label) <= max_chars:
        return label
    cut = label[: max_chars - 1].rstrip(" ,;-–")
    if " " in cut and len(cut) > 12:
        word_cut = cut.rsplit(" ", 1)[0].rstrip(" ,;-–")
        if len(word_cut) >= 8:
            cut = word_cut
    return cut + "…"


def format_election_party_title(base_title: str, ep: Optional[Dict[str, Any]], max_len: int = 110) -> str:
    """Insert the candidate LIST label into an election record title (never the member's party)."""
    base = str(base_title or "").strip()
    if not base or not ep:
        return base
    label = _clean_str(ep.get("title_list_label")) or _clean_str(ep.get("list_name"))
    if not label:
        return base
    if label.lower() in base.lower():
        return base
    m = _TRAILING_PAREN_RE.search(base)
    if m:
        prefix = base[: m.start()].rstrip(", ")
        suffix = " " + m.group(1)
        budget = max_len - len(prefix) - len(", ") - len(suffix)
        if budget >= 8:
            return f"{prefix}, {_truncate_label(label, budget)}{suffix}"
        return base
    budget = max_len - len(base) - len(", ")
    if budget >= 8:
        return f"{base}, {_truncate_label(label, budget)}"
    return base


def _clause_body(ep: Dict[str, Any], *, include_independent_no_party: bool) -> str:
    list_name = ep["list_name"]
    aff = ep["affiliation"]
    is_fem = ep.get("sex") == "F"
    yr = ep.get("election_year")
    yr_prefix = f"v roce {yr} " if yr is not None else ""
    no_party = ep.get("no_party_affiliation") is True
    if aff == "member" and ep.get("party_name"):
        role = "členka" if is_fem else "člen"
        return f"na kandidátce: {list_name}; {yr_prefix}{role}: {ep['party_name']}"
    if aff == "nominated" and ep.get("nomination_name"):
        role = "navržena" if is_fem else "navržen"
        tail = ", bez politické příslušnosti" if no_party else ""
        return f"na kandidátce: {list_name}; {yr_prefix}{role}: {ep['nomination_name']}{tail}"
    if include_independent_no_party and no_party:
        return f"na kandidátce: {list_name} (bez politické příslušnosti)"
    return f"na kandidátce: {list_name}"


def format_election_party_summary(base_summary: str, ep: Optional[Dict[str, Any]]) -> str:
    """Insert the election party/list sentence into a record summary (before any portal search hint)."""
    base = str(base_summary or "").strip()
    if not ep:
        return base
    body = _clause_body(ep, include_independent_no_party=True)
    sentence = body[0].upper() + body[1:] + "."
    if sentence in base:
        return base
    if not base:
        return sentence
    m = _PORTAL_HINT_RE.search(base)
    if m:
        before = base[: m.start()].rstrip()
        after = base[m.start():].lstrip()
        sep = "" if before.endswith(".") else "."
        return f"{before}{sep} {sentence} {after}"
    sep = "" if base.endswith(".") else "."
    return f"{base}{sep} {sentence}"


def format_election_party_event_detail(base_detail: str, ep: Optional[Dict[str, Any]]) -> str:
    """Append the election party/list clause to a candidacy event detail line."""
    base = str(base_detail or "").strip()
    if not ep:
        return base
    clause = _clause_body(ep, include_independent_no_party=False)
    if clause in base:
        return base
    if not base:
        return clause
    return f"{base}, {clause}"
