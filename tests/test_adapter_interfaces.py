"""The interface country adapters share, checked offline.

The place index tests describe behaviour from before the providers shared a base class. All places are made up.
"""
from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.cz import ruian  # noqa: E402
from engine.adapters.cz.ruian import CzRuianProvider  # noqa: E402
from engine.adapters.fr import geneabank_catalog, geocoder as fr_geocoder, iiif, ligeo  # noqa: E402
from engine.adapters.fr.cog import FrCogProvider  # noqa: E402
from engine.adapters.it import san  # noqa: E402
from engine.core.place_index import get_place_index_provider  # noqa: E402

ENGINE_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"


# --- place indexes -------------------------------------------------------------------------------------------------

def build_cz(folder: Path) -> str:
    path = str(folder / "cz #1.sqlite")   # '#' must survive the read-only URI
    rows = [
        ("lhota", "Lhoty", "Lhota", "municipality", "900001", "Lhota", None, "Modrá", "Jižní kraj", 49.3, 14.1),
        ("lhota", "Lhoty", "Lhota", "part", "900002", "Zelená", "800002", "Zelená", None, 49.2, 17.2),
    ]
    ruian._write_sqlite_index(path, rows, {"provider": "cz-ruian", "data_date": "2026-11-30", "entry_count": "2",
                                          "municipality_count": "1", "schema_version": "1"})
    return path


def build_fr(folder: Path) -> str:
    source = folder / "cog"
    source.mkdir()
    (source / "v_commune_2026.csv").write_text(
        "TYPECOM,COM,REG,DEP,LIBELLE,COMPARENT\n"
        "COM,38500,84,38,Valbourg,\n"
        "COMD,38501,,,Ancien-Bourg,38500\n", encoding="utf-8")
    (source / "v_commune_depuis_1943.csv").write_text(
        "COM,LIBELLE,DATE_FIN\n38500,Valbourg-le-Vieux,1970-01-01\n", encoding="utf-8")
    path = str(folder / "fr #1.sqlite")
    FrCogProvider().build(index_path=path, source=str(source))
    return path


CASES = [(CzRuianProvider, build_cz, "Lhota", "900001"), (FrCogProvider, build_fr, "Valbourg", "38500")]


@pytest.mark.parametrize("provider_class,build,name,code", CASES)
def test_lookups_agree_with_and_without_a_session(tmp_path, provider_class, build, name, code):
    path, provider = build(tmp_path), provider_class()

    def answers():
        return (provider.lookup_by_name(name, index_path=path), provider.lookup_by_code(code, index_path=path),
                provider.known_districts(index_path=path))

    plain = answers()
    assert plain[0] and plain[1] and plain[2]
    with provider.session(path):
        assert answers() == plain
        with provider.session(path):
            assert answers() == plain
        assert answers() == plain   # the inner session leaves the outer one open
    assert answers() == plain
    assert provider.lookup_by_name("  ", index_path=path) == provider.lookup_by_code("", index_path=path) == []


@pytest.mark.parametrize("provider_class,build,name,code", CASES)
def test_sessions_on_two_indexes_stay_apart(tmp_path, provider_class, build, name, code):
    path, provider, missing = build(tmp_path), provider_class(), str(tmp_path / "missing.sqlite")
    with provider.session(path), provider.session(missing):
        assert provider.lookup_by_name(name, index_path=missing) == []
        assert provider.lookup_by_name(name, index_path=path)
    assert not Path(missing).exists()


@pytest.mark.parametrize("provider_class,build,name,code", CASES)
def test_a_session_closes_its_connection_after_an_error(tmp_path, provider_class, build, name, code):
    path, provider = build(tmp_path), provider_class()
    with pytest.raises(RuntimeError):
        with provider.session(path):
            raise RuntimeError("stop")
    Path(path).unlink()
    assert provider.lookup_by_name(name, index_path=path) == []


def test_cz_candidates_keep_their_fields(tmp_path):
    path, provider = build_cz(tmp_path), CzRuianProvider()
    town, part = provider.lookup_by_name("LHOTA", index_path=path)
    assert town.to_dict() == {
        "country": "CZ", "code": "900001", "name": "Lhota", "kind": "municipality", "municipality_code": "900001",
        "municipality_name": "Lhota", "part_code": None, "district": "Modrá", "region": "Jižní kraj", "lat": 49.3,
        "lon": 14.1, "source": "cz-ruian"}
    assert (part.code, part.part_code, part.region) == ("900002", "800002", None)
    assert provider.lookup_by_genitive("Lhoty", index_path=path) == [town, part]
    assert provider.lookup_by_code("800002", index_path=path) == [part]


def test_fr_candidates_keep_their_fields(tmp_path):
    path, provider = build_fr(tmp_path), FrCogProvider()
    [part] = provider.lookup_by_name("ancien-bourg", index_path=path)
    assert part.to_dict() == {
        "country": "FR", "code": "38501", "name": "Ancien-Bourg", "kind": "part", "municipality_code": "38500",
        "municipality_name": "Valbourg", "part_code": "38501", "district": "Isère", "region": None, "lat": 0.0,
        "lon": 0.0, "source": "insee-cog"}
    # A code with two names answers with the current one only
    assert [c.name for c in provider.lookup_by_code("38500", index_path=path)] == ["Valbourg"]
    # French has no genitive table, so the interface falls back to the name
    assert provider.lookup_by_genitive("Valbourg", index_path=path) == provider.lookup_by_name(
        "Valbourg", index_path=path)


def test_status_keeps_each_country_s_report(tmp_path):
    missing = str(tmp_path / "missing.sqlite")
    assert list(CzRuianProvider().status(missing)) == [
        "country", "provider", "built", "path", "size_bytes", "licence", "attribution", "source_name", "source_url"]
    assert FrCogProvider().status(missing) == {
        "built": False, "country": "FR", "provider": "insee-cog", "path": missing, "size_bytes": 0}
    broken = tmp_path / "broken.sqlite"
    broken.write_text("not a database", encoding="utf-8")
    assert CzRuianProvider().status(str(broken))["built"] is False
    assert FrCogProvider().status(str(broken))["error"] == "corrupt_index"
    cz, fr = CzRuianProvider().status(build_cz(tmp_path)), FrCogProvider().status(build_fr(tmp_path))
    assert (cz["built"], cz["entry_count"], cz["schema_version"]) == (True, 2, "1")
    assert (fr["built"], fr["entry_count"]) == (True, 3) and "schema_version" not in fr


# --- requests ------------------------------------------------------------------------------------------------------

class Reply(io.BytesIO):
    pass


REQUESTS = [
    (lambda: ruian._fetch_bytes("https://archive.invalid/a"), {"User-agent": ENGINE_AGENT}, 120),
    (lambda: ligeo._fetch_bytes("https://archive.invalid/a", accept="text/html"),
     {"User-agent": ligeo.DEFAULT_USER_AGENT, "Accept": "text/html"}, 30),
    (lambda: geneabank_catalog._fetch_bytes("https://archive.invalid/a"),
     {"User-agent": geneabank_catalog.USER_AGENT}, 120),
    (lambda: geneabank_catalog._fetch_bytes(geneabank_catalog.ROBOTS_URL),
     {"User-agent": geneabank_catalog.USER_AGENT}, 30),
    (lambda: fr_geocoder._default_fetch_json("https://archive.invalid/a"),
     {"User-agent": ENGINE_AGENT, "Accept": "application/json"}, 15),
    (lambda: iiif.fetch_manifest("https://archive.invalid/a"),
     {"User-agent": ENGINE_AGENT, "Accept": "application/json"}, 30),
    (lambda: san._fetch_json("https://archive.invalid/a"),
     {"User-agent": ENGINE_AGENT, "X-requested-with": "XMLHttpRequest"}, 30),
    (lambda: san._fetch_text("https://archive.invalid/a"), {"User-agent": ENGINE_AGENT}, 30),
]


@pytest.mark.parametrize("call,headers,timeout", REQUESTS)
def test_adapters_send_their_own_headers_and_timeout(monkeypatch, call, headers, timeout):
    from engine.adapters.common import brake
    monkeypatch.setattr(brake, "wait_turn", lambda *a, **k: None)
    sent = []

    def urlopen(request, timeout=None):
        sent.append((dict(request.header_items()), timeout, request.get_method()))
        return Reply(b"{}")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    call()
    assert sent == [(headers, timeout, "GET")]
