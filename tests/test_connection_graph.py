from contextlib import closing

import pytest
from test_connection_index import family, link, people, ready

from engine.core.connections import query


def test_strongest_path_and_weakest_steps():
    with closing(family()) as c:
        link(c, "ella", "max", "spouse", record="fern_42")
        link(c, "max", "ada", "father", record="fern_42")
        c.execute("UPDATE relationship_evidence SET confidence='prob' WHERE relationship_id='rel_max_ada'")
        ready(c)
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        short, best = query(c, "explain", ["ada", "ella"])["groups"]
        assert c.in_transaction
        assert short["route"] == "shortest" and short["weakest"] == ["rel_ella_ada"]
        assert short["observations"][0]["uncited"]
        assert best["route"] == "best_supported" and best["weakest"] == ["rel_max_ada"]
        assert best["shared_records"] == ["fern_42"]
        assert best["observations"][0]["citations"][0]["record_kind"] == "baptism"
        assert best["observations"][0]["from"] == "max"


def test_social_routes_and_no_path():
    with closing(family()) as c:
        ready(c)
        assert not query(c, "explain", ["ada", "max"])["groups"]
        (direct,) = query(c, "explain", ["iris", "ada"])["groups"]
        assert direct["kind"] == "social" and direct["observations"][0]["role"] == "godparent"
        paths = query(c, "explain", ["ella", "bram"])["groups"]
        assert {p["via"] for p in paths} == {"iris", "cora"}
        shared = next(p for p in paths if p["via"] == "iris")
        assert shared["record_ids"] == ["brook_17", "fern_42"]
        assert shared["observations"][0]["relationship_id"] == "rel_ella_ada"
        with pytest.raises(ValueError, match="unavailable"):
            query(c, "explain", ["iris", "hidden"])


def test_graph_evidence_pages():
    with closing(family()) as c:
        chain = [f"child{i}" for i in range(8)]
        people(c, {p: p for p in chain})
        for a, b in zip(chain, chain[1:]):
            link(c, a, b)
        ready(c)
        ids = [chain[0], chain[-1]]
        (group,) = query(c, "explain", ids)["groups"]
        assert group["evidence_count"] == 7 and len(group["observations"]) == 5
        page = query(c, "explain", ids, evidence=group["key"], offset=5, limit=1)
        assert page["page"]["next_offset"] == 6 and page["page"]["returned"] == 1
        with pytest.raises(ValueError):
            query(c, "explain", ids[::-1], evidence=group["key"])
