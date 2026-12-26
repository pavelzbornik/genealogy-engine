"""Cited collection ranges. A span alone never establishes surviving years."""
import re

from ..fr.catalogue import key
from ..it import aosta

ALIASES = {
    "Praha": ("Prag", "Prague"), "Brno": ("Brünn",), "Opava": ("Troppau",),
    "Wien": ("Vídeň", "Vienna"), "Trieste": ("Trst", "Triest"),
    "Firenze": ("Florence", "Florenz"), "Aosta": ("Aoste",),
    "Introd": (), "Ivrea": ("Ivrée",), "Condino": (), "Trentino": ("Trentin",),
    "Noriglio": (), "Trento": ("Trient",), "Bolzano": ("Bozen",),
}
NAMES = {key(n): place for place, names in ALIASES.items() for n in (place, *names)}


def canonical(place):
    return NAMES.get(key(place), place)


def collection(country, place, kind, holder, reference, url, access, start=None, end=None,
               *, language=None, note="", years=()):
    return dict(country=country, place=place, kind=kind, holder=holder, reference=reference,
                url=url, access=access, start=start, end=end, years=list(years), note=note,
                language=language or {"cz": "cs", "at": "de", "it": "it"}[country])


TRIESTE = "https://archiviodistatotrieste.it/servizi/guida-alle-ricerche/ricerche-anagrafiche/"
WIEN = "https://www.wien.gv.at/bildung/wiener-stadt-landesarchiv-recherche-nach-personen"
BRNO = "https://archiv.brno.cz/digitalni-badatelna"
MIGRATION = "https://www.oesta.gv.at/benutzung/Recherche-zu-Hause/forschungshinweise/allgemeines-verwaltungsarchiv.html"
COURTS = "https://www.ahmp.cz/index.html?mid=142"
TRENTINO = "https://www.natitrentino.mondotrentino.net/I-registri-parrocchiali/I-registri-mancanti"

SOURCES = [
    collection("cz", "Praha", "residence", "Národní archiv", "Policejní ředitelství I, konskripce",
               "https://digi.nacr.cz/prihlasky2/", "name index and scans", 1850, 1914),
    collection("cz", "Praha", "residence", "AHMP", "Soupis pražského obyvatelstva",
               "https://www.ahmp.cz/index.html?mid=83", "partial scans", 1830, 1949,
               note="Try phonetic spellings. Unscanned entries can require paid research."),
    collection("cz", "Praha", "succession", "AHMP", "Pražské okresní soudy", COURTS, "inventory", 1850, 1855),
    collection("cz", "Praha", "succession", "AHMP", "Městské delegované soudy civilní", COURTS,
               "inventory", 1855, 1928, note="Main series ends in 1926. Check later exceptions."),
    collection("cz", "Brno", "census", "AMB", "Sčítání lidu", BRNO, "partial scans", 1850, 1921,
               note="1910 in reading room only."),
    collection("cz", "Brno", "census", "AMB", "Sčítání lidu 1910", BRNO, "reading room", 1910, 1910, years=(1910,)),
    collection("cz", "Brno", "residence", "AMB", "Adresáře města Brna",
               "https://archiv.brno.cz/w/adresare-mesta-brna", "selected PDFs", 1779, 1946),
    *[collection("cz", "Opava", kind, "Zemský archiv v Opavě", ref,
                 "https://www.archives.cz/web/digitalni_badatelna/", "catalogue")
      for kind, ref in [("census", "Sčítání"), ("parish", "Matriky"), ("property", "Pozemkové knihy")]],
    collection("cz", None, "parish", "Národní archiv", "HBMa, HBM",
               "https://na.gov.cz/verejnost/studium-v-narodnim-archivu/archivni-soubory-on-line/zidovske-matriky",
               "guide", 1784, 1949, note="Jewish community registers and control copies."),
    collection("cz", None, "property", "ÚAZK", "Stabilní katastr",
               "https://www.cuzk.gov.cz/Urady/Zememericky-urad/Dalsi-informace/UAZK/Prohlizeni-archivalii,-archivni-mapy.aspx",
               "map viewer"),
    collection("cz", "Praha", "emigration", "Národní archiv", "Konskripce, domicile and addresses",
               "https://digi.nacr.cz/prihlasky2/files/konskripce_navod_V02.pdf", "guide", 1850, 1914),
    *[collection("it", "Introd", kind, "SIAS", ref, "https://n2t.net/ark:/22580/ca_" + code,
                 "on request", start, end, language="fr", note="Series span only. Ask which units survive.")
      for kind, ref, code, start, end in [
          ("census", "Dénombrements de la population de la Commune, 13 units", "12249624", 1858, 1882),
          ("property", "Cadastre, 18 units", "12249570", 1731, 1897),
          ("military", "Military registers and documents", "12249615", 1792, 1899)]],
    collection("it", "Aosta", "military", "AS Torino", aosta.TITLE, aosta.URL,
               "inventory only", aosta.FIRST, aosta.LAST, note="See page 1 for districts and office changes."),
    collection("it", "Ivrea", "military", "AS Torino", "Distretto militare di Ivrea, ruoli matricolari",
               "https://archiviodistatotorino.beniculturali.it/SalaStudio/fondi.php?id=512229",
               "scanned rubriche", 1846, 1926, note="Check individual class availability."),
    *[collection("it", "Trieste", kind, "AS Trieste", ref, TRIESTE, access, start, end)
      for kind, ref, access, start, end in [
          ("residence", "Fogli di famiglia", "inventory", 1857, 1883),
          ("residence", "Serie degli scartissimi", "inventory", 1884, 1914),
          ("death", "Indici coevi dei deceduti", "inventory", 1857, 1923),
          ("parish", "Diocesan copies", "guide", 1833, 1941),
          ("civil", "Italian consular acts for Italian citizens", "guide", 1867, 1915),
          ("civil", "Comune, stato civile", "municipal enquiry", 1924, None)]],
    collection("it", "Trentino", "parish", "Provincia autonoma di Trento", "Nati in Trentino",
               TRENTINO, "name index", 1815, 1923, note="Personal noncommercial use. Check missing registers."),
    collection("it", "Condino", "parish", "Provincia autonoma di Trento", "Nati in Trentino",
               TRENTINO, "gap", 1815, 1919),
    collection("it", "Noriglio", "parish", "Provincia autonoma di Trento", "Nati in Trentino",
               TRENTINO, "incomplete", 1852, 1869),
    collection("it", "Firenze", "property", "ASFi", "N/495, Ipoteche, p. 153 Eredità Castagni",
               "https://archiviodistatofirenze.cultura.gov.it/asfi/fileadmin/risorse/allegati_inventari_on_line/Amm_registro_aziende_riunite.pdf",
               "PDF inventory", 1815, 1863, note="n. nuovo 36, n. vecchio 108, casella 384. Request the original."),
    collection("it", "Firenze", "succession", "ASFi", "Notarile moderno, Mandate dei testamenti",
               "https://archiviodistatofirenze.cultura.gov.it/asfi/strumenti/inventari-on-line/inventari-n",
               "inventory", 1570, 1808, note="Check quarterly bundles by notary and date."),
    collection("it", None, "succession", "European e-Justice", "Successioni",
               "https://e-justice.europa.eu/topics/family-matters-inheritance/inheritance/succession/it_it",
               "modern guide", note="Verify historical office and holdings separately."),
    collection("it", None, "emigration", "CISEI", "Emigration databases",
               "https://www.ciseionline.it/2012/index.asp", "name index", note="Full records require membership."),
    collection("at", "Wien", "residence", "Wienbibliothek", "Lehmann AT-WBR-127021",
               "https://www.digital.wienbibliothek.at/wbrobv/periodical/titleinfo/2316398",
               "public domain scans and OCR", 1859, 1922, years=(1910, 1912, 1913), note="Selected editions."),
    collection("at", "Wien", "residence", "WStLA", "Meldeunterlagen",
               "https://www.wien.gv.at/amtswege/auskunft-historische-meldeunterlagen",
               "enquiry", 1904, 1975, note="Approximate. Check deregistration conditions."),
    collection("at", "Wien", "death", "WStLA", "Totenbeschreibamt B1",
               "https://www.geschichtewiki.wien.gv.at/Totenbeschauprotokoll", "indexed scans", 1648, 1920,
               note="Gaps. Check month and district from 1892 to June 1917, then surname and next vowel."),
    collection("at", "Wien", "succession", "WStLA", "Verlassenschaften und Testamente", WIEN,
               "reading room", 1783, 1975, note="Approximate end. Supply last address."),
    collection("at", "Wien", "civil", "Standesamt", "Civil marriage", WIEN, "enquiry", 1938,
               note="From 1 August 1938."),
    collection("at", "Wien", "civil", "Standesamt", "Civil birth and death", WIEN, "enquiry", 1939,
               note="From 1 January 1939."),
    collection("at", None, "parish", "Matricula", "Parish registers",
               "https://data.matricula-online.eu/de/nutzungsbedingungen/", "ask before automated retrieval"),
    collection("at", "Wien", "property", "Wien Geschichte Wiki", "Franziszeischer Kataster",
               "https://www.geschichtewiki.wien.gv.at/Franziszeischer_Kataster",
               "guide", note="Check the cadastral municipality and survey date. Hernals has a plan dated 1819."),
    collection("at", None, "property", "Justiz", "Grundbuch",
               "https://www.justiz.gv.at/service/datenbanken/grundbuch.96c.de.html",
               "paid", note="Owner directory requires legal interest."),
    collection("at", "Trieste", "emigration", "ÖStA", "k.k. Handelsministerium, passenger lists",
               MIGRATION, "inventory", 1912, 1914),
    collection("at", None, "emigration", "ÖStA", "Hofkammerarchiv, settlement indexes",
               MIGRATION, "inventory", 1701, 1800, note="State-funded settlement only."),
]

TERMS = {
    "cz": {"N": "birth", "O": "marriage", "Z": "death", "čp.": "house number",
           "inv. č.": "inventory number", "sign.": "shelfmark", "kart.": "box",
           "k. ú.": "cadastral municipality", "č. j.": "reference number"},
    "it": {"ASFi": "Florence State Archive", "b.": "bundle", "fasc.": "file",
           "reg.": "register", "c.": "leaf or carta (check the inventory)", "n. d'ordine": "unit number",
           "all.": "supporting papers", "rep.": "repertory"},
    "at": {"WStLA": "Vienna City and Provincial Archives", "ÖStA": "Austrian State Archives",
           "Pfarre": "parish", "Bd.": "volume", "fol.": "leaf", "KG": "cadastral municipality",
           "EZ": "land register entry", "Gst.-Nr.": "parcel number"},
}


def explain(country, text):
    glossary = dict(TERMS[country], pag="page", **{"p.": "page", "img.": "image"})
    pattern = r"(?<!\w)(?:" + "|".join(map(re.escape, glossary)) + r")(?!\w)"
    unknown = re.findall(r"[^\W\d_]+", re.sub(pattern, " ", text))
    return dict(original=text, unknown=unknown, terms=[dict(token=t, meaning=glossary[t], ambiguous=" or " in glossary[t])
                                      for t in re.findall(pattern, text)])


def lookup(country, place, start, end, kind=None, district=None):
    city = canonical(place) if place else None
    rows = []
    historical = []
    if city == "Trieste" and (start or 1) <= 1918:
        historical = ["Triest", "Trst"]
    if city in ("Wien", "Brno", "Praha") and (start or 1) <= 1918:
        historical = [ALIASES[city][0]]
    mandamento = aosta.TOWNS.get(key(city)) if country == "it" and city and kind in (None, "military") else None
    for row in SOURCES:
        if row["country"] != country or (kind and row["kind"] != kind):
            continue
        regional = mandamento and row["kind"] == "military" and row["place"] in ("Ivrea", "Aosta")
        if city and row["place"] not in (None, city) and not regional:
            continue
        if (row["end"] or 9999) < (start or 1) or (row["start"] or 1) > (end or 9999):
            continue
        if row["place"] == "Brno" and row["kind"] == "census" and start == end == 1910 and not row["years"]:
            continue
        rows.append(dict(row, years=[y for y in row["years"] if (start or 1) <= y <= (end or 9999)]))
    gaps = []
    if not rows or (city and not (mandamento and kind == "military") and not any(r["place"] == city for r in rows)):
        gaps.append("Local holdings unknown. Verify the historical jurisdiction.")
    broad = bool(city and key(city) in ("austria", "osterreich", "rakousko", "austriahungary",
                                    "bohemia", "cechy", "bohmen", "moravia", "morava",
                                    "mahren", "czechoslovakia", "ceskoslovensko"))
    if broad:
        rows.clear()
        gaps.append("Specify a town and district. A historical region alone cannot identify the custodian.")
    result = dict(place=place, canonical=city, district=district, start=start, end=end, sources=rows,
                gaps=gaps, historical_names=historical, needs_place=broad, unlisted_years="unknown")
    if mandamento:
        info = result["conscription"] = aosta.report(mandamento, start, end)
        first, last = info["decision_span"]
        if (start and start < first) or (end and end > last) or (start and start > last) or (end and end < first):
            gaps.append(f"The inventory lists board decisions only within {first}–{last}.")
        if info["unlisted_decisions"]:
            gaps.append("Board decisions unlisted for " + ", ".join(map(str, info["unlisted_decisions"])))
        if (start and start < aosta.FIRST) or (end and end > aosta.LAST) or (start and start > aosta.LAST):
            gaps.append("Aosta unit coverage is limited to 1792–1904. Verify other classes separately.")
    return result


COURT_DISTRICTS = [
    (1855, 1926, "Malá Strana a Hradčany"),
    (1855, 1883, "Staré Město, Josefov, Nové Město a Vyšehrad"),
    (1884, 1926, "Staré Město a Josefov"),
    (1884, 1926, "Horní Nové Město"),
    (1896, 1926, "Dolní Nové Město"),
    (1905, 1928, "Holešovice-Bubny"),
]

STEPS = {
    "succession": {
        "cz": "Use the last residence to locate the okresní soud and pozůstalostní spisy. For earlier estates check vrchnostenská správa and sirotčí knihy.",
        "at": "Find the last address in the Totenbeschauprotokoll or Meldeunterlagen. Request Verlassenschaftsakten and wills from the responsible Bezirksgericht or archive.",
        "it": "Identify the ufficio del registro by last domicile. Request the dichiarazione di successione and check testamenti and atti notarili.",
    },
    "property": {
        "cz": "Match čp. to a parcel in the stabilní katastr by katastrální území. Follow pozemková kniha transfers to the deed.",
        "it": "Locate foglio and particella in the catasto. Follow volture to the Conservatoria and request the atto. Check libro fondiario in former Austrian districts.",
        "at": "Find the parcel in the Franziszeischer Kataster. Use Katastralgemeinde and EZ for the Grundbuch, then request the Urkundensammlung deed.",
    },
    "emigration": {
        "cz": "Compare police registrations, domovská příslušnost and passport files. Legal domicile may differ from residence.",
        "it": "Check anagrafe cancellations and CISEI passenger leads. Verify the destination in the arrival manifest.",
        "at": "Check Meldezettel and port lists. Compare travelling companions with the arrival manifest.",
    },
}
CAPTURE = {
    "succession": ["death date", "last address", "court or office", "file", "heirs", "residences"],
    "property": ["cadastral district", "house number", "parcel", "folio", "mortgage", "deed reference"],
    "emigration": ["departure", "port", "ship", "destination", "companions", "arrival"],
}


def guide(args):
    kind = args.operation
    report = lookup(args.cmd, args.place, args.start, args.end, kind, args.district)
    report.update(steps=[STEPS[kind][args.cmd]], capture=CAPTURE[kind], surname=args.surname)
    if kind == "succession":
        report["death_sources"] = lookup(args.cmd, args.place, args.start, args.end, "death")["sources"]
        if args.cmd == "cz" and report["canonical"] == "Praha":
            courts = [f"{name} ({a}–{b})" for a, b, name in COURT_DISTRICTS
                      if a <= (args.end or 9999) and b >= (args.start or 1)
                      and (not args.district or key(args.district) in key(name))]
            report["court"] = ", ".join(courts)
            if len(courts) != 1 or not args.district:
                report["gaps"].append("Verify district and year at the last address before ordering.")
        report["steps"].append("Compare named heirs with accepted relatives. Omission does not establish death.")
    elif kind == "property":
        report.update(parcel=args.parcel, owner=args.owner)
        report["steps"].append("Verify the transfer against the underlying instrument and note any charges.")
    else:
        port = args.port or args.place
        report.update(port=port, destination=args.destination, cross_border=[])
        if canonical(port) == "Trieste":
            report["cross_border"] = [
                r for country in ("at", "it") if country != args.cmd
                for r in lookup(country, port, args.start, args.end, kind)["sources"]
                if r["place"] == "Trieste" or country == "it"]
        report["steps"].append("Confirm the passenger in destination records. A passport alone proves no crossing.")
    return report
