"""Threads that share a registered place index provider must not share its SQLite connection.

Real tiny indexes of made-up places. Each overlap is forced: one thread keeps its session open while another reads.
"""
from __future__ import annotations

import json
import sqlite3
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
from engine.core import geocoder, open_data  # noqa: E402
from engine.core.place_index import get_place_index_provider  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402

PLACES = {"cz": "Lhota", "fr": "Valbourg"}
WAIT = 20   # seconds, so a deadlock fails instead of hanging


@pytest.fixture(autouse=True)
def indexes(monkeypatch, tmp_path):
    """Both countries' indexes at the default path that the registered providers read."""
    monkeypatch.setenv("GENEALOGY_PLACE_INDEX_DIR", str(tmp_path / "places"))
    ruian._write_sqlite_index(
        get_place_index_provider("cz").default_index_path(),
        [("lhota", "", "Lhota", "municipality", "900001", "Lhota", None, "Modrá", None, 49.3, 14.1)],
        {"provider": "cz-ruian"})
    source = tmp_path / "cog"
    source.mkdir()
    (source / "v_commune_2026.csv").write_text(
        "TYPECOM,COM,REG,DEP,LIBELLE,COMPARENT\nCOM,38500,84,38,Valbourg,\n", encoding="utf-8")
    FrCogProvider().build(index_path=get_place_index_provider("fr").default_index_path(), source=str(source))


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "ws"
    init_workspace(str(root), project_id="ws", name="WS", locale="fr", root_name="Jean Fontanel", root_sex="M",
                   root_birth_year=1890)
    return root


def names(code):
    return [c.name for c in get_place_index_provider(code).lookup_by_name(PLACES[code])]


def names_in_a_session(code):
    with get_place_index_provider(code).session():
        return names(code)


def in_another_thread(read, code):
    with ThreadPoolExecutor(1) as other:
        return other.submit(read, code).result(WAIT)


@pytest.mark.parametrize("code", PLACES)
def test_threads_read_one_after_the_other(code):
    """Control: without an overlap every thread can read."""
    assert names_in_a_session(code) == in_another_thread(names_in_a_session, code) == names(code) == [PLACES[code]]


@pytest.mark.parametrize("read", [names, names_in_a_session])
@pytest.mark.parametrize("code", PLACES)
def test_another_thread_reads_while_a_session_is_open(code, read):
    with get_place_index_provider(code).session():
        assert names(code) == [PLACES[code]]
        assert in_another_thread(read, code) == [PLACES[code]]
        assert names(code) == [PLACES[code]]


def test_reused_worker_closes_only_its_own_session_after_an_error():
    provider = get_place_index_provider("fr")

    def fail_in_nested_session():
        with pytest.raises(RuntimeError, match="stop"):
            with provider.session(), provider._connection(None) as worker:
                with provider.session(provider.default_index_path()), provider._connection(None) as nested:
                    assert nested is worker
                    assert worker is not owner
                    raise RuntimeError("stop")
        return worker

    def read_again(previous):
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            previous.execute("SELECT 1")
        return names_in_a_session("fr")

    with provider.session(), provider._connection(None) as owner, ThreadPoolExecutor(1) as pool:
        closed = pool.submit(fail_in_nested_session).result(WAIT)
        assert pool.submit(read_again, closed).result(WAIT) == ["Valbourg"]
        assert names("fr") == ["Valbourg"]


def test_nested_sessions_keep_two_built_paths_separate(tmp_path):
    provider = get_place_index_provider("cz")
    other = tmp_path / "other #1 %20.sqlite"
    other.write_bytes(Path(provider.default_index_path()).read_bytes())
    with provider.session(), provider._connection(None) as first:
        with provider.session(str(other)), provider._connection(str(other)) as second:
            assert second is not first
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                second.execute("CREATE TABLE unexpected (id INTEGER)")
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            second.execute("SELECT 1")
        assert first.execute("SELECT 1").fetchone()[0] == 1


@pytest.mark.parametrize("code", PLACES)
def test_another_thread_reads_while_places_are_geocoded(monkeypatch, workspace, code):
    (workspace / "data" / "places.json").write_text(
        json.dumps({"pl_made_up": {"name": PLACES[code], "country": code.upper()}}), encoding="utf-8")
    real, found = geocoder.resolve_place_from_index, []

    def resolve(*args, **kwargs):
        found.append(in_another_thread(names, code))
        return real(*args, **kwargs)

    monkeypatch.setattr(geocoder, "resolve_place_from_index", resolve)
    geocoder.geocode_places(str(workspace), country=code, offline_only=True, dry_run=True)
    assert found == [[PLACES[code]]]


def test_a_czech_search_runs_while_another_thread_has_a_session(monkeypatch, workspace, tmp_path):
    opened, release, found = threading.Event(), threading.Event(), []
    real = open_data.classify_surnames

    def hold():
        with get_place_index_provider("cz").session():
            opened.set()
            assert release.wait(WAIT)

    def classify(*args, **kwargs):
        provider = kwargs["place_provider"]
        found.extend(c.name for c in provider.lookup_by_name("Lhota", index_path=kwargs["place_index_path"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(open_data, "classify_surnames", classify)
    with ThreadPoolExecutor(1) as other:
        holder = other.submit(hold)
        try:
            assert opened.wait(WAIT)
            open_data.open_data_search(str(workspace), country="cz", data_dir=str(tmp_path / "data"),
                                       surnames=["Lhotský"])
        finally:
            release.set()
        holder.result(WAIT)
    assert found == ["Lhota"]
