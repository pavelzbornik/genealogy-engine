"""Reference data in the legacy shapes that older workspace tools read (`ref_data`).

The legacy keys (`archiv`, `klic`, `kekule`, `n`, `f`) and the "Žijící" note are the engine's legacy contract.
"""
from __future__ import annotations

import importlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core import ref_data
from engine.core.db import _init_schema, connect_db


def _workspace(tmp_path, places=None):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    if places is not None:
        (data / "places.json").write_text(json.dumps(places), encoding="utf-8")
    return data


def test_reference_data_from_canonical_workspace(tmp_path):
    data = _workspace(tmp_path, {"p": {"name": "Horní Lhota", "lat": 49, "re": "Horní Lhot"}})
    (data / "volumes.json").write_text(json.dumps({"v": {"archive": "Example Archive", "title": "Book"}}),
                                       encoding="utf-8")
    assert ref_data.is_engine_workspace(tmp_path)
    assert ref_data.load_places_legacy_shape(tmp_path)["Horní Lhota"]["re"] == "Horní Lhot"
    assert ref_data.load_volumes_legacy_shape(tmp_path)["v"]["archiv"] == "Example Archive"
    db = tmp_path / "engine.sqlite"
    with connect_db(str(db)) as con:
        _init_schema(con)
        con.execute("INSERT INTO persons(id, full_name, given_name, surname, source_file) "
                    "VALUES ('p', 'Jan Novák', 'Jan', 'Novák', 'x')")
        con.execute("INSERT INTO person_computed(person_id, primary_kekule, birth_year) VALUES ('p', 2, 1850)")
        con.execute("INSERT INTO records(id, kind, orig_text, source_file) VALUES ('r', 'census', 'Jan 1. 1. 1850', 'x')")
    assert ref_data.load_persons_legacy_shape(tmp_path, db)["p"]["kekule"] == 2
    records, transcriptions = ref_data.load_records_legacy_shape(tmp_path, db)
    assert records[0]["klic"] == "r"
    assert transcriptions["r"]["orig"] == "Jan 1. 1. 1850"


def test_legacy_workspace_is_not_detected(tmp_path):
    (tmp_path / "project.json").touch()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "osoby.py").touch()
    assert not ref_data.is_engine_workspace(tmp_path)


def test_fary_missing_accepts_engine_root(tmp_path, monkeypatch, capsys):
    _workspace(tmp_path, {"p": {"name": "Horní Lhota"}})
    import engine.adapters.cz  # noqa: F401  (puts cz/ and common/ on sys.path)
    fary = importlib.import_module("fary")
    monkeypatch.setattr(fary, "ROOT", fary.ROOT)  # main() repoints ROOT and DATA_FILE; restore them afterwards
    monkeypatch.setattr(fary, "DATA_FILE", fary.DATA_FILE)
    assert fary.main(["--engine-root", str(tmp_path), "missing"]) == 0
    assert "Horní Lhota" in capsys.readouterr().out


def test_legacy_ancestors_from_engine(tmp_path):
    db = tmp_path / "engine.sqlite"
    with connect_db(str(db)) as con:
        _init_schema(con)
        con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('p', 'Jan Novák', 'x')")
        con.execute("INSERT INTO person_computed(person_id, primary_kekule, birth_year, derived_status) "
                    "VALUES ('p', 2, 1850, 'doc')")
    ancestors = ref_data.legacy_ancestors(tmp_path, db)
    assert ancestors[2]["n"] == "Jan Novák"
    assert "* 1850" in ancestors[2]["f"]


def test_volume_upsert_translates_legacy_fields(tmp_path):
    _workspace(tmp_path)
    ref_data.upsert_volume_engine(tmp_path, "v", {"archiv": "Example Archive", "svazek": "Book",
                                                  "url": "https://example.test"})
    entry = json.loads((tmp_path / "data" / "volumes.json").read_text(encoding="utf-8"))["v"]
    assert entry["title"] == "Book"
    assert entry["archive"] == "Example Archive"


def test_legacy_ancestors_marks_living_people(tmp_path):
    db = tmp_path / "engine.sqlite"
    with connect_db(str(db)) as con:
        _init_schema(con)
        con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('p', 'Living Novák', 'x')")
        con.execute("INSERT INTO person_computed(person_id, primary_kekule, is_living) VALUES ('p', 2, 1)")
    assert "Žijící" in ref_data.legacy_ancestors(tmp_path, db)[2]["note"]


def test_database_registry_and_events(tmp_path):
    db = tmp_path / "engine.sqlite"
    with connect_db(str(db)) as con:
        _init_schema(con)
        con.execute("INSERT INTO places(id, name, lat, extra_json, source_file) "
                    "VALUES ('place', 'Horní Lhota', 49, '{\"declension_re\":\"Horní Lhot\"}', 'x')")
        con.execute("INSERT INTO volumes(id, archive, title, url, source_file) "
                    "VALUES ('v', 'Example Archive', 'Book', 'https://example.test', 'x')")
        con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('p', 'Jan Novák', 'x')")
        con.execute("INSERT INTO person_computed(person_id, primary_kekule) VALUES ('p', 2)")
        con.execute("INSERT INTO events(id, kind, date_iso, place_id, source_file) "
                    "VALUES ('e', 'birth', '1850-01-01', 'place', 'x')")
        con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) "
                    "VALUES ('e', 'p', 'principal', 'x')")
    assert ref_data.load_places_legacy_shape(tmp_path)["Horní Lhota"]["re"] == "Horní Lhot"
    assert ref_data.load_volumes_legacy_shape(tmp_path)["v"]["url"] == "https://example.test"
    assert ref_data.legacy_ancestors(tmp_path)[2]["f"] == ["* 1. 1. 1850 Horní Lhota"]
