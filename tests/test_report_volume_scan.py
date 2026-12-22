"""`report volume <volume> --scan N` answers offline whether scan N was already read, before a download."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core import reports
from engine.core.db import SCHEMA_SQL


@pytest.fixture
def workspace(tmp_path):
    db = tmp_path / "engine.sqlite"
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    con.execute("INSERT INTO volumes(id,title,archive,source_file) VALUES ('ebad_123','Horní Lhota N 1784-1820','A','t')")
    con.execute("INSERT INTO records(id,volume_id,scan,title,source_file) VALUES "
                "('rec57','ebad_123','57 (p. 62)','Baptism Jan','t'),"
                "('rec570','ebad_123','570','Baptism Anna','t'),"
                "('rec_other','ebad_999','57','Other book','t')")
    con.execute("INSERT INTO search_log(id,volume_id,scans,text,source_file) VALUES "
                "('L1','ebad_123','50-60','Browsed births 1790','t'),"
                "('L2','ebad_123','','Survey sn. 12–14, nothing for Novák','t'),"
                "('L3','ebad_123','','Asked about 57 houses in the village','t'),"
                "('L4','ebad_999','57','Other book','t')")
    con.commit()
    work = tmp_path / "pracovni"
    (work / "ebad_123").mkdir(parents=True)
    for rel in ("ebad_123/0057.jpg", "ebad_123_57.png", "ebad_123_570.png", "ebad_999_57.png", "ebad_123_13.jpg"):
        (work / rel).write_bytes(b"x")
    yield con, tmp_path, db
    con.close()


def test_scan_with_record_log_and_files_is_already_read(workspace):
    con, root, _ = workspace
    check = reports.volume_report(con, "ebad_123", scan="57", root=str(root))[0]["scan_check"]
    assert check["scan"] == "57"
    assert check["already_read"] is True
    assert [r["id"] for r in check["records"]] == ["rec57"]
    assert [log["id"] for log in check["log"]] == ["L1"]
    assert check["files"] == ["pracovni/ebad_123/0057.jpg", "pracovni/ebad_123_57.png"]


def test_scan_range_in_log_text_counts(workspace):
    con, root, _ = workspace
    check = reports.volume_report(con, "ebad_123", scan="13", root=str(root))[0]["scan_check"]
    assert [log["id"] for log in check["log"]] == ["L2"]
    assert check["files"] == ["pracovni/ebad_123_13.jpg"]
    assert check["already_read"] is True


def test_unread_scan_reports_nothing(workspace):
    con, root, _ = workspace
    check = reports.volume_report(con, "ebad_123", scan="99", root=str(root))[0]["scan_check"]
    assert check == {"scan": "99", "already_read": False, "records": [], "log": [], "log_to_check": [], "files": []}


def test_crop_of_another_scan_is_not_this_scan(workspace):
    con, root, _ = workspace
    (root / "pracovni" / "ebad_123" / "0058_crop_57.jpg").write_bytes(b"x")
    check = reports.volume_report(con, "ebad_123", scan="58", root=str(root))[0]["scan_check"]
    assert check["files"] == ["pracovni/ebad_123/0058_crop_57.jpg"]
    check = reports.volume_report(con, "ebad_123", scan="57", root=str(root))[0]["scan_check"]
    assert "pracovni/ebad_123/0058_crop_57.jpg" not in check["files"]


def test_log_naming_two_volumes_in_text_is_only_to_check(workspace):
    con, root, _ = workspace
    con.execute("INSERT INTO search_log(id,text,source_file) VALUES ('L5','ebad_123 sn. 57; ebad_999 sn. 99','t')")
    check = reports.volume_report(con, "ebad_123", scan="99", root=str(root))[0]["scan_check"]
    assert check["log"] == []
    assert [log["id"] for log in check["log_to_check"]] == ["L5"]
    assert check["already_read"] is False


def test_log_linked_to_a_record_on_the_scan_counts_without_naming_the_volume(workspace):
    con, root, _ = workspace
    con.execute("INSERT INTO search_log(id,record_ids_json,text,source_file) "
                "VALUES ('L6','[\"rec57\"]','Transcribed baptism','t')")
    check = reports.volume_report(con, "ebad_123", scan="57", root=str(root))[0]["scan_check"]
    assert [log["id"] for log in check["log"]] == ["L1", "L6"]


def test_without_scan_the_report_is_unchanged(workspace):
    con, root, _ = workspace
    assert "scan_check" not in reports.volume_report(con, "ebad_123")[0]


def test_cli_scan_option(workspace, capsys):
    _, root, db = workspace
    assert main(["--root", str(root), "--db", str(db), "report", "volume", "ebad_123", "--scan", "57",
                 "--no-sync", "--json"]) == 0
    check = json.loads(capsys.readouterr().out)[0]["scan_check"]
    assert check["already_read"] is True
    assert check["files"] == ["pracovni/ebad_123/0057.jpg", "pracovni/ebad_123_57.png"]
