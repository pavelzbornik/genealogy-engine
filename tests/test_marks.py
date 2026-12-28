"""Marks: boxes on a record's scan that carry a reading or a person. All people are made up."""
import json
import sqlite3
from pathlib import Path

import pytest
from test_record_lifecycle import _files, _seed

from engine.__main__ import main
from engine.core import marks
from engine.core.audit import run_audit
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import edit_graph_entry, remove_record, set_person_privacy, upsert_registry
from engine.core.merge import merge_person
from engine.core.restricted import restricted_ids
from engine.core.storage import read_json, write_json_atomic

BOX = [0.1, 0.2, 0.3, 0.4]


@pytest.fixture
def ws(tmp_path):
    root, path = _seed(tmp_path)
    return root, path


def run(capsys, root, *args):
    code = main(["--root", root, "mark", *args])
    out = capsys.readouterr()
    return code, json.loads(out.out) if code == 0 else out.err


def stored(path):
    return read_json(path)["rec_1"].get("marks")


def test_add_list_edit_move_remove(ws, capsys):
    root, path = ws
    code, res = run(capsys, root, "add", "record", "rec_1", "--box", "0.1,0.2,0.3,0.4", "--text", "Le deux", "--person", "P1",
                    "--note", "The day", "--uncertain")
    assert code == 0 and res["added"] == ["m1"]
    assert stored(path) == [{"id": "m1", "box": BOX, "text": "Le deux", "person_id": "P1", "note": "The day", "uncertain": True}]
    run(capsys, root, "add", "record", "rec_1", "--box", "0.5,0.2,0.6,0.4", "--text", "mars")
    run(capsys, root, "add", "record", "rec_1", "--box", "0.4,0.2,0.5,0.4", "--text", "de", "--after", "m1")
    assert [m["id"] for m in stored(path)] == ["m1", "m3", "m2"]
    code, res = run(capsys, root, "list", "record", "rec_1")
    assert code == 0 and [m["text"] for m in res["marks"]] == ["Le deux", "de", "mars"]
    code, res = run(capsys, root, "edit", "record", "rec_1", "m1", "--text", "Le 2", "--person", "none", "--note", "none", "--certain",
                    "--after", "m2")
    assert code == 0 and res["changed"] == ["note", "order", "person_id", "text", "uncertain"]
    assert stored(path)[-1] == {"id": "m1", "box": BOX, "text": "Le 2"}
    run(capsys, root, "edit", "record", "rec_1", "m1", "--after", "first", "--box", "0,0,1,1")
    assert stored(path)[0] == {"id": "m1", "box": [0, 0, 1, 1], "text": "Le 2"}
    code, res = run(capsys, root, "remove", "record", "rec_1", "m2", "--reason", "Wrong line")
    assert code == 0 and res["log_id"]
    assert [m["id"] for m in stored(path)] == ["m1", "m3"]
    assert read_json(path)["rec_1"]["transcription"]["orig"] == "Le deux mars"
    log = "".join(p.read_text(encoding="utf-8") for p in (Path(root) / "data" / "log").glob("*.jsonl"))
    assert "Removed mark m2 on record rec_1. Wrong line" in log


def test_an_id_is_never_used_again(ws):
    root, path = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "a"}, {"box": BOX, "text": "b"}])
    marks.remove_mark(root, "record", "rec_1", "m2")
    assert marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "c"}])["added"] == ["m3"]
    for mark in ("m1", "m3"):
        marks.remove_mark(root, "record", "rec_1", mark)
    assert "marks" not in read_json(path)["rec_1"]
    assert marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "d"}])["added"] == ["m4"]


@pytest.mark.parametrize("form", [list, dict])
def test_add_from_a_file(ws, tmp_path, capsys, form):
    root, path = ws
    rows = [{"box": BOX, "text": "Le"}, {"box": [0.3, 0.2, 0.4, 0.4], "text": "deux", "uncertain": True}]
    write_json_atomic(str(tmp_path / "m.json"), rows if form is list else {"marks": rows})
    code, res = run(capsys, root, "add", "record", "rec_1", "--file", str(tmp_path / "m.json"))
    assert code == 0 and res["added"] == ["m1", "m2"] and [m["text"] for m in stored(path)] == ["Le", "deux"]


def test_dry_run_writes_nothing(ws, capsys):
    root, path = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "a"}])
    before = _files(root)
    for args in (("add", "record", "rec_1", "--box", "0,0,1,1", "--text", "b"), ("edit", "record", "rec_1", "m1", "--text", "c"),
                 ("remove", "record", "rec_1", "m1")):
        code, res = run(capsys, root, *args, "--dry-run")
        assert code == 0 and res["dry_run"] is True
    assert _files(root) == before


@pytest.mark.parametrize("entry,message", [
    ({"text": "a"}, "box"), ({"box": [0, 0, 2, 1], "text": "a"}, "box"), ({"box": [0.5, 0, 0.5, 1], "text": "a"}, "box"),
    ({"box": [0, 0, 1], "text": "a"}, "box"), ({"box": [0, 0, True, 1], "text": "a"}, "box"),
    ({"box": [0, 0, float("nan"), 1], "text": "a"}, "box"),
    ({"box": BOX}, "text"), ({"box": BOX, "text": " "}, "text"), ({"box": BOX, "text": 3}, "text"),
    ({"box": BOX, "text": "a", "person_id": "P9"}, "Unknown person: P9"), ({"box": BOX, "text": "a", "person_id": 1}, "person"),
    ({"box": BOX, "text": "a", "uncertain": "yes"}, "uncertain"), ({"box": BOX, "text": "a", "note": ""}, "note"),
    ({"box": BOX, "text": "a", "id": "m7"}, "id"), ({"box": BOX, "text": "a", "colour": "red"}, "colour"), ("a", "object"),
])
def test_refused_marks_write_nothing(ws, entry, message):
    root, _ = ws
    before = _files(root)
    with pytest.raises(ValueError, match=message):
        marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "fine"}, entry])
    assert _files(root) == before


def test_refused_commands(ws, capsys):
    root, _ = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "a"}])
    before = _files(root)
    for args, message in (
        (("add", "record", "rec_9", "--box", "0,0,1,1", "--text", "a"), "Unknown record"),
        (("add", "record", "rec_1", "--box", "a,b", "--text", "a"), "box"),
        (("add", "record", "rec_1", "--text", "a"), "box"),
        (("add", "record", "rec_1", "--file", "x.json", "--text", "a"), "--file"),
        (("add", "record", "rec_1", "--box", "0,0,1,1", "--text", "a", "--after", "m9"), "Unknown mark: m9"),
        (("edit", "record", "rec_1", "m9", "--text", "a"), "Unknown mark: m9"),
        (("edit", "record", "rec_1", "m1"), "Nothing to change"),
        (("edit", "record", "rec_1", "m1", "--after", "m1"), "itself"),
        (("edit", "record", "rec_1", "m1", "--text", ""), "text"),
        (("remove", "record", "rec_1", "m9"), "Unknown mark: m9"),
    ):
        code, err = run(capsys, root, *args)
        assert code == 2 and message in err, args
    assert _files(root) == before


def test_batch_steps(ws):
    root, path = ws
    run_manifest(root, {"steps": [
        {"op": "mark add", "kind": "record", "id": "rec_1", "box": BOX, "text": "Le", "person_id": "P1"},
        {"op": "mark add", "kind": "record", "id": "rec_1", "entry": {"marks": [{"box": BOX, "text": "deux"}, {"box": BOX, "text": "mars"}]}},
        {"op": "mark edit", "kind": "record", "id": "rec_1", "mark_id": "m1", "person_id": None, "uncertain": True, "after": "m3"},
        {"op": "mark remove", "kind": "record", "id": "rec_1", "mark_id": "m2", "reason": "Double"}]})
    assert stored(path) == [{"id": "m3", "box": BOX, "text": "mars"}, {"id": "m1", "box": BOX, "text": "Le", "uncertain": True}]


def _db(root):
    return connect_db(default_db_path(root), read_only=True)


def test_sync_stores_marks_and_links_the_person(ws):
    root, path = ws
    records = read_json(path)
    records["rec_1"]["marks"] = [{"id": "m1", "box": BOX, "text": "Le", "person_id": "P1", "uncertain": True}, {"id": "m2"}]
    write_json_atomic(str(path), records)
    sync_db(root, force=True)
    con = _db(root)
    assert [m["id"] for m in json.loads(con.execute("SELECT marks_json FROM records WHERE id='rec_1'").fetchone()[0])] == ["m1"]
    assert con.execute("SELECT role, confidence FROM person_records WHERE record_id='rec_1' AND via='mark'").fetchone()[:] == ("mentioned", "prob")


def test_marks_reach_the_site_tables_only_for_public_records(ws):
    root, _ = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "Le"}])
    for portal, shown in (("iiif", ["m1"]), ("family", []), ("iiif", ["m1"])):
        upsert_registry(root, "volumes", "vol_x", {"portal": portal})
        assert [m["id"] for m in json.loads(_db(root).execute("SELECT marks_json FROM records").fetchone()[0])] == shown


@pytest.mark.parametrize("value", [None, "x", {"a": 1}, [None, 3, {"box": "?"}]])
def test_damaged_marks_do_not_stop_a_sync(ws, value):
    root, path = ws
    records = read_json(path)
    records["rec_1"]["marks"] = value
    write_json_atomic(str(path), records)
    sync_db(root, force=True)
    assert _db(root).execute("SELECT count(*) FROM person_records WHERE via='mark'").fetchone()[0] == 0


def _second_person(root, pid="P2", name="Rose Bourne"):
    from engine.core.storage import CanonicalStore
    path = CanonicalStore(root).person_shard_path(pid)
    people = read_json(path, {})
    people[pid] = {"id": pid, "full_name": name, "given_name": name.split()[0], "surname": name.split()[1], "sex": "F"}
    write_json_atomic(path, people)
    sync_db(root)


def test_a_restricted_person_on_a_mark_hides_the_record(ws):
    root, _ = ws
    _second_person(root)
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "Rose", "person_id": "P2"}])
    set_person_privacy(root, "P2", "restricted")
    assert "rec_1" in restricted_ids(_db(root)).records


def test_a_person_in_marks_of_a_wrong_shape_is_linked_all_the_same(ws):
    root, path = ws
    _second_person(root)
    records = read_json(path)
    records["rec_1"]["marks"] = {"id": "m1", "box": BOX, "text": "Le", "person_id": "P2"}
    write_json_atomic(str(path), records)
    sync_db(root)
    with sqlite3.connect(default_db_path(root)) as con:
        assert con.execute("SELECT count(*) FROM person_records WHERE person_id='P2' AND record_id='rec_1'").fetchone() == (1,)


def test_merge_moves_marks_and_removal_is_blocked(ws):
    from engine.core.merge_undo import undo_merge
    root, path = ws
    _second_person(root, name="Anne Bourne")
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "Anne", "person_id": "P2"}])
    with pytest.raises(ValueError, match="still referenced"):
        edit_graph_entry(root, "person", "P2", "remove", "Not needed")
    merged = merge_person(root, "P1", "P2", "Same person")
    assert stored(path)[0]["person_id"] == "P1"
    undo_merge(root, merged["merge_id"])
    assert stored(path)[0]["person_id"] == "P2"


def test_audit_names_bad_marks(ws):
    root, path = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "Le deux (?)"}, {"box": BOX, "text": "avril"}])
    records = read_json(path)
    records["rec_1"]["marks"] += [{"id": "m8", "box": [0, 0, 3, 1], "text": "mars"}, {"id": "m9", "box": BOX, "text": "mars", "person_id": "gone"}]
    write_json_atomic(str(path), records)
    sync_db(root, force=True)
    found = {(f["code"], f["message"].split(":")[0]) for f in run_audit(_db(root), root)["findings"] if f["code"].startswith("mark_")}
    assert found == {("mark_not_in_transcription", "rec_1, mark m2"), ("mark_invalid", "rec_1, mark m8"), ("mark_person_missing", "rec_1, mark m9")}


@pytest.mark.parametrize("damage", [{"person_id": []}, {"person_id": {"a": 1}}, {"note": 3}, {"uncertain": "yes"}])
def test_audit_names_a_mark_with_a_damaged_field(ws, damage):
    root, path = ws
    records = read_json(path)
    records["rec_1"]["marks"] = [dict({"id": "m1", "box": BOX, "text": "mars"}, **damage)]
    write_json_atomic(str(path), records)
    sync_db(root, force=True)
    assert [f["code"] for f in run_audit(_db(root), root)["findings"] if f["code"].startswith("mark_")] == ["mark_invalid"]
    assert _db(root).execute("SELECT marks_json FROM records").fetchone()[0] == "[]"


def test_removing_the_record_removes_its_marks(ws):
    root, path = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "Le", "person_id": "P1"}])
    remove_record(root, "rec_1", cascade=True, keep_media=True)
    assert "rec_1" not in read_json(path, {})
    con = _db(root)
    assert con.execute("SELECT count(*) FROM private_record_marks").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM person_records WHERE via='mark'").fetchone()[0] == 0


def test_preview_draws_the_numbered_boxes(ws, tmp_path, capsys):
    root, _ = ws
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "<b>Le</b>", "uncertain": True}])
    out = tmp_path / "marks.html"
    code, err = run(capsys, root, "preview", "record", "rec_1", "-o", str(out))
    assert code == 2 and "no scan" in err
    crops = Path(root) / "crops"
    crops.mkdir(exist_ok=True)
    (crops / "rec_1.jpg").write_bytes(b"x")
    code, res = run(capsys, root, "preview", "record", "rec_1", "-o", str(out))
    html = out.read_text(encoding="utf-8")
    assert code == 0 and res["marks"] == 1
    assert "left:10%;top:20%;width:20%;height:20%" in html and "&lt;b&gt;Le&lt;/b&gt;" in html and "<b>Le" not in html
    assert (crops / "rec_1.jpg").as_uri() in html


def test_a_new_scan_warns_when_marks_exist(ws, monkeypatch, capsys):
    root, _ = ws
    monkeypatch.setattr("engine.adapters.common.crop.save_record_media", lambda *a, **k: {"record_id": "rec_1"})
    cmd = ["--root", root, "record", "media", "new.jpg", "rec_1"]
    assert main(cmd) == 0 and "warnings" not in json.loads(capsys.readouterr().out)
    marks.add_marks(root, "record", "rec_1", [{"box": BOX, "text": "a"}])
    assert main(cmd) == 0
    assert "1 mark" in json.loads(capsys.readouterr().out)["warnings"][0]
