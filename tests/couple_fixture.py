"""Invented families for the couple chart tests. Every person and place here is made up.

One structure, written as GEDCOM in Czech, French or English names, covers what a couple chart must handle:

* both partners have their own ancestor lines, five to seven generations deep on the husband's side;
* the husband married twice; one child belongs to the first marriage, four to the chosen one;
* the wife's mother has no recorded father (an unknown parent);
* the wife's paternal grandmother carries a GEDCOM privacy restriction (a withheld ancestor);
* the couple share a great-great-grandparent couple (a shared ancestor), and the husband's maternal grandparents
  were first cousins (pedigree collapse within one side);
* one child of the union is living and one carries a privacy restriction;
* long names and long place names with accents.
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# id: (sex, birth, death, birth place key, restricted)
_PEOPLE: Dict[str, Tuple[str, Optional[int], Optional[int], str, bool]] = {
    # The couple and the husband's first wife
    "A": ("M", 1889, 1957, "p1", False),
    "B": ("F", 1896, 1978, "p2", False),
    "A1W": ("F", 1892, 1919, "p3", False),
    # Children
    "C0": ("M", 1915, 1980, "p1", False),   # first marriage
    "C1": ("M", 1922, 1999, "p1", False),
    "C2": ("F", 1925, 2011, "p1", False),
    "C3": ("F", 1931, 2015, "p1", True),    # restricted child
    "C4": ("M", 1938, None, "p1", False),   # living child: no death and born under 100 years ago
    "G1": ("M", 1950, None, "p4", False),   # living grandchild, root of the workspace
    "G1M": ("F", 1952, None, "p4", False),
    # Husband's ancestors
    "A_F": ("M", 1858, 1920, "p1", False),
    "A_M": ("F", 1862, 1931, "p5", False),
    "A_FF": ("M", 1825, 1890, "p1", False),
    "A_FM": ("F", 1830, 1899, "p6", False),   # sister of B_MF: their parents are the shared couple
    "A_MF": ("M", 1831, 1895, "p5", False),
    "A_MM": ("F", 1835, 1902, "p5", False),   # first cousin of A_MF
    "A_FFF": ("M", 1790, 1851, "p1", False),
    "A_FFM": ("F", 1795, 1860, "p7", False),
    "S_F": ("M", 1798, 1866, "p6", False),    # shared great-great-grandparents
    "S_M": ("F", 1802, 1870, "p6", False),
    "H_F": ("M", 1770, 1840, "p5", False),    # grandparents shared by the cousins A_MF and A_MM
    "H_M": ("F", 1774, 1838, "p5", False),
    "A_MFF": ("M", 1800, 1861, "p5", False),  # son of H
    "A_MFM": ("F", 1804, 1869, "p8", False),
    "A_MMF": ("M", 1806, 1872, "p8", False),
    "A_MMM": ("F", 1808, 1877, "p5", False),  # daughter of H
    "A_FFFF": ("M", 1760, 1822, "p1", False),
    "A_FFFM": ("F", 1765, 1830, "p1", False),
    "A_FFFFF": ("M", 1731, 1790, "p1", False),
    "A_FFFFM": ("F", 1735, 1799, "p7", False),
    "A_FFFFFF": ("M", 1700, 1768, "p1", False),
    # Wife's ancestors
    "B_F": ("M", 1866, 1937, "p2", False),
    "B_M": ("F", 1870, 1944, "p6", False),    # her father is unknown
    "B_FF": ("M", 1836, 1901, "p2", False),
    "B_FM": ("F", 1840, 1910, "p2", True),    # restricted ancestor
    "B_MF": ("M", 1833, 1905, "p6", False),   # B_MM's later husband, not an ancestor
    "B_MM": ("F", 1845, 1912, "p6", False),   # daughter of the shared couple, sister of A_FM
    "B_FFF": ("M", 1805, 1870, "p2", False),
    "B_FFM": ("F", 1810, 1875, "p9", False),
}

_FAMILIES: List[Tuple[Optional[str], Optional[str], Sequence[str], Optional[int], str]] = [
    # (husband, wife, children, marriage year, place key)
    ("A", "A1W", ["C0"], 1914, "p3"),
    ("A", "B", ["C1", "C2", "C3", "C4"], 1921, "p2"),
    ("C1", "G1M", ["G1"], 1975, "p4"),
    ("A_F", "A_M", ["A"], 1886, "p1"),
    ("A_FF", "A_FM", ["A_F"], 1855, "p1"),
    ("A_MF", "A_MM", ["A_M"], 1860, "p5"),
    ("A_FFF", "A_FFM", ["A_FF"], 1822, "p1"),
    ("S_F", "S_M", ["A_FM", "B_MM"], 1826, "p6"),
    ("A_MFF", "A_MFM", ["A_MF"], 1829, "p5"),
    ("A_MMF", "A_MMM", ["A_MM"], 1833, "p8"),
    ("H_F", "H_M", ["A_MFF", "A_MMM"], 1798, "p5"),
    ("A_FFFF", "A_FFFM", ["A_FFF"], 1788, "p1"),
    ("A_FFFFF", "A_FFFFM", ["A_FFFF"], 1758, "p1"),
    ("A_FFFFFF", None, ["A_FFFFF"], None, ""),   # mother unrecorded
    ("B_F", "B_M", ["B"], 1893, "p2"),
    ("B_FF", "B_FM", ["B_F"], 1863, "p2"),
    ("B_FFF", "B_FFM", ["B_FF"], 1833, "p2"),
    (None, "B_MM", ["B_M"], None, ""),       # unknown father
    ("B_MF", "B_MM", [], 1880, "p6"),        # B_MM's later marriage, no children: not the wife's line
]

NAMES = {
    "cs": {
        "A": ("Vojtěch", "Řezníček"), "B": ("Ludmila", "Šťastná"), "A1W": ("Terezie", "Malá"),
        "C0": ("Karel", "Řezníček"), "C1": ("Jaroslav", "Řezníček"), "C2": ("Božena", "Řezníčková"),
        "C3": ("Zdeňka", "Řezníčková"), "C4": ("Miroslav", "Řezníček"), "G1": ("Petr", "Řezníček"),
        "G1M": ("Jana", "Kubíčková"),
        "A_F": ("Josef", "Řezníček"), "A_M": ("Anna", "Holubová"), "A_FF": ("František", "Řezníček"),
        "A_FM": ("Kateřina", "Veselá"), "A_MF": ("Václav", "Holub"), "A_MM": ("Marie Magdalena Kristýna", "Holubová-Dvořáková"),
        "A_FFF": ("Matěj", "Řezníček"), "A_FFM": ("Rozálie", "Nováčková"), "S_F": ("Ignác", "Veselý"),
        "S_M": ("Apolena", "Veselá"), "H_F": ("Tomáš", "Holub"), "H_M": ("Dorota", "Holubová"),
        "A_MFF": ("Jakub", "Holub"), "A_MFM": ("Barbora", "Křížová"), "A_MMF": ("Antonín", "Dvořák"),
        "A_MMM": ("Johana", "Dvořáková"), "A_FFFF": ("Jiří", "Řezníček"), "A_FFFM": ("Ludmila", "Šindelářová"),
        "A_FFFFF": ("Vavřinec", "Řezníček"), "A_FFFFM": ("Eva", "Pospíšilová"), "A_FFFFFF": ("Řehoř", "Řezníček"),
        "B_F": ("Bohumil", "Šťastný"), "B_M": ("Anežka", "Šťastná"), "B_FF": ("Ondřej", "Šťastný"),
        "B_FM": ("Františka", "Šťastná"), "B_MF": ("Prokop", "Veselý"), "B_MM": ("Veronika", "Veselá"),
        "B_FFF": ("Šimon", "Šťastný"), "B_FFM": ("Alžběta", "Čermáková"),
    },
    "fr": {
        "A": ("Jean-Baptiste", "Lavergne"), "B": ("Marie-Thérèse", "Morel"), "A1W": ("Léonie", "Chabert"),
        "C0": ("Émile", "Lavergne"), "C1": ("René", "Lavergne"), "C2": ("Hélène", "Lavergne"),
        "C3": ("Odette", "Lavergne"), "C4": ("Gérard", "Lavergne"), "G1": ("Thierry", "Lavergne"),
        "G1M": ("Sylvie", "Rochas"),
        "A_F": ("François", "Lavergne"), "A_M": ("Joséphine", "Faure"), "A_FF": ("Étienne", "Lavergne"),
        "A_FM": ("Françoise", "Bérard"), "A_MF": ("Benoît", "Faure"), "A_MM": ("Marie-Françoise Philomène", "Faure-Chevrier"),
        "A_FFF": ("Claude", "Lavergne"), "A_FFM": ("Geneviève", "Ollivier"), "S_F": ("Honoré", "Bérard"),
        "S_M": ("Anne-Céleste", "Bérard"), "H_F": ("Pierre", "Faure"), "H_M": ("Madeleine", "Faure"),
        "A_MFF": ("Joseph", "Faure"), "A_MFM": ("Catherine", "Dœuvre"), "A_MMF": ("André", "Chevrier"),
        "A_MMM": ("Thérèse", "Faure"), "A_FFFF": ("Jacques", "Lavergne"), "A_FFFM": ("Agathe", "Perrin"),
        "A_FFFFF": ("Noël", "Lavergne"), "A_FFFFM": ("Marguerite", "Coeur"), "A_FFFFFF": ("Sébastien", "Lavergne"),
        "B_F": ("Aimé", "Morel"), "B_M": ("Mélanie", "Bérard"), "B_FF": ("Hippolyte", "Morel"),
        "B_FM": ("Eugénie", "Morel"), "B_MF": ("Félix", "Bérard"), "B_MM": ("Rosalie", "Bérard"),
        "B_FFF": ("Grégoire", "Morel"), "B_FFM": ("Ursule", "Gauthier"),
    },
}
NAMES["en"] = NAMES["cs"]

PLACES = {
    "cs": {
        "p1": "Lučany nad Zlatnou", "p2": "Horní Vřesová", "p3": "Dolní Kamenec", "p4": "Ostrůvek",
        "p5": "Kostelec nad Bystřicí-Horní Předměstí", "p6": "Hůrka u Lesního Újezda", "p7": "Mlýnice",
        "p8": "Stříbrná Lhota", "p9": "Žďárec",
    },
    "fr": {
        "p1": "Saint-Rémy-de-la-Vallée-Haute", "p2": "Montfleury", "p3": "Les Échelles-du-Pré", "p4": "Valbonnet",
        "p5": "Notre-Dame-de-Bellecombe-sur-Arly", "p6": "Le Châtelard", "p7": "Bois-d'Œuvre", "p8": "Combe-Noire",
        "p9": "Crêt-Joli",
    },
}
PLACES["en"] = PLACES["cs"]

ROOT = "G1"


def _indi_ids() -> Dict[str, str]:
    return {key: f"@I{i + 1}@" for i, key in enumerate(_PEOPLE)}


def gedcom_text(locale: str = "cs") -> str:
    """The invented family as GEDCOM 5.5.1 text."""
    ids = _indi_ids()
    names, places = NAMES[locale], PLACES[locale]
    fams = [f for f in _FAMILIES if f[0] or f[1]]
    fam_ids = {i: f"@F{i + 1}@" for i in range(len(fams))}
    fams_of: Dict[str, List[str]] = {k: [] for k in _PEOPLE}
    famc_of: Dict[str, List[str]] = {k: [] for k in _PEOPLE}
    for i, (h, w, kids, _, _) in enumerate(fams):
        for spouse in (h, w):
            if spouse:
                fams_of[spouse].append(fam_ids[i])
        for kid in kids:
            famc_of[kid].append(fam_ids[i])
    lines = ["0 HEAD", "1 SOUR INVENTED", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    for key, (sex, birth, death, place, restricted) in _PEOPLE.items():
        given, surname = names[key]
        lines += [f"0 {ids[key]} INDI", f"1 NAME {given} /{surname}/", f"1 SEX {sex}"]
        if restricted:
            lines.append("1 RESN privacy")
        if birth:
            lines += ["1 BIRT", f"2 DATE {birth}", f"2 PLAC {places[place]}"]
        if death:
            lines += ["1 DEAT", f"2 DATE {death}", f"2 PLAC {places[place]}"]
        lines += [f"1 FAMS {f}" for f in fams_of[key]] + [f"1 FAMC {f}" for f in famc_of[key]]
    for i, (h, w, kids, year, place) in enumerate(fams):
        lines.append(f"0 {fam_ids[i]} FAM")
        if h:
            lines.append(f"1 HUSB {ids[h]}")
        if w:
            lines.append(f"1 WIFE {ids[w]}")
        lines += [f"1 CHIL {ids[k]}" for k in kids]
        if year:
            lines += ["1 MARR", f"2 DATE {year}", f"2 PLAC {places[place]}"]
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def person_id(con, locale: str, key: str) -> str:
    """The engine id the import gave the fixture person `key`."""
    given, surname = NAMES[locale][key]
    row = con.execute("SELECT id FROM persons WHERE given_name = ? AND surname = ?", (given, surname)).fetchone()
    if row is None:
        raise KeyError(key)
    return row[0]


def build_workspace(tmp_path: Path, locale: str = "cs", name: str = "ws"):
    """Init a workspace, import the invented GEDCOM, sync, and return (root, connection)."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    root = tmp_path / name
    init_workspace(str(root), project_id=f"couple-{locale}", name={"cs": "Rod Řezníčků", "fr": "Famille Lavergne",
                                                                    "en": "The Řezníček family"}[locale],
                   locale=locale)
    ged = tmp_path / f"{name}.ged"
    ged.write_text(gedcom_text(locale), encoding="utf-8")
    given, surname = NAMES[locale][ROOT]
    import_gedcom_to_workspace(str(ged), str(root), root_person=f"{given} {surname}")
    con = connect_db(default_db_path(str(root)))
    return root, con


def large_gedcom_text(people: int = 3000, seed: int = 7) -> str:
    """A synthetic tree of about `people` invented people: a deep pedigree for a couple, with cousin marriages
    that make ancestors repeat, and many collateral descendants."""
    rng = random.Random(seed)
    given_m = ["Adam", "Bořek", "Cyril", "Dalibor", "Emil", "Filip", "Hynek", "Ivo", "Jindřich", "Kamil"]
    given_f = ["Alena", "Blanka", "Cecílie", "Dana", "Edita", "Fanny", "Hana", "Irena", "Jitka", "Klára"]
    surnames = ["Kratochvíl", "Šebesta", "Ždárský", "Lněnička", "Vrabec", "Pecháček", "Úlehla", "Čížek"]
    indis: List[Tuple[str, str, str, str, int, int]] = []   # (id, given, surname, sex, birth, death)
    fams: List[Tuple[Optional[str], Optional[str], List[str], int]] = []

    def add(sex: str, birth: int) -> str:
        pid = f"@P{len(indis) + 1}@"
        given = rng.choice(given_m if sex == "M" else given_f)
        indis.append((pid, given, rng.choice(surnames), sex, birth, birth + rng.randint(30, 85)))
        return pid

    husband, wife = add("M", 1880), add("F", 1884)
    fams.append((husband, wife, [], 1905))
    frontier = [(husband, 1880), (wife, 1884)]
    pool: List[Tuple[str, str]] = []
    generation = 0
    while len(indis) < people * 0.45 and frontier and generation < 14:
        nxt = []
        for child, birth in frontier:
            if rng.random() < 0.08:
                continue   # line ends
            if pool and rng.random() < 0.06:
                # Give the child an ancestor couple already in the tree: pedigree collapse.
                f, m = rng.choice(pool)
                fams.append((f, m, [child], 0))
                continue
            f, m = add("M", birth - rng.randint(24, 36)), add("F", birth - rng.randint(20, 32))
            fams.append((f, m, [child], birth - 1))
            pool.append((f, m))
            nxt += [(f, birth - 30), (m, birth - 26)]
        frontier = nxt
        generation += 1
    ancestors = {p[0]: p for p in indis}
    keys = list(ancestors)
    while len(indis) < people:
        parent = ancestors[rng.choice(keys)]
        kids = [add(rng.choice("MF"), parent[4] + rng.randint(20, 40)) for _ in range(rng.randint(1, 4))]
        fams.append((parent[0], None, kids, 0) if parent[3] == "M" else (None, parent[0], kids, 0))
    lines = ["0 HEAD", "1 SOUR INVENTED", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    fams_of: Dict[str, List[str]] = {}
    famc_of: Dict[str, List[str]] = {}
    for i, (h, w, kids, _) in enumerate(fams):
        fid = f"@F{i + 1}@"
        for s in (h, w):
            if s:
                fams_of.setdefault(s, []).append(fid)
        for k in kids:
            famc_of.setdefault(k, []).append(fid)
    for pid, given, surname, sex, birth, death in indis:
        lines += [f"0 {pid} INDI", f"1 NAME {given} /{surname}/", f"1 SEX {sex}", "1 BIRT", f"2 DATE {birth}"]
        if death and death < 2020:
            lines += ["1 DEAT", f"2 DATE {death}"]
        lines += [f"1 FAMS {f}" for f in fams_of.get(pid, [])]
        lines += [f"1 FAMC {f}" for f in famc_of.get(pid, [])[:1]]
    for i, (h, w, kids, year) in enumerate(fams):
        lines.append(f"0 @F{i + 1}@ FAM")
        if h:
            lines.append(f"1 HUSB {h}")
        if w:
            lines.append(f"1 WIFE {w}")
        lines += [f"1 CHIL {k}" for k in kids]
        if year:
            lines += ["1 MARR", f"2 DATE {year}"]
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"
