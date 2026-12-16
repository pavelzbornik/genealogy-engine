"""Stream local transcriptions and Vienna OCR. Never persist data or infer kinship."""
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import date
import re
from pathlib import Path

from ...core.db import connect_db
from ..fr.catalogue import key
from ..fr.insee import event_interval, life_bounds

KINDS = {"birth", "death", "burial", "notice", "residence", "directory"}
REQUIRED = {"source", "kind", "surname", "given", "date"}


def interval(value):
    if not value:
        return "0000-01-01", "9999-12-31", "unknown"
    if not re.fullmatch(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?", value):
        raise ValueError("use YYYY, YYYY-MM or YYYY-MM-DD")
    parts = [int(x) for x in value.split("-")]
    first = date(*(parts + [1] * (3 - len(parts))))
    if len(parts) == 1:
        return first.isoformat(), f"{value}-12-31", "year"
    if len(parts) == 2:
        from calendar import monthrange
        return first.isoformat(), f"{value}-{monthrange(*parts)[1]}", "month"
    return value, value, "day"


def records(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        try:
            fields = reader.fieldnames or []
            if not REQUIRED.issubset(fields) or len(set(fields)) != len(fields):
                raise ValueError(f"{path} line 1: expected unique columns including {sorted(REQUIRED)}")
            for row in reader:
                if None in row or None in row.values() or row["kind"] not in KINDS or not (
                        row["source"].strip() and key(row["surname"])):
                    raise ValueError(f"{path} line {reader.line_num}: invalid fields, source, kind or surname")
                try:
                    _, _, precision = interval(row["date"])
                except ValueError as exc:
                    raise ValueError(f"{path} line {reader.line_num}: {exc}") from exc
                yield dict(row, line=reader.line_num, precision=precision)
        except csv.Error as exc:
            raise ValueError(f"{path} line {reader.line_num + 1}: {exc}") from exc


# Require one entry per line. A heading or an uncertain break ends a surname run.
ENTRY = re.compile(r"^([^\s,]+)\s+([^,]{1,60}),\s*(.+)$")


def directory(path, year):
    surname = None
    with Path(path).open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            for column, part in enumerate(re.split(r"[\t\f]", line), 1):
                if column > 1:
                    surname = None
                raw = part.strip()
                match = ENTRY.match(raw)
                if not match:
                    surname = None
                    continue
                name, given, details = match.groups()
                if name in ("-", "—", "–"):
                    if not surname:
                        continue
                elif name[0].isupper() and key(name) and given[0].isupper():
                    surname = name
                else:
                    surname = None
                    continue
                yield dict(source=f"Lehmann {year}", kind="directory", surname=surname,
                           given=given, date=str(year), precision="year", raw=raw, line=number,
                           column=column, details=details)


def households(path):
    groups = defaultdict(list)
    for row in records(path):
        if row["kind"] != "residence" or not all(row.get(k, "").strip() for k in ("date", "address", "given")):
            raise ValueError(f"{path} line {row['line']}: expected dated residence, address and given name")
        groups[(row["date"], row["address"])].append(row)
    if len(groups) < 2:
        raise ValueError("Supply at least two dated households")
    changes = []
    previous = None
    for (stamp, address), group in sorted(groups.items()):
        names = [r["given"] + " " + r["surname"] for r in group]
        current = Counter(map(key, names))
        labels = {key(n): n for n in names}
        if previous:
            before, old_address, prior, old_labels = previous
            if interval(before)[1] >= interval(stamp)[0]:
                raise ValueError("Household dates overlap. Compare one sequence at a time.")
            labels = {**old_labels, **labels}
            ambiguous = {n for n in labels if max(prior[n], current[n]) > 1}
            changes.append(dict(
                start=before, end=stamp, from_address=old_address, to_address=address,
                arrivals=sorted(labels[n] for n in current.keys() - prior.keys() - ambiguous),
                departures=sorted(labels[n] for n in prior.keys() - current.keys() - ambiguous),
                repeated_names=sorted(labels[n] for n in prior.keys() & current.keys() - ambiguous),
                ambiguous=sorted(labels[n] for n in ambiguous)))
        previous = stamp, address, current, labels
    return dict(changes=changes, entries=[r for group in groups.values() for r in group],
                caution="Name comparisons only. Shared residence does not establish kinship.")


def tree_index(db, selected):
    names = defaultdict(dict)
    for row in db.execute("SELECT id,given_name,surname,maiden_surname FROM persons ORDER BY id"):
        if selected and row["id"] not in selected:
            continue
        for surname in (row["surname"], row["maiden_surname"]):
            if key(surname) and key(row["given_name"]):
                names[key(surname)][row["id"]] = row["given_name"]
    facts = defaultdict(list)
    for row in db.execute("""
        SELECT ep.person_id, e.kind, e.year, e.year_end, e.date_iso, e.precision,
               a.label AS address, coalesce(ep.occupation,e.occupation) AS occupation
        FROM event_participants ep JOIN events e ON ep.event_id=e.id
        LEFT JOIN addresses a ON a.id=e.address_id
        WHERE e.status='accepted' AND (ep.role='principal' OR (e.kind='residence' AND ep.role='resident'))
    """):
        if not selected or row["person_id"] in selected:
            facts[row["person_id"]].append(row)
    relatives = defaultdict(lambda: defaultdict(set))
    for row in db.execute("""
        SELECT r.kind, r.from_person_id, r.to_person_id, a.given_name, a.surname, b.given_name, b.surname
        FROM relationships r JOIN persons a ON r.from_person_id=a.id JOIN persons b ON r.to_person_id=b.id
        WHERE r.status='accepted' AND r.kind IN ('parent_child','couple')
    """):
        kind, first, second, ag, an, bg, bn = row
        if kind == "couple":
            relatives[first]["spouse"].add(key(bg + bn))
        relatives[second]["spouse" if kind == "couple" else "parents"].add(key(ag + an))
    return names, facts, relatives, life_bounds(db)


def assess(row, pid, facts, family, bounds):
    low, high, _ = interval(row["date"])
    low, high = low.replace("-", ""), high.replace("-", "")
    kind = row["kind"]
    conflicts, support = set(), set()
    latest_birth, earliest_death = bounds
    if kind == "birth" and low > latest_birth:
        conflicts.add("birth after known activity")
    if kind in ("death", "burial") and high < earliest_death:
        conflicts.add("before known activity")
    for event_kind in ("birth", "death"):
        spans = [event_interval(e) for e in facts if e["year"] and e["kind"] == event_kind
                 and e["precision"] not in ("about", "approx")]
        if not spans:
            continue
        if kind == event_kind and row["date"]:
            if all(low > end or high < start for start, end in spans):
                conflicts.add("different " + event_kind + " date")
            else:
                support.add(event_kind + " interval overlaps")
        if event_kind == "birth" and kind != "birth":
            if all(high < start for start, _ in spans):
                conflicts.add("before birth")
            elif kind == "directory" and all(int(high[:4]) - int(start[:4]) < 18 for start, _ in spans):
                conflicts.add("under 18 in directory year")
        if event_kind == "death" and kind in ("birth", "residence", "directory") and all(low > end for _, end in spans):
            conflicts.add("after death")
    for field in ("address", "occupation"):
        values = {key(e[field]) for e in facts if key(e[field])}
        text = key(row.get(field) or row.get("details"))
        if any(value == text or (len(value) >= 5 and value in text) for value in values):
            support.add(field)
    for field in ("parents", "spouse"):
        if any(name and name in key(row.get(field)) for name in family[field]):
            support.add(field)
    return dict(person=pid, status="conflict" if conflicts else "tentative",
                support=sorted(support), conflicts=sorted(conflicts))


def run(args, db_path):
    if args.limit < 1:
        raise ValueError("--limit must be positive")
    if args.lehmann is not None and not 1859 <= args.lehmann <= 1922:
        raise ValueError("Lehmann editions span 1859 to 1922")
    matching = args.action == "match"
    if matching:
        with closing(connect_db(db_path, read_only=True)) as db:
            names, facts, relatives, bounds = tree_index(db, set(args.person))
    rows = directory(args.path, args.lehmann) if args.lehmann else records(args.path)
    result = dict(records=[], truncated=False, path=args.path)
    for row in rows:
        if result["truncated"]:
            continue  # Validate remaining CSV rows without evaluating more candidates.
        surname = key(row["surname"])
        if args.surname and surname != key(args.surname):
            continue
        if matching:
            candidates = []
            given_text = row["given"]
            if args.lehmann:
                given_text = re.sub(r"^(?:Dr|Prof|Ing)\.\s+", "", given_text)

            for pid, given in names.get(surname, {}).items():
                if key(given_text) and (key(given_text) == key(given) or
                        key(given_text.split()[0]) == key(given.split()[0])):
                    candidates.append(assess(row, pid, facts[pid], relatives[pid], bounds[pid]))
            if not candidates and (args.lehmann or surname not in names):
                continue
            row.update(candidates=candidates[:args.limit], ambiguous=len(candidates) > 1,
                       truncated=len(candidates) > args.limit)
        if len(result["records"]) >= args.limit:
            result["truncated"] = True
            if args.lehmann:
                break
            continue
        result["records"].append(row)
    return result
