"""A book set after person merges: the guard follows an old id, and Python and the site decide the same way."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]
from engine.core import book_library as library  # noqa: E402
from engine.core.db import connect_db, sync_db  # noqa: E402
from engine.core.merge import merge_person, rename_person  # noqa: E402
from engine.core.merge_undo import undo_merge  # noqa: E402
from engine.core.storage import CanonicalStore, write_json_atomic  # noqa: E402

SITE = ROOT / "engine" / "web" / "src" / "lib" / "bookLibrary.ts"
NODE = """
const { catalog } = await import(process.argv[1]);
console.log(catalog(process.argv[2], process.argv[3]).length);
"""
JPEG = b"\xff\xd8\xff\xd9"


class Workspace:
    """Dead people A, B, C and D, living people L and M. A and L stand on the printed scan r1, B in the record r2."""

    def __init__(self, root: Path):
        self.root, self.db = root, root / "work" / "engine.sqlite"
        self.people = {pid: {"id": pid, "full_name": f"Person {pid}", "sex": "U", "living_override": pid in "LM"}
                       for pid in "ABCDLM"}
        write_json_atomic(str(root / "project.json"), {
            "schema_version": 1, "id": "t", "name": "T", "locale": "en", "adapters": [], "root_person_id": "A",
            "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100}})
        write_json_atomic(str(root / "data" / "records" / "r.json"), {
            rid: {"id": rid, "title": rid, "volume_id": "v"} for rid in ("r1", "r2")})
        write_json_atomic(str(root / "data" / "volumes.json"), {
            "v": {"id": "v", "title": "Register", "portal": "archive", "url": "https://archive.example.org/v"}})
        write_json_atomic(str(root / "data" / "legacy_record_links.json"), [
            {"person_id": pid, "record_id": rid} for pid, rid in (("A", "r1"), ("L", "r1"), ("B", "r2"))])
        (root / "crops").mkdir()
        (root / "crops" / "r1.jpg").write_bytes(JPEG)
        self.save()

    def save(self, **changes):
        """Change people by id (None removes one) and sync."""
        store = CanonicalStore(str(self.root))
        saved = [json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "data" / "persons").glob("*.json")]
        if saved:
            self.people = {pid: person for shard in saved for pid, person in shard.items()}
        shards = {store.person_shard_path(pid): {} for pid in [*self.people, *changes]}
        for pid, fields in changes.items():
            if fields is None:
                del self.people[pid]
            else:
                self.people[pid] = {**self.people.get(pid, {"id": pid, "full_name": pid, "living_override": False}), **fields}
        for pid, person in self.people.items():
            shards[store.person_shard_path(pid)][pid] = person
        for path, shard in shards.items():
            write_json_atomic(path, shard)
        sync_db(str(self.root), db_path=str(self.db))

    def merge(self, keep, drop):
        return merge_person(str(self.root), keep, drop, db_path=str(self.db), allow_soft=True)["merge_id"]

    def rename(self, old, new):
        rename_person(str(self.root), old, new, db_path=str(self.db))

    def undo(self, merge_id):
        undo_merge(str(self.root), merge_id, db_path=str(self.db), allow_soft=True)

    def sql(self, *statements):
        with closing(sqlite3.connect(self.db)) as con:
            for statement in statements:
                con.execute(statement)
            con.commit()

    def build(self):
        """A set made from the current state. Every new set must be allowed right away."""
        with closing(connect_db(str(self.db), read_only=True)) as con:
            self.guard = library.build_guard(con, str(self.root), [str(self.root / "crops" / "r1.jpg")])
        assert self.guard["records"] == ["r1", "r2"]
        assert self.shown()

    def shown(self):
        with closing(connect_db(str(self.db), read_only=True)) as con:
            python = library.guard_problem(con, str(self.root), self.guard) is None
        if shutil.which("node"):
            books = self.db.parent / "books"
            books.mkdir(exist_ok=True)
            (books / "catalog.json").write_text(json.dumps({
                "id": "a" * 32, "volumes": [{"slug": None, "edition": "general", "file": "0.pdf", "images": []}],
                "guard": self.guard}), encoding="utf-8")
            res = subprocess.run(["node", "--input-type=module", "-e", NODE, SITE.as_uri(), str(self.db), str(self.root)],
                                 capture_output=True, text=True, timeout=30,
                                 # Compiled once for each test. The first call has nothing to reuse.
                                 env={**os.environ, "NODE_COMPILE_CACHE": str(self.db.parent / "node-cache")})
            assert res.returncode == 0, res.stderr
            assert "hidden:" not in res.stderr or not python, res.stderr
            assert (res.stdout.strip() == "1") == python, f"site and engine disagree, engine shows: {python}"
        return python


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path)


def test_a_person_merged_into_a_visible_one_keeps_the_books(ws):
    ws.build()
    ws.merge("A", "B")
    assert ws.shown()


def test_a_person_merged_into_a_living_one_hides_the_books(ws):
    ws.build()
    ws.save(B={"living_override": None})
    ws.merge("L", "B")
    assert not ws.shown()


def test_a_person_merged_into_a_private_one_hides_the_books(ws):
    ws.save(C={"privacy": "private"})
    ws.build()
    ws.merge("C", "D")
    assert not ws.shown()


def test_a_private_person_merged_into_a_visible_one_hides_the_books(ws):
    ws.save(C={"privacy": "private"})
    ws.build()
    ws.merge("D", "C")
    assert not ws.shown()


def test_a_merged_person_who_becomes_private_or_living_later_hides_the_books(ws):
    ws.build()
    ws.merge("A", "B")
    ws.save(A={"privacy": "private"})
    assert not ws.shown()
    ws.save(A={"privacy": "default", "living_override": True})
    assert not ws.shown()
    ws.save(A={"living_override": False})
    assert ws.shown()


def test_a_chain_of_merges_and_renames_is_followed(ws):
    ws.build()
    ws.merge("B", "A")
    ws.merge("C", "B")
    ws.rename("C", "E")
    assert ws.shown()
    ws.save(E={"living_override": True})
    assert not ws.shown()


def test_a_chain_through_the_table_is_followed_unless_it_is_broken_or_circular(ws):
    ws.build()
    ws.sql("DELETE FROM persons WHERE id IN ('B', 'C')",
           "INSERT INTO person_legacy_ids VALUES ('B', 'C', 'p'), ('C', 'D', 'p')")
    assert ws.shown()
    ws.sql("DELETE FROM person_legacy_ids WHERE legacy_id='C'")
    assert not ws.shown()
    ws.sql("INSERT INTO person_legacy_ids VALUES ('C', 'B', 'p')")
    assert not ws.shown()
    ws.sql("DELETE FROM person_legacy_ids", "INSERT INTO person_legacy_ids VALUES ('B', 'B', 'p'), ('C', 'D', 'p')")
    assert not ws.shown()


def test_an_old_id_with_two_targets_hides_the_books(ws):
    ws.build()
    ws.merge("A", "B")
    ws.save(C={"legacy_ids": ["B"]})
    assert not ws.shown()
    ws.save(C={"legacy_ids": []})
    assert ws.shown()


def test_an_old_id_that_is_also_a_person_hides_the_books(ws):
    ws.build()
    ws.save(C={"legacy_ids": ["B"]})
    assert not ws.shown()


def test_a_removed_person_still_hides_the_books(ws):
    ws.build()
    ws.save(D=None)
    assert not ws.shown()


def test_a_removed_person_whose_id_was_an_old_id_before_hides_the_books(ws):
    # The old id is no sign of a merge here: it was there when D still existed.
    ws.save(C={"legacy_ids": ["D"]})
    ws.build()
    ws.save(D=None)
    assert not ws.shown()


def test_an_undone_merge_is_judged_by_the_restored_person(ws):
    ws.build()
    merge_id = ws.merge("A", "B")
    ws.undo(merge_id)
    assert ws.shown()
    ws.save(B={"living_override": True})
    assert not ws.shown()


def test_a_set_built_after_a_merge_hides_when_the_undo_brings_back_someone_living(ws):
    ws.save(D={"living_override": None})
    merge_id = ws.merge("D", "M")  # M stands on no scan or record
    ws.save(D={"living_override": False})
    ws.build()
    ws.save(D={"living_override": True})
    ws.undo(merge_id)
    ws.save(D={"living_override": False})
    assert not ws.shown()


def test_a_set_built_after_a_merge_hides_when_the_undo_brings_back_a_private_event(ws):
    merge_id = ws.merge("A", "B")
    ws.build()
    ws.undo(merge_id)
    assert ws.shown()
    ws.save(B={"restricted_events": ["birth"]})
    assert not ws.shown()


def test_an_old_whole_file_record_changes_nothing(ws):
    ws.build()
    merge_id = ws.merge("A", "B")
    write_json_atomic(str(ws.root / "data" / "merges" / f"{merge_id}.json"),
                      {"keep_id": "A", "drop_id": "B", "reason": "", "files": [], "before": {}})
    assert ws.shown()


@pytest.mark.parametrize("keep, drop", [("A", "B"), ("B", "A")])
def test_a_private_event_that_comes_with_a_merge_hides_the_books(ws, keep, drop):
    ws.save(B={"restricted_events": ["birth"]})
    ws.build()
    assert ws.guard["restricted_events"] == {"B": ["birth"]}
    ws.merge(keep, drop)
    assert not ws.shown()  # known for B, but the set prints A's birth


def test_a_private_event_known_for_both_does_not_hide_the_books(ws):
    ws.save(A={"restricted_events": ["birth"]}, B={"restricted_events": ["birth"]})
    ws.build()
    ws.merge("A", "B")
    assert ws.shown()


def test_a_renamed_person_keeps_the_books(ws):
    ws.build()
    ws.rename("B", "E")
    assert ws.shown()
    ws.save(E=None)
    assert not ws.shown()


def test_a_living_person_merged_into_a_living_one_keeps_the_books(ws):
    ws.build()
    assert ws.guard["images"][0]["withheld"] == ["L"]
    ws.merge("M", "L")  # M now stands on the scan, where L was
    assert ws.shown()


@pytest.mark.parametrize("old_set", [False, True])
@pytest.mark.parametrize("pid", ["L", "M"])  # L stands on a printed scan, M nowhere
def test_a_removed_or_hidden_living_person_hides_the_books(ws, pid, old_set):
    ws.build()
    if old_set:
        ws.guard["version"] = 1
        assert not ws.shown()
        ws.build()
    ws.save(**{pid: {"privacy": "private"}})
    assert not ws.shown()
    ws.save(**{pid: {"privacy": "default"}})
    assert ws.shown()
    if pid == "L":
        write_json_atomic(str(ws.root / "data" / "legacy_record_links.json"), [{"person_id": "A", "record_id": "r1"}])
    ws.save(**{pid: None})
    assert not ws.shown()


def test_a_living_person_merged_into_a_visible_one_keeps_the_books(ws):
    ws.build()
    ws.save(M={"living_override": None})
    ws.merge("D", "M")
    assert ws.shown()
    ws.save(D=None)
    assert not ws.shown()


def test_a_living_person_merged_into_a_living_one_who_is_then_removed_hides_the_books(ws):
    ws.save(N={"living_override": True})
    ws.build()
    ws.merge("N", "M")
    assert ws.shown()
    ws.save(N=None)
    assert not ws.shown()


def test_a_living_person_merged_into_a_private_one_hides_the_books(ws):
    ws.save(M={"privacy": "private"})
    ws.build()
    ws.merge("M", "L")
    assert not ws.shown()


def test_a_living_person_who_gets_a_private_event_by_a_merge_hides_the_books(ws):
    ws.save(M={"restricted_events": ["birth"]})
    ws.build()
    ws.merge("M", "L")
    assert not ws.shown()


def test_a_living_person_with_an_unclear_old_id_hides_the_books(ws):
    ws.build()
    ws.merge("M", "L")
    ws.save(C={"legacy_ids": ["L"]})
    assert not ws.shown()


def test_another_living_person_on_the_scan_still_hides_the_books(ws):
    ws.build()
    ws.merge("M", "L")
    ws.save(N={"living_override": True})
    ws.sql("INSERT INTO person_records(person_id, record_id, via) VALUES ('N', 'r1', 'x')")
    assert not ws.shown()


def test_a_set_without_merge_history_is_not_safe_to_serve(ws):
    ws.build()
    del ws.guard["old_ids"], ws.guard["unclear_ids"]
    assert not ws.shown()
    ws.merge("A", "B")
    assert not ws.shown()


UNCLEAR = [
    {"A": {"legacy_ids": ["X1"]}, "C": {"legacy_ids": ["X1"]}},  # an old id of two people
    {"A": {"legacy_ids": ["X1"]}, "L": {"legacy_ids": ["X1"]}},  # one of them living
    {"A": {"legacy_ids": ["X1"]}, "C": {"legacy_ids": ["X1"], "privacy": "private"}},
    {"C": {"legacy_ids": ["A"]}},  # an old id that is also a person
    {"C": {"legacy_ids": ["L"]}},
]


@pytest.mark.parametrize("unclear", UNCLEAR)
def test_unclear_old_ids_elsewhere_do_not_switch_off_the_check_of_an_undone_merge(ws, unclear):
    ws.save(**unclear)
    merge_id = ws.merge("D", "B")
    ws.build()
    ws.undo(merge_id)
    assert ws.shown()
    ws.save(B={"living_override": True})
    assert not ws.shown()


def test_an_old_id_of_two_people_that_becomes_a_living_person_hides_the_books(ws):
    ws.save(A={"legacy_ids": ["X1"]}, C={"legacy_ids": ["X1"]})
    ws.build()
    ws.save(A={"legacy_ids": []}, C={"legacy_ids": []}, X1={"living_override": True})
    assert not ws.shown()


def test_an_undone_merge_gives_the_page_name_back(ws):
    ws.save(A={"slug": "person-a"}, B={"slug": "person-b"})
    merge_id = ws.merge("A", "B")
    ws.build()
    assert ws.guard["old_ids"] == {"A": ["B", "person-b"]}
    ws.undo(merge_id)
    assert ws.shown()
    ws.save(B={"privacy": "private"})
    assert not ws.shown()


def test_an_undone_merge_repeated_with_someone_else_is_judged_by_them(ws):
    merge_id = ws.merge("A", "B")
    ws.build()
    ws.undo(merge_id)
    ws.merge("C", "B")
    assert ws.shown()
    ws.save(C={"living_override": True})
    assert not ws.shown()


def test_an_undone_merge_whose_person_is_then_removed_hides_the_books(ws):
    merge_id = ws.merge("A", "B")
    ws.build()
    ws.undo(merge_id)
    ws.save(B=None)
    assert not ws.shown()


def test_an_old_id_that_gets_a_second_owner_hides_the_books(ws):
    ws.merge("A", "B")
    ws.build()
    ws.save(C={"legacy_ids": ["B"]})
    assert not ws.shown()


@pytest.mark.parametrize("bad", [None, 7, [], {"A": "B"}, {"A": [1]}])
def test_damaged_old_ids_hide_the_books(ws, bad):
    ws.build()
    ws.guard["old_ids"] = bad
    assert not ws.shown()


@pytest.mark.parametrize("bad", [None, 7, {}, [1]])
def test_damaged_unclear_ids_hide_the_books(ws, bad):
    ws.build()
    ws.guard["unclear_ids"] = bad
    assert not ws.shown()
    del ws.guard["unclear_ids"]
    assert not ws.shown()


def test_a_living_person_who_gets_a_private_event_hides_the_books(ws):
    """A poster for the family prints the birth years of living people."""
    ws.save(M={"restricted_events": ["burial"]})
    ws.build()
    assert ws.guard["living_events"] == {"M": ["burial"]}
    ws.save(L={"notes": "longer"})
    assert ws.shown()
    ws.save(L={"restricted_events": ["birth"]})
    assert not ws.shown()
    ws.save(L={"restricted_events": []}, M={"restricted_events": ["burial", "birth"]})
    assert not ws.shown()


def test_a_set_missing_living_event_permissions_hides_the_books(ws):
    ws.build()
    del ws.guard["living_events"]
    assert not ws.shown()
    ws.save(L={"restricted_events": ["birth"]})
    assert not ws.shown()


@pytest.mark.parametrize("broken", [7, None, [], {"L": "birth"}])
def test_a_damaged_list_of_living_events_hides_the_books(ws, broken):
    ws.build()
    ws.guard["living_events"] = broken
    assert not ws.shown()
