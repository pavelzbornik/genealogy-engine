"""French finding aids and evidence for departmental census holdings."""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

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


def _place_key(text):
    # INSEE persists surname keys, so expand ligatures only for catalogue lookups.
    return key((text or "").lower().replace("œ", "oe").replace("æ", "ae"))


@lru_cache(maxsize=1)
def communes():
    result = {}
    for line in Path(__file__).with_name("ad38.tsv").read_text(encoding="utf8").splitlines():
        name, years = line.split("\t")
        result[_place_key(name)] = name, years.split()
    result[_place_key("La Cluze-et-Pâquier")] = result[_place_key("Saint-Martin-de-la-Cluze")]
    return result


RHONE = "https://archives.rhone.fr/"
SAVOIE = "https://archives.savoie.fr/"
CENSUS_PORTALS = {"69": RHONE, "73": SAVOIE}
CENSUS_FORMS = {"69": "e47668b4-15f2-4292-9287-9741bdf15f04",
                "73": "262dc5f5-3872-4313-bb85-edc4281ebb1b"}
RHONE_LISTS = RHONE + "document/aide-a-la-recherche-recensement"
OFFICES = RHONE + "document/nouvelle-version-liste-des-bureaux-de-l-enregistrement"
SAVOIE_CENSUS = SAVOIE + "page/les-recensements-de-population-1866-1975-"


@lru_cache(maxsize=1)
def _holdings():
    """Index the archive forms by historical name. Keep the original label for Ligéo."""
    result = {}
    with Path(__file__).with_name("ad69-73.tsv").open(encoding="utf8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            name = row["form_label"].split(" (")[0]
            result.setdefault(_place_key(name), {})[row["department"]] = row
    result[_place_key("Beaufort-sur-Doron")] = {"73": result[_place_key("Beaufort")]["73"]}
    result[_place_key("Châtillon")] = {"69": result[_place_key("Châtillon-d'Azergues")]["69"]}
    return result


def _departments(place):
    name = _place_key(place)
    return sorted(set(_holdings().get(name, {})) | ({"38"} if name in communes() else set()))


def _search(form_url, label, field="Geographic"):
    query = urlencode({"formUuid": form_url.rsplit("/", 1)[1], "0-controlledAccess" + field + "Name": label,
                       "resultsPerPage": 80, "sort": "date_asc"})
    return form_url.split("search/form/")[0] + "search/results?" + query


def _local_coverage(place, dept, start, end):
    entry = _holdings().get(_place_key(place), {}).get(dept)
    form = CENSUS_FORMS[dept]
    portal = CENSUS_PORTALS[dept]
    urls = [portal + "search/form/" + form]
    if entry:
        urls.insert(0, _search(urls[0], entry["form_label"]))
    if dept == "73":
        # Individual returns can predate the guide's general start in 1876.
        early = entry["online"].split() if entry else []
        years = [y for y in FR_CENSUS_YEARS if y >= 1876 or str(y) in early] + [1954, 1962, 1968, 1975]
        urls.append(SAVOIE_CENSUS)
    else:
        years = FR_CENSUS_YEARS + [1954, 1958, 1962]
        urls.append(RHONE_LISTS)
    years = [y for y in years if (start or 0) <= y <= (end or 9999)]

    def verified(field):
        values = entry[field].split() if entry else []
        return [y for y in years if str(y) in values]

    online, offline = verified("online"), verified("reading_room")
    return dict(place=entry["form_label"].split(" (")[0] if entry else place, dept=dept,
                online=online, offline=offline, listed=verified("listed_only"),
                unknown=sorted(set(years)-set(online)-set(offline)), prefecture_missing=[],
                check_original=[], ranges_to_check=[], indexed="unknown", sources=urls,
                note="Listed years have a catalogue entry but unconfirmed scan access. "
                     "Unknown years may survive. Check the commune search and the separate name index."
                     if entry else "No commune match. Check historical names in the departmental form.")


def _department_for(place, dept):
    departments = _departments(place) if place else []
    if not dept and len(departments) > 1:
        raise ValueError("Multiple communes match. Specify --dept " + " or ".join(departments))
    return dept or (departments[0] if departments else None), departments


# AD69 directs pre-transfer census searches to AD38. Other forms have their own labels.
DECINES = "DECINES-CHARPIEU"
TRANSFER = "AD69 directs census searches for communes transferred in 1967 to Isère (AD38)."
CENSUS69 = RHONE + "search/form/" + CENSUS_FORMS["69"]


def coverage(place, dept=None, start=None, end=None):
    dept, _ = _department_for(place, dept)
    if dept == "69" and _place_key(place) == _place_key(DECINES):
        result = coverage(place, "38", start, end)
        result["note"] = TRANSFER + " " + result["note"]
        result["sources"].append(CENSUS69)
        return result
    if dept in CENSUS_FORMS:
        return _local_coverage(place, dept, start, end)
    entry = communes().get(_place_key(place)) if dept == "38" else None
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
                     else "No matching commune in the census inventories. Check historical names.")


def source(kind, name, holder, dept, url, years=(None, None), places=(), images="unknown", indexed="unknown"):
    return dict(kind=kind, name=name, holder=holder, dept=dept, url=url, start=years[0],
                end=years[1], places=places, images=images, indexed=indexed, checked="2026-12-15")


VITAL69 = RHONE + "search/form/dde23a8f-cc71-4300-9805-bda67eec1ac0"
CAD69 = RHONE + "search/form/d3d734fa-1bb7-4a4b-9e7a-7df32550f3f5"
EN69 = RHONE + "search/form/13ebf113-b0f8-4522-b3cf-af00e0367822"
VITAL73 = SAVOIE + "page/l-etat-civil-1501-1951-"
CAD73 = SAVOIE + "page/cadastre-1728-1988-"
EN73 = SAVOIE + "page/enregistrement-1795-1815-1860-1986-"
HYP73 = SAVOIE + "page/hypotheques-1860-1955-"
LYON = "https://recherches.archives-lyon.fr/page/registres-d-etat-civil"


def _department(kind, dept, name, url, years, images, indexed="unknown", **details):
    return dict(source(kind, "AD" + dept + " " + name, "departmental", dept, url, years,
                       images=images, indexed=indexed), **details)


REGIONAL = [
    _department("vital", "69", "Décines-Charpieu civil register search", VITAL69, (1792, 1982), "unknown",
                places=(DECINES,), search_url=_search(VITAL69, DECINES), checked="2026-12-16"),
    _department("property", "69", "Décines-Charpieu cadastre search", CAD69, (1808, None), "unknown",
                places=(DECINES,), search_url=_search(CAD69, DECINES, "Corporate"), checked="2026-12-16"),
    _department("census", "73", "Bourget-en-Huile nominative list", SAVOIE + "ark:/77293/d58q3hktm72s",
                (1872, 1872), "yes", places=("Bourget-en-Huile",), reference="6M 654", checked="2026-12-16"),
    _department("census", "69", "6 M nominative lists by commune", CENSUS69,
                (1836, 1936), "yes", "partial"),
    _department("census", "69", "Lists after 1936, check access by commune", RHONE_LISTS, (1946, 1962), "unknown"),
    dict(source("census", "SOCFACE Rhône name index, search scans separately", "national", "69",
                "https://francearchives.gouv.fr/basedenoms_recensement", (1836, 1936), images="no", indexed="yes"),
         evidence=CENSUS69),
    _department("census", "73", "French lists from 1876, gaps by commune", SAVOIE_CENSUS, (1876, 1946), "yes",
                "partial", search_url=SAVOIE + "search/form/" + CENSUS_FORMS["73"]),
    source("census", "AD73 Chambéry North and South", "departmental", "73", SAVOIE_CENSUS,
           (1866, 1866), ("Chambéry",), "yes"),
    _department("census", "73", "Reading room lists", SAVOIE_CENSUS, (1954, 1975), "no"),
    _department("parish", "69", "Parish registers outside Lyon", VITAL69, (1527, 1792), "yes", "partial"),
    _department("vital", "69", "Civil registers outside Lyon, births to 1925, marriages to 1950, deaths to 1953",
                VITAL69, (1792, 1953), "yes", "partial"),
    _department("vital", "69", "Ten-year tables outside Lyon", VITAL69, (1792, 1982), "yes"),
    source("parish", "Lyon municipal parish registers", "municipal", "69", LYON,
           (1532, 1792), ("Lyon",), "yes"),
    source("vital", "Lyon municipal civil registers, dates vary by act", "municipal", "69", LYON,
           (1792, 1999), ("Lyon",), "yes"),
    _department("parish", "73", "Parish registers", VITAL73, (1501, 1921), "yes"),
    _department("vital", "73", "Civil registers and ten-year tables, check 1925 access", VITAL73,
                (1792, 1925), "yes"),
    _department("vital", "73", "Civil registers in reading room, tables through 1942", VITAL73,
                (1925, 1951), "no"),
    _department("property", "69", "Cadastre parcel overview", RHONE + "ark:/28729/v49xmbc3fslg",
                (1826, 1826), "yes", places=("Haute-Rivoire",), reference="3P738"),
    _department("property", "69", "État de sections", RHONE + "ark:/28729/9zhtqrvgmkd4",
                (1827, 1827), "yes", places=("Haute-Rivoire",), reference="3P112/1"),
    _department("property", "69", "Owner accounts, folios 1-520", RHONE + "ark:/28729/1bwmn3gx6259",
                (1827, 1914), "unknown", places=("Haute-Rivoire",), reference="3P112/2"),
    _department("property", "69", "Owner accounts, folios 521-1040 and alphabetical table",
                RHONE + "ark:/28729/9dj1t4mwv8hb", (1827, 1914), "unknown",
                places=("Haute-Rivoire",), reference="3P112/3"),
    _department("property", "73", "Sardinian mappe, copy", SAVOIE + "ark:/77293/lczp7h0gkbm6",
                (1732, 1732), "yes", places=("Hauteluce",), reference="C 3000"),
    _department("property", "73", "French and revised cadastre plans", SAVOIE + "ark:/77293/mt6hxp4clqfw",
                (1934, 1934), "yes", places=("Hauteluce",), reference="3P 7442"),
    _department("property", "69", "3 P Napoleonic cadastre plans", CAD69, (1808, 1838), "yes"),
    _department("property", "69", "Cadastre matrices, selected volumes only", CAD69, (1808, None), "partial"),
    _department("property", "69", "Revised cadastre plans", CAD69, (1931, 2004), "yes"),
    _department("property", "69", "4 Q Hypothèques, tables and directories",
                RHONE + "search/form/4ae27743-ccab-46d6-8643-b099e595c8e9", (1799, 1955), "yes"),
    _department("property", "73", "Sardinian and French cadastre plans", CAD73, (1728, 1988), "yes"),
    _department("property", "73", "Cadastre matrices in reading room", CAD73, (1728, 1988), "no"),
    _department("property", "73", "Hypothèques, finding aids", HYP73, (1860, 1955), "yes"),
    _department("property", "73", "Hypothèques, transcriptions in reading room", HYP73, (1860, 1955), "no"),
    _department("succession", "69", "3 Q Enregistrement, alphabetical tables only", EN69, (1791, 1969),
                "yes", office_directory=OFFICES),
    _department("succession", "69", "3 Q declarations, request originals", EN69, (1791, 1969), "no"),
    _department("succession", "73", "Enregistrement, revolutionary period", EN73, (1795, 1815), "unknown"),
    _department("succession", "73", "3 Q succession tables, selected volumes", EN73, (1860, 1986), "partial"),
    _department("succession", "73", "Declarations in reading room", EN73, (1860, 1986), "no"),
    _department("succession", "69", "Succession table, May 1849 to September 1857",
                RHONE + "ark:/28729/lr3840zb76cx", (1849, 1857), "yes", reference="3Q45/650",
                office="Saint-Laurent-de-Chamousset"),
    _department("succession", "73", "Succession table, October 1872 to December 1884",
                SAVOIE + "ark:/77293/ql9hsr3b56md", (1872, 1884), "yes", reference="3Q23 2",
                office="Beaufort", places=("Hauteluce", "Beaufort", "Beaufort-sur-Doron")),
]


SOURCES = [
    *REGIONAL,
    dict(source("naturalisation", "Archives nationales naturalisation decrees, January–March 1928",
                "national", None,
                "https://francearchives.gouv.fr/fr/findingaid/b2e501e43a6aa2002848867d3fa80c56bffdcdcf",
                (1928, 1928), images="partial", indexed="partial"),
         reference="BB/34/462", finding_aid="FRAN_IR_057671",
         catalogue_url="https://www.siv.archives-nationales.culture.gouv.fr/siv/IR/FRAN_IR_057671",
         parent_url="https://francearchives.gouv.fr/findingaid/57aeb73eadb06c61850fc238d0b5dbb4df5eb55c",
         date_start="1928-01-05", date_end="1928-03-27", checked="2026-12-17",
         note="Search surname notices on FranceArchives or in the SIV catalogue, including women's maiden and married names. "
              "Read the linked decree image to verify names and dates: catalogue transcription errors occur. "
              "The decree and its BB/11 application dossier are separate sources. Locate the dossier's shelfmark "
              "from its file number; a digitised decree does not establish online dossier access. "
              "Only this register's date range is verified; name indexing and image coverage are partial."),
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
    requested_dept = dept
    dept, departments = _department_for(place, dept)
    local = _holdings().get(_place_key(place), {}).get(dept) if place else None
    office = local["office_1790_1969"] if local else "-"
    for row in SOURCES:
        if any(value and row[field] != value for field, value in filters.items()):
            continue
        # A named collection supplies its own jurisdiction, independent of census membership.
        jurisdiction = requested_dept if row["places"] else dept
        if dept == "69" and _place_key(place) == _place_key(DECINES) and row["kind"] == "census":
            jurisdiction = "38"
            row = dict(row, evidence=CENSUS69, note=TRANSFER)
        if jurisdiction and row["dept"] and jurisdiction != row["dept"]:
            continue
        if (start or 0) > (row["end"] or 9999) or (end or 9999) < (row["start"] or 0):
            continue
        if place and row["dept"]:
            if row["places"]:
                if _place_key(place) not in map(_place_key, row["places"]):
                    continue
            elif not jurisdiction or (departments and jurisdiction not in departments):
                continue
            if local and local["form_label"] == "CHATILLON-D'AZERGUES" and row["url"] in (VITAL69, CENSUS69):
                row = dict(row, search_url=_search(row["url"], local["form_label"]))
            if _place_key(place) == "lyon" and row["url"] == VITAL69:
                continue
            if row["dept"] == "69" and row["kind"] == "succession":
                if row.get("office") and row["office"] != office:
                    continue
                if office != "-":
                    row = dict(row, office=office, office_directory=OFFICES)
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
