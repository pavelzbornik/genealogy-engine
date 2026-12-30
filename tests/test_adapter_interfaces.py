"""The interface country adapters share, checked offline.

The place index tests describe behaviour from before the providers shared a base class. All places are made up.
"""
from __future__ import annotations

import io
import os
import sqlite3
import subprocess
import sys
import urllib.request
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


def run_fresh(folder: Path, code: str) -> None:
    """Run `code` in a new process. With -m, because the brake reroutes `python -c` and would already be loaded."""
    (folder / "fresh_check.py").write_text(code, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(folder), str(ROOT)])}
    done = subprocess.run([sys.executable, "-m", "fresh_check"], cwd=folder, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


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
            with provider._connection(path) as con:
                assert con.execute("SELECT 1").fetchone()[0] == 1
            raise RuntimeError("stop")
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        con.execute("SELECT 1")
    assert provider.lookup_by_name(name, index_path=path)   # a new connection, not the closed one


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


STOPPABLE = [
    (lambda url: ruian._fetch_bytes(url)),
    (lambda url: ligeo._fetch_bytes(url)),
    (lambda url: geneabank_catalog._fetch_bytes(url)),
    (lambda url: fr_geocoder._default_fetch_json(url)),
    (lambda url: iiif.fetch_manifest(url)),
    (lambda url: san._fetch_json(url)),
    (lambda url: san._fetch_text(url)),
]


PROXY = ("proxy.invalid", 3128)
ROUTES = [("http", False), ("http", True), ("https", False), ("https", True)]


class Contacted(Exception):
    """A request got as far as opening a connection."""


@pytest.fixture
def route(monkeypatch, request):
    """Send urllib through the given route, whatever proxy the shell or system sets, and stop it at the socket."""
    import socket

    scheme, proxied = request.param
    proxies = {scheme: "http://%s:%d" % PROXY} if proxied else {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    monkeypatch.setattr(urllib.request, "_opener", opener)   # urlopen() keeps its first opener for the whole process
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host, proxies=None: False)   # NO_PROXY, system settings

    def connect(address, *args, **kwargs):
        raise Contacted(address)

    monkeypatch.setattr(socket, "create_connection", connect)
    return scheme, proxied


@pytest.mark.parametrize("route", ROUTES, indirect=True)
@pytest.mark.parametrize("fetch", STOPPABLE)
def test_a_stopped_site_is_refused_before_any_connection(route, fetch):
    from engine.adapters.common import brake
    host = "archivinazionali.cultura.gov.it"
    with pytest.raises(brake.Stopped):   # recording a stop raises too
        brake.stop_site(host, "refused in a test")
    with pytest.raises(SystemExit) as refused:
        fetch(f"{route[0]}://{host}/a")
    assert refused.value.code == 3


@pytest.mark.parametrize("route", ROUTES, indirect=True)
def test_a_script_ban_is_refused_before_any_connection(route):
    from engine.adapters.common.polite_fetch import polite_get
    with pytest.raises(SystemExit) as refused:
        polite_get(f"{route[0]}://digi.archives.cz/a", headers={}, timeout=5)
    assert refused.value.code == 3


@pytest.mark.parametrize("route", ROUTES, indirect=True)
def test_an_allowed_site_is_contacted_over_the_same_route(route):
    """Without a stop the request reaches the socket, so the refusals above come from the brake."""
    from engine.adapters.common.polite_fetch import polite_get
    scheme, proxied = route
    with pytest.raises(Contacted) as contacted:
        polite_get(f"{scheme}://archive.invalid/a", headers={}, timeout=5)
    direct = ("archive.invalid", 443 if scheme == "https" else 80)
    assert contacted.value.args[0] == (PROXY if proxied else direct)


BYPASSES = [("NO_PROXY", "*"), ("no_proxy", "*"), ("NO_PROXY", "archive.invalid"), ("no_proxy", "archive.invalid"),
            ("NO_PROXY", ".invalid"), ("no_proxy", ".invalid"), ("platform", None)]


@pytest.fixture
def bypass(monkeypatch, request):
    """A shell or system setting that tells urllib to skip the proxy."""
    name, value = request.param
    for variable in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(variable, raising=False)
    if name == "platform":   # Windows and macOS read the system settings instead
        monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host, proxies=None: True)
    else:
        monkeypatch.setenv(name, value)
    assert urllib.request.proxy_bypass("archive.invalid")


@pytest.mark.parametrize("route", ROUTES, indirect=True)
@pytest.mark.parametrize("bypass", BYPASSES, indirect=True, ids=lambda b: "-".join(filter(None, b)))
def test_a_proxy_bypass_setting_does_not_change_the_route(bypass, route):   # bypass first, as in a real shell
    test_an_allowed_site_is_contacted_over_the_same_route(route)


def test_polite_get_loads_the_brake_and_raises_http_errors_once(tmp_path):
    """In a fresh process, so nothing else has installed the brake."""
    code = """
import http.client, sys, urllib.error, urllib.request
from engine.adapters.common.polite_fetch import polite_get
assert not getattr(http.client.HTTPConnection, "_slusne", False)
calls = []
def refuse(request, timeout=None):
    assert http.client.HTTPConnection._slusne
    calls.append(request.full_url)
    raise urllib.error.HTTPError(request.full_url, 403, "no", {}, None)
urllib.request.urlopen = refuse
try:
    polite_get("https://archive.invalid/a", headers={}, timeout=5)
except urllib.error.HTTPError as exc:
    assert exc.code == 403
else:
    sys.exit("no error")
assert len(calls) == 1
"""
    run_fresh(tmp_path, code)


# --- the interface -------------------------------------------------------------------------------------------------

def test_capabilities_are_listed_per_country():
    from engine.adapters.common.countries import country_adapter, country_adapters
    assert {a.code: sorted(a.capabilities) for a in country_adapters()} == {
        "cz": ["open_data", "place_index", "surname_statistics"],
        "fr": ["open_data", "place_index", "surname_statistics"], "it": []}
    assert country_adapter(" CZ ") is country_adapter("cz")
    assert country_adapter("fr").supports("place_index") and not country_adapter("it").supports("place_index")
    assert [a.code for a in country_adapters("surname_statistics")] == ["cz", "fr"]


def test_listing_capabilities_loads_no_country_module(tmp_path):
    code = ("import sys\nfrom engine.adapters.common.countries import country_adapters\n"
            "assert [a.name for a in country_adapters('place_index')] == ['Czechia', 'France']\n"
            "loaded = [m for m in sys.modules if m.startswith(('engine.adapters.cz', 'engine.adapters.fr', "
            "'engine.adapters.it'))]\nassert not loaded, loaded\n")
    run_fresh(tmp_path, code)


def test_unsupported_capability_and_country_are_refused():
    from engine.adapters.common.countries import country_adapter, country_adapters
    from engine.adapters.common.interfaces import UnsupportedCapability
    italy = country_adapter("it")
    for ask, capability in ((italy.place_index, "place_index"), (italy.surname_statistics, "surname_statistics")):
        with pytest.raises(UnsupportedCapability) as refused:
            ask()
        assert isinstance(refused.value, ValueError)
        assert (refused.value.country, refused.value.capability) == ("it", capability)
        assert str(refused.value) == f"The Italy adapter (it) has no {capability}."
    with pytest.raises(ValueError, match="No adapter for country 'xx'. Available: cz, fr, it"):
        country_adapter("xx")
    # A misspelt capability is an error, not "unsupported"
    with pytest.raises(ValueError, match="Unknown capability 'scans'"):
        italy.supports("scans")
    with pytest.raises(ValueError, match="Unknown capability 'scans'"):
        country_adapters("scans")


@pytest.mark.parametrize("country,provider_class", [("cz", CzRuianProvider), ("fr", FrCogProvider)])
def test_place_index_comes_from_the_adapter(country, provider_class):
    from engine.adapters.common.countries import country_adapter
    provider = country_adapter(country).place_index()
    assert type(provider) is provider_class
    assert type(get_place_index_provider(country)) is provider_class
    assert provider.country == country.upper()


def test_surname_statistics_match_the_country_modules(tmp_path, monkeypatch):
    from engine.adapters.common.countries import country_adapter
    from engine.adapters.cz import mvcr_names
    from engine.adapters.fr import insee_noms
    dep, nat = tmp_path / "dep.txt", tmp_path / "nat.txt"
    decades = "\t".join(f"_{d}" for d in insee_noms.DECADES)
    dep.write_text(f"NOM\tDEP\t{decades}\nMARCHAND\t38\t" + "\t".join(["4"] * 11) + "\n", encoding="latin-1")
    nat.write_text(f"NOM\t{decades}\nMARCHAND\t" + "\t".join(["5"] * 11) + "\n", encoding="latin-1")
    french = country_adapter("fr").surname_statistics()
    assert (french.provider, french.files) == ("fr-insee", ("dep", "nat"))
    wanted = {"line": ["Marchand"]}
    result = french.load(str(dep), str(nat))(wanted)
    assert result == insee_noms.provider(str(dep), str(nat))(wanted)
    assert (result["line"]["total"], result["line"]["regions"]) == (55, {"38": 44})

    czech = country_adapter("cz").surname_statistics()
    assert (czech.provider, czech.files) == ("cz-mvcr", ("obec", "dnar"))
    monkeypatch.setitem(sys.modules, "xlrd", None)   # the optional reader stays optional and says how to add it
    with pytest.raises(ValueError, match="needs xlrd"):
        czech.load("obec.xls", "dnar.xls")
    assert czech.load is mvcr_names.provider


def test_a_missing_statistics_file_is_reported_early(tmp_path):
    from engine.adapters.common.countries import country_adapter
    with pytest.raises(FileNotFoundError):
        country_adapter("fr").surname_statistics().load(str(tmp_path / "no.txt"), str(tmp_path / "no.txt"))
