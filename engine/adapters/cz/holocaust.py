#!/usr/bin/env python3
"""Holocaust.cz victim database (Terezín Initiative) without a browser.

Ported from rodokmen-skill #123 (`obeti.py`). Routed through brake.py and gated by consent.py (exit 4
until the user explicitly accepts the portal's terms of use in an interactive terminal).

Usage:
  holocaust.py consent|souhlas
  holocaust.py search|hledat [--surname P] [--given J] [--residence B] [--birth-place M] [--year R] [--pages N]
  holocaust.py detail <url|id-slug>
"""
from __future__ import annotations

import html
import http.cookiejar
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
import consent  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://www.holocaust.cz/databaze-obeti/"
CONSENT_KEY = "holocaust_cz"
CONSENT_PORTAL = "Database of Victims (holocaust.cz)"
CONSENT_CMD = "python3 -I engine/adapters/cz/holocaust.py consent"
CONSENT_TERMS = (
    "The Database of Victims of Nazi Persecution contains sensitive personal data on Jews deported from "
    "the Bohemian lands, prisoners of the Terezín ghetto, and Roma/Sinti victims. By entering, the user "
    "acknowledges personal responsibility for respectful handling of all materials."
)
CONSENT_URL = "https://www.holocaust.cz/databaze-obeti/help/"

_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
_op.addheaders = [("User-Agent", "Mozilla/5.0 (genealogy-engine)")]


def get(url: str, data: dict | None = None) -> str:
    err = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode("utf-8") if data else None)
            with _op.open(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except OSError as e:
            err = e
            if getattr(e, "code", 0) in (403, 404):
                break
            time.sleep(2 * (attempt + 1))
    sys.exit(f"holocaust.cz did not respond ({type(err).__name__}: {str(err)[:100]}).")


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")).strip()


def parse_results(page: str) -> list[tuple[str, str, str]]:
    out = []
    for block in re.findall(r'<div class="victims-wrapper">(.*?)</div>', page, re.S):
        m = re.search(r'<p>\s*<a href="([^"]+)">(.*?)</a>(.*?)</p>', block, re.S)
        if m:
            rest = [clean_text(x) for x in re.split(r"<br\s*/?>", m.group(3)) if clean_text(x)]
            out.append((clean_text(m.group(2)), " | ".join(rest), m.group(1)))
    return out


def search(fields: dict, pages: int = 3):
    page = get(
        BASE,
        {
            "searchFirstname": fields.get("given", ""),
            "searchSurname": fields.get("surname", ""),
            "searchPlaceLast": fields.get("residence", ""),
            "searchPlaceBirth": fields.get("birth_place", ""),
            "searchDateBirthDay": "0",
            "searchDateBirthMonth": "0",
            "searchDateBirthYear": fields.get("year", ""),
            "searchTransport": "",
            "searchSubmit": "Vyhledat v databázi",
        },
    )
    total_m = re.search(r"Celkem nalezeno: ([\d\s\xa0]+)", page)
    rows = []
    for p in range(1, pages + 1):
        for r in parse_results(page):
            print(" | ".join(r))
            rows.append(r)
        nxt = re.search(r'<a href="(https://www\.holocaust\.cz/databaze-obeti/strana/\d+/)">další</a>', page)
        if not nxt or p == pages:
            break
        page = get(nxt.group(1))
        time.sleep(0.5)
    if not total_m:
        print("Portal returned no results block (form may have changed).", file=sys.stderr)
    elif not rows:
        print("No matches found.", file=sys.stderr)
    return rows


def detail(arg: str):
    if not arg.startswith("http") and not re.fullmatch(r"[0-9a-z-]+", arg):
        sys.exit("Pass a holocaust.cz victim URL or slug (e.g. 111149-anna-neumannova).")
    url = arg if arg.startswith("http") else f"{BASE}obet/{arg}/"
    if not url.startswith(BASE):
        sys.exit("URL must point to holocaust.cz/databaze-obeti/.")
    page = get(url)
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    w = re.search(r'<div class="wrapper">.*?<p>(.*?)</p>', page, re.S)
    if not h1 or not w:
        sys.exit("Victim record not found.")
    print(clean_text(h1.group(1)))
    for line in re.split(r"<br\s*/?>", w.group(1)):
        if clean_text(line):
            print("  " + clean_text(line))
    for href, title in re.findall(r'<div class="victim-documents">\s*<a href="([^"]+)">.*?<span>(.*?)</span>', page, re.S):
        print(f"  document: {clean_text(title)} | {href}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] in ("consent", "souhlas") and len(a) == 1:
        consent.confirm_consent(CONSENT_KEY, CONSENT_PORTAL, CONSENT_TERMS, CONSENT_URL, CONSENT_CMD)
        sys.exit(0)
    if a[0] in ("search", "hledat", "detail"):
        consent.require_consent(CONSENT_KEY, CONSENT_PORTAL, CONSENT_TERMS, CONSENT_CMD)
    if a[0] in ("search", "hledat"):
        fields, pages, i = {}, 3, 1
        keys = {
            "--surname": "surname", "--prijmeni": "surname",
            "--given": "given", "--jmeno": "given",
            "--residence": "residence", "--bydliste": "residence",
            "--birth-place": "birth_place", "--misto-narozeni": "birth_place",
            "--year": "year", "--rok": "year",
        }
        while i < len(a):
            if a[i] in ("--pages", "--stran") and i + 1 < len(a) and a[i + 1].isdigit():
                pages, i = max(1, int(a[i + 1])), i + 2
            elif a[i] in keys and i + 1 < len(a):
                fields[keys[a[i]]], i = a[i + 1], i + 2
            else:
                sys.exit(__doc__)
        if not fields:
            sys.exit("Provide at least --surname, --given, --residence, or --birth-place.")
        if "year" in fields and not re.fullmatch(r"\d{4}", fields["year"]):
            sys.exit("--year requires a 4-digit birth year.")
        search(fields, pages)
    elif a[0] == "detail" and len(a) == 2:
        detail(a[1])
    else:
        sys.exit(__doc__)
