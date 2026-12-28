#!/usr/bin/env python3
"""Arolsen Archives (collections.arolsen-archives.org): Nazi persecution victims, forced labor, displaced persons.

Ported from rodokmen-skill #124. Routed through brake.py and gated by consent.py (exit 4 until the user
explicitly accepts the portal's terms of use in an interactive terminal).

Usage:
  arolsen.py consent|souhlas
  arolsen.py search|hledat "Surname Given [year]" [--birth-place X] [--maiden X] [--number N]
             [--nationality X] [--religion X] [--max N] [--offset N] [--detail] [--lang en|de]
  arolsen.py card|karta <id> <output.jpg>
"""
from __future__ import annotations

import http.client
import http.cookiejar
import json
import os
import random
import re
import string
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

CONSENT_KEY = "arolsen"
CONSENT_PORTAL = "Arolsen Archives (Online Archive)"
CONSENT_CMD = "python3 -I engine/adapters/cz/arolsen.py consent"
CONSENT_TERMS = (
    "Welcome to the Online Archive of the Arolsen Archives! This portal on persons persecuted by the "
    "National Socialists includes sensitive personal data on identified or identifiable persons. "
    "As a user of this portal, you are obliged to observe applicable data protection law and respect "
    "the legitimate concerns of third parties or victims."
)
CONSENT_URL = "https://arolsen-archives.org/en/materials/terms-of-use/"

API = "https://collections-server.arolsen-archives.org/ITS-WS.asmx/"
WEB = "https://collections.arolsen-archives.org/"
_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
_op.addheaders = [("User-Agent", "Mozilla/5.0 (genealogy-engine)")]

DETAIL_FIELDS = {
    "Father": "father", "Mother": "mother", "Religion": "religion", "Nationality": "nationality",
    "Occupaton": "occupation", "Place_of_incarceration": "incarceration", "Date_of_decease": "death",
    "Last_residence": "last_residence", "Last_residence_town": "town", "Last_residence_street": "street",
    "Last_residence_house_number": "house_no",
}


def post(method: str, data: dict):
    err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                API + method,
                data=json.dumps(data).encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8", "Origin": WEB.rstrip("/"), "Referer": WEB},
            )
            with _op.open(req, timeout=90) as r:
                return json.load(r)["d"]
        except (OSError, ValueError, KeyError) as e:
            err = e
            if getattr(e, "code", 0) in (400, 403, 404):
                break
            time.sleep(3 * (attempt + 1))
    sys.exit(f"Arolsen did not answer properly ({type(err).__name__}: {str(err)[:100]}).")


def format_date(s: str | None) -> str:
    m = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4})", s or "")
    return f"{int(m.group(2))}. {int(m.group(1))}. {m.group(3)}" if m else (s or "")


def resolve_tag(uid: str, lang: str, typ: str, value: str):
    tags = post("GetTagList", {"uniqueId": uid, "lang": lang, "type": typ, "filter": {}, "top": "", "orderBy": "t1.value", "filterType": "person"})
    matches = [t for t in tags if (t.get("desc") or "").strip().lower() == value.strip().lower()]
    if not matches:
        sample = ", ".join(f"{t['desc']} ({t['count']})" for t in tags[:25])
        sys.exit(f"Value {value!r} not in filter. Available: {sample}")
    return matches[0]["id"]


def search(query: str, maxn: int = 40, lang: str = "en", filters: dict | None = None, offset: int = 0, detail: bool = False):
    filters = filters or {}
    uid = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(20))
    post("BuildQueryGlobalForAngular", {"uniqueId": uid, "lang": lang, "archiveIds": [], "strSearch": query, "synSearch": True})
    used_filter = False
    grid = [
        {"Field": field, "Operator": op, "Value": filters[k]}
        for k, (field, op) in {"birth_place": ("PlaceBirth", "contains"), "maiden": ("MaidenName", "contains"), "number": ("PrisonerNumber", "eq")}.items()
        if k in filters
    ]
    if grid:
        post("BuildGridFilter", {"uniqueId": uid, "lang": lang, "type": "person", "filter": {"Operator": "and", "Field": "", "Filters": grid, "Value": ""}})
        used_filter = True
    cb = {}
    for key, typ in (("nationality", "per_nationality"), ("religion", "per_religion")):
        if key in filters:
            cb[typ] = [resolve_tag(uid, lang, typ, filters[key])]
    if cb:
        post("BuildFilter", {"uniqueId": uid, "lang": lang, "searchType": "person", "filter": cb})
        used_filter = True
    total = post("GetCount", {"uniqueId": uid, "lang": lang, "searchType": "person", "useFilter": used_filter})
    rows = post("GetPersonList", {"uniqueId": uid, "lang": lang, "rowNum": offset, "orderBy": "LastName", "orderType": "asc"})
    for r in rows[:maxn]:
        print(" | ".join([
            str(r["ObjId"]), r.get("LastName") or "-", r.get("FirstName") or "-", r.get("MaidenName") or "-",
            format_date(r.get("Dob")) or "-", r.get("PlaceBirth") or "-", r.get("PrisonerNumber") or "-",
            r.get("Nationality") or "-", (r.get("Signature") or "")[:70], f"{WEB}{lang}/document/{r['ObjId']}",
        ]))
        if detail:
            extra = [
                f"{DETAIL_FIELDS[k]}: {format_date(v) if k == 'Date_of_decease' else v}"
                for k, v in r.items() if k in DETAIL_FIELDS and v not in ("", None)
            ]
            if extra:
                print("    " + "; ".join(extra))
    if not rows:
        print("No matches found." if not offset else "No more records past this offset.", file=sys.stderr)
    else:
        if len(rows) > maxn:
            print(f"... loaded {len(rows)} of {total} records, showing {maxn} (--max to show more)", file=sys.stderr)
        try:
            more = int(re.sub(r"\D", "", str(total)) or 0) > offset + len(rows)
        except ValueError:
            more = False
        if more:
            print(f"... total {total} records, loaded {len(rows)} (from {offset}); next batch: --offset {offset + len(rows)}", file=sys.stderr)
    return rows


def fetch_image(url: str):
    """Fetch a card image as bytes (20 s socket timeout per attempt, up to 2 attempts with a 3 s pause), or None."""
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"Referer": WEB, "User-Agent": "Mozilla/5.0 (genealogy-engine)"})
            with _op.open(req, timeout=20) as r:
                if urllib.parse.urlsplit(r.geturl()).hostname != "collections-server.arolsen-archives.org":
                    sys.exit(f"Redirected to unexpected host: {r.geturl()[:80]}")
                if not (r.headers.get("Content-Type") or "").startswith("image/"):
                    sys.exit(f"Server did not return an image ({r.headers.get('Content-Type')}).")
                return r.read()
        except (OSError, http.client.HTTPException) as e:
            if getattr(e, "code", 0) in (403, 404, 429):
                sys.exit(f"Arolsen refused the image (HTTP {e.code}). Do not retry; open the link in the browser.")
            time.sleep(3 * (1 - attempt))
    return None


def download_card(objid: str, out: str):
    if not objid.isdigit():
        sys.exit("id must be a numeric ObjId from `search`.")
    images = post("GetFileByObj", {"objId": int(objid), "lang": "en"})
    if not images:
        sys.exit("No card image attached to this record.")
    base, ext = os.path.splitext(out)
    missing = []
    for idx, img in enumerate(images, 1):
        url = (img.get("image") or "").replace("\\\\", "//").replace("\\", "/")
        if urllib.parse.urlsplit(url).hostname != "collections-server.arolsen-archives.org":
            sys.exit(f"Unexpected image host: {url[:80]}")
        dest = out if idx == 1 else f"{base}_{idx}{ext}"
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        data = fetch_image(url)
        if data is None:
            missing.append(idx)
            print(f"... page {idx} of {len(images)} could not be downloaded (portal did not respond)", flush=True)
            if len(missing) == 2:
                break
            continue
        with open(dest, "wb") as fh:
            fh.write(data)
        print(dest, "|", img.get("title", ""), "|", WEB + img.get("relatedLink", ""), flush=True)
        time.sleep(0.5)
    if missing:
        sys.exit("Card download is not complete (Arolsen has frequent outages; try later or open the link in the browser).")


if __name__ == "__main__":
    a = sys.argv[1:]
    maxn, lang, offset, detail, filters = 40, "en", 0, False, {}
    for flag in ("--detail", "--podrobne"):
        if flag in a:
            a.remove(flag)
            detail = True
    FILTER_MAP = {
        "--birth-place": "birth_place", "--misto-narozeni": "birth_place",
        "--maiden": "maiden", "--rodne": "maiden",
        "--number": "number", "--cislo": "number",
        "--nationality": "nationality", "--narodnost": "nationality",
        "--religion": "religion", "--vyznani": "religion",
    }
    for opt in ("--max", "--offset", "--od", "--lang", "--jazyk", *FILTER_MAP):
        if opt in a:
            i = a.index(opt)
            if (
                i + 1 >= len(a)
                or a[i + 1].startswith("--")
                or not a[i + 1].strip()
                or (opt in ("--max", "--offset", "--od") and not (a[i + 1].isascii() and a[i + 1].isdigit()))
                or (opt == "--max" and int(a[i + 1]) < 1)
                or (opt in ("--lang", "--jazyk") and a[i + 1] not in ("en", "de"))
            ):
                sys.exit(f"{opt}: missing or invalid value (--max positive int, --offset int, --lang en|de, filters non-empty text).")
            val = a[i + 1]
            if opt == "--max":
                maxn = int(val)
            elif opt in ("--offset", "--od"):
                offset = int(val)
            elif opt in ("--lang", "--jazyk"):
                lang = val
            else:
                filters[FILTER_MAP[opt]] = val
            del a[i:i + 2]
    if not a:
        sys.exit(__doc__)
    if a[0] in ("consent", "souhlas") and len(a) == 1:
        consent.confirm_consent(CONSENT_KEY, CONSENT_PORTAL, CONSENT_TERMS, CONSENT_URL, CONSENT_CMD)
    elif a[0] in ("search", "hledat") and len(a) == 2 and a[1].strip():
        consent.require_consent(CONSENT_KEY, CONSENT_PORTAL, CONSENT_TERMS, CONSENT_CMD)
        search(a[1], maxn, lang, filters, offset, detail)
    elif a[0] in ("card", "karta") and len(a) == 3:
        consent.require_consent(CONSENT_KEY, CONSENT_PORTAL, CONSENT_TERMS, CONSENT_CMD)
        download_card(a[1], a[2])
    else:
        sys.exit(__doc__)
