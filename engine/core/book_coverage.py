"""Compare the people actually printed in the register to published surname totals."""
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
    return {row[0] for row in con.execute("""
        SELECT DISTINCT ep.person_id FROM events e
        JOIN event_participants ep ON ep.event_id=e.id
        LEFT JOIN addresses a ON a.id=e.address_id
        JOIN places pl ON pl.id=coalesce(e.place_id,a.place_id)
        WHERE e.kind='residence' AND e.status='accepted' AND upper(pl.country)='CZ'
          AND ep.role IN ('principal','resident','household_head')
          AND ((e.precision IN ('month','exact') AND e.year=2017 AND e.month=1)
            OR (e.precision='range' AND e.year<2017 AND e.year_end>2017))
    """)}


def coverage(profile, people, residents):
    if not people or not profile.by_name or profile.total <= 0:
        return None
    if profile.provider == "cz-mvcr" and profile.unit == "residents" and profile.period == (2017, 2017):
        names = {name.strip().upper() for name, _ in profile.by_name}
        matches = [p for p in people if (p["surname"] or "").strip().upper() in names]
        confirmed = sum(p["id"] in residents and (p["birth_year"] or 0) <= 2017 <= (p["death_year"] or 9999)
                        for p in matches)
        return Coverage(len(matches), len(people), residents=confirmed)
    if (profile.provider != "fr-insee" or profile.unit != "births" or len(profile.period) != 2
            or any(n <= 0 for _, n in profile.by_name)):
        return None

    # Apply the website's inseeCoverage.ts birth cohort rules within the edition.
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
            "fr": ("Part estimée des naissances INSEE dans ce livre", "Département inconnu pour {n} naissance(s). Si le pays est inconnu, on suppose la France."),
            "cs": ("Narození v knize / celkem podle INSEE", "Bez známého departementu: {n}. U neznámé země předpokládáme Francii."),
            "en": ("Births in this book / INSEE total", "Unknown department for {n} births. Unknown countries are assumed to be France."),
        }[lang]
        return f"{label} · {period}", ratio(c.count, c.total), note.format(n=c.unknown) if c.unknown else ""

    label, documented, missing = {
        "cs": ("Podíl osob s uvedenými tvary příjmení v knize", "Doložený pobyt v Česku v lednu 2017 / celkem podle MV ČR",
               "MV ČR počítalo obyvatele v lednu 2017. Bez doloženého pobytu nelze určit podíl na tomto počtu."),
        "fr": ("Part des personnes portant ce nom dans le livre", "Résidence attestée en Tchéquie en janvier 2017 / total officiel",
               "Le total officiel concerne les résidents de janvier 2017. Sans preuve de résidence, leur part reste inconnue."),
        "en": ("Share of people with this surname in the book", "Documented Czech residents in January 2017 / ministry total",
               "The ministry counted residents in January 2017. Without evidence of residence then, the national share is unknown."),
    }[lang]
    note = f"{documented} · {ratio(c.residents, profile.total)}" if 0 < c.residents <= profile.total else missing
    return label, ratio(c.count, c.total), note
