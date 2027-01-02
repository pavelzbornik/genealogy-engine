"""Dual-read vocabulary helpers mapping English data-contract keys/values to canonical internal forms.

Existing Czech workspaces keep storing Czech vocabulary until migrated; new or migrated data may use
clean English equivalents. Helpers here accept both spellings while preferring the English key when
both appear in the same object.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

# ---- Research tracker ----

RESEARCH_STATUS_TO_CS = {
    "open": "otevreno",
    "otevrene": "otevreno",
    "to_verify": "k_provereni",
    "in_progress": "probiha",
    "waiting": "cekame",
    "closed": "uzavreno",
    "exhausted": "vycerpano",
}

VALID_RESEARCH_STATUSES = frozenset({
    "otevreno", "otevrene", "k_provereni", "probiha", "cekame", "uzavreno",
    "open", "to_verify", "in_progress", "waiting", "closed",
})

CLOSURE_REASON_TO_CS = {
    "resolved": "vyreseno",
    "ruled_out": "vyloucena",
    "exhausted": "vycerpano",
    "deferred": "odlozeno",
}

CANONICAL_CLOSURE_REASONS = frozenset({"vyreseno", "vyloucena", "vycerpano", "odlozeno"})

RESEARCH_EVENT_KIND_TO_CS = {
    "next_step": "dalsi_krok",
    "closure": "uzavreni",
    "draft": "koncept",
    "sent": "odeslani",
    "reply": "odpoved",
    "created": "zalozeni",
    "request_closed": "konec_zadosti",
    "attempt": "pokus",
    "source_exhausted": "vycerpano_u_zdroje",
    "reopened": "znovuotevreni",
}

CANONICAL_RESEARCH_EVENT_KINDS = frozenset({
    "zalozeni", "koncept", "odeslani", "odpoved", "konec_zadosti",
    "pokus", "vycerpano_u_zdroje", "uzavreni", "znovuotevreni", "dalsi_krok",
})

RESEARCH_EVENT_KINDS = CANONICAL_RESEARCH_EVENT_KINDS | frozenset(RESEARCH_EVENT_KIND_TO_CS)

REQUEST_RESULT_TO_CS = {
    "fulfilled": "vyrizeno",
    "rejected": "zamitnuto",
    "no_reply": "bez_odpovedi",
    "cancelled": "zruseno",
}

CANONICAL_REQUEST_RESULTS = ("vyrizeno", "zamitnuto", "bez_odpovedi", "zruseno")

REQUEST_STATUS_TO_CS = {
    **REQUEST_RESULT_TO_CS,
    "draft": "koncept",
    "sent": "odeslano",
    "reply": "odpoved",
}

SOURCE_KIND_TO_CS = {
    "archive": "archiv",
    "register": "matrika",
    "foreign": "zahranicni",
    "researcher": "badatel",
    "other": "ostatni",
}

# ---- project.json historical_events ----

HISTORICAL_EVENT_KIND_TO_CS = {
    "war": "valka",
    "plague": "mor",
    "epidemic": "nemoc",
    "disease": "nemoc",
    "famine": "hlad",
    "law": "pravo",
    "land": "puda",
    "school": "skola",
    "transport": "doprava",
    "state": "stat",
    "industry": "prumysl",
    "crisis": "kriz",
    "general": "obecne",
}

# ---- Address precision ----

ADDRESS_PRECISION_TO_CS = {
    "municipality": "obec",
    "address": "adresa",
    "approximate": "priblizne",
    "exact": "presne",
    "cadastre": "katastr",
}

# ---- Side cards & record IDs ----

SIDE_MATCH_TO_CS = {
    "own": "vlastni",
    "group": "skupina",
    "vytvoreno": "vlastni",
}

CENSUS_KEY_RE = re.compile(r"_(?:scitani|census)_(\d{4})(?:_|$)")
CENSUS_MARKER_RE = re.compile(r"_(?:scitani|census)_")
DEATH_RECORD_TOKENS = frozenset({"umrti", "death", "burial"})
MARRIAGE_RECORD_TOKENS = frozenset({"snatek", "marriage"})
BAPTISM_RECORD_TOKENS = frozenset({"krest", "baptism"})


def canonical_research_status(value: Any) -> Any:
    if isinstance(value, str):
        return RESEARCH_STATUS_TO_CS.get(value, value)
    return value


def is_closed_research_status(value: Any) -> bool:
    return canonical_research_status(value) == "uzavreno"


def canonical_closure_reason(value: Any) -> Any:
    if isinstance(value, str):
        return CLOSURE_REASON_TO_CS.get(value, value)
    return value


def canonical_research_event_kind(value: Any) -> Any:
    if isinstance(value, str):
        return RESEARCH_EVENT_KIND_TO_CS.get(value, value)
    return value


def canonical_request_result(value: Any) -> Any:
    if isinstance(value, str):
        return REQUEST_RESULT_TO_CS.get(value, value)
    return value


def canonical_request_status(value: Any) -> Any:
    if isinstance(value, str):
        return REQUEST_STATUS_TO_CS.get(value, value)
    return value


def canonical_source_kind(value: Any) -> Any:
    if isinstance(value, str):
        return SOURCE_KIND_TO_CS.get(value, value)
    return value


def canonical_historical_event_kind(value: Any) -> Any:
    if isinstance(value, str):
        return HISTORICAL_EVENT_KIND_TO_CS.get(value, value)
    return value


def canonical_address_precision(value: Any) -> Any:
    if isinstance(value, str):
        return ADDRESS_PRECISION_TO_CS.get(value, value)
    return value


def canonical_side_match(value: Any) -> Any:
    if isinstance(value, str):
        return SIDE_MATCH_TO_CS.get(value, value)
    return value


def read_field(mapping: Mapping[str, Any], en_key: str, cs_key: str, default: Any = None) -> Any:
    """Return English key when present and not None, else legacy Czech key, else default."""
    if en_key in mapping and mapping[en_key] is not None:
        return mapping[en_key]
    if cs_key in mapping and mapping[cs_key] is not None:
        return mapping[cs_key]
    return default


def read_text_field(mapping: Mapping[str, Any], en_key: str, cs_key: str, default: str = "") -> str:
    """Return non-empty English string field when present, else Czech string field, else default."""
    en_val = mapping.get(en_key)
    if isinstance(en_val, str) and en_val:
        return en_val
    cs_val = mapping.get(cs_key)
    if isinstance(cs_val, str) and cs_val:
        return cs_val
    return default
