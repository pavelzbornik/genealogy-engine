"""Optional workspace browser: a real browser the workspace owner runs, which agents may drive.

Some portals refuse automated and preview browsers but let a real one through (the Arkothèque portals, since December
2026). The owner runs that browser on the workspace machine; the engine only attaches to it. It never starts,
installs, configures or disguises the browser: no fingerprint changes, no simulated human input.

Off unless project.json lists "workspace-browser" in "optional_tools" and names a backend:

    "workspace_browser": {"backend": "cdp", "endpoint": "http://127.0.0.1:9222"}   any Chromium with a debug port
    "workspace_browser": {"backend": "ardia"}                                      Ardia, through its CLI

The cdp endpoint must be loopback: the port gives full control of the browser. The cdp backend needs Playwright,
which `engine browser setup` installs into its own virtualenv; the ardia backend needs Ardia's `ardia` CLI on PATH (or
$ARDIA_BIN). Every tab of that browser is visible to the agent, so the owner gives it a profile used only for archive
work.

Both backends offer the same calls: open(url) -> page state; click_gate(tab, origin) -> page state, clicking only when
the tab is still on `origin` and still shows the click-to-continue gate; fetch(tab, path, origin) -> a body fetched
inside the tab from `origin` only; close(tab); shutdown().
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit

from . import page_reader_runner

TOOL = "workspace-browser"
BACKENDS = ("cdp", "ardia")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
PLAYWRIGHT_PACKAGE = "playwright"
RUN_TIMEOUT = 180   # one browser call: an open with a slow portal, or one full-size image

CHALLENGE = page_reader_runner.CHALLENGE
BLOCKED = re.compile(r"attack detected|request has been blocked", re.I)
# The one interstitial an allowance may click: the Arkothèque-style "move the mouse ... or click to continue" gate.
CLICK_GATE = re.compile(r"anti-scraping protection.{0,200}?(click|press a key|move the mouse).{0,120}?continue", re.I | re.S)
# Never clicked, whatever the allowance says.
HUMAN_CHECK = re.compile(r"captcha|turnstile|verify you are human|verifying you are human|i.m not a robot|sign in|log in|"
                         r"se connecter|connexion", re.I)

NOT_ENABLED = ('the workspace browser is not enabled in this workspace. The workspace owner turns it on by adding '
               '"workspace-browser" to "optional_tools" in project.json and naming a backend in "workspace_browser"')
SHAPE = ('"workspace_browser" in project.json must look like {"backend": "cdp", "endpoint": "http://127.0.0.1:9222"} '
         'or {"backend": "ardia"}')


class BrowserError(Exception):
    """The workspace browser could not be reached or did not answer."""


def _project(root: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def settings(root: str) -> Tuple[Optional[Dict[str, str]], str]:
    """The workspace's backend settings, or (None, the reason and the next step)."""
    project = _project(root)
    tools = project.get("optional_tools") or []
    if not isinstance(tools, list) or TOOL not in tools:
        return None, NOT_ENABLED + ' (optional_tools)'
    cfg = project.get("workspace_browser")
    if not isinstance(cfg, dict):
        return None, SHAPE
    backend = cfg.get("backend")
    if backend not in BACKENDS:
        return None, f'unknown workspace_browser backend {backend!r}; {SHAPE}'
    if backend == "ardia":
        return {"backend": "ardia"}, ""
    endpoint = cfg.get("endpoint")
    if not isinstance(endpoint, str) or not endpoint:
        return None, f'the cdp backend needs an endpoint; {SHAPE}'
    canonical = canonical_endpoint(endpoint)
    if canonical is None:
        return None, (f'the cdp endpoint must be http://<loopback>:<port> on 127.0.0.1, ::1 or localhost, with no user, '
                      f'path or query, not {endpoint!r}: that port gives full control of the browser')
    return {"backend": "cdp", "endpoint": canonical}, ""


def canonical_endpoint(endpoint: str) -> Optional[str]:
    """http://127.0.0.1:<port> or http://[::1]:<port> rebuilt from a validated loopback endpoint, else None. The
    rebuilt string, not the owner's, goes to Playwright, so no parser difference can point it elsewhere."""
    if any(c in endpoint for c in "\\@") or any(ord(c) < 33 or ord(c) == 127 for c in endpoint):
        return None
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return None
    if (parts.scheme != "http" or parts.username or parts.password or parts.query or parts.fragment
            or parts.path not in ("", "/") or not port or (parts.hostname or "") not in LOOPBACK):
        return None
    host = "[::1]" if parts.hostname == "::1" else "127.0.0.1"
    return f"http://{host}:{port}"


def is_loopback_ws(url: str) -> bool:
    """A DevTools websocket URL on a loopback host (checked before the runner connects to it)."""
    parts = urlsplit(url or "")
    return parts.scheme == "ws" and (parts.hostname or "") in LOOPBACK and not parts.username and "@" not in parts.netloc


def classify(title: str, text: str) -> Dict[str, bool]:
    """Does the page show a bot-check interstitial (gate) or a block page?"""
    sample = f"{title or ''}\n{(text or '')[:3000]}"
    blocked = bool(BLOCKED.search(sample))
    gate = bool(CHALLENGE.search(sample)) and not blocked
    clickable = gate and bool(CLICK_GATE.search(sample)) and not HUMAN_CHECK.search(sample)
    return {"gate": gate, "blocked": blocked, "clickable": clickable}


def _page(raw: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw, dict) or "error" in raw:
        raise BrowserError(str((raw or {}).get("error", "the browser returned no page")))
    out = {k: raw.get(k) for k in ("tab", "title", "url", "text", "refused")}
    out.update(classify(str(out["title"] or ""), str(out["text"] or "")))
    return out


def _body(raw: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw, dict) or "error" in raw:
        raise BrowserError(str((raw or {}).get("error", "the browser returned nothing")))
    body = base64.b64decode(raw["b64"]) if raw.get("b64") else str(raw.get("text") or "").encode("utf-8")
    return {"status": int(raw.get("status") or 0), "type": str(raw.get("type") or ""), "body": body}


# Run inside the tab: fetch a same-origin path with the tab's cookies, return the body as base64.
FETCH_JS = """async ([path, origin]) => {
  if (location.origin !== origin) return {error: 'the tab left the portal'};
  const target = new URL(path, origin);
  if (target.origin !== origin) return {error: 'not same-origin'};
  const r = await fetch(target.href, {credentials: 'same-origin', mode: 'same-origin', redirect: 'error'});
  const b = new Uint8Array(await r.arrayBuffer()); let s = '';
  for (let k = 0; k < b.length; k += 0x8000) s += String.fromCharCode.apply(null, b.subarray(k, k + 0x8000));
  return {status: r.status, type: r.headers.get('content-type') || '', size: b.length, b64: btoa(s)};
}"""
STATE_JS = "() => ({title: document.title, url: location.href, text: document.body ? document.body.innerText.slice(0, 3000) : ''})"
GATE_BUTTON = "/^(continue|continuer)$/i"   # Ardia's locators take literal text, anchors, | and /i only
TAB_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


# --- Ardia ------------------------------------------------------------------------------------------------------------

class ArdiaBackend:
    """Drives Ardia through `ardia browse script`: the script goes on stdin, values in it are JSON literals, and the
    result comes back through --out, so no page value ever reaches a command line or a shell."""

    def __init__(self, binary: Optional[str] = None, run: Callable[..., Any] = subprocess.run,
                 tmpdir: Optional[str] = None):
        self.binary = binary or os.environ.get("ARDIA_BIN") or shutil.which("ardia")
        self.run, self.tmpdir = run, tmpdir

    def _script(self, body: str) -> Any:
        if not self.binary:
            raise BrowserError("the ardia CLI is not on PATH: enable Ardia's Command Line plugin, or set ARDIA_BIN")
        fd, out = tempfile.mkstemp(suffix=".json", dir=self.tmpdir)
        os.close(fd)
        try:
            done = self.run([self.binary, "browse", "script", "--out", out], input=body, text=True,
                            capture_output=True, timeout=RUN_TIMEOUT)
            if getattr(done, "returncode", 1) != 0:
                raise BrowserError(f"ardia browse script failed (exit {getattr(done, 'returncode', '?')}); "
                                   "is Ardia running, with its Command Line plugin on?")
            with open(out, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise BrowserError(f"ardia browse script gave no result ({type(exc).__name__})") from exc
        finally:
            try:
                os.unlink(out)
            except OSError:
                pass

    def open(self, url: str) -> Dict[str, Any]:
        return _page(self._script(
            "const p = await openTab(undefined, { background: false });\n"
            f"try {{ await p.goto({json.dumps(url)}, {{ waitUntil: 'domcontentloaded', timeout: 60000 }}); }} catch (e) {{}}\n"
            "await sleep(4000);\n"
            f"return Object.assign({{ tab: p.targetId }}, await p.evaluate({STATE_JS}));\n"))

    def click_gate(self, tab: str, origin: str) -> Dict[str, Any]:
        # Ardia sends mouse input only to a shown tab; the id is the target id open() returned, checked before argv.
        if not TAB_ID.match(str(tab)):
            raise BrowserError("unexpected tab id from Ardia")
        try:
            self.run([self.binary, "browse", "tab", str(tab), "--show"], capture_output=True, text=True,
                     timeout=RUN_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            raise BrowserError(f"ardia could not show the tab ({type(exc).__name__})") from exc
        return _page(self._script(
            f"const p = await getTabByTargetId({json.dumps(tab)});\n"
            f"const now = Object.assign({{ tab: p.targetId }}, await p.evaluate({STATE_JS}));\n"
            f"if (new URL(p.url()).origin !== {json.dumps(origin)}) "
            f"return Object.assign(now, {{ refused: 'the tab left the portal' }});\n"
            f"const sample = now.title + '\\n' + now.text;\n"
            f"if (!new RegExp({json.dumps(CLICK_GATE.pattern)}, 'is').test(sample) || "
            f"new RegExp({json.dumps(HUMAN_CHECK.pattern)}, 'i').test(sample)) "
            f"return Object.assign(now, {{ refused: 'the page is no longer the click-to-continue gate' }});\n"
            f"try {{ await p.getByRole('button', {{ name: {GATE_BUTTON} }}).first().click({{ timeout: 10000 }}); }} catch (e) {{}}\n"
            "await sleep(8000);\n"
            f"return Object.assign({{ tab: p.targetId }}, await p.evaluate({STATE_JS}));\n"))

    def fetch(self, tab: str, path: str, origin: str) -> Dict[str, Any]:
        return _body(self._script(
            f"const p = await getTabByTargetId({json.dumps(tab)});\n"
            f"return await p.evaluate({FETCH_JS}, {json.dumps([path, origin])});\n"))

    def close(self, tab: str) -> None:
        try:
            self._script(f"await closeTab(await getTabByTargetId({json.dumps(tab)}));\nreturn {{}};\n")
        except BrowserError:
            pass

    def shutdown(self) -> None:
        """Nothing to stop: every call is its own `ardia browse script` run."""


# --- CDP (any Chromium with a debug port), through Playwright in its own virtualenv -----------------------------------

def home() -> Path:
    env = os.environ.get("GENEALOGY_BROWSER_HOME")
    return Path(env) if env else Path.home() / ".local" / "share" / "genealogy-engine" / "browser"


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


class CdpBackend:
    """Runs workspace_browser_runner.py in the Playwright virtualenv and talks to it one JSON line per message. The
    runner attaches to the owner's browser at `endpoint` and opens only its own tabs."""

    def __init__(self, endpoint: str, popen: Callable[..., Any] = subprocess.Popen):
        self.endpoint, self.popen = endpoint, popen
        self.proc, self.seq, self.timer = None, 0, None

    def _start(self) -> None:
        py = _venv_python(home())
        if not py.exists():
            raise BrowserError(f"Playwright is not installed at {home()}; run `engine browser setup`")
        cmd = [str(py), "-I", str(Path(__file__).with_name("workspace_browser_runner.py"))]
        try:
            self.proc = self.popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, encoding="utf-8", bufsize=1)
        except OSError as exc:
            raise BrowserError(f"the browser runner did not start ({type(exc).__name__})") from exc
        self._send({"endpoint": self.endpoint})
        if not self._read().get("ready"):
            self.shutdown()
            raise BrowserError(f"could not attach to the browser at {self.endpoint}; is it running with "
                               "--remote-debugging-port?")

    def _send(self, msg: Dict[str, Any]) -> None:
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def _read(self) -> Dict[str, Any]:
        timer = threading.Timer(RUN_TIMEOUT, self.proc.kill)
        timer.start()
        try:
            for line in self.proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    return msg
        finally:
            timer.cancel()
        raise BrowserError("the browser runner ended without an answer (timed out or crashed)")

    def _call(self, op: str, **args: Any) -> Dict[str, Any]:
        if self.proc is None:
            self._start()
        self.seq += 1
        try:
            self._send({"id": self.seq, "op": op, **args})
            msg = self._read()
        except (OSError, ValueError) as exc:
            raise BrowserError(f"the browser runner failed ({type(exc).__name__})") from exc
        if msg.get("id") != self.seq:
            raise BrowserError("the browser runner answered out of order")
        return msg.get("result") if isinstance(msg.get("result"), dict) else {"error": str(msg.get("error", "no result"))}

    def open(self, url: str) -> Dict[str, Any]:
        return _page(self._call("open", url=url))

    def click_gate(self, tab: str, origin: str) -> Dict[str, Any]:
        return _page(self._call("click_gate", tab=tab, origin=origin, require=CLICK_GATE.pattern,
                                refuse=HUMAN_CHECK.pattern))

    def fetch(self, tab: str, path: str, origin: str) -> Dict[str, Any]:
        return _body(self._call("fetch", tab=tab, path=path, origin=origin))

    def close(self, tab: str) -> None:
        try:
            self._call("close", tab=tab)
        except BrowserError:
            pass
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
        self.proc = None


def backend_for(cfg: Dict[str, str]):
    return CdpBackend(cfg["endpoint"]) if cfg["backend"] == "cdp" else ArdiaBackend()


def setup(root: str, run: Callable[..., Any] = subprocess.run) -> Tuple[int, str]:
    """`engine browser setup`: install Playwright for the cdp backend (the ardia backend needs nothing)."""
    cfg, message = settings(root)
    if cfg is None:
        return 2, message
    if cfg["backend"] == "ardia":
        return 0, "browser setup: the ardia backend needs no setup; enable Ardia's Command Line plugin"
    venv = home()
    py = _venv_python(venv)
    uv = shutil.which("uv")
    steps = ([[uv, "venv", "--python", "3.12", str(venv)], [uv, "pip", "install", "--python", str(py), PLAYWRIGHT_PACKAGE]]
             if uv else [[sys.executable, "-m", "venv", str(venv)], [str(py), "-m", "pip", "install", PLAYWRIGHT_PACKAGE]])
    if py.exists():
        steps = steps[1:]
    for cmd in steps:
        if getattr(run(cmd), "returncode", 1) != 0:
            return 1, f"browser setup: {' '.join(cmd[:3])} ... failed"
    return 0, f"browser setup: Playwright is installed in {venv} (it attaches to your browser; it downloads none)"


def status(root: str, urlopen: Optional[Callable[..., Any]] = None) -> Tuple[int, Dict[str, Any], str]:
    """`engine browser status`: backend, reachability, user agent and tab count. Never tab URLs or titles."""
    cfg, message = settings(root)
    if cfg is None:
        return 2, {}, message
    out: Dict[str, Any] = {"backend": cfg["backend"]}
    if cfg["backend"] == "cdp":
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None   # the endpoint is loopback; never follow it anywhere else

        opener = urlopen or urllib.request.build_opener(_NoRedirect).open
        base = cfg["endpoint"].replace("ws://", "http://").rstrip("/")
        try:
            with opener(base + "/json/version", timeout=5) as r:
                version = json.loads(r.read().decode("utf-8"))
            with opener(base + "/json/list", timeout=5) as r:
                tabs = [t for t in json.loads(r.read().decode("utf-8")) if t.get("type") == "page"]
        except (OSError, ValueError) as exc:
            return 1, dict(out, reachable=False), f"no browser answers at {cfg['endpoint']} ({type(exc).__name__})"
        out.update(reachable=True, user_agent=version.get("User-Agent"), tabs=len(tabs),
                   playwright_installed=_venv_python(home()).exists())
        return 0, out, ""
    backend = ArdiaBackend()
    try:
        tabs = backend._script("return { tabs: (await listTabs()).filter(t => t.type === 'page').length };\n")
        version = subprocess.run([backend.binary, "--version"], capture_output=True, text=True, timeout=30)
    except (BrowserError, OSError, subprocess.SubprocessError) as exc:
        return 1, dict(out, reachable=False), str(exc)
    out.update(reachable=True, tabs=(tabs or {}).get("tabs"), cli_version=(version.stdout or "").strip()[:60])
    return 0, out, ""
