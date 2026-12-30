"""An unchanged book is taken over from the set online. It must never outlive a change of what may be shown."""
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from engine.core import book_geography, book_library as library  # noqa: E402
from test_export_book import _seed_book_workspace  # noqa: E402

JPEG = b"\xff\xd8\xff\xd9"


class Printer:
    """Writes the HTML's text as the "PDF" and remembers which books it printed."""

    def __init__(self):
        self.printed = []

    def write(self, html_path, pdf_path):
        Path(pdf_path).write_bytes(b"%PDF-" + Path(html_path).read_bytes())
        self.printed.append(int(Path(pdf_path).stem))


@pytest.fixture
def site(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE records SET private=0")
        con.execute("UPDATE _meta SET value=json_set(value, '$.living_policy.show_on_web', json('true')) "
                    "WHERE key='project_json'")
    printer = Printer()
    monkeypatch.setattr(library, "_layout", lambda: printer)
    monkeypatch.setattr(library, "_render_posters", lambda work: [])
    monkeypatch.setattr(library, "_previews", lambda dest: (3, []))
    monkeypatch.setattr(library, "_renderer", lambda: "renderer 1")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    which = shutil.which
    monkeypatch.setattr("engine.core.export_book.shutil.which", lambda name: which(name) if name == "node" else None)
    return root, db, printer


def build(site, *statements, **options):
    """Change the data, publish, and return the books that were printed again."""
    root, db, printer = site
    with sqlite3.connect(db) as con:
        con.execute("INSERT OR REPLACE INTO _file_manifest(path, kind, mtime_ns, size, sha1) "
                    "VALUES ('data/x.json', 'records', 0, 0, hex(randomblob(4)))")
        for sql in statements:
            con.execute(sql)
    printer.printed.clear()
    assert library.publish(root, db, jobs=1, **options)
    return sorted(printer.printed)


def online(site):
    books = site[1].parent / "books"
    catalog = json.loads((books / "catalog.json").read_text(encoding="utf-8"))
    return catalog, books / catalog["id"]


ALL = list(range(6))  # the family and two lineages, two editions each


def test_unchanged_books_are_taken_over_whole(site):
    assert build(site) == ALL
    catalog, folder = online(site)
    before = {path.name: path.read_bytes() for path in folder.glob("*.pdf")}
    assert build(site) == []
    now, folder = online(site)
    assert now["id"] != catalog["id"]
    assert now["volumes"] == catalog["volumes"]
    assert {path.name: path.read_bytes() for path in folder.glob("*.pdf")} == before
    assert build(site) == []  # a set made of reused books can be reused too


def test_a_new_ancestor_elsewhere_does_not_print_every_book_again(site):
    build(site)
    assert build(site, "INSERT INTO persons(id, full_name, source_file) VALUES ('I900', 'Adam Mill', 'p')",
                 "INSERT INTO person_computed(person_id, is_living) VALUES ('I900', 0)") == []


def test_only_the_books_with_a_changed_text_are_printed(site):
    build(site)
    again = build(site, "UPDATE persons SET full_name='Tomas Novacek' WHERE id='I6'")
    assert again and again != ALL


@pytest.mark.parametrize("sql", [
    pytest.param("DELETE FROM persons WHERE id='I32'", id="removed"),
    pytest.param("DELETE FROM persons WHERE id='I32'; INSERT INTO person_legacy_ids VALUES ('I32', 'I16', 'p')", id="merged"),
    pytest.param("UPDATE persons SET privacy='private' WHERE id='I32'", id="private"),
    pytest.param("UPDATE person_computed SET is_living=1 WHERE person_id='I32'", id="living by calculation"),
    pytest.param("DELETE FROM person_computed WHERE person_id='I32'", id="unknown whether living"),
    pytest.param("UPDATE person_computed SET is_living=0 WHERE person_id='I102'", id="no longer living"),
    pytest.param("UPDATE persons SET extra_json='{\"restricted_events\": [\"birth\"]}' WHERE id='I32'", id="event private"),
    pytest.param("UPDATE records SET private=1 WHERE id='rec_1780_marr'", id="record private"),
    pytest.param("DELETE FROM records WHERE id='rec_1780_marr'", id="record removed"),
    pytest.param("UPDATE research_items SET public_flag=0", id="research withdrawn"),
    pytest.param("INSERT INTO persons(id, privacy, source_file) VALUES ('I900', 'private', 'p'); "
                 "INSERT INTO person_records(person_id, record_id, via) VALUES ('I900', 'rec_1780_marr', 'x')",
                 id="record names someone private"),
    pytest.param("UPDATE _meta SET value=json_set(value, '$.living_policy.presumed_dead_after_years', 120) "
                 "WHERE key='project_json'", id="policy"),
    pytest.param("UPDATE _meta SET value=json_set(value, '$.living_policy.sensitive_organizations', "
                 "json('{\"political\": \"hide\"}')) WHERE key='project_json'", id="sensitive organisations"),
])
def test_a_change_of_what_may_be_shown_prints_every_book_again(site, sql):
    build(site)
    assert build(site, *sql.split("; ")) == ALL
    assert build(site) == []


def test_a_new_link_to_an_already_restricted_event_stops_reuse(site):
    build(site, """UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='I8'""")
    assert build(site, "INSERT INTO person_records(person_id, record_id, via) VALUES ('I8','rec_1750_bapt','x')") == ALL
    assert build(site) == []


def test_a_story_link_can_become_restricted_after_the_book_is_printed(site):
    from test_book_permissions import check_download

    root, db, _ = site
    page = "https://example.invalid/ledger?v=1&p=2"
    build(site, """UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='I8'""",
          f"UPDATE stories SET body=replace(body, '## Dnes', '[Ledger]({page})' || char(10) || '## Dnes')")
    assert build(site) == []  # the guard must survive reuse too
    catalog, folder = online(site)
    link = b'https://example.invalid/ledger?v=1&amp;p=2'
    assert any(link in pdf.read_bytes() for pdf in folder.glob("*.pdf"))
    assert "example.invalid" not in json.dumps(catalog)
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO records(id,kind,url,private,source_file) VALUES ('late','baptism',?,1,'x')", (page,))
        con.execute("INSERT INTO person_records(person_id, record_id, via) VALUES ('I8','late','x')")
    printed = build(site)
    fresh, folder = online(site)
    assert all(link not in pdf.read_bytes() for pdf in folder.glob("*.pdf"))
    check_download(root, catalog["guard"], False)
    check_download(root, fresh["guard"], True)
    assert printed == ALL


def test_a_legacy_catalog_never_supplies_a_cached_book(site):
    build(site)
    catalog, folder = online(site)
    catalog["guard"]["version"] = 1
    (folder.parent / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    assert build(site) == ALL


def test_an_undone_merge_prints_every_book_again(site):
    build(site, "INSERT INTO person_legacy_ids VALUES ('I900', 'I32', 'p')")
    assert build(site, "DELETE FROM person_legacy_ids WHERE legacy_id='I900'",
                 "INSERT INTO persons(id, full_name, source_file) VALUES ('I900', 'Adam Mill', 'p')",
                 "INSERT INTO person_computed(person_id, is_living) VALUES ('I900', 0)") == ALL


def test_a_removed_living_person_prints_every_book_again(site):
    build(site)
    assert build(site, "DELETE FROM relationships WHERE 'I102' IN (from_person_id, to_person_id)",
                 "DELETE FROM persons WHERE id='I102'") == ALL


def test_the_order_of_the_policy_does_not_matter(site):
    build(site)
    with sqlite3.connect(site[1]) as con:
        project = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
        project["living_policy"] = dict(reversed(project["living_policy"].items()))
        con.execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(project),))
    assert build(site) == []


def test_a_restriction_that_is_lifted_prints_every_book_again(site):
    build(site, "UPDATE persons SET privacy='private' WHERE id='I32'")
    assert build(site, "UPDATE persons SET privacy='default' WHERE id='I32'") == ALL


@pytest.mark.parametrize("part", ["_engine_code", "_renderer"])
def test_another_engine_or_renderer_prints_every_book_again(site, monkeypatch, part):
    build(site)
    monkeypatch.setattr(library, part, lambda: "another")
    assert build(site) == ALL


def test_the_engine_code_is_read_from_its_files(tmp_path, monkeypatch):
    core = tmp_path / "engine" / "core"
    shutil.copytree(Path(library.__file__).parent, core, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(library, "__file__", str(core / "book_library.py"))
    before = library._engine_code()
    assert before == library._engine_code()
    with open(core / "book_trees.py", "a", encoding="utf-8") as f:
        f.write("\n# changed\n")
    assert library._engine_code() != before


def test_a_database_code_change_prints_every_book_again(site, tmp_path, monkeypatch):
    engine = tmp_path / "engine"
    core = engine / "core"
    core.mkdir(parents=True)
    monkeypatch.setattr(library, "__file__", str(core / "book_library.py"))
    database = engine / "database"
    database.mkdir()
    projection = database / "projection.py"
    projection.write_text("version = 1\n", encoding="utf-8")
    assert build(site) == ALL
    cache = database / "__pycache__"
    cache.mkdir()
    (cache / "projection.pyc").write_bytes(b"cache")
    assert build(site) == []
    projection.write_text("version = 2\n", encoding="utf-8")
    assert build(site) == ALL


def test_a_withdrawn_or_replaced_scan_prints_its_books_again(site):
    root, _, _ = site
    build(site)
    scan = root / "crops" / "rec_1750_bapt.jpg"
    scan.write_bytes(b"\xff\xd8another\xff\xd9")
    assert build(site)
    catalog, folder = online(site)
    scan.unlink()
    assert build(site)
    _, folder = online(site)
    assert not any(b"rec_1750_bapt.jpg" in path.read_bytes() for path in folder.glob("*.pdf"))


def test_a_book_key_follows_the_pictures_not_their_paths(tmp_path):
    for folder, content in (("one", b"a"), ("two & 3", b"a"), ("four", b"b")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "x.jpg").write_bytes(content)
    one, two, four = (library._book_key(f'<img src="file://{tmp_path}/{folder}/x.jpg"/>', "m")
                      for folder in ("one", "two &amp; 3", "four"))
    assert one == two != four
    assert library._book_key(f'<img src="file://{tmp_path}/gone.jpg"/>', "m") is None
    assert library._book_key(f"<i style='background:url(file://{tmp_path}/one/x.jpg)'></i>", "m") is None


def test_force_reuses_nothing(site):
    build(site)
    assert build(site, force=True) == ALL


@pytest.mark.parametrize("damage", [
    lambda folder: (folder / "reuse.json").unlink(),
    lambda folder: (folder / "reuse.json").write_text("{"),
    lambda folder: (folder / "reuse.json").write_text("[]"),
    lambda folder: (folder / "reuse.json").write_text('{"engine": 7}'),
    lambda folder: [path.write_bytes(b"%PDF-broken") for path in folder.glob("*.pdf")],
    lambda folder: [path.unlink() for path in folder.glob("*.pdf")],
])
def test_a_damaged_set_is_printed_again(site, damage):
    build(site)
    damage(online(site)[1])
    assert build(site) == ALL


def test_a_failed_print_keeps_the_old_set_and_its_books(site, monkeypatch):
    root, db, printer = site
    build(site)
    before = online(site)[0]
    monkeypatch.setattr(printer, "write", lambda *paths: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        build(site, "UPDATE persons SET privacy='private' WHERE id='I32'")
    assert online(site)[0] == before
    assert len(list(online(site)[1].glob("*.pdf"))) == 6


def test_maps_are_downloaded_once(site, monkeypatch):
    root, db, _ = site
    with sqlite3.connect(db) as con:
        con.execute("UPDATE places SET lat=49.1, lon=14.2 WHERE id='PL1'")
        con.execute("UPDATE places SET lat=49.6, lon=15.2 WHERE id='PL2'")
        con.execute("UPDATE places SET lat=50.6, lon=16.2 WHERE id='PL3'")
    urls = []
    monkeypatch.setattr(book_geography, "_download_map", lambda url: urls.append(url) or JPEG)
    build(site)
    assert urls and len(urls) == len(set(urls))
    first = len(urls)
    build(site)
    assert len(urls) == first
    maps = db.parent / "books" / "maps"
    monkeypatch.setattr(book_geography, "_download_map", lambda url: urls.append(url) or b"\xff\xd8new\xff\xd9")
    build(site, force=True)
    assert len(urls) == 2 * first
    assert {path.read_bytes() for path in maps.iterdir()} == {b"\xff\xd8new\xff\xd9"}  # the refreshed ones are kept
    assert build(site) == []
    before = {path.name for path in maps.iterdir()}
    build(site, "UPDATE places SET lat=48.1, lon=13.2 WHERE id='PL1'")
    assert before - {path.name for path in maps.iterdir()}, "maps that no book uses any more must go"


def test_what_a_set_remembers_names_nobody(site):
    """The guard leaves restricted people out on purpose, so this file must not give them away either."""
    build(site, "UPDATE persons SET privacy='private' WHERE id='I32'")
    path = online(site)[1] / "reuse.json"
    text = path.read_text(encoding="utf-8")
    assert "I32" not in text and "private" not in text and "rec_1750" not in text and "presumed_dead" not in text
    assert path.stat().st_mode & 0o77 == 0
    first = json.loads(text)["permissions"]
    build(site)
    again = json.loads((online(site)[1] / "reuse.json").read_text(encoding="utf-8"))["permissions"]
    assert not set(first["people"]) & set(again["people"])  # another salt each time


def test_books_without_records_can_be_reused(site):
    build(site, "DELETE FROM person_records", "DELETE FROM records")
    assert build(site) == []


def test_names_are_found_in_texts_as_before():
    """The quick check must find what a plain search for each name finds."""
    from engine.core.book_model import _private_text
    names = {"Jan Novák", "Eva", "Li", "", "STRASSE", "Ø"}
    texts = ["Přišel JAN NOVÁKOVI naproti.", "Jan a Novák", "Slevami", "Oliva", "in der Straße", "in der Strase", "", "Li",
             "Ev", "s Ø", "[x](/osoba/jan-novak)", "/relative/eva"]
    for text in texts:
        plain = any(name and name.casefold() in text.casefold() for name in names)
        assert _private_text(text, names, set()) == plain, text
    assert _private_text("[x](/osoba/jan-novak)", set(), {"jan-novak"})
    assert not _private_text("Eva", set(), set())


def test_a_mark_after_reuse_takes_the_set_offline_and_forces_a_reprint(site):
    assert build(site) == ALL
    assert build(site) == []
    catalog, _ = online(site)
    root, db, _ = site
    with sqlite3.connect(db) as con:
        assert not library.guard_problem(con, root, catalog["guard"])
        con.execute("UPDATE persons SET privacy='restricted' WHERE id='I32'")
        assert library.guard_problem(con, root, catalog["guard"])
    assert build(site) == ALL
