#!/usr/bin/env python3
"""Kramerius 7: search, metadata and OCR through the public API of digital libraries.

  python -I -X utf8 tools/kramerius7.py search "Novák" [--from 1800 --to 1920] [--public-only]
  python -I -X utf8 tools/kramerius7.py search "Písek" --model map
  python -I -X utf8 tools/kramerius7.py title "Písek" [--rows 30]
  python -I -X utf8 tools/kramerius7.py item uuid:...
  python -I -X utf8 tools/kramerius7.py ocr uuid:...

Every command accepts --library jvk|cdk and --json (also before the subcommand).
The Czech aliases hledej, titul, polozka, --knihovna, --od, --do, --radku and --jen-volne still work until every known workspace uses the English names.
The Czech Digital Library (cdk) searches across all participating libraries.
Several words are searched as a phrase. Without --model, the search command searches page OCR;
a model other than page searches the title. The title command searches the titles of all models. Years also
include documents whose dating overlaps the given period. The snippet marks the match [in brackets].
OCR is downloaded only for a page with accessibility:public. ČDK also checks access for the page.
Network traffic goes through the shared brake in tools/brake.py, and a failed query is not repeated.
The API and fields were checked on JVK and ČDK; the client for NK v5 stays in kramerius.py.
"""
import argparse
import functools
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import warnings

LIBRARIES = {
    "jvk": "https://kramerius.cbvk.cz",
    "cdk": "https://ceskadigitalniknihovna.cz",
}
API_HOSTS = {"cdk": "https://api.ceskadigitalniknihovna.cz"}
FIELDS = ("pid,model,title.search,root.title,root.pid,date.str,accessibility,"
        "licenses,licenses_of_ancestors")


def _renamed_kwargs(**old_to_new):
    """The old Czech keyword arguments (od=, knihovna=...) still work until every known workspace uses the English names, with a DeprecationWarning."""
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for old, new in old_to_new.items():
                if old in kwargs:
                    if new in kwargs:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    warnings.warn(f"kramerius7.{fn.__name__}({old}=) is deprecated, use {new}=",
                                  DeprecationWarning, stacklevel=2)
                    kwargs[new] = kwargs.pop(old)
            return fn(*args, **kwargs)
        return wrapper
    return decorate


_OLD_LIBRARY = {"knihovna": "library"}
_OLD_SEARCH_OPTIONS = {"slova": "words", "od": "year_from", "do": "year_to", "radku": "rows",
                       "jen_volne": "public_only", "nazvy": "titles"}


# ---------------------------------------------------------------- parsing responses without network

def _text(value):
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value) if value is not None else ""


@_renamed_kwargs(**_OLD_LIBRARY)
def parse_item(d, library="jvk"):
    """Turns a record from search into metadata with Czech keys."""
    if not isinstance(d, dict) or not isinstance(d.get("pid"), str) or not d["pid"]:
        raise ValueError("Invalid API response: the item has no pid.")
    licences = []
    # Licences of descendants (contains_licenses) do not apply to this item.
    for field in ("licenses", "licenses_of_ancestors"):
        values = d.get(field) or []
        if isinstance(values, str):
            values = [values]
        for value in values:
            if value not in licences:
                licences.append(value)
    return {"pid": d["pid"], "nazev": _text(d.get("title.search")),
            "rok": _text(d.get("date.str")), "model": _text(d.get("model")),
            "dostupnost": _text(d.get("accessibility")), "licence": licences,
            "koren_nazev": _text(d.get("root.title")), "koren_pid": _text(d.get("root.pid")),
            "odkaz": LIBRARIES[library] + "/uuid/" + urllib.parse.quote(d["pid"], safe=":")}


def _snippet(text):
    text = re.sub(r"<strong>", "[", text, flags=re.I)
    text = re.sub(r"</strong>", "]", text, flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


@_renamed_kwargs(**_OLD_LIBRARY)
def parse_search(d, library="jvk"):
    """Solr JSON, including highlights under the pid or under the compound key root!pid."""
    response = d.get("response") if isinstance(d, dict) else None
    if (not isinstance(response, dict) or not isinstance(response.get("docs"), list)
            or not isinstance(response.get("numFound"), int)):
        raise ValueError("Invalid API response: the search results are missing.")
    highlights = d.get("highlighting") or {}
    results = []
    for record in response["docs"]:
        v = parse_item(record, library)
        hl = highlights.get(v["pid"]) or highlights.get(v["koren_pid"] + "!" + v["pid"]) or {}
        snippets = hl.get("text_ocr") or []
        v["uryvek"] = " | ".join(_snippet(s) for s in snippets)
        results.append(v)
    return {"celkem": response["numFound"], "vysledky": results}


# ---------------------------------------------------------------- queries and network

def _quote(words):
    return '"' + words.replace("\\", "\\\\").replace('"', '\\"') + '"'


@_renamed_kwargs(**_OLD_SEARCH_OPTIONS)
def search_params(words, model=None, year_from=None, year_to=None, rows=30, public_only=False, titles=False):
    """Builds a Solr query with an explicit field and independent filters."""
    if not words.strip():
        raise ValueError("Enter a non-empty query.")
    if rows < 1:
        raise ValueError("The number of rows must be positive.")
    if any(year is not None and year < 1 for year in (year_from, year_to)):
        raise ValueError("The year must be positive.")
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError("The start year must not be greater than the end year.")
    if model is not None and not re.fullmatch(r"[a-z][a-z0-9_-]*", model):
        raise ValueError("Invalid document model.")
    ocr = not titles and (model is None or model == "page")
    field = "text_ocr" if ocr else "title.search"
    p = {"q": field + ":" + _quote(words.strip()), "rows": rows, "fl": FIELDS}
    filters = []
    if model or not titles:
        filters.append("model:" + (model or "page"))
    if public_only:
        filters.append("accessibility:public")
    # Overlap of the document's dating with the period, as in the JVK client.
    if year_to is not None:
        filters.append(f"date_range_start.year:[* TO {year_to}]")
    if year_from is not None:
        filters.append(f"date_range_end.year:[{year_from} TO *]")
    if filters:
        p["fq"] = " AND ".join(filters)
    if ocr:
        # JVK rejects hl.fragsize > 120 with HTTP 400.
        p.update({"hl": "true", "hl.fl": "text_ocr", "hl.method": "original",
                  "hl.snippets": 1, "hl.fragsize": 120,
                  "hl.simple.pre": "<strong>", "hl.simple.post": "</strong>"})
    return p


def _api(library):
    if library not in LIBRARIES:
        raise ValueError("Unknown library: " + library)
    return API_HOSTS.get(library, LIBRARIES[library]) + "/search/api/client/v7.0"


def _fetch(url):
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    common = os.path.normpath(os.path.join(here, "..", "common"))
    if common not in sys.path:
        sys.path.append(common)   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
    import slusne as brake  # noqa: F401 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
    req = urllib.request.Request(url, headers={"User-Agent": brake.UA, "Accept-Language": "cs"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def _search(p, library):
    url = _api(library) + "/search?" + urllib.parse.urlencode(p)
    try:
        d = json.loads(_fetch(url))
    except json.JSONDecodeError as e:
        raise ValueError("Invalid API response: the JSON cannot be read.") from e
    return parse_search(d, library)


@_renamed_kwargs(**_OLD_LIBRARY, **_OLD_SEARCH_OPTIONS)
def search(words, library="jvk", **options):
    return _search(search_params(words, **options), library)


@_renamed_kwargs(**_OLD_LIBRARY)
def item(pid, library="jvk"):
    """In K7 the metadata come from search, because /items/<pid> on its own returns 405 at JVK."""
    if not pid.strip():
        raise ValueError("Enter the item pid, including uuid:.")
    h = _search({"q": "pid:" + _quote(pid), "rows": 1, "fl": FIELDS}, library)
    if not h["vysledky"]:
        raise ValueError("Item not found: " + pid)
    return h["vysledky"][0]


@_renamed_kwargs(**_OLD_LIBRARY)
def ocr(pid, library="jvk"):
    d = item(pid, library)
    if d["dostupnost"] != "public":
        raise ValueError("OCR is read only for an explicitly public item (accessibility:public). "
                         "Library viewer: " + d["odkaz"])
    if d["model"] != "page":
        raise ValueError("OCR can be read only for a single page (model page).")
    url = _api(library) + "/items/" + urllib.parse.quote(pid, safe="")
    if library == "cdk":
        # The aggregator index can mark a page as public even when the reader requires an account.
        info = json.loads(_fetch(url + "/info"))
        licences = info.get("providedByLicenses") if isinstance(info, dict) else None
        if not isinstance(licences, list) or "public" not in licences:
            raise ValueError("ČDK did not confirm public access to the page. Library viewer: " + d["odkaz"])
        if ((info.get("data") or {}).get("ocr") or {}).get("text") is not True:
            raise ValueError("ČDK does not provide OCR text for this page. Library viewer: " + d["odkaz"])
    text = _fetch(url + "/ocr/text").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return {"pid": pid, "text": text, "odkaz": d["odkaz"]}


# ---------------------------------------------------------------- commands and output

def _access_label(v):
    return {"public": "public", "private": "not public"}.get(v, v or "unknown")


def _print_item(v):
    print(f"Title: {v['nazev'] or '(not given)'}")
    print(f"Year / dating: {v['rok'] or '(not given)'} | Model: {v['model']}")
    print(f"PID: {v['pid']}")
    print(f"Access: {_access_label(v['dostupnost'])} | Licences: {', '.join(v['licence']) or '(not given)'}")
    print(f"Root: {v['koren_nazev']} | {v['koren_pid']}")
    print(v["odkaz"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--library", "--knihovna", dest="library", choices=LIBRARIES, default="jvk",
                    help="digital library (default jvk)")
    ap.add_argument("--json", action="store_true", help="output as JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, help_text in (("search", "search page OCR, or the title for other models"),
                           ("title", "search the titles of all models"),
                           ("item", "item metadata"), ("ocr", "OCR of a public page")):
        aliases = [old for old, new in _CLI_ALIASES.items() if new == cmd]
        p = sub.add_parser(cmd, aliases=aliases, help=help_text)
        p.add_argument("--library", "--knihovna", dest="library", choices=LIBRARIES, default=argparse.SUPPRESS,
                       help="digital library")
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="output as JSON")
        if cmd in ("search", "title"):
            p.add_argument("words", help="word or phrase")
            p.add_argument("--from", "--od", dest="year_from", type=int, help="from this year, inclusive")
            p.add_argument("--to", "--do", dest="year_to", type=int, help="up to this year, inclusive")
            p.add_argument("--model", help="for example page, map, monograph, periodical")
            p.add_argument("--rows", "--radku", dest="rows", type=int, default=30,
                           help="number of results (default 30)")
            p.add_argument("--public-only", "--jen-volne", dest="public_only", action="store_true",
                           help="only accessibility:public")
        else:
            p.add_argument("pid", help="identifier, including uuid:")
    a = ap.parse_args(argv)
    a.cmd = _CLI_ALIASES.get(a.cmd, a.cmd)
    try:
        if a.cmd in ("search", "title"):
            d = search(a.words, a.library, model=a.model, year_from=a.year_from, year_to=a.year_to, rows=a.rows,
                       public_only=a.public_only, titles=a.cmd == "title")
        elif a.cmd == "item":
            d = item(a.pid, a.library)
        else:
            d = ocr(a.pid, a.library)
    except urllib.error.HTTPError as e:
        print(f"Error: the library returned HTTP {e.code}.", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    elif a.cmd in ("search", "title"):
        print(f"Found {d['celkem']}, listed {len(d['vysledky'])}.")
        for v in d["vysledky"]:
            print(f"- {v['rok'] or '?'} | {v['koren_nazev'] or v['nazev']} | {v['model']} | {v['pid']}")
            if v["nazev"] and v["nazev"] != v["koren_nazev"]:
                print("    Title / page: " + v["nazev"])
            print(f"    {_access_label(v['dostupnost'])} | Licences: {', '.join(v['licence']) or '(not given)'}")
            if v["uryvek"]:
                print("    " + v["uryvek"])
    elif a.cmd == "item":
        _print_item(d)
    else:
        print(d["text"], end="" if d["text"].endswith("\n") else "\n")
    return 0


_CLI_ALIASES = {"hledej": "search", "titul": "title", "polozka": "item"}

_DEPRECATED = {
    "KNIHOVNY": "LIBRARIES", "API_HOSTY": "API_HOSTS", "POLE": "FIELDS", "parse_polozka": "parse_item",
    "parse_hledani": "parse_search", "parametry_hledani": "search_params", "hledej": "search", "polozka": "item",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    warnings.warn(f"kramerius7.{name} is deprecated, use kramerius7.{new}", DeprecationWarning, stacklevel=2)
    return globals()[new]


_module_getattr = __getattr__
_patched = {}   # English value saved when a test sets the old name, restored when it deletes it


class _CompatModule(type(sys.modules[__name__])):
    """Setting an old Czech name (e.g. monkeypatch.setattr in a test) sets the English one, which the code uses."""
    def __getattr__(self, name):   # a module subclass no longer falls back to the module-level __getattr__
        return _module_getattr(name)

    def __setattr__(self, name, value):
        new = _DEPRECATED.get(name)
        if new is not None:
            _warn_renamed(name, new)
            _patched.setdefault(new, vars(self)[new])
            name = new
        super().__setattr__(name, value)

    def __delattr__(self, name):
        new = _DEPRECATED.get(name)
        if new is not None and new in _patched:
            _warn_renamed(name, new)
            return super().__setattr__(new, _patched.pop(new))
        super().__delattr__(name)


def _warn_renamed(old, new):
    import warnings
    warnings.warn(f"kramerius7.{old} is deprecated, use kramerius7.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    sys.exit(main())
