"""An invented population with overlapping names, branches, places and households."""
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.database.schema import init_schema
from engine.core.desk_tree import Tree


@pytest.fixture
def con():
    db = sqlite3.connect(":memory:")
    init_schema(db)
    db.executescript("""
        INSERT INTO persons(id,full_name,surname,name_variants_json,source_file) VALUES
          ('a','Ada Vale','Vale','["Adaline"]',''),('b','Leon Val','Val','[]',''),
          ('c','Mara Reed','Reed','[]',''),('d','Jules Vale','Vale','[]',''),
          ('e','Mara Reed','Reed','[]',''),('u','Unknown','','[]','');
        INSERT INTO places(id,name,lat,lon,extra_json,source_file) VALUES
          ('m','Milltown',50,10,'{"region":"River Valley"}',''),
          ('n','Milltown',NULL,NULL,'{"region":"Coast"}',''),
          ('x','Eastbank',50,11,'{"region":"River Valley"}','');
        INSERT INTO addresses(id,place_id,label,source_file) VALUES ('h','m','Old Mill','');
        INSERT INTO events(id,kind,year,place_id,address_id,source_file) VALUES
          ('ev','birth',1840,'m',NULL,''),('ev2','marriage',1860,'x',NULL,''),
          ('ev3','residence',1880,NULL,'h',''),('ev4','baptism',1881,'n',NULL,''),
          ('ev5','birth',1850,'m',NULL,'');
        INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES
          ('ev','a','principal',''),('ev','b','witness',''),('ev','e','witness',''),
          ('ev2','a','bride',''),('ev2','b','groom',''),('ev3','a','principal',''),
          ('ev4','c','principal',''),('ev5','d','principal',''),('ev5','e','witness',''),
          ('ev5','a','witness','');
        INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,status,source_file) VALUES
          ('r1','couple','a','b','spouse','accepted',''),('r2','parent_child','a','c','mother','accepted',''),
          ('r3','parent_child','b','c','father','accepted',''),('r4','couple','a','e','spouse','accepted',''),
          ('r5','parent_child','d','a','father','disputed','');
    """)
    yield db
    db.close()


def build(con):
    groups = [dict(key="mill", label="Mill line", ids={"a", "b", "c"}),
              dict(key="side", label="Side", ids={"b", "d"}),
              dict(key="unmatched", label="Unmatched", ids={"e", "u"})]
    facts = {pid: (year, None, False) for pid, year in zip("abcdeu", (1840, None, 1881, 1850, 1810, None))}
    return Tree(con, facts, groups, {"lineages": [{"slug": "vale", "forms": ["Vale", "Val"]}]}, {})


def test_selection(con):
    tree = build(con)
    assert set(tree.select({})) == set("abcdeu")
    assert set(tree.select(dict(surname="vale", branch="mill", area="River Valley"))) == {"a", "b"}
    assert set(tree.select(dict(surname="vale", branch="side"))) == {"b", "d"}
    assert set(tree.select(dict(search="Adaline 1840"))) == {"a"}
    assert set(tree.select(dict(search="Reed 1810"))) == {"e"}
    assert set(tree.select(dict(surname="?", place="?", branch="unmatched"))) == {"u"}


def test_places(con):
    tree = build(con)
    assert not tree.select(dict(place="p:x", role="residence"))
    assert tree.select(dict(area="River Valley", role="residence")) == {"a": {"p:m"}}
    assert tree.select(dict(role="witness")) == {"b": {"p:m"}, "e": {"p:m"}}
    assert set(tree.select(dict(role="marriage"))) == {"a", "b"}
    assert set(tree.select(dict(role="baptism", area="Coast"))) == {"c"}
    assert not tree.select(dict(place="p:n", area="River Valley"))
    assert tree.places["p:n"]["lat"] is None
    assert tree.places["p:n"]["label"] != tree.places["p:m"]["label"]


def test_families(con):
    tree = build(con)
    assert len(tree.homes["a"]) == 2
    assert len(tree.homes["c"]) == 1
    assert tree.homes["b"] & tree.homes["c"]
    assert not tree.homes["a"] & tree.homes["d"]
    assert len(tree.homes["u"]) == 1
    assert "c" in tree.gaps
    assert "d" not in tree.gaps
