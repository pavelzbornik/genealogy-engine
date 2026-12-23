#!/usr/bin/env python3
"""Prague police registrations 1850-1914 (Národní archiv, digi.nacr.cz/prihlasky2) without a browser.

Usage (from the project root):
  police_registrations.py <Surname> [Given name] [year_from] [year_to]  -> number | surname | given name | year of birth
The surname is the start of the name without diacritics ("Kolar" finds Kolář, Kolár, Kolarik...). The years are the person's year of birth.
Without a browser the site returns only the first 20 results. When there are more, narrow the search by given name or years.
  police_registrations.py card <number> <output.jpg> <Surname> [Given name] [year_from] [year_to]
      -> downloads the card (head of family, wife with birthplace, children, addresses) from the results of the same search (numbers above 20 too)
         and prints the citation and the permalink (the portal serves the card only at 1000 x 1333 px). The tool checks that the card
         marks the person searched for. When throttling, the portal can return someone else's card; the tool then exits with an error and saves nothing.
The Czech alias karta still works until every known workspace uses the English names.
The portal throttles by IP: download cards one at a time (the brake: 1 request per 4 s).
Permalink to a card:
  https://digi.nacr.cz/prihlasky2/index.php?action=link&ref=czarch:CZ-100000010:874&karton=<K>&folium=<F>
Covers Prague I-VIII. Smíchov, Vinohrady, Žižkov, Karlín and others were separate towns until 1922, so their registrations are not here.
"""
import html, re, sys, time, unicodedata, urllib.parse, urllib.request
if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):   # show help instead of crashing
    sys.exit(__doc__.strip())
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://digi.nacr.cz/prihlasky2/"
_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
_op.addheaders = [("User-Agent", "Mozilla/5.0 (rodokmen)")]   # the rodokmen name stays on purpose, see brake.UA


def get(url, data=None):
    if data:
        data = urllib.parse.urlencode(data).encode()
    for i in range(5):   # the server sometimes does not respond
        try:
            return _op.open(url, data, timeout=40).read().decode("utf-8", "replace")
        except Exception as e:
            print("retry", i + 1, e, file=sys.stderr)
            time.sleep(5 * (i + 1))
    sys.exit("the server does not respond")


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def check_card(h, number, surname, given_name, year_from, year_to, row):
    """When throttling, the portal can return a card from another search (B-712): check the number and the searched person on the card."""
    people = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<div>(.*?)</div>",
            (re.search(r'<div class="seznam_lidi">(.*?</div>)</div>', h, re.S) or re.search("()", "")).group(1))]
    person = re.search(r'<div class="seznam_lidi">.*?<strong>(.*?)</strong>', h, re.S)
    person = html.unescape(re.sub(r"<[^>]+>", "", person.group(1))).strip() if person else ""
    c = re.search(r"záznam č\.\s*(\d+)", h)
    problems = []
    if not c or c.group(1) != str(number):
        problems.append(f"the portal shows record no. {c.group(1) if c else '?'}, not {number}")
    words, year = re.findall(r"[^\s()]+", strip_accents(person)), re.search(r"\((\d{4})\)\s*$", person)
    if not person:
        problems.append("the card does not mark the person searched for")
    else:
        if not any(w.startswith(strip_accents(surname)) for w in words):
            problems.append(f"the marked person \"{person}\" does not have the surname \"{surname}...\"")
        if given_name and not any(w.startswith(strip_accents(given_name)) for w in words):
            problems.append(f"the marked person \"{person}\" does not have the given name \"{given_name}...\"")
        if year and ((year_from and int(year.group(1)) < int(year_from)) or (year_to and int(year.group(1)) > int(year_to))):
            problems.append(f"the year of birth {year.group(1)} is outside {year_from}-{year_to}")
        if row and (strip_accents(row[1]) not in strip_accents(person) or row[3] and row[3] not in person
                    or row[2].strip() and strip_accents(row[2].strip()) not in words):
            problems.append(f"the results list \"{row[1]} {row[2]} ({row[3]})\" under no. {number}, the card shows \"{person}\"")
    if problems:
        sys.exit("The card does NOT MATCH the search. The portal is probably throttling and returned someone else's card. "
                 "Do not record anything; try again later (the whole search).\n  " + "\n  ".join(problems)
                 + (f"\n  on the card: {', '.join(people)}" if people else ""))
    return people


def download_card(session, number, out, check_args):
    h = get(f"{BASE}?session={session}&action=image&record={number}")
    m = re.search(r'src="images/((\d+)-(\d+)\.jpg)"', h, re.I)   # .JPG too
    if not m:
        sys.exit(f"card no. {number} not found (is the number from this search?)")
    people = check_card(h, number, *check_args)
    for i in range(5):
        try:
            data = _op.open(BASE + "images/" + m.group(1), timeout=60).read()
            break
        except Exception as e:
            print("retry", i + 1, e, file=sys.stderr)
            time.sleep(5 * (i + 1))
    else:
        sys.exit("the server does not respond")
    if not data.startswith(b"\xff\xd8"):   # when throttling, the portal returns an error page instead of the image
        sys.exit("the portal did not return the card image (throttling?). Try again later; nothing was saved")
    with open(out, "wb") as f:
        f.write(data)
    k, fo = int(m.group(2)), int(m.group(3))
    print(out, f"- Národní archiv, Policejní ředitelství I, konskripce, karton {k}, obraz {fo}")
    print("on the card:", ", ".join(people), "(marked = the person searched for; still check by reading)")
    print(f"link: {BASE}index.php?action=link&ref=czarch:CZ-100000010:874&karton={k}&folium={fo}")


RX = re.compile(r'record=(\d+)">([^<]*)</a></td>\s*<td class="table_jmeno">([^<]*)</td>\s*<td class="table_rok">([^<]*)<')


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    args = sys.argv[1:]
    card = None
    if args[0] in ("card", "karta"):   # karta: Czech alias, kept until every known workspace has moved on
        if len(args) < 4 or not args[1].isdigit():
            sys.exit(__doc__)
        card, args = (args[1], args[2]), args[3:]
    a = args + ["", "", ""]
    surname, given_name, year_from, year_to = a[0], a[1], a[2], a[3]
    m = re.search(r"session=([0-9a-f]+)", get(BASE))
    if not m:
        sys.exit("could not open the search (has the site changed?)")
    h = get(BASE + "?session=" + m.group(1),
            {"prijmeni": surname, "jmeno": given_name, "action": "hledani2", "odroku": year_from, "doroku": year_to})
    if card:
        rows = {r[0]: r for r in RX.findall(h)}
        return download_card(m.group(1), *card, (surname, given_name, year_from, year_to, rows.get(card[0])))
    m = re.search(r"záznamů:\s*(\d+)", h)
    n = int(m.group(1)) if m else 0
    print(f"# {surname} {given_name} {year_from}-{year_to}: {n} records")
    for r in RX.findall(h):
        print("\t".join(x.strip() for x in r))
    if n > 20:
        print(f"# showing only 20 of {n}. Narrow the search by given name or years of birth")


if __name__ == "__main__":
    main()
