"""An invented couple, Camille Vaubrun and Jules Tessonnet, with about 600 known ancestors in ten generations and some
of them reached on several lines. Every name is made up."""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from organic_fixture import MEN, SURNAMES, WOMEN

# How likely somebody's parents are known, by the generation of that person.
KNOWN = (1, 1, 1, 1, .94, .84, .74, .68, .62, .6)
# (side and generation of the person whose parents are taken, side and generation of the person who gets them too)
SHARED_AT_7 = (("j", 5), ("c", 6))          # parents at generation 6 of Jules and 7 of Camille
MERGES = ((("j", 3), ("j", 3)), SHARED_AT_7, (("j", 6), ("c", 7)), (("c", 6), ("c", 7)))


def gedcom_text(seed: int = 3, depth: int = 10, merges: Tuple = MERGES, living: Tuple[str, ...] = ()) -> str:
    rng = random.Random(seed)
    people: Dict[str, Tuple[str, str, str, int, bool]] = {}     # given, surname, sex, birth, living
    generation: Dict[str, int] = {}
    parents: Dict[str, Tuple[str, str]] = {}
    families: List[Tuple[str, str, List[str]]] = []

    def add(key: str, sex: str, surname: str, birth: int, given: str = "") -> None:
        if not given:
            given = rng.choice(MEN if sex == "M" else WOMEN)
            given += "-" + rng.choice(MEN if sex == "M" else WOMEN) if rng.random() < .12 else ""
        people[key] = (given, surname, sex, birth, birth > 1930 or key in living)

    def ancestors(key: str, level: int) -> None:
        generation[key] = level
        if level == depth or rng.random() > KNOWN[level]:
            return
        _, surname, _, birth, _ = people[key]
        add(key + "f", "M", surname, birth - rng.randint(24, 38))
        add(key + "m", "F", rng.choice(SURNAMES), birth - rng.randint(20, 34))
        parents[key] = (key + "f", key + "m")
        ancestors(key + "f", level + 1)
        ancestors(key + "m", level + 1)

    add("j", "M", "Tessonnet", 1934, "Jules")
    add("c", "F", "Vaubrun", 1937, "Camille")
    ancestors("j", 0)
    ancestors("c", 0)
    for (side, at), (other, deeper) in merges:
        giver = rng.choice([k for k in parents if k[0] == side and generation[k] == at and parents[k][0] in parents])
        taker = rng.choice([k for k in sorted(generation) if k[0] == other and generation[k] == deeper and k != giver
                            and not giver.startswith(k)])
        parents[taker] = parents[giver]
    for child, pair in parents.items():
        found = next((f for f in families if f[:2] == pair), None)
        if found:
            found[2].append(child)
        else:
            families.append((*pair, [child]))
    kids, grandchildren = ["d1", "d2", "d3"], {"d1": 3, "d3": 4}
    for i, key in enumerate(kids):
        add(key, "MFF"[i], "Tessonnet", 1958 + 3 * i)
    families.append(("j", "c", kids))
    for key, count in grandchildren.items():
        spouse = key + "s"
        add(spouse, "F" if people[key][2] == "M" else "M", rng.choice(SURNAMES), 1960)
        below = [f"{key}.{i}" for i in range(count)]
        for i, kid in enumerate(below):
            add(kid, rng.choice("MF"), people[key][1] if people[key][2] == "M" else people[spouse][1], 1984 + 3 * i)
        families.append((key, spouse, below) if people[key][2] == "M" else (spouse, key, below))
    ids = {key: f"@I{i + 1}@" for i, key in enumerate(people)}
    lines = ["0 HEAD", "1 SOUR INVENTED", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    for key, (given, surname, sex, birth, alive) in people.items():
        lines += [f"0 {ids[key]} INDI", f"1 NAME {given} /{surname}/", f"1 SEX {sex}"]
        # Some dates are missing, but never both of somebody who might then count as living.
        if len(key) < 6 or birth % 5:
            lines += ["1 BIRT", f"2 DATE {birth}"]
        if not alive:
            lines += ["1 DEAT", f"2 DATE {birth + 38 + birth % 41}"]
        lines += [f"1 FAMS @F{i + 1}@" for i, f in enumerate(families) if key in f[:2]]
        lines += [f"1 FAMC @F{i + 1}@" for i, f in enumerate(families) if key in f[2]]
    for i, (husband, wife, children) in enumerate(families):
        lines += [f"0 @F{i + 1}@ FAM", f"1 HUSB {ids[husband]}", f"1 WIFE {ids[wife]}"]
        lines += [f"1 CHIL {ids[k]}" for k in children]
    return "\n".join(lines + ["0 TRLR"]) + "\n"


def build_workspace(tmp_path: Path, locale: Optional[str] = None, **kwargs: Any) -> Tuple[Path, Any, str]:
    """Import the family; returns (root, connection, Jules's id)."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    root, ged = tmp_path / "canopy", tmp_path / "canopy.ged"
    init_workspace(str(root), project_id="canopy", name="Tessonnet", locale=locale or "fr")
    ged.write_text(gedcom_text(**kwargs), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(root), root_person="Jules Tessonnet")
    con = connect_db(default_db_path(str(root)))
    person = con.execute("SELECT id FROM persons WHERE given_name = 'Jules' AND surname = 'Tessonnet'").fetchone()[0]
    return root, con, person
