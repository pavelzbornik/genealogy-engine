"""Private, rebuildable index of INSEE fixed-width death files."""
from __future__ import annotations

import csv
import hashlib
from collections import defaultdict
from itertools import groupby
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ...core.calendars import fold_ascii
from ...core.db import connect_db
from ...core.layout import folder
from ...core.ontology import load_ontology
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


class InvalidLeapDay(ValueError):
    pass


def parse(line):
    # The 1994 release adds a marker, 13 spaces and eight zeros. Monthly files pad with spaces.
    if len(line) < 176 or line[80] not in "12" or not re.fullmatch(" *|[NDAM ] {13}00000000", line[176:]):
        raise ValueError("expected a 176-character INSEE record and sex 1 or 2")
    surname, sep, given = line[:80].strip().partition("*")
    if not sep or not key(surname):
        raise ValueError("missing surname or separator")
    birth, death = line[81:89], line[154:162]
    invalid = []
    for field, stamp in (("birth", birth), ("death", death)):
        if not re.fullmatch("[0-9]{8}", stamp):
            raise ValueError("invalid date")
        try:
            date(int(stamp[:4]) or 2000, int(stamp[4:6]) or 1, int(stamp[6:]) or 1)
        except ValueError:
            if stamp[4:] != "0229":
                raise ValueError("invalid date") from None
            invalid.append(field)
    if invalid:
        raise InvalidLeapDay(*invalid)
    return (key(surname), surname.strip(), given.rstrip("/ "), line[80], birth, line[89:94].strip(),
            line[94:124].strip(), line[124:154].strip(), death, line[162:167].strip(), line[167:176].strip())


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
            except InvalidLeapDay as exc:
                db.executemany("INSERT INTO skipped VALUES (?,?,?)",
                               [(fingerprint, count, field) for field in exc.args])
                continue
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


UNCERTAIN = {"before", "after", "range", "approx"}


def upper_bound(stamp):
    """Sort unknown components last for interval comparisons only."""
    if stamp[:4] == "0000":
        return "99991231"
    if stamp[4:6] == "00":
        return stamp[:4] + "1231"
    if stamp[6:] == "00":
        return stamp[:6] + "31"
    return stamp


def event_interval(event):
    precision = event["precision"]
    stamp = (event["date_iso"] or f"{event['year']:04}").replace("-", "")
    if len(stamp) not in (4, 6, 8) or not stamp.isdigit():
        stamp = f"{event['year']:04}"
    start = stamp.ljust(8, "0")
    end = upper_bound(start)
    if precision == "range":
        end = f"{event['year_end']:04}1231" if event["year_end"] else "99991231"
    if precision in ("before", "approx"):
        start = "00000000"
    if precision in ("after", "approx"):
        end = "99991231"
    return start, end


def life_bounds(tree):
    """Return latest possible birth and earliest possible death from accepted participation."""
    ont = load_ontology()
    bounds = defaultdict(lambda: ("99991231", "00000000"))
    for event in tree.execute("""
        SELECT ep.person_id, ep.role, e.kind, e.year, e.year_end, e.date_iso, e.precision
        FROM event_participants ep JOIN events e ON e.id=ep.event_id
        WHERE e.status='accepted' AND e.year IS NOT NULL AND e.precision <> 'approx'
    """):
        role, kind = event["role"], event["kind"]
        parent = role in ("father", "mother") and kind in ("birth", "baptism", "marriage")
        if role == "principal":
            if ont.event_kinds.get(kind, {}).get("sets_life_bound") not in ("alive", "alive_or_birth"):
                continue
        elif not (parent or ont.participant_roles.get(role, {}).get("must_be_alive")
                  or (kind in ("marriage", "divorce") and role == "spouse")):
            continue
        pid = event["person_id"]
        latest, earliest = bounds[pid]
        start, end = event_interval(event)
        # A parent can be named after death, but never before birth.
        bounds[pid] = min(latest, end), earliest if parent else max(earliest, start)
    return bounds


def assess(person, row):
    birth = (person["date_iso"] or "").replace("-", "")
    code = person["admin_code"]
    checks = {}
    if person["precision"] not in UNCERTAIN and len(birth) == 8 and birth.isdigit():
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
    bounds = life_bounds(tree)
    people = tree.execute("""
        SELECT p.id, p.surname, p.maiden_surname, p.given_name, p.sex,
               e.id AS event_id, e.year, e.year_end, e.precision, e.date_iso, pl.admin_code, pl.name AS place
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
        latest, earliest = bounds[person_id]
        if latest < "18400000":
            continue
        given = tokens(person["given_name"])
        years = {b["year"] for b in births if b["year"] and b["precision"] not in UNCERTAIN}
        # Search the union of alternative birth accounts, including open-ended dates.
        windows = [event_interval(b) for b in births if b["year"] and b["precision"] in UNCERTAIN]
        if windows and given:
            windows.extend((f"{y:04}0000", f"{y:04}1231") for y in years)
            windows = [(max(start, "18400000"), end) for start, end in windows if end >= "18400000"]
            if not windows:
                continue
            years.clear()
        if not years and not given:
            continue
        candidates = []
        truncated = False
        surnames = {key(s) for s in (person["surname"], person["maiden_surname"]) if s}
        search_years = sorted(y for y in years if y >= 1840) if years else [None]
        for year in search_years:
            for surname in sorted(surnames):
                for row in search(db, surname, year):
                    if row["birth"] > latest or upper_bound(row["death"]) < earliest:
                        continue
                    if not year and windows and not any(
                            start <= upper_bound(row["birth"]) and row["birth"] <= end for start, end in windows):
                        continue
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
    skipped = []
    # Older caches have no skipped rows. Upgrade only the temporary copy on import.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='skipped'").fetchone():
        skipped = [dict(row) for row in db.execute("""
            SELECT name AS source, line, field, 'invalid leap day' AS reason
            FROM skipped JOIN files USING(digest) ORDER BY name, line, field""")]
    return dict(exists=True, skipped=skipped, count=db.execute("SELECT count(*) FROM deaths").fetchone()[0],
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
                db.execute("CREATE TABLE IF NOT EXISTS skipped (digest TEXT, line INTEGER, field TEXT)")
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


def _norm_insee_date(val: Any) -> str:
    """Normalize an INSEE date (YYYYMMDD or YYYY-MM-DD) to compact 8 digits."""
    s = re.sub(r"[^0-9]", "", str(val or "").strip())
    return s[:8] if len(s) >= 8 else s


def _norm_insee_act(val: Any) -> str:
    """Normalize an INSEE death act number (strip leading zeros when purely numeric)."""
    s = str(val or "").strip()
    if s.isdigit():
        return s.lstrip("0") or "0"
    return s


def _iso_from_insee_date(stamp: str) -> Tuple[Optional[str], Optional[int]]:
    s = _norm_insee_date(stamp)
    if len(s) != 8 or not s.isdigit():
        return None, None
    y, mo, dy = int(s[:4]), int(s[4:6]), int(s[6:8])
    if not (1700 <= y <= 2100):
        return None, None
    if mo == 0:
        return f"{y:04d}", y
    if not (1 <= mo <= 12):
        return f"{y:04d}", y
    if dy == 0:
        return f"{y:04d}-{mo:02d}", y
    try:
        date(y, mo, dy)
    except ValueError:
        return f"{y:04d}-{mo:02d}", y
    return f"{y:04d}-{mo:02d}-{dy:02d}", y


def load_opposition_set(csv_path: Path | str) -> Set[Tuple[str, str, str]]:
    """Load the mandatory INSEE Fichier d'opposition décès CSV.

    Returns a set of ``(death_date_yyyymmdd, death_commune_code, act_number)`` keys
    for every person who exercised their right to oppose publication of their death record.
    """
    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"INSEE opposition CSV not found: {path}")
    opposed: Set[Tuple[str, str, str]] = set()
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter=";")
        header = next(reader, None)
        if not header:
            return opposed
        for row in reader:
            if len(row) < 3:
                continue
            d_stamp = _norm_insee_date(row[0])
            code = str(row[1] or "").strip().upper()
            act = _norm_insee_act(row[2])
            if d_stamp and code and act:
                opposed.add((d_stamp, code, act))
    return opposed


def _iter_parquet_rows(parquet_path: Path, surnames_upper: Set[str]) -> Iterable[Dict[str, Any]]:
    """Read matching rows from an INSEE deaths Parquet file via optional duckdb or pyarrow."""
    try:
        import duckdb  # type: ignore[import-not-found]
    except ImportError:
        duckdb = None

    if duckdb is not None:
        con = duckdb.connect(":memory:")
        try:
            # Query using normalized uppercase surname set (DuckDB handles Parquet pushdown cleanly)
            # We match on broad ASCII-folded prefix/set via Python post-filter if accented variants exist
            cols = [r[0] for r in con.execute(
                "DESCRIBE SELECT * FROM read_parquet(?)", [str(parquet_path)]
            ).fetchall()]
            wanted_list = sorted(surnames_upper)
            placeholders = ",".join("?" for _ in wanted_list)
            # Match either exact UPPER(nom) or stripped punctuation/hyphens
            sql = (
                f"SELECT * FROM read_parquet(?) "
                f"WHERE regexp_replace(upper(strip_accents(trim(coalesce(nom, '')))), '[^A-Z0-9]', '', 'g') IN ({placeholders})"
            )
            rows = con.execute(sql, [str(parquet_path), *wanted_list]).fetchall()
            for r in rows:
                yield dict(zip(cols, r))
        finally:
            con.close()
        return

    try:
        import pyarrow.parquet as pq  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Reading INSEE Parquet files requires optional package 'duckdb' or 'pyarrow'. "
            "Install one of them in your Python environment (core engine stays stdlib-only)."
        ) from exc

    pf = pq.ParquetFile(str(parquet_path))
    for batch in pf.iter_batches(batch_size=65536):
        data = batch.to_pydict()
        noms = data.get("nom") or []
        for idx, nom in enumerate(noms):
            if key(str(nom or "")).upper() in surnames_upper:
                yield {col: vals[idx] for col, vals in data.items()}


def search_parquet(
    parquet_path: Path | str,
    surnames: Iterable[str],
    *,
    opposition_path: Optional[Path | str] = None,
    cog_provider: Any = None,
    cog_index_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Search an INSEE Fichier des décès Parquet file with mandatory opposition filtering.

    Returns ``{"rows": [...], "excluded_opposition": int}``.
    Refuses to run when ``opposition_path`` is missing so opt-out filtering is never silently bypassed.
    When ``cog_provider`` (e.g. :class:`FrCogProvider`) is supplied, birth and death
    commune codes are resolved to canonical municipality names and coordinates.
    """
    pq_path = Path(parquet_path)
    if not pq_path.is_file():
        raise FileNotFoundError(f"INSEE Parquet file not found: {pq_path}")
    if opposition_path is None:
        raise FileNotFoundError(
            "Mandatory INSEE opposition list CSV (fichier-opposition-deces-*.csv) is required "
            "before searching INSEE deaths Parquet."
        )

    wanted = {key(s).upper() for s in surnames if key(s)}
    if not wanted:
        return {"rows": [], "excluded_opposition": 0}

    opposed: Set[Tuple[str, str, str]] = load_opposition_set(opposition_path)

    rows_out: List[Dict[str, Any]] = []
    excluded_opposition = 0

    def _resolve_commune(code: str, fallback_name: str) -> Tuple[str, Optional[str]]:
        if cog_provider is not None and code:
            cands = cog_provider.lookup_by_code(code, index_path=cog_index_path)
            if cands:
                return cands[0].municipality_name, cands[0].municipality_code
        return fallback_name, code or None

    for raw in _iter_parquet_rows(pq_path, wanted):
        nom = str(raw.get("nom") or "").strip()
        if key(nom).upper() not in wanted:
            continue
        opp_flag = raw.get("opposition")
        if opp_flag in (True, 1, "1", "true", "True", "O", "oui"):
            excluded_opposition += 1
            continue
        d_stamp = _norm_insee_date(raw.get("date_deces"))
        d_code = str(raw.get("code_insee_deces") or "").strip().upper()
        act = _norm_insee_act(raw.get("numero_acte_deces"))
        if opposed and (d_stamp, d_code, act) in opposed:
            excluded_opposition += 1
            continue

        b_stamp = _norm_insee_date(raw.get("date_naissance"))
        b_iso, b_year = _iso_from_insee_date(b_stamp)
        d_iso, d_year = _iso_from_insee_date(d_stamp)
        b_code = str(raw.get("code_insee_naissance") or "").strip().upper()
        b_commune_raw = str(raw.get("commune_naissance") or "").strip()
        b_place, b_muni_code = _resolve_commune(b_code, b_commune_raw)
        d_place, d_muni_code = _resolve_commune(d_code, "")
        sex_raw = str(raw.get("sexe") or "").strip()
        sex = "M" if sex_raw in ("1", "M") else ("F" if sex_raw in ("2", "F") else "U")
        rows_out.append({
            "surname": nom,
            "given_name": str(raw.get("prenoms") or "").strip(),
            "sex": sex,
            "birth_date": b_iso,
            "birth_year": b_year,
            "birth_code": b_code,
            "birth_place": b_place,
            "birth_municipality_code": b_muni_code,
            "birth_country": str(raw.get("pays_naissance") or "").strip(),
            "death_date": d_iso,
            "death_year": d_year,
            "death_code": d_code,
            "death_place": d_place,
            "death_municipality_code": d_muni_code,
            "act_number": act,
            "source_file": str(raw.get("fichier_origine") or "").strip(),
        })

    return {"rows": rows_out, "excluded_opposition": excluded_opposition}
