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
