"""The caches of `consistency` change how fast conflicts are found, never which ones, and a reasoner run is not
repeated on data it has just read."""
from __future__ import annotations

import json
import random
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import consistency, reasoner
from engine.core.batch import run_manifest
from engine.core.db import SCHEMA_SQL, connect_db, default_db_path, sync_db
from engine.core.edits import set_participant_recorded, upsert_registry
from engine.core.ontology import load_ontology
from engine.core.reasoner import run_reasoner
from engine.core.scaffold import init_workspace
from engine.core.storage import write_json_atomic
from engine.core.write_checks import refresh_reasoner
from engine.core.writer import apply_record_bundle

GIVEN = ["Joannes", "Jan", "Joh.", "Anna", "Anna Maria", "Maria Anna", "Josephus", "Josef", "Louise", "A.",
         "Andreas (Ondřej)", "Kateřina", ""]
SURNAMES = ["Bramwell", "Bramwellová", "Br[u/a]mwell", "Brumwel", "…wellová", "Landowa", "[L]anda (?)", "de la Haye",
            "Delahaye", "Vondrák recte Wondrak", "Ashby", "Kessler (Inwohner)", ""]
ORIGINS = ["z Lower Ashby", "Upper Ashby", "Lower Ashbi", "Thornby", ""]
AGES = ["21", "24½", "21 10/12", "3 měsíce", "60 let", None, None]


def _database(seed: int = 7, persons: int = 60) -> sqlite3.Connection:
    """A made-up graph with every compared part: names, spouses, ages, origins and house numbers."""
    rnd = random.Random(seed)
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("INSERT INTO _meta VALUES ('project_json', ?)", (json.dumps({"adapters": ["cz", "fr"]}),))

    def add(table, **row):
        con.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))

    for i, name in enumerate(["Lower Ashby", "Upper Ashby", "Thornby"]):
        add("places", id=f"pl{i}", name=name, country="CZ", source_file="t")
    for i in range(persons):
        given, surname = rnd.choice(GIVEN), rnd.choice(SURNAMES)
        add("persons", id=f"P{i:03}", given_name=given, surname=surname, full_name=f"{given} {surname}",
            sex=rnd.choice("MFU"), maiden_surname=rnd.choice(SURNAMES + [""] * 9), source_file="t")
        add("person_computed", person_id=f"P{i:03}", in_main_component=i % 3 != 0)
    for i in range(persons * 5):
        kind = rnd.choice(["baptism", "marriage", "death", "residence"])
        year = rnd.randint(1700, 1800)
        add("events", id=f"e{i:04}", kind=kind, status=rnd.choice(["accepted"] * 5 + ["superseded"]), year=year,
            precision="year", source_file="t")
        add("records", id=f"r{i:04}", private=int(i % 11 == 0), source_file="t")
        add("event_evidence", event_id=f"e{i:04}", record_id=f"r{i:04}", source_file="t")
        roles = ["groom", "bride"] if kind == "marriage" else ["principal", "witness"]
        for pid, role in zip(rnd.sample(range(persons), 2), roles):
            said = {"given": rnd.choice(GIVEN), "surname": rnd.choice(SURNAMES), "origin": rnd.choice(ORIGINS),
                    "birth_surname": rnd.choice(SURNAMES + [""] * 9), "house": rnd.choice(["12", "č. 12", "7", ""]),
                    "origin_place_id": rnd.choice(["pl0", "pl1", "", ""])}
            said = {k: v for k, v in said.items() if v}
            add("event_participants", event_id=f"e{i:04}", person_id=f"P{pid:03}", role=role,
                age_text=rnd.choice(AGES), recorded_json=json.dumps(said) if said else None, source_file="t")
    con.commit()
    return con


def _cold():
    """Drop every cache, as in a new process."""
    consistency._CACHES.clear()


def _groups(con):
    return [(pid, part, groups, [sign(g) for g in groups])
            for pid, found in consistency._all_groups(con, load_ontology(("cz", "fr"))).items()
            for part, groups, sign in found]


def test_reasoner_output_is_the_same_as_without_caches(monkeypatch):
    con = _database()
    _cold()
    cold_all = run_reasoner(con, write_results=False)
    assert {f["rule_id"] for f in cold_all["info"]} >= {"cross_record_name", "cross_record_birth_year"}
    warm = [run_reasoner(con, write_results=False, only_main_component=main) for main in (False, True)]

    class Uncached:
        def __init__(self, ont):
            self.stems = lambda value, kind: consistency._name_stems(value, kind, ont)
            self.words = lambda value, kind: consistency._split_words(value, kind, ont)
            self.place_keys = lambda text: consistency._fold_place_text(text, ont)
            self.recorded = json.loads
            self.persons = {}

    monkeypatch.setattr(consistency, "_cache", Uncached)
    assert warm == [run_reasoner(con, write_results=False, only_main_component=main) for main in (False, True)]
    assert cold_all == warm[0]


@pytest.mark.parametrize("change", [
    "UPDATE persons SET given_name = 'Bertram' WHERE id = 'P004'",
    "UPDATE persons SET surname = 'Quimby'",
    "UPDATE persons SET maiden_surname = 'Quimby' WHERE sex = 'F'",
    "UPDATE persons SET sex = 'F'",
    "UPDATE event_participants SET recorded_json = '{\"given\": \"Bertram\", \"surname\": \"Quimby\"}' WHERE rowid % 4 = 0",
    "UPDATE event_participants SET recorded_json = NULL WHERE rowid % 3 = 0",
    "UPDATE event_participants SET age_text = '40' WHERE rowid % 5 = 0",
    "UPDATE event_participants SET role = 'witness' WHERE role = 'groom'",
    "DELETE FROM event_participants WHERE rowid % 4 = 0",
    "UPDATE events SET year = year + 30 WHERE rowid % 3 = 0",
    "UPDATE events SET kind = 'burial' WHERE kind = 'baptism'",
    "UPDATE events SET status = 'superseded' WHERE rowid % 4 = 0",
    "UPDATE places SET name = 'Thornby' WHERE id = 'pl0'",
    "DELETE FROM places",
    "INSERT INTO relationships(id, kind, from_person_id, to_person_id, role, status, source_file) "
    "SELECT 'c' || a.id, 'couple', a.id, b.id, 'spouse', 'accepted', 't' FROM persons a JOIN persons b "
    "ON CAST(substr(b.id, 2) AS INT) = CAST(substr(a.id, 2) AS INT) + 1",
    "INSERT INTO event_evidence(event_id, record_id, source_file) SELECT id, 'a0', 't' FROM events WHERE rowid % 3 = 0",
])
def test_every_input_change_reaches_the_groups(change):
    con = _database()
    _cold()
    before = _groups(con)
    con.execute(change)
    warm = _groups(con)
    _cold()
    assert warm == _groups(con)
    assert warm != before


@pytest.mark.parametrize("change", [
    "UPDATE persons SET surname = 'Quimby' WHERE id = 'G'",
    "UPDATE event_participants SET recorded_json = '{\"surname\": \"Quimby\"}' WHERE person_id = 'G'",
])
def test_a_husbands_new_surname_reaches_his_wife(change):
    """Nothing in the wife's own rows changes, but her surname in the record now reads as her married name."""
    con = _database(persons=2)
    for pid, surname, sex in (("G", "Ashby", "M"), ("W", "", "F")):
        con.execute("INSERT INTO persons(id, surname, full_name, sex, source_file) VALUES (?, ?, ?, ?, 't')",
                    (pid, surname, pid, sex))
    con.execute("INSERT INTO events(id, kind, status, year, source_file) VALUES ('m', 'marriage', 'accepted', 1750, 't')")
    for pid, role, said in (("G", "groom", None), ("W", "bride", '{"surname": "Quimby"}')):
        con.execute("INSERT INTO event_participants(event_id, person_id, role, recorded_json, source_file) "
                    "VALUES ('m', ?, ?, ?, 't')", (pid, role, said))

    def wife():
        return [part for pid, part, _, _ in _groups(con) if pid == "W"]

    _cold()
    assert wife() == ["birth_surname"]
    con.execute(change)
    assert wife() == []


def test_only_changed_persons_are_grouped_again(monkeypatch):
    con = _database()
    _cold()
    run_reasoner(con, write_results=False)
    calls = []
    original = consistency._person_groups
    monkeypatch.setattr(consistency, "_person_groups", lambda *a: calls.append(a[0]) or original(*a))
    run_reasoner(con, write_results=False)   # a new Ontology object, the same rules
    assert calls == []
    con.execute("UPDATE persons SET given_name = 'Bertram' WHERE id = 'P004'")
    run_reasoner(con, write_results=False)
    assert [c["given"] for c in calls] == ["Bertram"]


def test_ontologies_with_other_rules_do_not_share_a_cache():
    czech, french = load_ontology(("cz",)), load_ontology(("fr",))
    assert consistency._cache(czech) is consistency._cache(load_ontology(("cz",)))
    assert consistency._cache(czech) is not consistency._cache(french)
    assert consistency.name_stems("Bramwellová", "surname", czech) != consistency.name_stems(
        "Bramwellová", "surname", french)


def test_the_number_of_caches_is_bounded():
    from engine.core.ontology import Ontology
    for i in range(consistency._MAX_CACHES + 3):
        consistency._cache(Ontology({}, {"x": {"n": i}}))
    assert len(consistency._CACHES) == consistency._MAX_CACHES


# --- reasoner runs per write ----------------------------------------------------------------------


@pytest.fixture
def workspace(tmp_path):
    root = str(tmp_path / "ws")
    init_workspace(root, project_id="ws", name="WS", locale="fr", root_name="Jean Dupont", root_sex="M",
                   root_birth_year=1890)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    sync_db(root)
    return root


@pytest.fixture
def runs(monkeypatch):
    """`write_results` of every reasoner run, whichever module starts it."""
    from engine.core import write_checks, writer
    seen = []

    def counting(*args, **kwargs):
        seen.append(kwargs.get("write_results", True))
        return run_reasoner(*args, **kwargs)

    for module in (reasoner, write_checks, writer):
        monkeypatch.setattr(module, "run_reasoner", counting)
    return seen


def _bundle(n, recorded=None):
    date = f"1890-03-{n + 1:02}"
    return {"record": {"id": f"rec_{n}", "volume_id": "vol_x", "kind": "baptism", "date": date, "title": "R",
                       "summary": "R.", "transcription": {"orig": "Jean Dupont"}},
            "events": [{"id": f"ev_{n}", "kind": "baptism", "date": date, "place_id": "pl_x",
                        "participants": [{"person_id": "I1", "role": "principal", "recorded": recorded or
                                          {"given": "Jean", "surname": "Dupont"}}]}]}


def _stored(root):
    """The stored findings and inferred windows, and what a fresh run gives for them."""
    def read(con):
        return ([tuple(r) for r in con.execute(
                    "SELECT severity, rule_id, entity_ids_json, message, explanation_chain_json, exception_id "
                    "FROM reasoner_findings ORDER BY id")],
                [tuple(r) for r in con.execute(
                    "SELECT person_id, est_birth_min, est_birth_max, est_death_min, est_death_max "
                    "FROM person_computed ORDER BY person_id")])

    con = connect_db(default_db_path(root), read_only=False)
    try:
        found = read(con)
        run_reasoner(con, write_results=True)
        return found, read(con)
    finally:
        con.close()


def test_record_apply_stores_findings_in_one_run(workspace, runs):
    apply_record_bundle(workspace, _bundle(0))
    assert runs == [False, False, True]
    stored, fresh = _stored(workspace)
    assert stored == fresh and stored[1]


def test_refresh_after_an_edit_runs_the_reasoner_once(workspace, runs):
    for n, surname in enumerate(["Dupont", "Kessler", "Quimby"]):
        apply_record_bundle(workspace, _bundle(n))
        runs.clear()
        set_participant_recorded(workspace, f"ev_{n}", "I1", {"surname": surname})
        assert runs == [True]
    stored, fresh = _stored(workspace)
    assert stored == fresh and any(row[1] == "cross_record_name" for row in stored[0])


def test_refresh_runs_even_when_the_sync_did_not(workspace, runs):
    """exceptions.json is no part of the graph, so syncing it runs no reasoner; the refresh still must."""
    for n, surname in enumerate(["Dupont", "Kessler", "Quimby"]):
        apply_record_bundle(workspace, _bundle(n, {"surname": surname}))
    row = next(r for r in _stored(workspace)[0][0] if r[1] == "cross_record_name")
    assert row[5] is None
    write_json_atomic(str(Path(workspace, "data", "exceptions.json")), [
        {"id": "exc_1", "rule_id": row[1], "entity_ids": json.loads(row[2]), "reason": "Checked."}])
    runs.clear()
    refresh_reasoner(workspace)
    assert runs == [True]
    stored, fresh = _stored(workspace)
    assert stored == fresh and [r[5] for r in stored[0] if r[1] == "cross_record_name"] == ["exc_1"]


def test_batch_rehearsal_stores_no_findings_and_the_workspace_still_gets_them(workspace, runs):
    for n in range(3):
        write_json_atomic(str(Path(workspace, "work", f"b{n}.json")), _bundle(n))
    steps = [{"op": "record apply", "bundle": f"work/b{n}.json"} for n in range(3)]
    steps += [{"op": "person set-recorded", "event_id": f"ev_{n}", "person_id": "I1", "recorded": {"surname": s}}
              for n, s in enumerate(["Dupont", "Kessler", "Quimby"])]
    assert run_manifest(workspace, steps, dry_run=True)["ok"]
    assert runs == [False, False] * 3
    runs.clear()
    assert run_manifest(workspace, steps)["ok"]
    assert runs == [False, False] * 3 + [False, False, True] * 3 + [True] * 3
    stored, fresh = _stored(workspace)
    assert stored == fresh and any(row[1] == "cross_record_name" for row in stored[0])


def test_batch_names_the_record_apply_that_breaks_a_rule(workspace):
    """Record applies keep their own check, so the report points at the step to fix."""
    bad = _bundle(1)
    bad["events"].append({"id": "ev_d", "kind": "death", "date": "1700-01-01", "place_id": "pl_x",
                          "date_mismatch_note": "as written",
                          "participants": [{"person_id": "I1", "role": "principal"}]})
    for n, bundle in enumerate([_bundle(0), bad, _bundle(2)]):
        write_json_atomic(str(Path(workspace, "work", f"b{n}.json")), bundle)
    out = run_manifest(workspace, [{"op": "record apply", "bundle": f"work/b{n}.json"} for n in range(3)])
    assert [s["status"] for s in out["steps"]] == ["rehearsed", "failed", "not run"]
    assert "death_before_birth" in out["steps"][1]["error"]
