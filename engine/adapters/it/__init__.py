"""Italian genealogy archive adapters (Portale Archivi Nazionali holdings, finding-aid search, name and date helpers)."""
from __future__ import annotations

from .inventory import fetch_document, load_pages, search_pages
from .names import GIVEN_NAMES, birth_window, given_name_variants
from .san import access_kind, format_holdings, holdings, parse_children, parse_detail_text, parse_search

__all__ = [
    "GIVEN_NAMES",
    "access_kind",
    "birth_window",
    "fetch_document",
    "format_holdings",
    "given_name_variants",
    "holdings",
    "load_pages",
    "parse_children",
    "parse_detail_text",
    "parse_search",
    "search_pages",
]
