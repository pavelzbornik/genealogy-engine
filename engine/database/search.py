"""Full-text queries on the private search index and folding shared with indexing."""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

# Let unicode61 remove accents, preserving letters that ASCII encoding would drop.
_SEARCH_LETTERS = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "ß": "ss", "ẞ": "SS"})


def fold_search(text):
    return (text or "").translate(_SEARCH_LETTERS)


_FTS_UNSAFE_RE = re.compile(r"[^\w*]")
_FTS_TOKEN_RE = re.compile(r'"[^"]*"|\S+')


def _sanitize_fts_query(folded: str) -> str:
    """Escape FTS5 operator characters (such as `-` in IDs like `voda-vojtech`) without breaking phrases or prefixes."""
    out: List[str] = []
    for m in _FTS_TOKEN_RE.finditer(folded):
        tok = m.group(0)
        if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
            out.append(tok)
        elif tok in ("AND", "OR", "NOT"):
            out.append(tok)
        elif _FTS_UNSAFE_RE.search(tok):
            escaped = tok.replace('"', '""')
            out.append(f'"{escaped}"')
        else:
            out.append(tok)
    return " ".join(out)


_ELISION_RE = re.compile(r"^(?:qu|[cdjlmnst])['’](?=\w)")
# Words too common to find an entry by, folded as `fold_search(...).lower()` leaves them.
_COMMON_WORDS = frozenset(
    "a about an and are as at by did do for from had has have in is it of on or that the their to was we were what "
    "when where which who with "
    "au aux avec ce ces dans de des du elle en est et il la le les leur ou où par pour qui sa ses son sur un une "
    "aby ale asi co do i je jeho její jen k ke kde kdo na nebo o od po pro při s se si u v ve z za ze že "
    "am auf aus bei das dem den der die ein eine einer im ist mit oder und vom von war wer wo zu zum zur "
    "al che con da dei del della di e gli il nel nella per una uno "
    "ad cum et ex".split())


def _any_word_query(folded: str) -> str:
    """The query's words joined by OR, without the common ones; empty when fewer than two words were asked for.
    Phrases, dates and IDs stay whole."""
    tokens = _FTS_TOKEN_RE.findall(folded)
    words = [_ELISION_RE.sub("", tok).strip(".,;:!?()") for tok in tokens]
    words = [w for w in words if re.search(r"\w", w) and w not in _COMMON_WORDS]
    if len(tokens) < 2:
        return ""
    return " OR ".join(dict.fromkeys(_sanitize_fts_query(w) for w in words))


def _original_snippet(snippet, body, original):
    # Locate FTS5's window, then carry its highlight markers over the original letters.
    if original:
        plain = snippet.translate({1: None, 2: None, 3: None})
        start = body.find(plain)
        if start >= 0:
            pos = 0
            letters = {}
            for letter in original:
                if pos >= start + len(plain):
                    break
                if pos >= start:
                    letters[pos] = letter
                pos += 2 if letter in "ßẞ" else 1
            offsets = iter(range(start, start + len(plain)))
            snippet = "".join(c if c in "\x01\x02\x03" else letters.get(next(offsets), "") for c in snippet)
    return snippet.translate({1: "[", 2: "]", 3: "…"})


_SEARCH_PAGE = 20


def _mix_search_types(rows: List[sqlite3.Row]) -> List[sqlite3.Row]:
    """Give each type up to two places before repeats, within the first page by rank."""
    counts = Counter()
    first, rest = [], []
    for row in rows[:_SEARCH_PAGE]:
        kind = row["entity_type"]
        counts[kind] += 1
        if counts[kind] <= 2:
            first.append(row)
        else:
            rest.append(row)
    return first + rest + rows[_SEARCH_PAGE:]


def fts_search(con: sqlite3.Connection, query: str, entity_type: Optional[str] = None, limit: int = _SEARCH_PAGE) -> List[Dict[str, Any]]:
    """Diacritic-insensitive fulltext search across persons, records, log, stories, and research.

    Include marked partial matches when nothing matches in full. Without a type
    filter, also show them after stories if only stories contain every word."""
    folded = fold_search(query).lower().strip()
    if not folded or limit == 0:
        return []
    safe_query = _sanitize_fts_query(folded)
    sql = (
        """SELECT entity_type, entity_id, title, original, CASE WHEN original IS NOT NULL THEN body END AS body,
                  snippet(search_fts, 4, char(1), char(2), char(3), 20) AS snippet
           FROM search_fts WHERE search_fts MATCH ?"""
    )

    def rows(match: str, count: int, *, skip_stories: bool = False) -> List[sqlite3.Row]:
        query_sql = sql
        params = [match]
        if entity_type:
            query_sql += " AND entity_type = ?"
            params.append(entity_type)
        elif skip_stories:
            query_sql += " AND entity_type != 'story'"
        return con.execute(query_sql + " ORDER BY rank LIMIT ?", (*params, count)).fetchall()

    try:
        results = [dict(r) for r in rows(safe_query, limit)]
    except sqlite3.OperationalError:
        results = [dict(r) for r in rows('"' + folded.replace('"', '""') + '"', limit)]
    # A long story can contain all the words in unrelated passages.
    remaining = limit - len(results) if limit >= 0 else None
    stories_only = not entity_type and all(r["entity_type"] == "story" for r in results)
    if remaining != 0 and (not results or stories_only):
        any_word = _any_word_query(folded)
        if any_word:
            # Use the same candidate page for short limits so -n 5 is a prefix of -n 20.
            count = limit if entity_type or limit < 0 else max(_SEARCH_PAGE, limit)
            try:
                partial = rows(any_word, count, skip_stories=bool(results))
            except sqlite3.OperationalError:
                partial = []
            if not entity_type:
                partial = _mix_search_types(partial)
            results.extend(dict(r, match="any_word") for r in partial[:remaining])
    for hit in results:
        hit["snippet"] = _original_snippet(hit["snippet"], hit.pop("body"), hit.pop("original"))
    person_ids = [r["entity_id"] for r in results if r.get("entity_type") == "person"]
    if person_ids:
        placeholders = ",".join("?" for _ in person_ids)
        p_meta: Dict[str, Tuple[Optional[str], Dict[str, Any]]] = {}
        for prow in con.execute(
            f"SELECT id, familysearch_id, external_ids_json FROM persons WHERE id IN ({placeholders})",
            person_ids,
        ):
            try:
                ext = json.loads(prow["external_ids_json"] or "{}")
            except (ValueError, TypeError):
                ext = {}
            p_meta[prow["id"]] = (prow["familysearch_id"], ext if isinstance(ext, dict) else {})
        for hit in results:
            if hit.get("entity_type") == "person" and hit["entity_id"] in p_meta:
                fs_id, ext = p_meta[hit["entity_id"]]
                hit["familysearch_id"] = fs_id
                hit["external_ids"] = ext
    return results
