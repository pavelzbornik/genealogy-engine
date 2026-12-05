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
import re, sys

FOLIO = re.compile(r"(\d+)\s*([rv]?)", re.I)


def poradi(text, pagina=False):
    """Position of a page in the book: folio n r = 2n, n v = 2n + 1; page (pagina) p = p."""
    m = FOLIO.fullmatch(text.strip())
    if not m or (pagina and m.group(2)):
        raise ValueError(text)
    n = int(m.group(1))
    return n if pagina else 2 * n + (m.group(2).lower() == "v")


def odhad(dvojice, cil):
    """(scan, note) for position cil from pairs [(position, scan)] sorted by position."""
    if len(dvojice) == 1:   # a single point: a double-page spread = 2 pages per scan (the most common for book scans)
        p, s = dvojice[0]
        return s + (cil - p) / 2, "only one pair; assuming 2 pages per scan (double-page spread). Add a second one"
    for (p0, s0), (p1, s1) in zip(dvojice, dvojice[1:]):
        if p0 <= cil <= p1:
            return s0 + (s1 - s0) * (cil - p0) / (p1 - p0), ""
    (p0, s0), (p1, s1) = dvojice[:2] if cil < dvojice[0][0] else dvojice[-2:]
    hrana = dvojice[0][0] if cil < dvojice[0][0] else dvojice[-1][0]
    return s0 + (s1 - s0) * (cil - p0) / (p1 - p0), f"outside the known points (by {abs(cil - hrana)} pages). Add a closer pair"


def main(argv):
    for s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    pagina = "--pagina" in argv
    argv = [a for a in argv if a != "--pagina"]
    if not argv or argv[0] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    zname, hledane = [], []
    try:
        for a in argv:
            if "=" in a:
                s, f = a.split("=", 1)
                zname.append((poradi(f, pagina), int(s), f.strip()))
            else:
                hledane.append((poradi(a, pagina), a))
    except ValueError as e:
        sys.exit(f"cannot understand \"{e}\". Write pairs as scan=folio (14=5r, 31=13v) and a wanted folio as 30r"
                 + (" (with --pagina only page numbers, without r/v)" if pagina else ""))
    if not zname or not hledane:
        sys.exit("need at least one scan=folio pair and at least one wanted folio (folio.py -h)")
    zname.sort()
    for (p0, s0, f0), (p1, s1, f1) in zip(zname, zname[1:]):
        if p0 == p1 and s0 != s1:
            sys.exit(f"folio {f0} is on two scans ({s0} and {s1}). Fix the pairs")
        if s1 < s0:
            print(f"WARNING: scan {s1} ({f1}) comes before scan {s0} ({f0}). Is it another section with its own numbering, "
                  "or a typo? Count sections separately.")
    body = [(p, s) for p, s, _ in zname]
    for p, text in hledane:
        s, pozn = odhad(body, p)
        n = round(s)
        rozpeti = "" if abs(s - n) < 0.25 else f" (between {int(s)} and {int(s) + 1})"
        print(f"{'pagina' if pagina else 'folio'} {text} → scan ≈ {n}{rozpeti}" + (f"  - {pozn}" if pozn else ""))
    print("Estimate: check the leaf number on the scan. When it does not match, add that pair and run again.")


if __name__ == "__main__":
    main(sys.argv[1:])
