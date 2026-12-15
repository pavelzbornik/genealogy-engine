"""Guided searches. The caller supplies transcriptions, never inferred heirs."""
from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path

from ...core.calendars import fold_ascii
from ...core.db import connect_db
from .catalogue import key, sources, source
from .francearchives import francearchives_search_url

STEPS = {
    "succession": [
        "Identify the bureau de l'enregistrement for the last residence at death. Check historical boundaries.",
        "Look under the surname initial in tables de successions et absences, including later registrations.",
        "Follow the date and number to the déclaration de mutation par décès. Check the original death act.",
        "Transcribe named heirs and their stated relationships. Omission does not establish death or disinheritance.",
    ],
    "property": [
        "Find the section and parcel on the plan cadastral and check the état de section.",
        "Follow owner accounts and transfers in the matrices cadastrales. Ownership does not prove residence.",
        "Use the bureau des hypothèques tables and répertoire to locate the transcription, then the notarial deed.",
    ],
    "emigration": [
        "Check passports in the prefecture of residence. Permission to leave does not establish departure.",
        "Look for listes de passagers by shipping line, ship, sailing date and direction. Check rôles d'équipage for crew.",
        "Confirm arrival in the destination port manifest and compare age, birthplace, occupation and companions.",
    ],
}
CAPTURE = {
    "succession": ["office", "volume", "page", "declaration date and number", "heirs", "residences", "property"],
    "property": ["commune", "section", "parcel", "folio", "owner", "transfer date", "notary", "deed reference"],
    "emigration": ["passport", "ship", "line", "departure", "arrival", "passenger or crew", "manifest reference"],
}


def compare(con, person, data):
    if not con.execute("SELECT 1 FROM persons WHERE id=?", (person,)).fetchone():
        raise ValueError("Unknown person in projection. Run sync and check --person.")
    if not isinstance(data, dict) or not isinstance(data.get("heirs"), list):
        raise ValueError("Expected an object with an heirs array")
    relatives = {}
    for row in con.execute("""
        SELECT DISTINCT p.id, p.given_name, p.surname, p.maiden_surname, p.full_name,
          CASE WHEN r.kind='couple' THEN 'spouse' WHEN r.from_person_id=:id THEN 'child'
               ELSE 'parent' END AS relationship
        FROM relationships r JOIN persons p ON p.id=CASE WHEN r.from_person_id=:id
          THEN r.to_person_id ELSE r.from_person_id END
        WHERE r.status='accepted' AND r.kind IN ('parent_child','couple')
          AND (r.from_person_id=:id OR r.to_person_id=:id) ORDER BY p.id
    """, {"id": person}):
        names = {row["full_name"]}
        for surname in (row["surname"], row["maiden_surname"]):
            if surname:
                names.update((row["given_name"]+" "+surname, surname+" "+row["given_name"]))
        for name in set(map(key, names)):
            if name:
                relatives.setdefault(name, []).append(dict(row))
    result = []
    for heir in data["heirs"]:
        if not isinstance(heir, dict) or not isinstance(heir.get("name"), str) or not key(heir["name"]):
            raise ValueError("Each heir needs a name")
        matches = relatives.get(key(heir["name"]), [])
        role = heir.get("relationship")
        if not matches:
            status = "possible_new"
        elif len(matches) > 1:
            status = "ambiguous"
        elif role not in ("child", "parent", "spouse"):
            status = "name_only"
        elif matches[0]["relationship"] != role:
            status = "conflict"
        else:
            status = "agreement"
        result.append(dict(heir=heir, status=status, candidates=matches))
    return result


def guide(args, root, db_path):
    kind = args.fr_cmd
    place = args.port if kind == "emigration" else args.place
    rows = list(sources(place, args.dept, args.start, args.end, kind=kind))
    gaps = [] if rows else ["No local collection listed for this search. Check the archive catalogue."]
    if kind == "succession":
        if not any(row.get("office_directory") and row.get("office") for row in rows):
            gaps.append("Verify the responsible office for this residence and year.")
        elif args.start is None or args.start < 1790 or args.end is None or args.end > 1969:
            gaps.append("This office mapping covers 1790 to 1969 only. Check the directory for other years.")
    terms = [place, args.surname, *args.variant]
    if args.surname:
        terms.append(fold_ascii(args.surname).upper())
    if kind == "emigration":
        terms.extend([args.destination, "passeports", "listes de passagers", "rôles d'équipage"])
        if key(args.destination) in ("us", "usa", "unitedstates", "etatsunis") and (
                (args.end or 9999) >= 1820 and (args.start or 0) <= 1982):
            rows.append(source(kind, "US arrivals by port, with gaps", "national", None,
                               "https://www.archives.gov/research/immigration/passenger-arrival", (1820, 1982)))
    elif kind == "property":
        if not (args.surname or args.parcel):
            raise ValueError("Supply --owner or --parcel")
        terms.extend([args.parcel, "cadastre", "hypothèques"])
    else:
        terms.extend(row.get("office") for row in rows)
        terms.extend(["tables de successions et absences", "mutations par décès"])
    terms = list(dict.fromkeys(t for t in terms if t))
    result = dict(sources=rows, steps=STEPS[kind], capture=CAPTURE[kind], gaps=gaps, terms=terms,
                  search=francearchives_search_url(" ".join(filter(None, (place, args.surname))),
                                                   date_from=args.start, date_to=args.end))
    if kind == "succession":
        if bool(args.person) != bool(args.transcription):
            raise ValueError("Supply --person and --transcription together")
        if args.person:
            data = json.loads(Path(args.transcription).read_text(encoding="utf-8-sig"))
            with closing(connect_db(db_path, read_only=True)) as con:
                result.update(transcription=data, comparison=compare(con, args.person, data))
    return result
