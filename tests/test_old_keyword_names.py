"""Renamed public adapter functions still accept their Czech keyword names, with a DeprecationWarning, until every known workspace has moved on.

brake, cache, json_lock and kramerius7 are covered in test_common_english_names.py and test_cz_english_names_c.py.
"""
from __future__ import annotations

import importlib
import inspect
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

# module -> function -> {old keyword: new keyword}
OLD_KWARGS = {
    "command_guard": {"reason": {"nastroj": "tool", "prikaz": "command"}},
    "network_guard": {"python_code": {"od": "pos"}},
    "ebadatelna": {
        "fetch_page": {"co": "what"},
        "find_localities": {"nazev": "title", "tagy": "tags"},
        "scan_link": {"druh": "kind"},
        "save_scan": {"druh": "kind", "volby": "options"},
        "write_volume": {"klic": "key", "zaznam": "record"},
    },
    "parishes": {
        "parse_portal": {"zjisteno": "found_on"},
        "matching_books": {"zaznam": "record", "rok": "year", "druh": "kind"},
        "missing": {"mista": "places", "fary": "parishes"},
        "find_download": {"slozka": "folder", "velikost": "size"},
        "save_parishes": {"fary": "parishes", "puvodni": "original"},
    },
    "folio": {"estimate": {"dvojice": "pairs", "cil": "target"}},
    "portafontium": {
        "book_page": {"kniha": "book"},
        "info": {"kniha": "book"},
        "scan": {"kniha": "book"},
        "fetch_scan": {"kniha": "book", "nahled": "preview"},
        "place_books": {"nazev": "name"},
        "print_by_parish": {"knihy": "books"},
        "write_volume": {"kniha": "book", "jen_vypsat": "print_only"},
    },
}


@pytest.fixture(autouse=True)
def _long_argv(monkeypatch):
    """portafontium exits at import on a short argv, so give every test one that lets it load."""
    monkeypatch.setattr(sys, "argv", ["adapter.py", "info"])


WIRED = [(mod, func, old, new) for mod, funcs in OLD_KWARGS.items() for func, names in funcs.items()
         for old, new in names.items()]


@pytest.mark.parametrize("mod,func,old,new", WIRED, ids=[f"{m}.{f}({o}=)" for m, f, o, _ in WIRED])
def test_every_old_keyword_maps_to_its_english_name(mod, func, old, new):
    """Passing both names is refused before the function body runs, which proves the mapping without network."""
    fn = getattr(importlib.import_module(mod), func)
    assert old not in inspect.signature(fn.__wrapped__).parameters
    assert new in inspect.signature(fn.__wrapped__).parameters
    with pytest.raises(TypeError, match=f"got both {old}= and {new}="), \
            pytest.warns(DeprecationWarning, match=rf"{mod}\.{func}\({old}=\) is deprecated, use {new}="):
        fn(**{old: None, new: None})


def test_hlidac_prikazu_reason_with_old_keywords_matches_new():
    m = importlib.import_module("command_guard")
    expected = m.reason(tool="Bash", command="curl https://example.org")
    with pytest.warns(DeprecationWarning):
        assert m.reason(nastroj="Bash", prikaz="curl https://example.org") == expected


def test_hlidac_site_python_code_with_old_keyword_matches_new():
    m = importlib.import_module("network_guard")
    cmd = "python -c 'print(1)'"
    expected = m.python_code(cmd, pos=0)
    with pytest.warns(DeprecationWarning):
        assert m.python_code(cmd, od=0) == expected


def test_hlidac_site_cist_is_a_deprecated_alias_of_read_file():
    m = importlib.import_module("network_guard")
    with pytest.warns(DeprecationWarning, match=r"network_guard\.cist is deprecated, use network_guard\.read_file"):
        assert m.cist is m.read_file


def test_folio_estimate_with_old_keywords_matches_new():
    m = importlib.import_module("folio")
    pairs = [(1, 1), (11, 6)]
    expected = m.estimate(pairs=pairs, target=5)
    with pytest.warns(DeprecationWarning):
        assert m.estimate(dvojice=pairs, cil=5) == expected


def test_fary_missing_with_old_keywords_matches_new():
    m = importlib.import_module("parishes")
    places, parishes = {"Horní Lhota": {}, "Dolní Lhota": {}}, {"Horní Lhota": {"fara": "Lhota"}}
    expected = m.missing(places=places, parishes=parishes)
    with pytest.warns(DeprecationWarning):
        assert m.missing(mista=places, fary=parishes) == expected


def test_portafontium_svazek_jen_vypsat_still_prints_only(monkeypatch, capsys):
    """The case that broke in the workspace: the old function name with its old keyword."""
    m = importlib.import_module("portafontium")
    monkeypatch.setattr(m, "info", lambda book: (book, {"Signatura": "Sig 1", "Typ": "N"}, [1, 2], None))
    with pytest.warns(DeprecationWarning):
        m.svazek(kniha="abc", jen_vypsat=True)
    out = capsys.readouterr().out
    key, _, body = out.partition(" ")
    assert key == "pf_abc"
    assert json.loads(body)["snimku"] == 2


def test_coverage_keeps_its_old_names():
    from engine.core import coverage
    people = {"I1": {"name": "Anna", "by": 1850, "birth": ["1850", "Lhota"], "records": ["r1"]}}
    records = [{"klic": "r1", "nazev": "Record", "druh": "N"}]
    parishes = {"Lhota": {"parish": "Lhota"}}
    new = coverage.worklist_rows(people, records, None, parishes)
    assert coverage.stav(people, records, None, parishes) == new
    assert coverage.stav(people=people, zaznamy=records, snapshot=None, fary=parishes) == new
    assert coverage.SCITANI is coverage.CZ_CENSUS_YEARS
    assert coverage.KLIC_SCITANI is coverage.CENSUS_KEY_RE
