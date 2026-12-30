"""Core code and commands take the open data and surname sources from the country adapters.

Offline, with invented names and files. The `pins` describe behaviour from before the dispatch moved.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main as cli  # noqa: E402
from engine.adapters.common import countries  # noqa: E402
from engine.adapters.common.interfaces import CountryAdapter, SurnameStatistics, UnsupportedCapability  # noqa: E402
from engine.adapters.cz.open_data import cz_cache_status  # noqa: E402
from engine.adapters.fr.cog import FrCogProvider  # noqa: E402
from engine.adapters.fr.open_data import fr_cache_status  # noqa: E402
from engine.core.batch import run_manifest  # noqa: E402
from engine.core.open_data import open_data_search, open_data_status  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402

COUNTRIES = [("cz", "czech-open-data", cz_cache_status), ("fr", "french-open-data", fr_cache_status)]


@pytest.fixture(autouse=True)
def _no_real_data(monkeypatch, tmp_path):
    """Keep the user's own data folder and place indexes out of the tests."""
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path / "home"))
    monkeypatch.setenv("GENEALOGY_PLACE_INDEX_DIR", str(tmp_path / "places"))


def workspace(folder: Path) -> str:
    root = folder / "ws"
    init_workspace(str(root), project_id="ws", name="WS", locale="fr", root_name="Jean Fontanel", root_sex="M",
                   root_birth_year=1890)
    return str(root)


# --- pins ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("country,folder,cache_status", COUNTRIES)
def test_status_reads_the_country_s_own_folder(tmp_path, country, folder, cache_status):
    default = tmp_path / "home" / "data" / folder
    for given, used in ((None, default), (str(tmp_path / "mine"), tmp_path / "mine")):
        report = open_data_status(f" {country.upper()} ", data_dir=given)
        index = report.pop("place_index")
        assert report == cache_status(str(used))
        assert (index["built"], index["country"]) == (False, country.upper())


@pytest.mark.parametrize("country", ["it", "xx", ""])
def test_a_country_without_open_data_is_refused_by_name(tmp_path, country):
    message = f"Unsupported open-data country '{country}' (supported: cz, fr)"
    with pytest.raises(ValueError) as status:
        open_data_status(country)
    with pytest.raises(ValueError) as search:   # before the workspace is read
        open_data_search(str(tmp_path / "missing"), country=country, data_dir=str(tmp_path))
    assert str(status.value) == str(search.value) == message


def test_each_country_keeps_its_own_search_options(tmp_path):
    root, data = workspace(tmp_path), str(tmp_path / "data")
    with pytest.raises(ValueError, match="Unknown Czech open-data dataset 'invented'"):
        open_data_search(root, country="cz", data_dir=data, surnames=["Lhotský"], datasets=["invented"])
    # Czech ignores the French options, and French ignores the Czech list of datasets
    czech = open_data_search(root, country="cz", data_dir=data, surnames=["Lhotský"], include_sirene=True,
                             include_elus=True, cog_index_path=str(tmp_path / "missing.sqlite"))
    assert czech["datasets_missing"] == ["justice", "ares", "volby", "res", "psp", "udhpsh"]
    french = open_data_search(root, country="fr", data_dir=data, surnames=["Fontanel"], datasets=["invented"],
                              include_sirene=True)
    assert "sirene" in french["datasets_missing"] and "rne_elus" not in french["datasets_missing"]
    assert "invented" not in french["datasets_missing"]


# --- the interface -------------------------------------------------------------------------------------------------

def test_open_data_is_listed_per_country():
    assert [a.code for a in countries.country_adapters("open_data")] == ["cz", "fr"]
    with pytest.raises(UnsupportedCapability, match=r"The Italy adapter \(it\) has no open_data\."):
        countries.country_adapter("it").open_data()


def test_surname_statistics_are_found_by_provider():
    assert countries.surname_statistics("cz-mvcr").files == ("obec", "dnar")
    assert countries.surname_statistics("fr-insee").files == ("dep", "nat")
    with pytest.raises(ValueError, match="No surname statistics from 'kotik'. Available: cz-mvcr, fr-insee"):
        countries.surname_statistics("kotik")


# --- the call sites ------------------------------------------------------------------------------------------------

def replace_adapter(monkeypatch, code, **loaders):
    monkeypatch.setitem(countries._ADAPTERS, code, CountryAdapter(code, "Invented", **loaders))


def replace_open_data(monkeypatch, code):
    """An adapter that records what the core asks it."""
    from engine.adapters.common.interfaces import OpenData
    asked = {}
    place_index = countries.country_adapter(code).open_data().place_index

    def status(data_dir):
        asked["status"] = data_dir
        return {"country": code.upper(), "datasets": {}}

    def search(data_dir, surnames, query):
        asked["search"] = (data_dir, list(surnames), query)
        return {"entries": [], "datasets_searched": ["invented"], "datasets_missing": [], "counts_by_dataset": {}}

    def national_counts(data_dir, surnames):
        asked["counts"] = (data_dir, list(surnames))
        return {}

    source = OpenData(folder="invented-data", status=status, place_index=place_index, search=search,
                      national_counts=national_counts)
    replace_adapter(monkeypatch, code, load_open_data=lambda: source)
    return asked


@pytest.mark.parametrize("code", ["cz", "fr"])
def test_status_and_search_ask_the_adapter(monkeypatch, tmp_path, code):
    root = workspace(tmp_path)
    asked = replace_open_data(monkeypatch, code)
    assert open_data_status(code)["datasets"] == {}
    assert asked["status"] == str(tmp_path / "home" / "data" / "invented-data")
    report = open_data_search(root, country=code, data_dir="somewhere", surnames=["Fontanel"], datasets=["one"],
                              include_sirene=True)
    assert report["datasets_searched"] == ["invented"]
    assert asked["counts"] == ("somewhere", ["Fontanel"])
    data_dir, surnames, query = asked["search"]
    assert (data_dir, surnames) == ("somewhere", ["Fontanel"])
    assert (list(query.datasets), query.include_sirene, query.include_elus) == (["one"], True, False)
    assert (query.place_index, query.place_index_path) == (None, None)   # no index is built


def test_search_uses_the_french_index_the_caller_names(monkeypatch, tmp_path):
    root, source, built = workspace(tmp_path), tmp_path / "cog", str(tmp_path / "cog.sqlite")
    source.mkdir()
    (source / "v_commune_2026.csv").write_text(
        "TYPECOM,COM,REG,DEP,LIBELLE,COMPARENT\nCOM,38500,84,38,Valbourg,\n", encoding="utf-8")
    FrCogProvider().build(index_path=built, source=str(source))

    asked = replace_open_data(monkeypatch, "fr")
    open_data_search(root, country="fr", data_dir="somewhere", surnames=["Fontanel"], cog_index_path=built)
    query = asked["search"][2]
    assert query.place_index_path == built
    assert [c.name for c in query.place_index.lookup_by_code("38500", index_path=built)] == ["Valbourg"]

    missing = str(tmp_path / "missing.sqlite")
    open_data_search(root, country="fr", data_dir="somewhere", surnames=["Fontanel"], cog_index_path=missing)
    assert asked["search"][2].place_index is None

    asked = replace_open_data(monkeypatch, "cz")   # the option names a French index
    open_data_search(root, country="cz", data_dir="somewhere", surnames=["Fontanel"], cog_index_path=built)
    assert (asked["search"][2].place_index, asked["search"][2].place_index_path) == (None, None)


def replace_statistics(monkeypatch, code, provider, files):
    """Statistics that name the paths they got and stop, so nothing is written."""
    def load(*paths):
        raise ValueError("asked for " + " ".join(os.path.basename(p) for p in paths))

    source = SurnameStatistics(provider, files, load)
    replace_adapter(monkeypatch, code, load_surname_statistics=lambda: source)


# The files are listed in reverse, so the order must come from the adapter
IMPORTS = [("cz", "cz-mvcr", ("dnar", "obec")), ("fr", "fr-insee", ("nat", "dep"))]


@pytest.mark.parametrize("code,provider,files", IMPORTS)
def test_the_surname_import_command_asks_the_adapter(monkeypatch, tmp_path, capsys, code, provider, files):
    root = workspace(tmp_path)
    replace_statistics(monkeypatch, code, provider, files)
    options = [part for name in files for part in ("--" + name, str(tmp_path / (name + ".txt")))]
    capsys.readouterr()
    assert cli(["--root", root, "surname", "import", provider, *options]) == 2
    out, err = capsys.readouterr()
    assert (out, err) == ("", "asked for " + " ".join(name + ".txt" for name in files) + "\n")
    assert not Path(root, "data", "surnames.json").exists()


@pytest.mark.parametrize("code,provider,files", IMPORTS)
def test_the_surname_import_step_asks_the_adapter(monkeypatch, tmp_path, code, provider, files):
    root = workspace(tmp_path)
    replace_statistics(monkeypatch, code, provider, files)
    step = dict({name: name + ".txt" for name in files}, op="surname import " + provider)
    result = run_manifest(root, [step])
    assert not result["ok"], json.dumps(result)
    assert "asked for " + " ".join(name + ".txt" for name in files) in result["steps"][0]["error"]
    assert not Path(root, "data", "surnames.json").exists()
