"""A made-up tree the size of a large real one, in SQLite only, with few names shared by many people.

`build(con)` fills a synced database. Every living person has dead namesakes. The old records and the templated notes
mean those; `PLANTED` lists the few texts that really mean a living person, by the entry and field the export reports.
"""
from __future__ import annotations

import random

GIVEN_M = ["Josef", "Karel", "Tomáš", "Matěj", "Vojtěch", "Šimon", "Ondřej", "Prokop"]
GIVEN_F = ["Rozálie", "Ludmila", "Barbora", "Dorota", "Apolena", "Kunhuta", "Salomena", "Veronika"]
STEMS = ["Vrbat", "Kolín", "Lipovsk", "Hrušk", "Dolejš", "Medřick", "Skaličk", "Jelínk", "Topol", "Zahrad", "Brodsk",
         "Paseck", "Olšan", "Rákosn", "Javork", "Klenot", "Mlejnk", "Pecháč", "Strnad", "Sýkor"]
SURNAMES = [stem + end for stem in STEMS for end in ("ář", "or", "un", "aš")]
PEOPLE, LIVING, RECORDS = 12_000, 1_200, 6_000

PLANTED = {
    ("record rec_7, title", "L7"): ("records", "title", "rec_7", "Křest, opsal {}"),
    ("record rec_8, summary", "L8"): ("records", "summary", "rec_8", "Křest 1850. Fotografii má pravnuk {}."),
    ("record rec_9, translation", "L9"): ("records", "translation_text", "rec_9", "Pokřtěn Jan. Na okraji: 1999 opis pro {}."),
    ("person D10, notes", "L10"): ("persons", "notes", "D10", "Na statku dnes žije {}."),
    ("record rec_11, url", "L11"): ("records", "url", "rec_11", "https://example.org/album/{}"),
}


def _name(rng, n):
    female = n % 2
    surname = rng.choice(SURNAMES)
    return rng.choice(GIVEN_F if female else GIVEN_M), surname + ("ová" if female else ""), "F" if female else "M"


def build(con) -> None:
    rng = random.Random(7)
    names, people, computed, links, records, notes = {}, [], [], [], [], {}
    births = []
    for n in range(PEOPLE):
        living = n < LIVING
        pid = f"L{n}" if living else f"D{n - LIVING}"
        given, surname, sex = _name(rng, n)
        if living and n > 11 and n % 5:  # most living people have a name nobody had before
            surname = "Nov" + "".join("bdklmprst"[n // 9 ** i % 9] + "aeiou"[(n + i) % 5] for i in range(4))
        year = 1930 + n % 80 if living else 1700 + n % 190
        names[pid] = f"{given} {surname}"
        people.append((pid, given, surname, names[pid], sex))
        known = not living or n % 6
        computed.append((pid, 1, int(living), year if known else None, None if living else year + 60,
                         year if known else (1925 if n % 12 else None)))
        if known:
            births.append((f"evb_{pid}", year, pid))
    dead = [f"D{n}" for n in range(PEOPLE - LIVING)]
    for n in range(RECORDS):
        child, father, godparent = (dead[(n * k + k) % len(dead)] for k in (1, 7, 13))
        year = 1700 + n % 190
        title = f"Křest {names[child]}"
        reading = f"Dne 3. května pokřtěn {names[child]}, otec {names[father]}, kmotr {names[godparent]}."
        summary = f"Křest {names[child]}, otec {names[father]}, kmotr {names[godparent]}."
        records.append([f"rec_{n}", "v_big", str(n), "baptism", f"{year}-05-03", year, f"3. 5. {year}", title, summary,
                        reading, "" if n % 3 else reading])
        links += [(child, f"rec_{n}"), (father, f"rec_{n}")]
    for n in range(0, 9_000, 2):  # a note per person, most of it from a few templates and few enough names
        father = dead[n % 400]
        notes[dead[n]] = f"Podle rodokmenu z roku 1938 byl otcem {names[father]}, sedlák."
    con.executemany("INSERT INTO persons(id, given_name, surname, full_name, sex, source_file) VALUES (?,?,?,?,?,'t')", people)
    con.executemany("INSERT INTO person_computed(person_id, in_main_component, is_living, birth_year, death_year, "
                    "est_birth_min) VALUES (?,?,?,?,?,?)", computed)
    con.executemany("INSERT INTO events(id, kind, year, precision, source_file) VALUES (?,'birth',?,'year','t')",
                    [(e, y) for e, y, _ in births])
    con.executemany("INSERT INTO event_participants(event_id, person_id, role, source_file) VALUES (?,?,'principal','t')",
                    [(e, p) for e, _, p in births])
    con.execute("INSERT INTO volumes(id, title, extra_json, source_file) VALUES ('v_big', 'Matrika N 3', '{\"kind\": \"parish\"}', 't')")
    con.executemany("INSERT INTO records(id, volume_id, scan, kind, date_iso, year, date_text, title, summary, orig_text, "
                    "translation_text, source_file) VALUES (?,?,?,?,?,?,?,?,?,?,?,'t')", records)
    con.executemany("INSERT INTO person_records(person_id, record_id, via, confidence) VALUES (?,?,'test','doc')", sorted(set(links)))
    con.executemany("UPDATE persons SET notes=? WHERE id=?", [(text, pid) for pid, text in notes.items()])
    for (_, pid), (table, column, key, text) in PLANTED.items():
        con.execute(f"UPDATE {table} SET {column}=? WHERE id=?", (text.format(names[pid]), key))
        if table == "records":
            con.execute("DELETE FROM person_records WHERE record_id=? AND person_id IN "
                        "(SELECT id FROM persons WHERE full_name=?)", (key, names[pid]))
    con.commit()


# The second pattern: a French branch. Forty living people without any date share a surname and the first part of their
# compound given names with an ancestor whom hundreds of dated records name.
SECOND = ["Claude", "Marc", "Paul", "Luc", "Pierre", "Louis", "Michel", "Yves", "René", "Noël"]
COMPOUND = 40
PLANTED_COMPOUND = {
    ("person F1, notes", "C0"): ("persons", "notes", "F1", "La maison est à {}."),
    ("record fr_3, title", "C1"): ("records", "title", "fr_3", "Baptême, photo de {}"),
    ("record fr_4, summary", "C2"): ("records", "summary", "fr_4", "Baptême. Copie chez J.-P. Dupontel."),
}


def add_compound(con) -> None:
    def person(pid, given, living, year, estimate):
        con.execute("INSERT INTO persons(id, given_name, surname, full_name, sex, source_file) VALUES (?,?,'Dupontel',?,'M','t')",
                    (pid, given, f"{given} Dupontel"))
        con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, birth_year, est_birth_min) "
                    "VALUES (?,1,?,?,?)", (pid, living, year, estimate))
        # As an import leaves it: a birth event, with or without a year.
        con.execute("INSERT INTO events(id, kind, year, precision, source_file) VALUES (?,'birth',?,?,'t')",
                    (f"evb_{pid}", year, "year" if year else "unknown"))
        con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) VALUES (?,?,'principal','t')",
                    (f"evb_{pid}", pid))

    names = {}
    for n in range(COMPOUND):
        given = ("Jean-" if n % 3 else "Jean ") + SECOND[n % 10]
        names[f"C{n}"] = f"{given} Dupontel"
        person(f"C{n}", given, 1, None, 1849 + n)
    for n, given in enumerate(["Jean", "Anne", "Mathurin", "Perrine"]):
        person(f"F{n}", given, 0, 1715 + n, 1715 + n)
    con.execute("INSERT INTO volumes(id, title, extra_json, source_file) VALUES ('v_fr', 'BMS 1740-1840', '{\"kind\": \"parish\"}', 't')")
    for n in range(500):
        year = 1740 + n % 100
        # Only half of them have the ancestor linked, and few are transcribed.
        con.execute("INSERT INTO records(id, volume_id, scan, kind, date_iso, year, date_text, title, summary, orig_text, source_file) "
                    "VALUES (?,'v_fr',?,'baptism',?,?,?,?,?,?,'t')",
                    (f"fr_{n}", str(n), str(year), year, str(year), "Baptême de Perrine Dupontel, fille de Jean Dupontel",
                     "Jean Dupontel, laboureur, présente sa fille Perrine." if n % 2 else "Le parrain est Jean Dupontel.",
                     "" if n % 10 else "Jean Dupontel pere"))
        con.execute("INSERT INTO person_records(person_id, record_id, via, confidence) VALUES (?,?,'test','doc')",
                    ("F0" if n % 2 else "F3", f"fr_{n}"))
    con.execute("UPDATE persons SET notes='Fille de Jean Dupontel et de Anne.' WHERE id IN ('F2', 'F3')")
    for (_, pid), (table, column, key, text) in PLANTED_COMPOUND.items():
        con.execute(f"UPDATE {table} SET {column}=? WHERE id=?", (text.format(names[pid]), key))
    con.commit()


# The third pattern: undated people who may have lived until yesterday, with the names of dead people in the records of
# the same decades. The records are linked to the dead ones.
PLANTED_NAMESAKES = {
    ("record cz_2, title", "N2"): ("records", "title", "cz_2", "Křest, opsal vnuk {}"),
    ("record cz_3, summary", "N3"): ("records", "summary", "cz_3", "Zápis o {}, 1975 ve Lhotě"),
    ("record cz_4, translation", "N4"): ("records", "translation_text", "cz_4", "{} a {} mladší"),
    ("person M5, notes", "N5"): ("persons", "notes", "M5", "Dům má dnes {}."),
}


def add_namesakes(con) -> None:
    given = ["Jan", "Josef", "Karel", "Tomáš", "Matěj", "Vojtěch", "Šimon", "Prokop"]
    names = {f"N{n}": f"{name} Vrbatář" for n, name in enumerate(given)}
    links = []
    for n, name in enumerate(given):
        people = [(f"N{n}", 1, None, None, 1816 + n)] + [
            (f"{key}{n}", 0, 1790 + 30 * k + n, 1860 + 30 * k + n, 1790 + 30 * k + n) for k, key in enumerate("MOP")]
        for pid, living, birth, death, estimate in people:
            con.execute("INSERT INTO persons(id, given_name, surname, full_name, sex, notes, source_file) "
                        "VALUES (?,?,'Vrbatář',?,'M',?,'t')",
                        (pid, name, names[f"N{n}"], "" if living else f"{names[f'N{n}']}, sedlák, zemřel {death}."))
            con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, birth_year, death_year, est_birth_min) "
                        "VALUES (?,1,?,?,?,?)", (pid, living, birth, death, estimate))
    con.execute("INSERT INTO volumes(id, title, source_file) VALUES ('v_cz', 'Pozemková kniha', 't')")
    for n in range(800):
        who, year = n % 8, 1840 + n % 80
        name = names[f"N{who}"]
        kind = ("property", "baptism", "other", "family_document")[n // 8 % 4]
        con.execute("INSERT INTO records(id, volume_id, kind, date_iso, year, date_text, title, translation_text, source_file) "
                    "VALUES (?,'v_cz',?,?,?,?,?,?,'t')",
                    (f"cz_{n}", kind, str(year), year, str(year), f"Smlouva: {name}, čp. 12", f"Roku {year} předstoupil {name} a koupil pole."))
        links.append((f"{'MOP'[n % 3]}{who}", f"cz_{n}"))
    con.executemany("INSERT INTO person_records(person_id, record_id, via, confidence) VALUES (?,?,'test','doc')", links)
    for (_, pid), (table, column, key, text) in PLANTED_NAMESAKES.items():
        con.execute(f"UPDATE {table} SET {column}=? WHERE id=?", (text.format(names[pid], names[pid]), key))
        if column == "summary":
            con.execute("UPDATE records SET translation_text='' WHERE id=?", (key,))
    con.commit()
