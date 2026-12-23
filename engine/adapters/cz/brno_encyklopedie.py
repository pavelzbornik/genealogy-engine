#!/usr/bin/env python3
"""Encyclopedia of the History of Brno (encyklopedie.brna.cz) without a browser.

Ported from rodokmen-skill #121. Routed through brake.py.

Usage:
  brno_encyklopedie.py search|hledat "query"
  brno_encyklopedie.py detail <url|type:id>   (e.g. osobnosti:15)
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.append(os.path.normpath(os.path.join(_HERE, "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402,F401

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://encyklopedie.brna.cz/home-mmb/"
TYPES = {
    "profil-osobnosti": "person", "profil-lokality": "locality", "profil-spolku": "society",
    "profil-ulice": "street", "profil-objektu": "object", "profil-stavby": "building",
    "profil-skoly": "school", "profil-udalosti": "event",
}
SHORT = {
    "osobnosti": "profil-osobnosti", "lokality": "profil-lokality", "spolku": "profil-spolku",
    "ulice": "profil-ulice", "objektu": "profil-objektu", "stavby": "profil-stavby",
    "skoly": "profil-skoly", "udalosti": "profil-udalosti",
}


def get(url: str) -> str:
    err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (genealogy-engine)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except OSError as e:
            err = e
            if getattr(e, "code", 0) in (403, 404):
                break
            time.sleep(2 * (attempt + 1))
    sys.exit(f"encyklopedie.brna.cz did not respond ({type(err).__name__}: {str(err)[:100]}).")


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")).strip()


def parse_search_html(h: str) -> list[tuple[str, str, str, str]]:
    out = []
    for acc, item_id, name, desc in re.findall(
        r'<a href="\?acc=([a-z-]+)&load=(\d+)#generator" title="[^"]*">(.*?)</a>\s*<p>(.*?)</p>', h, re.S
    ):
        desc = re.sub(r"\(\(([^|)]*)\|?[^)]*\)\)", r"\1", clean_text(desc))
        desc = re.sub(r"\[\[([^\]]*)\]\]", r"\1", desc)
        out.append((TYPES.get(acc, acc), clean_text(name), desc[:200], f"{BASE}?acc={acc}&load={item_id}"))
    return out


def search(query: str) -> list[tuple[str, str, str, str]]:
    page = get(BASE + "?" + urllib.parse.urlencode({"q": query, "json": "search-v2"}))
    try:
        h = json.loads(page)["html"]["search-results"]
    except (ValueError, KeyError):
        sys.exit("encyklopedie.brna.cz returned an unexpected response.")
    rows = parse_search_html(h)
    for row in rows:
        print(" | ".join(row))
    if not rows:
        print("No matches found.", file=sys.stderr)
    return rows


def detail(arg: str):
    m = re.fullmatch(r"([a-z]+):(\d+)", arg)
    if m and m.group(1) in SHORT:
        url = f"{BASE}?acc={SHORT[m.group(1)]}&load={m.group(2)}"
    else:
        q = urllib.parse.urlsplit(arg)
        par = urllib.parse.parse_qs(q.query)
        if q.hostname != "encyklopedie.brna.cz" or not re.fullmatch(r"profil-[a-z]+", (par.get("acc") or [""])[0]) \
                or not re.fullmatch(r"\d+", (par.get("load") or [""])[0]):
            sys.exit("Pass a URL from `search` or type:id (e.g. osobnosti:15).")
        url = f"{BASE}?acc={par['acc'][0]}&load={par['load'][0]}"
    page = get(url)
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    h1 = re.search(r"<title>(.*?)</title>", page, re.S)
    s = clean_text(t)
    i = s.rfind(" Vyhledat ")
    s = s[i + len(" Vyhledat "):] if i >= 0 else s
    for stop in (" Facebook", " Přidat komentář", " Další projekty"):
        k = s.find(stop, 200)
        if k > 0:
            s = s[:k]
    print((clean_text(h1.group(1)) if h1 else "") + "\n" + s[:6000])
    print(f"Link: {url}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 2 and a[0] in ("search", "hledat") and a[1].strip():
        search(a[1])
    elif len(a) == 2 and a[0] == "detail":
        detail(a[1])
    else:
        sys.exit(__doc__)
