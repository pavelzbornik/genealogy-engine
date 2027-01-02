"""The connector's side of the genealogy-upload contract, version 1.

A host that accepts family-book inputs from the local connector publishes `/.well-known/genealogy-upload.json`:

    {"format": "genealogy-upload", "version": 1, "client_id": "...", "scope": "...",
     "authorize_url": "...", "token_url": "...",
     "draft_url": ".../drafts/{draft_id}", "confirm_url": ".../drafts/{draft_id}/confirm",
     "slot_url": ".../drafts/{draft_id}/slot", "max_bytes": 50000000}

The person signs in through their browser (authorization code with PKCE and a loopback redirect); the token is kept
in a file only they can read, never in model context. Sending a selection is: confirm (digest and size; the draft
moves to `awaiting_upload`), ask for a single-use slot, PUT the ZIP with `Content-Type: application/zip` and
`Content-SHA256`. A slot is never used twice. After a lost response the client reads the draft's status and asks for
a fresh slot only while the draft is still `awaiting_upload`. Results carry statuses and reason codes only: no URL,
token or path. Standard library only; nothing here runs unless the connector is asked to send.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional

FORMAT = "genealogy-upload"
VERSION = 1
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
LOST = (urllib.error.URLError, http.client.HTTPException, ConnectionError, socket.timeout, TimeoutError)
STATUSES = ("awaiting_confirmation", "awaiting_upload", "processing", "ready", "expired", "cancelled", "failed")


class UploadError(Exception):
    """A failure the connector reports by code; the message never holds a URL, token or path."""

    def __init__(self, code: str, status: Optional[str] = None):
        super().__init__(code)
        self.code, self.status = code, status


def known_status(value: Any) -> str:
    """A draft status from the contract's vocabulary; anything else a host sends becomes "unknown"."""
    return value if isinstance(value, str) and value in STATUSES else "unknown"


class QuietServer(ThreadingHTTPServer):
    """A local server that never prints a traceback: its stderr is the connector's, which an agent may read."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        return


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Connector requests never follow a redirect, so a URL check cannot be bypassed and no token changes origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        fp.close()
        raise UploadError("redirect_refused")


_OPENER = urllib.request.build_opener(_NoRedirect)


def check_url(url: str) -> str:
    """HTTPS, or plain HTTP to this computer (a local test host). Anything else is refused."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and parts.hostname in LOOPBACK:
        return url
    raise UploadError("insecure_url")


def _open(request: urllib.request.Request, timeout: float = 30, json_body: bool = True) -> Dict[str, Any]:
    """Send a request without following redirects. Contract calls answer JSON; an upload's body is not read
    as JSON (object storage answers XML or nothing), so any 2xx is success."""
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            if not json_body:
                return {}                             # the 2xx status is the answer; the body is never read
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = {}
        try:
            detail = json.loads(exc.read() or b"{}")
        except ValueError:
            pass
        if exc.code == 401:
            raise UploadError("sign_in_required") from None
        raise UploadError(f"http_{int(exc.code)}", known_status(detail.get("status"))) from None
    return json.loads(body or b"{}")


def discover(host: str) -> Dict[str, Any]:
    found = _open(urllib.request.Request(check_url(host.rstrip("/") + "/.well-known/genealogy-upload.json")))
    if found.get("format") != FORMAT or found.get("version") != VERSION:
        raise UploadError("contract_unsupported")
    for key in ("authorize_url", "token_url", "draft_url", "confirm_url", "slot_url"):
        if not isinstance(found.get(key), str):
            raise UploadError("contract_unsupported")
        check_url(found[key].replace("{draft_id}", "x"))
    return found


def _store_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or (os.environ.get("APPDATA") if os.name == "nt" else None)
    return Path(base or Path.home() / ".config") / "genealogy-engine" / "hosts"


class HostClient:
    """One signed-in host. Tokens live in `store_dir` (default: the user's config folder), mode 0600."""

    def __init__(self, host: str, store_dir: Optional[Path] = None):
        self.host = check_url(host.rstrip("/"))
        self.store = Path(store_dir) if store_dir else _store_dir()
        self.contract = discover(self.host)
        self._token_file = self.store / (hashlib.sha256(self.host.encode()).hexdigest()[:16] + ".json")

    # --- sign-in ---------------------------------------------------------------------------------------------

    def _token(self) -> Optional[str]:
        try:
            saved = json.loads(self._token_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if saved.get("host") != self.host or saved.get("expires_at", 0) < time.time():
            return None
        return saved.get("access_token")

    def signed_in(self) -> bool:
        return bool(self._token())

    def forget(self) -> None:
        """Drop the stored session, so the next call signs in again (the host rejected it)."""
        try:
            self._token_file.unlink()
        except OSError:
            pass

    def sign_in(self, open_url: Callable[[str], Any] = webbrowser.open, timeout: float = 300,
                cancelled: Any = None) -> None:
        """Authorization code with PKCE (S256) and a loopback redirect to 127.0.0.1 on a random port.
        `cancelled` (anything with is_set()) ends the wait early with sign_in_cancelled."""
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        got: Dict[str, str] = {}
        done = threading.Event()

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                query = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
                ok = urllib.parse.urlsplit(self.path).path == "/callback" and query.get("state") == state
                if ok and query.get("code"):
                    got["code"] = query["code"]
                    done.set()
                body = (b"Signed in. You can close this tab." if ok else b"This sign-in link is not valid.")
                self.send_response(200 if ok else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = QuietServer(("127.0.0.1", 0), Callback)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        redirect = f"http://127.0.0.1:{server.server_address[1]}/callback"
        try:
            open_url(self.contract["authorize_url"] + ("&" if "?" in self.contract["authorize_url"] else "?")
                     + urllib.parse.urlencode(dict({"response_type": "code", "client_id": self.contract.get("client_id", ""),
                                                    "redirect_uri": redirect, "state": state, "code_challenge": challenge,
                                                    "code_challenge_method": "S256"},
                                                   **({"scope": self.contract["scope"]}
                                                      if isinstance(self.contract.get("scope"), str) else {}))))
            deadline = time.monotonic() + timeout
            while not done.wait(0.2):
                if cancelled is not None and cancelled.is_set():
                    raise UploadError("sign_in_cancelled")
                if time.monotonic() >= deadline:
                    raise UploadError("sign_in_timed_out")
        finally:
            server.shutdown()
            server.server_close()
        token = _open(urllib.request.Request(self.contract["token_url"], method="POST", data=urllib.parse.urlencode({
            "grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect,
            "client_id": self.contract.get("client_id", ""), "code_verifier": verifier}).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"}))
        if not token.get("access_token"):
            raise UploadError("sign_in_failed")
        self.store.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self._token_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"host": self.host, "access_token": token["access_token"],
                       "expires_at": time.time() + float(token.get("expires_in") or 3600)}, fh)

    # --- drafts ----------------------------------------------------------------------------------------------

    def _call(self, key: str, draft_id: str, method: str = "GET", body: Optional[Dict[str, Any]] = None):
        token = self._token()
        if not token:
            raise UploadError("sign_in_required")
        url = self.contract[key].replace("{draft_id}", urllib.parse.quote(draft_id, safe=""))
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            return _open(urllib.request.Request(url, data=data, method=method, headers=headers))
        except UploadError as exc:
            if exc.code == "sign_in_required":
                self.forget()
            raise

    def status(self, draft_id: str) -> str:
        return known_status(self._call("draft_url", draft_id).get("status"))

    def confirm(self, draft_id: str, sha256: str, size: int, summary: Optional[Dict[str, int]] = None) -> str:
        body: Dict[str, Any] = {"sha256": sha256, "bytes": size}
        if summary:
            body["summary"] = {k: int(v) for k, v in summary.items() if k in ("chapters", "media")}
        return known_status(self._call("confirm_url", draft_id, "POST", body).get("status"))

    def slot(self, draft_id: str) -> str:
        return check_url(str(self._call("slot_url", draft_id, "POST", {}).get("url") or ""))

    def put(self, slot_url: str, data: bytes, sha256: str) -> None:
        _open(urllib.request.Request(check_url(slot_url), data=data, method="PUT", headers={
            "Content-Type": "application/zip", "Content-SHA256": sha256}), timeout=300, json_body=False)


def send_selection(client: HostClient, draft_id: str, data: bytes, sha256: str, attempts: int = 3,
                   summary: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Confirm, then upload through single-use slots. Returns {"result": "sent"|"failed", "status", "reason"?}.
    `summary` holds counts only ({"chapters", "media"}); the host may show it beside the digest."""
    limit = client.contract.get("max_bytes")
    if isinstance(limit, int) and len(data) > limit:
        return {"result": "failed", "reason": "too_large", "status": _safe_status(client, draft_id)}
    try:
        client.confirm(draft_id, sha256, len(data), summary)
    except UploadError as exc:
        status = exc.status or _safe_status(client, draft_id)
        if exc.code != "http_409" or status != "awaiting_upload":
            return {"result": "failed", "reason": exc.code if exc.code == "sign_in_required" else "not_confirmed",
                    "status": status}
    except LOST:
        if _safe_status(client, draft_id) != "awaiting_upload":
            return {"result": "failed", "reason": "not_confirmed", "status": _safe_status(client, draft_id)}
    for _ in range(attempts):
        try:
            slot = client.slot(draft_id)
        except UploadError as exc:
            return {"result": "failed", "reason": exc.code if exc.code == "sign_in_required" else "no_slot",
                    "status": exc.status or _safe_status(client, draft_id)}
        except LOST:
            status = _safe_status(client, draft_id)       # a slot may have been issued; it is never used
            if status == "awaiting_upload":
                continue
            return {"result": "failed", "reason": "no_slot", "status": status}
        try:
            client.put(slot, data, sha256)
            return {"result": "sent", "status": _safe_status(client, draft_id)}
        except UploadError as exc:
            return {"result": "failed", "reason": "upload_refused" if exc.code != "sign_in_required" else exc.code,
                    "status": _safe_status(client, draft_id)}
        except LOST:
            status = _safe_status(client, draft_id)       # the bytes may have arrived; ask before trying again
            if status in ("processing", "ready"):
                return {"result": "sent", "status": status}
            if status != "awaiting_upload":
                return {"result": "failed", "reason": "upload_lost", "status": status}
    return {"result": "failed", "reason": "upload_retries_exhausted", "status": _safe_status(client, draft_id)}


def _safe_status(client: HostClient, draft_id: str) -> str:
    try:
        return client.status(draft_id)
    except (UploadError, *LOST):
        return "unknown"
