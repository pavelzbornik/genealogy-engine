"""Search helpers for Italian records: birth window from a stated age, and French given names in Italian and Latin.

The variants are search terms only. A record must attest a spelling before it goes into the tree as a name variant.
"""
from __future__ import annotations

import datetime
import unicodedata
from typing import Dict, List, Tuple

# French form -> (Italian forms, Latin forms used in parish registers)
GIVEN_NAMES: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "agathe": (("Agata",), ("Agatha",)),
    "alexandre": (("Alessandro",), ("Alexander",)),
    "andre": (("Andrea",), ("Andreas",)),
    "angele": (("Angela",), ("Angela",)),
    "anne": (("Anna",), ("Anna",)),
    "antoine": (("Antonio",), ("Antonius",)),
    "antoinette": (("Antonia", "Antonietta"), ("Antonia",)),
    "barthelemy": (("Bartolomeo",), ("Bartholomaeus",)),
    "benoit": (("Benedetto",), ("Benedictus",)),
    "bernard": (("Bernardo",), ("Bernardus",)),
    "catherine": (("Caterina",), ("Catharina",)),
    "charles": (("Carlo",), ("Carolus",)),
    "claude": (("Claudio",), ("Claudius",)),
    "dominique": (("Domenico", "Domenica"), ("Dominicus", "Dominica")),
    "elisabeth": (("Elisabetta",), ("Elisabetha",)),
    "etienne": (("Stefano",), ("Stephanus",)),
    "francois": (("Francesco",), ("Franciscus",)),
    "francoise": (("Francesca",), ("Francisca",)),
    "georges": (("Giorgio",), ("Georgius",)),
    "guillaume": (("Guglielmo",), ("Guilielmus",)),
    "honorine": (("Onorina",), ("Honorina",)),
    "jacques": (("Giacomo",), ("Jacobus",)),
    "jean": (("Giovanni",), ("Joannes",)),
    "jeanne": (("Giovanna",), ("Joanna",)),
    "joseph": (("Giuseppe",), ("Josephus",)),
    "josephine": (("Giuseppina",), ("Josepha",)),
    "laurent": (("Lorenzo",), ("Laurentius",)),
    "leonard": (("Leonardo",), ("Leonardus",)),
    "louis": (("Luigi", "Ludovico"), ("Ludovicus", "Aloysius")),
    "louise": (("Luigia", "Luisa"), ("Ludovica", "Aloysia")),
    "madeleine": (("Maddalena",), ("Magdalena",)),
    "marguerite": (("Margherita",), ("Margarita",)),
    "marie": (("Maria",), ("Maria",)),
    "marius": (("Mario",), ("Marius",)),
    "martin": (("Martino",), ("Martinus",)),
    "mathieu": (("Matteo",), ("Matthaeus",)),
    "michel": (("Michele",), ("Michael",)),
    "nicolas": (("Nicola", "Nicolo"), ("Nicolaus",)),
    "pierre": (("Pietro",), ("Petrus",)),
    "paul": (("Paolo",), ("Paulus",)),
    "philippe": (("Filippo",), ("Philippus",)),
    "rose": (("Rosa",), ("Rosa",)),
    "thomas": (("Tommaso",), ("Thomas",)),
    "ursule": (("Orsola",), ("Ursula",)),
    "victor": (("Vittorio",), ("Victor",)),
}


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def given_name_variants(names: str) -> Dict[str, List[str]]:
    """Italian and Latin search forms for each French given name in `names`."""
    out: Dict[str, List[str]] = {"it": [], "la": []}
    for part in names.replace("-", " ").split():
        it, la = GIVEN_NAMES.get(_fold(part), ((), ()))
        out["it"].extend(n for n in it if n not in out["it"])
        out["la"].extend(n for n in la if n not in out["la"])
    return out


def birth_window(age: int, on: str) -> Tuple[str, str]:
    """Birth dates consistent with an exact age `age` stated on ISO date `on`: (earliest, latest)."""
    day = datetime.date.fromisoformat(on)

    def years_back(n: int) -> datetime.date:
        try:
            return day.replace(year=day.year - n)
        except ValueError:   # 29 February in a non-leap year
            return day.replace(year=day.year - n, day=28)

    return ((years_back(age + 1) + datetime.timedelta(days=1)).isoformat(), years_back(age).isoformat())
