"""AS Torino, Ufficio di leva del Circondario di Aosta. Pages refer to the PDF."""
from ..fr.catalogue import key

URL = "https://archiviodistatotorino.beniculturali.it/inventari/?id=509020"
TITLE = "Ufficio di leva del Circondario di Aosta"
FIRST, LAST = 1792, 1904

# Inventory p. 1, retaining its spelling.
DISTRICTS = {
    "I di Aosta": "Aimaville; Aosta; Cogne; Gressan; Introd; Jovençan; Rhêmes-Notre-Dame; "
                  "Rhêmes-Saint-Georges; Saint-Pierre; Sarre; Valsavaranche; Villeneuve",
    "II di Châtillon": "Antey-la-Magdelaine; Antey-Saint-André; Chambave; Chamois; Châtillon; "
                       "Émarèse; Pontey; Saint-Denis; Saint-Vincent; Torgnon; Val Tournanche; Verrayes",
    "III di Donnaz": "Bard; Champorcher; Donnaz; Fontainemore; Gressoney-La-Trinité; "
                     "Gressoney-Saint-Jean; Hône; Issime; Lillianes; Perloz; Pont-Bozet; Pont-Saint-Martin",
    "IV di Gignod": "Allein; Bionaz; Douves; Étroubles; Gignaud; Ollomont; Oyace; Roysand; "
                    "Saint-Oyen; Saint-Rémy; Valpelline",
    "V di Morgex": "Arvier; Avise; Courmayeur; La Salle; La Thuille; Morgex; Pré-Saint-Didier; "
                   "Saint-Nicolas; Val Grisanche",
    "VI di Quart": "Brissogne; Charvensod; Fénis; Nus; Pollein; Quart; Saint-Christophe; Saint-Marcel",
    "VII di Verrès": "Arnad; Ayas; Brusson; Challand-Saint-Anselme; Challand-Saint-Victor; "
                     "Champ-de-Praz; Issogne; Montjovet; Verrès",
}
TOWNS = {key(town): district for district, towns in DISTRICTS.items() for town in towns.split("; ")}
# Modern search labels point to the inventory spelling.
ALIASES = {key(name): key(old) for name, old in (
    ("Gignod", "Gignaud"), ("Donnas", "Donnaz"), ("Valtournenche", "Val Tournanche"),
    ("Valsavarenche", "Valsavaranche"), ("Valgrisenche", "Val Grisanche"),
    ("La Thuile", "La Thuille"), ("Pontboset", "Pont-Bozet"), ("Roisan", "Roysand"),
    ("Doues", "Douves"), ("Saint-Rhémy-en-Bosses", "Saint-Rémy"),
    ("La Magdeleine", "Antey-la-Magdelaine"), ("Aymavilles", "Aimaville"),
)}
TOWNS.update({name: TOWNS[old] for name, old in ALIASES.items()})


def nearest_district(levels):
    """An enclosing Aosta could be the province. Only use it as a direct locality."""
    for depth, labels in enumerate(levels):
        matches = {TOWNS[n] for n in labels if n in TOWNS and not (depth and n == "aosta")}
        if matches:
            return next(iter(matches)) if len(matches) == 1 else None
    return None

DECISIONS = "Decisioni del Consiglio di leva"
CARDS = "Schede rivedibili, riformati, esonerati e renitenti"


def _inventory():
    alphabetical = "Lista alfabetica"
    extraction = "Lista di estrazione"
    register = "Rubrica degli iscritti della Provincia di Aosta"
    for label in (alphabetical, alphabetical, extraction, extraction):
        yield 2, 1792, 1798, label
    # Annual pairs, interleaved with provincial registers on pages 2 and 3.
    start = 1799
    for page, last in enumerate((1809, 1822, 1837, 1852, 1867, 1882, 1890), 2):
        for year in range(start, last + 1):
            yield page, year, year, alphabetical
            yield page, year, year, extraction
            if year in (1800, 1801, 1807, 1808, 1811):
                yield page, year, year, register
            if year == 1819:
                yield page, 1812, 1819, register
        start = last + 1
    for year in range(1891, 1905):
        yield 8 if year <= 1901 else 9, year, year, "Lista formato misto alfabetica/estrazione"

    # Each overlapping Riformati entry has its own numero di corda (209–221).
    for start, end, count in ((1874, 1899, 5), (1876, 1881, 2), (1876, 1895, 1),
                              (1882, 1895, 2), (1886, 1894, 2), (1892, 1894, 1)):
        for _ in range(count):
            yield 9, start, end, "Riformati"
    for start, end in ((1799, 1805), (1807, 1810), (1811, 1816), (1817, 1823),
                       (1824, 1839), (1841, 1851), (1852, 1860), (1861, 1865),
                       (1866, 1869), (1870, 1875), (1876, 1879)):
        yield 9, start, end, DECISIONS
    for year in range(1883, 1900):
        label = DECISIONS if year < 1888 else DECISIONS + ". " + CARDS if year <= 1890 else CARDS
        yield 9 if year < 1885 else 10, year, year, label


UNITS = tuple(dict(number=n, page=page, start=start, end=end, description=label)
              for n, (page, start, end, label) in enumerate(_inventory(), 1))


def report(mandamento, start, end):
    lo, hi = start or FIRST, end or 9999
    offices = [dict(office=name, start=a, end=b) for name, a, b in
               (("Aosta", FIRST, LAST), ("Ivrea", 1905, 1917), ("Torino", 1918, None))
               if a <= hi and (b is None or b >= lo)]
    units = [u for u in UNITS if u["start"] <= hi and u["end"] >= lo]
    missing = [y for y in (1806, 1840, 1880, 1881, 1882) if lo <= y <= hi]
    return dict(reference=TITLE, url=URL, mandamento=mandamento, jurisdiction_page=1,
                offices=offices, units=units, decision_span=[1799, 1890], unlisted_decisions=missing,
                note="Inventory only. Confirm the full shelfmark with AS Torino using the numero di corda. "
                     "Unlisted holdings are unknown. No personal outcome or service is established.")
