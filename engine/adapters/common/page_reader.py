"""Optional page reader: one public page in Camoufox, a Firefox build that bot checks rarely stop.

Off unless the workspace lists it: `"optional_tools": ["camoufox"]` in project.json, then `engine page setup` installs
Camoufox into its own virtualenv (about 700 MB) at ~/.local/share/genealogy-engine/camoufox or $GENEALOGY_CAMOUFOX_HOME.

Every read takes a brake turn right before each navigation (robots.txt, then the page) and obeys robots.txt (RFC 9309
matching, for *, the brake's tool name and Claude-User), loaded in the same browser. A refusal (a "blocked" page, a
view-limit redirect, HTTP 403/429/503 without a bot check) records a brake stop and exits 3. A bot check still showing
after the wait exits 1 without a stop. The browser follows redirects by itself, so a page that left the requested host or
passed a disallowed path is discarded (exit 2). Sources with a browser policy (access tickets), an agent sign-in, or
automated_browser=False are refused.

The workspace owner may set GENEALOGY_PAGE_PROXY in .env (an op:// reference or a plain value) to add a "vpn" route
through a proxy, such as a local VPN container; each read picks direct or vpn (--route, else project.json page_routes).
With GENEALOGY_PAGE_SOLVER set, a bot check Camoufox cannot clear goes once to that FlareSolverr-compatible service,
on the same route. Brake records stay keyed by site; with `"page_proxy_brake": "separate"`
in project.json the proxy route keeps its own records under <site>@proxy. The engine never picks or switches a proxy.
With "robots_override": "ask" in project.json, a user-confirmed override (`engine page robots`) lets reads of one site
skip its robots.txt for a while, from that workspace only; the brake and refusal stops still apply.
Each read records its access layer's result (reader, or robots under an override) in the site's brake record, and
`engine page layers` shows the site's layers, checks one, records the user's yes for one, or notes a trawl result.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from html import unescape as html_unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlsplit

from . import brake, credentials, page_reader_runner, sources

TOOL = "camoufox"
CAMOUFOX_PACKAGE = "camoufox[geoip]==0.5.11"
PROXY_VAR = "GENEALOGY_PAGE_PROXY"
SOLVER_VAR = "GENEALOGY_PAGE_SOLVER"                 # base URL of a FlareSolverr-compatible service (/v1)
SOLVER_PROXY_VAR = "GENEALOGY_PAGE_PROXY_SOLVER"     # the vpn proxy as the solver's container reaches it
ROBOTS_AGENTS = ("*", "rodokmen", "Claude-User")   # the brake's tool name (SOA Praha bans it) and the agent's
CHALLENGE = page_reader_runner.CHALLENGE
_BODY_CHECK = re.compile(r"anti-scraping protection|making sure you.re not a bot|" + page_reader_runner.SCRIPT_CHECK, re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
REFUSAL = re.compile(r"Attack detected|Your request has been blocked|Access denied|Too many requests", re.I)
VIEW_LIMIT = "view_limit_redirect"
RUN_TIMEOUT = 300


@dataclass
class ReadResult:
    code: int
    message: str = ""
    output: Dict[str, Any] = field(default_factory=dict)
    accepted: bool = False   # the page passed every check (a lingering bot check included), so a screenshot may be kept
    robots_refused: bool = False   # robots.txt disallowed the address (or a redirect hop), or could not be read
    stopped_here: bool = False     # this read's refusal recorded the brake stop


def bot_check(body: bytes) -> bool:
    """Is this response body a bot-check page instead of the data or page a script asked for? Only HTML counts. A
    phrase that ordinary text can hold ("un instant") counts in the title only, and so does a Turnstile widget, which
    a normal page can carry in a form."""
    html = body[:200000].decode("utf-8", "replace").lstrip("\ufeff \t\r\n")
    if not html.startswith("<"):
        return False
    title = _TITLE.search(html)
    return bool((title and CHALLENGE.search(title.group(1))) or _BODY_CHECK.search(html))


def _project(root: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def enabled(root: str) -> bool:
    tools = _project(root).get("optional_tools") or []
    return isinstance(tools, list) and TOOL in tools


NOT_ENABLED = ('the page reader is not enabled in this workspace. The workspace owner turns it on by adding "camoufox" '
               'to "optional_tools" in project.json and running `engine page setup`; until then use trawl or ask the user')


def home() -> Path:
    env = os.environ.get("GENEALOGY_CAMOUFOX_HOME")
    return Path(env) if env else Path.home() / ".local" / "share" / "genealogy-engine" / "camoufox"


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def setup(root: str, run: Callable[..., Any] = subprocess.run):
    """Install Camoufox into its own virtualenv. Returns (exit code, message)."""
    if not enabled(root):
        return 2, NOT_ENABLED
    venv = home()
    py = _venv_python(venv)
    uv = shutil.which("uv")
    steps = ([[uv, "venv", "--python", "3.12", str(venv)], [uv, "pip", "install", "--python", str(py), CAMOUFOX_PACKAGE]]
             if uv else [[sys.executable, "-m", "venv", str(venv)], [str(py), "-m", "pip", "install", CAMOUFOX_PACKAGE]])
    if py.exists():
        steps = steps[1:]
    steps.append([str(py), "-m", "camoufox", "fetch"])
    for cmd in steps:
        done = run(cmd)
        if getattr(done, "returncode", 1) != 0:
            return 1, f"page setup: {' '.join(cmd[:3])} ... failed"
    return 0, f"page setup: Camoufox is installed in {venv}"


Turn = Callable[[str], bool]


def subprocess_runner(config: Dict[str, Any], turn: Turn, popen: Callable[..., Any] = subprocess.Popen) -> Dict[str, Any]:
    """Run page_reader_runner.py in the Camoufox virtualenv. The config (it may hold the proxy's credentials) goes on
    stdin, never on the command line. Before each navigation the runner asks for a turn; `turn(url)` takes the brake
    turn and answers False when the site is stopped."""
    py = _venv_python(home())
    if not py.exists():
        return {"error": f"Camoufox is not installed at {home()}; run `engine page setup`"}
    cmd = [str(py), "-I", str(Path(__file__).with_name("page_reader_runner.py"))]
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        xvfb = shutil.which("xvfb-run")
        if not xvfb:
            return {"error": "no display: install xvfb (xvfb-run) so Camoufox can run headed"}
        cmd = [xvfb, "-a"] + cmd
    try:
        proc = popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                     encoding="utf-8", bufsize=1)
    except OSError as exc:
        return {"error": f"the Camoufox runner did not start ({type(exc).__name__})"}
    timer = threading.Timer(RUN_TIMEOUT, proc.kill)
    timer.start()
    try:
        proc.stdin.write(json.dumps(config) + "\n")
        proc.stdin.flush()
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue   # stray output from the browser
            if not isinstance(msg, dict):
                continue
            if "turn" in msg:
                proc.stdin.write(json.dumps({"go": bool(turn(str(msg["turn"])))}) + "\n")
                proc.stdin.flush()
            elif "result" in msg:
                out = msg["result"]
                return out if isinstance(out, dict) else {"error": "the Camoufox runner returned no result"}
        return {"error": "the Camoufox runner ended without a result (timed out or crashed)"}
    except (OSError, ValueError) as exc:
        return {"error": f"the Camoufox runner failed ({type(exc).__name__})"}
    finally:
        timer.cancel()
        try:
            proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()


def _stopped(call: Callable[[], Any]) -> bool:
    try:
        call()
    except brake.Stopped:
        return True
    return False



ROUTES = ("direct", "vpn")


def _route_for(routes: Any, host: str, proxy: bool):
    """(route, error) for a read without --route: the longest `page_routes.sites` match, else its default, else vpn
    when a proxy is set (the first version's behaviour), else direct."""
    if routes is None:
        return ("vpn" if proxy else "direct"), None
    bad = 'page_routes in project.json must look like {"default": "direct"|"vpn", "sites": {"<host>": "direct"|"vpn"}}'
    if not isinstance(routes, dict) or not isinstance(routes.get("sites", {}), dict):
        return None, bad
    sites = routes.get("sites", {})
    if routes.get("default", "direct") not in ROUTES or any(v not in ROUTES for v in sites.values()):
        return None, bad
    matches = [s for s in sites if host == s.lower() or host.endswith("." + s.lower())]
    return (sites[max(matches, key=len)] if matches else routes.get("default", "direct")), None


def read(root: str, url: str, *, wait: float = 30.0, screenshot: Optional[str] = None, want_html: bool = False,
         route: Optional[str] = None, solver: bool = True,
         runner: Optional[Callable[[Dict[str, Any], Turn], Dict[str, Any]]] = None,
         solver_fetch: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None) -> ReadResult:
    if not enabled(root):
        return ReadResult(2, NOT_ENABLED)
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        return ReadResult(2, "give an http(s) address")
    src = sources.source_for(url)
    if src is not None and src.own_route:
        return ReadResult(2, f"{src.name} has its own browser route (access tickets or sign-in); "
                             f"the page reader does not read it")
    if src is not None and not src.automated_browser:
        return ReadResult(2, f"{src.name} does not allow automated browsers: {src.ban_message or src.note}")
    if src is not None and src.consent_per_tool:
        code, message, _ = layers(root, host, check="reader")
        if code:
            return ReadResult(code, message)
    env_path = os.path.join(root, ".env")
    has_proxy = credentials.is_set(PROXY_VAR, env_path)   # values are resolved (op read) only when a read needs them
    project = _project(root)
    if route is None:
        route, error = _route_for(project.get("page_routes"), host, has_proxy)
        if error:
            return ReadResult(2, error)
    if route not in ROUTES:
        return ReadResult(2, "the route is direct or vpn")
    if route == "vpn" and not has_proxy:
        return ReadResult(2, f"the vpn route needs {PROXY_VAR} in the workspace .env; the workspace owner sets it")
    try:
        proxy = credentials.resolve_var(PROXY_VAR, env_path).strip() if route == "vpn" else None
    except credentials.CredentialError as exc:
        return ReadResult(2, str(exc))
    solver_on = solver and credentials.is_set(SOLVER_VAR, env_path)
    choice = project.get("page_proxy_brake", "shared")
    if choice not in ("shared", "separate"):
        return ReadResult(2, 'page_proxy_brake in project.json must be "shared" or "separate"')
    site = sources.brake_key(src) if src is not None else host   # geneanet.org covers gw. and en.geneanet.org
    # a user-confirmed override opens this site's vpn route, where this workspace allows overrides at all
    override = brake.override_for(site) if proxy and project.get("vpn_override") == "ask" else None
    # a user-confirmed robots.txt override for this site and workspace, where the workspace allows them at all
    workspace = os.path.realpath(root)
    robots_ov = (brake.robots_override_for(site, workspace) if project.get("robots_override") == "ask" else None)
    brake_route = "proxy" if proxy and (choice == "separate" or override) else "direct"
    key = site + brake.PROXY_ROUTE if brake_route == "proxy" else site
    group_name, _ = brake._site_group(key)
    if brake.stopped_until(key):   # before starting a browser for nothing
        return ReadResult(3, f"{group_name} is stopped in the brake; do other work and tell the user")
    stopped = []
    denied = None

    def turn(_url: str) -> bool:
        """The brake turn right before each navigation (robots.txt, then the page), with a fresh stop check."""
        nonlocal denied
        if group_name and _stopped(lambda: brake.wait_turn(key)):
            stopped.append(True)
            return False
        if src is not None and src.consent_per_tool:
            code, message, _ = layers(root, host, check="reader")
            if code:
                denied = ReadResult(code, message)
                return False
        if override and not brake.override_for(site):   # ended or cleared during this read, the slot wait included
            stopped.append(True)
            return False
        if robots_ov and not brake.robots_override_for(site, workspace):
            stopped.append(True)
            return False
        return True

    partial = None   # this read's own temporary file, moved into place only for an accepted page
    if screenshot:
        fd, partial = tempfile.mkstemp(suffix=".partial.png", dir=os.path.dirname(screenshot) or ".")
        os.close(fd)
    config = {"url": url, "wait": float(wait), "screenshot": partial, "proxy": proxy,
              "robots_agents": list(ROBOTS_AGENTS), "ignore_robots": bool(robots_ov)}
    try:
        page = (runner or subprocess_runner)(config, turn)
        if denied:
            return denied
        res = _judge(url, host, src, key, group_name, page, stopped, want_html, route, brake_route)
        if res.code == 1 and res.accepted and solver_on:
            try:
                base = credentials.resolve_var(SOLVER_VAR, env_path).strip()
                via = ((credentials.resolve_var(SOLVER_PROXY_VAR, env_path, required=False).strip() or proxy)
                       if route == "vpn" else None)
            except credentials.CredentialError as exc:
                res.message = f"{res.message} The challenge solver is not available ({exc})."
            else:
                res = _hand_off(url, host, src, key, group_name, page, res, turn, stopped, want_html, route,
                                brake_route, base, via, wait, solver_fetch or solver_request)
                if denied:
                    return denied
        if override and res.output:
            res.output["override"] = {"until": override["until"], "reason": override.get("reason", "")}
        if robots_ov and res.output:
            res.output["robots"] = "overridden"
            res.output["robots_override"] = {"until": robots_ov["until"], "reason": robots_ov.get("reason", "")}
        _note_rung(site, "robots" if robots_ov else "reader", res)
        if partial and res.accepted and not res.output.get("solver") and os.path.getsize(partial) > 0:
            os.replace(partial, screenshot)
            res.output["screenshot"] = screenshot
        return res
    finally:
        if partial and os.path.exists(partial):
            os.remove(partial)


def _note_rung(site: str, rung: str, res: ReadResult) -> None:
    """Record this read's result on its access layer: 0 worked, 1 failed, 2 from robots.txt failed, 3 refused when this
    read recorded the stop. Other exits (already stopped, another host, own-route sources) record nothing."""
    if res.code == 0:
        result = "worked"
    elif res.code == 1 or (res.code == 2 and res.robots_refused):
        result = "failed"
    elif res.code == 3 and res.stopped_here:
        result = "refused"
    else:
        return
    try:
        brake.note_layer(site, rung, result, res.message[:200], "page read", robots=res.robots_refused)
    except (ValueError, OSError):   # an unbraked host, or a state folder that can't be written: the read still counts
        pass


def _judge(url: str, host: str, src: Optional[sources.Source], key: str, group_name: Optional[str],
           page: Dict[str, Any], stopped: list, want_html: bool, route: str, brake_route: str) -> ReadResult:
    if stopped or page.get("stopped"):
        return ReadResult(3, f"{group_name or host} is stopped in the brake; do other work and tell the user")
    if page.get("error"):
        return ReadResult(1, f"page read: {page['error']}")
    robots = page.get("robots")
    if robots == "disallowed":
        return ReadResult(2, f"robots.txt of {host} disallows this address; do not read it", robots_refused=True)
    if robots == "unreachable":
        return ReadResult(2, f"robots.txt of {host} could not be read (a server error, or a bot check in front of it), "
                             "so the site counts as closed to tools for now (RFC 9309)", robots_refused=True)
    html = page.get("html") or ""
    title, text = page.get("title") or "", page.get("text") or ""
    status, final_url = page.get("status"), page.get("final_url") or url
    challenge = bool(CHALLENGE.search(title) or CHALLENGE.search(html[:200000]))
    output: Dict[str, Any] = {"url": url, "final_url": final_url, "status": status, "title": title,
                              "challenge": challenge, "text": text, "route": route, "via_proxy": route == "vpn",
                              "brake_route": brake_route}
    if want_html:
        output["html"] = html

    reason = None
    if VIEW_LIMIT in final_url:
        reason = "view limit redirect"
    elif not challenge:
        block_text = src.block_text if src is not None else None
        if REFUSAL.search(title) or REFUSAL.search(text[:5000]):
            reason = "the page reports a block"
        elif block_text is not None and block_text.search(html.encode("utf-8", "replace")):
            reason = "the page reports a block"
        elif status in (403, 429, 503):
            reason = f"HTTP {status}"
    if reason and group_name:
        if _stopped(lambda: brake.stop_site(key, f"page reader: {reason}")):   # the refusal page itself is not returned
            return ReadResult(3, f"{host} refused the page ({reason}); the brake stopped it. Do not retry; tell the user",
                              {k: output[k] for k in ("url", "final_url", "status", "route", "via_proxy", "brake_route")},
                              stopped_here=True)
    # The browser follows redirects on its own (Camoufox does not let them be stopped first). Only this host's
    # robots.txt is known, so a page that left the host, or passed a path robots.txt disallows, is discarded.
    away = next((h for h in [*(page.get("hops") or []), final_url] if (urlsplit(h).hostname or "").lower() != host), None)
    if away:
        return ReadResult(2, f"the page redirected to another host ({urlsplit(away).hostname}); nothing was read. "
                             "Read that address directly if its site allows it")
    if page.get("hops_robots_ok") is False:
        return ReadResult(2, f"the page redirected to a path robots.txt of {host} disallows; nothing was read",
                          robots_refused=True)
    if challenge:
        return ReadResult(1, "a bot check is still showing after the wait; no stop recorded. Leave the page to the user",
                          output, accepted=True)
    return ReadResult(0, "", output, accepted=True)


class _Text(HTMLParser):
    """Visible text of an HTML page: scripts, styles and templates dropped, one line per block element."""
    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {"p", "div", "li", "ul", "ol", "tr", "table", "section", "article", "header", "footer", "h1", "h2", "h3",
             "h4", "h5", "h6", "br", "dt", "dd", "dl", "title", "nav", "main", "aside", "form", "blockquote", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line)


def solver_request(base_url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """POST one command to a FlareSolverr-compatible /v1, without any proxy from the environment."""
    req = urllib.request.Request(base_url.rstrip("/") + "/v1", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=payload.get("maxTimeout", 60000) / 1000 + 30) as resp:
            reply = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": "error", "message": type(exc).__name__}
    return reply if isinstance(reply, dict) else {"status": "error", "message": "no result"}


def _hand_off(url: str, host: str, src: Optional[sources.Source], key: str, group_name: Optional[str],
              page: Dict[str, Any], first: ReadResult, turn: Turn, stopped: list, want_html: bool, route: str,
              brake_route: str, solver_url: str, solver_proxy: Optional[str], wait: float,
              fetch: Callable[[str, Dict[str, Any]], Dict[str, Any]]) -> ReadResult:
    """Camoufox ended on a bot check: ask the solver for the same URL once, on the same route, under its own brake
    turn, and judge its page like Camoufox's."""
    if not turn(url):
        return ReadResult(3, f"{group_name or host} is stopped in the brake; do other work and tell the user")
    payload: Dict[str, Any] = {"cmd": "request.get", "url": url, "maxTimeout": int(max(wait, 30) * 1000) + 30000}
    if solver_proxy:
        payload["proxy"] = {"url": solver_proxy}
    reply = fetch(solver_url, payload)
    solution = reply.get("solution") if isinstance(reply.get("solution"), dict) else {}
    if reply.get("status") != "ok" or not solution:
        first.message = (f"{first.message} The challenge solver did not return a page "
                         f"({str(reply.get('message') or 'no answer')[:120]}).")
        first.output["solver"] = False
        return first
    html = solution.get("response") or ""
    final_url = solution.get("url") or url
    groups = page_reader_runner.parse_robots(page.get("robots_body") or "")
    same_host = (urlsplit(final_url).hostname or "").lower() == host
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    solved = {"robots": "allowed", "final_url": final_url, "status": solution.get("status"),
              "title": html_unescape(re.sub(r"\s+", " ", title.group(1)).strip()) if title else "",
              "text": html_to_text(html), "html": html, "hops": [final_url],
              "hops_robots_ok": (not same_host) or all(page_reader_runner.robots_allows(groups, a, final_url)
                                                       for a in ROBOTS_AGENTS)}
    res = _judge(url, host, src, key, group_name, solved, stopped, want_html, route, brake_route)
    if res.output:
        res.output["solver"] = True
    return res


def override(root: str, site: Optional[str], *, hours: float = 2.0, reason: str = "", clear: bool = False,
             list_only: bool = False):
    """`engine page override`: open the vpn route for one site after the user confirmed it, end it, or list the live
    ones. Returns (exit code, message, output)."""
    if list_only:
        return 0, "", {"overrides": [dict(o, site=s) for s, o in brake.list_overrides()]}
    if not site:
        return 2, "give a site (a host or an address)", {}
    if clear:
        cleared = brake.clear_override(site)
        return 0, "", {"site": brake._override_site(site), "cleared": cleared}
    if _project(root).get("vpn_override") != "ask":
        return 2, ('a VPN override is not allowed in this workspace; the workspace owner allows it with '
                   '"vpn_override": "ask" in project.json'), {}
    if not credentials.is_set(PROXY_VAR, os.path.join(root, ".env")):
        return 2, f"a VPN override needs {PROXY_VAR} in the workspace .env; the workspace owner sets it", {}
    if not 1 <= hours <= 24:
        return 2, "--hours is 1 to 24", {}
    if not (reason or "").strip():
        return 2, '--reason is required: quote the user\'s confirmation ("user confirmed: ...")', {}
    host = (urlsplit(site).hostname if "://" in site else site).lower()
    src = sources.source_for(host)
    if _own_route(src):
        return 2, f"{src.name} is not read by the page reader, so it has no VPN route to open", {}
    key = brake._override_site(host)
    if not key:
        return 2, f"{host} is not a braked site", {}
    until = time.time() + hours * 3600
    brake.set_override(host, "vpn", until, reason.strip())
    return 0, "", {"site": key, "route": "vpn", "until": until, "reason": reason.strip()}


def gate(root: str, url: Optional[str], *, allow: bool = False, hours: float = 2.0, reason: str = "",
         clear: bool = False, list_only: bool = False):
    """`engine page gate`: may the agent click a "click to continue" gate on this source in the browser tab? Also
    records the user's yes from the question dialog (--allow), ends it (--clear) or lists the live ones. Takes no brake
    turn. An allowance holds only in the workspace that recorded it. Returns (exit code, message, output)."""
    return _portal_step(root, url, _GATE, allow=allow, hours=hours, reason=reason, clear=clear, list_only=list_only)


def load_check(root: str, url: Optional[str], *, allow: bool = False, hours: float = 2.0, reason: str = "",
               clear: bool = False, list_only: bool = False):
    """`engine page load-check`: may `fr arko fetch --load-check` load the image-list address once as a page, so that an
    Arkothèque portal's JavaScript check runs in the workspace browser? Same options and rules as `gate`, with its own
    setting and its own allowance: a yes to one never covers the other."""
    return _portal_step(root, url, _LOAD_CHECK, allow=allow, hours=hours, reason=reason, clear=clear,
                        list_only=list_only)


@dataclass(frozen=True)
class _Step:
    """One step on a portal's page that needs the owner's setting and the user's recorded yes."""
    kind: str       # where brake keeps the allowance
    setting: str    # the project.json key the owner sets to "ask"
    out: str        # the output key that says whether the step may be taken
    command: str
    not_allowed: str
    group: Optional[str] = None   # only sources of this brake group


_GATE = _Step("gate_allow", "gate_click", "click", "gate",
              'clicking gates is not allowed in this workspace (the owner allows it with "gate_click": "ask" in '
              'project.json); ask the user to click it')
_LOAD_CHECK = _Step("check_allow", "load_check", "load", "load-check",
                    'loading the JavaScript check is not allowed in this workspace (the owner allows it with '
                    '"load_check": "ask" in project.json); tell the user', group="arkotheque")


def _portal_step(root: str, url: Optional[str], step: _Step, *, allow: bool, hours: float, reason: str, clear: bool,
                 list_only: bool):
    workspace = os.path.realpath(root)
    if list_only:
        return 0, "", {"allowances": [dict(a, source=s, workspace=w)
                                      for s, w, a in brake.list_gate_allows(kind=step.kind) if w == workspace]}
    if not url:
        return 2, "give the address of the page that shows the gate or the check", {step.out: False}
    host = ((urlsplit(url).hostname if "://" in url else url) or "").lower()
    src = sources.source_for(host) if "." in host else None
    if src is None:
        return 2, f"{host or url} is not a known source, so the agent never passes its check; ask the user", {step.out: False}
    if step.group and src.group != step.group:
        return 2, f"page {step.command} is only for the Arkothèque portals, not for {src.name}", {step.out: False}
    if clear:
        return 0, "", {"source": src.name, "cleared": brake.clear_gate_allow(host, src.name, workspace, kind=step.kind)}
    out: Dict[str, Any] = {step.out: False, "source": src.name}
    if _project(root).get(step.setting) != "ask":
        return 2, step.not_allowed, out
    stop = brake.stopped_until(host)
    if stop:
        return 3, f"{src.name} is stopped in brake; don't open it", dict(out, stopped_until=stop)
    if allow:
        if not 1 <= hours <= 24:
            return 2, "--hours is 1 to 24", out
        if not (reason or "").strip():
            return 2, '--reason is required: quote the user\'s answer from the question dialog', out
        until = time.time() + hours * 3600
        brake.set_gate_allow(host, src.name, workspace, until, reason.strip(), kind=step.kind)
        return 0, "", {"source": src.name, "until": until, "reason": reason.strip()}
    live = brake.gate_allow_for(host, src.name, workspace, kind=step.kind)
    if not live:
        return 2, (f"no live allowance for {src.name} in this workspace: ask the user in the question dialog, and only on a yes run "
                   f"`engine page {step.command} <url> --allow --hours N --reason \"<their answer>\"`"), out
    return 0, "", {**out, step.out: True, "until": live["until"], "reason": live.get("reason", "")}


def robots_override(root: str, site: Optional[str], *, allow: bool = False, hours: float = 2.0, reason: str = "",
                    clear: bool = False, list_only: bool = False):
    """`engine page robots`: let the page reader read one site despite its robots.txt for a while, only after the
    user said yes in the question dialog; end it; or list this workspace's live ones. Returns (code, message, out)."""
    workspace = os.path.realpath(root)
    if list_only:
        return 0, "", {"overrides": [dict(o, site=s) for s, w, o in brake.list_robots_overrides() if w == workspace]}
    if not site:
        return 2, "give a site (a host or an address)", {}
    host = ((urlsplit(site).hostname if "://" in site else site) or "").lower()
    if clear:
        return 0, "", {"site": brake._override_site(host), "cleared": brake.clear_robots_override(host, workspace)}
    if _project(root).get("robots_override") != "ask":
        return 2, ('reading against robots.txt is not allowed in this workspace; the workspace owner allows it with '
                   '"robots_override": "ask" in project.json'), {}
    if not allow:
        live = brake.robots_override_for(host, workspace)
        return (0, "", {"site": brake._override_site(host), **live}) if live else (2, "no live override", {})
    if not 1 <= hours <= 24:
        return 2, "--hours is 1 to 24", {}
    if not (reason or "").strip():
        return 2, '--reason is required: quote the user\'s answer from the question dialog', {}
    src = sources.source_for(host) if "." in host else None
    if _own_route(src):
        return 2, (f"{src.name} has its own policy (access tickets, sign-in, or no automated browsers), which a "
                   "robots.txt override does not lift"), {}
    key = brake._override_site(host) if "." in host else None
    if not key:
        return 2, f"{host} is not a braked site", {}
    until = time.time() + hours * 3600
    brake.set_robots_override(host, workspace, until, reason.strip())
    return 0, "", {"site": key, "until": until, "reason": reason.strip()}


OWN_ROUTE = ("has its own route (access tickets, sign-in, or no automated browsers), outside the access layers: "
             "follow the archive skill")


def _own_route(src: Optional[sources.Source]) -> bool:
    return src is not None and (src.own_route or not src.automated_browser)


def _ladder(root: str, key: str, workspace: str) -> list:
    """Each rung of the site's ladder: whether it applies here (and why not), its last result, whether it is dead or
    stopped, whether it needs the user's yes, and this workspace's live allowance."""
    project = _project(root)
    consent, robots_ok = project.get("layer_consent") == "ask", project.get("robots_override") == "ask"
    results = brake.layer_results(key)
    robots_fail = brake.robots_denied(key)
    stop = brake.stop_layer(key)
    src = sources.source_for(key)
    per_tool = bool(src and src.consent_per_tool)
    rungs = []
    for name in brake.LAYERS:
        if name == "script" and not per_tool:
            continue
        applies, why_not, needs = True, "", name in ("robots", "browser", "script") or (per_tool and name == "reader")
        if name == "reader" and not enabled(root):
            applies, why_not = False, "the page reader (Camoufox) is off in this workspace"
        elif name == "robots":
            if not robots_fail:
                applies, why_not = False, "robots.txt has not refused the page reader here"
            elif not robots_ok:
                applies, why_not = False, 'the owner has not set "robots_override": "ask" in project.json'
            elif not enabled(root):
                applies, why_not = False, "the page reader (Camoufox) is off in this workspace"
        elif name == "trawl":
            needs = per_tool or stop is not None or robots_fail
            if needs and not consent:
                applies, why_not = False, ('it needs the user\'s yes here, and the owner has not set "layer_consent": '
                                           '"ask" in project.json')
            elif robots_fail and not robots_ok:
                applies, why_not = False, ('robots.txt disallows the page, and the owner has not set '
                                           '"robots_override": "ask" in project.json')
        # an allowance counts only while the owner's setting for its layer is still there
        setting = robots_ok if name == "robots" else consent
        allowed = brake.layer_allow_for(key, name, workspace) if needs and setting else None
        rung = {"layer": name, "applies": applies, "why_not": why_not, "result": results.get(name),
                "dead": brake.layer_dead(key, name), "stopped": brake.stop_holds(key, name),
                "needs_consent": needs, "allowed": allowed,
                # the browser without a yes is still the user's own: they act, the agent does not click
                "can_ask": needs and (consent if name != "robots" else robots_ok)}
        if name == "browser":
            # two ways of one layer: the address opened directly, or the site's own search box and links
            rung["ways"] = {how: {"result": results.get(brake._result_key(name, how)),
                                  "dead": brake.layer_dead(key, name, how=how)} for how in brake.HOWS}
            rung["dead"] = all(w["dead"] for w in rung["ways"].values())
        rungs.append(rung)
    return rungs


def _usable(r: Dict[str, Any]) -> bool:
    return r["applies"] and not r["stopped"] and (not r["needs_consent"] or bool(r["allowed"]) or r["can_ask"])


def _pick(r: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out = {"layer": r["layer"], "ask": bool(r["needs_consent"] and not r["allowed"] and r["can_ask"])}
    if r["layer"] == "browser":
        ways = r["ways"]
        nav_worked = (ways["nav"]["result"] or {}).get("result") == "worked"
        out["how"] = "nav" if not ways["nav"]["dead"] and (nav_worked or ways["url"]["dead"]) else "url"
    return dict(out, **(extra or {}))


def _next(rungs: list) -> Dict[str, Any]:
    """The layer to try: the one that worked on this site most recently (30 days), when it is still usable here;
    otherwise the first open layer in the default order."""
    worked = []
    for r in rungs:
        ways = r.get("ways") or {"url": {"result": r["result"], "dead": r["dead"]}}
        for how, w in ways.items():
            res = w["result"] or {}
            if res.get("result") == "worked" and not w["dead"] and _usable(r):
                worked.append((res["at"], how, r))
    if worked:
        at, how, r = max(worked, key=lambda x: x[0])
        pick = _pick(r, {"because": f"worked {_age(at)}"})
        if "how" in pick:
            pick["how"] = how
        return pick
    for r in rungs:
        if _usable(r) and not r["dead"]:
            return _pick(r)
    return {"layer": None, "ask": False}


def layers(root: str, site: Optional[str], *, check: Optional[str] = None, allow: Optional[str] = None,
           note: Optional[str] = None, result: Optional[str] = None, why: str = "", hours: float = 2.0,
           reason: str = "", clear: Optional[str] = None, list_only: bool = False, how: Optional[str] = None,
           source: str = "dialog"):
    """`engine page layers`: the site's access layers (reader, robots, script, trawl, browser, user) with each layer's last
    result (the browser's per way: url or nav), stops, needed consent and this workspace's allowances, and the layer to
    try next: the one that last worked here, else the first open one. --check says whether a rung may be
    used now, --allow records the user's yes for one, --note records a rung's result, --clear forgets both.
    Takes no brake turn. Returns (exit code, message, output)."""
    workspace = os.path.realpath(root)
    if list_only:
        dead = []
        d = brake._state_dir()
        for f in sorted(os.listdir(d)) if d else []:
            if f.endswith(".json"):
                dead.extend({"site": f[:-5], "layer": r, **e} for r, e in brake.layer_results(f[:-5]).items()
                            if e["result"] in ("failed", "refused"))
        return 0, "", {"allowances": [dict(a, site=s, layer=r) for s, r, w, a in brake.list_layer_allows()
                                      if w == workspace], "dead": dead}
    for flag, rung in (("--check", check), ("--allow", allow), ("--note", note), ("--clear", clear)):
        if rung is not None and rung not in brake.LAYERS:
            return 2, f"{flag} takes one of {', '.join(brake.LAYERS)}", {}
    if not site:
        return 2, "give a site (a host or an address)", {}
    host = ((urlsplit(site).hostname if "://" in site else site) or "").lower()
    src = sources.source_for(host) if "." in host else None
    key = brake._override_site(host) if "." in host else None
    if not key:
        return 2, f"{host or site} is not a braked site, so it has no access layers", {}
    if _own_route(src):
        msg = f"{src.name} {OWN_ROUTE}"
        if check or allow or note:
            return 2, msg, {"site": key, "own_route": True}
        gate_allow = brake.gate_allow_for(host, src.name, workspace)
        check_allow = brake.gate_allow_for(host, src.name, workspace, kind="check_allow")
        return 0, msg, {"site": key, "own_route": True, **({"gate_allowance": gate_allow} if gate_allow else {}),
                        **({"load_check_allowance": check_allow} if check_allow else {})}
    if "script" in (check, allow, note, clear) and not (src and src.consent_per_tool):
        return 2, "the script layer does not apply to this site", {}
    if clear:
        return 0, "", {"site": key, "layer": clear, "cleared_allowance": brake.clear_layer_allow(key, clear, workspace),
                       "cleared_result": brake.clear_layer_result(key, clear)}
    if note:
        if result not in brake.LAYER_RESULTS:
            return 2, f"--note takes a result: {', '.join(brake.LAYER_RESULTS)}", {}
        if how is not None and (note != "browser" or how not in brake.HOWS):
            return 2, f"--how ({', '.join(brake.HOWS)}) goes with the browser layer only", {}
        brake.note_layer(key, note, result, (why or "").strip(), "noted", how=how)
        out: Dict[str, Any] = {"site": key, "layer": note, "result": result, **({"how": how} if how else {})}
        if result == "refused":
            try:
                brake.stop_site(key, f"{note} layer: {(why or '').strip() or 'refused'}", layer=note)
            except brake.Stopped:
                pass
            out["stopped_until"] = brake.stopped_until(key)
        return 0, "", out
    if allow:
        project = _project(root)
        if allow == "user" or (allow == "reader" and not (src and src.consent_per_tool)):
            return 2, f"the {allow} layer needs no allowance", {}
        if source not in brake.CONSENT_SOURCES:
            return 2, ("--source is dialog (the user's answer in the question dialog) or chat (the user's own words "
                       "in this conversation)"), {}
        if not 1 <= hours <= 24:
            return 2, "--hours is 1 to 24", {}
        if not (reason or "").strip():
            return 2, "--reason is required: quote the user's answer from the question dialog or the chat", {}
        if allow == "robots" and project.get("robots_override") != "ask":
            return 2, ('reading against robots.txt is not allowed in this workspace; the workspace owner allows it with '
                       '"robots_override": "ask" in project.json'), {}
        if allow != "robots" and project.get("layer_consent") != "ask":
            return 2, (f'opening the {allow} layer is not allowed in this workspace; the workspace owner allows it with '
                       '"layer_consent": "ask" in project.json'), {}
        if allow == "trawl" and brake.robots_denied(key) and project.get("robots_override") != "ask":
            return 2, ('robots.txt disallows the page, and reading against it is not allowed in this workspace '
                       '("robots_override": "ask" in project.json is the owner\'s)'), {}
        until = time.time() + hours * 3600
        brake.set_layer_allow(key, allow, workspace, until, reason.strip(), source=source)
        return 0, "", {"site": key, "layer": allow, "until": until, "reason": reason.strip(), "source": source}
    rungs = _ladder(root, key, workspace)
    if check:
        r = next(x for x in rungs if x["layer"] == check)
        out = {"site": key, "layer": check}
        if r["stopped"]:
            return 3, f"a stop on {key} holds the {check} layer; do other work and tell the user", \
                dict(out, stopped_until=brake.stopped_until(key))
        if not r["applies"]:
            return 2, f"the {check} layer does not apply: {r['why_not']}", out
        if r["needs_consent"] and not r["allowed"]:
            if check == "browser":
                return 2, ("no live browser allowance: the user works the site in their own browser (the user "
                           "layer); the agent drives a browser there only after the user's yes in this conversation"), out
            return 2, (f"the {check} layer needs the user's yes in this conversation: ask in the question dialog, and "
                       f"only on a yes run `engine page layers {key} --allow {check} --hours N --reason \"<their "
                       f"answer>\"`"), out
        return 0, "", dict(out, allowed=r["allowed"])
    out = {"site": key, "layers": rungs, "next": _next(rungs), "stopped_until": brake.stopped_until(key)}
    vpn = brake.override_for(key)
    if vpn:
        out["vpn_override"] = vpn   # a route of the reader layer, not a layer of its own
    return 0, "", out


def _age(t: float) -> str:
    s = max(0, int(time.time() - t))
    return f"{s // 60} min ago" if s < 3600 else f"{s // 3600} h ago"


def layers_table(out: Dict[str, Any]) -> str:
    """The ladder from `layers()` as a few lines for people: each layer's state, last result and its age, and next."""
    lines = []
    for r in out.get("layers", []):
        state = ("stopped" if r["stopped"] else "dead" if r["dead"] else "n/a" if not r["applies"] else
                 "allowed" if r["allowed"] else "needs a yes" if r["needs_consent"] else "open")
        res = r.get("result")
        last = f"{res['result']} {_age(res['at'])}: {res.get('why', '')}" if res else "no result"
        lines.append(f"  {r['layer']:<8} {state:<12} {last}" + (f" ({r['why_not']})" if not r["applies"] else ""))
        for how, w in (r.get("ways") or {}).items():
            res = w["result"]
            if res:
                lines.append(f"    {how:<6} {'dead' if w['dead'] else res['result']:<12} "
                             f"{res['result']} {_age(res['at'])}: {res.get('why', '')}")
    nxt = out.get("next") or {}
    line = f"next: {nxt.get('layer') or 'none, tell the user'}"
    if nxt.get("how"):
        line += f" ({nxt['how']})"
    if nxt.get("because"):
        line += f", because it {nxt['because']}"
    if nxt.get("ask"):
        line += " (ask the user first)"
    lines.append(line)
    if nxt.get("how") == "nav":
        lines.append("  open the home page, use the site's search box and follow its links; don't type the search address")
    return "\n".join(lines)
