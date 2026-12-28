import json

import pytest
from test_connection_index import act, family, link, people, ready

from engine.core.connections import query


def test_ada_and_bram():
    c = ready(family())
    c.execute("PRAGMA query_only=ON")
    for mode, ids in [("person", ["ella"]), ("person", ["bram"]), ("between", ["ada", "bram"]), ("scan", [])]:
        result = query(c, mode, ids)
        assert not c.in_transaction
        assert result["status"] == "ok"
        (g,) = result["groups"]
        assert g["ids"] == ["ada", "bram"]
        assert g["via"] == ["cora", "iris"]
        assert g["connections"] == 2
        assert {a["record_id"] for a in g["appearances"]} == {"fern_42", "brook_17"}
        assert "godparent" in g["note"] and "mother" in g["note"] and "brook_17" in g["note"]
        assert any(step["relationship_id"] == "rel_cora_bram" for step in g["steps"])
        assert json.loads(json.dumps(result)) == result
    c.execute("BEGIN")
    assert query(c, "between", ["ella", "ada"])["status"] == "already_connected"
    assert c.in_transaction
    assert query(c, "between", ["iris", "other"])["status"] == "empty"
    c.close()


@pytest.mark.parametrize(
    "reason", ["same_record", "same_event", "superseded", "disputed", "uncited", "hidden", "namesake"]
)
def test_false_connections(reason):
    c = family()
    c.execute("DELETE FROM event_participants WHERE person_id='cora'")
    if reason == "same_record":
        c.execute("UPDATE event_evidence SET record_id='fern_42' WHERE event_id='b'")
    elif reason == "same_event":
        c.execute("DELETE FROM event_evidence WHERE event_id='b'")
        c.execute(
            "INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('a','bram','principal','')"
        )
        c.execute("INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('a','brook_17','')")
    elif reason == "uncited":
        c.execute("DELETE FROM event_evidence WHERE event_id='a'")
    elif reason == "hidden":
        c.execute("UPDATE persons SET living_override=1 WHERE id='iris'")
    elif reason == "namesake":
        c.execute("UPDATE event_participants SET person_id='other' WHERE event_id='b' AND person_id='iris'")
    else:
        c.execute("UPDATE events SET status=? WHERE id='b'", (reason,))
    assert query(ready(c), "scan", [])["groups"] == []
    c.close()


def test_fold_and_expand():
    c = family()
    c.execute("DELETE FROM event_participants WHERE person_id='cora'")
    people(c, {"zz": "Zed Hill"})
    act(c, "3", "zz", "iris")
    act(c, "4", "max", "iris")
    ready(c)
    assert query(c, "person", ["ada"])["status"] == "frequent_only"
    assert query(c, "scan", [], frequent_only=True)["frequent"]["rows"][0]["families"] == 4
    assert query(c, "between", ["bram", "max"])["groups"][0]["via"] == ["iris"]
    result = query(c, "scan", [], expand=["iris"], limit=2, offset=2)
    assert result["page"] == {"offset": 2, "limit": 2, "total": 6, "returned": 2, "next_offset": 4}
    assert all(r["tied"] for r in result["groups"])
    assert [r["ids"] for r in result["groups"]] == [["ada", "zz"], ["bram", "max"]]
    for pair in query(c, "scan", [], expand=["iris"])["groups"]:
        direct = query(c, "between", pair["ids"])["groups"][0]
        assert pair["appearances"] == direct["appearances"]
    with pytest.raises(ValueError):
        query(c, "scan", [], evidence=result["groups"][0]["key"])
    with pytest.raises(ValueError):
        query(c, "person", ["max"], expand=["unknown"])
    c.close()


def test_grouped_evidence():
    c = family()
    c.execute("DELETE FROM event_evidence")
    for i in range(100):
        act(c, f"l{i}", "ada", "iris")
        act(c, f"r{i}", "bram", "iris", role="witness")
    ready(c)
    result = query(c, "person", ["ada"])
    (group,) = result["groups"]
    assert group["evidence_count"] == 200 and len(group["appearances"]) == 5
    assert result["warnings"]
    seen = set()
    for offset in (0, 100):
        page = query(c, "person", ["ada"], evidence=group["key"], offset=offset, limit=100)
        seen.update(r["record_id"] for r in page["groups"][0]["appearances"])
    assert len(seen) == 200
    with pytest.raises(ValueError):
        query(c, "person", ["bram"], evidence=group["key"])
    c.close()


def branches_fixture():
    c = family()
    c.execute(
        "UPDATE _meta SET value=?",
        (
            json.dumps(
                {
                    "root_person_id": "ada",
                    "lineages": [
                        {"slug": s, "forms": ["Fern"], "anchor_person_id": "ada"} for s in ("first", "second")
                    ],
                }
            ),
        ),
    )
    people(c, {"fern1": "Erin Fern", "fern2": "Eta Fern", "fern3": "Ed Fern"})
    link(c, "fern1", "fern2")
    link(c, "fern2", "fern3")
    act(c, "d", "fern1", "iris")
    act(c, "e", "fern3", "other")
    act(c, "f", "max", "other")
    for s in ("first", "second"):
        for slug, pid in [("away", "fern1"), ("small", "fern2")]:
            c.execute(
                "INSERT INTO branches(id,line_slug,slug,name,founder_ids_json,source_file) VALUES (?,?,?,?,?,'')",
                (s + slug, s, slug, slug, json.dumps([pid])),
            )
    return ready(c)


def test_branch_includes_parts_and_marks_direct_line():
    c = branches_fixture()
    for line in ["first", "second"]:
        result = query(c, "branch", [line, "away"])
        assert {tuple(g["ids"]) for g in result["groups"] if g["to_line"]} == {("ada", "fern1")}
        (sub,) = query(c, "branch", [line, "small"])["groups"]
        assert sub["ids"] == ["fern1", "max"] and not sub["to_line"]
    c.execute("UPDATE persons SET privacy='restricted' WHERE id='fern1'")
    with pytest.raises(ValueError):
        query(c, "branch", ["first", "away"])
    c.close()


def test_one_act_cannot_create_folded_leads():
    c = family()
    c.execute("DELETE FROM event_participants WHERE person_id='cora'")
    act(c, "third", "max", "iris")
    act(c, "fourth", "other", "iris")
    c.execute("UPDATE event_evidence SET record_id='fern_42'")
    for mode, ids in [("scan", []), ("person", ["ada"])]:
        result = query(ready(c), mode, ids)
        assert result["status"] == "empty" and result["frequent"]["total"] == 0
    c.close()


def test_note_keeps_date_place_and_best_citation_confidence():
    c = family()
    c.execute("UPDATE events SET date_iso='1880-06-02',precision='exact' WHERE id='a'")
    c.execute("UPDATE event_evidence SET confidence='fam' WHERE event_id='a'")
    c.execute("INSERT INTO event_evidence VALUES ('a','fern_42','prob','','')")
    (group,) = query(ready(c), "person", ["ada"])["groups"]
    assert group["appearances"][0]["confidence"] == "prob"
    assert "1880-06-02" in group["note"] and "Fernford" in group["note"]
    c.close()


@pytest.mark.parametrize(
    "mode,ids",
    [
        ("person", ["ada"]),
        ("between", ["ada", "bram"]),
        ("record", ["fern_42"]),
        ("witness", ["iris"]),
        ("branch", ["first", "away"]),
        ("scan", []),
        ("house", ["east"]),
        ("place", ["fern"]),
        ("organization", ["guild"]),
    ],
)
def test_no_eligible_evidence(mode, ids):
    from test_connection_context import context

    c = context(branches_fixture())
    c.execute("DELETE FROM event_evidence")
    result = query(c, mode, ids)
    assert result["status"] == "empty" and result["page"]["total"] == 0
    assert result["groups"] == []
    c.close()
