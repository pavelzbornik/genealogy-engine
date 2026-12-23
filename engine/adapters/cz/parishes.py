#!/usr/bin/env python3
"""Parish overview: which parish a village belonged to and which parish registers to search. Data in data/parishes.json
(data/fary.json, with Czech keys and N/O/Z codes, in a workspace not yet migrated).

The parish is not guessed from the nearest town. It is read from the place page in the archive portal (SOA Třeboň
lists all books that mention the village, including other parishes where brides married, for example) and saved,
so the lookup does not have to be repeated.

Usage (from the project root):
  parishes.py <village> [year] [B|M|D]   books of the village (with a year, only those covering it; own parish first);
                                     B birth, M marriage, D death (the Czech codes N, O, Z work too)
  parishes.py import <village:size:...> ...   takes over files from da.faryUloz([...]) in the preview (tools/da_prohlizec.js)
  parishes.py save <input.json> ...      saves da.fary() output that was saved to a file
  parishes.py missing                    villages from data/mista.json whose parish is not known yet
The Czech aliases prevezmi, zapis and chybi still work until every known workspace uses the English names.
"""
import datetime, functools, json, os, re, sys


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"parishes.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")



# engine/core/layout.py CZECH_MARKERS, for running without the engine package (a test keeps the two equal)
_CZECH_MARKERS = ("zdroje", "vyrezy", "dokumenty", os.path.join("data", "novinky.md"), os.path.join("data", "fary.json"),
                  "pracovni")


def parishes_file(root):
    """data/fary.json (Czech keys, N/O/Z) in a workspace that still uses the Czech names, data/parishes.json in an
    English one. engine/core/layout.py decides from project.json; without the engine package, project.json is read
    here with the same rule."""
    try:
        from engine.core.layout import parishes_file as shared
    except ImportError:
        shared = None
    if shared is not None:
        return shared(root)
    # without the engine package: a copy of engine/core/layout.py's rule
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as f:
            project = json.load(f)
        czech = not (isinstance(project, dict) and project.get("layout") == "english")
    except FileNotFoundError:
        czech = any(os.path.exists(os.path.join(root, m)) for m in _CZECH_MARKERS)
    except (OSError, ValueError):
        czech = True
    names = ("fary.json", "parishes.json") if czech else ("parishes.json", "fary.json")
    chosen, other = (os.path.join(root, "data", n) for n in names)
    return other if not os.path.exists(chosen) and os.path.exists(other) else chosen


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = parishes_file(ROOT)
RECORD_TYPE = {"B": "N", "M": "O", "D": "Z"}   # the portal's English letters -> the Czech codes in data/fary.json
# English key -> the key data/fary.json uses, for village records and their books
CZECH_KEYS = {"parish": "fara", "place_id": "id_mista", "portal_name": "nazev_portal", "found_on": "zjisteno",
              "books": "knihy", "number": "cislo", "kinds": "druhy", "index": "rejstrik", "note": "pozn"}


def _czech():
    """True while records follow data/fary.json (Czech keys, N/O/Z), which older tools still read."""
    return os.path.basename(DATA_FILE) == "fary.json"


def _key(english):
    """The key records use in this workspace."""
    return CZECH_KEYS.get(english, english) if _czech() else english


def _get(d, english, default=None):
    """A field from a record in either format."""
    return d[english] if english in d else d.get(CZECH_KEYS.get(english, english), default)


def _english_code(kind):
    """B/M/D for a record type given as B/M/D or as the Czech N/O/Z."""
    return {v: k for k, v in RECORD_TYPE.items()}.get(kind, kind)


def _to_file_format(record):
    """An English-keyed village record in the format of the data file in use."""
    if not _czech():
        return record
    books = [{CZECH_KEYS.get(k, k): ({RECORD_TYPE.get(c, c): v for c, v in val.items()} if k == "kinds" else val)
              for k, val in b.items()} for b in record["books"]]
    return {CZECH_KEYS.get(k, k): (books if k == "books" else v) for k, v in record.items()}
# The portal answers in the language its interface is switched to; both must give the same parish name.
CHURCH_PATTERNS = [(r"Roman Catholic Church\s+", ""), (r"Evangelical Church of Czech Brethren\s+(.*)", r"\1 (evang.)"),
                   (r"římskokatolická církev\s+", ""), (r"českobratrská evangelická církev\s+(.*)", r"\1 (evang.)"),
                   (r"církev československá husitská\s+", "Czechoslovak Hussite Church "),
                   (r"civilní matriky\s+", "Churchless/Civil Registers ")]


def _parish_name(heading):
    """"Parish registers : Roman Catholic Church Horní Záhoří" -> "Horní Záhoří", the same for the Czech
    "Matriční knihy: římskokatolická církev Horní Záhoří"; books not scanned (a heading without a colon) -> None."""
    if ":" not in heading:
        return None
    f = heading.split(":", 1)[1].strip()
    for pattern, replacement in CHURCH_PATTERNS:
        f = re.sub(pattern, replacement, f)
    return f.strip()


@_old_kwargs(zjisteno="found_on")
def parse_portal(portal, found_on=None):
    """da.fary() output -> the village record, in the format of the data file in use."""
    books, parish, own = [], None, None
    for section in portal["skupiny"]:
        f = _parish_name(section["nadpis"])
        online = f is not None
        if f is None and own is None:
            own = parish   # "Not digitized ... until 1949" (the civil register office) follows right after the own parish's books
        parish = f or parish
        for k in section["knihy"]:
            kinds = {}
            for r in k["roky"]:
                m = re.match(r"([BMDNOZ])\s*(\d{4})\s*-\s*(\d{4})", r)
                if m:
                    kinds[_english_code(m.group(1))] = [int(m.group(2)), int(m.group(3))]
            books.append({"parish": parish, "number": k["cislo"], "kinds": kinds, "index": "index" in k["typ"],
                          "id": k["id"], "online": online and k["id"] is not None, "note": k.get("pozn", "")})
    if own is None:   # without unscanned books: the portal lists the own parish first
        own = next((k["parish"] for k in books if k["online"]), None)
    return _to_file_format({"parish": own, "portal": portal.get("portal", ""),
                            "place_id": portal.get("id_mista"), "portal_name": portal.get("nazev_portal", ""),
                            "found_on": found_on or datetime.date.today().isoformat(), "books": books})


@_old_kwargs(zaznam="record", rok="year", druh="kind")
def matching_books(record, year=None, kind=None):
    """Books that cover the year (and the kind B/M/D, or the Czech N/O/Z); own parish first, then by id.
    Reads records in either format (data/parishes.json or data/fary.json)."""
    out = []
    want = _english_code(kind) if kind is not None else None
    for k in _get(record, "books", []):
        ranges = [v for d, v in _get(k, "kinds", {}).items() if want is None or _english_code(d) == want]
        if year is not None and not any(a <= year <= b for a, b in ranges):
            continue
        if year is None and kind is not None and not ranges:
            continue
        out.append(k)
    return sorted(out, key=lambda k: (_get(k, "parish") != _get(record, "parish"), k["id"] or 0))


@_old_kwargs(mista="places", fary="parishes")
def missing(places, parishes):
    return [m for m in places if m not in parishes]


DOWNLOADS = os.environ.get("FS_DOWNLOADS") or os.path.join(os.path.expanduser("~"), ".t3", "userdata", "server-browser",
                                                            "downloads")


@_old_kwargs(slozka="folder", velikost="size")
def find_download(folder, size):
    """A file from da.faryUloz() in the preview's download folder (no name or extension), found by size in bytes."""
    for dirpath, _, files in os.walk(folder):
        for s in files:
            p = os.path.join(dirpath, s)
            if os.path.getsize(p) != size:
                continue
            try:
                v = json.load(open(p, encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(v, dict) and "skupiny" in v and "obec" in v:
                return v
    return None


def load_parishes():
    if not os.path.exists(DATA_FILE):
        return {}
    return json.load(open(DATA_FILE, encoding="utf-8"))


def load_normalized_parishes(root):
    """Load data/parishes.json (or data/fary.json) for `root`, normalized to English keys and B/M/D codes."""
    path = parishes_file(root)
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    out = {}
    for village, rec in (raw or {}).items():
        if not isinstance(rec, dict):
            continue
        books = []
        for b in _get(rec, "books", []) or []:
            if not isinstance(b, dict):
                continue
            kinds = {}
            for code, span in (_get(b, "kinds", {}) or {}).items():
                if isinstance(span, (list, tuple)) and len(span) == 2:
                    kinds[_english_code(code)] = [int(span[0]), int(span[1])]
            raw_num = str(_get(b, "number") or "")
            if raw_num.endswith("%"):
                # Heuristic: SOA Třeboň scrapers glue indexing progress badges (e.g. 100%, 97%, 46%) onto book numbers.
                cleaned = re.sub(r"(?:100|[1-9]?\d)%$", "", raw_num).strip()
                raw_num = cleaned or raw_num
            books.append({
                "parish": _get(b, "parish") or "",
                "number": raw_num,
                "kinds": kinds,
                "index": bool(_get(b, "index", False)),
                "id": b.get("id"),
                "online": bool(b.get("online", False)),
                "note": _get(b, "note") or "",
            })
        out[village] = {
            "parish": _get(rec, "parish") or "",
            "portal": rec.get("portal") or "",
            "place_id": _get(rec, "place_id"),
            "portal_name": _get(rec, "portal_name") or "",
            "found_on": _get(rec, "found_on") or "",
            "books": books,
        }
    return out


@_old_kwargs(fary="parishes", puvodni="original")
def save_parishes(parishes, original=None):
    """Without `original` it overwrites the whole file; with it, it carries over only its own changes (parallel threads, tools/json_lock.py)."""
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    common = os.path.normpath(os.path.join(here, "..", "common"))
    if common not in sys.path:
        sys.path.append(common)   # run in place in the engine; last, so a workspace's tools/json_lock.py still comes first
    import json_lock
    json_lock.update_json(DATA_FILE, json_lock.carry_changes(original, parishes) if original is not None else
                     lambda d: (d.clear(), d.update(parishes)),
                     serialize=lambda d: json.dumps(dict(sorted(d.items())), ensure_ascii=False, indent=1) + "\n")


def _line(k):
    d = ", ".join(f"{x} {a}-{b}" for x, (a, b) in _get(k, "kinds", {}).items())
    status = ("index " if _get(k, "index") else "") + (f"book {k['id']}" if k["online"] else "not scanned")
    return f"  {_get(k, 'parish')} {_get(k, 'number')}: {d} | {status}" + (f" | {_get(k, 'note')}" if _get(k, "note") else "")


def _find_engine():
    """Put the engine checkout on sys.path when this adapter runs in place from engine/adapters/cz/.

    Through a workspace's tools/ shim the engine is importable already, and __file__ points into the workspace."""
    import importlib.util
    if importlib.util.find_spec("engine") is None:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))


def main(a):
    global ROOT, DATA_FILE
    a = list(a)
    explicit_engine = '--engine-root' in a
    if explicit_engine:
        pos = a.index('--engine-root')
        if pos + 1 >= len(a):
            raise ValueError('--engine-root requires a directory')
        ROOT = os.path.abspath(a[pos + 1])
        DATA_FILE = parishes_file(ROOT)
        del a[pos:pos + 2]
    if not a:
        print(__doc__)
        return 1
    parishes = load_parishes()
    original = json.loads(json.dumps(parishes))
    a[0] = _CLI_ALIASES.get(a[0], a[0])
    if a[0] in ("save", "import"):
        if a[0] == "save":
            inputs = [json.load(open(p, encoding="utf-8")) for p in a[1:]]
        else:   # import village:size:name, or only size (as listed by da.faryUloz)
            inputs = []
            for x in a[1:]:
                v = find_download(DOWNLOADS, int(x.split(":")[1] if ":" in x else x))
                if v is None:
                    print(f"missing {x} (not in the download folder)")
                else:
                    inputs.append(v)
        for portal in inputs:
            parishes[portal["obec"]] = parse_portal(portal)
            z = parishes[portal["obec"]]
            print(f"{portal['obec']} ({_get(z, 'portal_name')}): parish {_get(z, 'parish')}, {len(_get(z, 'books', []))} books")
            if _get(z, "books") and not any(_get(k, "kinds") for k in _get(z, "books")):
                print(f"warning: {portal['obec']}: no year range was understood in any book, so a search by year finds "
                      "nothing; check the labels in the portal's answer", file=sys.stderr)
        save_parishes(parishes, original)
        return 0
    if a[0] == "missing":
        if explicit_engine or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                               not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
            _find_engine()
            from engine.core.ref_data import load_places_legacy_shape
            places = load_places_legacy_shape(ROOT)
        else:
            places = json.load(open(os.path.join(ROOT, "data", "mista.json"), encoding="utf-8"))
        for m in missing(places, parishes):
            print(m)
        return 0
    village = a[0]
    if village not in parishes:
        print(f"{village}: parish not known yet. In the SOA Třeboň preview: await da.fary('{village}'), then parishes.py save.")
        return 2
    z = parishes[village]
    year = int(a[1]) if len(a) > 1 else None
    kind = a[2].upper() if len(a) > 2 else None
    if kind is not None and kind not in {"B", "M", "D", "N", "O", "Z"}:
        print("the record type must be one of B, M, D (birth, marriage, death; or the Czech N, O, Z)", file=sys.stderr)
        return 2
    print(f"{village}: parish {_get(z, 'parish')} ({z['portal']}, place {_get(z, 'place_id')}, found {_get(z, 'found_on')})")
    for k in matching_books(z, year, kind):
        print(_line(k))
    return 0


_CLI_ALIASES = {"prevezmi": "import", "zapis": "save", "chybi": "missing"}
_DEPRECATED = {
    "SOUBOR": "DATA_FILE", "DRUH": "RECORD_TYPE", "CIRKEV": "CHURCH_PATTERNS", "STAZENE": "DOWNLOADS",
    "rozeber": "parse_portal", "knihy": "matching_books", "chybi": "missing", "najdi_stazeny": "find_download",
    "nacti": "load_parishes", "uloz": "save_parishes",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"parishes.{name} is deprecated, use parishes.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"parishes.{old} is deprecated, use parishes.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
