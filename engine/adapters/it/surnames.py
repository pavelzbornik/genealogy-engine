"""Read saved Italian surname pages without sending a name to a website."""

from __future__ import annotations

import os
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote_plus


def _name(text):
    return " ".join(unicodedata.normalize("NFC", text).replace("’", "'").split()).upper()


class _Page(HTMLParser):
    """Keep headword line breaks and the boundaries of individual tables."""

    def __init__(self, path):
        super().__init__()
        self.canonical = ""
        self.heading = ""
        self.tables = []
        self._field = ""
        self._row = []
        self._text = ""
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "link" and dict(attrs).get("rel") == "canonical":
            self.canonical = dict(attrs).get("href") or ""
        elif tag == "table":
            self.tables.append([])
            self._row = []
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th", "h1"):
            self._field = tag
            self._text = ""
        elif tag == "br":
            self._text += "\n"

    def handle_data(self, data):
        if self._field:
            self._text += data

    def handle_endtag(self, tag):
        if tag == self._field:
            if tag == "h1":
                self.heading = self._text.strip()
            else:
                self._row.append(self._text.strip())
            self._field = ""
        elif tag in ("tr", "thead") and self.tables and self._row:
            self.tables[-1].append(self._row)
            self._row = []


def _excerpt(description, name):
    text = " ".join(description.split())
    if len(text) <= 400:
        return text
    # Grouped entries sometimes discuss many other names first.
    hit = re.search(r"\b" + re.escape(name) + r"\b", text, re.IGNORECASE)
    start = min(max(0, hit.start() - 70), len(text) - 398) if hit else 0
    return ("…" if start else "") + text[start:start + 398] + ("…" if start + 398 < len(text) else "")


def _ganino(path, name, url):
    if not path.exists():
        return {"url": url, "status": "not_loaded"}
    page = _Page(path)
    entries = [row for table in page.tables for row in table if len(row) == 2 and all(row)]
    if page.canonical != url or not entries:
        raise ValueError(f"{path.name}: expected a Ganino dictionary page for this initial")
    matches = []
    for names, description in entries:
        for word in names.splitlines():
            if _name(word) == name:
                matches.append({"headword": word.strip(), "excerpt": _excerpt(description, name)})
    return {"url": url, "status": "matched" if matches else "no_exact_match", "matches": matches}


def _history(path, name):
    if not path.exists():
        return {"status": "not_loaded"}
    page = _Page(path)
    if not re.fullmatch(r"https://www\.antenati-italiani\.org/it/cognomi/\d+-[^/?#\s]+", page.canonical) or (
        _name(page.heading) != f"STORIA DEL COGNOME {name}"
    ):
        raise ValueError(f"{path.name}: expected the Italian Antenati Italiani page for {name}")
    table = next((t for t in page.tables if t and t[0] == ["Comune", "Eventi", "Periodo"]), None)
    if not table or len(table) == 1:
        raise ValueError(f"{path.name}: missing municipality event table")
    events = []
    for row in table[1:]:
        if len(row) != 3 or not row[0] or not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+", row[1]) or not row[2]:
            raise ValueError(f"{path.name}: unreadable municipality event row")
        events.append({"municipality": row[0], "events": int(row[1].replace(".", "")), "period": row[2]})
    return {"url": page.canonical, "status": "matched", "events": events}


def lookup(name, directory=None):
    name = _name(name)
    if not name or not name[0].isalpha() or not all(c.isalpha() or c in " '-" for c in name):
        raise ValueError("Provide a surname using letters, spaces, apostrophes or hyphens")
    base = os.environ.get("XDG_DATA_HOME") or os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local/share"
    folder = Path(directory) if directory is not None else root / "genealogy-engine/it-surnames"
    if directory is not None and (not directory or not folder.is_dir()):
        raise ValueError(f"--directory must name an existing folder: {directory}")
    initial = unicodedata.normalize("NFD", name)[0].lower()
    letter = f"cognomi_italiani_{initial}"
    return {
        "name": name,
        "ganino": _ganino(folder / f"{letter}.html", name, f"https://ganino.com/{letter}"),
        "antenati_italiani": _history(folder / f"antenati-italiani-{name.lower()}.html", name),
        "map": {"url": f"https://www.mappadeicognomi.it/{quote_plus(name)}.html",
                "source": "Mappa dei Cognomi, 1990s telephone directories", "status": "link_only"},
    }
