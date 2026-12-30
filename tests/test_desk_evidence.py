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
