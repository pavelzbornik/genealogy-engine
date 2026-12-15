"""Public finding aids and AD38's 31 January 2017 nominative census inventory."""
from __future__ import annotations

import re
from pathlib import Path

from ...core.calendars import fold_ascii
from .tables_decennales import FR_CENSUS_YEARS

AD38 = "https://archives.isere.fr/"
INVENTORY = AD38 + "sites/isere-archives-fr/files/inline-files/Num_recensements_pop_internet_0.pdf"
CENSUS = AD38 + "page/recensements-de-population"
FISCAL = AD38 + "instruments-recherche/de-1800-nos-jours"
PARIS = "https://archives.paris.fr/archives-numerisees/archives-fiscales"
SOCIETIES = "https://www.geneabank.org/gensocs/indexfr.html"
PROTESTANT = ("L'Albenc", "Beaurepaire", "Besse", "Cornillon-en-Trièves", "Corps",
              "Grenoble", "Mens", "Mizoen", "La Mure", "Pont-en-Royans", "Saint-Arey",
              "Saint-Jean-d'Hérans", "Tréminis")


def key(text):
    return re.sub("[^a-z0-9]", "", fold_ascii(text))


def communes():
    result = {}
    for line in Path(__file__).with_name("ad38.tsv").read_text(encoding="utf8").splitlines():
        name, years = line.split("\t")
        result[key(name)] = name, years.split()
    result[key("La Cluze-et-Pâquier")] = result[key("Saint-Martin-de-la-Cluze")]
    return result


def coverage(place, dept=None, start=None, end=None):
    entry = communes().get(key(place)) if dept in (None, "38") else None
    name, dates = entry or (place, [])
    years = [y for y in FR_CENSUS_YEARS if (start or 0) <= y <= (end or 9999)]
    listed = {int(d) for d in dates if d.isdigit()}
    online = sorted(listed.intersection(years))
    offline = [y for y in years if entry and y >= 1911 and y not in online]
    missing = []
    if entry and name not in ("Grenoble", "Vizille", "Voiron"):
        missing = [y for y in years if y < 1896]
    if entry and name in ("Saint-Marcellin", "Pont-en-Royans", "Rives", "Roybon",
                          "Saint-Étienne-de-Saint-Geoirs", "Tullins", "Vinay"):
        missing += [y for y in years if y == 1901]
    return dict(place=name, dept="38" if entry else dept, online=online, offline=offline,
                prefecture_missing=missing, unknown=sorted(set(years)-set(online)-set(offline)),
                check_original=sorted(listed.difference(FR_CENSUS_YEARS)),
                ranges_to_check=[d for d in dates if "-" in d], indexed="unknown",
                sources=[INVENTORY, CENSUS] if entry else [],
                note="Offline means series 123 M in the reading room. Confirm individual holdings. "
                     "Municipal copies can survive gaps in the prefecture collection." if entry
                     else "No matching commune in the AD38 inventory. Check historical names.")


def source(kind, name, holder, dept, url, years=(None, None), places=(), images="unknown", indexed="unknown"):
    return dict(kind=kind, name=name, holder=holder, dept=dept, url=url, start=years[0],
                end=years[1], places=places, images=images, indexed=indexed, checked="2026-12-15")


SOURCES = [
    source("census", "AD38 nominative lists by commune", "departmental", "38", INVENTORY,
           (1836, 1906), images="yes"),
    source("census", "AD38 reading room, 123 M", "departmental", "38", CENSUS, (1911, 1962)),
    source("parish", "AD38 Protestant registers", "departmental", "38",
           AD38+"page/registres-paroissiaux-et-detat-civil", places=PROTESTANT),
    source("parish", "AD38 communion, confirmation and confraternity lists where preserved",
           "departmental", "38", AD38+"page/registres-paroissiaux-et-detat-civil"),
    source("vital", "Centre Généalogique du Dauphiné (fr cgd)", "society", "38", SOCIETIES, indexed="yes"),
    source("vital", "Centre Généalogique de Savoie", "society", "73", SOCIETIES, indexed="yes"),
    source("death", "Le Havre civilian war victims, GGHSM", "municipal", "76",
           "https://archives.lehavre.fr/rechercher-une-personne", (1939, 1945), ("Le Havre",), indexed="yes"),
    source("death", "INSEE registered deaths", "national", None,
           "https://www.data.gouv.fr/fr/datasets/fichier-des-personnes-decedees/", (1970, None),
           indexed="yes", images="no"),
    source("succession", "Paris death and succession tables (end approximate)", "municipal",
           "75", PARIS, (1791, 1953), ("Paris",), "yes"),
    source("succession", "Paris declared estates, property owners", "municipal",
           "75", PARIS, (1858, 1899), ("Paris",), "yes"),
    source("property", "Paris mortgage tables", "municipal", "75", PARIS, (1799, 1900), ("Paris",), "yes"),
    source("succession", "AD38 Enregistrement, 3 Q and W", "departmental", "38", FISCAL, (1800, None)),
    source("property", "AD38 Hypothèques, 4 Q and W", "departmental", "38", FISCAL, (1800, None)),
    source("property", "AD38 Napoleonic cadastral plans", "departmental", "38",
           "https://archivesenligne1.archives-isere.fr/cadastre", (1800, None), images="yes"),
    source("emigration", "French Lines maritime archives, consultation by arrangement",
           "archive", "76", "https://frenchlines.com/patrimoine/recherche-archives/", places=("Le Havre",)),
]


def sources(place=None, dept=None, start=None, end=None, **filters):
    known = communes()
    for row in SOURCES:
        if any(value and row[field] != value for field, value in filters.items()):
            continue
        if dept and row["dept"] and dept != row["dept"]:
            continue
        if (start or 0) > (row["end"] or 9999) or (end or 9999) < (row["start"] or 0):
            continue
        if place and row["holder"] != "national":
            if row["places"]:
                if key(place) not in map(key, row["places"]):
                    continue
            elif not dept and not (row["dept"] == "38" and key(place) in known):
                continue
        yield row


TERMS = {
    "AD": "departmental archives", "AM": "municipal archives", "BMS": "baptisms, marriages, burials",
    "NMD": "births, marriages, deaths", "TD": "ten-year index", "EC": "civil registry",
    "CM": "marriage contract", "TSA": "succession and absence tables", "RP": "parish registers or census",
    "°": "birth", "†": "death", "+": "death or addition", "x": "marriage or letter x",
    "xx": "second marriage", "ép.": "spouse", "ca": "circa",
}


def explain(text):
    pattern = r"(?<!\w)(?:AD\d{2,3}|" + "|".join(map(re.escape, TERMS)) + r")(?!\w)"
    terms = []
    for m in re.finditer(pattern, text):
        token = m.group()
        terms.append(dict(token=token, meaning=TERMS.get(token, "departmental archives "+token[2:]),
                          ambiguous=token in ("RP", "x", "+"), offset=m.start()))
    return dict(original=text, terms=terms)
