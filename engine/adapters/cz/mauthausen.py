#!/usr/bin/env python3
"""Raum der Namen (raumdernamen.mauthausen-memorial.org): deceased prisoners of Mauthausen & subcamps.

Ported from rodokmen-skill #122. Routed through brake.py.

Usage:
  mauthausen.py search|hledat "query" [--pages N]
"""
from __future__ import annotations

import html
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

BASE = "https://raumdernamen.mauthausen-memorial.org/"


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
    sys.exit(f"Mauthausen portal did not respond ({type(err).__name__}: {str(err)[:100]}).")


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")).strip()


def parse_entries(page: str) -> list[dict]:
    out = []
    for href, title, sub in re.findall(
        r'<div class="entry">.*?<h1><a href="([^"]+)">(.*?)</a></h1>\s*(?:<p class="subtext">(.*?)</p>)?',
        page,
        re.S,
    ):
        years_m = re.search(r'<span class="years">(.*?)</span>', title)
        name = clean_text(re.sub(r'<span class="years">.*?</span>', "", title))
        lines = [clean_text(x) for x in re.split(r"<br\s*/?>", sub or "") if clean_text(x)]
        born = next((r.replace("Geboren ", "") for r in lines if r.startswith("Geboren")), "-")
        died = next((r.replace("Gestorben ", "") for r in lines if r.startswith("Gestorben")), "-")
        out.append({
            "name": name,
            "years": clean_text(years_m.group(1)) if years_m else "-",
            "born": born,
            "died": died,
            "url": html.unescape(href),
        })
    return out


def search(query: str, pages: int = 2) -> list[dict]:
    q = urllib.parse.quote(query)
    seen, results = set(), []
    for p in range(1, pages + 1):
        page = get(f"{BASE}?txtFullSearch={q}&L=0&id=5&page={p}&count=20")
        entries = [e for e in parse_entries(page) if e["url"] not in seen]
        for e in entries:
            seen.add(e["url"])
            print(f"{e['name']} | {e['years']} | b. {e['born']} | d. {e['died']} | {e['url']}")
            results.append(e)
        if not entries:
            break
        time.sleep(0.7)
    if not results:
        print("No matches found.", file=sys.stderr)
    return results


if __name__ == "__main__":
    a = sys.argv[1:]
    pages = 2
    for flag in ("--pages", "--stran"):
        if flag in a:
            i = a.index(flag)
            if i + 1 >= len(a) or not (a[i + 1].isdigit() and int(a[i + 1]) >= 1):
                sys.exit(f"{flag} requires a positive integer.")
            pages = int(a[i + 1])
            del a[i:i + 2]
    if len(a) == 2 and a[0] in ("search", "hledat") and a[1].strip():
        search(a[1], pages)
    else:
        sys.exit(__doc__)
