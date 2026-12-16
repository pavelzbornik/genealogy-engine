"""Local book lookup uses invented examples, never workspace data."""

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from engine.__main__ import main
from engine.adapters.cz import kotik


def test_book(tmp_path, capsys):
    db = tmp_path / "book.sqlite"
    pages = [[] for _ in range(299)]
    pages[155] = ["Modrik (z hor)."]
    pages[189] = ["Modřík 151.", "Modrik 48.", "Chybík 124.", "???"]
    pages[128] = ["Jiný text."]
    kotik.build(db, pages, {48: ["Modřík (u lesa)."]})

    def query(name):
        assert main(["surname", "lookup", name, "--book", str(db)]) == 0
        return json.loads(capsys.readouterr().out)

    result = query("MODRIK")
    assert result == query("modřík")
    assert {r["name"] for r in result} == {"Modřík", "Modrik"}
    assert {r["gloss"] for r in result} == {"z hor", "u lesa"}
    assert all(r["status"] == "gloss_candidate" for r in result)
    assert "http" not in str(result) and "1897" in str(result)
    assert query("Chybík")[0]["status"] == "index_only"
    assert query("Nonexistent") == []
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT text FROM pages WHERE scan=189").fetchone()[0].endswith("???")
    with pytest.raises(ValueError):
        kotik.build(db, [[] for _ in range(299)], {})
    assert query("Modrik") == result


def test_book_missing(tmp_path):
    path = tmp_path / "nonexistent"
    assert main(["surname", "lookup", "Modřík", "--book", str(path)]) == 2
    assert not path.exists()


def test_numbering():
    assert [kotik.printed_page(i) for i in (45, 46, 47, 93, 94, 188, 189, 347)] == [
        41,
        None,
        1,
        47,
        90,
        184,
        185,
        48,
    ]


def test_second_transcription_and_body_fallback(tmp_path):
    pages = [[] for _ in range(299)]
    pages[189] = ["Modrík 135."]
    pages[139] = ["Modrik, Liskář, Lískář, Podliskář."]
    db = tmp_path / "dict.sqlite"
    kotik.build(
        db,
        pages,
        {185: ["Modrík 135.", "Žluťoučký 136."], 136: ["Žluťoučký (od barvy)."], 137: ["Liskár (u lísky)."]},
    )
    assert len(kotik.lookup(db, "modrik")) == 1
    assert kotik.lookup(db, "zlutoucky")[0]["gloss"] == "od barvy"
    occurrences = kotik.lookup(db, "liskar")
    assert [r["page"] for r in occurrences] == [135, 135, 137]
    assert all(r["status"] == "text_only" and r["index_scan"] is None for r in occurrences)
    assert occurrences[0]["chapter"] == "Kinship, origin and residence"
    assert not kotik.lookup(db, "lisk")


def test_supplement_and_wrong_source(tmp_path, monkeypatch):
    book = tmp_path / "book.xml"
    book.write_bytes(b"<DjVuXML/>")
    with pytest.raises(ValueError, match="299-scan"):
        kotik.read_book(tmp_path)
    monkeypatch.setattr(kotik, "DIGEST", kotik.hashlib.sha256(book.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="48, 49"):
        kotik.read_book(tmp_path)


def test_dont_replace_other_db(tmp_path):
    db = tmp_path / "other.sqlite"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE pages (id INTEGER)")
    pages = [[] for _ in range(299)]
    pages[189] = ["Modrík 135."]
    with pytest.raises(ValueError, match="unrelated"):
        kotik.build(db, pages, {})
