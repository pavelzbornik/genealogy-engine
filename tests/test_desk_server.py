"""Only the explicit loopback researcher session may read or change private material."""
import http.client
import json
import secrets
import threading
from contextlib import contextmanager

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core.desk_server import server


@contextmanager
def client(tmp_path, app):
    password = secrets.token_urlsafe()
    (tmp_path / "index.html").write_text("Sign in", encoding="utf-8")
    with server(app, password, port=0, assets=tmp_path) as httpd:
        host, port = httpd.server_address
        assert host == "127.0.0.1"
        t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": .01})
        t.start()

        def request(path="/api", payload=None, session=None, **headers):
            if session:
                headers["Authorization"] = "Bearer " + session
            if payload is not None:
                headers.setdefault("Origin", "http://%s:%s" % (host, port))
                headers.setdefault("Content-Type", "application/json")
            c = http.client.HTTPConnection(host, port, timeout=3)
            c.request("POST" if payload is not None else "GET", path,
                      payload if isinstance(payload, bytes) else json.dumps(payload) if payload is not None else None,
                      headers)
            r = c.getresponse()
            assert "no-store" in r.getheader("Cache-Control")
            assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
            data = r.read()
            c.close()
            return r.status, data
        try:
            yield request, password
        finally:
            httpd.shutdown()
            t.join()


def test_session_and_request_boundary(tmp_path, capsys):
    calls = []
    with client(tmp_path, lambda body: calls.append(body) or {"data": "private"}) as (request, password):
        assert request("/") == (200, b"Sign in")
        assert request("/api")[0] == 404
        assert request("/../index.html")[0] == 404
        assert request("/", Host="not-local")[0] == 403
        assert request(payload={})[0] == 401
        assert request("/session", {"key": "wrong"})[0] == 401
        token = json.loads(request("/session", {"key": password})[1])["token"]
        for headers in [{"Origin": "null"}, {"Origin": "https://example.invalid"}, {"Host": "localhost"}]:
            assert request("/api", {}, token, **headers)[0] == 403
        assert request("/api", {}, token, **{"Content-Type": "text/plain"})[0] == 415
        assert request("/api", b"{", token)[0] == 400
        assert request("/api", [], token)[0] == 400
        assert request("/api", b"x" * 70000, token)[0] == 413
        assert request("/other", {}, token)[0] == 404
        assert calls == []
        assert json.loads(request("/api", {"op": "view"}, token)[1]) == {"data": "private"}
        assert calls == [{"op": "view"}]
        assert request("/logout", {}, token)[0] == 200
        assert request("/api", {}, token)[0] == 401
    assert not capsys.readouterr().err


def test_private_error_and_session_isolation(tmp_path):
    def fail(body):
        if body:
            raise ValueError("private detail")
        raise RuntimeError("private detail")

    with client(tmp_path, fail) as (request, key):
        token = json.loads(request("/session", {"key": key})[1])["token"]
        assert request("/api", {"x": 1}, token)[0] == 400
        code, result = request("/api", {}, token)
        assert code == 500 and b"private" not in result
    with client(tmp_path, fail) as (request, key):
        assert request("/api", {}, token)[0] == 401
    with pytest.raises(ValueError):
        server(fail, "")


def test_expired_session(tmp_path, monkeypatch):
    from engine.core import desk_server
    from types import SimpleNamespace
    with client(tmp_path, lambda _: {}) as (request, key):
        token = json.loads(request("/session", {"key": key})[1])["token"]
        monkeypatch.setattr(desk_server, "time", SimpleNamespace(monotonic=lambda: float("inf")))
        assert request("/api", {}, token)[0] == 401


def test_other_session_survives_logout_and_empty_results(tmp_path):
    with client(tmp_path, lambda _: []) as (request, key):
        first, second = [json.loads(request("/session", {"key": key})[1])["token"] for _ in range(2)]
        request("/logout", {}, first)
        assert request("/api", {}, second) == (200, b"[]")
        assert request("/desk.js")[0] == 404


def test_record_requires_session(tmp_path):
    with client(tmp_path, lambda body: {"image": "fictional"}) as (request, password):
        payload = {"op": "record", "value": "a"}
        assert request("/api", payload)[0] == 401
        token = json.loads(request("/session", {"key": password})[1])["token"]
        assert request("/api", payload, token)[0] == 200
        assert request("/sources/reg.jpg")[0] == 404
