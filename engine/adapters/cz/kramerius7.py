#!/usr/bin/env python3
"""Kramerius 7: search, metadata and OCR through the public API of digital libraries.

  python -I -X utf8 tools/kramerius7.py hledej "Novák" [--od 1800 --do 1920] [--jen-volne]
  python -I -X utf8 tools/kramerius7.py hledej "Písek" --model map
  python -I -X utf8 tools/kramerius7.py titul "Písek" [--radku 30]
  python -I -X utf8 tools/kramerius7.py polozka uuid:...
  python -I -X utf8 tools/kramerius7.py ocr uuid:...

Every command accepts --knihovna jvk|cdk and --json (also before the subcommand).
The Czech Digital Library (cdk) searches across all participating libraries.
Several words are searched as a phrase. Without --model, hledej searches page OCR; a model
other than page searches the title. titul searches the titles of all models. Years also
include documents whose dating overlaps the given period. The snippet marks the match [in brackets].
OCR is downloaded only for a page with accessibility:public. ČDK also checks access for the page.
Network traffic goes through the shared brake in tools/slusne.py, and a failed query is not repeated.
The API and fields were checked on JVK and ČDK; the client for NK v5 stays in kramerius.py.
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

KNIHOVNY = {
    "jvk": "https://kramerius.cbvk.cz",
    "cdk": "https://ceskadigitalniknihovna.cz",
}
API_HOSTY = {"cdk": "https://api.ceskadigitalniknihovna.cz"}
POLE = ("pid,model,title.search,root.title,root.pid,date.str,accessibility,"
        "licenses,licenses_of_ancestors")


# ---------------------------------------------------------------- parsing responses without network

def _text(hodnota):
    if isinstance(hodnota, list):
        hodnota = hodnota[0] if hodnota else ""
    return str(hodnota) if hodnota is not None else ""


def parse_polozka(d, knihovna="jvk"):
    """Turns a record from search into metadata with Czech keys."""
    if not isinstance(d, dict) or not isinstance(d.get("pid"), str) or not d["pid"]:
        raise ValueError("Invalid API response: the item has no pid.")
    licence = []
    # Licences of descendants (contains_licenses) do not apply to this item.
    for pole in ("licenses", "licenses_of_ancestors"):
        hodnoty = d.get(pole) or []
        if isinstance(hodnoty, str):
            hodnoty = [hodnoty]
        for hodnota in hodnoty:
            if hodnota not in licence:
                licence.append(hodnota)
    return dict(pid=d["pid"], nazev=_text(d.get("title.search")),
                rok=_text(d.get("date.str")), model=_text(d.get("model")),
                dostupnost=_text(d.get("accessibility")), licence=licence,
                koren_nazev=_text(d.get("root.title")), koren_pid=_text(d.get("root.pid")),
                odkaz=KNIHOVNY[knihovna] + "/uuid/" + urllib.parse.quote(d["pid"], safe=":"))


def _uryvek(text):
    text = re.sub(r"<strong>", "[", text, flags=re.I)
    text = re.sub(r"</strong>", "]", text, flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_hledani(d, knihovna="jvk"):
    """Solr JSON, including highlights under the pid or under the compound key root!pid."""
    odpoved = d.get("response") if isinstance(d, dict) else None
    if (not isinstance(odpoved, dict) or not isinstance(odpoved.get("docs"), list)
            or not isinstance(odpoved.get("numFound"), int)):
        raise ValueError("Invalid API response: the search results are missing.")
    zvyrazneni = d.get("highlighting") or {}
    vysledky = []
    for zaznam in odpoved["docs"]:
        v = parse_polozka(zaznam, knihovna)
        hl = zvyrazneni.get(v["pid"]) or zvyrazneni.get(v["koren_pid"] + "!" + v["pid"]) or {}
        uryvky = hl.get("text_ocr") or []
        v["uryvek"] = " | ".join(_uryvek(s) for s in uryvky)
        vysledky.append(v)
    return dict(celkem=odpoved["numFound"], vysledky=vysledky)


# ---------------------------------------------------------------- queries and network

def _citace(slova):
    return '"' + slova.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parametry_hledani(slova, model=None, od=None, do=None, radku=30, jen_volne=False, nazvy=False):
    """Builds a Solr query with an explicit field and independent filters."""
    if not slova.strip():
        raise ValueError("Enter a non-empty query.")
    if radku < 1:
        raise ValueError("The number of rows must be positive.")
    if any(rok is not None and rok < 1 for rok in (od, do)):
        raise ValueError("The year must be positive.")
    if od is not None and do is not None and od > do:
        raise ValueError("The start year must not be greater than the end year.")
    if model is not None and not re.fullmatch(r"[a-z][a-z0-9_-]*", model):
        raise ValueError("Invalid document model.")
    ocr = not nazvy and (model is None or model == "page")
    pole = "text_ocr" if ocr else "title.search"
    p = dict(q=pole + ":" + _citace(slova.strip()), rows=radku, fl=POLE)
    filtry = []
    if model or not nazvy:
        filtry.append("model:" + (model or "page"))
    if jen_volne:
        filtry.append("accessibility:public")
    # Overlap of the document's dating with the period, as in the JVK client.
    if do is not None:
        filtry.append(f"date_range_start.year:[* TO {do}]")
    if od is not None:
        filtry.append(f"date_range_end.year:[{od} TO *]")
    if filtry:
        p["fq"] = " AND ".join(filtry)
    if ocr:
        # JVK rejects hl.fragsize > 120 with HTTP 400.
        p.update({"hl": "true", "hl.fl": "text_ocr", "hl.method": "original",
                  "hl.snippets": 1, "hl.fragsize": 120,
                  "hl.simple.pre": "<strong>", "hl.simple.post": "</strong>"})
    return p


def _api(knihovna):
    if knihovna not in KNIHOVNY:
        raise ValueError("Unknown library: " + knihovna)
    return API_HOSTY.get(knihovna, KNIHOVNY[knihovna]) + "/search/api/client/v7.0"


def _stahni(url):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import slusne  # noqa: F401 - shared brake against archive blocking
    req = urllib.request.Request(url, headers={"User-Agent": slusne.UA, "Accept-Language": "cs"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def _hledani(p, knihovna):
    url = _api(knihovna) + "/search?" + urllib.parse.urlencode(p)
    try:
        d = json.loads(_stahni(url))
    except json.JSONDecodeError as e:
        raise ValueError("Invalid API response: the JSON cannot be read.") from e
    return parse_hledani(d, knihovna)


def hledej(slova, knihovna="jvk", **volby):
    return _hledani(parametry_hledani(slova, **volby), knihovna)


def polozka(pid, knihovna="jvk"):
    """In K7 the metadata come from search, because /items/<pid> on its own returns 405 at JVK."""
    if not pid.strip():
        raise ValueError("Enter the item pid, including uuid:.")
    h = _hledani(dict(q="pid:" + _citace(pid), rows=1, fl=POLE), knihovna)
    if not h["vysledky"]:
        raise ValueError("Item not found: " + pid)
    return h["vysledky"][0]


def ocr(pid, knihovna="jvk"):
    d = polozka(pid, knihovna)
    if d["dostupnost"] != "public":
        raise ValueError("OCR is read only for an explicitly public item (accessibility:public). "
                         "Library viewer: " + d["odkaz"])
    if d["model"] != "page":
        raise ValueError("OCR can be read only for a single page (model page).")
    url = _api(knihovna) + "/items/" + urllib.parse.quote(pid, safe="")
    if knihovna == "cdk":
        # The aggregator index can mark a page as public even when the reader requires an account.
        info = json.loads(_stahni(url + "/info"))
        licence = info.get("providedByLicenses") if isinstance(info, dict) else None
        if not isinstance(licence, list) or "public" not in licence:
            raise ValueError("ČDK did not confirm public access to the page. Library viewer: " + d["odkaz"])
        if ((info.get("data") or {}).get("ocr") or {}).get("text") is not True:
            raise ValueError("ČDK does not provide OCR text for this page. Library viewer: " + d["odkaz"])
    text = _stahni(url + "/ocr/text").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return dict(pid=pid, text=text, odkaz=d["odkaz"])


# ---------------------------------------------------------------- commands and output

def _dostupnost(v):
    return {"public": "public", "private": "not public"}.get(v, v or "unknown")


def _vypis_polozku(v):
    print(f"Title: {v['nazev'] or '(not given)'}")
    print(f"Year / dating: {v['rok'] or '(not given)'} | Model: {v['model']}")
    print(f"PID: {v['pid']}")
    print(f"Access: {_dostupnost(v['dostupnost'])} | Licences: {', '.join(v['licence']) or '(not given)'}")
    print(f"Root: {v['koren_nazev']} | {v['koren_pid']}")
    print(v["odkaz"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--knihovna", choices=KNIHOVNY, default="jvk", help="digital library (default jvk)")
    ap.add_argument("--json", action="store_true", help="output as JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, popis in (("hledej", "search page OCR, or the title for other models"),
                       ("titul", "search the titles of all models"),
                       ("polozka", "item metadata"), ("ocr", "OCR of a public page")):
        p = sub.add_parser(cmd, help=popis)
        p.add_argument("--knihovna", choices=KNIHOVNY, default=argparse.SUPPRESS, help="digital library")
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="output as JSON")
        if cmd in ("hledej", "titul"):
            p.add_argument("slova", help="word or phrase")
            p.add_argument("--od", type=int, help="from this year, inclusive")
            p.add_argument("--do", type=int, help="up to this year, inclusive")
            p.add_argument("--model", help="for example page, map, monograph, periodical")
            p.add_argument("--radku", type=int, default=30, help="number of results (default 30)")
            p.add_argument("--jen-volne", action="store_true", help="only accessibility:public")
        else:
            p.add_argument("pid", help="identifier, including uuid:")
    a = ap.parse_args(argv)
    try:
        if a.cmd in ("hledej", "titul"):
            d = hledej(a.slova, a.knihovna, model=a.model, od=a.od, do=a.do, radku=a.radku,
                       jen_volne=a.jen_volne, nazvy=a.cmd == "titul")
        elif a.cmd == "polozka":
            d = polozka(a.pid, a.knihovna)
        else:
            d = ocr(a.pid, a.knihovna)
    except urllib.error.HTTPError as e:
        print(f"Error: the library returned HTTP {e.code}.", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    elif a.cmd in ("hledej", "titul"):
        print(f"Found {d['celkem']}, listed {len(d['vysledky'])}.")
        for v in d["vysledky"]:
            print(f"- {v['rok'] or '?'} | {v['koren_nazev'] or v['nazev']} | {v['model']} | {v['pid']}")
            if v["nazev"] and v["nazev"] != v["koren_nazev"]:
                print("    Title / page: " + v["nazev"])
            print(f"    {_dostupnost(v['dostupnost'])} | Licences: {', '.join(v['licence']) or '(not given)'}")
            if v["uryvek"]:
                print("    " + v["uryvek"])
    elif a.cmd == "polozka":
        _vypis_polozku(d)
    else:
        print(d["text"], end="" if d["text"].endswith("\n") else "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
