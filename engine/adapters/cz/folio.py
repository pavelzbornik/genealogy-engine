#!/usr/bin/env python3
"""Folio or page → scan number: an estimate from a few pairs you have already seen in the book.

Usage:
  folio.py <scan>=<folio> [<scan>=<folio> ...] <wanted folio> [<wanted folio> ...] [--pagina]
      folio: 12 or 12r = recto of leaf 12, 12v = verso; with --pagina the numbers are page numbers (pagination), not folios.
      Example: folio.py 14=5r 31=13v 52=24r 9v 20r  → scan estimate for folio 9v and 20r

Open 2-3 scans in different parts of the book (for books kept village by village, in that village's section), write down
the scan=folio pairs, and the tool interpolates the scan linearly between the nearest known points. An offset that changes
within the book (inserted leaves, missing scans, village sections) does no harm as long as you have a pair before and after the wanted place.
Outside the known points it extends the nearest segment and warns. The result is an estimate: always check the leaf number on the scan.
Do not mix pairs from different sections with their own numbering; run the tool separately for each section.
No network, writes nothing.
"""
import functools, re, sys


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"folio.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap

FOLIO = re.compile(r"(\d+)\s*([rv]?)", re.I)


def position(text, pagina=False):
    """Position of a page in the book: folio n r = 2n, n v = 2n + 1; page (pagina) p = p."""
    m = FOLIO.fullmatch(text.strip())
    if not m or (pagina and m.group(2)):
        raise ValueError(text)
    n = int(m.group(1))
    return n if pagina else 2 * n + (m.group(2).lower() == "v")


@_old_kwargs(dvojice="pairs", cil="target")
def estimate(pairs, target):
    """(scan, note) for position target from pairs [(position, scan)] sorted by position."""
    if len(pairs) == 1:   # a single point: a double-page spread = 2 pages per scan (the most common for book scans)
        p, s = pairs[0]
        return s + (target - p) / 2, "only one pair; assuming 2 pages per scan (double-page spread). Add a second one"
    for (p0, s0), (p1, s1) in zip(pairs, pairs[1:]):
        if p0 <= target <= p1:
            return s0 + (s1 - s0) * (target - p0) / (p1 - p0), ""
    (p0, s0), (p1, s1) = pairs[:2] if target < pairs[0][0] else pairs[-2:]
    edge = pairs[0][0] if target < pairs[0][0] else pairs[-1][0]
    return s0 + (s1 - s0) * (target - p0) / (p1 - p0), f"outside the known points (by {abs(target - edge)} pages). Add a closer pair"


def main(argv):
    for s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    pagina = "--pagina" in argv
    argv = [a for a in argv if a != "--pagina"]
    if not argv or argv[0] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    known, wanted = [], []
    try:
        for a in argv:
            if "=" in a:
                s, f = a.split("=", 1)
                known.append((position(f, pagina), int(s), f.strip()))
            else:
                wanted.append((position(a, pagina), a))
    except ValueError as e:
        sys.exit(f"cannot understand \"{e}\". Write pairs as scan=folio (14=5r, 31=13v) and a wanted folio as 30r"
                 + (" (with --pagina only page numbers, without r/v)" if pagina else ""))
    if not known or not wanted:
        sys.exit("need at least one scan=folio pair and at least one wanted folio (folio.py -h)")
    known.sort()
    for (p0, s0, f0), (p1, s1, f1) in zip(known, known[1:]):
        if p0 == p1 and s0 != s1:
            sys.exit(f"folio {f0} is on two scans ({s0} and {s1}). Fix the pairs")
        if s1 < s0:
            print(f"WARNING: scan {s1} ({f1}) comes before scan {s0} ({f0}). Is it another section with its own numbering, "
                  "or a typo? Count sections separately.")
    points = [(p, s) for p, s, _ in known]
    for p, text in wanted:
        s, note = estimate(points, p)
        n = round(s)
        between = "" if abs(s - n) < 0.25 else f" (between {int(s)} and {int(s) + 1})"
        print(f"{'pagina' if pagina else 'folio'} {text} → scan ≈ {n}{between}" + (f"  - {note}" if note else ""))
    print("Estimate: check the leaf number on the scan. When it does not match, add that pair and run again.")


_DEPRECATED = {"poradi": "position", "odhad": "estimate"}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"folio.{name} is deprecated, use folio.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"folio.{old} is deprecated, use folio.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    main(sys.argv[1:])
