"""Agent sign-in to a browser-only source without the agent seeing the credentials.

Optional, per source and per workspace. A source in `sources.py` allows it with a
`SigninPolicy`; a workspace turns it on by setting that source's
`GENEALOGY_<SOURCE>_USERNAME` and `GENEALOGY_<SOURCE>_PASSWORD` in its `.env`, as `op://`
references (resolved with `op read`) or plain values. Without them, the user signs in.

Every thread and workspace on the machine shares one record per source
(`signin_<source>.json` in the brake's state folder), so parallel agents do not each
sign in. `begin` refuses while another agent is signing in, after a recent success
(unless forced), after a recent failure, and past a cap on attempts per hour.

`engine signin start <source>` binds a one-shot server to 127.0.0.1 and prints a port,
a one-time token and a JavaScript expression. The agent evaluates that expression in
the sign-in tab. It opens the token URL as a popup (a top-level navigation, which
Chrome's Local Network Access rules allow from a public page, unlike `fetch`). The
popup page posts the credentials to its opener, addressed only to the policy's origin,
and closes. The opener fills the form and returns only whether it did. The server
answers the token once and exits, or exits when the timeout runs out. Credentials never
appear in argv, stdout or the expression the agent sends.
"""
from __future__ import annotations

import http.server
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union

from . import brake, credentials, json_lock, sources

DEFAULT_TIMEOUT = 120.0
REPORT_GRACE = 300.0   # a sign-in not reported this long after its timeout counts as stale
OUTCOMES = ("ok", "failed", "abandoned")

_PAGE = """<!doctype html><meta charset="utf-8"><title>sign-in hand-off</title><script>
const creds = %s;
if (window.opener) { window.opener.postMessage({signinHandoff: creds}, %s); }
document.write(window.opener ? "sent" : "no opener");
setTimeout(() => window.close(), 200);
</script>"""

_TAB_JS = """new Promise(resolve => {
  const origin = %(origin)s, url = %(url)s, userSel = %(user)s, passSel = %(pass)s;
  const fill = (el, v) => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    el.focus(); set.call(el, v);
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
    el.blur();
  };
  const t = setTimeout(() => { removeEventListener("message", h); resolve({ok: false, err: "timeout"}); }, 10000);
  function h(e) {
    if (e.origin !== origin || !e.data || !e.data.signinHandoff) return;
    clearTimeout(t); removeEventListener("message", h);
    const u = document.querySelector(userSel), p = document.querySelector(passSel);
    if (!u || !p) { resolve({ok: false, err: "sign-in fields not found"}); return; }
    fill(u, e.data.signinHandoff.u); fill(p, e.data.signinHandoff.p);
    resolve({ok: true, filled: u.value.length > 0 && p.value.length > 0});
  }
  addEventListener("message", h);
  if (!open(url, "signinhandoff", "popup,width=200,height=100")) { clearTimeout(t); resolve({ok: false, err: "popup blocked"}); }
})"""


class SigninBusy(RuntimeError):
    """Raised by `begin` when the shared record says not to sign in now."""


def policy(source: str) -> sources.SigninPolicy:
    src = sources.source_for(source)
    if src is None or src.signin is None:
        raise ValueError(f"{source} has no sign-in policy in sources.py; the user signs in by hand")
    return src.signin


def _name(source: str) -> str:
    src = sources.source_for(source)
    return src.name if src else source


def _script_json(value: object) -> str:
    """JSON that cannot close the surrounding <script> element."""
    return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_page(origin: str, username: str, password: str) -> str:
    return _PAGE % (_script_json({"u": username, "p": password}), json.dumps(origin))


# Shared record


def _state_path(source: str) -> Optional[str]:
    """The record lives only in the brake's canonical folder. The brake's temp-folder fallback
    would give a sandboxed agent a record of its own, so agent sign-in refuses instead."""
    folder = brake.STATE_DIR
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        return None
    if not os.access(folder, os.W_OK):
        return None
    return os.path.join(folder, f"signin_{_name(source)}.json")


def _read(source: str) -> Dict[str, Any]:
    path = _state_path(source)
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}
    return {}


def _update(source: str, change) -> Dict[str, Any]:
    path = _state_path(source)
    if path is None:
        raise SigninBusy("no shared state folder is writable, so sign-ins cannot be coordinated; ask the user to sign in")
    return json_lock.update_json(path, change)


def _verdict(pol: sources.SigninPolicy, d: Dict[str, Any], now: float, force: bool) -> Optional[str]:
    """Why a new sign-in must wait, or None."""
    state, at, owner = d.get("state", "none"), float(d.get("at", 0)), d.get("owner", "?")
    if state == "in_progress" and now - at < float(d.get("timeout", DEFAULT_TIMEOUT)) + REPORT_GRACE:
        return f"{owner} is signing in (started {int(now - at)} s ago); wait, then check your tab"
    if state == "failed" and now - at < pol.failure_cooldown:
        return (f"the last sign-in failed {int(now - at)} s ago ({owner}); wait {int(pol.failure_cooldown - (now - at))} s "
                "and check the account before trying again")
    recent = [t for t in d.get("attempts", []) if now - t < 3600]
    if len(recent) >= pol.attempts_per_hour:
        return f"{len(recent)} sign-in attempts in the last hour; the cap is {pol.attempts_per_hour} per hour"
    if state == "signed_in" and now - at < pol.signed_in_fresh and not force:
        return (f"{owner} signed in {int(now - at)} s ago; open a tab on the site and check it first, "
                "and pass --force only if that tab is signed out")
    return None


def status(source: str, now: Optional[float] = None) -> Dict[str, Any]:
    pol = policy(source)
    now = time.time() if now is None else now
    d = _read(source)
    state = d.get("state", "none")
    if state == "signed_in" and now - float(d.get("at", 0)) >= pol.signed_in_fresh:
        state = "expired"   # too old to say anything about a tab; the record itself keeps signed_in
    reason = _verdict(pol, d, now, force=False)
    at = d.get("at")
    return {
        "source": _name(source),
        "state": state,
        "owner": d.get("owner"),
        "age_s": int(now - float(at)) if at else None,
        "attempts_last_hour": len([t for t in d.get("attempts", []) if now - t < 3600]),
        "may_start": reason is None,
        "reason": reason,
        "login_url": pol.login_url,
    }


def begin(source: str, owner: str, timeout: float = DEFAULT_TIMEOUT, force: bool = False,
          now: Optional[float] = None) -> str:
    """Record a new attempt and return its id, which `finish` needs."""
    pol = policy(source)
    now = time.time() if now is None else now
    attempt = secrets.token_hex(8)
    refusal: list = []

    def change(d: Dict[str, Any]) -> None:
        reason = _verdict(pol, d, now, force)
        if reason:
            refusal.append(reason)
            return
        d.update(state="in_progress", at=now, owner=owner, timeout=timeout, attempt=attempt,
                 attempts=[t for t in d.get("attempts", []) if now - t < 3600] + [now])

    _update(source, change)
    if refusal:
        raise SigninBusy(refusal[0])
    return attempt


def finish(source: str, attempt: str, outcome: str, now: Optional[float] = None) -> None:
    """Record the outcome of the attempt `begin` returned. A report for any other attempt is refused,
    so a late report cannot overwrite a newer attempt."""
    policy(source)
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    now = time.time() if now is None else now
    state = {"ok": "signed_in", "failed": "failed", "abandoned": "abandoned"}[outcome]
    refusal: list = []

    def change(d: Dict[str, Any]) -> None:
        if d.get("attempt") != attempt or d.get("state") != "in_progress":
            refusal.append("stale report: that attempt is not the current one; run signin status")
            return
        d.update(state=state, at=now)

    _update(source, change)
    if refusal:
        raise SigninBusy(refusal[0])


# Hand-off


class Handoff:
    """One-shot loopback server. Raises CredentialError when the slots are not set."""

    def __init__(self, source: str, env_path: Optional[Union[str, Path]] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        self.policy = policy(source)
        self._username = credentials.resolve(source, "username", env_path)
        self._password = credentials.resolve(source, "password", env_path)
        self.token = secrets.token_urlsafe(16)
        self.timeout = timeout
        self.deadline = time.monotonic() + timeout
        self.served = False
        handoff = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            timeout = 2   # socket timeout per request, so a stalled client cannot hold the server open

            def do_GET(self) -> None:
                if handoff.served or time.monotonic() > handoff.deadline or self.path != f"/{handoff.token}":
                    self.send_response(404)
                    self.end_headers()
                    return
                handoff.served = True
                body = render_page(handoff.policy.origin, handoff._username, handoff._password).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)
                threading.Thread(target=self.server.shutdown, daemon=True).start()

            def log_message(self, *args: object) -> None:
                pass

        self._server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]

    def info(self) -> Dict[str, object]:
        url = f"http://127.0.0.1:{self.port}/{self.token}"
        js = _TAB_JS % {
            "origin": json.dumps(f"http://127.0.0.1:{self.port}"),
            "url": json.dumps(url),
            "user": json.dumps(self.policy.username_selector),
            "pass": json.dumps(self.policy.password_selector),
        }
        return {"port": self.port, "token": self.token, "url": url, "timeout": self.timeout,
                "login_url": self.policy.login_url, "js": js}

    def serve(self) -> None:
        timer = threading.Timer(max(0.0, self.deadline - time.monotonic()), self._server.shutdown)
        timer.daemon = True
        timer.start()
        try:
            self._server.serve_forever(poll_interval=0.1)
        finally:
            timer.cancel()
            self._server.server_close()
