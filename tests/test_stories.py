"""Story material: `engine ideas` suggestions and the lineage-story reminder in the content audit."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core.audit import run_audit
from engine.core.calendars import parse_date
from engine.core.db import connect_db, sync_db
from engine.core.ideas import collect_ideas, format_ideas
from engine.core.storage import CanonicalStore, write_json_atomic

# Paternal chain by Kekule number: 1 (root), 2 father, 4 grandfather, 8, 16, 32; 3 is the mother.
PEOPLE = {
    1: ("P1", "Jan Novák", "M"),
    2: ("P2", "Josef Novák", "M"),
    3: ("P3", "Anna Dvořáková", "F"),
    4: ("P4", "Václav Novák", "M"),
    8: ("P8", "Matěj Novák", "M"),
    16: ("P16", "Jiří Novák", "M"),
    32: ("P32", "Tomáš Novák", "M"),
}


def _workspace(tmp_path, lineage_extra=None, generations=(1, 2, 3, 4, 8, 16, 32)):
    store = CanonicalStore(str(tmp_path))
    lineage = {"slug": "novakovi", "name": "Novákovi", "legacy_k": 8, "anchor_person_id": "P8"}
    lineage.update(lineage_extra or {})
    store.save_project({
        "schema_version": 1, "id": "test", "locale": "cs", "name": "Test", "root_person_id": "P1",
        "adapters": ["cz"],
        "url_policy": {"ancestor_prefix": "/osoba/", "relative_prefix": "/pribuzny/", "record_prefix": "/zapis/"},
        "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100},
        "lineages": [lineage],
        "historical_events": [{"druh": "nemoc", "nazev": "Španělská chřipka", "od": 1918, "do": 1919},
                              {"druh": "valka", "nazev": "Prusko-rakouská válka", "od": 1866, "do": 1866}],
    })
    write_json_atomic(store.places_path(), {"pl_lhota": {"name": "Lhota", "country": "CZ", "jurisdictions": []}})
    write_json_atomic(store.addresses_path(), {
        "addr_lhota_81": {"place_id": "pl_lhota", "kind": "house_number", "label": "čp. 81", "house_number": "81"},
    })
    write_json_atomic(store.exceptions_path(), [])
    for k in generations:
        pid, name, sex = PEOPLE[k]
        given, surname = name.split(" ", 1)
        store.upsert_sharded_dict(store.person_shard_path(pid), {
            pid: {"id": pid, "full_name": name, "given_name": given, "surname": surname, "sex": sex},
        })
    for k in generations:
        for parent_k, role in ((2 * k, "father"), (2 * k + 1, "mother")):
            if parent_k in generations:
                rid = f"r_{parent_k}_{k}"
                store.upsert_sharded_dict(store.relationship_shard_path(rid), {
                    rid: {"id": rid, "kind": "parent_child", "from_person_id": PEOPLE[parent_k][0],
                          "to_person_id": PEOPLE[k][0], "role": role, "status": "accepted",
                          "evidence": [{"confidence": "doc"}]},
                })
    return store


def _events(store, events):
    """events: {id: (kind, date, [(person_id, role), ...], extra)}"""
    out = {}
    for eid, (kind, date, parts, extra) in events.items():
        ev = {"id": eid, "kind": kind, "status": "accepted", "date": parse_date(date),
              "participants": [{"person_id": pid, "role": role} for pid, role in parts],
              "evidence": [{"confidence": "doc"}]}
        ev.update(extra)
        out[eid] = ev
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), out)


def _story_events(store):
    house = {"place_id": "pl_lhota", "address_id": "addr_lhota_81"}
    _events(store, {
        "e1b": ("birth", "1900-03-01", [("P1", "principal")], house),
        "e1l": ("legitimation", "1901-05-02", [("P1", "principal")], {}),
        "e2b": ("birth", "1870-12-25", [("P2", "principal")], house),
        "e2d": ("death", "1960-01-10", [("P2", "principal")], {}),
        "e2o": ("occupation", "1899", [("P2", "principal")], {"occupation": "kovář"}),
        "e3b": ("birth", "1883-01-01", [("P3", "principal")], {}),
        "e3d": ("death", "1900-03-20", [("P3", "principal")], {}),
        "e23m": ("marriage", "1899-10-01", [("P2", "groom"), ("P3", "bride"), ("P3", "principal")], {}),
        "e23n": ("marriage", "1899-10-01", [("P2", "groom"), ("P3", "bride")], {}),
        "e4b": ("birth", "1840-05-05", [("P4", "principal")], house),
        "e4d": ("death", "1918-11-01", [("P4", "principal")], {}),
        "e8o": ("occupation", "1790", [("P8", "principal")], {"occupation": "sedlák"}),
        "e32b": ("birth", "1700-01-01", [("P32", "principal")], {}),
        "e16b": ("birth", "1760-01-01", [("P16", "principal")], {}),
        "e16d": ("death", "1866-07-03", [("P16", "principal")], {}),
    })


def _ideas(store):
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    sync_db(store.root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        return collect_ideas(con, store.load_project())
    finally:
        con.close()


def _joined(ideas, category):
    return " | ".join(ideas.get(category, []))


def test_ideas_find_story_material_in_the_direct_line(tmp_path):
    store = _workspace(tmp_path)
    _story_events(store)
    ideas = _ideas(store)

    assert "151 days after" in _joined(ideas, "Wedding shortly before a birth")
    assert "Jan Novák" in _joined(ideas, "Wedding shortly before a birth")
    assert ideas["Very young bride or groom"] == ["Anna Dvořáková [P3] married at 17 (1899-10-01)"]
    assert "12 years" in _joined(ideas, "Large age gap between spouses")
    assert "Josef Novák" in _joined(ideas, "Long life")
    assert "19 days after" in _joined(ideas, "Mother died soon after a birth")
    assert "Španělská chřipka" in _joined(ideas, "Death in an epidemic or war year")
    assert "Jiří Novák" not in _joined(ideas, "Death in an epidemic or war year")  # 106 at death: not a soldier
    assert "Josef Novák" in _joined(ideas, "Born at Christmas")
    assert "3 generations" in _joined(ideas, "Family in one house")
    assert "Tomáš Novák" in _joined(ideas, "Earliest documented ancestors")
    assert "Root family: kovář" in _joined(ideas, "Trades and positions by lineage")
    assert "Novákovi: sedlák" in _joined(ideas, "Trades and positions by lineage")
    assert "Jan Novák" in _joined(ideas, "Legitimation")

    text = format_ideas(ideas)
    assert "## Family in one house" in text
    assert "data/curiosities.md" in text


def test_ideas_leave_out_living_people(tmp_path):
    store = _workspace(tmp_path, generations=(1, 2, 3))
    _events(store, {
        "e1b": ("birth", "1990-12-24", [("P1", "principal")], {}),
        "e1o": ("occupation", "2015", [("P1", "principal")], {"occupation": "programátor"}),
    })
    ideas = _ideas(store)
    assert "Born at Christmas" not in ideas
    assert "programátor" not in _joined(ideas, "Trades and positions by lineage")


def test_ideas_skip_imprecise_dates(tmp_path):
    store = _workspace(tmp_path, generations=(1, 2, 3))
    _events(store, {
        "e1b": ("birth", "1900", [("P1", "principal")], {}),
        "e23m": ("marriage", "1899-10-01", [("P2", "groom"), ("P3", "bride")], {}),
    })
    ideas = _ideas(store)
    assert "Wedding shortly before a birth" not in ideas
    assert "Child born before the wedding" not in ideas


def test_ideas_cli_prints_suggestions(tmp_path, capsys):
    store = _workspace(tmp_path)
    _story_events(store)
    assert main(["--root", store.root, "ideas"]) == 0
    assert "## Wedding shortly before a birth" in capsys.readouterr().out


def _audit(store, db_path):
    con = connect_db(db_path, read_only=True)
    try:
        return run_audit(con, store.root, sections=["content"])["findings"]
    finally:
        con.close()


def _content_findings(store):
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    sync_db(store.root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        from engine.core.reasoner import run_reasoner
        run_reasoner(con, write_results=True)
    finally:
        con.close()
    return [f for f in _audit(store, db_path) if f["code"] == "deep_lineage_without_story"]


def test_audit_warns_when_lineage_reaches_five_generations_without_story(tmp_path):
    store = _workspace(tmp_path)
    _story_events(store)
    findings = _content_findings(store)
    assert len(findings) == 1
    assert findings[0]["severity"] == "warning"
    assert "novakovi" in findings[0]["message"]


def test_audit_accepts_story_file_for_the_lineage(tmp_path):
    store = _workspace(tmp_path)
    _story_events(store)
    os.makedirs(os.path.join(store.data_dir, "stories"), exist_ok=True)
    with open(os.path.join(store.data_dir, "stories", "novakovi.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("---\ntitle: Příběh Novákových\nlead: Od kováře k učiteli.\n---\n\n## Kovář z čp. 81\nText.\n")
    assert _content_findings(store) == []


def test_audit_accepts_lineage_story_link(tmp_path):
    store = _workspace(tmp_path, lineage_extra={"story": "/pribehy/"})
    _story_events(store)
    with open(os.path.join(store.data_dir, "pribeh.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("---\ntitle: Příběh Novákových\nlead: x\n---\n\n## Kapitola\nText.\n")
    assert _content_findings(store) == []


def _write_story(store, rel, title="Příběh"):
    path = os.path.join(store.data_dir, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# {title}\nText.\n")


def _story_findings(store, codes=("story_unknown_lineage", "story_unknown_branch")):
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    sync_db(store.root, db_path=db_path)
    return sorted((f["code"], f["entity_ids"][0]) for f in _audit(store, db_path) if f["code"] in codes)


def test_audit_does_not_treat_workspace_notes_as_lineage_stories(tmp_path):
    store = _workspace(tmp_path, generations=(1, 2, 3))
    for name in ("STAV", "novinky", "zajimavosti", "pribeh", "archivni_dotazy"):
        _write_story(store, f"{name}.md")
    assert _story_findings(store) == []


def test_audit_flags_flat_story_for_unknown_lineage(tmp_path):
    store = _workspace(tmp_path, generations=(1, 2, 3))
    _write_story(store, "stories/novakovi.md")
    _write_story(store, "pribehy/neznami.md")
    assert _story_findings(store) == [("story_unknown_lineage", "data/pribehy/neznami.md")]


def test_audit_checks_nested_stories_against_branches(tmp_path):
    store = _workspace(tmp_path, generations=(1, 2, 3))
    project = store.load_project()
    project["branch_redirects"] = {"branches": {"novakovi/lhota-12": "novakovi/lhota-81"}, "persons": {}}
    store.save_project(project)
    write_json_atomic(store.branches_path(), {
        "novakovi/lhota-81": {"line_slug": "novakovi", "slug": "lhota-81", "name": "Lhota 81",
                              "extra": {"stories": ["/pribehy/novakovi/lhota-81/", "/pribehy/novakovi/chalupa-5/"]}},
    })
    _write_story(store, "pribehy/novakovi/lhota-81.md")  # the branch itself
    _write_story(store, "pribehy/novakovi/chalupa-5.md")  # a house story the branch links
    _write_story(store, "pribehy/novakovi/lhota-12.md")  # a branch merged into another
    _write_story(store, "pribehy/novakovi/sirotek.md")  # nothing points here
    _write_story(store, "pribehy/neznami/dum.md")  # folder is no lineage
    assert _story_findings(store) == [
        ("story_unknown_branch", "data/pribehy/novakovi/sirotek.md"),
        ("story_unknown_lineage", "data/pribehy/neznami/dum.md"),
    ]


def test_audit_warns_about_dangling_lineage_story_link(tmp_path):
    store = _workspace(tmp_path, lineage_extra={"story": "/pribehy/novakovi/"})
    _story_events(store)
    findings = _content_findings(store)
    assert len(findings) == 1 and "novakovi" in findings[0]["message"]
    broken = _story_findings(store, codes=("lineage_story_link_broken",))
    assert broken == [("lineage_story_link_broken", "novakovi")]


def test_audit_resolves_lineage_story_link_with_locale_route(tmp_path):
    store = _workspace(tmp_path, lineage_extra={"story": "/stories/rod-novak/"})
    project = store.load_project()
    project["locale"] = "en"
    store.save_project(project)
    _story_events(store)
    _write_story(store, "stories/rod-novak.md")
    assert _content_findings(store) == []
    assert _story_findings(store, codes=("lineage_story_link_broken", "story_unknown_lineage")) == []


def test_audit_rejects_lineage_story_link_with_other_locale_route(tmp_path):
    store = _workspace(tmp_path, lineage_extra={"story": "/recits/novakovi/"})
    _story_events(store)
    _write_story(store, "pribehy/novakovi.md")
    # The file counts as the lineage's story, but the link itself does not resolve in cs.
    assert _content_findings(store) == []
    assert _story_findings(store, codes=("lineage_story_link_broken",)) == [("lineage_story_link_broken", "novakovi")]


def test_grandparent_lineages_get_trades_and_story_warning(tmp_path):
    # GEDCOM import builds lineages at k=4..7 when few great-grandparents are known.
    store = _workspace(tmp_path, lineage_extra={"legacy_k": 4, "anchor_person_id": "P4"})
    _story_events(store)
    assert "Novákovi: sedlák" in _joined(_ideas(store), "Trades and positions by lineage")
    findings = _content_findings(store)
    assert len(findings) == 1 and "novakovi" in findings[0]["message"]


def test_rejected_partnership_is_not_a_remarriage(tmp_path):
    store = _workspace(tmp_path, generations=(1, 2, 3))
    for rid, other, status in (("c1", "P3", "accepted"), ("c2", "PX", "rejected")):
        store.upsert_sharded_dict(store.relationship_shard_path(rid), {
            rid: {"id": rid, "kind": "couple", "from_person_id": "P2", "to_person_id": other,
                  "role": "marriage", "status": status},
        })
    assert "Married more than once" not in _ideas(store)
