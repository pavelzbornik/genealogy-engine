"""A batch that joins `record reading` and the organization steps gives what it gives step by step.

Every manifest runs twice on equal workspaces, once with the joined steps and once with each of them alone, as before.
The reports, the files and the database must be the same.
"""
from __future__ import annotations

import copy
import json
import random
import re
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import batch, db
from engine.core.batch import run_manifest
from engine.core.db import default_db_path, sync_db
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

LOG_ID = re.compile(r"log_(?:\d{8}T\d+|[0-9a-f]{32})")


def _bundle(n, **event):
    return {"record": {"id": f"rec_{n}", "volume_id": "vol", "kind": "other", "date": "1890-03-02",
                       "title": f"Entry {n}", "summary": f"Entry {n}."},
            "events": [{"id": f"ev_{n}", "kind": "other", "date": "1890-03-02", "place_id": "pl_a",
                        "participants": [{"person_id": "I1", "role": "principal"}], **event}]}


def _org(n, **fields):
    return {"op": "organization add", "id": f"org_{n}", "entry": {"name": f"Club {n}", "kind": "association", **fields}}


@pytest.fixture(scope="module")
def start(tmp_path_factory):
    root = tmp_path_factory.mktemp("start") / "ws"
    init_workspace(str(root), project_id="ws", name="WS", locale="en", root_name="Ada Moss", root_sex="F",
                   root_birth_year=1850)
    steps = [{"op": "registry upsert", "kind": "volumes", "id": "vol",
              "entry": {"archive": "A", "portal": "iiif", "title": "V"}},
             {"op": "registry upsert", "kind": "places", "id": "pl_a", "entry": {"name": "Hill", "country": "FR"}},
             _org("a"), _org("b", from_year=1880),
             *({"op": "record apply", "bundle": _bundle(n)} for n in range(3)),
             {"op": "event update", "event_id": "ev_0", "entry": {"organization_id": "org_a"}}]
    result = run_manifest(str(root), {"steps": steps})
    assert result["ok"], result
    # An event that cites no record: `record reading` warns about its "(?)".
    path = root / "data" / "events" / "unlinked" / "loose.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ev_loose": {
        "id": "ev_loose", "kind": "other", "status": "accepted", "detail": "Hill (?)", "evidence": [],
        "date": {"iso": "1890", "year": 1890, "month": None, "day": None, "precision": "year"},
        "participants": [{"person_id": "I1", "role": "principal"}]}}), encoding="utf-8")
    sync_db(str(root))
    return root


def _files(root):
    return {p.relative_to(root).as_posix(): LOG_ID.sub("log_X", p.read_text(encoding="utf-8"))
            for p in sorted((root / "data").rglob("*.json*"))}


def _tables(root):
    con = sqlite3.connect(default_db_path(str(root)))
    try:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%\\_fts\\_%' ESCAPE '\\' "
            "AND name NOT LIKE 'sqlite_%' AND name <> '_file_manifest'")]
        out = {}
        for name in names:
            columns = [r[1] for r in con.execute(f"PRAGMA table_info({name})")
                       if (name, r[1]) != ("reasoner_findings", "id")]
            out[name] = sorted(LOG_ID.sub("log_X", repr(tuple(row)))
                               for row in con.execute(f"SELECT {', '.join(columns)} FROM {name}"))
        return out
    finally:
        con.close()


def _report(result):
    result = copy.deepcopy(result)
    for step in result["steps"]:
        if isinstance(step.get("result"), dict):
            for key in ("sync", "merge_id"):
                step["result"].pop(key, None)
    return json.loads(LOG_ID.sub("log_X", json.dumps(result, sort_keys=True, default=str)))


def _both(start, folder, steps, monkeypatch, **kwargs):
    out = []
    for name, joined in (("joined", True), ("alone", False)):
        root = folder / name
        shutil.copytree(start, root)
        with monkeypatch.context() as patch:
            if not joined:
                patch.setattr(batch, "_FREE_NEW_OPS", frozenset())
            before = _files(root)
            result = run_manifest(str(root), {"steps": copy.deepcopy(steps)}, **kwargs)
        if not result["ok"] or kwargs.get("dry_run"):
            assert _files(root) == before
        out.append((_report(result), _files(root), _tables(root)))
        shutil.rmtree(root)
    assert out[0][0] == out[1][0]
    assert out[0][1] == out[1][1]
    assert out[0][2] == out[1][2]
    return result


READ = {"op": "record reading", "record_id": "rec_0", "confidence": "uncertain"}


@pytest.mark.parametrize("steps,ok", [
    ([READ, dict(READ, record_id="rec_1"), dict(READ, record_id="rec_2", review="ok")], None),
    ([_org(1), _org(2, from_year=1950), {"op": "organization edit", "id": "org_1", "entry": {"kind": "company"}}],
     True),
    ([_org(1), {"op": "event update", "event_id": "ev_1", "entry": {"organization_id": "org_1"}}, READ], True),
    # a later step uses what an earlier one created, merged or removed
    ([_org(1), {"op": "organization merge", "keep_id": "org_a", "drop_id": "org_1"},
      {"op": "organization edit", "id": "org_1", "entry": {"kind": "company"}}], False),
    ([{"op": "organization remove", "id": "org_b", "reason": "x"}, _org(3), _org("b")], True),
    ([{"op": "organization remove", "id": "org_a", "reason": "still used"}, READ], False),
    ([{"op": "record apply", "bundle": _bundle(9)}, dict(READ, record_id="rec_9")], True),
    ([{"op": "record remove", "record_id": "rec_1", "keep_media": True, "cascade": True, "reason": "x"},
      dict(READ, record_id="rec_1")], False),
    # the warning follows an event changed two steps earlier
    ([READ, {"op": "event update", "event_id": "ev_loose", "entry": {"detail": "Hill"}}, READ], True),
    ([{"op": "event update", "event_id": "ev_loose", "entry": {"detail": "Dale (?)"}},
      {"op": "organization merge", "keep_id": "org_b", "drop_id": "org_a"}, READ], True),
    # a value the database refuses, put right again after a joined step
    ([{"op": "registry upsert", "kind": "places", "id": "pl_x",
       "entry": {"name": "X", "country": "FR", "lat": "far", "lon": 1}},
      _org(1), {"op": "registry upsert", "kind": "places", "id": "pl_x", "entry": {"lat": 1.5}}], None),
    ([dict(READ, note=["draft"]), _org(1), dict(READ, note="Corrected")], False),
    ([dict(READ, read_by={"a": 1}), dict(READ, record_id="rec_1"), dict(READ, read_by="Ada")], None),
    ([_org(1), _org(1)], False),
    ([_org(1, from_year="old"), READ], False),
    ([READ, dict(READ, confidence="maybe")], False),
])
def test_chosen_batches(start, tmp_path, monkeypatch, steps, ok):
    result = _both(start, tmp_path, steps, monkeypatch)
    assert ok is None or result["ok"] is ok, result


def test_an_organization_an_event_already_names_is_checked_alone(start, tmp_path, monkeypatch):
    """Whether the organization exists decides a hard rule, so adding it can bring a hard finding."""
    named = tmp_path / "start"
    shutil.copytree(start, named)
    path = named / "data" / "events" / "unlinked" / "loose.json"
    day = {"iso": "1850-03-02", "year": 1850, "month": 3, "day": 2, "precision": "exact"}
    person = [{"person_id": "I9", "role": "principal"}]
    people = CanonicalStore(str(named)).person_shard_path("I9")
    write_json_atomic(people, dict(read_json(people, {}), I9={"id": "I9", "full_name": "Eva Moss", "sex": "F"}))
    events = {"ev_day": {"id": "ev_day", "kind": "birth", "status": "accepted", "date": day, "participants": person},
              "ev_job": {"id": "ev_job", "kind": "occupation", "status": "accepted", "date": day,
                         "participants": person, "organization_id": "org_later"}}
    path.write_text(json.dumps(events), encoding="utf-8")
    sync_db(str(named))
    result = _both(named, tmp_path, [_org(1), _org("later"), _org(2)], monkeypatch)
    assert not result["ok"] and "New hard violations" in result["steps"][1]["error"], result


def test_an_event_the_database_refuses_is_reported_as_a_failed_step(start, tmp_path, monkeypatch):
    broken = tmp_path / "start"
    shutil.copytree(start, broken)
    path = broken / "data" / "events" / "unlinked" / "loose.json"
    events = json.loads(path.read_text(encoding="utf-8"))
    events["ev_loose"]["organization_id"] = []
    path.write_text(json.dumps(events), encoding="utf-8")
    result = _both(broken, tmp_path, [_org(1)], monkeypatch)
    assert not result["ok"] and result["steps"][0]["status"] == "failed"


@pytest.mark.parametrize("between", [[], [
    {"op": "exception update", "exception_id": "exc_1", "patch": {"reason": "Confirmed"}}]])   # changes nothing
def test_a_failed_sync_before_a_reading_gives_no_outdated_warning(start, tmp_path, monkeypatch, between):
    steps = [{"op": "event update", "event_id": "ev_loose", "entry": {"detail": "Hill"}}, *between, READ]
    for joined in (True, False):
        root = tmp_path / str(joined)
        shutil.copytree(start, root)
        write_json_atomic(CanonicalStore(str(root)).exceptions_path(), [
            {"id": "exc_1", "rule_id": "max_age_soft", "entity_ids": ["I1"], "reason": "Confirmed"}])
        real, failed = db.sync_db, []

        def sync(workspace, *args, **kwargs):
            if workspace == str(root) and not failed and "Hill (?)" not in (
                    root / "data" / "events" / "unlinked" / "loose.json").read_text(encoding="utf-8"):
                failed.append(1)
                raise sqlite3.OperationalError("database is locked")
            return real(workspace, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(db, "sync_db", sync)
            if not joined:
                patch.setattr(batch, "_FREE_NEW_OPS", frozenset())
            result = run_manifest(str(root), {"steps": steps})
        assert result["ok"] and failed, result
        assert "database is locked" in result["steps"][0]["warning"]
        assert result["steps"][-1]["result"]["warnings"] == [], joined


def random_steps(rng, wrong=0.03):
    """Mixed steps that refer to what earlier ones created, merged and removed. Each may be `wrong` with that chance."""
    orgs, used, records, events = ["org_a", "org_b"], {"org_a"}, [0, 1, 2], [0, 1, 2]
    new = iter(range(10, 1000))
    steps = []

    def org():
        return "org_none" if rng.random() < wrong else rng.choice(orgs)

    def rec():
        return "rec_none" if rng.random() < wrong else f"rec_{rng.choice(records)}"

    def add_org():
        n = next(new)
        orgs.append(f"org_{n}")
        return _org(n, from_year="old" if rng.random() < wrong else rng.choice([1870, 1885, 1950]))

    def merge_org():
        if len(orgs) < 2:
            return add_org()
        keep, drop = rng.sample(orgs, 2)
        orgs.remove(drop)
        if drop in used:
            used.add(keep)
        return {"op": "organization merge", "keep_id": keep, "drop_id": drop}

    def remove_org():
        free = [o for o in orgs if o not in used]
        gone = rng.choice(orgs if rng.random() < wrong or not free else free)
        if len(orgs) > 1:
            orgs.remove(gone)
        return {"op": "organization remove", "id": gone, "force": gone in used and rng.random() > wrong, "reason": "x"}

    def apply():
        n = next(new)
        records.append(n)
        events.append(n)
        return {"op": "record apply", "bundle": _bundle(n, detail=f"D{n}")}

    def remove_record():
        if len(records) < 2:
            return apply()
        n = records.pop(rng.randrange(len(records)))
        events.remove(n)
        return {"op": "record remove", "record_id": f"rec_{n}", "keep_media": True, "cascade": True, "reason": "x"}

    def link():
        target = org()
        used.add(target)
        return {"op": "event update", "event_id": f"ev_{rng.choice(events)}", "entry": {"organization_id": target}}

    makers = [
        add_org, add_org, merge_org, remove_org, apply, remove_record, link, link,
        lambda: {"op": "organization edit", "id": org(), "entry": {"summary": f"Text {rng.randrange(9)}"}},
        lambda: {"op": "organization edit", "id": org(), "entry": {"from_year": rng.choice([1860, 1950])}},
        lambda: dict(READ, record_id=rec()),
        lambda: dict(READ, record_id=rec(), confidence="clear",
                     note=["draft"] if rng.random() < wrong else f"Note {rng.randrange(9)}"),
        lambda: dict(READ, record_id=rec()),
        lambda: {"op": "record cause", "record_id": rec(), "status": "blank"},
        lambda: {"op": "record boxes", "record_id": rec(),
                 "boxes": [[0.1, 0.1, 0.5, 2 if rng.random() < wrong else 0.5]]},
        lambda: {"op": "record update", "record_id": rec(), "patch": {"summary": f"New {rng.randrange(9)}"}},
        lambda: {"op": "registry upsert", "kind": "places", "id": f"pl_{rng.randrange(4)}",
                 "entry": {"name": "P", "country": "FR", "lat": "far" if rng.random() < wrong else 45.0, "lon": 5.0}},
        lambda: {"op": "event update", "event_id": "ev_loose", "entry": {"detail": rng.choice(["Hill (?)", "Hill"])}},
        # 1990 is past the person's possible life: a hard finding
        lambda: {"op": "event update", "event_id": f"ev_{rng.choice(events)}",
                 "entry": {"date": "1990" if rng.random() < wrong else "1891"}},
        lambda: {"op": "person living", "person_id": "I1", "living": rng.choice([True, False, None])},
        lambda: {"op": "person name-variant", "person_id": "I1", "name": f"Ada {next(new)}"},
        lambda: {"op": "log add", "entry": {"date": "2026-12-05", "text": f"Note {rng.randrange(9)}"}},
    ]
    # Without event steps the rules are checked at the end of each run, with them once at the end of the batch.
    if rng.random() < 0.5:
        makers = [m for m in makers if m is not link][:6] + makers[8:17] + makers[19:]
    for _ in range(rng.randrange(3, 12)):
        steps.append(rng.choice(makers)())
    return steps


@pytest.mark.parametrize("seed", range(20))
def test_random_batches(start, tmp_path, monkeypatch, seed):
    rng = random.Random(seed)
    _both(start, tmp_path, random_steps(rng), monkeypatch, dry_run=rng.random() < 0.15, allow_soft=rng.random() < 0.6)


def test_joined_steps_sync_once(start, tmp_path, monkeypatch):
    root = tmp_path / "ws"
    shutil.copytree(start, root)
    calls = []
    real = db._recompute_derived
    monkeypatch.setattr(db, "_recompute_derived", lambda *a: calls.append(1) or real(*a))
    steps = [_org(1), _org(2), READ, dict(READ, record_id="rec_1"),
             {"op": "organization edit", "id": "org_1", "entry": {"kind": "company"}}]
    assert run_manifest(str(root), {"steps": steps})["ok"]
    assert len(calls) == 2   # once in the rehearsal, once on the workspace


def test_a_stop_halfway_still_syncs_what_was_written(start, tmp_path, monkeypatch):
    from engine.core import organizations

    root = tmp_path / "ws"
    shutil.copytree(start, root)
    real, seen = organizations.add_organization, []

    def add(workspace, org_id, *args, **kwargs):
        if org_id == "org_3" and seen.count("org_3"):
            raise OSError("disk full")
        seen.append(org_id)
        return real(workspace, org_id, *args, **kwargs)

    monkeypatch.setattr(organizations, "add_organization", add)
    result = run_manifest(str(root), {"steps": [_org(1), READ, _org(3), _org(4)]})
    assert not result["ok"] and [s["status"] for s in result["steps"]] == ["applied", "applied", "failed", "not run"]
    con = sqlite3.connect(default_db_path(str(root)))
    assert con.execute("SELECT count(*) FROM organizations WHERE id = 'org_1'").fetchone() == (1,)
    assert con.execute("SELECT reading_confidence FROM records WHERE id = 'rec_0'").fetchone() == ("uncertain",)
    assert con.execute("SELECT count(*) FROM visitor_fts WHERE entity_id = 'org_1'").fetchone() == (1,)
    con.close()
    assert sync_db(str(root))["changed_files"] == 0
