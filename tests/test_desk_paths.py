import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.core.db import SCHEMA_SQL
from engine.core.desk_paths import Paths


def test_cited_paths_and_overlap():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_SQL)
    con.executemany("INSERT INTO persons(id,full_name,sex,source_file) VALUES (?,?,?,'')",
                    [(p, p.upper(), "M" if p == "l" else "U") for p in "mraeljxw"])
    con.execute("INSERT INTO records(id,title,source_file) VALUES ('book','Book','')")
    for rid, a, b, role, status in [
        ("1", "r", "m", "mother", "accepted"), ("2", "a", "r", "mother", "accepted"),
        ("3", "e", "a", "father", "accepted"), ("4", "e", "l", "father", "accepted"),
        ("5", "m", "w", "couple", "accepted"), ("6", "j", "m", "father", "disputed"),
        ("7", "j", "r", "father", "rejected"), ("8", "l", "m", "father", "accepted"),
        ("9", "x", "m", "father", "accepted")]:
        con.execute("INSERT INTO relationships VALUES (?,?,?,?,?,?,NULL,'','')",
                    (rid, "couple" if role == "couple" else "parent_child", a, b, role, status))
        con.execute("INSERT INTO relationship_evidence VALUES (?,?,'doc','','')",
                    (rid, "missing" if rid in ("8", "9") else "book"))
    groups = [dict(key="one", label="One", ids={"m", "l"}), dict(key="two", label="Two", ids={"j", "l"})]
    paths = Paths(con, "m", groups)
    assert paths.info("m")["distance"] == 0
    assert paths.info("a")["relation"] == "grandmother"
    assert paths.info("l")["relation"] == "greatUncle"
    steps = paths.path("l")
    assert [s["id"] for s in steps] == list("mrael")
    assert steps[-1]["records"][0]["confidence"] == "doc"
    assert paths.info("w")["relation"] == "marriage"
    assert paths.info("x")["relation"] == "uncited"
    assert paths.info("x", connection=paths.connection("x"))["relation"] == "father"
    assert paths.info("j")["distance"] is None
    assert paths.info("j", connection=[])["relation"] == "noPath"
    assert paths.info("m", connection=[])["relation"] == "rootPerson"
    assert Paths(con, None, []).info("a")["relation"] == "noRoot"
    assert Paths(con, None, []).info("a", connection=[])["relation"] == "noRoot"
    rows = [dict(id="a", person_ids=["l", "m", "j"], priority="high"),
            dict(id="b", person_ids=[], priority=""), dict(id="c", person_ids=["x"], priority="")]
    result = paths.grouped(rows, None, {}, 0, 12)
    assert result["counts"] == {"all": 3, "direct": 1, "other": 1, "unlinked": 1, "uncited": 1}
    assert result["count"] == 3 and result["total"] == 4
    first, second = result["rows"][:2]
    assert first["total"] == 1 and first["high"] == 1 and first["rows"][0]["closest"]["id"] == "m"
    assert second["rows"][0]["closest"]["id"] == "l"
    assert paths.grouped(rows, None, {"relation": "unlinked"}, 0, 1)["count"] == 1
    assert paths.grouped(rows, {"l"}, {}, 1, 1)["rows"][0]["key"] == "two"
    con.close()


def test_stable_tie_and_cycle():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_SQL)
    con.executemany("INSERT INTO persons(id,source_file) VALUES (?,'')", [(p,) for p in "abcd"])
    con.execute("INSERT INTO records(id,source_file) VALUES ('book','')")
    for rid in ["ac", "ab", "cd", "bd"]:
        con.execute("INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,source_file) "
                    "VALUES (?,'couple',?,?,'partner','')", (rid, *rid))
        con.execute("INSERT INTO relationship_evidence VALUES (?, 'book','doc','','')", (rid,))
    paths = Paths(con, "a", [])
    assert [s["id"] for s in paths.path("d")] == ["a", "b", "d"]
    assert paths.info("absent")["relation"] == "missingPerson"
    con.close()


def test_common_witness_is_only_a_lead():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_SQL)
    con.executemany("INSERT INTO persons(id,source_file) VALUES (?,'')", [(p,) for p in ("root", "guest", "jules")])
    for key in ("root", "jules"):
        con.execute("INSERT INTO records(id,source_file) VALUES (?,'')", (key,))
        con.execute("INSERT INTO events(id,kind,source_file) VALUES (?,'marriage','')", (key,))
        con.execute("INSERT INTO event_evidence(event_id,record_id,source_file) VALUES (?,?,'')", (key, key))
        con.executemany("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,?,'')",
                        [(key, key, "principal"), (key, "guest", "witness")])
    paths = Paths(con, "root", [])
    assert paths.info("jules")["lead"]["id"] == "guest"
    assert paths.info("jules")["distance"] is None
    assert paths.path("jules") == []
    con.close()
