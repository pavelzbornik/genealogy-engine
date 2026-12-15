"""Private, rebuildable index of INSEE fixed-width death files."""
from __future__ import annotations

import hashlib
from itertools import groupby
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path

from ...core.calendars import fold_ascii
from ...core.db import connect_db
from ...core.layout import folder
from ...core.storage import workspace_lock
from .catalogue import key

APPLICATION_ID = 0x494E5345
SCHEMA = """
CREATE TABLE files (digest TEXT PRIMARY KEY, name TEXT, registration TEXT, rows INTEGER);
CREATE TABLE deaths (
    surname_key TEXT, surname TEXT, given TEXT, sex TEXT, birth TEXT, birth_code TEXT,
    locality TEXT, country TEXT, death TEXT, death_code TEXT, act TEXT, digest TEXT, line INTEGER,
    PRIMARY KEY (surname_key, birth, given, death, death_code, act, birth_code, sex, surname, locality, country)
) WITHOUT ROWID;
"""


def parse(line):
    # Monthly releases can pad the 176 data columns to 198 with spaces.
    if len(line) < 176 or line[176:].strip(" ") or line[80] not in "12":
        raise ValueError("expected a 176-character INSEE record and sex 1 or 2")
    surname, sep, given = line[:80].strip().partition("*")
    if not sep or not key(surname):
        raise ValueError("missing surname or separator")
    birth, death = line[81:89], line[154:162]
    for stamp in (birth, death):
        if not re.fullmatch("[0-9]{8}", stamp):
            raise ValueError("invalid date")
        date(int(stamp[:4]) or 2000, int(stamp[4:6]) or 1, int(stamp[6:]) or 1)
    return (key(surname), surname.strip(), given.rstrip("/ "), line[80], birth, line[89:94].strip(),
            line[94:124].strip(), line[124:154].strip(), death, line[162:167].strip(), line[167:].strip())


def ingest(db, path, period):
    if not path.is_file():
        raise ValueError("Expected a local death file")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
        fingerprint = digest.hexdigest()
        if db.execute("SELECT 1 FROM files WHERE digest=?", (fingerprint,)).fetchone():
            return
        stream.seek(0)
        count = 0
        check = hashlib.sha256()
        for count, raw in enumerate(stream, 1):
            check.update(raw)
            try:
                raw = raw.rstrip(b"\r\n")
                try:
                    line = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    line = raw.decode("latin1")
                values = parse(line)
            except ValueError as exc:
                raise ValueError(f"{path.name} line {count}: {exc}") from exc
            db.execute("INSERT OR IGNORE INTO deaths VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (*values, fingerprint, count))
    if not count or check.digest() != digest.digest():
        raise ValueError("Empty file or file changed during import")
    match = re.search(r"(?:19|20)\d{2}(?:-?m?\d{2})?", path.stem)
    db.execute("INSERT INTO files VALUES (?,?,?,?)", (fingerprint, path.name,
               period or (match.group().replace("-m", "-") if match else None), count))


def search(db, surname, year=None):
    query = """SELECT d.surname, d.given, d.sex, d.birth, d.birth_code, d.locality, d.country,
               d.death, d.death_code, d.act, f.name AS source, f.registration, d.line
               FROM deaths d JOIN files f USING(digest) WHERE surname_key=?"""
    params = [key(surname)]
    if year:
        query += " AND birth BETWEEN ? AND ?"
        params.extend([f"{year:04}0000", f"{year:04}1231"])
    for row in db.execute(query+" ORDER BY birth, death, act", params):
        yield dict(row)


def assess(person, row):
    birth = (person["date_iso"] or "").replace("-", "")
    code = person["admin_code"]
    checks = {}
    if len(birth) == 8 and birth.isdigit():
        for field, a, b in (("year", 0, 4), ("month", 4, 6), ("day", 6, 8)):
            if int(birth[a:b]) and int(row["birth"][a:b]):
                checks[field] = birth[a:b] == row["birth"][a:b]
    if code and row["birth_code"]:
        checks["place"] = code.upper() == row["birth_code"]
    elif person["place"] and row["locality"]:
        checks["place"] = key(person["place"]) == key(row["locality"])
    if person["sex"] in ("M", "F"):
        checks["sex"] = row["sex"] == ("1" if person["sex"] == "M" else "2")
    if False in checks.values():
        level = "conflict"
    elif all(checks.get(k) for k in ("year", "month", "day", "place")) and person["given_name"]:
        level = "strong"
    else:
        level = "partial"
    return dict(row, assessment=level, checks=checks)


def tokens(name):
    return re.findall("[a-z0-9]+", fold_ascii(name))


def match(db, tree):
    people = tree.execute("""
        SELECT p.id, p.surname, p.maiden_surname, p.given_name, p.sex,
               e.id AS event_id, e.year, e.date_iso, pl.admin_code, pl.name AS place
        FROM persons p LEFT JOIN (
            SELECT ep.person_id, ev.* FROM event_participants ep JOIN events ev ON ev.id=ep.event_id
            WHERE ep.role='principal' AND ev.kind='birth' AND ev.status='accepted'
        ) e ON e.person_id=p.id
        LEFT JOIN places pl ON pl.id=e.place_id
        WHERE NOT EXISTS (SELECT 1 FROM event_participants ep JOIN events ev ON ev.id=ep.event_id
            WHERE ep.person_id=p.id AND ep.role='principal' AND ev.kind='death' AND ev.status='accepted')
        ORDER BY p.id, e.id
    """)
    results = []
    for person_id, events in groupby(people, lambda p: p["id"]):
        births = list(events)
        person = births[0]
        years = {b["year"] for b in births if b["year"]}
        given = tokens(person["given_name"])
        if not years and not given:
            continue
        candidates = []
        truncated = False
        surnames = {key(s) for s in (person["surname"], person["maiden_surname"]) if s}
        search_years = sorted(y for y in years if y >= 1840) if years else [None]
        for year in search_years:
            for surname in sorted(surnames):
                for row in search(db, surname, year):
                    if given and tokens(row["given"])[:len(given)] != given:
                        continue
                    if not year and len(candidates) >= 100:
                        truncated = True
                        break
                    if len(births) == 1:
                        candidate = assess(person, row)
                    else:
                        candidate = dict(row, assessment="multiple_births", checks_by_event={
                            b["event_id"]: assess(b, row)["checks"] for b in births})
                    candidates.append(candidate)
                if truncated:
                    break
        if candidates:
            results.append(dict(person=person_id, candidates=candidates, truncated=truncated,
                                ambiguous=len(candidates) > 1 or len(births) > 1))
    return results


def validate(path):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Refusing a linked INSEE cache")
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise ValueError("Not an engine INSEE cache")


def status(db):
    return dict(exists=True, count=db.execute("SELECT count(*) FROM deaths").fetchone()[0],
                files=[dict(row) for row in db.execute("SELECT * FROM files ORDER BY name")])


def revision(path):
    if path.exists():
        info = path.stat()
        return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size
    return None


def handle(args, root, db_path):
    path = Path(folder(root, "work")) / "insee.sqlite"
    action = args.insee_cmd
    validate(path)
    if action in ("clear", "import"):
        with workspace_lock(root):
            validate(path)
            if action == "clear":
                if not args.confirm:
                    raise ValueError("Use --confirm to remove the local INSEE cache")
                if not path.exists():
                    return {"cleared": False}
                path.unlink()
                return {"cleared": True}
            before = revision(path)
        # Build replacements beside the old file. A failed parse leaves it intact.
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            target = Path(tmp) / path.name
            with closing(sqlite3.connect(target)) as db:
                db.row_factory = sqlite3.Row
                if before and not args.replace:
                    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as old:
                        old.backup(db)
                else:
                    db.executescript(SCHEMA)
                    db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                for name in args.files:
                    ingest(db, Path(name), args.period)
                db.commit()
                result = status(db)
            target.chmod(0o600)
            with workspace_lock(root):
                validate(path)
                if before != revision(path):
                    raise ValueError("Cache changed during import. Retry with the current files.")
                target.replace(path)
            return result
    if not path.exists():
        if action == "status":
            return {"exists": False}
        raise ValueError("Run fr insee import first")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if action == "status":
            return status(db)
        if action == "search":
            return list(search(db, args.surname, args.birth))
        with closing(connect_db(db_path, read_only=True)) as tree:
            return match(db, tree)
