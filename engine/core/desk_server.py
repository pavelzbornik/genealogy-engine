"""Serve the researcher app only on loopback. Nothing here is part of the family site."""
from __future__ import annotations

import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_ASSETS = {
    "/": ("index.html", "text/html"),
    "/profile.js": ("profile.js", "text/javascript"),
    "/evidence.js": ("evidence.js", "text/javascript"),
    "/tree.js": ("tree.js", "text/javascript"),
    "/desk.js": ("desk.js", "text/javascript"),
    "/labels.js": ("labels.js", "text/javascript"),
    "/desk.css": ("desk.css", "text/css"),
}


def server(app, key, port=0, assets=Path(__file__).resolve().parents[1] / "desk"):
    if not key or len(key) < 20:
        raise ValueError("The workspace key needs at least 20 characters")
    sessions = {}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # Neither paths, queries, error details nor submitted material belong in a log.
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def reply(self, code, body=None, mime="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps({} if body is None else body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            host = "127.0.0.1:%d" % self.server.server_port
            return self.headers.get_all("Host") == [host] and (
                self.command == "GET" or self.headers.get_all("Origin") == ["http://" + host])

        def do_GET(self):
            if not self.local():
                return self.reply(403)
            if self.path not in _ASSETS:
                return self.reply(404)
            name, mime = _ASSETS[self.path]
            try:
                data = (assets / name).read_bytes()
            except OSError:
                return self.reply(404)
            return self.reply(200, data, mime)

        def do_POST(self):
            if not self.local():
                return self.reply(403)
            if self.path not in ("/session", "/api", "/logout"):
                return self.reply(404)
            if self.headers.get_content_type() != "application/json":
                return self.reply(415)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    return self.reply(413)
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    return self.reply(400)
            except (OSError, ValueError, RecursionError):
                return self.reply(400)
            with lock:
                now = time.monotonic()
                for expired in [k for k, expiry in sessions.items() if expiry <= now]:
                    del sessions[expired]
                if self.path == "/session":
                    supplied = str(body.get("key", "")).encode("utf-8", "replace")
                    if not secrets.compare_digest(supplied, key.encode("utf-8")):
                        return self.reply(401)
                    token = secrets.token_urlsafe(32)
                    sessions["Bearer " + token] = now + 8 * 3600
                    return self.reply(200, {"token": token})
                auth = self.headers.get("Authorization")
                if auth not in sessions:
                    return self.reply(401)
                if self.path == "/logout":
                    del sessions[auth]
                    return self.reply(200)
            try:
                data = app(body)
            except ValueError:
                return self.reply(400)
            except Exception:
                return self.reply(500)
            return self.reply(200, data)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
