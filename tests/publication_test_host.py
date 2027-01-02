"""A local test host for the genealogy-upload v1 contract. Standard library only; serves 127.0.0.1 in a thread.

It plays the host's side: discovery, an authorization-code sign-in with PKCE that approves at once, drafts, the
owner's confirmation, single-use upload slots and the upload itself. Knobs let a test drop the response to an
upload after the bytes arrived, and every request is recorded so a test can see what reached the host and when.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List


class LocalHost:
    def __init__(self) -> None:
        self.drafts: Dict[str, Dict[str, Any]] = {}
        self.codes: Dict[str, Dict[str, str]] = {}
        self.tokens: set = set()
        self.slots: Dict[str, Dict[str, Any]] = {}
        self.requests: List[Dict[str, Any]] = []
        self.received: Dict[str, bytes] = {}
        self.drop_put_responses = 0          # drop this many upload responses after storing the bytes
        self.lose_puts = 0                   # drop this many uploads before storing anything
        self.redirect_drafts_to = None       # answer draft status with a redirect to this URL
        self.status_override = None          # report this status text instead of the real one
        self.drop_slot_responses = 0         # issue this many slots but lose the responses
        self.put_body = None                 # answer a successful upload with these bytes (not JSON)
        self.truncate_put_body = False       # promise a longer body than is sent, then close
        host = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                return

            def _json(self, code: int, data: Any) -> None:
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _record(self, body: bytes = b"") -> None:
                host.requests.append({"method": self.command, "path": self.path, "body": body,
                                      "headers": {k.lower(): v for k, v in self.headers.items()}})

            def _authorised(self) -> bool:
                auth = self.headers.get("Authorization", "")
                if not auth.startswith("Bearer ") or auth[7:] not in host.tokens:
                    self._json(401, {"error": "sign_in_required"})
                    return False
                return True

            def _draft(self, parts: List[str]) -> Dict[str, Any]:
                return host.drafts.get(parts[2]) if len(parts) > 2 else None

            def do_GET(self) -> None:  # noqa: N802
                self._record()
                url = urllib.parse.urlsplit(self.path)
                parts = url.path.strip("/").split("/")
                if url.path == "/.well-known/genealogy-upload.json":
                    return self._json(200, host.discovery())
                if url.path == "/authorize":
                    q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                    if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
                        return self._json(400, {"error": "pkce_required"})
                    if q.get("scope") != "upload":
                        return self._json(400, {"error": "invalid_scope"})
                    code = secrets.token_urlsafe(12)
                    host.codes[code] = {"challenge": q["code_challenge"], "redirect_uri": q["redirect_uri"]}
                    self.send_response(302)
                    self.send_header("Location", q["redirect_uri"] + "?" + urllib.parse.urlencode(
                        {"code": code, "state": q.get("state", "")}))
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                if parts[:2] == ["api", "drafts"] and len(parts) == 3:
                    if not self._authorised():
                        return
                    draft = self._draft(parts)
                    if draft is None:
                        return self._json(404, {"error": "unknown_draft"})
                    if host.redirect_drafts_to:
                        self.send_response(302)
                        self.send_header("Location", host.redirect_drafts_to)
                        self.send_header("Content-Length", "0")
                        return self.end_headers()
                    return self._json(200, {"status": host.status_override or draft["status"],
                                            "review_url": host.url(f"/review/{parts[2]}")})
                self._json(404, {"error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802
                body = self._body()
                self._record(body)
                url = urllib.parse.urlsplit(self.path)
                parts = url.path.strip("/").split("/")
                if url.path == "/token":
                    form = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode()).items()}
                    code = host.codes.pop(form.get("code", ""), None)
                    verifier = form.get("code_verifier", "")
                    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
                    if not code or code["challenge"] != challenge.decode() or \
                            code["redirect_uri"] != form.get("redirect_uri"):
                        return self._json(400, {"error": "invalid_grant"})
                    token = secrets.token_urlsafe(16)
                    host.tokens.add(token)
                    return self._json(200, {"access_token": token, "token_type": "Bearer", "expires_in": 3600})
                if parts[:2] == ["api", "drafts"] and len(parts) == 4:
                    if not self._authorised():
                        return
                    draft = self._draft(parts)
                    if draft is None:
                        return self._json(404, {"error": "unknown_draft"})
                    if parts[3] == "confirm":
                        if draft["status"] != "awaiting_confirmation":
                            return self._json(409, {"error": "not_awaiting_confirmation", "status": draft["status"]})
                        data = json.loads(body or b"{}")
                        draft.update(status="awaiting_upload", sha256=data.get("sha256"), bytes=data.get("bytes"),
                                     summary=data.get("summary"))
                        return self._json(200, {"status": draft["status"]})
                    if parts[3] == "slot":
                        if draft["status"] != "awaiting_upload":
                            return self._json(409, {"error": "not_awaiting_upload", "status": draft["status"]})
                        slot = secrets.token_urlsafe(12)
                        host.slots[slot] = {"draft": parts[2], "used": False}
                        if host.drop_slot_responses:
                            host.drop_slot_responses -= 1
                            self.close_connection = True
                            return                            # slot issued, response lost
                        return self._json(200, {"url": host.url(f"/upload/{slot}"), "expires_in": 600})
                self._json(404, {"error": "not_found"})

            def do_PUT(self) -> None:  # noqa: N802
                body = self._body()
                self._record(body)
                parts = urllib.parse.urlsplit(self.path).path.strip("/").split("/")
                slot = host.slots.get(parts[1]) if parts[0] == "upload" and len(parts) == 2 else None
                if slot is None or slot["used"]:
                    return self._json(410, {"error": "slot_used_or_unknown"})
                slot["used"] = True
                draft = host.drafts[slot["draft"]]
                if host.lose_puts:
                    host.lose_puts -= 1
                    self.close_connection = True
                    return                                    # nothing stored, response lost
                if self.headers.get("Content-Type") != "application/zip" or \
                        self.headers.get("Content-SHA256") != hashlib.sha256(body).hexdigest() or \
                        draft.get("sha256") != hashlib.sha256(body).hexdigest():
                    return self._json(400, {"error": "digest_mismatch"})
                host.received[slot["draft"]] = body
                draft["status"] = "processing"
                if host.drop_put_responses:
                    host.drop_put_responses -= 1
                    self.close_connection = True
                    return                                    # bytes stored, response lost
                if host.truncate_put_body:
                    self.send_response(200)
                    self.send_header("Content-Length", "100")
                    self.end_headers()
                    self.wfile.write(b"<ok")
                    self.close_connection = True
                    return
                if host.put_body is not None:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.send_header("Content-Length", str(len(host.put_body)))
                    self.end_headers()
                    return self.wfile.write(host.put_body)
                self._json(200, {"status": draft["status"]})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def url(self, path: str = "") -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"

    def discovery(self) -> Dict[str, Any]:
        return {"format": "genealogy-upload", "version": 1, "client_id": "genealogy-engine", "scope": "upload",
                "authorize_url": self.url("/authorize"), "token_url": self.url("/token"),
                "draft_url": self.url("/api/drafts/{draft_id}"),
                "confirm_url": self.url("/api/drafts/{draft_id}/confirm"),
                "slot_url": self.url("/api/drafts/{draft_id}/slot"), "max_bytes": 50_000_000}

    def create_draft(self) -> str:
        """What the host's own create_draft tool does: an empty draft, no family data."""
        draft_id = "d_" + secrets.token_hex(6)
        self.drafts[draft_id] = {"status": "awaiting_confirmation"}
        return draft_id

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
