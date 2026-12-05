"""English names for the data the cz adapters own (issue #17): data/parishes.json with English keys, while an
unmigrated workspace keeps data/fary.json with its Czech keys and N/O/Z codes."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

PORTAL = {"obec": "Vinice", "portal": "SOA Třeboň", "id_mista": 7, "nazev_portal": "Vinice",
          "skupiny": [{"nadpis": "Parish registers : Roman Catholic Church Hořice",
                       "knihy": [{"cislo": "1", "id": 11, "typ": "book", "roky": ["B 1700-1750", "D 1720-1760"]}]}]}


@pytest.fixture
def fary(monkeypatch):
    return importlib.import_module("fary")


def use_file(fary, monkeypatch, path):
    monkeypatch.setattr(fary, "DATA_FILE", str(path))


def test_a_new_workspace_writes_data_parishes_json(fary, tmp_path):
    (tmp_path / "data").mkdir()
    assert fary.parishes_file(str(tmp_path)) == str(tmp_path / "data" / "parishes.json")


def test_an_unmigrated_workspace_keeps_data_fary_json(fary, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "fary.json").write_text("{}", encoding="utf-8")
    assert fary.parishes_file(str(tmp_path)) == str(tmp_path / "data" / "fary.json")


def test_parse_portal_writes_english_keys_for_parishes_json(fary, monkeypatch, tmp_path):
    use_file(fary, monkeypatch, tmp_path / "data" / "parishes.json")
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert rec == {"parish": "Hořice", "portal": "SOA Třeboň", "place_id": 7, "portal_name": "Vinice",
                   "found_on": "2026-12-05",
                   "books": [{"parish": "Hořice", "number": "1", "kinds": {"B": [1700, 1750], "D": [1720, 1760]},
                              "index": False, "id": 11, "online": True, "note": ""}]}


def test_parse_portal_keeps_the_czech_format_for_fary_json(fary, monkeypatch, tmp_path):
    use_file(fary, monkeypatch, tmp_path / "data" / "fary.json")
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert rec["fara"] == "Hořice" and rec["zjisteno"] == "2026-12-05" and rec["id_mista"] == 7
    assert rec["knihy"][0] == {"fara": "Hořice", "cislo": "1", "druhy": {"N": [1700, 1750], "Z": [1720, 1760]},
                               "rejstrik": False, "id": 11, "online": True, "pozn": ""}


@pytest.mark.parametrize("data_file", ["parishes.json", "fary.json"])
@pytest.mark.parametrize("kind", ["B", "N"])
def test_matching_books_reads_either_format_and_either_code(fary, monkeypatch, tmp_path, data_file, kind):
    use_file(fary, monkeypatch, tmp_path / "data" / data_file)
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert [b["id"] for b in fary.matching_books(rec, 1710, kind)] == [11]
    assert fary.matching_books(rec, 1755, kind) == []


@pytest.mark.parametrize("data_file", ["parishes.json", "fary.json"])
def test_the_book_line_reads_either_format(fary, monkeypatch, tmp_path, data_file):
    use_file(fary, monkeypatch, tmp_path / "data" / data_file)
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert fary._line(rec[fary._key("books")][0]).startswith("  Hořice 1: ")


@pytest.mark.parametrize("name,key", [("parishes.json", "parish"), ("fary.json", "fara")])
def test_coverage_reads_either_parish_file(tmp_path, name, key):
    from engine.core import coverage
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / name).write_text(json.dumps({"Vinice": {key: "Hořice"}}), encoding="utf-8")
    assert coverage.load_parishes(str(tmp_path)) == {"Vinice": {"parish": "Hořice"}}


def test_volume_scan_counts_are_stored_as_scans(tmp_path):
    from engine.core import ref_data
    seen = {}
    real = ref_data.upsert_registry
    ref_data.upsert_registry = lambda root, kind, vid, entry, db_path=None: seen.update(entry)
    try:
        ref_data.upsert_volume_engine(str(tmp_path), "v1", {"svazek": "Book 1", "snimku": 120, "archiv": "SOA"})
    finally:
        ref_data.upsert_registry = real
    assert seen == {"title": "Book 1", "scans": 120, "archive": "SOA"}


def test_an_unmigrated_workspace_keeps_storing_snimku(tmp_path):
    from engine.core import ref_data
    (tmp_path / "pracovni").mkdir()
    seen = {}
    real = ref_data.upsert_registry
    ref_data.upsert_registry = lambda root, kind, vid, entry, db_path=None: seen.update(entry)
    try:
        ref_data.upsert_volume_engine(str(tmp_path), "v1", {"svazek": "Book 1", "snimku": 120})
    finally:
        ref_data.upsert_registry = real
    assert seen == {"title": "Book 1", "snimku": 120}
