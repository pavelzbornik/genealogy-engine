#!/usr/bin/env python3
"""Czech war dead, graves and recent death notices, searched by name without a browser.

  python -I -X utf8 tools/death_sources.py war-dead "Novák Josef" [--pages 2]
  python -I -X utf8 tools/death_sources.py graves "Nováková Anna"
  python -I -X utf8 tools/death_sources.py grave 12345
  python -I -X utf8 tools/death_sources.py notices "Novák"

war-dead  Ministry of Defence register of war graves (evidencevh.mo.gov.cz): birth and death with places.
graves    Municipal cemeteries mapped on ceskehrbitovy.cz. The site answers with at most 15 names.
grave     Everyone in one grave, with the dates the municipality entered.
notices   Death notices (parte) on pohrebniradce.cz, mostly from autumn 2026 on.

Every command accepts --json. None of these is a register entry: use `prob`, never `doc`, and accept a match only on
more than the name (genealogy-core, graves-and-notices.md). Requests go through the shared brake.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

WAR = "https://evidencevh.mo.gov.cz/Evidence"
GRAVES = "https://www.ceskehrbitovy.cz/scripts"
NOTICES = "https://pohrebniradce.cz"
GRAVES_LIMIT = 15        # ceskehrbitovy.cz sends no more names and does not say that there are more
WAR_PAGE = 80            # the page size of the register's own web page
_WAR_INDEXES = ("LastGraveIndex", "LastForeignGraveIndex", "LastPersonIndex", "LastForeignPersonIndex")
_MARKS = {"born": "* ", "died": "† ", "age": "age "}
_WAR_KINDS = {2: "People", 3: "ForeignPeople"}


def _fetch(url: str, data: str | None = None) -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    common = os.path.normpath(os.path.join(here, "..", "common"))
    if common not in sys.path:
        sys.path.append(common)   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
    import slusne as brake  # noqa: F401 - the brake, imported by its old file name (issue #17)
    req = urllib.request.Request(url, data=data.encode("ascii") if data is not None else None,
                                 headers={"User-Agent": "Mozilla/5.0 (family history research)", "Accept-Language": "cs"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def _text(value) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def _name(value: str) -> str:
    name = " ".join(value.split())
    if len(name) < 3:
        raise ValueError("Enter at least 3 letters of the name.")
    return name


def _json(text: str, site: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Unexpected answer from {site}: not JSON.") from e


def war_dead(name: str, pages: int = 1) -> dict:
    """People in the war-grave register whose name contains `name` (maiden names are part of the name there)."""
    query = {"Query": _name(name), "People": "true", "ForeignPeople": "true", "Graves": "false",
             "ForeignGraves": "false", "sort": "", "pageSize": WAR_PAGE, "group": "", "filter": ""}
    results, total, indexes = {}, 0, {}
    for page in range(1, pages + 1):
        answer = _json(_fetch(WAR + "/Home/Select", urllib.parse.urlencode({**query, "page": page, **indexes})),
                       "evidencevh.mo.gov.cz")
        if not isinstance(answer, dict) or not isinstance(answer.get("Data"), list) or not isinstance(answer.get("Total"), int):
            raise ValueError("Unexpected answer from evidencevh.mo.gov.cz: the results are missing.")
        rows, total = answer["Data"], answer["Total"]
        for row in rows:
            try:
                item, url = dict(row["Item"]), f"{WAR}/{_WAR_KINDS[row['EntityType']]}/Detail/{row['Id']}"
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError("Unexpected answer from evidencevh.mo.gov.cz: a person cannot be read.") from e
            results[url] = {"name": _text(item.get("FullName")), "born": _text(item.get("DateOfBirth")),
                            "birth_place": _text(item.get("BirthLocation")), "died": _text(item.get("DateOfDeath")),
                            "death_place": _text(item.get("DeathLocation")), "cause": _text(item.get("CauseOfDeath")),
                            "url": url}
        if len(results) >= total or not rows:   # neighbouring pages can repeat a person
            break
        indexes = {key: rows[-1].get(key, 0) for key in _WAR_INDEXES}
    return {"total": total, "complete": len(results) >= total, "results": list(results.values())}


def graves(name: str) -> dict:
    """Graves whose buried person's name starts with `name` ("Surname" or "Surname Given")."""
    params = {"term": _name(name), "region": 0, "district": 0, "obec": 0, "hrbitov": 0}
    answer = _json(_fetch(f"{GRAVES}/search.php?{urllib.parse.urlencode(params)}"), "ceskehrbitovy.cz")
    if not isinstance(answer, list):
        raise ValueError("Unexpected answer from ceskehrbitovy.cz: the results are missing.")
    results = []
    for hit in answer:
        try:
            label, grave_id = hit["label"], hit["id_grave"]
        except (KeyError, TypeError) as e:
            raise ValueError("Unexpected answer from ceskehrbitovy.cz: a grave cannot be read.") from e
        person, _, place = _text(label).partition(", ")
        results.append({"name": person, "place": place, "grave_id": grave_id,
                        "url": _grave_url(grave_id) if grave_id else ""})   # 0: the site has no page for this grave
    return {"total": len(results), "complete": len(results) < GRAVES_LIMIT, "results": results}


def _grave_url(grave_id: int) -> str:
    return f"{GRAVES}/grave_detail_modal.php?grave_id={grave_id}"


def grave(grave_id: int) -> dict:
    page = _fetch(_grave_url(grave_id))
    if 'class="grave-detail"' not in page:
        raise ValueError(f"ceskehrbitovy.cz has no grave {grave_id}.")
    heading = [_text(m) for m in re.findall(r"<h3>(.*?)</h3>|<div class=\"grave-detail-subtitle\">(.*?)</div>", page, re.S)
               for m in m if _text(m)]
    people = []
    for block in re.findall(r'<article class="grave-detail-person">(.*?)</article>', page, re.S):
        dates = {_text(k): _text(v) for k, v in re.findall(r"<span>([^<]*)</span>\s*<strong>([^<]*)</strong>", block)}
        dates = {k: "" if v == "nezadáno" else v for k, v in dates.items()}
        person = re.search(r'grave-detail-person-name">(.*?)</div>', block, re.S)
        people.append({"name": _text(person.group(1)) if person else "", "born": dates.get("Narození", ""),
                       "died": dates.get("Úmrtí", "")})
    return {"grave": ", ".join(heading), "people": people, "url": _grave_url(grave_id)}


def notices(name: str) -> dict:
    """Death notices for a name or its stem ("Novák" also finds "Nováková"); accents do not matter."""
    page = _fetch(f"{NOTICES}/parte/hledat/?{urllib.parse.urlencode({'q': _name(name)})}")
    if "nebylo nalezeno žádné parte" in _text(page):
        return {"total": 0, "complete": True, "results": []}   # the page then shows the newest notices instead
    count = re.search(r'id="parte-list-heading"[^>]*>[^<]*:\s*(\d[\d\s]*?)\s*parte', html.unescape(page))
    cards = re.search(r'<ul class="parte-cards">(.*?)</ul>', page, re.S)
    if not count or not cards:
        raise ValueError("Unexpected answer from pohrebniradce.cz: the results are missing.")
    results = []
    for href, card in re.findall(r'<a href="(/parte/oznameni/[^"]+)"[^>]*>(.*?)</a>', cards.group(1), re.S):
        person = re.search(r'<h3 class="parte-card-name">(.*?)</h3>', card, re.S)
        # a card's other date is the funeral
        died = re.search(r'Zemřela?\s*</span>(?:\s*<span[^>]*></span>)?\s*<time datetime="(\d{4}-\d\d-\d\d)', card)
        age = re.search(r"ve věku (\d+)", _text(card))
        city = re.search(r'parte-card-city">(.*?)</p>', card, re.S)
        results.append({"name": _text(person.group(1)) if person else "", "died": died.group(1) if died else "",
                        "age": age.group(1) if age else "", "place": _text(city.group(1)) if city else "",
                        "url": NOTICES + href})
    if not results:
        raise ValueError("Unexpected answer from pohrebniradce.cz: the notices cannot be read.")
    total = int(re.sub(r"\s", "", count.group(1)))
    return {"total": total, "complete": len(results) >= total, "results": results}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, text in (("war-dead", "people in the register of war graves"), ("graves", "people in mapped cemeteries"),
                      ("notices", "recent death notices"), ("grave", "everyone in one grave")):
        p = sub.add_parser(cmd, help=text)
        if cmd == "grave":
            p.add_argument("grave_id", type=int, help="number after 'grave_id=' in a result of `graves`")
        else:
            p.add_argument("name", help="surname, or surname and given name")
        if cmd == "war-dead":
            p.add_argument("--pages", type=int, choices=range(1, 6), default=1, metavar="1-5",
                           help=f"pages of {WAR_PAGE} results to read (default 1)")
        p.add_argument("--json", action="store_true", help="output as JSON")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "grave":
            found = grave(a.grave_id)
        elif a.cmd == "war-dead":
            found = war_dead(a.name, a.pages)
        else:
            found = (graves if a.cmd == "graves" else notices)(a.name)
    except urllib.error.HTTPError as e:
        print(f"Error: the site returned HTTP {e.code}.", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(found, ensure_ascii=False, indent=2))
    elif a.cmd == "grave":
        print(f"Grave {a.grave_id}: {found['grave']}")
        for person in found["people"]:
            print(f"- {person['name']} | * {person['born'] or '?'} | † {person['died'] or '?'}")
        print(found["url"])
    else:
        print(f"Found {found['total']}, listed {len(found['results'])}.")
        for row in found["results"]:
            print("- " + " | ".join(_MARKS.get(k, "") + str(v) for k, v in row.items() if v and k != "grave_id"))
    if not found.get("complete", True):
        print("Warning: results may be missing. Search again with the given name, or read more --pages of war-dead.",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
