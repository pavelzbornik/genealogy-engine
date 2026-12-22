"""An incremental sync gives the same database as a full rebuild, and works only on what changed."""
import os
import random
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core import db as db_mod
from engine.core import writer
from engine.core.db import connect_db, sync_db
from engine.core.history import _fold, name_index, name_mentions
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from test_engine_bridges import _seed_family

NOTES = {
    "n_jan": "Found Jan Novák in the index",
    "n_karel": "Karlem starým Kmotrem mentioned; also Anna Nová",
    "n_empty": "Nothing about anyone",
    "n_marie": "Marie Dvořáková, then Petr Hájek",
}


def _dump(path):
    con = connect_db(path, read_only=True)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%\\_fts\\_%' ESCAPE '\\' "
            "AND name NOT LIKE 'sqlite_%'")]
        assert {"search_log", "search_log_persons", "search_fts", "visitor_fts", "reasoner_findings"} <= set(tables)
        result = {}
        for table in tables:
            columns = [r[1] for r in con.execute(f"PRAGMA table_info({table})")
                       if (table, r[1]) != ("reasoner_findings", "id")]
            result[table] = sorted(map(repr, map(tuple, con.execute(f"SELECT {', '.join(columns)} FROM {table}"))))
        return result
    finally:
        con.close()


@pytest.fixture
def workspace(tmp_path):
    root, db = _seed_family(tmp_path)
    for lid, text in NOTES.items():
        writer.append_search_log(root, {"id": lid, "text": text, "date": "2000-01-05"}, db)
    writer.append_search_log(root, {"id": "explicit", "text": "Jan Novák", "date": "2000-02-05",
                                    "persons": [{"id": "I2", "role": "mentioned", "how": "name"}]}, db)
    writer.append_search_log(root, {"id": "complete", "text": "Jan Novák", "matches_complete": True}, db)
    return root, db


def _same_as_rebuild(root, db):
    assert not sync_db(root, db)["full_rebuild"]
    fresh = os.path.join(root, "fresh.sqlite")
    sync_db(root, fresh, force=True)
    incremental, rebuilt = _dump(db), _dump(fresh)
    for table in rebuilt:
        assert incremental[table] == rebuilt[table], table


def _links(db, how="name"):
    con = connect_db(db, read_only=True)
    try:
        return {tuple(r) for r in con.execute("SELECT log_id, person_id FROM search_log_persons WHERE how=?", (how,))}
    finally:
        con.close()


def _person(root, pid, full_name):
    store = CanonicalStore(root)
    path = store.person_shard_path(pid)
    person = read_json(path, {}).get(pid) or {"id": pid, "slug": pid.lower(), "sex": "U", "living_override": False}
    store.upsert_sharded_dict(path, {pid: dict(person, full_name=full_name)})


def _drop_log(root, lid):
    path = Path(CanonicalStore(root).log_month_path("2000-01"))
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if f'"{lid}"' not in line]
    assert len(kept) == len(lines) - 1
    path.write_text("".join(kept), encoding="utf-8", newline="\n")


def test_incremental_equals_rebuild(workspace):
    root, db = workspace
    assert {("n_jan", "I2"), ("n_karel", "I4"), ("n_karel", "I3"), ("explicit", "I2")} <= _links(db)
    _same_as_rebuild(root, db)

    writer.append_search_log(root, {"id": "later", "text": "Anna Nová and Karel Kmotr", "date": "2000-01-09"}, db)
    assert {("later", "I3"), ("later", "I4")} <= _links(db)
    _same_as_rebuild(root, db)

    _person(root, "I9", "Marie Dvořáková")
    sync_db(root, db)
    assert ("n_marie", "I9") in _links(db)
    _same_as_rebuild(root, db)

    _person(root, "I9", "Petr Hájek")
    _person(root, "I2", "Matouš Bouda")
    sync_db(root, db)
    assert ("n_marie", "I9") in _links(db) and ("n_jan", "I2") not in _links(db)
    assert ("explicit", "I2") in _links(db)
    _same_as_rebuild(root, db)

    path = CanonicalStore(root).person_shard_path("I9")
    write_json_atomic(path, {k: v for k, v in read_json(path, {}).items() if k != "I9"})
    sync_db(root, db)
    assert ("n_marie", "I9") not in _links(db)
    _same_as_rebuild(root, db)

    _drop_log(root, "n_karel")
    sync_db(root, db)
    assert not any(lid == "n_karel" for lid, _ in _links(db))
    _same_as_rebuild(root, db)


def test_correction_cancel_and_deleted_month_equal_rebuild(workspace):
    root, db = workspace
    writer.change_search_log(root, "n_jan", {"text": "Karel Kmotr instead"}, reason="Misread", db_path=db)
    assert ("n_jan", "I4") in _links(db) and ("n_jan", "I2") not in _links(db)
    _same_as_rebuild(root, db)
    writer.change_search_log(root, "n_karel", None, reason="Duplicate", db_path=db)
    _same_as_rebuild(root, db)
    os.unlink(CanonicalStore(root).log_month_path("2000-02"))
    _same_as_rebuild(root, db)


def test_only_changed_entries_are_scanned_and_written(workspace, monkeypatch):
    root, db = workspace
    scanned, written, indexed = [], [], []

    def spy(name, seen, pick):
        real = getattr(db_mod, name)

        def wrapper(*args):
            args = [list(a) if name == "name_index" else a for a in args]
            seen.append(pick(args))
            return real(*args)
        monkeypatch.setattr(db_mod, name, wrapper)

    spy("name_mentions", scanned, lambda args: args[0])
    spy("_insert_log", written, lambda args: args[1][0])
    spy("name_index", indexed, lambda args: sorted(pid for pid, _ in args[0]))

    writer.append_search_log(root, {"id": "later", "text": "Anna Nová", "date": "2000-01-09"}, db)
    assert scanned == ["Anna Nová"] and written == ["later"]

    # A person edit that keeps the name leaves the log alone.
    del scanned[:], written[:], indexed[:]
    path = CanonicalStore(root).person_shard_path("I2")
    people = read_json(path, {})
    people["I2"]["notes"] = "Miller"
    write_json_atomic(path, people)
    sync_db(root, db)
    assert not scanned and not written and not indexed

    # A new name is the only one the old entries are matched against.
    _person(root, "I9", "Marie Dvořáková")
    sync_db(root, db)
    assert not written and indexed[0] == ["I9"]
    assert scanned.count(NOTES["n_marie"]) == 2 and scanned.count(NOTES["n_empty"]) == 1


def test_log_order_in_reports_does_not_depend_on_sync_history(workspace):
    from engine.core.reports import volume_report

    root, db = workspace
    writer.append_search_log(root, {"id": "march", "volume_id": "v1", "date": "2000-03-01"}, db)
    writer.append_search_log(root, {"id": "january", "volume_id": "v1", "date": "2000-01-20"}, db)
    con = connect_db(db, read_only=True)
    try:
        assert [log["id"] for log in volume_report(con, "v1")[0]["history"]] == ["january", "march"]
    finally:
        con.close()


def _pattern_mentions(text, persons):
    """The rule written as one pattern per person, slow but plain."""
    def stem(word):
        word = re.sub(r"ov[aá]$", "", _fold(word))
        if len(word) > 3 and word[-1] in "aeiouy":
            word = word[:-1]
        if len(word) >= 4 and re.search(r"[^aeiouy]e[kclnr]$", word):
            return word[:-2] + "e?" + word[-1]
        return word

    found = set()
    for pid, name in persons:
        words = re.findall(r"[^\W\d_]+", re.sub(r"\(.*?\)", "", name))
        surnames = [s for s in words[-1:] + re.findall(r"\(([^\W\d_]{4,})\)", name) if len(s) >= 4]
        if len(words) > 1 and surnames and len(stem(words[0])) > 1:
            pattern = r"\b{}\w*\s+(?:\w+\s+)?(?:{})\w*".format(stem(words[0]), "|".join(map(stem, surnames)))
            if re.search(pattern, _fold(text)):
                found.add(pid)
    return found


def test_name_mentions_match_the_pattern_rule():
    rng = random.Random(7)
    given = ["Jan", "Jana", "Karel", "Pavel", "Eva", "Jo", "J", "Ová", "Marek", "Anna Marie", "Václav"]
    surnames = ["Novák", "Nováková", "Nová", "Kmotr", "Hájek", "Háj", "Dvořák", "Bouda (Hájková)", "Pavel", "Žižka"]
    persons = [(f"{g}/{s}", f"{g} {s}") for g in given for s in surnames] + [("one", "Jan"), ("none", "")]
    index = name_index(persons)
    words = given + surnames + ["Karla", "Pavlem", "Hájka", "Novákem", "Markovi", "starý", "z", "12", "Janovi", "a_b"]
    hits = 0
    for _ in range(1500):
        text = "".join(rng.choice(words) + rng.choice([" ", " ", " ", "\n", "  ", "\u00a0", ", ", ". ", "-"])
                       for _ in range(rng.randint(1, 7)))
        expected = _pattern_mentions(text, persons)
        assert name_mentions(text, index) == expected, text
        hits += bool(expected)
    assert hits > 300
