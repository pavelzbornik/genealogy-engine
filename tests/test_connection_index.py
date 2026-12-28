"""Small synchronized families. IDs, people and places are fictional."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core import db
from engine.core.connection_index import Index


def people(c, names):
    c.executemany(
        "INSERT INTO persons(id, full_name, surname, living_override, source_file) VALUES (?,?,?,0,'')",
        [(pid, name, name.split()[-1]) for pid, name in names.items()],
    )


def link(c, a, b, role="mother", status="accepted", record=None):
    rid = f"rel_{a}_{b}"
    c.execute(
        """INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,status,source_file)
                 VALUES (?,?,?,?,?,?,'')""",
        (rid, "couple" if role == "spouse" else "parent_child", a, b, role, status),
    )
    if record:
        c.execute("INSERT INTO relationship_evidence VALUES (?,?,'doc','','')", (rid, record))


def act(
    c,
    eid,
    subject,
    *guests,
    role="godparent",
    kind="baptism",
    year=1880,
    rid=None,
    status="accepted",
    place="fern",
    address=None,
    org=None,
    subject_role="principal",
):
    rid = rid or "r_" + eid
    c.execute(
        "INSERT OR IGNORE INTO records(id,kind,year,volume_id,source_file) VALUES (?,?,?,'v','')",
        (rid, kind, year),
    )
    c.execute(
        """INSERT INTO events(id,kind,year,precision,place_id,address_id,organization_id,status,source_file)
                 VALUES (?,?,?,'year',?,?,?,?,'')""",
        (eid, kind, year, place, address, org, status),
    )
    c.executemany(
        "INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,?,'')",
        [(eid, subject, subject_role)] + [(eid, g, role) for g in guests],
    )
    c.execute(
        "INSERT INTO event_evidence(event_id,record_id,confidence,source_file) VALUES (?,?,'doc','')", (eid, rid)
    )


def ready(c):
    db._split_private_records(c)
    db._recompute_derived(c, db.load_ontology(["cz", "fr", "it"]))
    c.commit()
    return c


def family(path=":memory:"):
    c = db.connect_db(str(path))
    db._init_schema(c)
    c.execute(
        "INSERT INTO _meta VALUES ('project_json',?)",
        (json.dumps({"root_person_id": "ada", "living_policy": {"show_on_web": True}}),),
    )
    c.execute("INSERT INTO volumes(id,portal,source_file) VALUES ('v','iiif','')")
    c.executemany(
        "INSERT INTO places(id,name,source_file) VALUES (?,?,'')", [("fern", "Fernford"), ("brook", "Brookmere")]
    )
    people(
        c,
        {
            "ada": "Ada Fern",
            "ella": "Ella Fern",
            "bram": "Bram Pool",
            "cora": "Cora Pool",
            "iris": "Iris Lark",
            "other": "Iris Lark",
            "max": "Max Doe",
        },
    )
    act(c, "a", "ada", "cora", "iris", rid="fern_42")
    act(c, "b", "bram", "iris", place="brook", rid="brook_17", year=1883)
    c.execute(
        "INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('b','cora','mother','')"
    )
    link(c, "ella", "ada")
    link(c, "cora", "bram", record="brook_17")
    return c


def test_index_paths_and_evidence():
    c = family()
    link(c, "ada", "max", "adoptive_mother")
    link(c, "max", "ella", "spouse")
    link(c, "iris", "other", "spouse", "disputed")
    c.execute("INSERT INTO event_evidence SELECT * FROM event_evidence")
    g = Index(ready(c))
    assert g.family["max"] == "ada" and g.family["other"] != g.family["iris"]
    assert g.path("max", "ada")[0]["role"] == "adoptive_mother"
    assert g.path("ada", "ella")[0]["uncited"]
    assert g.path("bram", "cora")[0]["citations"] == [{"record_id": "brook_17", "confidence": "doc"}]
    assert len(g.rows) == 6
    row = g.describe(next(r for r in g.rows if r.participant == "iris" and r.event == "b"))
    assert (row["year"], row["precision"], row["role"], row["confidence"]) == (1883, "year", "godparent", "doc")
    c.close()


@pytest.mark.parametrize("reason", ["living", "private", "malformed", "restricted", "record", "missing", "volume"])
def test_filtered_before_traversal(reason):
    c = family()
    link(c, "cora", "max")
    if reason == "living":
        c.execute("UPDATE persons SET living_override=1 WHERE id='cora'")
    if reason == "private":
        c.execute("UPDATE persons SET privacy='restricted' WHERE id='cora'")
    if reason == "malformed":
        c.execute("""UPDATE persons SET extra_json='{"restricted_events":42}' WHERE id='cora'""")
    if reason == "restricted":
        c.execute("""UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='bram'""")
    if reason == "record":
        c.execute("UPDATE records SET record_private=1 WHERE id='brook_17'")
    if reason == "volume":
        c.execute("UPDATE volumes SET portal='family'")
    ready(c)
    if reason == "missing":
        c.execute("DELETE FROM person_computed WHERE person_id='cora'")
    g = Index(c)
    assert "brook_17" not in g.records
    assert all(r.event != "b" for r in g.rows)
    if reason in ("living", "private", "malformed", "missing"):
        assert "cora" not in g.names and g.family["max"] != g.family["bram"]
    else:
        assert g.path("bram", "cora")[0]["uncited"]
    c.close()
