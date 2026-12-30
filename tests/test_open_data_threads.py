"""An open data search must not lend its place index connection to another thread. SQLite refuses such use.

Real tiny indexes of made-up places. The hook runs while the search has its index open.
"""
from __future__ import annotations

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.cz import ruian  # noqa: E402
from engine.adapters.fr.cog import FrCogProvider  # noqa: E402
from engine.core import open_data  # noqa: E402
from engine.core.place_index import get_place_index_provider  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402

PLACES = {"cz": "Lhota", "fr": "Valbourg"}
WAIT = 20   # seconds, so a deadlock fails instead of hanging


@pytest.fixture
def indexes(monkeypatch, tmp_path):
    """Both countries' indexes at the default path that the registered providers read."""
    monkeypatch.setenv("GENEALOGY_PLACE_INDEX_DIR", str(tmp_path / "places"))
    czech = get_place_index_provider("cz").default_index_path()
    ruian._write_sqlite_index(
        czech, [("lhota", "", "Lhota", "municipality", "900001", "Lhota", None, "Modrá", None, 49.3, 14.1)],
        {"provider": "cz-ruian"})
    source = tmp_path / "cog"
    source.mkdir()
    (source / "v_commune_2026.csv").write_text(
        "TYPECOM,COM,REG,DEP,LIBELLE,COMPARENT\nCOM,38500,84,38,Valbourg,\n", encoding="utf-8")
    french = get_place_index_provider("fr").default_index_path()
    FrCogProvider().build(index_path=french, source=str(source))
    return {"cz": czech, "fr": french}


@pytest.fixture
def search(monkeypatch, tmp_path):
    """Run a search and call `during` with a lookup that uses the search's own provider."""
    root = tmp_path / "ws"
    init_workspace(str(root), project_id="ws", name="WS", locale="fr", root_name="Jean Fontanel", root_sex="M",
                   root_birth_year=1890)
    real, calls = open_data.classify_surnames, []

    def run(code, during, **options):
        def classify(*args, **kwargs):
            provider, path = kwargs["place_provider"], kwargs["place_index_path"]
            assert provider is not None
            calls.append(code)
            during(lambda: names(provider, code, path))
            return real(*args, **kwargs)

        monkeypatch.setattr(open_data, "classify_surnames", classify)
        open_data.open_data_search(str(root), country=code, data_dir=str(tmp_path / "data"), surnames=["Fontanel"],
                                   **options)
        assert calls == [code]
    return run


def names(provider, code, path=None):
    return [c.name for c in provider.lookup_by_name(PLACES[code], index_path=path)]


@pytest.mark.parametrize("code,named", [("cz", False), ("fr", False), ("fr", True)])
def test_another_thread_can_look_up_places_during_a_search(indexes, search, code, named):
    def during(own_lookup):
        assert own_lookup() == [PLACES[code]]
        with ThreadPoolExecutor(1) as other:
            found = other.submit(names, get_place_index_provider(code), code, indexes[code]).result(WAIT)
        assert found == [PLACES[code]]
        assert own_lookup() == [PLACES[code]]

    search(code, during, **({"cog_index_path": indexes[code]} if named else {}))


def test_a_french_search_does_not_use_another_thread_s_session(indexes, search):
    """French only. Czech searches have always read through the registered provider."""
    opened, release = threading.Event(), threading.Event()

    def hold():
        with get_place_index_provider("fr").session(indexes["fr"]):
            opened.set()
            assert release.wait(WAIT)

    with ThreadPoolExecutor(1) as other:
        holder = other.submit(hold)
        try:
            assert opened.wait(WAIT)

            def during(own_lookup):
                assert own_lookup() == ["Valbourg"]

            search("fr", during)
        finally:
            release.set()
        holder.result(WAIT)
