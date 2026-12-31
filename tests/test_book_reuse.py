"""An unchanged book is taken over from the set online. It must never outlive a change of what may be shown."""
import copy
from hashlib import sha256
import json
import os
import shutil
import sqlite3
import stat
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


class Painter:
    """Writes deterministic bytes for each poster and remembers which posters it drew."""

    def __init__(self):
        self.drawn = []

    def __call__(self, con, out_path, lineage, layout, audience, theme, locale, report,
                 inputs=None, name_living=False, list_path=None):
        self.drawn.append((lineage, layout, audience, name_living))
        for path in (out_path, list_path):
            Path(path).write_bytes(f"%PDF- {Path(path).name} {len(inputs.people)}".encode("utf-8"))
            Path(path).with_suffix(".html").write_text("working file", encoding="utf-8")
        return report


@pytest.fixture
def site_with_posters(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE records SET private=0")
        con.execute("UPDATE _meta SET value=json_set(value, '$.living_policy.show_on_web', json('true')) "
                    "WHERE key='project_json'")
    printer = Printer()
    painter = Painter()
    monkeypatch.setattr(library, "_layout", lambda: printer)
    monkeypatch.setattr(library, "render_branch_tree", painter)
    monkeypatch.setattr(library, "_poster_preview", lambda pdf, image: image.write_bytes(JPEG))
    monkeypatch.setattr(library, "_previews", lambda dest: (3, []))
    monkeypatch.setattr(library, "_renderer", lambda: "renderer 1")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    which = shutil.which
    monkeypatch.setattr("engine.core.export_book.shutil.which", lambda name: which(name) if name == "node" else None)
    return root, db, printer, painter


def build_with_posters(site_with_posters, *statements, **options):
    """Change the data, publish with books and posters, and return what was reprinted or redrawn."""
    root, db, printer, painter = site_with_posters
    with sqlite3.connect(db) as con:
        con.execute("INSERT OR REPLACE INTO _file_manifest(path, kind, mtime_ns, size, sha1) "
                    "VALUES ('data/x.json', 'records', 0, 0, hex(randomblob(4)))")
        for sql in statements:
            con.execute(sql)
    printer.printed.clear()
    painter.drawn.clear()
    assert library.publish(root, db, jobs=1, **options)
    return sorted(printer.printed), list(painter.drawn)


def _call_reusable(site_with_posters, catalog=None, maker="default"):
    root, db, _, _ = site_with_posters
    books_dir = db.parent / "books"
    if catalog is None:
        catalog = json.loads((books_dir / "catalog.json").read_text(encoding="utf-8"))
    if maker == "default":
        maker = library._maker()
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        return library._reusable(books_dir, catalog, maker, con, root)


ALL_POSTERS = 16  # two lineages, two editions, four sizes


def test_unchanged_books_and_posters_are_reused_with_guards_permissions_and_hashes(site_with_posters):
    printed, drawn = build_with_posters(site_with_posters)
    assert printed == ALL and len(drawn) == ALL_POSTERS
    catalog, folder = online(site_with_posters)
    reuse_path = folder / "reuse.json"
    if os.name == "posix":
        assert stat.S_IMODE(reuse_path.stat().st_mode) == 0o600
    kept = json.loads(reuse_path.read_text(encoding="utf-8"))
    assert len(kept["books"]) == len(catalog["volumes"]) == len(ALL)
    assert len(kept["posters"]) == len(catalog["posters"]) == ALL_POSTERS
    for entry, volume in zip(kept["books"], catalog["volumes"]):
        assert entry["sha256"] == sha256((folder / volume["file"]).read_bytes()).hexdigest()
    for entry, poster in zip(kept["posters"], catalog["posters"]):
        for name in library.POSTER_FILES:
            assert entry["sha256"][name] == sha256((folder / poster[name]).read_bytes()).hexdigest()
    before_books = {path.name: path.read_bytes() for path in folder.glob("[0-9]*.pdf")}
    before_posters = {path.name: path.read_bytes() for path in folder.glob("p*")}

    reprinted, redrawn = build_with_posters(site_with_posters)
    assert reprinted == [] and redrawn == []
    now, now_folder = online(site_with_posters)
    assert now["id"] != catalog["id"]
    assert now["volumes"] == catalog["volumes"]
    assert now["posters"] == catalog["posters"]
    assert {path.name: path.read_bytes() for path in now_folder.glob("[0-9]*.pdf")} == before_books
    assert {path.name: path.read_bytes() for path in now_folder.glob("p*")} == before_posters
    if os.name == "posix":
        assert stat.S_IMODE((now_folder / "reuse.json").stat().st_mode) == 0o600
    root, db, _, _ = site_with_posters
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        assert library.guard_problem(con, root, now["guard"]) is None

    # A set built from reused books and posters can be reused again.
    assert build_with_posters(site_with_posters) == ([], [])

    # Checksum verification still forces a single tampered book or poster to be remade.
    tampered_catalog, tampered_folder = online(site_with_posters)
    tampered_kept = json.loads((tampered_folder / "reuse.json").read_text(encoding="utf-8"))
    key_counts = {}
    for entry in tampered_kept["books"]:
        key_counts[entry["key"]] = key_counts.get(entry["key"], 0) + 1
    unique_idx = next(i for i, entry in enumerate(tampered_kept["books"]) if key_counts[entry["key"]] == 1)
    (tampered_folder / tampered_catalog["volumes"][unique_idx]["file"]).write_bytes(b"%PDF-tampered")
    (tampered_folder / tampered_catalog["posters"][0]["image"]).write_bytes(b"tampered")
    reprinted, redrawn = build_with_posters(site_with_posters)
    assert reprinted == [unique_idx] and len(redrawn) == 1

    # A privacy change still invalidates the guard and forces both books and posters to rebuild.
    latest, _ = online(site_with_posters)
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        con.execute("UPDATE persons SET privacy='restricted' WHERE id='I32'")
        assert library.guard_problem(con, root, latest["guard"])
    reprinted, redrawn = build_with_posters(site_with_posters)
    assert reprinted == ALL and len(redrawn) == ALL_POSTERS


@pytest.mark.parametrize("mismatch", [
    "books_shorter",
    "books_longer",
    "posters_shorter",
    "posters_longer",
])
def test_reusable_rejects_both_maps_on_length_mismatch(site_with_posters, mismatch):
    printed, drawn = build_with_posters(site_with_posters)
    assert printed == ALL and len(drawn) == ALL_POSTERS
    _, folder = online(site_with_posters)
    reuse_path = folder / "reuse.json"
    kept = json.loads(reuse_path.read_text(encoding="utf-8"))
    expected_book_keys = {entry["key"] for entry in kept["books"] if entry["key"]}
    expected_poster_keys = {entry["key"] for entry in kept["posters"] if entry["key"]}
    assert expected_book_keys and len(expected_poster_keys) == ALL_POSTERS
    books, posters = _call_reusable(site_with_posters)
    assert set(books) == expected_book_keys and set(posters) == expected_poster_keys

    if mismatch == "books_shorter":
        kept["books"] = kept["books"][:-1]
    elif mismatch == "books_longer":
        kept["books"] = [*kept["books"], dict(kept["books"][-1])]
    elif mismatch == "posters_shorter":
        kept["posters"] = kept["posters"][:-1]
    elif mismatch == "posters_longer":
        kept["posters"] = [*kept["posters"], dict(kept["posters"][-1])]
    reuse_path.write_bytes(json.dumps(kept).encode("utf-8"))

    assert _call_reusable(site_with_posters) == ({}, {})
    reprinted, redrawn = build_with_posters(site_with_posters)
    assert reprinted == ALL and len(redrawn) == ALL_POSTERS


def test_reusable_rejects_both_maps_on_malformed_reuse_and_catalog_data(site_with_posters):
    printed, drawn = build_with_posters(site_with_posters)
    assert printed == ALL and len(drawn) == ALL_POSTERS
    catalog, folder = online(site_with_posters)
    reuse_path = folder / "reuse.json"
    original_bytes = reuse_path.read_bytes()
    original_kept = json.loads(original_bytes)
    expected_book_keys = {entry["key"] for entry in original_kept["books"] if entry["key"]}
    expected_poster_keys = {entry["key"] for entry in original_kept["posters"] if entry["key"]}
    assert expected_book_keys and len(expected_poster_keys) == ALL_POSTERS
    books, posters = _call_reusable(site_with_posters)
    assert set(books) == expected_book_keys and set(posters) == expected_poster_keys

    def check_case(name, *, raw_bytes=None, kept_mut=None, catalog_mut=None, maker="default"):
        mutated_catalog = copy.deepcopy(catalog)
        if catalog_mut is not None:
            catalog_mut(mutated_catalog)
        if raw_bytes is not None:
            reuse_path.write_bytes(raw_bytes)
        elif kept_mut is not None:
            mutated_kept = copy.deepcopy(original_kept)
            kept_mut(mutated_kept)
            reuse_path.write_bytes(json.dumps(mutated_kept).encode("utf-8"))
        else:
            reuse_path.write_bytes(original_bytes)
        assert _call_reusable(site_with_posters, catalog=mutated_catalog, maker=maker) == ({}, {}), name

    try:
        check_case("invalid json", raw_bytes=b"{")
        check_case("json list", raw_bytes=b"[]")
        check_case("json null", raw_bytes=b"null")
        check_case("missing maker", kept_mut=lambda k: k.pop("maker"))
        check_case("wrong maker", kept_mut=lambda k: k.__setitem__("maker", "other"))
        check_case("none maker", maker=None)
        check_case("missing permissions", kept_mut=lambda k: k.pop("permissions"))
        check_case("bad permissions", kept_mut=lambda k: k.__setitem__("permissions", {}))
        check_case("missing kept books", kept_mut=lambda k: k.pop("books"))
        check_case("missing kept posters", kept_mut=lambda k: k.pop("posters"))
        check_case("missing catalog volumes", catalog_mut=lambda c: c.pop("volumes"))
        check_case("missing catalog posters", catalog_mut=lambda c: c.pop("posters"))
        check_case("bad generation id", catalog_mut=lambda c: c.__setitem__("id", "../bad"))
        check_case("legacy guard", catalog_mut=lambda c: c["guard"].__setitem__("version", 1))
        check_case("kept books dict with empty volumes",
                   kept_mut=lambda k: k.__setitem__("books", {}),
                   catalog_mut=lambda c: c.__setitem__("volumes", []))
        check_case("kept posters dict with empty posters",
                   kept_mut=lambda k: k.__setitem__("posters", {}),
                   catalog_mut=lambda c: c.__setitem__("posters", []))
        check_case("catalog volumes dict with empty kept books",
                   kept_mut=lambda k: k.__setitem__("books", []),
                   catalog_mut=lambda c: c.__setitem__("volumes", {}))
        check_case("catalog posters dict with empty kept posters",
                   kept_mut=lambda k: k.__setitem__("posters", []),
                   catalog_mut=lambda c: c.__setitem__("posters", {}))
        check_case("kept books string same length", kept_mut=lambda k: k.__setitem__("books", "x" * len(ALL)))
        check_case("kept posters string same length", kept_mut=lambda k: k.__setitem__("posters", "x" * ALL_POSTERS))
        check_case("kept books none", kept_mut=lambda k: k.__setitem__("books", None))
        check_case("kept posters none", kept_mut=lambda k: k.__setitem__("posters", None))
        check_case("catalog volumes none", catalog_mut=lambda c: c.__setitem__("volumes", None))
        check_case("catalog posters none", catalog_mut=lambda c: c.__setitem__("posters", None))
        check_case("catalog volumes shorter", catalog_mut=lambda c: c.__setitem__("volumes", c["volumes"][:-1]))
        check_case("catalog volumes longer",
                   catalog_mut=lambda c: c.__setitem__("volumes", [*c["volumes"], dict(c["volumes"][-1])]))
        check_case("catalog posters shorter", catalog_mut=lambda c: c.__setitem__("posters", c["posters"][:-1]))
        check_case("catalog posters longer",
                   catalog_mut=lambda c: c.__setitem__("posters", [*c["posters"], dict(c["posters"][-1])]))
        check_case("book entry not dict", kept_mut=lambda k: k["books"].__setitem__(0, "bad"))
        check_case("book entry missing key", kept_mut=lambda k: k["books"][0].pop("key"))
        check_case("book entry missing sha256", kept_mut=lambda k: k["books"][0].pop("sha256"))
        check_case("book entry unhashable key", kept_mut=lambda k: k["books"][0].__setitem__("key", ["bad"]))
        check_case("volume entry not dict", catalog_mut=lambda c: c["volumes"].__setitem__(0, "bad"))
        check_case("volume entry missing file", catalog_mut=lambda c: c["volumes"][0].pop("file"))
        check_case("volume entry missing images", catalog_mut=lambda c: c["volumes"][0].pop("images"))
        check_case("poster entry not dict", kept_mut=lambda k: k["posters"].__setitem__(0, "bad"))
        check_case("poster entry missing key", kept_mut=lambda k: k["posters"][0].pop("key"))
        check_case("poster entry missing sha256", kept_mut=lambda k: k["posters"][0].pop("sha256"))
        check_case("poster entry unhashable key", kept_mut=lambda k: k["posters"][0].__setitem__("key", ["bad"]))
        check_case("catalog poster entry not dict", catalog_mut=lambda c: c["posters"].__setitem__(0, "bad"))
        check_case("catalog poster bad filename type", catalog_mut=lambda c: c["posters"][0].__setitem__("file", 123))
        check_case("catalog poster missing list", catalog_mut=lambda c: c["posters"][0].pop("list"))
    finally:
        reuse_path.write_bytes(original_bytes)

    books_after, posters_after = _call_reusable(site_with_posters)
    assert set(books_after) == expected_book_keys and set(posters_after) == expected_poster_keys


def test_reusable_works_without_zip_strict_keyword(site_with_posters, monkeypatch):
    """Guard against reintroducing Python 3.10+ zip(..., strict=...) on newer interpreters."""
    builtin_zip = zip

    def py39_zip(*iterables):
        return builtin_zip(*iterables)

    monkeypatch.setattr(library, "zip", py39_zip, raising=False)
    printed, drawn = build_with_posters(site_with_posters)
    assert printed == ALL and len(drawn) == ALL_POSTERS
    reprinted, redrawn = build_with_posters(site_with_posters)
    assert reprinted == [] and redrawn == []
