"""Link strength and line ends on the ancestor charts. All people are invented."""
from __future__ import annotations

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (ROOT, os.path.join(ROOT, "tests")) if p not in sys.path]

from engine.core.reports import chart_steps, line_end_reasons, line_ends_report, weak_links_report  # noqa: E402
from test_line_reports import FAMILY, LIVING, add_log, build, mark_unnamed, recompute, write_research  # noqa: E402


@pytest.fixture
def family():
    return build(FAMILY, LIVING)


# Steps and who stands behind an uncertain one --------------------------------------------------------------------


def test_each_link_carries_its_strength(family):
    found = chart_steps(family, "p_nora")
    links = {child_parent: s for child_parent, s in found["links"].items()}
    assert links[("p_nora", "p_paul")] == links[("p_nora", "p_jane")] == "known"     # both living
    assert links[("p_jane", "p_ida")] == "known"                                     # family knowledge, a grandparent
    assert links[("p_paul", "p_karl")] == "doc" and links[("p_karl", "p_josef")] == "prob"
    assert links[("p_matej", "p_vit")] == "mh" and links[("p_tom", "p_marie")] == "none"


def test_uncertain_people_are_those_no_solid_route_reaches(family):
    found = chart_steps(family, "p_nora")
    assert found["uncertain"] == {"p_josef", "p_matej", "p_eva", "p_vit", "p_marie"}
    assert found["ancestors"] == 13
    summary = weak_links_report(family)["summary"]
    # The report also counts the grandmother whom only the family vouches for.
    assert summary["ancestors"] == 13 and summary["ancestors"] - summary["documented_only"] == 6


def test_family_knowledge_counts_as_known_only_up_to_the_grandparents():
    con = build([("p_nora", "f", "father", "fam"), ("f", "gf", "father", "fam"), ("gf", "ggf", "father", "fam"),
                 ("ggf", "gggf", "father", "doc")])
    found = chart_steps(con, "p_nora")
    assert [found["links"][k] for k in (("p_nora", "f"), ("f", "gf"), ("gf", "ggf"))] == ["known", "known", "fam"]
    assert found["uncertain"] == {"ggf", "gggf"}


@pytest.mark.parametrize("strength,style", [(None, "none"), ("prob", "prob"), ("mh", "mh"), ("unk", "none")])
def test_other_evidence_near_the_root_stays_uncertain(strength, style):
    con = build([("p_nora", "f", "father", "doc"), ("f", "gf", "father", strength)])
    found = chart_steps(con, "p_nora")
    assert found["links"][("f", "gf")] == style and found["uncertain"] == {"gf"}


def test_a_repeated_ancestor_with_one_solid_route_is_certain():
    con = build([("p_nora", "f", "father", "doc"), ("p_nora", "m", "mother", "doc"), ("f", "gf", "father", "prob"),
                 ("m", "gf", "father", "doc"), ("gf", "ggf", "father", "doc")])
    assert chart_steps(con, "p_nora")["uncertain"] == set()


def test_a_chart_can_start_above_the_root_or_off_the_line(family):
    above = chart_steps(family, "p_josef")
    assert above["uncertain"] == {"p_vit"} and above["ancestors"] == 3
    assert chart_steps(family, "p_jane")["links"][("p_jane", "p_ida")] == "known"
    con = build(FAMILY + [("stray", "stray_f", "father", "prob"), ("stray_f", "stray_gf", "father", "doc")], LIVING)
    off = chart_steps(con, "stray")
    assert off["links"] == {("stray", "stray_f"): "prob", ("stray_f", "stray_gf"): "doc"}
    assert off["uncertain"] == {"stray_f", "stray_gf"}


def test_a_workspace_without_a_root_still_has_strengths(family):
    family.execute("UPDATE _meta SET value='{}' WHERE key='project_json'")
    assert chart_steps(family, "p_karl")["links"][("p_karl", "p_josef")] == "prob"


def test_adoptive_and_disputed_parents_make_nobody_uncertain():
    con = build([("p_nora", "f", "father", "doc"), ("f", "adopter", "adoptive_father", "prob"),
                 ("adopter", "far", "father", "doc")])
    found = chart_steps(con, "p_nora")
    assert ("f", "adopter") not in found["links"] and found["uncertain"] == set()


# Why a line ends -------------------------------------------------------------------------------------------------


def item(status, reason=None):
    kind = {"cekame": "odeslani", "uzavreno": "uzavreni"}.get(status)
    items = {"Q": {"id": "Q", "title": "Secret title", "person_ids": ["p_ida"], "status": status}}
    events = [dict({"id": "e", "date": "2026-10-15", "kind": kind, "item_ids": ["Q"]},
                   **({"reason": reason} if reason else {"request_id": "rq"}))] if kind else []
    return items, events


def coverage(con, lid, *years):
    con.execute("UPDATE search_log SET coverage_json=? WHERE id=?", (json.dumps(
        [{"repository": "Milltown", "checked": "register", "access": "browser", "years": y} for y in years]), lid))


def reason(con, root, pid="p_ida"):
    con.commit()
    return line_end_reasons(con, str(root))[pid]


def test_ends_are_those_of_the_report(family, tmp_path):
    ends = {e["person"]["id"]: [m["role"] for m in e["missing"]] for e in line_ends_report(family, str(tmp_path))["ends"]}
    assert {pid: e["missing"] for pid, e in line_end_reasons(family, str(tmp_path)).items()} == ends


@pytest.mark.parametrize("status,closing,code", [("cekame", None, "waiting"), ("probiha", None, "in_progress"),
                                                 ("uzavreno", "vycerpano", "exhausted"), ("k_provereni", None, "to_check")])
def test_reason_from_a_research_item(family, tmp_path, status, closing, code):
    write_research(tmp_path, *item(status, closing))
    assert reason(family, tmp_path) == {"missing": ["father", "mother"], "code": code, "years": ""}


def test_a_search_comes_after_open_work_and_before_the_list(family, tmp_path):
    add_log(family, "l1", "p_ida", "2026-11-01")
    write_research(tmp_path, *item("k_provereni"))
    assert reason(family, tmp_path)["code"] == "not_found"
    write_research(tmp_path, *item("uzavreno", "vyreseno"))
    assert reason(family, tmp_path)["code"] == "not_found"
    write_research(tmp_path, *item("probiha"))
    assert reason(family, tmp_path)["code"] == "in_progress"


@pytest.mark.parametrize("years,shown", [
    (["1838-1846"], "1838\u20131846"), (["1838\u20131840", "1841-1846"], "1838\u20131846"), (["1850"], "1850"),
    (["1838-1840", "1850-1852"], "1838\u20131840, 1850\u20131852"), (["1838-1840", "1850", "1860"], ""),
    (["about 1840"], ""), (["1846-1838"], ""), ([None], ""), ([1840], "1840"), ([], "")])
def test_years_of_the_latest_search(family, tmp_path, years, shown):
    add_log(family, "l0", "p_ida", "2026-01-01")
    coverage(family, "l0", "1700-1710")
    add_log(family, "l1", "p_ida", "2026-11-01")
    coverage(family, "l1", *years)
    assert reason(family, tmp_path) == {"missing": ["father", "mother"], "code": "not_found", "years": shown}


def test_other_searches_and_none(family, tmp_path):
    assert reason(family, tmp_path)["code"] == "no_search"
    add_log(family, "l1", "p_ida", "2026-11-01", how="name")
    assert reason(family, tmp_path)["code"] is None      # a name match may be someone else: claim nothing
    add_log(family, "l2", "p_ida", "2026-11-02", outcome="limited")
    assert reason(family, tmp_path)["code"] == "searched"


def test_an_unnamed_parent_shows_only_when_the_mark_may_be_shown(family, tmp_path):
    mark_unnamed(family, "p_vit", "father", "mother")
    family.execute("UPDATE person_computed SET birth_year=1780 WHERE person_id='p_vit'")
    assert reason(family, tmp_path, "p_vit")["code"] == "unnamed"
    family.execute("UPDATE person_computed SET birth_year=1990 WHERE person_id='p_vit'")
    assert reason(family, tmp_path, "p_vit")["code"] is None


def test_a_restricted_birth_or_person_gives_no_reason(family, tmp_path):
    add_log(family, "l1", "p_ida", "2026-11-01")
    coverage(family, "l1", "1838-1846")
    family.execute("UPDATE persons SET extra_json=? WHERE id='p_ida'", (json.dumps({"restricted_events": ["birth"]}),))
    assert reason(family, tmp_path) == {"missing": ["father", "mother"], "code": None, "years": ""}
    family.execute("UPDATE persons SET extra_json='{}', privacy='restricted' WHERE id='p_ida'")
    family.commit()
    assert "p_ida" not in line_end_reasons(family, str(tmp_path))
