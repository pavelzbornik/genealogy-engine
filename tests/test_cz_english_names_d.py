"""English names in cz/fary and cz/cuzk_mapy, with the Czech names kept as deprecated aliases for one release."""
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

RENAMED = {
    "fary": {
        "SOUBOR": "DATA_FILE", "DRUH": "RECORD_TYPE", "CIRKEV": "CHURCH_PATTERNS", "STAZENE": "DOWNLOADS",
        "rozeber": "parse_portal", "knihy": "matching_books", "chybi": "missing", "najdi_stazeny": "find_download",
        "nacti": "load_parishes", "uloz": "save_parishes",
    },
}
PAIRS = [(mod, old, new) for mod, names in RENAMED.items() for old, new in sorted(names.items())]


@pytest.mark.parametrize("mod,old,new", PAIRS)
def test_czech_name_is_a_deprecated_alias(mod, old, new):
    m = importlib.import_module(mod)
    assert hasattr(m, new)
    with pytest.warns(DeprecationWarning, match=f"{mod}.{old} is deprecated, use {mod}.{new}"):
        assert getattr(m, old) is getattr(m, new)


@pytest.mark.parametrize("mod", sorted(RENAMED))
def test_unknown_name_still_raises_attribute_error(mod):
    with pytest.raises(AttributeError):
        getattr(importlib.import_module(mod), "no_such_name")


# fary: the records keep their Czech keys and the N/O/Z codes (data/fary.json is a data contract).

PORTAL = {
    "obec": "Ves", "portal": "SOA", "id_mista": 7, "nazev_portal": "Ves (okr.)",
    "skupiny": [{"nadpis": "Parish registers : Roman Catholic Church Fara", "knihy": [
        {"cislo": "1", "roky": ["B 1800 - 1850", "D 1800 - 1820"], "typ": "book", "id": 5},
    ]}],
}


@pytest.fixture
def fary_root(tmp_path, monkeypatch):
    fary = importlib.import_module("fary")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(fary, "ROOT", str(tmp_path))
    monkeypatch.setattr(fary, "DATA_FILE", str(tmp_path / "data" / "fary.json"))
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr(fary, "DOWNLOADS", str(downloads))
    return fary, tmp_path


@pytest.mark.parametrize("cmd", ["save", "zapis"])
def test_fary_save_and_czech_alias(cmd, fary_root, capsys):
    fary, root = fary_root
    inp = root / "in.json"
    inp.write_text(json.dumps(PORTAL), encoding="utf-8")
    assert fary.main([cmd, str(inp)]) == 0
    assert "Ves (Ves (okr.)): parish Fara, 1 books" in capsys.readouterr().out
    rec = json.loads((root / "data" / "fary.json").read_text(encoding="utf-8"))["Ves"]
    assert rec["fara"] == "Fara" and rec["knihy"][0]["druhy"] == {"N": [1800, 1850], "Z": [1800, 1820]}


@pytest.mark.parametrize("cmd", ["import", "prevezmi"])
def test_fary_import_and_czech_alias(cmd, fary_root, capsys):
    fary, _ = fary_root
    assert fary.main([cmd, "Ves:123"]) == 0
    assert "missing Ves:123 (not in the download folder)" in capsys.readouterr().out


@pytest.mark.parametrize("cmd", ["missing", "chybi"])
def test_fary_missing_and_czech_alias(cmd, fary_root, capsys):
    fary, root = fary_root
    (root / "data" / "mista.json").write_text(json.dumps({"Ves": {}, "Lhota": {}}), encoding="utf-8")
    (root / "data" / "fary.json").write_text(json.dumps({"Ves": fary.parse_portal(PORTAL)}), encoding="utf-8")
    assert fary.main([cmd]) == 0
    assert capsys.readouterr().out.split() == ["Lhota"]


def test_fary_unknown_village_points_at_the_english_subcommand(fary_root, capsys):
    fary, _ = fary_root
    assert fary.main(["Lhota"]) == 2
    assert "then fary.py save." in capsys.readouterr().out


# cuzk_mapy: nothing renamed in Python, only the subcommands.

@pytest.mark.parametrize("cmd", ["point", "bod"])
def test_cuzk_point_and_czech_alias(cmd, monkeypatch, capsys):
    cuzk = importlib.import_module("cuzk_mapy")
    monkeypatch.setattr(sys, "argv", ["cuzk_mapy.py", cmd, "x", "50", "14", "200", "0.5", "0.5"])
    cuzk.main()
    assert capsys.readouterr().out.strip() == "50.000000, 14.000000"


@pytest.mark.parametrize("cmd", ["services", "sluzby"])
def test_cuzk_services_and_czech_alias(cmd, monkeypatch, capsys):
    cuzk = importlib.import_module("cuzk_mapy")
    monkeypatch.setattr(cuzk, "token", lambda: "t")
    monkeypatch.setattr(cuzk, "get", lambda url, params=None, binary=False: {"services": [
        {"name": "Archiv/CO", "type": "ImageServer"}]})
    monkeypatch.setattr(sys, "argv", ["cuzk_mapy.py", cmd])
    cuzk.main()
    assert capsys.readouterr().out.strip() == "Archiv/CO ImageServer"


def test_cuzk_missing_service_points_at_the_english_subcommand(monkeypatch):
    cuzk = importlib.import_module("cuzk_mapy")
    monkeypatch.setattr(cuzk, "token", lambda: "t")
    monkeypatch.setattr(cuzk, "get", lambda url, params=None, binary=False: {"services": []})
    with pytest.raises(SystemExit, match=r"tools/cuzk_mapy.py services\)"):
        cuzk.svc("CO")
