"""Posters of each lineage in the set of downloads: which ones there are, who is on them, and when they are taken over."""
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from engine.core import book_library as library  # noqa: E402
from engine.core.book_library import publish  # noqa: E402
from engine.core.publication_privacy import SharedEditionBlocked  # noqa: E402
from test_branch_chart import family  # noqa: E402, F401
from test_export_book import _seed_book_workspace  # noqa: E402

SIZES = ("a3", "a2", "a1", "a0")
WIDTH = {"a3": 420, "a2": 594, "a1": 841, "a0": 1189}


class Painter:
    """Writes who is living and what was asked for as the "PDF", and remembers which posters it drew."""

    def __init__(self):
        self.drawn, self.refuse = [], {}

    def __call__(self, con, out_path, lineage, layout, audience, theme, locale, report,
                 inputs=None, name_living=False, list_path=None):
        self.drawn.append((lineage, layout, audience, name_living))
        problem = self.refuse.get((lineage, layout, audience))
        if isinstance(problem, Exception):
            raise problem
        if problem:
            report["reason"] = problem
            return report
        for path in (out_path, list_path):
            Path(path).write_bytes(f"%PDF- {Path(path).name} {len(inputs.people)}".encode())
            Path(path).with_suffix(".html").write_text("working file")
        return report


@pytest.fixture
def site(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE records SET private=0")
    painter = Painter()

    def render(job, press=None):
        _, _, dest, target, edition = job
        Path(dest).write_bytes(b"%PDF-")
        return {"slug": target, "edition": edition, "file": Path(dest).name, "images": [], "size": 5, "sources": []}

    monkeypatch.setattr(library, "_render", render)
    monkeypatch.setattr(library, "render_branch_tree", painter)
    monkeypatch.setattr(library, "_poster_preview", lambda pdf, image: image.write_bytes(b"\xff\xd8\xff\xd9"))
    monkeypatch.setattr(library, "_renderer", lambda: "renderer 1")
    living(db, True)
    return root, db, painter


def living(db, shown):
    with sqlite3.connect(db) as con:
        con.execute("UPDATE _meta SET value=json_set(value, '$.living_policy.show_on_web', json(?)) "
                    "WHERE key='project_json'", (json.dumps(shown),))


def build(site, *statements, **options):
    """Change the data, publish, and return the posters that were drawn again."""
    root, db, painter = site
    with sqlite3.connect(db) as con:
        con.execute("INSERT OR REPLACE INTO _file_manifest(path, kind, mtime_ns, size, sha1) "
                    "VALUES ('data/x.json', 'records', 0, 0, hex(randomblob(4)))")
        for sql in statements:
            con.execute(sql)
    painter.drawn.clear()
    assert publish(root, db, jobs=1, **options)
    return list(painter.drawn)


def online(site):
    books = site[1].parent / "books"
    catalog = json.loads((books / "catalog.json").read_text(encoding="utf-8"))
    return catalog, books / catalog["id"]


def slugs(site):
    with sqlite3.connect(site[1]) as con:
        project = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
    return [line["slug"] for line in project["lineages"]]


def test_every_lineage_gets_each_size_with_and_without_living_people(site):
    drawn = build(site)
    assert sorted(drawn) == sorted((slug, size, audience, named) for slug in slugs(site) for size in SIZES
                                   for audience, named in (("shared", False), ("private", True)))
    catalog, folder = online(site)
    assert [(p["slug"], p["edition"], p["size"]) for p in catalog["posters"]] == [
        (slug, edition, size) for slug in slugs(site) for edition in ("general", "personal") for size in SIZES]
    for poster in catalog["posters"]:
        assert re.fullmatch(r"p\d+\.pdf", poster["file"])
        assert poster["list"] == poster["file"].replace(".pdf", "-list.pdf")
        assert poster["image"] == poster["file"].replace(".pdf", ".jpg")
        assert poster["bytes"] == (folder / poster["file"]).stat().st_size
        assert (folder / poster["list"]).stat().st_size and (folder / poster["image"]).stat().st_size
    assert len({p["file"] for p in catalog["posters"]}) == len(catalog["posters"])
    assert not list(folder.glob("p*.html"))


def test_no_poster_names_the_living_unless_the_site_shows_them(site):
    living(site[1], False)
    assert {audience for _, _, audience, _ in build(site)} == {"shared"}
    assert {p["edition"] for p in online(site)[0]["posters"]} == {"general"}


def test_a_poster_that_cannot_be_made_is_left_out_and_the_rest_goes_on(site, capsys):
    first, second = slugs(site)
    site[2].refuse = {(first, "a3", "shared"): "does_not_fit",
                      (first, "a2", "shared"): SharedEditionBlocked(["I102: name"]),
                      **{(second, size, audience): "nothing_to_draw" for size in SIZES for audience in ("shared", "private")}}
    build(site)
    catalog, folder = online(site)
    made = [(p["slug"], p["edition"], p["size"]) for p in catalog["posters"]]
    assert made == [(first, "general", "a1"), (first, "general", "a0")] + [(first, "personal", size) for size in SIZES]
    assert len(catalog["volumes"]) == 6
    listed = {p[key] for p in catalog["posters"] for key in ("file", "image", "list")}
    assert {path.name for path in folder.glob("p*")} == listed
    told = capsys.readouterr()
    assert "a2" in told.err and "I102" not in told.err + told.out


def test_unchanged_posters_are_taken_over_whole(site):
    build(site)
    catalog, folder = online(site)
    before = {path.name: path.read_bytes() for path in folder.glob("p*")}
    assert build(site) == []
    now, folder = online(site)
    assert now["id"] != catalog["id"] and now["posters"] == catalog["posters"]
    assert {path.name: path.read_bytes() for path in folder.glob("p*")} == before
    assert build(site) == []  # a set made of reused posters can be reused too
    assert build(site, force=True)


def test_a_damaged_poster_is_drawn_again(site):
    build(site)
    catalog, folder = online(site)
    for key, poster in zip(("file", "image", "list"), catalog["posters"]):
        (folder / poster[key]).write_bytes(b"cut")
    assert len(build(site)) == 3
    catalog, folder = online(site)
    assert all((folder / p[key]).read_bytes() != b"cut" for p in catalog["posters"] for key in ("file", "image", "list"))


@pytest.mark.parametrize("sql", [
    pytest.param("UPDATE persons SET full_name='Tomas Novacek', given_name='Tomas' WHERE id='I6'", id="name"),
    pytest.param("UPDATE person_computed SET birth_year=1799 WHERE person_id='I6'", id="year"),
    pytest.param("UPDATE person_computed SET birth_precision='approx' WHERE person_id='I6'", id="certainty of the year"),
    pytest.param("INSERT INTO persons(id, full_name, source_file) VALUES ('I900', 'Adam Mill', 'p')", id="new person"),
    pytest.param("UPDATE persons SET privacy='private' WHERE id='I32'", id="private"),
    pytest.param("UPDATE person_computed SET is_living=1 WHERE person_id='I32'", id="living"),
    pytest.param("UPDATE _meta SET value=json_set(value, '$.locale', 'fr') WHERE key='project_json'", id="language"),
])
def test_a_change_that_a_poster_may_show_draws_them_again(site, sql):
    everything = build(site)
    assert sorted(build(site, sql)) == sorted(everything)


def test_a_new_engine_draws_every_poster_again(site, monkeypatch):
    everything = build(site)
    monkeypatch.setattr(library, "_renderer", lambda: "renderer 2")
    assert sorted(build(site)) == sorted(everything)


def test_an_older_link_remembers_its_poster(site):
    build(site)
    first, _ = online(site)
    build(site)
    links = online(site)[0]["previous"][first["id"]]
    for poster in first["posters"]:
        assert links[poster["file"][:-4]] == [poster["slug"], f"{poster['size']}-{poster['edition']}"]
    assert links["0"] == [None, "general"]


def test_a_set_from_before_the_posters_is_replaced(site):
    build(site)
    path = site[1].parent / "books" / "catalog.json"
    data = json.loads(path.read_text())
    del data["posters"]
    path.write_text(json.dumps({**data, "register_version": 8}))
    assert build(site)
    assert online(site)[0]["posters"]


def test_real_posters_have_their_paper_size_and_keep_the_living_apart(family, tmp_path):  # noqa: F811
    pymupdf = pytest.importorskip("pymupdf")
    pytest.importorskip("weasyprint")
    posters = library._render_posters((Path(family[1]), tmp_path, "vole", "general", 0, ("a3",), {}, None))
    posters += library._render_posters((Path(family[1]), tmp_path, "vole", "personal", 1, ("a3",), {}, None))
    assert [p["file"] for p in posters] == ["p0.pdf", "p1.pdf"]
    for poster in posters:
        with pymupdf.open(tmp_path / poster["file"]) as sheet, pymupdf.open(tmp_path / poster["list"]) as listed:
            assert len(sheet) == 1
            assert sheet[0].trimbox.width * 25.4 / 72 == pytest.approx(WIDTH["a3"], abs=.5)
            assert listed[0].trimbox.width * 25.4 / 72 == pytest.approx(210, abs=.5)
            text = sheet[0].get_text() + "".join(page.get_text() for page in listed)
        assert ("Hana" in text) == (poster["edition"] == "personal")
        assert "Tajný" not in text
        picture = pymupdf.Pixmap(str(tmp_path / poster["image"]))
        assert picture.width >= 1100 and picture.width / picture.height == pytest.approx(420 / 297, abs=.01)
        assert picture.pixel(3, 3) != (0, 0, 0)
    assert not list(tmp_path.glob("*.html"))
