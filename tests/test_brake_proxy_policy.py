"""Exercise the installed HTTP brake with fictional sites and in-memory connections."""
import http.client
import io
import re
import socket
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.request import Request

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SITE = "archive.invalid"
ENCODED_SITE = "%61rchive%2Einvalid"
PROXY = "proxy.invalid"


@pytest.fixture
def brake(monkeypatch):
    # Either the standalone or the package import may have installed the hook first.
    hook = sys.modules[http.client.HTTPConnection.putrequest.__module__]
    monkeypatch.setattr(socket, "create_connection", Mock(side_effect=AssertionError("unexpected network access")))
    monkeypatch.setattr(hook, "_image_cache", None)
    monkeypatch.setattr(hook, "_announced", set())
    monkeypatch.setitem(hook.LIMITS, SITE, (7, 1))
    monkeypatch.setitem(hook.BANNED, SITE, (re.compile(r"^/public/"), "Public catalogue only"))
    monkeypatch.setattr(hook.time, "time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(hook.time, "sleep", Mock())
    return hook


def _connection(route, path, status=200, host=SITE):
    scheme = "https" if route == "tunnel" else "http"
    request = Request(f"{scheme}://{host}:8080{path}")
    if route != "direct":
        request.set_proxy(PROXY + ":3128", "http")
    cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    conn = cls(request.host)
    if route == "tunnel":
        conn.set_tunnel(host, 8080)
    conn.sock = Mock()
    conn.sock.makefile.return_value = io.BytesIO(f"HTTP/1.1 {status} Test\r\nContent-Length: 0\r\n\r\n".encode())
    return conn, request.selector


@pytest.mark.parametrize("route,host", [
    ("direct", SITE), ("tunnel", SITE), ("proxy", SITE),
    ("direct", ENCODED_SITE), ("proxy", ENCODED_SITE),
])
def test_stop_prevents_sending_to_archive(brake, route, host):
    with pytest.raises(brake.Stopped):
        brake.stop_site(SITE, "test stop")
    conn, target = _connection(route, "/public/index?next=http://other.invalid/", host="books." + host)
    with pytest.raises(brake.Stopped) as exc:
        conn.request("GET", target)
    assert exc.value.code == 3
    conn.sock.sendall.assert_not_called()


@pytest.mark.parametrize("host", ["bad%2Fname.invalid", "bad%40name.invalid", "bad%252Ename.invalid", "bad%ZZ.invalid"])
def test_ambiguous_proxy_host_is_refused_before_sending(brake, host):
    conn, target = _connection("proxy", "/public/index", host=host)
    with pytest.raises(brake.Stopped) as exc:
        conn.request("GET", target)
    assert exc.value.code == 3
    conn.sock.sendall.assert_not_called()
    assert not brake._load(brake._state_path(PROXY))


@pytest.mark.parametrize("route", ["direct", "tunnel", "proxy"])
def test_script_restriction_precedes_cache_and_does_not_stop_site(brake, route, monkeypatch):
    cache = Mock()
    monkeypatch.setattr(brake, "_image_cache", cache)
    conn, target = _connection(route, "/private/scan.jpg")
    with pytest.raises(brake.Stopped):
        conn.request("GET", target)
    cache.find_url.assert_not_called()
    conn.sock.sendall.assert_not_called()
    assert brake.stopped_until(SITE) is None


def test_proxy_cache_hit_uses_full_url_and_counts_for_archive(brake, monkeypatch):
    cache = Mock()
    cache.find_url.return_value = "scan.jpg"
    monkeypatch.setattr(brake, "_image_cache", cache)
    response = object()
    monkeypatch.setattr(brake, "_response_from_disk", lambda path: (response, 42))
    conn, target = _connection("proxy", "/public/scan.jpg?page=1")
    conn.request("GET", target)
    assert conn.getresponse() is response
    cache.find_url.assert_called_once_with(target)
    conn.sock.sendall.assert_not_called()
    assert brake._load(brake._state_path(SITE))["z_mezipameti"] == 1
    assert not brake._load(brake._state_path(PROXY))


@pytest.mark.parametrize("host,headers", [
    (SITE, {}), (ENCODED_SITE, {}), (ENCODED_SITE, {"Host": SITE + ":8080"}),
])
def test_proxy_cache_save_keeps_original_url_and_counts_for_archive(brake, monkeypatch, host, headers):
    cache = Mock()
    cache.find_url.return_value = None
    cache.save_url.return_value = True
    monkeypatch.setattr(brake, "_image_cache", cache)
    conn, target = _connection("proxy", "/public/scan.jpg?page=1", host=host)
    conn.sock.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nscan")
    conn.request("GET", target, headers=headers)
    with conn.getresponse() as response:
        assert response.read() == b"scan"
    sent = conn.sock.sendall.call_args.args[0].split(b"\r\n")
    assert sent[0] == f"GET {target} HTTP/1.1".encode()
    expected = headers.get("Host", host + ":8080")
    assert [line for line in sent if line.lower().startswith(b"host:")] == [f"Host: {expected}".encode()]
    cache.find_url.assert_called_once_with(target)
    cache.save_url.assert_called_once_with(target, b"scan", 4)
    assert brake._load(brake._state_path(SITE))["stazeno"] == 1
    assert not brake._load(brake._state_path(PROXY))


@pytest.mark.parametrize("path,gap", [("/public/index", 7), ("/public/scan.jpg", 1)])
def test_proxy_shares_the_direct_request_and_image_slots(brake, path, gap):
    for route in ("direct", "proxy"):
        conn, target = _connection(route, path)
        conn.request("GET", target)
        with conn.getresponse() as response:
            assert response.status == 200
        assert f"GET {target} HTTP/1.1".encode() in conn.sock.sendall.call_args.args[0]
    brake.time.sleep.assert_called_once_with(gap)
    assert not brake._load(brake._state_path(PROXY))


def test_proxy_rechecks_script_consent_after_waiting(brake, monkeypatch):
    source = SimpleNamespace(consent_per_tool=True)
    monkeypatch.setattr(brake._sources, "source_for", lambda host: source if host == SITE else None)
    allowed = Mock(side_effect=[True, False])
    monkeypatch.setattr(brake, "_script_allowed", allowed)
    brake.wait_turn(SITE)
    conn, target = _connection("proxy", "/private/book")
    with pytest.raises(brake.Stopped):
        conn.request("GET", target)
    brake.time.sleep.assert_called_once_with(7)
    conn.sock.sendall.assert_not_called()


@pytest.mark.parametrize("route", ["direct", "proxy"])
@pytest.mark.parametrize("status", [403, 429])
def test_refusal_on_a_catalogue_page_stops_only_the_destination(brake, route, status):
    # A page on an img subdomain still uses the normal page rules.
    conn, target = _connection(route, "/public/index", status=status, host="img." + SITE)
    conn.request("GET", target)
    with pytest.raises(brake.Stopped):
        conn.getresponse()
    conn.close()
    assert brake.stopped_until(SITE)
    assert brake.stopped_until(PROXY) is None


def test_reused_proxy_connection_checks_each_destination(brake):
    conn, target = _connection("proxy", "/public/index")
    conn.request("GET", target)
    conn.getresponse().read()
    with pytest.raises(brake.Stopped):
        brake.stop_site("other.invalid", "test stop")
    with pytest.raises(brake.Stopped):
        conn.request("GET", "http://other.invalid/public/index")
    conn.sock.sendall.assert_called_once()


@pytest.mark.parametrize("stage", ["connect", "response"])
def test_connection_failure_counts_towards_the_destination_stop(brake, stage):
    for _ in range(brake.CONNECTION_FAILURES - 1):
        brake._connection_failed(SITE, TimeoutError())
    conn, target = _connection("proxy", "/public/index")
    if stage == "connect":
        conn.sock = None
        conn._create_connection = Mock(side_effect=TimeoutError())
        with pytest.raises(brake.Stopped):
            conn.request("GET", target)
    else:
        conn.request("GET", target)
        conn.sock.makefile.return_value = Mock()
        conn.sock.makefile.return_value.readline.side_effect = TimeoutError()
        with pytest.raises(brake.Stopped):
            conn.getresponse()
    assert brake.stopped_until(SITE)
    assert brake.stopped_until(PROXY) is None
