"""Runs inside the Camoufox virtualenv (engine page setup); started by page_reader.subprocess_runner.

Reads a JSON config on stdin: url, wait (seconds), screenshot (path or null), html, proxy (URL or null),
robots_agents. Loads robots.txt first in the same browser, then the page, and prints one JSON line:
{"robots": "allowed"|"disallowed"|"unreachable", "final_url", "status", "title", "text", "html", "screenshot"}
or {"error": "..."}. It records nothing itself: page_reader decides about refusals and the brake.
Standard library and camoufox only, since it runs outside the engine's package.
"""
import json
import re
import sys
import time
import urllib.robotparser
from urllib.parse import unquote, urlsplit, urlunsplit

CHALLENGE = re.compile(r"just a moment|un instant|verifying you are human|verify you are human|making sure you.re not a bot|"
                       r"cf-turnstile|challenges\.cloudflare\.com", re.I)


def _proxy(url):
    """Playwright proxy settings from a proxy URL; the credentials go in their own fields."""
    if not url:
        return None
    p = urlsplit(url)
    server = urlunsplit((p.scheme, f"{p.hostname}:{p.port}" if p.port else p.hostname, "", "", ""))
    out = {"server": server}
    if p.username:
        out["username"] = unquote(p.username)
        out["password"] = unquote(p.password or "")
    return out


def _robots(page, url, agents):
    p = urlsplit(url)
    robots_url = urlunsplit((p.scheme, p.netloc, "/robots.txt", "", ""))
    try:
        resp = page.goto(robots_url, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        return "unreachable"
    status = resp.status if resp is not None else 0
    if status >= 500 or status == 0:
        return "unreachable"
    if status >= 400:
        return "allowed"   # RFC 9309: no robots.txt (4xx) means no rules
    try:
        body = resp.text()
    except Exception:
        body = ""
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(body.splitlines())
    return "allowed" if all(rp.can_fetch(a, url) for a in agents) else "disallowed"


def main():
    config = json.loads(sys.stdin.read())
    from camoufox.sync_api import Camoufox

    url, wait = config["url"], float(config.get("wait") or 30)
    proxy = _proxy(config.get("proxy"))
    opts = {"headless": False, "humanize": True, "os": "linux"}
    if proxy:
        opts.update(proxy=proxy, geoip=True)
    with Camoufox(**opts) as browser:
        page = browser.new_page()
        robots = _robots(page, url, config.get("robots_agents") or ["*"])
        if robots != "allowed":
            print(json.dumps({"robots": robots}))
            return
        time.sleep(float(config.get("gap") or 0))
        last = {}   # the latest main-frame document response: a bot check that clears reloads the page

        def on_response(r):
            try:
                if r.request.is_navigation_request() and r.frame == page.main_frame:
                    last["status"] = r.status
            except Exception:
                pass
        page.on("response", on_response)
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        end = time.time() + wait
        while time.time() < end:
            if not CHALLENGE.search(page.title()) and len(page.inner_text("body")) > 500:
                break
            page.wait_for_timeout(2000)
        page.wait_for_timeout(1000)
        out = {"robots": "allowed", "final_url": page.url, "status": last.get("status", resp.status if resp is not None else None),
               "title": page.title(), "text": page.inner_text("body"), "html": page.content()}
        if config.get("screenshot"):
            page.screenshot(path=config["screenshot"], full_page=True)
            out["screenshot"] = config["screenshot"]
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:   # one JSON line either way, without the config (it may hold proxy credentials)
        print(json.dumps({"error": f"{type(exc).__name__}: {str(exc)[:300]}"}))
