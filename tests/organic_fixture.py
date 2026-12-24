"""An invented family without gaps: Camille Vaubrun and Jules Tessonnet, six full generations of ancestors on both
sides and three generations of descendants. It is the worst case for the room on a chart. Every name is made up."""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Dict, List, Tuple

MEN = "Antoine Étienne Gabriel Louis Martial Joseph René Lucien Auguste Émile Pierre Jean Guillaume Léonard Mathieu Benoît".split()
WOMEN = "Marie Jeanne Anne Louise Catherine Marguerite Madeleine Françoise Léonarde Yvonne Suzanne Mélanie Odette Agathe".split()
SURNAMES = ("Corméral Lestanque Morvillard Ardisson Tournebize Chastang Peyrolle Delorge Brissonnet Falgoux Montségur "
            "Rouvière Larnaudie Escudal Vigneresse Bourzac Dumontel Sarrazac Fontbelle Granouil Marsaloux Pradinas "
            "Thévenot Coudrier Laborderie Jarrige Verdeille Champeval Roubertou Maisonnial Combrouze Ladevèze").split()


def gedcom_text(depth: int = 6, seed: int = 11) -> str:
    rng = random.Random(seed)
    people: Dict[str, Tuple[str, str, str, int, bool]] = {}         # given, surname, sex, birth, living
    families: List[Tuple[str, str, List[str], int]] = []

    def add(key: str, sex: str, surname: str, birth: int, given: str = "") -> None:
        people[key] = (given or rng.choice(MEN if sex == "M" else WOMEN), surname, sex, birth, birth > 1965)

    def ancestors(key: str, level: int) -> None:
        if level == depth:
            return
        _, surname, _, birth, _ = people[key]
        add(key + "f", "M", surname, birth - rng.randint(25, 41))
        add(key + "m", "F", rng.choice(SURNAMES), birth - rng.randint(20, 36))
        families.append((key + "f", key + "m", [key], birth - 2))
        ancestors(key + "f", level + 1)
        ancestors(key + "m", level + 1)

    def children(husband: str, wife: str, birth: int, count: int, level: int, tag: str) -> None:
        kids = []
        for i in range(count):
            key, born, sex = f"{tag}.{i + 1}", birth + 24 + i * rng.randint(2, 3), rng.choice("MF")
            add(key, sex, people[husband][1], born)
            kids.append(key)
            if level < 3 and rng.random() < .85:
                spouse = key + "s"
                add(spouse, "F" if sex == "M" else "M", rng.choice(SURNAMES), born + rng.randint(-3, 4))
                pair = (key, spouse) if sex == "M" else (spouse, key)
                children(*pair, born, rng.randint(1, 4), level + 1, key)
        families.append((husband, wife, kids, birth + 22))

    add("c", "F", "Vaubrun", 1898, "Camille")
    add("j", "M", "Tessonnet", 1894, "Jules")
    ancestors("c", 0)
    ancestors("j", 0)
    children("j", "c", 1898, 5, 1, "d")
    ids = {key: f"@I{i + 1}@" for i, key in enumerate(people)}
    lines = ["0 HEAD", "1 SOUR INVENTED", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    for key, (given, surname, sex, birth, living) in people.items():
        lines += [f"0 {ids[key]} INDI", f"1 NAME {given} /{surname}/", f"1 SEX {sex}", "1 BIRT", f"2 DATE {birth}"]
        if not living:
            lines += ["1 DEAT", f"2 DATE {min(2020, birth + 48 + birth % 37)}"]
        lines += [f"1 FAMS @F{i + 1}@" for i, f in enumerate(families) if key in f[:2]]
        lines += [f"1 FAMC @F{i + 1}@" for i, f in enumerate(families) if key in f[2]]
    for i, (husband, wife, kids, year) in enumerate(families):
        lines += [f"0 @F{i + 1}@ FAM", f"1 HUSB {ids[husband]}", f"1 WIFE {ids[wife]}"]
        lines += [f"1 CHIL {ids[k]}" for k in kids] + ["1 MARR", f"2 DATE {year}"]
    return "\n".join(lines + ["0 TRLR"]) + "\n"


def build_workspace(tmp_path: Path) -> Tuple[Path, Any, str]:
    """Import the family; returns (root, connection, Camille's id)."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    root, ged = tmp_path / "full", tmp_path / "full.ged"
    init_workspace(str(root), project_id="organic", name="Vaubrun", locale="en")
    ged.write_text(gedcom_text(), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(root), root_person="Camille Vaubrun")
    con = connect_db(default_db_path(str(root)))
    person = con.execute("SELECT id FROM persons WHERE given_name = 'Camille' AND surname = 'Vaubrun'").fetchone()[0]
    return root, con, person
