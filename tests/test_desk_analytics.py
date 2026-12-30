import json
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core import audit, branches, db, reasoner  # noqa: E402
from engine.core.desk_analytics import Analytics  # noqa: E402


@pytest.fixture
def snapshot(tmp_path):
    con = db.connect_db(str(tmp_path / "projection.sqlite"))
    db._init_schema(con)
    yield con
    con.close()


@pytest.fixture
def family(snapshot):
    con = snapshot
    project = {"root_person_id": "p1", "adapters": ["fr"], "lineages": [
        {"slug": "one", "name": "Vale", "anchor_person_id": "p1", "forms": ["Vale"]},
        {"slug": "two", "name": "Vale north", "anchor_person_id": "p1", "forms": ["Vale"]},
    ]}
    con.execute("INSERT INTO _meta VALUES ('project_json', ?)", (json.dumps(project),))
    con.execute("INSERT INTO _file_manifest VALUES ('project.json','project',0,1,'abc')")
    con.execute("""INSERT INTO surnames VALUES ('one','{"names":["Vall"]}','')""")
    con.executemany("INSERT INTO persons(id, full_name, surname, source_file) VALUES (?,?,?,'')",
                    [(f"p{i}", f"Person {i}", surname) for i, surname in enumerate(
                        ["Vale", "Vale", "Moss", "Vale", "Vale", "Vale", "Vale", "Vale", "Vale",
                         "Vale", "Vall", "Other"], 1)])
    con.execute("""UPDATE persons SET extra_json='{"unnamed_parents":{"father":"unknown in register"}}'
                   WHERE id='p2'""")
    con.executemany("""INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,status,source_file)
                       VALUES (?, 'parent_child', ?, ?, ?, ?, '')""", [
        ("r1", "p2", "p1", "father", "accepted"), ("r2", "p3", "p1", "mother", "accepted"),
        ("r3", "p4", "p2", "mother", "accepted"), ("r4", "p4", "p3", "mother", "accepted"),
        ("r5", "p5", "p2", "father", "disputed"), ("r6", "p3", "p2", "adoptive_father", "accepted"),
        ("r7", "p2", "p6", "father", "accepted"), ("r8", "p6", "p7", "father", "accepted"),
        ("r9", "p8", "p9", "father", "accepted"), ("r10", "p9", "p10", "father", "accepted"),
        ("r11", "p2", "p11", "father", "accepted"),
    ])
    con.execute("INSERT INTO relationship_evidence(relationship_id,confidence,source_file) VALUES ('r1','prob','')")
    con.executemany("""INSERT INTO branches(id,line_slug,slug,name,founder_ids_json,source_file)
                       VALUES (?,?,?,?,?,'')""", [
        ("a", "one", "brook", "Brook", '["p8"]'), ("b", "one", "bank", "Bank", '["p9"]'),
        ("c", "two", "brook", "Brook", '["p8"]'),
    ])
    con.execute("INSERT INTO places(id, name, source_file) VALUES ('town','Town','')")
    con.execute("INSERT INTO records(id, source_file) VALUES ('rec','')")
    con.execute("INSERT INTO events(id,kind,source_file) VALUES ('ev','birth','')")
    con.executemany("""INSERT INTO event_participants(event_id,person_id,role,source_file)
                       VALUES ('ev',?,?,'')""", [("p12", "witness"), ("p1", "principal")])
    con.execute("INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('ev','rec','')")
    con.execute("INSERT INTO search_log(id,outcome,source_file) VALUES ('log','limited','')")
    con.execute("INSERT INTO search_log_persons VALUES ('log','p12','witness','id','')")
    db._recompute_derived(con, db.load_ontology(["fr"]))
    con.execute("UPDATE person_computed SET is_living=(person_id='p1')")
    con.execute("""UPDATE person_computed SET birth_year=1880, birth_precision='about', birth_place_id='town',
                   birth_place_derived=1, death_year=1940, death_place_id='unknown' WHERE person_id='p2'""")
    con.execute("UPDATE person_computed SET est_birth_min=1910 WHERE person_id='p12'")
    branches.recompute(con)
    return con


def test_group_memberships_and_intersection(family, tmp_path):
    desk = Analytics(family, str(tmp_path))
    everyone = desk.members({})
    assert len(everyone) == 12
    direct, main, outside = desk.groups({}, "connection")
    assert direct["ids"] == {"p1", "p2", "p3", "p4"}
    assert main["ids"] == {"p6", "p7", "p11"}
    assert outside["ids"] == everyone - direct["ids"] - main["ids"]
    one, two, unmatched = desk.groups({}, "lineage")
    assert one["ids"] == two["ids"] | {"p11"}
    assert unmatched["ids"] == {"p3", "p12"}
    scope = {"lineage": one["key"]}
    groups = desk.groups(scope, "branch")
    assert len({g["key"] for g in groups}) == len(groups)
    assert len([g for g in groups if g["kind"] == "unlinked"]) == 2
    parts = {g["kind"]: g for g in groups if g["lineage"] == "one"}
    assert parts["line"]["ids"] == {"p1", "p2", "p4"}
    assert parts["side"]["ids"] == {"p6", "p7"}
    assert parts["twig"]["ids"] == {"p11"}
    assert parts["rest"]["ids"] == {"p5"}
    assert parts["unlinked"]["ids"] == {"p8", "p9", "p10"}
    assert parts["part"]["ids"] == {"p9", "p10"}
    assert parts["part"]["parent"] == parts["unlinked"]["key"]
    assert desk.summary(everyone)["unlinked"] == 3
    assert desk.members(dict(scope, branch=parts["part"]["key"])) == {"p9", "p10"}
    empty = desk.members(dict(scope, branch=parts["part"]["key"], connection=main["key"]))
    assert empty == set()
    assert desk.summary(empty)["people"] == 0
    assert desk.groups({"connection": direct["key"]}, "lineage")[0]["ids"] == {"p1", "p2", "p4"}
    assert desk.members({}) == everyone
    with pytest.raises(ValueError):
        desk.members({"lineage": "bad"})
    with pytest.raises(ValueError):
        desk.groups({}, "invalid")


def test_field_counts_and_details(family, tmp_path):
    desk = Analytics(family, str(tmp_path))
    summary = desk.summary(desk.members({}))
    assert (summary["events"], summary["records"]) == (1, 1)
    assert summary["fields"] == {"birth_year": 1, "birth_place": 1, "death_year": 1, "death_place": 0,
                                 "parents": 1, "source": 2}
    for field, filled in summary["fields"].items():
        missing = desk.page(None, "missing", field, 0, 100)
        assert missing["total"] == len(missing["rows"]) == 12 - filled
    scope = {"p2", "p12"}
    assert desk.summary(scope)["events"] is desk.summary(scope)["records"] is None
    rows = {r["id"]: r for r in desk.page(scope, "missing", "parents", 0, 2)["rows"]}
    assert rows["p2"]["birth_place_derived"] and rows["p2"]["birth_place"] == "Town"
    assert rows["p2"]["birth_precision"] == "about"
    assert rows["p2"]["disputed"] == {"father": ["p5"]}
    assert rows["p2"]["unnamed"] == {"father": "unknown in register"}
    assert rows["p12"]["birth_year"] is None
    assert rows["p12"]["sources"][0]["role"] == "witness"
    assert desk.page(scope, "people", "", 1, 1)["rows"] == list(rows.values())[1:]
    assert desk.page(scope, "people", "", 2, 1) == {"total": 2, "rows": []}
    for args in [("bad", "", 0, 10), ("missing", "unknown", 0, 10), ("people", "", -1, 1),
                 ("people", "", 0, 0), ("people", "", 0, 101)]:
        with pytest.raises(ValueError):
            desk.page(None, *args)


def test_missing_profiles_keep_raw_names_and_only_projected_claims(family, tmp_path):
    family.executemany("UPDATE persons SET full_name=? WHERE id=?",
                       [("", "p3"), ("Vale", "p4"), ("Vale ?", "p5"), ("?", "p6")])
    family.execute("""UPDATE persons SET name_variants_json='[{"name":"Vail"}]',
                      extra_json='{"name_status":{"kind":"never_named","record_id":"hidden"}}'
                      WHERE id='p4'""")
    family.execute("""UPDATE person_computed SET reader_facts_json='{"name_status":"unknown"}'
                      WHERE person_id='p4'""")
    family.execute("""UPDATE person_computed SET reader_facts_json='{"name_status":"never_named","birth_outcome":"stillborn"}'
                      WHERE person_id='p3'""")
    desk = Analytics(family, str(tmp_path))
    ids = {"p2", "p3", "p4", "p5", "p6"}
    missing = desk.page(ids, "missing", "birth_place", 0, 10)
    assert missing["total"] == 4
    assert [row["full_name"] for row in missing["rows"]] == ["", "?", "Vale", "Vale ?"]
    assert missing["rows"][0]["birth_outcome"] == "stillborn"
    assert desk.profile("p3")["name_status"] == "never_named"
    assert desk.profile("p4")["name_status"] == "unknown"
    assert desk.profile("p4")["variants"] == ["Vail"]
    assert "hidden" not in json.dumps(missing)
    assert not desk.profile("p6").get("name_status")
    assert not desk.profile("p6").get("birth_outcome")
    for query, expected in [("p3", ["p3"]), ("Vale", ["p4", "p5"]), ("?", ["p6", "p5"]), ("stillborn", [])]:
        assert [r["id"] for r in desk.page(ids, "people", query, 0, 10)["rows"]] == expected


def test_ancestor_positions_weak_links_and_ends(family, tmp_path):
    desk = Analytics(family, str(tmp_path))
    positions = desk.summary({"p4"})["generations"]
    assert len(positions) == 1
    assert (positions[0]["gen"], positions[0]["known"], positions[0]["possible"]) == (2, 2, 4)
    weak = desk.page({"p1"}, "weak_links", "", 0, 10)
    assert weak["total"] == desk.summary({"p1"})["weak_links"] == 2
    assert weak["rows"][0]["ancestors_behind"] == 2
    ends = desk.page(None, "line_ends", "", 0, 10)
    assert ends["total"] == desk.summary(None)["line_ends"] == 3
    assert desk.page({"p4"}, "line_ends", "", 0, 1)["rows"][0]["group"] == "no_item"
    assert desk.page({"p2"}, "line_ends", "", 0, 1)["rows"][0]["group"] == "unnamed"


def test_line_ends_use_question_status_in_the_same_projection(family, tmp_path):
    family.executemany("INSERT INTO research_items(id,title,status,source_file) VALUES (?,?,?,'')",
                       [("q3", "Find father", "uzavreno"), ("q4", "Find parents", "probiha")])
    family.executemany("INSERT INTO research_item_persons VALUES (?,?,'')",
                       [("q3", "p3"), ("q3", "p4"), ("q4", "p4"), ("q4", "p4")])
    desk = Analytics(family, str(tmp_path))
    family.execute("UPDATE research_items SET status='uzavreno'")
    rows = desk.page(None, "line_ends", "", 0, 10)["rows"]
    assert [row["group"] for row in rows] == ["open_item", "closed_items", "unnamed"]
    assert [item["id"] for item in rows[0]["items"]] == ["q4", "q3"]


def test_check_replaces_main_only_results_without_writes(family, tmp_path):
    family.executemany("INSERT INTO events(id,kind,year,precision,source_file) VALUES (?,?,?,'year','')",
                       [("born", "birth", 1900), ("died", "death", 1850)])
    family.executemany("""INSERT INTO event_participants(event_id,person_id,role,source_file)
                          VALUES (?,'p12','principal','')""", [("born",), ("died",)])
    db._recompute_derived(family, db.load_ontology(["fr"]))
    family.execute("UPDATE events SET orig_calendar='republican', date_iso='1898-01-02' WHERE id='ev'")
    family.execute("""INSERT INTO exceptions(id,rule_id,entity_ids_json,reason,source_file)
                      VALUES ('ok','historical_regime_mismatch','["ev"]','Verified calendar','')""")
    reasoner.run_reasoner(family, only_main_component=True)
    assert not family.execute("SELECT id FROM reasoner_findings WHERE rule_id='death_before_birth'").fetchall()
    family.execute("PRAGMA query_only=ON")
    changes = family.total_changes
    with patch.object(reasoner, "run_reasoner", wraps=reasoner.run_reasoner) as run:
        desk = Analytics(family, str(tmp_path))
        summary = desk.summary({"p12"})
        check = summary["ontology"]
        assert check["status"] == "full" and check["population"] == 12
        assert check["checked_at"] and check["source_revision"] and check["rule_version"]
        assert check["hard"] and summary["flags"] == check["hard"] + check["soft"]
        assert desk.page({"p12"}, "ontology", "flags", 0, 5)["total"] == summary["flags"]
        assert desk.page({"p12"}, "ontology", "death_before_birth", 0, 5)["total"] == 1
        assert check["exceptions"] == 1
        exceptions = desk.page({"p12", "p1"}, "ontology", "exceptions", 0, 5)
        assert exceptions["total"] == 1
        assert exceptions["rows"][0]["exception_reason"] == "Verified calendar"
        assert exceptions["rows"][0]["person_ids"] == ["p1", "p12"]
        assert desk.page({"p1"}, "ontology", "historical_regime_mismatch", 0, 5)["total"] == 1
        assert desk.page({"p12"}, "audit", "", 0, 5)["rows"][0]["code"] == "incomplete_search"
        assert desk.summary({"p12"})["audit"] == 1
        assert run.call_count == 1
        assert set(run.call_args.kwargs["ont"].adapters) == {"fr"}
    assert family.total_changes == changes


def test_unlinked_findings_and_relationship_scope(family, tmp_path):
    result = reasoner.run_reasoner(family, write_results=False)
    result["soft"] = [reasoner.Finding("soft", "check_link", ["r1"], "Check", ["why"]).to_dict()]
    result["info"] = [reasoner.Finding("info", "check_place", ["town"], "Check").to_dict()]
    result["soft_count"] = result["info_count"] = 1
    with patch.object(reasoner, "run_reasoner", return_value=result):
        desk = Analytics(family, str(tmp_path))
    assert desk.summary({"p1", "p2"})["ontology"]["soft"] == 1
    assert desk.page({"p2"}, "ontology", "soft", 0, 1)["rows"][0]["explanation_chain"] == ["why"]
    assert desk.page({"p2"}, "ontology", "info", 0, 1)["total"] == 0
    assert desk.page(None, "ontology", "", 0, 10)["total"] == 2
    assert desk.summary(None)["ontology"]["rules"] == [
        {"rule_id": "check_link", "severity": "soft", "count": 1},
        {"rule_id": "check_place", "severity": "info", "count": 1}]


def test_active_and_accepted_findings_have_separate_rule_pages(family, tmp_path):
    family.execute("""INSERT INTO events(id,kind,orig_calendar,date_iso,source_file)
                      VALUES ('unplaced','birth','republican','1899-02-01','')""")
    family.execute("UPDATE events SET orig_calendar='republican', date_iso='1898-01-02' WHERE id='ev'")
    family.execute("""INSERT INTO exceptions(id,rule_id,entity_ids_json,reason,source_file)
                      VALUES ('ok','historical_regime_mismatch','["ev"]','Verified calendar','')""")
    desk = Analytics(family, str(tmp_path))
    rules = desk.summary(None)["ontology"]["rules"]
    assert {rule["severity"] for rule in rules} == {"soft", "exceptions"}
    for rule in rules:
        value = rule["severity"] + ":" + rule["rule_id"]
        page = desk.page(None, "ontology", value, 0, 10)
        assert page["total"] == rule["count"] == 1
        assert page["rows"][0]["level"] == rule["severity"]


def test_research_audit_checks_incomplete_searches_and_confirmed_people(family, tmp_path):
    family.execute("INSERT INTO search_log(id,kind,outcome,source_file) VALUES ('internal','merge','limited','')")
    family.execute("INSERT INTO search_log_persons VALUES ('internal','p2','principal','id','')")
    family.execute("INSERT INTO research_items(id,title,source_file) VALUES ('q','','')")
    family.execute("INSERT INTO research_item_persons VALUES ('q','p2','')")
    coverage = dict(repository="Town", access="script", checked="index", results=5)
    for lid, rows in (("read", 5), ("truncated", 2)):
        family.execute("INSERT INTO search_log(id,outcome,coverage_json,source_file) VALUES (?,'not_found',?,'')",
                       (lid, json.dumps([dict(coverage, rows_reviewed=rows)])))
        family.execute("INSERT INTO search_log_persons VALUES (?,'p2','principal','id','')", (lid,))
        family.execute("INSERT INTO search_log_persons VALUES (?,'p1','principal','name','')", (lid,))
    desk = Analytics(family, str(tmp_path))
    findings = desk.page({"p2"}, "audit", "", 0, 10)["rows"]
    assert {row["code"] for row in findings if row["category"] == "research"} == {
        "incomplete_search", "research_missing_title"}
    assert [row["entity_ids"] for row in findings if row["code"] == "incomplete_search"] == [["truncated"]]
    assert not desk.page({"p1"}, "audit", "", 0, 10)["rows"]


def test_missing_projection_does_not_count_as_outside(snapshot, tmp_path):
    snapshot.execute("INSERT INTO persons(id,source_file) VALUES ('p','')")
    with pytest.raises(ValueError, match="Incomplete person projection"):
        Analytics(snapshot, str(tmp_path))


def test_missing_regional_rules_are_partial(snapshot, tmp_path):
    snapshot.execute("""INSERT INTO _meta VALUES ('project_json','{"adapters":["absent"]}')""")
    summary = Analytics(snapshot, str(tmp_path)).summary(None)
    assert summary["ontology"]["status"] == "partial"
    assert summary["flags"] == 0 and summary["ontology"]["missing"] == ["absent"]
    assert summary["ontology"]["source_revision"] is None


def test_unavailable_audit_is_separate_from_ontology(family, tmp_path):
    with patch.object(audit, "run_audit", side_effect=ValueError("Invalid input")):
        desk = Analytics(family, str(tmp_path))
    summary = desk.summary(None)
    assert summary["ontology"]["status"] == "full"
    assert summary["audit"] is None
    assert desk.page(None, "audit", "", 0, 10) == {"total": None, "rows": []}


@pytest.mark.parametrize("kwargs,status", [
    ({"side_effect": RuntimeError("unavailable")}, "failed"),
    ({"return_value": {"hard": [], "soft": []}}, "failed"),
])
def test_unknown_check_is_not_clean(snapshot, tmp_path, kwargs, status):
    with patch.object(reasoner, "run_reasoner", **kwargs):
        desk = Analytics(snapshot, str(tmp_path))
    summary = desk.summary(None)
    assert summary["ontology"]["status"] == status
    assert summary["ontology"]["hard"] is summary["flags"] is None
    assert desk.page(None, "ontology", "", 0, 10) == {"total": None, "rows": []}


def test_missing_root_has_no_direct_line_reports(snapshot, tmp_path):
    desk = Analytics(snapshot, str(tmp_path))
    summary = desk.summary(None)
    assert summary["ontology"]["status"] == "full"
    assert summary["weak_links"] is summary["line_ends"] is None
    assert desk.page(None, "weak_links", "", 0, 10) == {"total": None, "rows": []}


def test_many_branches(snapshot, tmp_path):
    con = snapshot
    con.execute("""INSERT INTO _meta VALUES ('project_json','{"lineages":[{"slug":"vale"}]}')""")
    con.executemany("INSERT INTO persons(id,full_name,source_file) VALUES (?,?,'')",
                    [(f"p{i}", f"Profile {i}") for i in range(10000)])
    con.execute("INSERT INTO person_computed(person_id) SELECT id FROM persons")
    con.executemany("""INSERT INTO derived_branches(line_slug,position,slug,kind,root_person_id,people,name)
                       VALUES ('vale',?,?,'unlinked',?,10,?)""",
                    [(i, f"b{i}", f"p{i*10}", f"Family {i}") for i in range(1000)])
    con.executemany("""INSERT INTO derived_branch_members(line_slug,person_id,part,branch_slug,year)
                       VALUES ('vale',?,'unlinked',?,1800)""", [(f"p{i}", f"b{i//10}") for i in range(10000)])
    start = perf_counter()
    desk = Analytics(con, str(tmp_path))
    built = perf_counter()
    groups = desk.groups({}, "branch")
    counts = [desk.summary(g["ids"])["people"] for g in groups]
    grouped = perf_counter()
    ids = desk.members({"branch": groups[-1]["key"]})
    filtered = perf_counter()
    page = desk.page(ids, "missing", "birth_year", 0, 5)
    size = len(json.dumps(page).encode())
    elapsed = perf_counter()
    assert counts == [10] * 1000
    assert len(ids) == page["total"] == 10 and len(page["rows"]) == 5
    assert size < 10000
    print(f"10k profiles: build {built-start:.4f}s, group and summarize {grouped-built:.4f}s, "
          f"filter {filtered-grouped:.6f}s, page and encode {elapsed-filtered:.6f}s, {size} bytes")


def test_line_ends_keep_report_people_and_searches(family, tmp_path):
    ends = Analytics(family, str(tmp_path)).page(None, "line_ends", "", 0, 10)["rows"]
    assert all("searches" in end for end in ends)
    assert any(end["weakest_link"]["child"]["full_name"] for end in ends if end["weakest_link"])


def test_surname_comparison_does_not_normalize_every_pair(snapshot):
    snapshot.executemany("INSERT INTO persons(id,given_name,surname,source_file) VALUES (?,?, 'Vale', '')",
                         [(str(i), f"Name {i}") for i in range(120)])
    with patch.object(audit, "fold_ascii", wraps=audit.fold_ascii) as normalize:
        assert audit.check_duplicates(snapshot) == []
        assert normalize.call_count <= 240


def test_partial_rules_keep_valid_findings(family, tmp_path):
    family.execute("""UPDATE _meta SET value='{"adapters":["fr","absent"]}' WHERE key='project_json'""")
    result = reasoner.run_reasoner(family, write_results=False)
    result["soft"] = [reasoner.Finding("soft", "check_link", ["r1"], "Check").to_dict()]
    result["soft_count"] = 1
    with patch.object(reasoner, "run_reasoner", return_value=result):
        desk = Analytics(family, str(tmp_path))
    check = desk.summary({"p1"})["ontology"]
    assert check["status"] == "partial" and check["missing"] == ["absent"]
    assert check["soft"] == check["affected"] == 1
    assert desk.page(None, "ontology", "soft", 0, 5)["total"] == 1
    valid = result["soft"][0]
    for bad in (None, dict(valid, exception_id=[]), dict(valid, exception_id=4)):
        result["soft"] = [bad]
        with patch.object(reasoner, "run_reasoner", return_value=result):
            assert Analytics(family, str(tmp_path)).summary(None)["flags"] is None


def test_private_profile_relationships_and_family_visibility(family, tmp_path, monkeypatch):
    monkeypatch.setenv("GENEALOGY_DESK_FAMILY_ORIGIN", "https://family.invalid")
    family.execute("UPDATE persons SET privacy='restricted' WHERE id='p3'")
    family.execute("UPDATE person_computed SET profile_url='//elsewhere.invalid/' WHERE person_id='p4'")
    family.execute("UPDATE records SET title='Birth book' WHERE id='rec'")
    family.execute("INSERT INTO person_records(person_id,record_id,via,role) VALUES ('p1','unavailable','event','principal')")
    desk = Analytics(family, str(tmp_path))
    assert desk.page(None, "people", "ToWN", 0, 10)["total"] == 1
    assert desk.page({"p1"}, "people", "Town", 0, 10)["total"] == 0
    profile = desk.profile("p2")
    assert profile["family_url"].startswith("https://family.invalid/")
    assert any(r["id"] == "p5" and r["status"] == "disputed" for r in profile["related"])
    assert any(r["id"] == "p1" and r["role"] == "child" for r in profile["related"])
    assert desk.profile("p1")["sources"][0]["title"] == "Birth book"
    assert desk.record_ids("p1") == {"rec"}
    for pid in ("p1", "p3", "p4"):
        assert not desk.profile(pid)["family_url"]
    assert desk.profile("p12")["issues"]["audit"]["rows"][0]["code"] == "incomplete_search"
    family.execute("""UPDATE _meta SET value=json_set(value, '$.living_policy.show_on_web', json('true'))
                      WHERE key='project_json'""")
    visible = Analytics(family, str(tmp_path))
    assert visible.profile("p1")["family_url"].startswith("https://family.invalid/")
    assert not visible.profile("p3")["family_url"]
