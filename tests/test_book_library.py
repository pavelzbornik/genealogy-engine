"""The SSR book library: what a published set remembers, when it must hide, and what an edit during rendering does."""
import json
import pickle
import sqlite3
import sys
import threading
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from engine.core import book_geography, book_library as library  # noqa: E402
from engine.core.db import connect_db, sync_db  # noqa: E402
from engine.core.export_book import export_book  # noqa: E402
from engine.core.storage import CanonicalStore  # noqa: E402
from test_export_book import _seed_book_workspace  # noqa: E402


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    (root / "crops" / "survey.1840.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE records SET private=0")
        con.execute("""UPDATE places SET maps_json='[{"img": "survey.1840"}]' WHERE id='PL1'""")

    def render(job, press=None):
        _, _, dest, target, edition = job
        Path(dest).write_bytes(b"%PDF-")
        return {"slug": target, "edition": edition, "file": Path(dest).name, "images": [], "size": 5,
                "sources": [str(root / "crops" / name) for name in ("rec_1750_bapt.jpg", "survey.1840.jpg")]}

    monkeypatch.setattr(library, "_render", render)
    monkeypatch.setattr(library, "_render_posters", lambda work: [])
    return root, db


def catalog(db):
    return json.loads((db.parent / "books" / "catalog.json").read_text(encoding="utf-8"))


def change(db, *statements):
    with sqlite3.connect(db) as con:
        con.execute("INSERT OR REPLACE INTO _file_manifest(path, kind, mtime_ns, size, sha1) "
                    "VALUES ('data/x.json', 'records', 0, 0, hex(randomblob(4)))")
        for sql in statements:
            con.execute(sql)


def holds(root, db):
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        return library.guard_problem(con, root, catalog(db)["guard"]) is None


@pytest.mark.parametrize("sql", [
    "UPDATE person_computed SET is_living=1 WHERE person_id='I8'",
    "UPDATE persons SET privacy='private' WHERE id='I8'",
    "UPDATE persons SET extra_json='{\"restricted_events\": [\"birth\"]}' WHERE id='I8'",
    "UPDATE persons SET extra_json='{\"restricted_events\": broken' WHERE id='I8'",
    "DELETE FROM persons WHERE id='I8'",
    "DELETE FROM persons WHERE id='I8'; INSERT INTO person_legacy_ids VALUES ('I8', 'I2', 'p')",
    "DELETE FROM person_computed WHERE person_id='I8'",
    "UPDATE records SET private=1 WHERE id='rec_1750_bapt'",
    "UPDATE records SET private=1 WHERE id='rec_1780_marr'",
    "DELETE FROM records WHERE id='rec_1750_bapt'",
    "UPDATE _meta SET value=json_set(value, '$.living_policy.presumed_dead_after_years', 120) WHERE key='project_json'",
    "UPDATE persons SET privacy='private' WHERE id='I2'",
    "UPDATE places SET maps_json='[]'",
    "INSERT INTO persons(id, privacy, source_file) VALUES ('I900', 'private', 'p'); "
    "INSERT INTO person_records(person_id, record_id, via) VALUES ('I900', 'rec_1780_marr', 'x')",
    "INSERT INTO persons(id, source_file) VALUES ('I900', 'p'); "
    "INSERT INTO person_records(person_id, record_id, via) VALUES ('I900', 'rec_1750_bapt', 'x')",
])
def test_an_older_set_hides_when_something_it_shows_becomes_private(workspace, sql):
    root, db = workspace
    library.publish(root, db, jobs=1)
    assert holds(root, db)
    change(db, *sql.split("; "))
    assert not holds(root, db)


def test_an_older_set_survives_ordinary_changes(workspace):
    root, db = workspace
    library.publish(root, db, jobs=1)
    change(db, "INSERT INTO persons(id, source_file) VALUES ('I900', 'p')",
           "INSERT INTO person_computed(person_id, is_living) VALUES ('I900', 1)",
           "UPDATE persons SET notes='longer' WHERE id='I8'")
    assert holds(root, db)


def test_an_older_set_hides_when_a_printed_scan_is_gone(workspace):
    root, db = workspace
    library.publish(root, db, jobs=1)
    (root / "crops" / "rec_1780_marr.jpg").unlink()
    assert holds(root, db)
    assert not library.publish(root, db, jobs=1)
    for name in ("rec_1750_bapt.jpg", "survey.1840.jpg"):
        path, bytes_ = root / "crops" / name, b"\xff\xd8\xff\xd9"
        path.unlink()
        assert not holds(root, db)
        path.write_bytes(bytes_)
        assert holds(root, db)


def test_a_withdrawn_scan_starts_a_build_although_no_data_changed(workspace, monkeypatch):
    root, db = workspace
    library.publish(root, db, jobs=1)
    real = library._render
    monkeypatch.setattr(library, "_render", lambda job, press=None: {**real(job), "sources": []})
    (root / "crops" / "rec_1750_bapt.jpg").unlink()
    assert library.publish(root, db, jobs=1)
    assert holds(root, db)


def test_a_damaged_catalog_is_replaced(workspace):
    root, db = workspace
    library.publish(root, db, jobs=1)
    for text in ('{"id":', "[]", '{"guard": 7}', '{"previous": 7}', '{"id": "%s"}' % ("0" * 32)):
        (db.parent / "books" / "catalog.json").write_text(text)
        assert library.publish(root, db, jobs=1)
        assert holds(root, db)


@pytest.mark.parametrize("edition", ["general", "personal"])
def test_an_export_names_every_image_it_prints(tmp_path, edition):
    root, db = _seed_book_workspace(tmp_path)
    (root / "crops" / "survey.1840.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE records SET private=0")
        con.execute("""UPDATE places SET maps_json='[{"img": "survey.1840"}]' WHERE id='PL1'""")
    with closing(connect_db(str(db), read_only=True)) as con:
        for _ in range(2):  # the second export must not see the first one's images
            out = tmp_path / "book.html"
            images = export_book(con, root, str(out), edition=edition, thumb_dir="")["images"]
            printed = {name for name in ("rec_1750_bapt.jpg", "rec_1780_marr.jpg", "survey.1840.jpg")
                       if name in out.read_text(encoding="utf-8")}
            assert {Path(path).name for path in images} == printed
            assert "survey.1840.jpg" in printed and len(printed) > 1
        guard = library.build_guard(con, root, images)
        assert library.guard_problem(con, root, guard) is None
        assert {image["record"] for image in guard["images"]} >= {None}


def test_an_unknown_guard_fails_closed(workspace):
    root, db = workspace
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        assert library.guard_problem(con, root, None)
        good = library.build_guard(con, root, [])
        assert library.guard_problem(con, root, good) is None
        for guard in ({}, "x", {"version": 0}, {**good, "version": True}, {"version": 99}, 
                      # Sets from before the posters have no `living_events`.
                      *({k: v for k, v in good.items() if k != key} for key in good if key != "living_events"),
                      {**good, "people": 7}, {**good, "people": ""}, {**good, "images": ""}, {**good, "restricted_events": 7}):
            assert library.guard_problem(con, root, guard)


def test_a_calculated_living_status_hides_the_set(tmp_path):
    """No mark says living here: a real sync works it out from the dates and the policy."""
    def write(birth, death, years=100):
        store.save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "T", "root_person_id": "P1",
                            "adapters": ["cz"], "living_policy": {"presumed_dead_after_years": years}})
        for old in (tmp_path / "data" / "events").rglob("*.json"):
            old.unlink()
        for kind, year in (("birth", birth), ("death", death)):
            if year:
                event = {"id": f"ev_{kind}", "kind": kind, "status": "accepted",
                         "date": {"iso": str(year), "year": year, "text": str(year)},
                         "participants": [{"person_id": "P1", "role": "principal"}], "evidence": []}
                store.upsert_sharded_dict(store.event_shard_path(event), {event["id"]: event})
        db_path = tmp_path / "engine.sqlite"
        sync_db(store.root, db_path=str(db_path), force=True)
        return connect_db(str(db_path), read_only=True)

    store = CanonicalStore(str(tmp_path))
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "John Miller", "given_name": "John", "surname": "Miller", "sex": "M"}})
    recent = date.today().year - 60
    with closing(write(recent, recent + 50)) as con:
        dead = library.build_guard(con, tmp_path, [])
        assert dead["people"] == ["P1"]
    with closing(write(recent, None)) as con:
        assert "living" in library.guard_problem(con, tmp_path, dead)
    with closing(write(1850, None)) as con:
        old = library.build_guard(con, tmp_path, [])
        assert old["people"] == ["P1"]
    with closing(write(recent, None)) as con:
        assert "living" in library.guard_problem(con, tmp_path, old)
    with closing(write(1850, None, years=300)) as con:
        assert library.guard_problem(con, tmp_path, old)
        assert "living" in library.guard_problem(con, tmp_path, {**old, "living_policy": library._living_policy(con)})


def test_the_guard_reads_one_state_of_the_database(workspace, monkeypatch):
    root, db = workspace
    library.publish(root, db, jobs=1)
    counts, real = [], library._living_policy

    def policy(con):
        counts.append(con.execute("SELECT count(*) FROM persons").fetchone()[0])
        change(db, "INSERT INTO persons(id, privacy, source_file) VALUES ('I900', 'private', 'p')",
               "INSERT INTO person_records(person_id, record_id, via) VALUES ('I900', 'rec_1780_marr', 'x')")
        return real(con)
    monkeypatch.setattr(library, "_living_policy", policy)
    with closing(connect_db(str(db), read_only=True)) as con:
        assert library.guard_problem(con, root, catalog(db)["guard"]) is None  # all from before the change
    monkeypatch.setattr(library, "_living_policy", real)
    assert not holds(root, db)


def _during_render(monkeypatch, action):
    real = library._render

    def render(job, press=None):
        action()
        return real(job)
    monkeypatch.setattr(library, "_render", render)


def test_ordinary_edits_during_rendering_do_not_waste_the_build(workspace, monkeypatch):
    root, db = workspace
    _during_render(monkeypatch, lambda: change(db))
    assert library.publish(root, db, jobs=1)


def test_a_person_made_private_during_rendering_stops_the_build(workspace, monkeypatch):
    root, db = workspace
    library.publish(root, db, jobs=1)
    before = catalog(db)
    change(db)
    _during_render(monkeypatch, lambda: change(db, "UPDATE persons SET privacy='private' WHERE id='I8'"))
    with pytest.raises(RuntimeError, match="private"):
        library.publish(root, db, jobs=1)
    assert catalog(db) == before
    assert (db.parent / "books" / before["id"] / "0.pdf").is_file()
    assert not list((db.parent / "books").glob("tmp*"))


def test_links_of_an_earlier_set_lead_to_the_current_one(workspace):
    root, db = workspace
    library.publish(root, db, jobs=1)
    first = catalog(db)
    change(db)
    library.publish(root, db, jobs=1)
    now = catalog(db)
    assert now["previous"] == {first["id"]: {str(i): [v["slug"], v["edition"]] for i, v in enumerate(first["volumes"])}}
    assert (db.parent / "books" / now["id"] / "0.pdf").is_file()
    assert not (db.parent / "books" / first["id"]).exists()


def test_the_history_of_old_links_is_bounded(workspace):
    root, db = workspace
    for _ in range(library.KEEP_LINKS + 3):
        library.publish(root, db, jobs=1, force=True)
    assert len(catalog(db)["previous"]) == library.KEEP_LINKS


class _Broken(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(500)
        self.end_headers()

    def log_message(self, *args):
        pass


def test_a_map_server_error_reaches_the_parent_process():
    server = HTTPServer(("127.0.0.1", 0), _Broken)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        with pytest.raises(RuntimeError, match="map service.*500") as caught:
            book_geography._download_map(url)
        assert "500" in str(pickle.loads(pickle.dumps(caught.value)))
        with ProcessPoolExecutor(1) as pool, pytest.raises(RuntimeError, match="500"):
            list(pool.map(book_geography._download_map, [url]))
    finally:
        server.shutdown()
        server.server_close()
