"""English names in kramerius7, folio and police_registrations, with the Czech names kept as deprecated aliases.

kramerius.py runs its whole job at import time and has no Czech identifiers, so it has no test here.
police_registrations exits at import time without arguments, so it gets no alias block; its CLI is tested through a
subprocess with arguments that fail before any request.
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

RENAMED = {
    "kramerius7": {
        "KNIHOVNY": "LIBRARIES", "API_HOSTY": "API_HOSTS", "POLE": "FIELDS", "parse_polozka": "parse_item",
        "parse_hledani": "parse_search", "parametry_hledani": "search_params", "hledej": "search", "polozka": "item",
    },
    "folio": {"poradi": "position", "odhad": "estimate"},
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


# ---------------------------------------------------------------- kramerius7

@pytest.fixture
def k7(monkeypatch):
    m = importlib.import_module("kramerius7")

    def no_network(url):
        raise AssertionError("network used: " + url)

    monkeypatch.setattr(m, "_fetch", no_network)
    return m


@pytest.mark.parametrize("cmd", ["search", "hledej", "title", "titul"])
def test_kramerius7_search_commands_and_czech_aliases_reject_an_empty_query(cmd, k7, capsys):
    assert k7.main([cmd, " "]) == 2
    assert capsys.readouterr().err == "Error: Enter a non-empty query.\n"


@pytest.mark.parametrize("flag", ["--rows", "--radku"])
def test_kramerius7_rows_flag_and_czech_alias(flag, k7, capsys):
    assert k7.main(["search", "Novak", flag, "0"]) == 2
    assert capsys.readouterr().err == "Error: The number of rows must be positive.\n"


@pytest.mark.parametrize("flags", [["--from", "1900", "--to", "1800"], ["--od", "1900", "--do", "1800"]])
def test_kramerius7_year_flags_and_czech_aliases(flags, k7, capsys):
    assert k7.main(["search", "Novak", *flags]) == 2
    assert capsys.readouterr().err == "Error: The start year must not be greater than the end year.\n"


@pytest.mark.parametrize("cmd", ["item", "polozka"])
def test_kramerius7_item_command_and_czech_alias_reject_an_empty_pid(cmd, k7, capsys):
    assert k7.main([cmd, " "]) == 2
    assert capsys.readouterr().err == "Error: Enter the item pid, including uuid:.\n"


@pytest.mark.parametrize("flag", ["--library", "--knihovna"])
@pytest.mark.parametrize("before", [True, False])
def test_kramerius7_library_flag_and_czech_alias(flag, before, k7, monkeypatch, capsys):
    seen = {}

    def fake_search(p, library):
        seen.update(p=p, library=library)
        return {"celkem": 0, "vysledky": []}

    monkeypatch.setattr(k7, "_search", fake_search)
    args = [flag, "cdk", "search", "Novak"] if before else ["search", "Novak", flag, "cdk"]
    assert k7.main(args + ["--public-only", "--json"]) == 0
    assert seen["library"] == "cdk"
    assert "accessibility:public" in seen["p"]["fq"]
    assert '"celkem": 0' in capsys.readouterr().out


def test_kramerius7_czech_public_only_flag_still_works(k7, monkeypatch):
    seen = {}
    monkeypatch.setattr(k7, "_search", lambda p, library: seen.update(p=p) or {"celkem": 0, "vysledky": []})
    assert k7.main(["hledej", "Novak", "--jen-volne"]) == 0
    assert "accessibility:public" in seen["p"]["fq"]


def test_kramerius7_old_keyword_arguments_warn_and_still_work(k7):
    new = k7.search_params("Novak", year_from=1800, year_to=1900, rows=5, public_only=True, titles=True)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        old = k7.search_params("Novak", od=1800, do=1900, radku=5, jen_volne=True, nazvy=True)
    assert old == new
    assert sorted(str(w.message) for w in caught if w.category is DeprecationWarning) == sorted(
        f"kramerius7.search_params({o}=) is deprecated, use {n}="
        for o, n in [("od", "year_from"), ("do", "year_to"), ("radku", "rows"), ("jen_volne", "public_only"),
                     ("nazvy", "titles")])
    with pytest.raises(TypeError, match="got both od= and year_from="):
        k7.search_params("Novak", od=1800, year_from=1800)
    with pytest.warns(DeprecationWarning, match=r"kramerius7.item\(knihovna=\) is deprecated, use library="):
        with pytest.raises(ValueError, match="Enter the item pid"):
            k7.item(" ", knihovna="cdk")


def test_kramerius7_output_keys_stay_czech(k7):
    v = k7.parse_item({"pid": "uuid:1", "title.search": "T", "licenses": ["public"]}, library="cdk")
    assert set(v) == {"pid", "nazev", "rok", "model", "dostupnost", "licence", "koren_nazev", "koren_pid", "odkaz"}
    d = k7.parse_search({"response": {"docs": [], "numFound": 0}})
    assert d == {"celkem": 0, "vysledky": []}


# ---------------------------------------------------------------- folio

def test_folio_main_still_estimates(capsys):
    folio = importlib.import_module("folio")
    folio.main(["14=5r", "31=13v", "9v"])
    assert "folio 9v" in capsys.readouterr().out


# ---------------------------------------------------------------- police_registrations

@pytest.mark.parametrize("cmd", ["card", "karta"])
def test_policie_card_command_and_czech_alias_check_the_number(cmd):
    """A non-numeric card number fails before any request, so the subprocess stays off the network."""
    script = ROOT / "engine" / "adapters" / "cz" / "police_registrations.py"
    # brake lives in common/ here (next to the script upstream), so put common/ on the path.
    env = {**os.environ, "PYTHONPATH": str(ROOT / "engine" / "adapters" / "common")}
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), cmd, "abc", "out.jpg", "Novak"],
                       capture_output=True, text=True, encoding="utf-8", timeout=30, env=env)
    assert r.returncode == 1
    assert "police_registrations.py card <number> <output.jpg>" in r.stderr
    assert "The Czech alias karta still works until every known workspace uses the English names." in r.stderr


def test_kramerius7_old_slova_keyword_still_works(k7, monkeypatch):
    with pytest.warns(DeprecationWarning, match=r"kramerius7\.search_params\(slova=\) is deprecated, use words="):
        assert k7.search_params(slova="Novak") == k7.search_params("Novak")
    seen = {}
    monkeypatch.setattr(k7, "_search", lambda p, library: seen.update(p=p) or {"celkem": 0, "vysledky": []})
    with pytest.warns(DeprecationWarning, match=r"kramerius7\.search\(slova=\) is deprecated, use words="):
        k7.search(slova="Novak")
    assert seen["p"] == k7.search_params("Novak")
