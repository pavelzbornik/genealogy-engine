"""FranceArchives & Memoire des hommes search helpers and French military class calculator."""
from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List, Optional


def francearchives_search_url(
    query: str,
    *,
    departement: Optional[str] = None,
    date_from: Optional[int] = None,
    date_to: Optional[int] = None,
) -> str:
    """Build a FranceArchives portal search URL."""
    params: Dict[str, str] = {"q": query.strip()}
    if departement:
        params["es_es_publisher"] = departement.strip()
    if date_from is not None:
        params["es_date_min"] = str(date_from)
    if date_to is not None:
        params["es_date_max"] = str(date_to)
    return "https://francearchives.gouv.fr/fr/search?" + urllib.parse.urlencode(params)


def memoire_des_hommes_url(
    surname: str,
    *,
    given_name: str = "",
    birth_year: Optional[int] = None,
    birth_dept: Optional[str] = None,
) -> str:
    """Build a Memoire des hommes (Morts pour la France / WWI-WWII) search URL."""
    params: Dict[str, str] = {"nom": surname.strip()}
    if given_name.strip():
        params["prenom"] = given_name.strip()
    if birth_year is not None:
        params["annee_naissance"] = str(birth_year)
    if birth_dept:
        params["departement_naissance"] = birth_dept.strip()
    return "https://www.memoiredeshommes.sga.defense.gouv.fr/fr/arkotheque/client/mdh/base_morts_pour_la_france_premiere_guerre/?" + urllib.parse.urlencode(params)


def military_class_year(birth_year: int) -> Dict[str, Any]:
    """Calculate French military conscription class (classe de recrutement) for a male birth year.

    Under French conscription law (from 1867 onward), the recruitment class is birth_year + 20.
    During WWI, classes 1915-1919 were called up early (up to 1-2 years before turning 20),
    yet their fiche matricule remains filed under their nominal class year (birth_year + 20).
    """
    classe = birth_year + 20
    notes: List[str] = []
    if 1867 <= birth_year <= 1921:
        notes.append(f"Registre matricule aux Archives departementales du domicile a 20 ans (classe {classe}).")
    elif birth_year < 1867:
        notes.append("Avant la classe 1887, les registres matricules individuels sont plus rares (listes du tirage au sort).")
    if 1894 <= birth_year <= 1899:
        notes.append("Mobilisation anticipee pendant la Premiere Guerre mondiale (fiche toujours classee a la classe nominale).")
    if 1867 <= birth_year <= 1899:
        notes.append("Verifier egalement Memoire des hommes (Morts pour la France 1914-1918).")
    return {
        "birth_year": birth_year,
        "classe": classe,
        "ww1_eligible": 1867 <= birth_year <= 1899,
        "ww2_eligible": 1891 <= birth_year <= 1925,
        "notes": notes,
    }


def departement_of(insee: Optional[str]) -> Optional[str]:
    """Département number of an INSEE commune code: 2 characters (2A and 2B for Corsica), 3 overseas (97x)."""
    code = (insee or "").strip().upper()
    if len(code) < 2:
        return None
    return code[:3] if code.startswith("97") else code[:2]


def conscription_class(
    *,
    born: Optional[int] = None,
    age: Optional[int] = None,
    on: Optional[str] = None,
    country: Optional[str] = None,
    place: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Conscription class and the series to search for it, in France or Italy.

    A French class is the birth year + 20; an Italian class (classe di leva) is the birth year itself. Give the birth
    year, or an age stated on an ISO date; a stated age leaves two possible birth years, so two classes. `place` is a
    workspace place (data/places.json entry): its country picks the rules and, in France, its INSEE code the
    département.
    """
    out: Dict[str, Any] = {}
    if born is not None and (age is not None or on):
        raise ValueError("give the birth year (--born) or a stated age (--age, --on), not both")
    if born is not None:
        years = [born]
    elif age is not None and on:
        from ..it.names import birth_window
        lo, hi = birth_window(age, on)
        out["birth_window"] = {"from": lo, "to": hi}
        years = sorted({int(lo[:4]), int(hi[:4])})
    else:
        raise ValueError("give the birth year (--born), or an age and the date it was stated (--age, --on)")
    country = (country or (place or {}).get("country") or "fr").lower()
    if country not in ("fr", "it"):
        raise ValueError(f"no conscription rules for country {country.upper()}; pass --country fr or it")
    classes = [y + 20 for y in years] if country == "fr" else list(years)
    label = " or ".join(str(c) for c in classes)
    out.update({"country": country, "birth_years": years, "classes": classes})
    if place:
        out["place"] = {"id": place.get("id"), "name": place.get("name"), "admin_code": place.get("admin_code"),
                        # an INSEE code only on a French place, even when --country fr overrides a foreign one
                        "departement": departement_of(place.get("admin_code"))
                        if country == "fr" and (place.get("country") or "fr").lower() == "fr" else None}
    if country == "it":
        where = f" covering {place['name']}" if place and place.get("name") else ""
        out["series"] = [
            f"Ruoli matricolari of the distretto militare{where} (district of birth), class {label}; start with the "
            "class's rubrica (name index).",
            f"Liste di leva of class {label}: the comune of birth and the provincial leva office.",
        ]
        return out
    dept = (out.get("place") or {}).get("departement")
    birth_dept = f" (born in département {dept}; check where he lived at 20)" if dept else ""
    out["series"] = [
        f"Registres matricules (série R) of class {label} in the département where he lived at 20{birth_dept}; "
        "start with the alphabetical table of the class and recruiting bureau.",
        "Mémoire des hommes name databases for deaths in service (fr mdh search).",
    ]
    out["notes"] = list(dict.fromkeys(n for y in years for n in military_class_year(y)["notes"]))
    return out


def parse_francearchives_results(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize a FranceArchives JSON search response into structured candidate dicts."""
    items = payload.get("items") or payload.get("results") or payload.get("hits") or []
    out: List[Dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        url = raw.get("url") or raw.get("absolute_url") or raw.get("uri") or ""
        if url and str(url).startswith("/"):
            url = "https://francearchives.gouv.fr" + str(url)
        out.append({
            "title": str(raw.get("title") or raw.get("dc_title") or "").strip(),
            "archive": str(raw.get("publisher") or raw.get("service") or raw.get("repository") or "").strip(),
            "unitid": str(raw.get("unitid") or raw.get("cote") or "").strip(),
            "dates": str(raw.get("unitdate") or raw.get("dates") or "").strip(),
            "url": str(url).strip(),
            "snippet": str(raw.get("description") or raw.get("snippet") or "").strip(),
        })
    return out
