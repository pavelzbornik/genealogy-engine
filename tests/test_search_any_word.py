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


def test_story_alone_does_not_hide_other_types(con):
    con.executemany("INSERT INTO search_fts VALUES ('story',?,'','',?,NULL,'')", [
        ("chronicle", "The miller travelled to Brill"),
        ("tale", "A miller"),
    ])
    query = "miller Brill"
    hits = fts_search(con, query)
    assert _ids(hits) == ["chronicle", "mill", "note"]
    assert "match" not in hits[0]
    assert [h["match"] for h in hits[1:]] == ["any_word", "any_word"]
    assert fts_search(con, query, limit=2) == hits[:2]
    assert fts_search(con, query, limit=1) == hits[:1]
    assert fts_search(con, query, limit=0) == []
    assert fts_search(con, query, limit=-1) == hits
    assert fts_search(con, query, "story") == hits[:1]
    assert _ids(fts_search(con, "miller of oakford")) == ["mill"]
    assert _ids(fts_search(con, "miller oakford")) == ["mill", "note"]


def test_partial_results_mix_types_before_filling_by_rank(con):
    con.executemany("INSERT INTO search_fts VALUES ('person',?,'','','miller oakford',NULL,'')",
                    [(str(i),) for i in range(12)])
    query = "miller oakford missing"
    people = fts_search(con, query, "person")
    hits = fts_search(con, query)
    assert _ids(hits[:5]) == _ids(people[:2]) + ["mill", "note", "forge"]
    assert [h for h in hits if h["entity_type"] == "person"] == people
    assert len(hits) == 15
    assert fts_search(con, query, limit=4) == hits[:4]
    assert fts_search(con, query, limit=0) == []
    assert fts_search(con, query, limit=-1) == hits
    assert _ids(fts_search(con, "miller oakford", limit=4)) == _ids(people[:4])


def test_mixing_stops_at_the_first_twenty_partial_matches(con):
    con.executemany("INSERT INTO search_fts VALUES ('person',?,'','','miller oakford',NULL,'')",
                    [(str(i),) for i in range(20)])
    query = "miller oakford missing"
    hits = fts_search(con, query, limit=23)
    assert hits[:20] == fts_search(con, query)
    assert [h["entity_type"] for h in hits[:20]] == ["person"] * 20
    assert _ids(hits[20:]) == ["mill", "note", "forge"]
