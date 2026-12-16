"""Offline reading index for Antonín Kotík, Naše příjmení (Prague, 1897)."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from contextlib import closing
from pathlib import Path

SOURCE = "Antonín Kotík, Naše příjmení (Praha, 1897)"
DIGEST = "5c004b23fcff5095d2688c0111124f6edeeff6909205fac71dd56b918543a269"


def fold(name: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", name.strip().casefold()) if not unicodedata.combining(c)
    )


def printed_page(scan: int) -> int | None:
    # First copy repeats pp. 1–41 and skips pp. 48–89. Reserve scans 300+ for NKP.
    if 5 <= scan <= 45 or 94 <= scan <= 292:
        return scan - 4
    if 47 <= scan <= 93:
        return scan - 46
    if 300 <= scan <= 589:
        return scan - 299
    return None


def default_book() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local/share"
    return root / "genealogy-engine/kotik-1897/book.sqlite"


def read_book(directory: Path):
    """Page offsets are edition-specific. Never guess them for a different file."""
    data = (directory / "book.xml").read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Expected the 299-scan 1897 Kotík DjVu XML (see README)")
    pages = [
        [" ".join(" ".join(line.itertext()).split()) for line in obj.findall(".//LINE")]
        for obj in ET.fromstring(data).findall(".//OBJECT")
    ]
    extra = {}
    for number in range(1, 291):
        path = directory / f"{number}.txt"
        if path.exists():
            extra[number] = [" ".join(line.split()) for line in path.read_text(encoding="utf-8").splitlines()]
    missing = [n for n in range(48, 90) if not any(extra.get(n, []))]
    if missing:
        raise ValueError(f"Missing supplementary text for printed pages: {missing}")
    return pages, extra


# Chapter starts from the table of contents. A chapter is context, not a definition.
CHAPTERS = (
    (6, "Personal names"),
    (37, "Characteristics"),
    (62, "Actions and behaviour"),
    (124, "Occupations and offices"),
    (129, "Kinship, origin and residence"),
    (153, "Living things and objects"),
    (168, "Compound names"),
    (173, "Insults"),
    (176, "Adapted foreign names"),
    (180, "Afterword"),
    (183, "Additions and corrections"),
)


def chapter_for(page: int) -> str | None:
    return next((title for start, title in reversed(CHAPTERS) if page >= start), None)


def build(db: Path, pages: list[list[str]], extra: dict[int, list[str]]) -> dict:
    from .kotik_index import parse_index
    from .kotik_passage import ranked_passage

    scans = pages + [[]] + [extra.get(n, []) for n in range(1, 291)]
    by_page = {}
    for scan, lines in enumerate(scans):
        if lines:
            by_page.setdefault(printed_page(scan), []).append(scan)
    # Group by page to reuse tokenization across names on the same scan.
    references = {}
    parsed = set()
    for name, page, scan, raw in parse_index(scans):
        parsed.add((scan, raw))
        references.setdefault((name, page), (scan, raw))
    entries = sorted(references.items(), key=lambda row: row[0][1])
    if not entries:
        raise ValueError("No surname index entries found")
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if (
            con.execute("PRAGMA application_id").fetchone()[0] != 0x4B4F5449
            and con.execute("SELECT 1 FROM sqlite_master").fetchone()
        ):
            raise ValueError("Refusing to overwrite an unrelated database")
        con.execute("PRAGMA application_id = 0x4B4F5449")
        con.execute("DROP TABLE IF EXISTS pages")
        con.execute("DROP TABLE IF EXISTS entries")
        con.execute("CREATE TABLE pages(scan INTEGER PRIMARY KEY, page INTEGER, text TEXT)")
        con.executemany(
            "INSERT INTO pages VALUES (?,?,?)",
            ((i, printed_page(i), "\n".join(lines)) for i, lines in enumerate(scans) if lines),
        )
        con.execute("""CREATE TABLE entries(
            key TEXT, name TEXT, page INTEGER, index_scan INTEGER, raw_line TEXT,
            body_scan INTEGER, excerpt TEXT, gloss TEXT, status TEXT, chapter TEXT)""")
        for (name, page), (index_scan, raw) in entries:
            matches = [(scan, *ranked_passage(name, scans[scan])) for scan in by_page.get(page, [])]
            scan, excerpt, gloss, _ = max(
                matches, default=(None, "", "", False), key=lambda x: (x[3], bool(x[2]), bool(x[1]))
            )
            status = "gloss_candidate" if gloss else "passage" if excerpt else "index_only"
            chapter = chapter_for(page)
            con.execute(
                "INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    fold(name),
                    name,
                    page,
                    index_scan,
                    raw,
                    scan if excerpt else None,
                    excerpt,
                    gloss,
                    status,
                    chapter,
                ),
            )
        con.execute("CREATE INDEX surname_key ON entries(key)")
        # Keep incidental words out of the surname index. They are searchable
        # separately when the OCR has lost the index entry.
        con.execute("DROP TABLE IF EXISTS words")
        con.execute("CREATE TABLE words(key TEXT, name TEXT, scan INTEGER)")
        for page, copies in by_page.items():
            if page is None or not 3 <= page <= 184:
                continue
            for scan in copies:
                words = re.findall(r"[^\W\d_]{2,}", " ".join(scans[scan]))
                con.executemany(
                    "INSERT INTO words VALUES (?,?,?)",
                    ((fold(w), w, scan) for w in sorted(set(words)) if w[0].isupper()),
                )
        con.execute("CREATE INDEX word_key ON words(key)")
        counts = dict(con.execute("SELECT status,count(*) FROM entries GROUP BY status"))
        counts["unparsed_index_lines"] = sum(
            1
            for page in range(185, 274)
            for scan in by_page.get(page, [])
            for line in scans[scan]
            if line and (scan, line) not in parsed
        )
        return counts


def lookup(db: Path, name: str) -> list[dict]:
    if not db.is_file():
        raise ValueError(f"No local dictionary at {db}. Run surname index-kotik first.")
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        found = [
            dict(row, source=SOURCE)
            for row in con.execute(
                "SELECT * FROM entries WHERE key=? ORDER BY page,name,index_scan", (fold(name),)
            )
        ]
        if any(row["excerpt"] for row in found):
            return found
        from .kotik_passage import passage

        seen = set()
        for row in con.execute(
            """SELECT name, page, scan, text FROM words JOIN pages USING(scan)
                                  WHERE key=? ORDER BY page,scan,name""",
            (fold(name),),
        ):
            if (row["page"], row["name"]) in seen:
                continue
            seen.add((row["page"], row["name"]))
            excerpt, gloss = passage(row["name"], row["text"].splitlines())
            found.append(
                {
                    "name": row["name"],
                    "key": fold(name),
                    "page": row["page"],
                    "body_scan": row["scan"],
                    "excerpt": excerpt,
                    "gloss": gloss,
                    "status": "text_only",
                    "source": SOURCE,
                    "chapter": chapter_for(row["page"]),
                    "raw_line": None,
                    "index_scan": None,
                }
            )
        return found


def card_matches(db: Path, names: list[str]) -> list[dict]:
    """Collect short, local quotations. Never copy a page or a scan id to a workspace."""
    from .kotik_passage import ranked_passage

    matches = []
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        for key in dict.fromkeys(map(fold, names)):
            for row in lookup(db, key):
                name, page = row["name"], row["page"]
                quotes = {}
                if row["excerpt"]:
                    copies = con.execute("SELECT text FROM pages WHERE page=? ORDER BY scan=? DESC, scan",
                                         (page, row["body_scan"]))
                    for (text,) in copies:
                        quote, _, _ = ranked_passage(name, text.splitlines(), short=True)
                        if quote:
                            quotes.setdefault(fold(quote), quote)
                    if not quotes:
                        quotes[key] = row["excerpt"][:180]
                matches.append({"name": name, "page": page, "status": row["status"],
                                "excerpts": list(quotes.values()), "gloss": row["gloss"]})
    return matches
