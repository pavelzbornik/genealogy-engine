#!/usr/bin/env python3
"""Parish overview: which parish a village belonged to and which parish registers to search. Data in data/fary.json.

The parish is not guessed from the nearest town. It is read from the place page in the archive portal (SOA Třeboň
lists all books that mention the village, including other parishes where brides married, for example) and saved,
so the lookup does not have to be repeated.

Usage (from the project root):
  parishes.py <village> [year] [N|O|Z]   books of the village (with a year, only those covering it; own parish first);
                                     N birth, O marriage, Z death (the record-type codes in data/fary.json)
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(ROOT, "data", "fary.json")
RECORD_TYPE = {"B": "N", "M": "O", "D": "Z"}   # the portal writes in English: birth, marriage, death
CHURCH_PATTERNS = [(r"Roman Catholic Church\s+", ""), (r"Evangelical Church of Czech Brethren\s+(.*)", r"\1 (evang.)")]


def _parish_name(heading):
    """"Parish registers : Roman Catholic Church Horní Záhoří" -> "Horní Záhoří"; books not scanned -> None."""
    if ":" not in heading:
        return None
    f = heading.split(":", 1)[1].strip()
    for pattern, replacement in CHURCH_PATTERNS:
        f = re.sub(pattern, replacement, f)
    return f.strip()


@_old_kwargs(zjisteno="found_on")
def parse_portal(portal, found_on=None):
    """da.fary() output -> the village record for data/fary.json."""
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
                m = re.match(r"([BMD])\s*(\d{4})\s*-\s*(\d{4})", r)
                if m:
                    kinds[RECORD_TYPE[m.group(1)]] = [int(m.group(2)), int(m.group(3))]
            books.append({"fara": parish, "cislo": k["cislo"], "druhy": kinds, "rejstrik": "index" in k["typ"],
                          "id": k["id"], "online": online and k["id"] is not None, "pozn": k.get("pozn", "")})
    if own is None:   # without unscanned books: the portal lists the own parish first
        own = next((k["fara"] for k in books if k["online"]), None)
    return {"fara": own, "portal": portal.get("portal", ""),
            "id_mista": portal.get("id_mista"), "nazev_portal": portal.get("nazev_portal", ""),
            "zjisteno": found_on or datetime.date.today().isoformat(), "knihy": books}


@_old_kwargs(zaznam="record", rok="year", druh="kind")
def matching_books(record, year=None, kind=None):
    """Books that cover the year (and the kind N/O/Z); own parish first, then by id."""
    out = []
    for k in record["knihy"]:
        ranges = [v for d, v in k["druhy"].items() if kind is None or d == kind]
        if year is not None and not any(a <= year <= b for a, b in ranges):
            continue
        if year is None and kind is not None and not ranges:
            continue
        out.append(k)
    return sorted(out, key=lambda k: (k["fara"] != record["fara"], k["id"] or 0))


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


@_old_kwargs(fary="parishes", puvodni="original")
def save_parishes(parishes, original=None):
    """Without `original` it overwrites the whole file; with it, it carries over only its own changes (parallel threads, tools/json_lock.py)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import json_lock
    json_lock.update_json(DATA_FILE, json_lock.carry_changes(original, parishes) if original is not None else
                     lambda d: (d.clear(), d.update(parishes)),
                     serialize=lambda d: json.dumps(dict(sorted(d.items())), ensure_ascii=False, indent=1) + "\n")


def _line(k):
    d = ", ".join(f"{x} {a}-{b}" for x, (a, b) in k["druhy"].items())
    status = ("index " if k["rejstrik"] else "") + (f"book {k['id']}" if k["online"] else "not scanned")
    return f"  {k['fara']} {k['cislo']}: {d} | {status}" + (f" | {k['pozn']}" if k["pozn"] else "")


def main(a):
    global ROOT, DATA_FILE
    a = list(a)
    explicit_engine = '--engine-root' in a
    if explicit_engine:
        pos = a.index('--engine-root')
        if pos + 1 >= len(a):
            raise ValueError('--engine-root requires a directory')
        ROOT = os.path.abspath(a[pos + 1])
        DATA_FILE = os.path.join(ROOT, 'data', 'fary.json')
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
            print(f"{portal['obec']} ({z['nazev_portal']}): parish {z['fara']}, {len(z['knihy'])} books")
        save_parishes(parishes, original)
        return 0
    if a[0] == "missing":
        if explicit_engine or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                               not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
    kind = a[2] if len(a) > 2 else None
    print(f"{village}: parish {z['fara']} ({z['portal']}, place {z['id_mista']}, found {z['zjisteno']})")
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
