"""Faces marked on a family photo. All people are made up."""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_record_lifecycle import _files, _seed

from engine.__main__ import main
from engine.core import marks
from engine.core.audit import run_audit
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import remove_registry
from engine.core.merge import merge_person
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

BOX = [0.1, 0.2, 0.2, 0.4]


def _person(store, pid, name, born, died=None):
    path = store.person_shard_path(pid)
    rows = read_json(path, {})
    rows[pid] = {"id": pid, "full_name": name, "sex": "F"}
    write_json_atomic(path, rows)
    events = {f"{kind}_{pid}": {"id": f"{kind}_{pid}", "kind": kind, "date": {"iso": str(year), "year": year}, "status": "accepted",
                                "participants": [{"person_id": pid, "role": "principal"}], "evidence": []}
              for kind, year in (("birth", born), ("death", died)) if year}
    write_json_atomic(str(Path(store.root) / "data" / "events" / "unlinked" / f"{pid}.json"), events)


@pytest.fixture(params=[dict, list])
def ws(tmp_path, request):
    root, _ = _seed(tmp_path)
    store = CanonicalStore(root)
    (Path(root) / "data" / "events" / "unlinked").mkdir(parents=True, exist_ok=True)
    _person(store, "ada", "Ada Brightwell", 1901, 1979)
    _person(store, "liv", "Olive Marsh", 1990)
    photo = {"id": "d1", "caption": "The workshop with Olive Marsh, about 1930", "person_ids": ["ada"]}
    write_json_atomic(store.documents_path(), [photo] if request.param is list else {"d1": photo})
    sync_db(root)
    return root


def photo(root):
    data = read_json(CanonicalStore(root).documents_path())
    return data[0] if isinstance(data, list) else data["d1"]


def run(capsys, root, *args):
    code = main(["--root", root, "mark", *args])
    out = capsys.readouterr()
    return code, json.loads(out.out) if code == 0 else out.err


def _findings(root):
    con = connect_db(default_db_path(root))
    try:
        return [SimpleNamespace(**f) for f in run_audit(con, root)["findings"]]
    finally:
        con.close()


def test_add_edit_and_remove_faces(ws, capsys):
    code, res = run(capsys, ws, "add", "photo", "d1", "--box", "0.1,0.2,0.2,0.4", "--unknown", "--note", "In the doorway")
    assert code == 0 and res["added"] == ["m1"] and "warnings" not in res
    assert photo(ws)["marks"] == [{"id": "m1", "box": BOX, "unknown": True, "note": "In the doorway"}]
    code, res = run(capsys, ws, "edit", "photo", "d1", "m1", "--person", "P1", "--uncertain")
    assert code == 0 and res["changed"] == ["person_id", "uncertain", "unknown"] and res["linked"] == ["P1"]
    assert photo(ws)["marks"] == [{"id": "m1", "box": BOX, "person_id": "P1", "note": "In the doorway", "uncertain": True}]
    assert photo(ws)["person_ids"] == ["ada", "P1"], "the photo then stands on their profile"
    code, res = run(capsys, ws, "edit", "photo", "d1", "m1", "--name", "Miss Orris, teacher", "--deceased", "--certain", "--note", "none")
    assert code == 0 and photo(ws)["marks"] == [{"id": "m1", "box": BOX, "name": "Miss Orris, teacher", "deceased": True}]
    code, res = run(capsys, ws, "edit", "photo", "d1", "m1", "--not-deceased")
    assert photo(ws)["marks"] == [{"id": "m1", "box": BOX, "name": "Miss Orris, teacher"}]
    run(capsys, ws, "edit", "photo", "d1", "m1", "--person", "ada")
    code, res = run(capsys, ws, "remove", "photo", "d1", "m1", "--reason", "Wrong face")
    assert code == 0 and res["log_id"] and "still linked to ada" in res["warnings"][0]
    assert "marks" not in photo(ws) and photo(ws)["person_ids"] == ["ada", "P1"]
    assert run(capsys, ws, "add", "photo", "d1", "--box", "0,0,1,1", "--unknown")[1]["added"] == ["m2"], "an ID is never used again"
    log = "".join(p.read_text(encoding="utf-8") for p in (Path(ws) / "data" / "log").glob("*.jsonl"))
    assert "Removed mark m1 on photo d1. Wrong face" in log


@pytest.mark.parametrize("entry, message", [
    ({"box": BOX}, "exactly one of"), ({"box": BOX, "person_id": "ada", "name": "Ada"}, "exactly one of"),
    ({"box": BOX, "unknown": False}, "exactly one of"), ({"box": BOX, "unknown": True, "deceased": True}, "deceased belongs to a name"),
    ({"box": BOX, "name": " "}, "name must be nonblank"), ({"box": BOX, "person_id": "nobody"}, "Unknown person"),
    ({"box": [0, 0, 2, 1], "unknown": True}, "Invalid box"), ({"box": BOX, "unknown": True, "text": "x"}, "Unknown mark field: text"),
    ({"box": BOX, "unknown": "yes"}, "true or false"),
])
def test_refused_faces_write_nothing(ws, entry, message):
    before = _files(ws)
    with pytest.raises(ValueError, match=message):
        marks.add_marks(ws, "photo", "d1", [entry])
    assert _files(ws) == before


def test_refused_commands(ws, capsys):
    face = ("--box", "0,0,1,1", "--unknown")
    assert "Unknown document" in run(capsys, ws, "add", "photo", "d9", *face)[1]
    assert "from left to right" in run(capsys, ws, "add", "photo", "d1", *face, "--after", "first")[1]
    assert "Unknown mark field: unknown" in run(capsys, ws, "add", "record", "rec_1", *face)[1]
    before = _files(ws)
    code, res = run(capsys, ws, "add", "photo", "d1", *face, "--dry-run")
    assert code == 0 and res["dry_run"] and _files(ws) == before


def test_warnings_about_names_the_site_will_not_show(ws, capsys):
    _, res = run(capsys, ws, "add", "photo", "d1", "--box", "0,0,1,1", "--name", "Miss Orris")
    assert "Name not shown" in res["warnings"][0] and "--deceased" in res["warnings"][0]
    _, res = run(capsys, ws, "add", "photo", "d1", "--box", "0,0,1,1", "--person", "liv")
    assert len(res["warnings"]) == 1 and "caption names Olive Marsh, who is living" in res["warnings"][0]
    codes = {(f.code, tuple(f.entity_ids)) for f in _findings(ws) if f.code.startswith(("face_", "photo_"))}
    assert codes == {("photo_caption_names_living", ("d1",))}


def test_batch_steps(ws):
    run_manifest(ws, [{"op": "mark add", "kind": "photo", "id": "d1", "box": BOX, "unknown": True},
                      {"op": "mark edit", "kind": "photo", "id": "d1", "mark_id": "m1", "name": "Miss Orris", "deceased": True},
                      {"op": "mark add", "kind": "photo", "id": "d1", "entry": {"marks": [{"box": BOX, "person_id": "P1"}]}},
                      {"op": "mark remove", "kind": "photo", "id": "d1", "mark_id": "m1"}])
    assert photo(ws)["marks"] == [{"id": "m2", "box": BOX, "person_id": "P1"}]


def test_sync_links_a_face_even_when_the_photo_does_not_list_them(ws):
    marks.add_marks(ws, "photo", "d1", [{"box": BOX, "person_id": "P1"}])
    path = CanonicalStore(ws).documents_path()
    data = read_json(path)
    (data[0] if isinstance(data, list) else data["d1"])["person_ids"] = ["ada"]
    write_json_atomic(path, data)
    sync_db(ws)
    with sqlite3.connect(default_db_path(ws)) as con:
        assert con.execute("SELECT person_id FROM document_persons ORDER BY person_id").fetchall() == [("P1",), ("ada",)]
        people, stored = con.execute("SELECT person_ids_json, marks_json FROM documents").fetchone()
    assert json.loads(people) == ["ada", "P1"] and json.loads(stored)[0]["person_id"] == "P1"


def test_merge_moves_faces_and_removing_the_photo_removes_them(ws):
    marks.add_marks(ws, "photo", "d1", [{"box": BOX, "person_id": "P1"}])
    merge_person(ws, "ada", "P1")
    assert photo(ws)["marks"][0]["person_id"] == "ada" and photo(ws)["person_ids"] == ["ada"]
    remove_registry(ws, "documents", "d1")
    with sqlite3.connect(default_db_path(ws)) as con:
        assert con.execute("SELECT count(*) FROM documents").fetchone() == (0,)


@pytest.mark.parametrize("damage", [{"id": "__proto__"}, {"id": "m0"}, {"id": "m1" + "0" * 5000}, {"box": "x"}, {"person_id": 5, "unknown": None}, {"name": "Two"}])
def test_audit_names_a_damaged_face(ws, damage):
    marks.add_marks(ws, "photo", "d1", [{"box": BOX, "unknown": True}])
    path = CanonicalStore(ws).documents_path()
    data = read_json(path)
    (data[0] if isinstance(data, list) else data["d1"])["marks"][0].update(damage)
    write_json_atomic(path, data)
    sync_db(ws)
    assert ("face_invalid", "d1") in {(f.code, f.entity_ids[0]) for f in _findings(ws) if f.entity_ids}


@pytest.mark.parametrize("marks_value", [{"id": "m1", "box": BOX, "person_id": "P1"}, {"m1": {"person_id": "P1"}}, [[{"person_id": "P1"}]]])
def test_marks_of_a_wrong_shape_still_link_the_person_and_are_named(ws, marks_value):
    path = CanonicalStore(ws).documents_path()
    data = read_json(path)
    row = data[0] if isinstance(data, list) else data["d1"]
    row["marks"] = marks_value
    write_json_atomic(path, data)
    sync_db(ws)
    assert marks.photo_people(row) == ["ada", "P1"], "sync and book photos both use it"
    with sqlite3.connect(default_db_path(ws)) as con:
        assert ("P1",) in con.execute("SELECT person_id FROM document_persons").fetchall()
    assert ("face_invalid", "d1") in {(f.code, f.entity_ids[0]) for f in _findings(ws) if f.entity_ids}


def test_a_face_with_a_foreign_field_is_named_and_does_not_break_the_preview(ws, tmp_path, capsys):
    marks.add_marks(ws, "photo", "d1", [{"box": BOX, "unknown": True}])
    path = CanonicalStore(ws).documents_path()
    data = read_json(path)
    (data[0] if isinstance(data, list) else data["d1"])["marks"][0]["text"] = 123
    write_json_atomic(path, data)
    sync_db(ws)
    assert "face_invalid" in {f.code for f in _findings(ws)}
    (Path(ws) / "documents").mkdir(exist_ok=True)
    (Path(ws) / "documents" / "d1.png").write_bytes(b"x")
    assert run(capsys, ws, "preview", "photo", "d1", "-o", str(tmp_path / "m.html"))[1]["marks"] == 0
    assert "d1.png" in (tmp_path / "m.html").read_text(encoding="utf-8"), "an imported photo lies in documents/"


def test_preview_numbers_faces_from_left_to_right(ws, tmp_path, capsys):
    crops = Path(ws) / "crops"
    crops.mkdir(exist_ok=True)
    (crops / "d1.jpg").write_bytes(b"x")
    marks.add_marks(ws, "photo", "d1", [{"box": [0.5, 0, 0.6, 1], "name": "Miss <Orris>"}, {"box": [0.1, 0, 0.2, 1], "unknown": True}])
    out = tmp_path / "m.html"
    assert run(capsys, ws, "preview", "photo", "d1", "-o", str(out))[0] == 0
    page = out.read_text(encoding="utf-8")
    assert page.index("left:10%") < page.index("left:50%") and page.index("unknown") < page.index("Miss &lt;Orris&gt;")
