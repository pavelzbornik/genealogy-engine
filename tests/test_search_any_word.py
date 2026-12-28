"""`search` falls back to entries with any of the words when no entry has them all (made-up texts)."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import SCHEMA_SQL, fts_search


@pytest.fixture
def con():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    for kind, key, body in [
        ("record", "mill", "The miller of Oakford buried his wife"),
        ("record", "forge", "The blacksmith of Oakford and the parish of the hill"),
        ("record", "letter", "Une lettre des archives de Valmont"),
        ("log", "note", "Miller not found in Oakford, films 03 and 04"),
    ]:
        con.execute("INSERT INTO search_fts VALUES (?,?,'',?,?,NULL,'')", (kind, key, key, body))
    yield con
    con.close()


def _ids(hits):
    return [h["entity_id"] for h in hits]


def test_entries_with_every_word_come_alone_and_unmarked(con):
    hits = fts_search(con, "miller oakford")
    assert sorted(_ids(hits)) == ["mill", "note"]
    assert all("match" not in h for h in hits)


def test_no_entry_with_every_word_gives_marked_entries_with_any(con):
    hits = fts_search(con, "miller drowned oakford", entity_type="record")
    assert _ids(hits) == ["mill", "forge"]  # the entry with more of the words first
    assert {h["match"] for h in hits} == {"any_word"}
    assert len(fts_search(con, "miller drowned oakford", limit=1)) == 1


def test_common_words_do_not_match_by_themselves(con):
    assert _ids(fts_search(con, "who was the miller of Brill", entity_type="record")) == ["mill"]
    assert fts_search(con, "what of the") == []


def test_elided_articles_leave_the_word(con):
    assert _ids(fts_search(con, "portails d'archives")) == ["letter"]
    assert _ids(fts_search(con, "portails d’archives")) == ["letter"]


def test_phrases_dates_and_ids_are_not_taken_apart(con):
    assert fts_search(con, "1850-03-04") == []
    assert fts_search(con, "film-03 unknown") == []
    assert fts_search(con, '"oakford miller" unknown') == []
    assert _ids(fts_search(con, '"miller of oakford" unknown')) == ["mill"]


def test_a_single_missing_word_still_finds_nothing(con):
    assert fts_search(con, "Zeppelin") == []
