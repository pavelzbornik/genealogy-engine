#!/usr/bin/env python3
"""Graves on cintoriny.sk (Slovak and selected Czech cemeteries) without a browser.

Ported from rodokmen-skill #117. Routed through brake.py.

Usage:
  cintoriny.py search|hledat [--surname P] [--maiden R] [--given J] [--city O | --cemetery ID]
                             [--birth-from X] [--birth-to X] [--death-from X] [--death-to X] [--pages N]
  cintoriny.py grave|hrob <cemetery:grave | url> [--photo path.jpg]
  cintoriny.py cemeteries|hrbitovy "City"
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

BASE = "https://www.cintoriny.sk"
FIELD_MAP = {
    "--surname": "surname", "--prijmeni": "surname",
    "--maiden": "maidenSurname", "--rodne": "maidenSurname",
    "--given": "name", "--jmeno": "name",
    "--city": "city", "--obec": "city",
    "--cemetery": "cemeteryId", "--hrbitov": "cemeteryId",
    "--birth-from": "birthDateFrom", "--narozeni-od": "birthDateFrom",
    "--birth-to": "birthDateTo", "--narozeni-do": "birthDateTo",
    "--death-from": "deathDateFrom", "--umrti-od": "deathDateFrom",
    "--death-to": "deathDateTo", "--umrti-do": "deathDateTo",
}


def get(path: str, data: dict | None = None, binary: bool = False):
    err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                BASE + path,
                data=urllib.parse.urlencode(data).encode("utf-8") if data is not None else None,
                headers={"User-Agent": "Mozilla/5.0 (genealogy-engine)"},
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
                return b if binary else b.decode("utf-8", "replace")
        except OSError as e:
            err = e
            if getattr(e, "code", 0) in (403, 404):
                break
            time.sleep(2 * (attempt + 1))
    raise err


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")).strip()


def parse_date(s: str, is_end: bool) -> str:
    s = s.strip()
    if re.fullmatch(r"\d{4}", s):
        return s + ("-12-31" if is_end else "-01-01")
    m = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    sys.exit(f"Cannot parse date {s!r} — use YYYY or DD.MM.YYYY.")


def search(fields: dict, pages: int = 2) -> list[str]:
    if not any(fields.get(k) for k in ("surname", "maidenSurname", "name")):
        sys.exit("Provide at least --surname, --maiden, or --given.")
    cems: dict[str, tuple[str, str | None]] = {}
    city, total, nxt, rows = None, None, {}, []
    for p in range(pages):
        h = get("/api/htmlSearch.php", {**fields, **nxt})
        city = city if p == 0 else None
        if total is None:
            m = re.search(r"Počet záznamov:\s*(\d+)", h)
            if not m:
                sys.exit("cintoriny.sk returned an unexpected response.")
            total = int(m.group(1))
        for m in re.finditer(
            r"<div>Obec/mesto:\s*([^<]*)</div>|Cintorín:\s*<a data-cemetery-id=\"(\d+)\">([^<]*)</a>"
            r"|<a data-grave-id=\"(\d+)\" data-deceased-id=\"\d+\">(.*?)</a></div>((?:<div[^>]*>[^<]*</div>){0,3})",
            h,
            re.S,
        ):
            if m.group(1) is not None:
                city = clean_text(m.group(1))
            elif m.group(2):
                cems[m.group(2)] = (clean_text(m.group(3)), city)
            else:
                hid, name = m.group(4), clean_text(m.group(5))
                cells = [clean_text(x) for x in re.findall(r"<div[^>]*>(.*?)</div>", m.group(6), re.S)]
                cells += [""] * (3 - len(cells))
                cid = str(int(hid) // 1_000_000)
                cname, ccity = cems.get(cid, ("?", None))
                born, died = cells[0].lstrip("* ").strip(), cells[1].lstrip("† ").strip()
                line = f"{name} | * {born} | † {died} | {cells[2]} | {cname}{f' ({ccity})' if ccity else ''} | grave {cid}:{hid}"
                print(line)
                rows.append(line)
        m = re.search(r'<div class="more-rows"([^>]*)>', h)
        if not m:
            break
        attrs = dict(re.findall(r'data-([a-z-]+)="([^"]*)"', m.group(1)))
        nxt = {"subsetFrom": attrs.get("from-id", ""), "shownSoFar": attrs.get("shown-so-far", "")}
    if not rows:
        print("No matches found.", file=sys.stderr)
    return rows


def _card_field(h: str, name: str) -> str:
    m = re.search(rf'id="karta-{name}" value="([^"]*)"', h)
    return html.unescape(m.group(1)).strip() if m else ""


def grave(arg: str, photo: str | None = None):
    m = re.fullmatch(r"(\d+):(\d+)", arg.strip())
    if m:
        cid, hid = m.groups()
    else:
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(arg).query)
        hid, cid = (q.get("hrobId") or [""])[0], (q.get("cintorinId") or [""])[0]
        if not (re.fullmatch(r"\d+", hid) and re.fullmatch(r"\d+", cid)):
            sys.exit("Pass cemetery:grave (e.g. 68:68002334) or a cintoriny.sk grave URL.")
    h = get("/api/htmlGetCard.php", {"cId": cid, "hId": hid})
    if "zosnuly-zoznam" not in h:
        sys.exit("Could not load grave card.")
    hdr = dict((k, clean_text(v)) for k, v in re.findall(r'<div class="col[^"]*">(Sektor|Rad|Špecifikácia|Typ):\s*<span>(.*?)</span>', h))
    num = re.search(r'grave-numbers">.*?<span>Číslo:\s*</span>(.*?)</div>', h, re.S)
    print(f"Grave {cid}:{hid} — sector {hdr.get('Sektor', '-')}, row {hdr.get('Rad', '-')}, no. {clean_text(num.group(1)) if num else '-'}")
    tb = re.search(r'<tbody id="zosnuly-zoznam">(.*?)</tbody>', h, re.S).group(1)
    for zid, surname, rest in re.findall(r'data-deceased-id="(\d+)">(.*?)</span></td>(.*?)</tr>', tb, re.S):
        cols = [clean_text(x) for x in re.findall(r"<td>(.*?)</td>", rest, re.S)]
        cols += [""] * (7 - len(cols))
        given, title, born, died, age, buried, place = cols[:7]
        d = get("/api/htmlGetDeceasedDetails.php", {"zId": zid})
        extra = [
            f"{lbl} {_card_field(d, f'zosnuly-{k}')}"
            for lbl, k in (("née", "rodnepriezvisko"), ("b. place", "miestonarodenia"), ("d. place", "miestoumrtia"))
            if _card_field(d, f"zosnuly-{k}")
        ]
        full = " ".join(x for x in (title, given, clean_text(surname)) if x)
        print(f"- {full} | * {born or '?'} | † {died or '?'} | age {age or '?'} | buried {buried or '?'}"
              + (f" ({place})" if place else "") + (" | " + ", ".join(extra) if extra else ""))
    if re.search(r"(?<!\d)01\.01\.\d{4}", tb):
        print("Note: 01.01. dates are often placeholders when only the year was known.")
    print(f"Link: {BASE}/src/index.php?hrobId={hid}&cintorinId={cid}")
    if photo:
        if "getPhoto.php" not in h:
            print("Grave has no photo.", file=sys.stderr)
            return
        b = get(f"/api/getPhoto.php?hId={hid}", binary=True)
        if not b.startswith(b"\xff\xd8"):
            print("Portal did not return a JPEG photo.", file=sys.stderr)
            return
        os.makedirs(os.path.dirname(os.path.abspath(photo)), exist_ok=True)
        with open(photo, "wb") as f:
            f.write(b)
        print(f"Saved photo: {photo}")


def cemeteries(city: str):
    h = get("/api/htmlCemeteryQuickSearch.php", {"city": city})
    rows = re.findall(r'data-cemetery-id="(\d+)"[^>]*>(.*?)</li>', h, re.S)
    if not rows:
        print("No cemeteries found.", file=sys.stderr)
    for cid, name in rows:
        print(f"{cid} | {clean_text(name)}")
    return rows


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 1 and a[0] in ("search", "hledat"):
        fields, pages, i = {}, 2, 1
        while i < len(a):
            if a[i] in ("--pages", "--stran") and i + 1 < len(a) and a[i + 1].isdigit():
                pages = max(1, int(a[i + 1]))
            elif a[i] in FIELD_MAP and i + 1 < len(a):
                k = FIELD_MAP[a[i]]
                fields[k] = parse_date(a[i + 1], k.endswith("To")) if "Date" in k else a[i + 1].strip()
            else:
                sys.exit(__doc__)
            i += 2
        search(fields, pages)
    elif len(a) in (2, 4) and a[0] in ("grave", "hrob") and (len(a) == 2 or a[2] in ("--photo", "--foto")):
        grave(a[1], a[3] if len(a) == 4 else None)
    elif len(a) == 2 and a[0] in ("cemeteries", "hrbitovy") and a[1].strip():
        cemeteries(a[1])
    else:
        sys.exit(__doc__)
