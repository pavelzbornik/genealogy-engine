"""`person privacy` hides one person from the site, says what goes and what stays, and a merge never loses the mark."""
from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from engine.__main__ import main  # noqa: E402
from engine.core.batch import run_manifest  # noqa: E402
from engine.core.edits import set_person_privacy  # noqa: E402
from engine.core.merge import merge_person  # noqa: E402
from engine.core.merge_undo import undo_merge  # noqa: E402
from engine.core.storage import read_json, read_jsonl  # noqa: E402
from test_restricted_search import Workspace  # noqa: E402


@pytest.fixture
def ws(tmp_path):
    ws = Workspace(tmp_path, True)
    data = Path(ws.store.data_dir)
    (data / "news.md").write_text("# News\n\n- Zork Quill was a miller.\n- The Quill family and little Zork moved.\n- Bea sang.\n", encoding="utf-8")
    ws.save(Bea={"notes": "Second wife of Zork  QUILL."})
    return ws


def person(ws, pid="Zork"):
    return read_json(ws.store.person_shard_path(pid), {}).get(pid)


def log(ws):
    return [row for path in sorted(Path(ws.store.data_dir, "log").glob("*.jsonl")) for row in read_jsonl(str(path)) if row.get("kind") == "privacy"]


def setp(ws, value="restricted", **kw):
    return set_person_privacy(str(ws.store.root), "Zork", value, db_path=ws.db, **kw)


def test_set_and_lift_the_mark(ws):
    res = setp(ws, reason="Asked by the family")
    assert (res["privacy"], res["previous"]) == ("restricted", "default")
    assert person(ws)["privacy"] == "restricted" and ws.found("quill") == ["Bea", "data/news.md"]  # the news are free text
    res = setp(ws, "default")
    assert (res["privacy"], res["previous"]) == ("default", "restricted")
    assert "privacy" not in person(ws) and ws.found("quill") == ["Bea", "Zork", "data/news.md"]


def test_the_answer_says_what_goes_and_what_stays_to_be_edited(ws):
    res = setp(ws, dry_run=True)
    assert res["dry_run"] is True and "privacy" not in person(ws) and log(ws) == []
    assert res["hides"] == {"events": 4, "records": 2, "organizations": 1, "research_items": 1, "search_log": 2}
    assert res["mentions"]["sure"] == [{"in": "person Bea, notes"}, {"in": "story data/news.md"}]
    assert res["books"] is None
    applied = setp(ws)
    assert applied["hides"] == res["hides"] and applied["mentions"] == res["mentions"]


def test_log_entries_and_side_cards_that_stay_are_listed(ws):
    from engine.core.storage import append_jsonl
    month = ws.store.log_month_path("2026-02")
    whole = {"matches_complete": True}    # so that the sync links nobody by parts of a name
    append_jsonl(month, {**whole, "id": "l_part", "date": "2026-02-01", "text": "Asked about little zork's mill, the Quill mill"})
    append_jsonl(month, {**whole, "id": "l_scan", "date": "2026-02-01", "text": "Read", "coverage": [{"collection": "Quill papers", "pages": "1"}]})
    append_jsonl(month, {**whole, "id": "l_whole", "date": "2026-02-01", "text": "ZORK  QUILL again"})
    append_jsonl(month, {"id": "l_other", "date": "2026-02-01", "text": "Read the estates"})
    append_jsonl(month, {"id": "l_internal", "date": "2026-02-01", "kind": "privacy", "text": "Quill"})
    ws.save(Bea={"side_notes": [{"name": "Mill", "text": "The Quill mill."}, {"name": "Heir", "text": "Went to Z\u00f3rk\nQuill."},
                                {"name": "Linked", "text": "The Quill heir.", "linked": ["Zork"]}, {"name": "Song", "text": "Bea sang."}],
                 "side_text": [{"name": "House", "text": "Little zork lived here.", "anchor_id": "Bea"}]},
            Zork={"side_notes": [{"name": "Own", "text": "Quill quarry"}]})
    res = setp(ws, dry_run=True)
    assert res["hides"]["search_log"] == 3, "the whole name takes its entry out"
    places = {m["in"]: m["words"] for m in res["mentions"]["unsure"]}
    assert places.pop("story data/news.md", None) is None, "the story is sure"
    assert places == {"log entry l_part": ["quill", "zork"], "log entry l_scan": ["quill"],
                      "person Bea, side card Mill": ["quill"], "person Bea, side card House": ["zork"]}
    assert [m["in"] for m in res["mentions"]["sure"]] == ["story data/news.md"]


@pytest.mark.parametrize("extra", [
    {"side_notes": 7}, {"side_notes": "Quill"}, {"side_text": {"name": "Quill"}}, {"side_notes": [7, None, "Quill", {"name": 5, "text": None}]},
    {"side_notes": [{"text": "Quill", "linked": 7, "records": "x", "matches": ["Zork"], "anchor_id": {}}]}])
def test_damaged_side_cards_of_someone_else_do_not_stop_the_mark(ws, extra):
    ws.save(Bea=extra)
    assert setp(ws, dry_run=True)["dry_run"] is True
    assert setp(ws)["privacy"] == "restricted" and person(ws)["privacy"] == "restricted"


def test_a_log_entry_is_listed_for_its_id_and_its_volume_too(ws):
    from engine.core.storage import append_jsonl, write_json_atomic
    write_json_atomic(ws.store.volumes_path(), {"v": {"title": "Register", "archive": "Archive"}, "quill-register": {"title": "Papers"}})
    month = ws.store.log_month_path("2026-02")
    append_jsonl(month, {"id": "l_volume", "date": "2026-02-01", "text": "Read", "volume_id": "quill-register", "matches_complete": True})
    append_jsonl(month, {"id": "quill-7", "date": "2026-02-01", "text": "Read", "matches_complete": True})
    ws.save()
    places = {m["in"]: m["words"] for m in setp(ws, dry_run=True)["mentions"]["unsure"]}
    assert places["log entry l_volume"] == places["log entry quill-7"] == ["quill"]


def test_parts_of_the_name_are_unsure(ws):
    news = Path(ws.store.data_dir) / "news.md"
    news.write_text("# News\n\n- The Quill family and little Zork moved.\n", encoding="utf-8")
    ws.save(Bea={"notes": "Zork alone"})
    mentions = setp(ws, dry_run=True)["mentions"]
    assert mentions["sure"] == []
    assert mentions["unsure"] == [{"in": "story data/news.md", "words": ["quill", "zork"]}, {"in": "person Bea, notes", "words": ["zork"]}]


def test_the_books_are_named_when_there_are_any(ws):
    books = Path(ws.db).parent / "books"
    books.mkdir()
    (books / "catalog.json").write_text(json.dumps({"guard": {"people": ["Zork"], "living": []}}), encoding="utf-8")
    assert "until the next build" in setp(ws, dry_run=True)["books"]
    (books / "catalog.json").write_text(json.dumps({"guard": {"people": ["Bea"], "living": []}}), encoding="utf-8")
    assert setp(ws, dry_run=True)["books"] is None


def test_the_trace_in_the_log_is_not_public_and_names_nobody(ws):
    setp(ws, reason="Asked by a cousin")
    row, = log(ws)
    assert row["persons"] == [] and row["person_ids"] == ["Zork"] and "Quill" not in row["text"] and "Asked by a cousin" in row["text"]
    setp(ws, "default")
    with closing(sqlite3.connect(ws.db)) as con:
        assert con.execute("SELECT count(*) FROM search_log WHERE kind = 'privacy'").fetchone()[0] == 2
        assert con.execute("SELECT count(*) FROM visitor_fts WHERE entity_type = 'log' AND visitor_fts MATCH 'cousin'").fetchone()[0] == 0


def test_a_second_time_changes_nothing(ws):
    setp(ws)
    assert setp(ws)["previous"] == "restricted" and len(log(ws)) == 1


def test_wrong_values_are_refused(ws):
    with pytest.raises(ValueError, match="restricted or default"):
        setp(ws, "hidden")
    with pytest.raises(ValueError, match="Unknown person: Nobody"):
        set_person_privacy(str(ws.store.root), "Nobody", "restricted", db_path=ws.db)


def test_command_line_and_batch(ws, capsys):
    root = str(ws.store.root)
    assert main(["--root", root, "person", "privacy", "Zork", "restricted", "--reason", "Asked", "--dry-run"]) == 0
    assert '"dry_run": true' in capsys.readouterr().out and "privacy" not in person(ws)
    assert main(["--root", root, "person", "privacy", "Zork", "restricted"]) == 0
    assert person(ws)["privacy"] == "restricted"
    run_manifest(root, [{"op": "person privacy", "person_id": "Zork", "privacy": "default", "reason": "Lifted"}], db_path=ws.db)
    assert "privacy" not in person(ws) and len(log(ws)) == 2


@pytest.mark.parametrize("keep, drop", [("Bea", "Zork"), ("Zork", "Bea")])
@pytest.mark.parametrize("other", [{}, {"privacy": "default"}])
def test_a_merge_keeps_the_mark_and_the_undo_gives_both_back(ws, keep, drop, other):
    root = str(ws.store.root)
    for path in Path(ws.store.data_dir, "events").rglob("*.json"):  # the two were a couple; that is not what this tests
        path.write_text("{}", encoding="utf-8")
    ws.save(Zork={"privacy": "restricted"}, Bea=other)
    before = person(ws, "Zork"), person(ws, "Bea")
    res = merge_person(root, keep, drop, db_path=ws.db, allow_soft=True)
    assert person(ws, keep)["privacy"] == "restricted"
    undo_merge(root, res["merge_id"], db_path=ws.db, allow_soft=True)
    assert (person(ws, "Zork"), person(ws, "Bea")) == before
