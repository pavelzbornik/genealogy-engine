#!/usr/bin/env python3
"""Přehled far: ke které faře obec patřila a ve kterých matrikách ji hledat. Data v data/fary.json.

Farnost se neodhaduje podle nejbližšího města. Zjistí se ze stránky místa v portálu archivu (SOA Třeboň vypíše
všechny knihy, kde obec je, i cizí fary, kam se třeba vdávaly nevěsty) a uloží se, ať se hledání neopakuje.

Použití (z kořene projektu):
  fary.py <obec> [rok] [N|O|Z]   knihy obce (s rokem jen ty, které rok pokrývají; vlastní fara první)
  fary.py prevezmi <obec:velikost:…> …   převezme soubory z da.faryUloz([...]) v náhledu (tools/da_prohlizec.js)
  fary.py zapis <vstup.json> …   uloží výstup da.fary() uložený do souboru
  fary.py chybi                  obce z data/mista.json, u kterých fara ještě zjištěná není
"""
import datetime, json, os, re, sys
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOUBOR = os.path.join(ROOT, "data", "fary.json")
DRUH = {"B": "N", "M": "O", "D": "Z"}   # portál píše anglicky: birth, marriage, death
CIRKEV = [(r"Roman Catholic Church\s+", ""), (r"Evangelical Church of Czech Brethren\s+(.*)", r"\1 (evang.)")]


def _fara(nadpis):
    """„Parish registers : Roman Catholic Church Horní Záhoří“ → „Horní Záhoří“; nenaskenované knihy → None."""
    if ":" not in nadpis:
        return None
    f = nadpis.split(":", 1)[1].strip()
    for vzor, nahrada in CIRKEV:
        f = re.sub(vzor, nahrada, f)
    return f.strip()


def rozeber(portal, zjisteno=None):
    """Výstup da.fary() → záznam obce pro data/fary.json."""
    knihy, fara, vlastni = [], None, None
    for sk in portal["skupiny"]:
        f = _fara(sk["nadpis"])
        online = f is not None
        if f is None and vlastni is None:
            vlastni = fara   # „Not digitized … until 1949“ (matriční úřad) následuje hned za knihami vlastní fary
        fara = f or fara
        for k in sk["knihy"]:
            druhy = {}
            for r in k["roky"]:
                m = re.match(r"([BMD])\s*(\d{4})\s*-\s*(\d{4})", r)
                if m:
                    druhy[DRUH[m.group(1)]] = [int(m.group(2)), int(m.group(3))]
            knihy.append({"fara": fara, "cislo": k["cislo"], "druhy": druhy, "rejstrik": "index" in k["typ"],
                          "id": k["id"], "online": online and k["id"] is not None, "pozn": k.get("pozn", "")})
    if vlastni is None:   # bez nenaskenovaných knih: portál dává vlastní faru první
        vlastni = next((k["fara"] for k in knihy if k["online"]), None)
    return {"fara": vlastni, "portal": portal.get("portal", ""),
            "id_mista": portal.get("id_mista"), "nazev_portal": portal.get("nazev_portal", ""),
            "zjisteno": zjisteno or datetime.date.today().isoformat(), "knihy": knihy}


def knihy(zaznam, rok=None, druh=None):
    """Knihy, které pokrývají rok (a druh N/O/Z); vlastní fara první, pak podle id."""
    out = []
    for k in zaznam["knihy"]:
        rozsahy = [v for d, v in k["druhy"].items() if druh is None or d == druh]
        if rok is not None and not any(a <= rok <= b for a, b in rozsahy):
            continue
        if rok is None and druh is not None and not rozsahy:
            continue
        out.append(k)
    return sorted(out, key=lambda k: (k["fara"] != zaznam["fara"], k["id"] or 0))


def chybi(mista, fary):
    return [m for m in mista if m not in fary]


STAZENE = os.environ.get("FS_DOWNLOADS") or os.path.join(os.path.expanduser("~"), ".t3", "userdata", "server-browser",
                                                          "downloads")


def najdi_stazeny(slozka, velikost):
    """Soubor z da.faryUloz() ve složce stahování náhledu (bez názvu a přípony) podle velikosti v bajtech."""
    for koren, _, soubory in os.walk(slozka):
        for s in soubory:
            p = os.path.join(koren, s)
            if os.path.getsize(p) != velikost:
                continue
            try:
                v = json.load(open(p, encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(v, dict) and "skupiny" in v and "obec" in v:
                return v
    return None


def nacti():
    if not os.path.exists(SOUBOR):
        return {}
    return json.load(open(SOUBOR, encoding="utf-8"))


def uloz(fary, puvodni=None):
    """Bez `puvodni` přepíše celý soubor; s ním přenese jen vlastní změny (souběžná vlákna, tools/zamek.py)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import zamek
    zamek.uprav_json(SOUBOR, zamek.prenes_zmeny(puvodni, fary) if puvodni is not None else
                     lambda d: (d.clear(), d.update(fary)),
                     serializuj=lambda d: json.dumps(dict(sorted(d.items())), ensure_ascii=False, indent=1) + "\n")


def _radek(k):
    d = ", ".join(f"{x} {a}–{b}" for x, (a, b) in k["druhy"].items())
    stav = ("rejstřík " if k["rejstrik"] else "") + (f"kniha {k['id']}" if k["online"] else "nenaskenováno")
    return f"  {k['fara']} {k['cislo']}: {d} | {stav}" + (f" | {k['pozn']}" if k["pozn"] else "")


def main(a):
    global ROOT, SOUBOR
    a = list(a)
    explicit_engine = '--engine-root' in a
    if explicit_engine:
        pos = a.index('--engine-root')
        if pos + 1 >= len(a):
            raise ValueError('--engine-root requires a directory')
        ROOT = os.path.abspath(a[pos + 1])
        SOUBOR = os.path.join(ROOT, 'data', 'fary.json')
        del a[pos:pos + 2]
    if not a:
        print(__doc__)
        return 1
    fary = nacti()
    puvodni = json.loads(json.dumps(fary))
    if a[0] in ("zapis", "prevezmi"):
        if a[0] == "zapis":
            vstupy = [json.load(open(p, encoding="utf-8")) for p in a[1:]]
        else:   # prevezmi obec:velikost:název nebo jen velikost (výpis da.faryUloz)
            vstupy = []
            for x in a[1:]:
                v = najdi_stazeny(STAZENE, int(x.split(":")[1] if ":" in x else x))
                if v is None:
                    print(f"chybí {x} (ve složce stahování není)")
                else:
                    vstupy.append(v)
        for portal in vstupy:
            fary[portal["obec"]] = rozeber(portal)
            z = fary[portal["obec"]]
            print(f"{portal['obec']} ({z['nazev_portal']}): fara {z['fara']}, {len(z['knihy'])} knih")
        uloz(fary, puvodni)
        return 0
    if a[0] == "chybi":
        if explicit_engine or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                               not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from engine.core.ref_data import load_places_legacy_shape
            mista = load_places_legacy_shape(ROOT)
        else:
            mista = json.load(open(os.path.join(ROOT, "data", "mista.json"), encoding="utf-8"))
        for m in chybi(mista, fary):
            print(m)
        return 0
    obec = a[0]
    if obec not in fary:
        print(f"{obec}: fara zatím nezjištěná. V náhledu SOA Třeboň: await da.fary('{obec}'), pak fary.py zapis.")
        return 2
    z = fary[obec]
    rok = int(a[1]) if len(a) > 1 else None
    druh = a[2] if len(a) > 2 else None
    print(f"{obec}: fara {z['fara']} ({z['portal']}, místo {z['id_mista']}, zjištěno {z['zjisteno']})")
    for k in knihy(z, rok, druh):
        print(_radek(k))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
