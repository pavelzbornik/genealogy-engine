"""Fictional evidence for the private desk."""
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.database.schema import init_schema
from engine.core.desk_evidence import Evidence


@pytest.fixture
def con():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_schema(db)
    db.executescript("""
        INSERT INTO persons(id,full_name,source_file) VALUES ('a','Ada Vale',''),('b','Ben Vale','');
        INSERT INTO person_computed(person_id,is_living,birth_year) VALUES ('a',0,1880),('b',1,NULL);
        INSERT INTO records(id,kind,title,source_file) VALUES
          ('reg','marriage','Vale entry',''),('other','marriage','Vale entry',''),('birth','birth','B','');
        INSERT INTO events(id,kind,year,source_file) VALUES
          ('w','marriage',1900,''),('w2','marriage',1915,''),('b','birth',1880,''),('d','death',1980,'');
        UPDATE events SET status='disputed' WHERE id='d';
        INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES
          ('w','a','bride',''),('w','b','witness',''),('w2','a','spouse',''),
          ('b','a','principal',''),('d','a','principal','');
        INSERT INTO event_evidence(event_id,record_id,confidence,source_file) VALUES
          ('w','reg','doc',''),('b','reg','doc',''),('w2','missing','doc','');
        INSERT INTO person_records(person_id,record_id,via,role) VALUES
          ('a','reg','event','bride'),('a','reg','event','principal'),('a','other','record','mentioned');
    """)
    yield db
    db.close()


def test_event_roles_and_coverage(con):
    evidence = Evidence(con)
    assert evidence.states["a"] == {"birth": "partial", "death": "absent", "marriage": "partial"}
    assert evidence.states["b"] == {"birth": "absent", "death": "na"}
    events = evidence.timeline("a")
    assert [r["state"] for r in events if r["kind"] == "marriage"] == ["ok", "partial"]
    assert events[0]["records"][0]["id"] == "reg"
    assert evidence.coverage(["a", "a", "b"])["marriage"] == dict(ok=0, partial=1, absent=0, na=1)
    assert evidence.coverage({"b"})["death"]["na"] == 1
    con.execute("UPDATE event_evidence SET record_id='birth' WHERE event_id='b'")
    assert Evidence(con).states["a"]["birth"] == "ok"


def test_distinct_sources_and_local_scan(con, tmp_path):
    from engine.core.desk_evidence import source
    con.execute("INSERT INTO private_record_texts(record_id,orig_text,source_file) VALUES ('reg','Ada Vale','')")
    con.execute("""INSERT INTO private_record_marks(record_id,marks_json,source_file)
                   VALUES ('reg','[{"id":"a","text":"Ada","box":[0,0,1,1]}]','')""")
    folder = tmp_path / "crops"
    folder.mkdir()
    (folder / "reg.jpg").write_bytes(b"\xff\xd8\xffmock")
    data = source(con, tmp_path, "a", "reg", 0)
    assert data["total"] == 2 and data["record"]["orig_text"] == "Ada Vale"
    assert data["record"]["roles"] == ["bride", "principal"]
    assert data["record"]["marks"][0]["text"] == "Ada"
    assert data["record"]["image"]
    assert not source(con, tmp_path, "a", "other", 0)["record"]["image"]
    with pytest.raises(ValueError):
        source(con, tmp_path, "b", "reg", 0)
    (folder / "reg.jpg").unlink()
    (folder / "reg.jpg").symlink_to(tmp_path / "another.jpg")
    (tmp_path / "another.jpg").write_bytes(b"\xff\xd8\xffother")
    assert not source(con, tmp_path, "a", "reg", 0)["record"]["image"]


def test_history_groups_and_focus(con):
    from engine.core.desk_research import _logs, history_page
    con.executescript("""
        INSERT INTO search_log(id,log_date,outcome,source_file) VALUES
          ('unclear','2005','not_found',''),('maybe','1980','found',''),('other','1990','found','');
        INSERT INTO search_log_persons VALUES
          ('unclear','a','searched','id',''),('maybe','a','mentioned','name',''),
          ('maybe','b','searched','id',''),('other','b','searched','id','');
    """)
    logs = _logs(con)
    page = history_page(logs, "a", {}, 0, 1)
    assert page["total"] == 2 and page["rows"][0]["id"] == "unclear"
    assert not page["rows"][0]["negative"] and page["warning"] == "unclear"
    focused = history_page(logs, "a", {}, 0, 1, "maybe")
    assert focused["offset"] == 1 and focused["rows"][0]["match"] == "possible"
    assert focused["rows"][0]["outcome"] == "found"


def test_uncertain_confidence_does_not_prove_event(con):
    con.execute("UPDATE event_evidence SET confidence='unk' WHERE event_id='w'")
    assert Evidence(con).timeline("a")[1]["state"] == "partial"


def test_limited_history_warns_even_with_some_coverage(con):
    from engine.core.desk_research import history_page
    row = dict(id="limited", date="2026-03-01", volume_id=None, outcome="limited",
               coverage=[dict(checked="index", access="blocked", repository="Archive")],
               links=[dict(person_id="a", role="searched", how="id")])
    page = history_page({"a": {"limited": row}}, "a", {}, 0, 12)
    assert page["warning"] == "limited"


def test_parish_entries_and_recorded_occupation(con):
    con.executescript("""
        UPDATE records SET kind='baptism' WHERE id='birth';
        UPDATE event_evidence SET record_id='birth' WHERE event_id='b';
        UPDATE records SET kind='burial' WHERE id='other';
        UPDATE events SET status='accepted' WHERE id='d';
        INSERT INTO event_evidence(event_id,record_id,confidence,source_file)
          VALUES ('d','other','doc','');
        UPDATE event_participants SET occupation='Miller' WHERE event_id='w' AND person_id='a';
    """)
    states = Evidence(con).states["a"]
    assert states["birth"] == states["death"] == states["occupation"] == "ok"
    # An occupation merely mentioned in a different record remains indirect.
    con.execute("UPDATE event_evidence SET record_id='birth' WHERE event_id='w'")
    assert Evidence(con).states["a"]["occupation"] == "partial"


def test_shared_event_trade_does_not_belong_to_both_spouses(con):
    con.executescript("""
        UPDATE events SET occupation='Miller' WHERE id='w';
        UPDATE event_participants SET role='groom', occupation='Baker' WHERE person_id='b';
    """)
    evidence = Evidence(con)
    assert "occupation" not in evidence.states["a"]
    assert evidence.states["b"]["occupation"] == "ok"
    assert evidence.coverage({"a", "b"})["occupation"] == dict(ok=1, partial=0, absent=0, na=1)


def test_guest_trades_are_separate_from_the_subjects_events(con):
    con.executescript("""
        UPDATE event_participants SET occupation='Miller' WHERE role='bride';
        UPDATE event_participants SET occupation='Baker' WHERE role='witness';
        INSERT INTO events(id,kind,year,occupation,source_file) VALUES
          ('job','occupation',1901,'Smith',''),('christening','baptism',1902,NULL,'');
        INSERT INTO event_participants(event_id,person_id,role,occupation,source_file) VALUES
          ('job','a','principal',NULL,''),('job','b','witness',NULL,''),
          ('christening','a','principal',NULL,''),('christening','b','godparent','Tailor','');
    """)
    evidence = Evidence(con)
    trades = evidence.timeline("b")
    assert [(e["kind"], e["occupation"], e["state"]) for e in trades] == [
        ("occupation", "Baker", "ok"), ("occupation", "Tailor", "partial")]
    assert [r["id"] for r in trades[0]["records"]] == ["reg"]
    assert [e["occupation"] for e in evidence.timeline("a") if e["kind"] == "occupation"] == ["Miller", "Smith"]
    assert evidence.coverage(["b", "b"])["occupation"] == dict(ok=0, partial=1, absent=0, na=0)
