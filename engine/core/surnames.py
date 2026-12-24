"""Surname facts per lineage, kept in data/surnames.json and shown on the lineage page.

An entry is keyed by lineage slug and holds independent parts including local book evidence, each written by its own command:
`names` (the spellings to look up), `origin` (a cited paragraph) and `stats` (figures from an
official name-frequency file, written only by `surname import`). `stats` carries a checksum, so the
audit can tell a hand edit from an import."""
import datetime
import hashlib
import json

from .db import default_db_path, is_post_sync_deferred, sync_db
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes

FILE = "data/surnames.json"
STATS_KEYS = ("provider", "edition", "unit", "period", "total", "by_name", "regions", "pooled", "decades")


def stats_checksum(stats):
    body = {k: v for k, v in stats.items() if k != "checksum"}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _lineages(root):
    return {str(lin.get("slug")): lin for lin in CanonicalStore(root).load_project().get("lineages") or []
            if lin.get("slug")}


def _lineage(root, line):
    lin = _lineages(root).get(line)
    if lin is None:
        raise ValueError(f"Unknown lineage: {line}")
    return lin


def load_surnames(root):
    data = read_json(CanonicalStore(root).surnames_path(), {})
    if not isinstance(data, dict):
        raise ValueError(f"{FILE} must hold an object keyed by lineage slug")
    return data


def _default_names(lin):
    forms = [str(f).strip().upper() for f in lin.get("forms") or [] if str(f).strip()]
    return forms or [str(lin.get("name") or lin.get("slug")).strip().upper()]


def lookup_names(root, line):
    """The names to look up: the entry's own, else the lineage forms, else the lineage name (upper case)."""
    entry = load_surnames(root).get(line) or {}
    return list(entry.get("names") or _default_names(_lineage(root, line)))


def _sync(root, db_path):
    if is_post_sync_deferred():
        return {}
    try:
        return {"sync": sync_db(root, db_path=db_path or default_db_path(root))}
    except Exception as exc:  # the write stands; a later sync picks it up
        return {"sync_error": str(exc)}


def _edit(root, lines, edit, *, dry_run, db_path, must_exist=False, known=True):
    """Apply edit(entry) -> changed field names to each line's entry under the lock, check, write, sync."""
    store = CanonicalStore(root)
    path = store.surnames_path()
    with workspace_lock(root):
        data = load_surnames(root)
        changed = []
        for line in lines:
            if known:
                _lineage(root, line)
            if must_exist and line not in data:
                raise ValueError(f"No surname entry for {line}")
            entry = dict(data.get(line) or {})
            changed += [f"{line}.{f}" if len(lines) > 1 else f for f in edit(line, entry)]
            if entry:
                data[line] = entry
            else:
                data.pop(line, None)
        data = dict(sorted(data.items()))
        check_changes(root, {path: data}, db_path=db_path, allow_soft=True)
        plan = {"lines": list(lines), "file": FILE, "changed": changed}
        if dry_run:
            return dict(plan, dry_run=True)
        write_json_atomic(path, data)
        return dict(plan, **_sync(root, db_path))


def set_names(root, line, names, *, clear=False, dry_run=False, db_path=None):
    cleaned = [] if clear else [str(n).strip().upper() for n in names if str(n).strip()]
    if not clear and not cleaned:
        raise ValueError("Give at least one name, or --clear")

    def edit(_, entry):
        previous = entry.get("names")
        if cleaned:
            entry["names"] = cleaned
        else:
            entry.pop("names", None)
        if previous != entry.get("names") and entry.pop("book", None):
            return ["names", "book"]
        return ["names"]
    return _edit(root, [line], edit, dry_run=dry_run, db_path=db_path)


def set_origin(root, line, text=None, sources=(), *, meaning=None, category=None, status=None, clear=False, dry_run=False, db_path=None):
    text = (text or "").strip()
    sources = [str(s).strip() for s in sources or () if str(s).strip()]
    if not clear:
        if status and status not in ("reviewed", "possible"):
            raise ValueError("Expected reviewed or possible")
        if not text:
            raise ValueError("Give the origin with --text, or --clear")
        if not sources:
            raise ValueError("An origin text needs at least one --source")

    def edit(_, entry):
        if clear:
            entry.pop("origin", None)
        else:
            previous = entry.get("origin", {})
            heading = (previous.get("meaning", "") if meaning is None else meaning).strip()
            if not heading and (status or category):
                raise ValueError("Give a meaning with --meaning")
            entry["origin"] = {"text": text, "sources": sources}
            if heading:
                kind = previous.get("category", "") if category is None else category
                prior = previous.get("status") if heading == previous.get("meaning") else None
                entry["origin"].update(meaning=heading, category=kind.strip(), status=status or prior or "possible")
        if (clear or status or not entry["origin"].get("meaning")) and entry.get("book", {}).pop("review_needed", None):
            return ["origin", "book"]
        return ["origin"]
    return _edit(root, [line], edit, dry_run=dry_run, db_path=db_path)


def write_stats(root, stats_by_line, *, dry_run=False, db_path=None, today=None):
    """Store imported figures. Only the importers call this."""
    stamp = today or datetime.date.today().isoformat()
    prepared = {}
    for line, stats in stats_by_line.items():
        missing = [k for k in STATS_KEYS if k not in stats]
        if missing:
            raise ValueError(f"Stats for {line} lack: " + ", ".join(missing))
        body = {k: stats[k] for k in STATS_KEYS}
        body["imported_at"] = stamp
        body["checksum"] = stats_checksum(body)
        prepared[line] = body

    def edit(line, entry):
        entry["stats"] = prepared[line]
        return ["stats"]
    return _edit(root, list(prepared), edit, dry_run=dry_run, db_path=db_path)


def clear_stats(root, line, *, dry_run=False, db_path=None):
    def edit(_, entry):
        if "stats" not in entry:
            raise ValueError(f"No figures for {line}")
        del entry["stats"]
        return ["stats"]
    return _edit(root, [line], edit, dry_run=dry_run, db_path=db_path, must_exist=True, known=False)


def remove_entry(root, line, *, dry_run=False, db_path=None):
    def edit(_, entry):
        fields = sorted(entry)
        entry.clear()
        return fields
    return _edit(root, [line], edit, dry_run=dry_run, db_path=db_path, must_exist=True, known=False)


def show(root, line=None):
    data = load_surnames(root)
    if line is not None:
        if line not in data:
            raise ValueError(f"No surname entry for {line}")
        entry = dict(data[line])
        if line in _lineages(root):
            entry["names"] = lookup_names(root, line)
        return entry
    rows = []
    for slug, lin in _lineages(root).items():
        entry = data.get(slug) or {}
        stats = entry.get("stats") or {}
        rows.append({"line": slug, "names": list(entry.get("names") or _default_names(lin)),
                     "provider": stats.get("provider"), "total": stats.get("total"), "origin": "origin" in entry})
    return rows


def import_stats(root, compute, lines=None, *, dry_run=False, db_path=None):
    """Run a provider over the lineages (all, or the listed ones) and store the figures.

    compute({line: names}) -> {line: stats without imported_at/checksum}, in one call, so a provider
    reads its source files once."""
    known = _lineages(root)
    targets = list(lines) if lines else list(known)
    for line in targets:
        if line not in known:
            raise ValueError(f"Unknown lineage: {line}")
    stats = compute({line: lookup_names(root, line) for line in targets})
    res = write_stats(root, stats, dry_run=dry_run, db_path=db_path)
    res["summary"] = [f"{line}: " + ", ".join(f"{n} {c}" for n, c in s["by_name"].items()) + f"; total {s['total']}"
                      for line, s in stats.items()]
    return res


def import_book(root, lines, book=None, *, dry_run=False, db_path=None):
    """Refresh only selected lineages. Keep the last working snapshot on a failed read."""
    import sqlite3
    from pathlib import Path
    from ..adapters.cz import kotik

    path = Path(book) if book else kotik.default_book()
    results = {}
    failures = []

    def edit(line, entry):
        names = lookup_names(root, line)
        old = entry.get("book")
        try:
            matches = kotik.card_matches(path, names)
        except (OSError, sqlite3.Error, ValueError) as exc:
            failures.append(str(exc))
            if old:
                return []
            current = {"source": kotik.SOURCE, "unavailable": True, "matches": []}
        else:
            current = {"source": kotik.SOURCE, "matches": matches}
            if entry.get("origin", {}).get("status") == "reviewed" and (
                not old or old.get("review_needed") or old.get("matches") != matches
            ):
                current["review_needed"] = True
        results[line] = current
        entry["book"] = current
        return ["book"] if old != current else []

    plan = _edit(root, list(dict.fromkeys(lines)), edit, dry_run=dry_run, db_path=db_path)
    if failures:
        raise ValueError(f"Dictionary unavailable. Kept any saved evidence. {failures[0]}")
    return dict(plan, evidence=results)


def clear_book(root, line, *, dry_run=False, db_path=None):
    def edit(_, entry):
        if not entry.pop("book", None):
            raise ValueError(f"No book evidence for {line}")
        return ["book"]
    return _edit(root, [line], edit, dry_run=dry_run, db_path=db_path, must_exist=True, known=False)
