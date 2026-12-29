"""FamilySearch status comes only from local evidence."""
import json
import sqlite3

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core.db import SCHEMA_SQL
from engine.core.desk_fs import FamilySearch


@pytest.fixture
def db(tmp_path):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    for i, link in enumerate(("A", "B", "B", "", "HIDDEN", "C")):
        con.execute("INSERT INTO persons(id, full_name, familysearch_id, source_file) VALUES (?,?,?,'')",
                    (str(i), "Person " + str(i), link))
        con.execute("INSERT INTO person_computed(person_id, is_living) VALUES (?,?)", (str(i), i == 4))
    con.execute("INSERT INTO search_log(id,log_date,source_file) VALUES ('fs_sync_demo','2026-05-01','')")
    con.execute("INSERT INTO search_log(id,log_date,source_file) VALUES ('fs_profile_search_1','2026-06-01','')")
    yield con
    con.close()


def snapshot(root, data):
    directory = root / "work" / "fs_sync"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "snapshot-one.json").write_text(json.dumps(data), encoding="utf-8")


def test_unknown_without_snapshot(db, tmp_path):
    result = FamilySearch(db, str(tmp_path))
    stats = result.summary(None)
    assert stats["eligible"] == 5 and stats["linked"] == 4 and stats["missing"] == 1
    assert stats["conflict"] == 2 and stats["last_sync"] == "2026-05-01"
    assert stats["read"] is None and stats["unread"] is None and stats["files"] == 0
    assert result.page(None, "eligible", 1, 2)["total"] == 5
    assert "HIDDEN" not in json.dumps(result.page(None, "eligible", 0, 10))
    with pytest.raises(ValueError):
        result.page(None, "bogus", 0, 2)


def test_scoped_channels_exclude_ambiguous_links(db, tmp_path):
    snapshot(tmp_path, {"sources": {"A": [], "B": [], "C": []}, "record_matches_read": {"A": []}})
    result = FamilySearch(db, str(tmp_path))
    stats = result.summary({"0", "1", "4", "5"})
    assert stats["eligible"] == 3 and stats["read"] == 1 and stats["unread"] == 1
    assert stats["conflict"] == 1 and stats["files"] == 1
    assert result.page({"0", "5"}, "unread", 0, 10)["rows"][0]["channels"] == ["record_matches_read"]
    assert result.summary(set())["eligible"] == 0
    assert result.page(None, "conflict", 0, 1)["rows"][0]["id"] == "1"


def test_invalid_snapshot_is_unknown(db, tmp_path):
    snapshot(tmp_path, ["unreadable"])
    stats = FamilySearch(db, str(tmp_path)).summary(None)
    assert stats["read"] is None and stats["invalid"]


def test_latest_sync_uses_work_dates(db, tmp_path):
    db.execute("INSERT INTO search_log(id,log_date,source_file) VALUES ('fs_sync_old','31. 1. 2026','')")
    assert FamilySearch(db, str(tmp_path)).summary(None)["last_sync"] == "2026-05-01"
