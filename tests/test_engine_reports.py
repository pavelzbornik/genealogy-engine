"""Read-only reports over the engine database and the read-only SQL guard."""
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
from engine.core.reports import find_persons, person_report, run_readonly_sql
from report_fixture import report_db


@pytest.fixture
def sample(tmp_path):
    path = tmp_path / "engine.sqlite"
    con = report_db(path)
    con.execute("INSERT INTO persons(id, slug, full_name, source_file) VALUES ('P1','jan','Jan Novák','test')")
    con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('P2','Anna Nováková','test')")
    con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('P3','Child Novák','test')")
    con.execute(
        "INSERT INTO person_computed(person_id, primary_kekule, all_kekules_json, is_direct_ancestor, derived_status) "
        "VALUES ('P1',8,'[8] ',1,'doc')"
    )
    con.execute("INSERT INTO person_computed(person_id) VALUES ('P2')")
    con.execute(
        "INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,source_file) VALUES "
        "('c','couple','P1','P2','spouse','test'),('p1','parent_child','P1','P3','father','test'),"
        "('p2','parent_child','P2','P3','mother','test')"
    )
    con.execute("INSERT INTO person_legacy_ids VALUES ('@I1@','P1','test')")
    con.execute("INSERT INTO volumes(id,title,archive,source_file) VALUES ('ebad_123','Horní Lhota','Archive','test')")
    con.execute("INSERT INTO places(id,name,aliases_json,source_file) VALUES ('pl','Lhota','[\"Lhotta\"]','test')")
    con.execute(
        "INSERT INTO records(id,volume_id,scan,summary,source_file) "
        "VALUES ('rec1','ebad_123','12','Jan Novak, son of','test')"
    )
    con.execute("INSERT INTO person_records(person_id,record_id,via) VALUES ('P1','rec1','event')")
    # "sn." is the Czech scan abbreviation the volume report parses into scan ranges.
    con.execute(
        "INSERT INTO search_log(id,volume_id,text,source_file) "
        "VALUES ('rlog_00001','ebad_123','## Heading\nSurvey sn. 12–14 rec1\n| 23 | value |','test')"
    )
    con.execute("INSERT INTO search_log_persons VALUES ('rlog_00001','P1','searched','id','test')")
    con.execute("INSERT INTO events(id,kind,date_iso,place_id,source_file) VALUES ('e1','birth','1800-01-01','pl','test')")
    con.execute(
        "INSERT INTO events(id,kind,date_iso,status,source_file) VALUES ('e2','baptism','1800-01-02','superseded','test')"
    )
    con.execute("INSERT INTO events(id,kind,date_iso,place_id,source_file) VALUES ('m','marriage','1820-01-01','pl','test')")
    con.execute(
        "INSERT INTO event_participants(event_id,person_id,role,source_file) "
        "VALUES ('e1','P1','principal','test'),('e2','P1','principal','test')"
    )
    con.execute(
        "INSERT INTO event_participants(event_id,person_id,role,source_file) "
        "VALUES ('m','P1','groom','test'),('m','P2','bride','test')"
    )
    con.execute("INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('e1','rec1','test')")
    con.execute(
        "INSERT INTO _meta VALUES ('project_json', ?)",
        (json.dumps({"lineages": [{"slug": "novak", "legacy_k": 8}]}),),
    )
    con.commit()
    yield con, path
    con.close()


def test_failed_report_schema_leaves_no_tables(tmp_path, monkeypatch):
    path = tmp_path / "engine.sqlite"
    monkeypatch.setattr("report_fixture.SCHEMA_SQL", "CREATE TABLE partial(x); CREATE TABLE partial(x);")
    with pytest.raises(sqlite3.OperationalError, match="already exists"):
        report_db(path)
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []


def test_person_resolution_and_weak_mentions():
    con = report_db(":memory:")
    con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('P1', 'Jan Šťastný', 'test')")
    con.execute("INSERT INTO person_computed(person_id, primary_kekule) VALUES ('P1', 42)")
    con.execute("INSERT INTO search_log(id, text, source_file) VALUES ('L1', 'mention', 'test')")
    con.execute("INSERT INTO search_log_persons VALUES ('L1', 'P1', 'mentioned', 'name', 'test')")
    assert find_persons(con, "stastny")[0]["id"] == "P1"  # diacritics-insensitive
    assert find_persons(con, "42")[0]["id"] == "P1"  # Kekule number
    report = person_report(con, "P1")[0]
    assert report["history"]["possible"][0]["id"] == "L1"
    assert report["history"]["confirmed"] == []


def test_readonly_sql_rejects_writes(tmp_path):
    path = tmp_path / "database.sqlite"
    with sqlite3.connect(str(path)) as con:
        con.execute("CREATE TABLE sample (value INTEGER)")
        con.execute("INSERT INTO sample VALUES (1)")
    assert run_readonly_sql(str(path), "SELECT value FROM sample")["rows"] == [(1,)]
    with pytest.raises(sqlite3.DatabaseError):
        run_readonly_sql(str(path), "DELETE FROM sample")
    with pytest.raises(sqlite3.DatabaseError):
        run_readonly_sql(str(path), "ATTACH DATABASE ':memory:' AS other")
    with pytest.raises(sqlite3.DatabaseError):
        run_readonly_sql(str(path), "PRAGMA query_only=OFF")


def test_reports_use_linked_data(sample):
    con, _ = sample
    assert reports.find_persons(con, "@I1@")[0]["id"] == "P1"
    person = reports.person_report(con, "jan")[0]
    assert person["history"]["confirmed"][0]["id"] == "rlog_00001"
    assert person["records"][0]["transcription_missing"]
    assert person["families"][0]["spouse"]["id"] == "P2"
    assert person["families"][0]["children"][0]["id"] == "P3"
    assert person["families"][0]["marriages"][0]["place"] == "Lhota"
    # The text report labels are still Czech in the engine.
    assert "[BEZ PŘEPISU]" in reports.format_report(person)
    assert reports.record_report(con, "rec1")[0]["persons"][0]["id"] == "P1"
    assert reports.volume_report(con, "ebad_123")[0]["history"][0]["scan_ranges"] == ["sn. 12–14"]
    assert reports.log_report(con, ["§1"])[0]["id"] == "rlog_00001"
    assert reports.log_report(con, ["23"])[0]["id"] == "rlog_00001"
    assert reports.place_report(con, "lhotta")[0]["records"][0]["id"] == "rec1"
    assert reports.line_report(con, "novak")[0]["ancestors"][0]["kekule"] == 8
    assert reports.missing_report(con)["without_transcription"][0]["id"] == "rec1"
    assert reports.status_report(con)["persons"] == 3
    assert reports.date_conflicts_report(con)[0]["person_id"] == "P1"
    assert reports.missing_parents_report(con)[0]["id"] == "P1"
    assert reports.format_report({"possible": [{"id": "L"}]}).startswith("Možné zmínky (neověřená stopa)")


def test_cli_readonly_json_and_write_rejection(sample, capsys):
    _, path = sample
    before = path.read_bytes()
    assert main(["--db", str(path), "report", "status", "--no-sync", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["persons"] == 3
    assert main(["--db", str(path), "sql", "DELETE FROM persons", "--no-sync", "--json"]) == 2
    assert path.read_bytes() == before


def test_log_report_skips_legacy_when_sections_exist(sample):
    con, _ = sample
    con.execute(
        "INSERT INTO search_log(id, log_date, text, source_file) "
        "VALUES ('leg1', '9. 11. 2026', '- bullet', 'data/log/legacy.jsonl')"
    )
    con.execute(
        "INSERT INTO search_log(id, log_date, text, source_file) "
        "VALUES ('rlog_00002', '2026-12-02', '## Newest', 'data/log/2026-12.jsonl')"
    )
    last_one = reports.log_report(con, last=1)
    assert len(last_one) == 1
    assert last_one[0]["id"] == "rlog_00002"


def test_text_report_labels_follow_the_workspace_locale(tmp_path, capsys):
    report = {"unlinked_records": [{"id": "r1", "title": "Acte"}],
              "documented_ancestors_without_records": [], "records": [{"transcription_missing": True}]}
    english = reports.format_report(report, locale="fr")
    assert "Records without persons:" in english and "[NO TRANSCRIPTION]" in english
    assert "Zápisy" not in english
    assert "Zápisy bez osob:" in reports.format_report(report, locale="cs")
    assert reports.format_report([], locale="en") == "Not found."

    from engine.core.scaffold import init_workspace
    init_workspace(str(tmp_path / "ws"), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    assert main(["--root", str(tmp_path / "ws"), "report", "missing"]) == 0
    out = capsys.readouterr().out
    assert "Doložení" not in out and "Documented ancestors without records" in out


def test_external_ids_exposed_in_sqlite_report_search_and_person_show(tmp_path, capsys):
    from engine.core.db import default_db_path, sync_db
    from engine.core.scaffold import init_workspace
    from engine.core.storage import CanonicalStore

    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="en", root_name="Jan Novak",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    store = CanonicalStore(root)
    store.upsert_sharded_dict(
        store.person_shard_path("P_ext"),
        {
            "P_ext": {
                "id": "P_ext",
                "full_name": "Karel Novak",
                "given_name": "Karel",
                "surname": "Novak",
                "sex": "M",
                "external_ids": {"familysearch": "ABCD-123", "myheritage": "MH-42"},
            }
        },
    )
    sync_db(root)

    # 1. SQLite exposes `external_ids` column directly without breaking `external_ids_json`
    sql_res = run_readonly_sql(
        default_db_path(root),
        "SELECT id, full_name, external_ids, familysearch_id FROM persons WHERE id = 'P_ext'",
    )
    assert len(sql_res["rows"]) == 1
    row = sql_res["rows"][0]
    assert row[0] == "P_ext"
    assert json.loads(row[2]) == {"familysearch": "ABCD-123", "myheritage": "MH-42"}
    assert row[3] == "ABCD-123"

    # 2. `report person --json` exposes parsed `external_ids` dict
    assert main(["--root", root, "report", "person", "P_ext", "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep[0]["external_ids"] == {"familysearch": "ABCD-123", "myheritage": "MH-42"}
    assert rep[0]["familysearch_id"] == "ABCD-123"

    # 3. `search --type person` includes `external_ids` and `familysearch_id`
    assert main(["--root", root, "search", "Karel", "--type", "person"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert hits and hits[0]["entity_id"] == "P_ext"
    assert hits[0]["familysearch_id"] == "ABCD-123"
    assert hits[0]["external_ids"] == {"familysearch": "ABCD-123", "myheritage": "MH-42"}

    # 4. `person show` looks up by id or FS ID and exposes `external_ids`
    assert main(["--root", root, "person", "show", "ABCD-123", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert len(shown) == 1
    assert shown[0]["id"] == "P_ext"
    assert shown[0]["external_ids"] == {"familysearch": "ABCD-123", "myheritage": "MH-42"}


def test_person_report_parses_parent_external_ids(sample):
    con, _ = sample
    con.execute(
        "UPDATE persons SET familysearch_id='ABCD-123', external_ids_json=? WHERE id='P1'",
        (json.dumps({"familysearch": "ABCD-123", "myheritage": "MH-42"}),),
    )
    con.commit()
    child = person_report(con, "P3")[0]
    by_id = {p["id"]: p for p in child["parents"]}
    assert by_id["P1"]["external_ids"] == {"familysearch": "ABCD-123", "myheritage": "MH-42"}
    assert by_id["P2"]["external_ids"] == {}
