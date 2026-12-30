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
    groups = [dict(key="mill", label="Mill line", kind="line", ids={"a", "b", "c"}),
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
    # A short ID can match many names. Put the exact match on the first page.
    assert tree.report({"search": "d"}, "people")["page"]["rows"][0]["id"] == "d"
    assert set(tree.select(dict(surname="?", place="?", branch="unmatched"))) == {"u"}


def test_year_search_excludes_partial_ids(con):
    facts = build(con).facts
    con.execute("INSERT INTO persons(id,full_name,source_file) VALUES ('p18401','Ada Vale','')")
    tree = Tree(con, {**facts, "p18401": (None, None, False)}, [], {}, {})
    assert set(tree.select(dict(search="1840"))) == {"a"}
    assert set(tree.select(dict(search="p18401"))) == {"p18401"}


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


def test_views(con):
    tree = build(con)
    f = dict(branch="mill", area="River Valley", surname="vale")
    for kind in ("groups", "places", "branches", "index", "people"):
        report = tree.report(f, kind)
        assert report["size"] == 2 and report["population"] == 6
        assert report["page"]["rows"]
    assert tree.report(f)["branch_kind"] == "line"
    assert tree.choices("branch", "", "Mill line", 0)["rows"][0]["kind"] == "line"
    assert tree.report(f)["page"]["rows"][0]["count"] == 2
    assert tree.report(f, "index")["page"]["rows"][0]["cells"][0]["count"] == 2
    assert tree.report({}, "places")["unplaced"] == 1
    mapped = {m["place"]: m for m in tree.report({}, "places")["markers"]}
    marker = tree.report({"place":"p:m"}, "places")["markers"][0]
    assert marker["x"] == mapped["p:m"]["x"]
    assert tree.report(dict(gs="vale", gp="p:m"), "homes")["page"]["total"] == 3
    assert tree.report({"area": "lost"})["moved_tree"]
    assert tree.report({}, "graph", "gone")["mode"] == "groups"
    assert tree.report(dict(search="absent"))["size"] == 0


def test_graph(con):
    con.executescript("""
        INSERT INTO records(id,source_file) VALUES ('book',''),('register','');
        INSERT INTO relationship_evidence(relationship_id,record_id,source_file) VALUES ('r2','book','');
        INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('ev','book',''),('ev5','register','');
    """)
    report = build(con).report(dict(branch="mill"), "graph", "a")
    graph = report["graph"]
    assert "d" not in {p["id"] for p in graph["nodes"]}
    assert {e["id"]: e["cited"] for e in graph["links"]}["r2"]
    assert not next(e for e in graph["links"] if e["id"] == "r3")["cited"]
    assert report["leads"][0]["person"]["id"] == "d"
    assert report["leads"][0]["records"] == ["book", "register"]
    assert report["leads"][0]["outside"]
    assert report["later"]["id"] == "c"
    assert build(con).report({}, "graph", "c")["earlier"]["id"] in {"a", "b"}
    assert any(e["address"] == "Old Mill" for e in report["events"])
    # The detail pane should explain why a person appears in this town.
    east = build(con).report(dict(gs="vale", gp="p:x"), "graph", "a")
    assert east["events"][0]["place"] == "Eastbank"


def test_paging_and_cycles(con):
    con.executescript("""
        INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,source_file) VALUES
          ('loop','parent_child','c','a','father',''),('repeat','parent_child','e','a','mother',''),
          ('other','parent_child','e','b','mother','');
    """)
    for i in range(90):
        con.execute("INSERT INTO places(id,name,lat,lon,source_file) VALUES (?,?,50,10,'')", (str(i), str(i)))
        con.execute("INSERT INTO events(id,place_id,kind,source_file) VALUES (?,?,'birth','')", (str(i), str(i)))
        con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,'a','principal','')", (str(i),))
    tree = build(con)
    markers = tree.report({}, "places")["markers"]
    assert len(markers) <= 64
    marker = next(m for m in markers if m["towns"] > 80)
    cluster = tree.report({"cluster": marker["place"]}, "places")
    assert cluster["page"]["total"] == marker["towns"]
    assert all(v["mapped"] for v in cluster["page"]["rows"])
    assert len(tree.report({}, "index")["columns"]) <= 6
    assert tree.report({}, "index", history_offset=6)["columns"] != tree.report({}, "index")["columns"]
    g = tree.report({}, "graph", "c")["graph"]
    ids = [p["id"] for p in g["nodes"]]
    assert len(ids) == len(set(ids)) and "e" in ids
    assert len([e for e in g["links"] if e["a"] == "e"]) >= 2


def test_wide_household(con):
    for i in range(40):
        con.execute("INSERT INTO persons(id,surname,source_file) VALUES (?,?, '')", (str(i), str(i)))
        con.execute("INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,source_file) "
                    "VALUES (?,'parent_child','a',?,'mother','')", (str(i), str(i)))
    tree = Tree(con, {pid: (None, None, False) for pid, in con.execute("SELECT id FROM persons")}, [], {}, {})
    assert tree.report({}, "index")["page"]["total"] > 40
    home = next(iter(tree.homes["1"]))
    g = tree.report(dict(home=home), "graph", "a")["graph"]
    assert len(g["nodes"]) <= 24 and g["siblings"] == 40
    assert g["nodes"] != tree.report(dict(home=home), "graph", "a", offset=8)["graph"]["nodes"]


def test_parish_filters_use_event_dates_and_roles(con):
    con.executescript("""
        UPDATE places SET extra_json='{"departement":"North District"}' WHERE id='m';
        INSERT INTO place_jurisdictions(place_id,kind,name,from_year,to_year,seat_place_id,source_file)
        VALUES ('m','parish','Old Parish',1800,1850,'m',''), ('m','parish','New Parish',1851,NULL,'x','');
    """)
    tree = build(con)
    assert tree.places["p:m"]["area"] == "North District"
    old = tree.choices("place", "North District", "Old Parish", 0)["rows"][0]["key"]
    new = tree.choices("place", "North District", "New Parish", 0)["rows"][0]["key"]
    assert tree.select({"place": old, "role": "birth"}) == {"a": {"p:m"}, "d": {"p:m"}}
    assert tree.select({"place": new, "role": "birth"}) == {}
    assert tree.select({"place": new, "role": "residence"}) == {"a": {"p:m"}}
    assert not tree.select({"place": old, "role": "residence"})
    assert not tree.select({"place": old, "area": "Coast"})
    assert tree.report({"place": old})["size"] == 4
    assert tree.report({"place": new}, "graph", "a")["events"][0]["year"] == 1880
    assert tree.report({})["size"] == 6


def test_recorded_residence_and_witness_only_in_selected_geography(con):
    con.executescript("""
        INSERT INTO events(id,kind,year,place_id,source_file)
          VALUES ('census','census',1870,'x','');
        INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES
          ('census','b','resident',''),('census','c','household_head',''),('census','d','principal',''),
          ('ev3','c','child',''),('ev3','d','spouse',''),('ev3','u','mentioned','');
        INSERT INTO place_jurisdictions(place_id,kind,name,from_year,to_year,seat_place_id,source_file)
          VALUES ('m','parish','Old Parish',1800,1890,'m',''), ('x','parish','Old Parish',1800,1890,'m','');
    """)
    tree = build(con)
    parish = tree.choices("place", "River Valley", "Old Parish", 0)["rows"][0]["key"]
    assert set(tree.select(dict(place="p:m", role="residence"))) == {"a", "c", "d"}
    assert tree.report(dict(gs="reed", gp="p:m", role="residence"), "homes")["page"]["rows"][0]["address"] == "Old Mill"
    assert set(tree.select(dict(place="p:x", role="residence"))) == {"b", "c", "d"}
    assert set(tree.select(dict(place=parish, role="residence"))) == {"a", "b", "c", "d"}
    assert set(tree.select(dict(place="p:m", role="witness"))) == {"b", "e"}
    assert set(tree.select(dict(area="River Valley", role="witness"))) == {"e"}
    assert set(tree.select(dict(place=parish, role="witness"))) == {"e"}


def test_malformed_place_metadata(con):
    con.execute("UPDATE places SET extra_json='[]' WHERE id='m'")
    assert build(con).places["p:m"]["area"] == "?"


def test_family_picker(con):
    con.executescript("""
        INSERT INTO records(id,source_file) VALUES ('book','');
        INSERT INTO relationship_evidence(relationship_id,record_id,source_file) VALUES ('r2','book','');
        UPDATE persons SET surname='(?)' WHERE id='e';
    """)
    groups = [
        dict(key=key, label=label, kind=kind, ids=set(ids), lineage="vale")
        for key, label, kind, ids in [
            ("side", "Vale / East", "side", "b"), ("off", "Vale / Offshoots", "twig", "ab"),
            ("line", "Vale / Main", "line", "a"), ("away", "Vale / Lost", "unlinked", "d")]]
    project = dict(root_person_id="c", lineages=[
        dict(slug="vale", name="Vale", anchor_person_id="a", forms=["Vale", "Val"]),
        dict(slug="absent", name="Absent")])
    tree = Tree(con, build(con).facts, groups, project, {})
    main = tree.picker({}, 0)["rows"]
    assert [r["label"] for r in main] == ["Absent", "Vale"]
    assert main[0]["reason"] == "noAnchor"
    assert main[1]["count"] == 3 and main[1]["path"][0]["cited"]
    assert main[1]["path"][0]["role"] == "mother"
    assert set(tree.select({"branch": main[1]["key"]})) == {"a", "b", "d"}
    assert [r["key"] for r in tree.picker({"expand": "vale"}, 0)["children"]] == ["line", "side", "off", "away"]
    assert tree.picker({"query": "éast"}, 0)["rows"] == [main[1]]
    assert tree.picker({"query": "Val"}, 0)["rows"][-1]["label"] == "Vale"
    assert tree.report({})["page"]["rows"][0]["surname"] == "vale"
    assert tree.picker({"tier": "az"}, 0)["rows"][0]["label"] == "Reed"
    other = tree.picker({"tier": "other"}, 0)["rows"]
    assert {row["kind"] for row in other} >= {"unknown", "uncertain"}
    assert tree.picker({"tier": "az", "letter": "Z"}, 0)["total"] == 0
    con.execute("DELETE FROM relationship_evidence")
    tree = Tree(con, build(con).facts, groups, project, {})
    assert tree.picker({}, 0)["rows"][1]["path"][0]["cited"] is False


def test_picker_keeps_the_root_and_a_partial_path(con):
    from engine.core.desk_paths import Paths
    con.executescript("""
        UPDATE relationships SET status='accepted' WHERE id='r5';
        INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,status,source_file)
          VALUES ('r6','parent_child','u','d','mother','accepted','');
        INSERT INTO records(id,source_file) VALUES ('book','');
        INSERT INTO relationship_evidence(relationship_id,record_id,source_file)
          VALUES ('r2','book',''),('r6','book','');
    """)
    facts = build(con).facts
    assert Tree(con, facts, [], {}, {}).picker({}, 0)["total"] == 0
    project = dict(root_person_id="c", lineages=[dict(slug="reed", anchor_person_id="u")])
    data = Tree(con, facts, [], project, {}).picker({}, 0)
    assert data["root"] == "Mara Reed"
    assert [s["cited"] for s in data["rows"][0]["path"]] == [True, False, True]
    assert Paths(con, "c", []).info("u")["distance"] is None


def test_invalid_pedigree_number_keeps_the_family(con):
    project = dict(root_person_id="a", lineages=[dict(slug="reed", legacy_k="unresolved")])
    data = Tree(con, build(con).facts, [], project, {}).picker({}, 0)
    assert data["rows"][0]["reason"] == "noAnchor"


def test_czech_letter_picker_distinguishes_ch(con):
    con.execute("UPDATE persons SET surname='Čapek' WHERE id='a'")
    con.execute("UPDATE persons SET surname='Chalupa' WHERE id='b'")
    con.execute("UPDATE persons SET surname='Cibule' WHERE id='d'")
    tree = Tree(con, build(con).facts, [], dict(locale="cs"), {})
    menu = tree.picker({"tier": "az", "letter": "C"}, 0)
    assert "Ch" in menu["letters"]
    assert [r["label"] for r in menu["rows"]] == ["Cibule"]
    assert [r["label"] for r in tree.picker({"tier": "az", "letter": "Č"}, 0)["rows"]] == ["Čapek"]
