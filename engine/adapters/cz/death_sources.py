#!/usr/bin/env python3
"""Czech war dead, graves and recent death notices, searched by name without a browser.

  python -I -X utf8 tools/death_sources.py war-dead "Novák Josef" [--pages 2]
  python -I -X utf8 tools/death_sources.py graves "Nováková Anna"
  python -I -X utf8 tools/death_sources.py grave 12345
  python -I -X utf8 tools/death_sources.py notices "Novák"
  python -I -X utf8 tools/death_sources.py prague "Novák" "Josef"

war-dead  Ministry of Defence register of war graves (evidencevh.mo.gov.cz): birth and death with places.
graves    Municipal cemeteries mapped on ceskehrbitovy.cz. The site answers with at most 15 names.
grave     Everyone in one grave, with the dates the municipality entered.
notices   Death notices (parte) on pohrebniradce.cz, mostly from autumn 2026 on.
prague    Prague grave register (mapy.hrbitovy.cz), one surname and given name. It also lists living holders of graves:
          only a burial date proves a death.

Every command accepts --json. None of these is a register entry: use `prob`, never `doc`, and accept a match only on
more than the name (archives-cz, deaths.md). Requests go through the shared brake.
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

WAR = "https://evidencevh.mo.gov.cz/Evidence"
GRAVES = "https://www.ceskehrbitovy.cz/scripts"
NOTICES = "https://pohrebniradce.cz"
PRAGUE = "https://mapy.hrbitovy.cz"
PRAGUE_CONTROL = ("Palach", "Jan")   # a long-known public grave at Olšany: a search that can't find it is broken
_PRAGUE_NONE = "##Nenalezen žádný odpovídající záznam"   # the map's two answers without entries, in full
_PRAGUE_TOO_MANY = "##Nalezeno příliš mnoho záznamů, upřesněte kritéria"
_STROKED = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ß": "ss"})   # NFKD keeps these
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


def _plain(name: str, least: int, part: str) -> str:
    """The name without diacritics, which the Prague search needs. No wildcards: one lookup is for one person's name."""
    text = unicodedata.normalize("NFKD", " ".join(name.translate(_STROKED).split()))
    text = "".join(c for c in text if not unicodedata.combining(c))
    if not re.fullmatch(r"[A-Za-z .'-]+", text) or sum(c.isalpha() for c in text) < least:
        raise ValueError(f"Enter at least {least} letters of the {part}, in Latin letters and without wildcards.")
    return text


def _prague_search(surname: str, given: str) -> list | None:
    """(name, grave, date, kind of date) entries for a name; None when the map finds too many and lists none."""
    query = urllib.parse.urlencode({"OP": 400, "prijmeni": surname, "jmeno": given, "hrb": "*"}, safe="*")
    text = _fetch(f"{PRAGUE}/MACRO/MPOEHS?{query}").strip("\ufeff \r\n\t")
    answer = _json(text.removeprefix("(").removesuffix(";").removesuffix(")"), "mapy.hrbitovy.cz")   # "({...});"
    unreadable = ValueError("Unexpected answer from mapy.hrbitovy.cz: the entries cannot be read.")
    if not isinstance(answer, dict) or answer.get("status") != "OK":
        raise unreadable
    if "items" not in answer:
        if answer.get("msg") == _PRAGUE_NONE:
            return []
        if answer.get("msg") == _PRAGUE_TOO_MANY:
            return None
        raise unreadable
    items = answer["items"]
    if not isinstance(items, list) or not items or "msg" in answer:
        raise unreadable
    try:
        rows = [(_text(i["jmeno"]), str(i["id"]), _text(i["datum"]), str(i["typdatum"])) for i in items]
    except (KeyError, TypeError) as e:
        raise unreadable from e
    if not all(grave_id.isdecimal() for _, grave_id, _, _ in rows):
        raise unreadable
    return rows


def _is_date(value: str) -> bool:
    """A real day written D.M.YYYY: a placeholder or an impossible date proves nothing."""
    match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", value)
    try:
        return bool(match and datetime.date(int(match[3]), int(match[2]), int(match[1])))
    except ValueError:
        return False


def prague(surname: str, given: str) -> dict:
    """Entries of the Prague grave register for one name. A known grave is looked up first, so that a broken search
    is not taken for a missing person."""
    surname, given = _plain(surname, 2, "surname"), _plain(given, 3, "given name")
    broken = f"The search does not work: the known grave ({' '.join(PRAGUE_CONTROL)}) could not be found"
    try:
        control = _prague_search(*PRAGUE_CONTROL)
    except (OSError, ValueError) as e:
        raise ValueError(f"{broken}. {e}") from e
    # too many entries, or another name among them, would mean the map no longer searches by the name sent
    if not control or any(row[0] != " ".join(PRAGUE_CONTROL) for row in control):   # it matches longer names too
        raise ValueError(f"{broken}. Do not log this as a miss.")
    rows = _prague_search(surname, given)
    if rows is None:
        raise ValueError("The map found too many entries for this name and lists none. This is not a miss.")
    results = []
    for name, grave_id, date, kind in rows:
        date = date if _is_date(date) else ""
        results.append({"name": name, "born": date if kind == "n" else "", "buried": date if kind == "l" else "",
                        "grave_id": grave_id, "url": f"{PRAGUE}/basproxy/sph/mpo_sph/sphm.do?id_hrobu={grave_id}"})
    return {"total": len(results), "complete": True, "results": results}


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
    p = sub.add_parser("prague", help="one name in the Prague grave register")
    p.add_argument("surname")
    p.add_argument("given", help="given name")
    p.add_argument("--json", action="store_true", help="output as JSON")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "grave":
            found = grave(a.grave_id)
        elif a.cmd == "war-dead":
            found = war_dead(a.name, a.pages)
        elif a.cmd == "prague":
            found = prague(a.surname, a.given)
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
    elif a.cmd == "prague":
        print(f"Found {found['total']} entries.")
        for row in found["results"]:
            proof = f"buried {row['buried']}" if row["buried"] else "no proof of death, may be living"
            born = f"born {row['born']}" if row["born"] else ""
            print("- " + " | ".join(v for v in (row["name"], f"grave {row['grave_id']}", born, proof, row["url"]) if v))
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
