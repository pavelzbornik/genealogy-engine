"""Runs inside the Camoufox virtualenv (engine page setup); started by page_reader.subprocess_runner.

Protocol on stdin and stdout, one JSON object per line:
- the first stdin line is the config: url, wait (seconds), screenshot (path or null), proxy (URL or null), robots_agents;
- before each navigation (robots.txt, then the page) the runner prints {"turn": <url>} and reads {"go": true|false}
  back, so the engine takes the brake turn and checks for a stop right before the request;
- the last stdout line is {"result": {...}}: robots ("allowed"|"disallowed"|"unreachable"), stopped, final_url,
  status, title, text, html, hops (main-frame URLs the browser visited, redirects included), final_robots_ok,
  screenshot; or {"result": {"error": "..."}}.
It records nothing itself: page_reader decides about refusals and the brake. Standard library and camoufox only.
"""
import json
import re
import sys
import time
from urllib.parse import unquote, urlsplit, urlunsplit

# Bot checks: Cloudflare and Turnstile, and the interactive gate of the firewall in front of the Arkotheque portals
# ("Anti-scraping protection. Move the mouse ... to continue", titled "Checking your browser"). page_reader uses it too.
# SCRIPT_CHECK holds the checks of the French archive portals that run by script: the "Vérification de votre
# navigateur" page of the portals hosted by Naoned (AD69, AD73), and the page that
# sends the browser to /redirect_<token>/... on the Arkotheque portals.
SCRIPT_CHECK = (r"js_challenge_tries|v(?:é|&eacute;)rification de votre navigateur|requires JS enabled and cookies|"
                r"location\.href\s*=\s*[\"']/redirect_[^/\"']+/")
CHALLENGE = re.compile(r"just a moment|un instant|verifying you are human|verify you are human|making sure you.re not a bot|"
                       r"cf-turnstile|cf-browser-verification|challenges\.cloudflare\.com|anti-scraping protection|"
                       r"checking your browser|" + SCRIPT_CHECK, re.I)


# --- robots.txt (RFC 9309): groups by product token, longest match wins, Allow wins a tie, * and $ patterns ----------
def parse_robots(body):
    groups, cur, in_agents = [], None, False
    for raw in body.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (x.strip() for x in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if not in_agents:
                cur = {"agents": [], "rules": []}
                groups.append(cur)
            cur["agents"].append(value.lower())
            in_agents = True
        elif key in ("allow", "disallow"):
            in_agents = False
            if cur is not None and value:
                cur["rules"].append((key == "allow", value))
        else:
            in_agents = False
    return groups


_UNRESERVED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def normalize(text):
    """RFC 9309 comparison form: percent-encoded unreserved characters decoded, other escapes upper-cased, and
    non-ASCII characters percent-encoded as UTF-8. Encoded reserved characters (such as %2F) stay encoded."""
    def unescape(m):
        ch = chr(int(m.group(1), 16))
        return ch if ch in _UNRESERVED else "%" + m.group(1).upper()
    text = re.sub(r"%([0-9A-Fa-f]{2})", unescape, text)
    return "".join(c if ord(c) < 128 else "".join(f"%{b:02X}" for b in c.encode("utf-8")) for c in text)


def _matches(pattern, path):
    """`pattern` and `path` are both in normalized form."""
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.match(regex + ("$" if anchored else ""), path) is not None


def robots_allows(groups, agent, url):
    """True when the rules for `agent` (its own groups, else the * groups) allow the URL's path and query."""
    p = urlsplit(url)
    path = normalize((p.path or "/") + (f"?{p.query}" if p.query else ""))
    agent = agent.lower()
    chosen = [g for g in groups if agent in g["agents"]] or [g for g in groups if "*" in g["agents"]]
    best = None
    for allow, pattern in ((a, normalize(p)) for g in chosen for a, p in g["rules"]):
        if _matches(pattern, path):   # precedence by the normalized length too
            length = len(pattern)
            if best is None or length > best[0] or (length == best[0] and allow):
                best = (length, allow)
    return True if best is None else best[1]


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


def _turn(url):
    print(json.dumps({"turn": url}), flush=True)
    reply = sys.stdin.readline()
    return bool(reply and json.loads(reply).get("go"))


def _wait_clear(page, wait):
    end = time.time() + wait
    while time.time() < end:
        if not CHALLENGE.search(page.title()) and len(page.inner_text("body")) > 0:
            return
        page.wait_for_timeout(2000)


def _robots(page, url, wait):
    """(verdict, parsed groups, robots.txt text). A bot check in front of robots.txt is waited out, not taken for a 4xx."""
    p = urlsplit(url)
    robots_url = urlunsplit((p.scheme, p.netloc, "/robots.txt", "", ""))
    if not _turn(robots_url):
        return "stopped", [], ""
    try:
        resp = page.goto(robots_url, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        return "unreachable", [], ""
    status = resp.status if resp is not None else 0
    body = ""
    try:
        body = resp.text() if resp is not None else ""
    except Exception:
        pass
    if CHALLENGE.search(body[:20000]) or CHALLENGE.search(page.title()):
        _wait_clear(page, wait)
        if CHALLENGE.search(page.title()) or CHALLENGE.search(page.content()[:20000]):
            return "unreachable", [], ""
        status, body = 200, page.inner_text("body")
    if status >= 500 or status == 0:
        return "unreachable", [], ""
    if status >= 400:
        return "allowed", [], ""   # RFC 9309: no robots.txt (4xx) means no rules
    return "parsed", parse_robots(body), body


def main():
    config = json.loads(sys.stdin.readline())
    from camoufox.sync_api import Camoufox

    url, wait = config["url"], float(config.get("wait") or 30)
    agents = config.get("robots_agents") or ["*"]
    proxy = _proxy(config.get("proxy"))
    opts = {"headless": False, "humanize": True, "os": "linux"}
    if proxy:
        opts.update(proxy=proxy, geoip=True)
    with Camoufox(**opts) as browser:
        page = browser.new_page()
        if config.get("ignore_robots"):   # the user confirmed reading this site despite its robots.txt
            verdict, groups, robots_body = "allowed", [], ""
        else:
            verdict, groups, robots_body = _robots(page, url, wait)
        if verdict == "stopped":
            return {"stopped": True}
        if verdict == "unreachable":
            return {"robots": "unreachable"}
        if not all(robots_allows(groups, a, url) for a in agents):
            return {"robots": "disallowed"}
        hops, last = [], {}   # main-frame documents, redirects included; the latest status (a cleared check reloads)

        def on_request(r):
            try:
                if r.is_navigation_request() and r.frame == page.main_frame:
                    hops.append(r.url)
            except Exception:
                pass

        def on_response(r):
            try:
                if r.request.is_navigation_request() and r.frame == page.main_frame:
                    last["status"] = r.status
            except Exception:
                pass
        page.on("request", on_request)
        page.on("response", on_response)
        if not _turn(url):
            return {"stopped": True}
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        end = time.time() + wait
        while time.time() < end:
            if not CHALLENGE.search(page.title()) and len(page.inner_text("body")) > 500:
                break
            page.wait_for_timeout(2000)
        page.wait_for_timeout(1000)
        final = page.url
        host = urlsplit(url).hostname
        # only this host's robots.txt is known: page_reader discards a page that left the host
        visited = [h for h in hops + [final] if urlsplit(h).hostname == host]
        out = {"robots": "allowed", "final_url": final, "status": last.get("status", resp.status if resp is not None else None),
               "title": page.title(), "text": page.inner_text("body"), "html": page.content(), "hops": hops,
               "hops_robots_ok": all(robots_allows(groups, a, h) for h in visited for a in agents),
               "robots_body": robots_body}   # for judging a solver's page on the same host
        if config.get("screenshot"):
            page.screenshot(path=config["screenshot"], full_page=True)
            out["screenshot"] = config["screenshot"]
    return out


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:   # one JSON line either way, without the config (it may hold proxy credentials)
        result = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    print(json.dumps({"result": result}, ensure_ascii=False), flush=True)
