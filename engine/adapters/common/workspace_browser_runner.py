"""Runner for the workspace browser's cdp backend, run in the Playwright virtualenv (`engine browser setup`).

Line protocol on stdin/stdout, one JSON object per line:
  in:  {"endpoint": "http://127.0.0.1:9222"}            then requests {"id": n, "op": ..., ...}
  out: {"ready": true} or {"ready": false, "error": ...}  then answers {"id": n, "result": {...}}
Ops: open(url), click_gate(tab), fetch(tab, path), close(tab). It attaches to the owner's running browser, opens only
its own tabs (tab ids are its own counters), and never starts, configures or closes the browser.
"""
from __future__ import annotations

import json
import sys

STATE_JS = "() => ({title: document.title, url: location.href, text: document.body ? document.body.innerText.slice(0, 3000) : ''})"
FETCH_JS = """async ([path, origin]) => {
  if (location.origin !== origin) return {error: 'the tab left the portal'};
  const target = new URL(path, origin);
  if (target.origin !== origin) return {error: 'not same-origin'};
  const r = await fetch(target.href, {credentials: 'same-origin', mode: 'same-origin', redirect: 'error'});
  const b = new Uint8Array(await r.arrayBuffer()); let s = '';
  for (let k = 0; k < b.length; k += 0x8000) s += String.fromCharCode.apply(null, b.subarray(k, k + 0x8000));
  return {status: r.status, type: r.headers.get('content-type') || '', size: b.length, b64: btoa(s)};
}"""


def _say(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
    import re
    from playwright.sync_api import sync_playwright

    try:
        cfg = json.loads(sys.stdin.readline())
    except ValueError:
        _say({"ready": False, "error": "no endpoint"})
        return
    with sync_playwright() as p:
        try:
            # Discover the websocket ourselves and check it is loopback before connecting (no redirects followed).
            import urllib.request
            from urllib.parse import urlsplit

            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *args, **kwargs):
                    return None

            with urllib.request.build_opener(NoRedirect).open(cfg["endpoint"] + "/json/version", timeout=10) as r:
                ws = json.loads(r.read().decode("utf-8")).get("webSocketDebuggerUrl", "")
            parts = urlsplit(ws)
            if parts.scheme != "ws" or parts.hostname not in ("127.0.0.1", "::1", "localhost") or "@" in parts.netloc:
                _say({"ready": False, "error": "the browser offered a non-loopback websocket"})
                return
            browser = p.chromium.connect_over_cdp(ws, timeout=30000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
        except Exception as exc:   # noqa: BLE001 - reported to the engine, which owns the message
            _say({"ready": False, "error": f"{type(exc).__name__}"})
            return
        _say({"ready": True})
        tabs, count = {}, 0

        def state(tab_id):
            return dict(tabs[tab_id].evaluate(STATE_JS), tab=tab_id)

        for line in sys.stdin:
            try:
                req = json.loads(line)
            except ValueError:
                continue
            rid, op = req.get("id"), req.get("op")
            try:
                if op == "open":
                    count += 1
                    tab_id = str(count)
                    page = context.new_page()
                    tabs[tab_id] = page
                    try:
                        page.goto(req["url"], wait_until="domcontentloaded", timeout=60000)
                    except Exception:   # noqa: BLE001 - a slow or interstitial page still gets reported
                        pass
                    page.wait_for_timeout(4000)
                    result = state(tab_id)
                elif op == "click_gate":
                    page = tabs[req["tab"]]
                    # Re-check the live page; a refusal returns the fresh state, so the engine still sees a block page.
                    now = dict(page.evaluate(STATE_JS), tab=req["tab"])
                    if page.evaluate("location.origin") != req.get("origin"):
                        _say({"id": rid, "result": dict(now, refused="the tab left the portal")})
                        continue
                    sample = f"{now.get('title', '')}\n{now.get('text', '')}"
                    if (not re.search(req.get("require") or "(?!)", sample, re.I | re.S)
                            or re.search(req.get("refuse") or "(?!)", sample, re.I)):
                        _say({"id": rid, "result": dict(now, refused="the page is no longer the click-to-continue gate")})
                        continue
                    try:
                        page.get_by_role("button", name=re.compile(r"^\s*(continue|continuer)\s*$", re.I)).first.click(timeout=10000)
                    except Exception:   # noqa: BLE001 - no button: the engine sees the gate still up
                        pass
                    page.wait_for_timeout(8000)
                    result = state(req["tab"])
                elif op == "fetch":
                    result = tabs[req["tab"]].evaluate(FETCH_JS, [req["path"], req.get("origin")])
                elif op == "close":
                    page = tabs.pop(req["tab"], None)
                    if page is not None:
                        page.close()
                    result = {}
                else:
                    result = {"error": f"unknown op {op!r}"}
            except Exception as exc:   # noqa: BLE001
                result = {"error": f"{op} failed ({type(exc).__name__})"}
            _say({"id": rid, "result": result})


if __name__ == "__main__":
    main()
