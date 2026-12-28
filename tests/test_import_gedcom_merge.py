"""`import gedcom --merge` adds to a workspace and loses nothing. All people and places are invented."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.core.import_gedcom as ig
from engine.__main__ import main
from engine.core.db import default_db_path
from engine.core.import_gedcom import import_gedcom_to_workspace
from engine.core.scaffold import init_workspace


def _ged(path, people, families=(), place="Millbrook"):
    """`people` are (id, name); each gets a birth, so one event. `families` are (husband, wife, child)."""
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    for n, (pid, name) in enumerate(people):
        lines += [f"0 @{pid}@ INDI", f"1 NAME {name}", "1 BIRT", f"2 DATE {1700 + n}", f"2 PLAC {place}"]
    for n, (husb, wife, child) in enumerate(families, 1):
        lines += [f"0 @F{n}@ FAM", f"1 HUSB @{husb}@", f"1 WIFE @{wife}@", f"1 CHIL @{child}@"]
    path.write_text("\n".join(lines + ["0 TRLR", ""]), encoding="utf-8")
    return str(path)


def _all(ws, *parts):
    out = {}
    for path in sorted((ws / "data").joinpath(*parts).rglob("*.json")):
        out.update(json.loads(path.read_text(encoding="utf-8")))
    return out


def _json(ws, rel):
    return json.loads((ws / rel).read_text(encoding="utf-8"))


def _write(ws, rel, value):
    (ws / rel).parent.mkdir(parents=True, exist_ok=True)
    (ws / rel).write_text(json.dumps(value), encoding="utf-8")


def _files(ws):
    """Every file except the work folder, which holds the database."""
    return {p.relative_to(ws).as_posix(): p.read_bytes() for p in sorted(ws.rglob("*"))
            if p.is_file() and p.relative_to(ws).parts[0] != "work"}


def _state(ws):
    return {kind: _all(ws, kind) for kind in ("persons", "relationships", "events")}


@pytest.fixture
def ws(tmp_path):
    """A workspace with 40 people, 36 of them with a birth, and three families."""
    root = tmp_path / "ws"
    init_workspace(str(root), project_id="ashby", name="Ashby", locale="en", root_name="Stub", build_db=False)
    first = _ged(tmp_path / "first.ged", [(f"I{n}", f"Wren{n} /Ashby/") for n in range(1, 41)],
                 [("I2", "I3", "I1"), ("I4", "I5", "I2"), ("I6", "I7", "I3")])
    text = Path(first).read_text(encoding="utf-8")
    for n in range(36, 40):
        text = text.replace(f"1 BIRT\n2 DATE {1700 + n}\n2 PLAC Millbrook\n", "")
    Path(first).write_text(text, encoding="utf-8")
    import_gedcom_to_workspace(first, str(root))
    return root


def _second(tmp_path, **kwargs):
    return _ged(tmp_path / "second.ged", [("X1", "Linnet /Marlow/"), ("X2", "Robin /Marlow/"), ("X3", "Jay /Marlow/")],
                [("X2", "X3", "X1")], **kwargs)


def _merge(path, ws, **kwargs):
    return import_gedcom_to_workspace(path, str(ws), replace_existing=False, **kwargs)


def test_merge_keeps_everything_and_adds_the_new_tree(tmp_path, ws):
    before = _state(ws)
    assert [len(before[k]) for k in ("persons", "relationships", "events")] == [40, 9, 36]
    res = _merge(_second(tmp_path), ws)
    after = _state(ws)
    assert [len(after[k]) for k in ("persons", "relationships", "events")] == [43, 12, 39]
    for kind, entries in before.items():
        assert {k: after[kind].get(k) for k in entries} == entries
    assert {p["person_id"] for e in set(after["events"]) - set(before["events"])
            for p in after["events"][e]["participants"]} == {"X1", "X2", "X3"}
    assert (res["counts"]["persons"], res["counts"]["relationships"], res["counts"]["events"]) == (3, 3, 3)
    with sqlite3.connect(default_db_path(str(ws))) as con:
        assert con.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 43
        assert con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 39


def test_new_event_ids_skip_ids_used_in_any_event_file(tmp_path, ws):
    held = {"id": "ev_ged_000900", "kind": "residence", "participants": [{"person_id": "I1", "role": "principal"}]}
    _write(ws, "data/events/by-volume/parish.json", {"ev_ged_000900": held})
    _merge(_second(tmp_path), ws)
    events = _all(ws, "events")
    assert events["ev_ged_000900"] == held
    assert {"ev_ged_000901", "ev_ged_000902", "ev_ged_000903"} <= set(events)


def test_merge_leaves_project_json_alone(tmp_path, ws):
    before = (ws / "project.json").read_bytes()
    res = _merge(_second(tmp_path), ws)
    assert (ws / "project.json").read_bytes() == before
    root = _json(ws, "project.json")["root_person_id"]
    assert res["root_person_id"] == root and res["root_name"].endswith("Ashby")


def test_merge_seeds_no_lineages_over_an_empty_list(tmp_path, ws):
    project = _json(ws, "project.json")
    project["lineages"] = []
    _write(ws, "project.json", project)
    _merge(_second(tmp_path), ws)
    assert _json(ws, "project.json") == project


def test_merge_sets_a_root_only_when_the_project_has_none(tmp_path, ws):
    project = _json(ws, "project.json")
    project["root_person_id"] = None
    _write(ws, "project.json", project)
    assert _merge(_second(tmp_path), ws, root_person="X2")["root_person_id"] == "X2"
    assert _json(ws, "project.json")["root_person_id"] == "X2"


def test_merge_refuses_a_root_person_it_would_not_set(tmp_path, ws):
    before = _files(ws)
    with pytest.raises(ValueError, match="keeps the project's root person"):
        _merge(_second(tmp_path), ws, root_person="X1")
    assert _files(ws) == before


def test_merge_refuses_person_ids_in_use_and_names_them(tmp_path, ws, capsys):
    second = _ged(tmp_path / "second.ged", [("I1", "Linnet /Marlow/"), ("I7", "Robin /Marlow/"), ("X1", "Jay /Marlow/")])
    before = _files(ws)
    assert main(["--root", str(ws), "import", "gedcom", second, "--merge"]) == 2
    err = capsys.readouterr().err
    assert "Person IDs already in use: I1, I7." in err and "X1" not in err
    assert _files(ws) == before


@pytest.mark.parametrize("legacy_id", ["X1", "@X1@"])   # as `person merge` and an older migration leave it
def test_merge_refuses_an_id_that_opens_another_person(tmp_path, ws, legacy_id):
    shard = next(p for p in (ws / "data" / "persons").glob("*.json") if "I9" in json.loads(p.read_text()))
    people = json.loads(shard.read_text())
    people["I9"]["legacy_ids"] = [legacy_id]
    shard.write_text(json.dumps(people), encoding="utf-8")
    with pytest.raises(ValueError, match="already in use: X1"):
        _merge(_second(tmp_path), ws)


def test_merge_refuses_an_id_existing_events_use_for_a_missing_person(tmp_path, ws):
    _write(ws, "data/events/by-volume/parish.json", {"ev_old": {
        "id": "ev_old", "kind": "residence", "participants": [{"person_id": "X3", "role": "principal"}]}})
    before = _files(ws)
    with pytest.raises(ValueError, match="missing from the workspace: X3"):
        _merge(_second(tmp_path), ws)
    assert _files(ws) == before


def test_merge_refuses_relationship_ids_in_use_and_names_them(tmp_path, ws):
    _write(ws, "data/relationships/zz.json", {"rel_couple_X2_X3": {
        "id": "rel_couple_X2_X3", "kind": "couple", "from_person_id": "I8", "to_person_id": "I9", "role": "marriage"}})
    before = _files(ws)
    with pytest.raises(ValueError, match="Relationship IDs already in use: rel_couple_X2_X3"):
        _merge(_second(tmp_path), ws)
    assert _files(ws) == before


def test_merged_people_get_slugs_of_their_own(tmp_path, ws):
    first = _all(ws, "persons")["I1"]
    _merge(_ged(tmp_path / "second.ged", [("X1", "Wren1 /Ashby/")]), ws)
    assert _all(ws, "persons")["X1"]["slug"] == first["slug"] + "-2"


def test_merge_leaves_existing_places_unchanged(tmp_path, ws):
    places = _json(ws, "data/places.json")
    places["pl_millbrook"].update(country="GB", lat=51.0, lon=-1.0)
    _write(ws, "data/places.json", places)
    _merge(_second(tmp_path, place="Millbrook, Examplia, USA"), ws)
    _merge(_ged(tmp_path / "third.ged", [("Y1", "Teal /Marlow/")], place="Millbrook, Examplia, USA"), ws)
    _merge(_ged(tmp_path / "fourth.ged", [("Z1", "Kite /Marlow/")], place="Millbrook"), ws)
    after = _json(ws, "data/places.json")
    assert {k: after[k] for k in places} == places
    assert set(after) - set(places) == {"pl_millbrook-2"}
    used = {e["participants"][0]["person_id"]: e["place_id"] for e in _all(ws, "events").values()}
    assert (used["X1"], used["Y1"], used["Z1"]) == ("pl_millbrook-2", "pl_millbrook-2", "pl_millbrook")


def test_merge_keeps_the_earlier_import_reports(tmp_path, ws):
    first = _json(ws, "data/gedcom-import.json")
    _merge(_second(tmp_path), ws)
    second = _json(ws, "data/gedcom-import.json")
    assert second["earlier"] == [first]
    _merge(_ged(tmp_path / "third.ged", [("Y1", "Teal /Marlow/")]), ws)
    del second["earlier"]
    assert _json(ws, "data/gedcom-import.json")["earlier"] == [second, first]


@pytest.mark.parametrize("replace", [False, True])
@pytest.mark.parametrize("step", ["_write_planned_sources", "run_reasoner"])
def test_a_failed_import_leaves_the_workspace_as_it_was(tmp_path, ws, monkeypatch, replace, step):
    before = _files(ws)

    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(ig, step, fail)
    with pytest.raises(OSError, match="disk full"):
        import_gedcom_to_workspace(_second(tmp_path), str(ws), replace_existing=replace)
    assert _files(ws) == before
    assert not list((ws / "work").glob("gedcom-import-undo-*"))
    with sqlite3.connect(default_db_path(str(ws))) as con:
        assert con.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 40


def test_a_failed_undo_says_where_the_files_are(tmp_path, ws, monkeypatch):
    def fail(*args, **kwargs):
        monkeypatch.setattr(ig.os, "replace", fail)
        raise OSError("disk full")
    monkeypatch.setattr(ig, "_write_planned_sources", fail)
    with pytest.raises(RuntimeError, match="gedcom-import-undo-"):
        _merge(_second(tmp_path), ws)
    monkeypatch.undo()
    kept = next((ws / "work").glob("gedcom-import-undo-*"))
    assert len(list((kept / "data" / "persons").glob("*.json"))) > 0


def test_a_failed_database_rebuild_after_an_undo_is_reported(tmp_path, ws, monkeypatch):
    before = _files(ws)

    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(ig, "sync_db", fail)
    with pytest.raises(RuntimeError, match="files are back.*run `sync`"):
        _merge(_second(tmp_path), ws)
    assert _files(ws) == before


def test_a_plain_import_still_replaces_people_and_relationships(tmp_path, ws):
    res = import_gedcom_to_workspace(_second(tmp_path), str(ws))
    after = _state(ws)
    assert set(after["persons"]) == {"X1", "X2", "X3"}
    assert (len(after["relationships"]), len(after["events"])) == (3, 3)
    assert _json(ws, "project.json")["root_person_id"] == res["root_person_id"] == "X1"
    assert "earlier" not in _json(ws, "data/gedcom-import.json")
