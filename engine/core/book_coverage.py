"""Aggregate surname statistics for the reader, without individual details."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..adapters.fr.insee_noms import _key


@dataclass(frozen=True)
class Coverage:
    count: int
    total: int
    unknown: int = 0
    residents: int = 0


def january_residents(con):
    """Same evidence and roles as the website's mvcrCoverage.ts."""
    countries = {}
    for pid, country in con.execute("""
        SELECT DISTINCT ep.person_id, upper(trim(pl.country)) FROM events e
        JOIN event_participants ep ON ep.event_id=e.id
        LEFT JOIN addresses a ON a.id=e.address_id
        JOIN places pl ON pl.id=coalesce(e.place_id,a.place_id)
        WHERE e.kind='residence' AND e.status='accepted' AND trim(pl.country)<>''
          AND ep.role IN ('principal','resident','household_head')
          AND ((e.precision IN ('month','exact') AND e.year=2017 AND e.month=1)
            OR (e.precision='range' AND e.year<2017 AND e.year_end>2017))
    """):
        countries.setdefault(pid, set()).add(country)
    return ({pid for pid, codes in countries.items() if "CZ" in codes},
            {pid for pid, codes in countries.items() if "CZ" not in codes})


def snapshot_people(con, persons, presumed_years):
    """Estimate survival at the snapshot, independently of register privacy."""
    residents, abroad = january_residents(con)
    deaths = {r[0] for r in con.execute("""
        SELECT ep.person_id FROM events e JOIN event_participants ep ON ep.event_id=e.id
        WHERE ep.role='principal' AND e.kind IN ('death','burial') AND e.status='accepted'
    """)}
    eligible = []
    for p in persons:
        birth, death = p["birth_year"], p["death_year"]
        if p["id"] in abroad or (birth and birth > 2017) or (death and death < 2017):
            continue
        if p["id"] in residents or (death and birth) or p["is_living"]:
            eligible.append(p)
        elif (birth and birth > 2017 - presumed_years and p["living_override"] is None
              and p["id"] not in deaths):
            eligible.append(p)
    return eligible, residents


def _spelling(value):
    return "".join(c for c in _key(value or "") if ord(c) < 128).removesuffix(" (?)")


def coverage(profile, people, residents, forms=()):
    if not profile.by_name or profile.total <= 0:
        return None
    if profile.provider == "cz-mvcr" and profile.unit == "residents" and profile.period == (2017, 2017):
        names = {_spelling(name) for name, _ in profile.by_name}
        names.update(_spelling(name) for name in forms)
        names.discard("")
        matches = [p for p in people if _spelling(p["surname"]) in names]
        return Coverage(len(matches), profile.total, residents=sum(p["id"] in residents for p in matches))
    if (profile.provider != "fr-insee" or profile.unit != "births" or len(profile.period) != 2
            or any(n <= 0 for _, n in profile.by_name)):
        return None

    # Apply the website's inseeCoverage.ts birth cohort rules for the connected tree.
    names = {_key(name) for name, _ in profile.by_name}
    count = unknown = 0
    start, end = profile.period
    for p in people:
        year = p["birth_year"]
        if not year or not start <= year <= end:
            continue
        if _key((p["maiden_surname"] or "").strip() or p["surname"] or "") not in names:
            continue
        country = (p["birth_country"] or "").strip().upper()
        code = (p["birth_admin"] or "").strip().upper()
        if country and country != "FR":
            continue
        located = bool(country and code)
        if located and re.match(r"^(?:97[1-5]|9[A-E])", code):
            if year < 1900:
                continue
        else:
            if located and not re.match(r"^(?:0[1-9]|[1-8][0-9]|9[0-5]|2[AB])", code):
                continue
            if year < 1946 and p["death_year"] is not None and p["death_year"] < 1972:
                continue
        count += 1
        unknown += not located
    return Coverage(count, profile.total, unknown=unknown)


def coverage_text(profile, locale):
    c = profile.coverage
    if not c:
        return None
    lang = locale if locale in ("cs", "fr") else "en"

    def ratio(count, total):
        pct = f"{100 * count / total:.2f}"
        pct = pct + "%" if lang == "en" else pct.replace(".", ",") + " %"
        return f"{count:,} / {total:,}".replace(",", " ") + f"  ·  {pct}"

    if profile.provider == "fr-insee":
        period = "–".join(map(str, profile.period))
        label, note = {
            "fr": ("Naissances dans l’arbre / total INSEE (estimation)", "Nombre de naissances sans département connu : {n}. Si le pays est inconnu, on suppose la France."),
            "cs": ("Narození v rodokmenu / celkem podle INSEE (odhad)", "Bez známého departementu: {n}. U neznámé země předpokládáme Francii."),
            "en": ("Births in the tree / INSEE total (estimate)", "Unknown department for {n} births. Unknown countries are assumed to be France."),
        }[lang]
        return f"{label} · {period}", ratio(c.count, c.total), note.format(n=c.unknown) if c.unknown else ""

    label, documented, missing = {
        "cs": ("Odhad žijících v lednu 2017 v databázi / počet podle MV ČR", "Doložený pobyt v Česku v lednu 2017 / celkem podle MV ČR",
               "Zahrnujeme i varianty jména. Pobyt v Česku v lednu 2017 není doložen."),
        "fr": ("Personnes présumées en vie en janvier 2017 / total officiel", "Résidence attestée en Tchéquie en janvier 2017 / total officiel",
               "Variantes du nom incluses. La résidence en Tchéquie en janvier 2017 reste inconnue."),
        "en": ("Estimated alive in January 2017 / Czech ministry total", "Documented Czech residents in January 2017 / ministry total",
               "Includes spelling variants. Czech residency in January 2017 is unconfirmed."),
    }[lang]
    note = f"{documented} · {ratio(c.residents, profile.total)}" if 0 < c.residents <= profile.total else missing
    return label, ratio(c.count, c.total), note
