"""The coverage worklist in a fresh Git worktree, its speed-ups, the grouping by archive and the row keys."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import build_parser, main
from engine.core import coverage as cov_mod
from engine.core.calendars import parse_date
from engine.core.coverage import (ROW_KEYS, PlaceCatalogue, build_coverage, diff_coverage, filter_coverage_queue,
                                  read_snapshots, worklist_rows)
from engine.core.coverage_archives import group_by_archive, place_archives, portal_archive
from engine.core.db import connect_db, sync_db
from engine.core.layout import main_checkout
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

from test_engine_bridges import _seed_family

READ = {"sources": {"FS-222": {}}}


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
                    "-c", "protocol.file.allow=always", "-c", "core.hooksPath=/dev/null", *args],
                   cwd=str(cwd), env=env, check=True, capture_output=True)


def _snapshot(root, data=READ, name="snapshot-1.json"):
    path = Path(root) / "pracovni" / "fs_sync" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _repo(tmp_path, sub=""):
    """A committed workspace (in the subfolder `sub` of its repository) with an ignored work folder."""
    repo = tmp_path / "main"
    ws = repo / sub if sub else repo
    ws.mkdir(parents=True)
    _seed_family(ws)
    (repo / ".gitignore").write_text("pracovni/\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "workspace")
    return repo, ws


def _worktree(repo, tmp_path):
    _git(repo, "worktree", "add", "-q", "-b", "topic", str(tmp_path / "wt"))
    return tmp_path / "wt"


def _run(capsys, root, *args):
    capsys.readouterr()
    assert main(["--root", str(root), "coverage", *args]) == 0
    return capsys.readouterr()


def _files(folder):
    return {str(p): p.stat().st_mtime_ns for p in Path(folder).rglob("*")}


def _jan(payload):
    return next(r for r in payload["queue"] if r["person_id"] == "I2")


# ---- snapshots in a worktree ----

@pytest.mark.parametrize("sub", ["", "tree"])
def test_fresh_worktree_reads_the_main_checkouts_snapshots(tmp_path, capsys, sub):
    repo, ws = _repo(tmp_path, sub)
    folder = _snapshot(ws).parent
    wt = _worktree(repo, tmp_path) / sub
    before = _files(ws)
    out = _run(capsys, wt, "--json")
    payload = json.loads(out.out)
    assert 2 not in [k for k, _ in _jan(payload)["kroky"]]
    assert payload["snapshots"] == {"step_2": "known", "from": "main checkout", "files": 1}
    assert str(folder) in out.err
    assert _files(ws) == before and not (wt / "pracovni" / "fs_sync").exists()     # read only, never copied


def test_a_worktrees_own_snapshots_are_merged_with_the_main_checkouts(tmp_path, capsys):
    repo, ws = _repo(tmp_path)
    folder = _snapshot(ws, {"sources": {"FS-222": {}}, "myheritage": {"FS-1": {}}}).parent
    wt = _worktree(repo, tmp_path)
    own = _snapshot(wt, {"sources": {"FS-9": {}}, "myheritage": {"FS-222": {}}}, "snapshot-2.json").parent
    before = _files(ws)
    out = _run(capsys, wt, "--json")
    payload = json.loads(out.out)
    assert 2 not in [k for k, _ in _jan(payload)["kroky"]]      # sources from one folder, MyHeritage from the other
    assert payload["snapshots"] == {"step_2": "known", "from": "workspace and main checkout", "files": 2}
    assert str(folder) in out.err and str(own) in out.err
    assert _files(ws) == before


def test_linked_and_copied_snapshots_count_once(tmp_path, capsys):
    repo, ws = _repo(tmp_path)
    one, two = _snapshot(ws), _snapshot(ws, {"sources": {"B": {}}}, "snapshot-2.json")
    wt = _worktree(repo, tmp_path)
    own = wt / "pracovni" / "fs_sync"
    own.mkdir(parents=True)
    (own / one.name).symlink_to(one)
    (own / two.name).write_bytes(two.read_bytes())
    for _ in range(2):                                          # read, then cached
        assert json.loads(_run(capsys, wt, "--json").out)["snapshots"]["files"] == 2
    (own / two.name).write_text(json.dumps({"sources": {"C": {}}}), encoding="utf-8")      # same name and size
    assert two.stat().st_size == (own / two.name).stat().st_size
    assert json.loads(_run(capsys, wt, "--json").out)["snapshots"]["files"] == 3


def test_merge_order_and_file_times_do_not_matter(tmp_path):
    """An ID is read when any snapshot has it, so neither captured_at nor a copy's fresh mtime can change that."""
    old = _snapshot(tmp_path / "a", {"captured_at": "2026-01-01T00:00:00Z", "sources": {"A": [1]}, "myheritage": {"A": {}}})
    new = _snapshot(tmp_path / "b", {"captured_at": "2026-02-01T00:00:00Z", "sources": {"A": [], "B": []}})
    os.utime(old, (2_000_000_000, 2_000_000_000))
    want = {"sources": {"A", "B"}, "record_matches_read": set(), "myheritage": {"A"}}
    assert read_snapshots([str(old), str(new)])[0] == read_snapshots([str(new), str(old)])[0] == want


def test_snapshots_option_wins_over_the_main_checkout(tmp_path, capsys):
    repo, ws = _repo(tmp_path)
    _snapshot(ws)
    wt = _worktree(repo, tmp_path)
    (wt / "own.json").write_text(json.dumps({"sources": {"FS-9": {}}}), encoding="utf-8")
    payload = json.loads(_run(capsys, wt, "--json", "--snapshots", "own.json").out)
    assert _jan(payload)["krok"] == 2
    assert payload["snapshots"] == {"step_2": "known", "from": "--snapshots", "files": 1}
    payload = json.loads(_run(capsys, wt, "--json", "--snapshots", "none-*.json").out)
    assert payload["snapshots"]["step_2"] == "unknown"


def test_main_checkout_of_a_submodule_worktree(tmp_path):
    repo, _ = _repo(tmp_path)
    outer = tmp_path / "outer"
    outer.mkdir()
    _git(outer, "init", "-q")
    _git(outer, "submodule", "add", "-q", str(repo), "family")
    _git(outer / "family", "worktree", "add", "-q", "-b", "topic", str(tmp_path / "subwt"))
    assert os.path.samefile(main_checkout(tmp_path / "subwt"), outer / "family")
    assert main_checkout(outer / "family") is None


def test_main_checkout_ignores_a_hooks_git_environment(tmp_path, monkeypatch):
    repo, _ = _repo(tmp_path)
    wt = _worktree(repo, tmp_path)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert os.path.samefile(main_checkout(wt), repo)


def test_main_checkout_without_git_or_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert main_checkout(tmp_path) is None
    repo, _ = _repo(tmp_path)
    assert main_checkout(repo) is None                       # the main checkout itself
    wt = _worktree(repo, tmp_path)

    def no_git(*a, **k):
        raise FileNotFoundError("git")
    monkeypatch.setattr(subprocess, "run", no_git)
    assert main_checkout(wt) is None


def test_main_checkout_of_a_bare_repository_is_none(tmp_path):
    repo, _ = _repo(tmp_path)
    _git(tmp_path, "clone", "-q", "--bare", str(repo), str(tmp_path / "bare.git"))
    _git(tmp_path / "bare.git", "worktree", "add", "-q", "-b", "topic", str(tmp_path / "wt"))
    assert main_checkout(tmp_path / "wt") is None


# ---- no snapshot anywhere ----

def test_without_snapshots_every_output_says_step_two_is_unknown(tmp_path, capsys):
    root, _ = _seed_family(tmp_path)
    out = _run(capsys, root, "--json")
    payload = json.loads(out.out)
    assert payload["snapshots"] == {"step_2": "unknown", "from": None, "files": 0}
    assert payload["summary"]["by_step"]["2"] is None
    assert "step 2 is unknown" in out.err
    for args in (["--markdown"], ["--by", "archive"], ["--by", "archive", "--markdown"]):
        assert "step 2 is unknown" in _run(capsys, root, *args).out.lower(), args
    assert json.loads(_run(capsys, root, "--by", "archive", "--json").out)["snapshots"]["step_2"] == "unknown"


def _person(**values):
    return dict({"name": "Anna", "gid": "I1", "fs": "FS-1", "birth": ["", ""], "death": ["", ""], "resi": ["", ""],
                 "parents": [], "children": [], "spouses": [], "records": []}, **values)


def test_unread_step_two_does_not_hide_the_later_steps():
    p = _person(by=1899, birth=["1899", "Horní Lhota"])
    row = worklist_rows({"I1": p}, [], None, {})[0]
    assert [k for k, _ in row["kroky"]] == [2, 3]
    assert row["krok"] == 3 and "1900" in row["popis"]


def test_diff_does_not_count_an_unknown_step_two_as_done():
    p = {"I1": _person()}
    before, after = worklist_rows(p, [], None, {}), worklist_rows(p, [], {"sources": {"FS-1": {}}}, {})
    assert diff_coverage(before, after)["splnene_kroky"] == []
    unread = worklist_rows(p, [], {"sources": {}}, {})
    assert len(diff_coverage(unread, after)["splnene_kroky"]) == 1


# ---- speed ----

def test_snapshot_cache_reads_only_new_files_and_follows_every_change(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    one = _snapshot(root, {"sources": {"A": {"x": 1}}, "myheritage": {}})
    two = _snapshot(root, {"sources": {"B": {}}, "record_matches_read": {"A": 1}}, "snapshot-2.json")
    cache = tmp_path / "cache.json"
    opened = []
    real = cov_mod._snapshot_ids
    monkeypatch.setattr(cov_mod, "_snapshot_ids", lambda path, seen=(): opened.append(os.path.basename(path)) or real(path, seen))

    def read(*paths):
        opened.clear()
        got, count = read_snapshots([str(p) for p in paths], str(cache))
        assert (got, count) == read_snapshots([str(p) for p in paths], None)      # always equal to an uncached read
        del opened[len(opened) - len(paths):]
        return got, sorted(opened)

    got, files = read(one, two)
    assert got["sources"] == {"A", "B"} and got["record_matches_read"] == {"A"}
    assert files == ["snapshot-1.json", "snapshot-2.json"]
    assert read(one, two)[1] == []
    three = _snapshot(root, {"sources": {"C": {}}}, "snapshot-3.json")
    assert read(one, two, three)[1] == ["snapshot-3.json"]
    stat = two.stat()
    two.write_text(json.dumps({"sources": {"D": {}}, "record_matches_read": {"A": 1}}), encoding="utf-8")
    os.utime(two, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))           # same size, new mtime
    assert read(one, two, three)[0]["sources"] == {"A", "C", "D"}
    two.unlink()                                                         # a removed file takes its IDs along
    got, _ = read(one, three)
    assert got["sources"] == {"A", "C"} and got["record_matches_read"] == set()
    cache.write_text("{broken", encoding="utf-8")
    assert read(one, three)[0]["sources"] == {"A", "C"}
    cache.write_text('{"version": 2, "files": [], "ids": 3}', encoding="utf-8")
    assert read(one, three)[0]["sources"] == {"A", "C"}


def test_snapshot_cache_that_cannot_be_written_is_skipped(tmp_path):
    one = _snapshot(tmp_path / "ws")
    (tmp_path / "file").write_text("", encoding="utf-8")
    assert read_snapshots([str(one)], str(tmp_path / "file" / "cache.json"))[0]["sources"] == {"FS-222"}


def test_the_cache_lives_beside_the_database(tmp_path, capsys):
    root, _ = _seed_family(tmp_path / "ws")
    _snapshot(root)
    before = _files(Path(root) / "pracovni" / "fs_sync")
    db = tmp_path / "elsewhere" / "engine.sqlite"
    assert main(["--root", root, "--db", str(db), "coverage", "--json"]) == 0
    first = capsys.readouterr().out
    assert (db.parent / "coverage-snapshots.json").is_file()
    assert _files(Path(root) / "pracovni" / "fs_sync") == before
    assert main(["--root", root, "--db", str(db), "coverage", "--json"]) == 0
    assert capsys.readouterr().out == first


def test_each_place_text_is_matched_against_the_patterns_once(monkeypatch):
    cat = PlaceCatalogue([{"id": "pl_a", "name": "Upper Hill", "declension_re": "Upper Hill[su]"}])
    calls = []
    real = cov_mod._stems
    monkeypatch.setattr(cov_mod, "_stems", lambda text: calls.append(text) or real(text))
    assert [cat.resolve(t) for t in ("Upper Hillsa 1", "Upper Hillsa 2", "Upper Hillsa 1", "Nowhere", "Nowhere")] == \
        ["pl_a", "pl_a", "pl_a", None, None]
    assert calls.count("Upper Hillsa") == 1 and calls.count("Nowhere") == 1


def test_place_option_repeats(tmp_path, capsys):
    rows = [{"popis": "a", "kroky": [[3, "census 1900, Upper Hill"]]},
            {"popis": "b", "kroky": [[3, "census 1900, Lower Brook"]]}, {"popis": "c", "kroky": [[1, "x"]]}]
    assert [r["popis"] for r in filter_coverage_queue(rows, place=["upper hill", "Lower Brook"])] == ["a", "b"]
    assert [r["popis"] for r in filter_coverage_queue(rows, place="upper hill")] == ["a"]
    assert build_parser().parse_args(["coverage", "--place", "A", "--place", "B"]).place == ["A", "B"]
    root, _ = _seed_family(tmp_path)
    _snapshot(root)
    events = os.path.join(root, "data", "events", "by-volume", "v1.json")
    data = read_json(events, {})
    data["ev_jan_b"].update(kind="birth", date=parse_date("1895-09-07"))     # born before a census: a place to read
    write_json_atomic(events, data)
    alone = json.loads(_run(capsys, root, "--json", "--place", "Horní Lhota").out)
    both = json.loads(_run(capsys, root, "--json", "--place", "Horní Lhota", "--place", "Nowhere").out)
    assert both["queue"] == alone["queue"] and both["queue"]
    assert both["place_totals"] == {"Horní Lhota": len(alone["queue"]), "Nowhere": 0}
    assert "place_totals" not in alone


# ---- grouping by archive ----

@pytest.mark.parametrize("portal, url, expected", [
    ("Some viewer", "https://digi.ceskearchivy.cz/1", ("soa-trebon", "soa-trebon")),
    ("SOA Třeboň", "", ("soa-trebon", "soa-trebon")),
    ("digi.ceskearchivy.cz", "https://www.familysearch.org/x", ("soa-trebon", "soa-trebon")),
    ("Example", "https://www.example.org/v1", ("example.org", None)),
    ("www.example.org", "", ("example.org", None)),
    ("Town Reading Room", "", ("Town Reading Room", None)),
    ("family", "https://example.org", None),
    ("gedcom", "", None),
    ("matriky-index", "", None),
    ("", "", None),
])
def test_portal_archive_uses_the_source_registry_name(portal, url, expected):
    assert portal_archive(portal, url) == expected


def _archive_workspace(tmp_path):
    """Jan (ancestor 2) in Horní Lhota, Anna (ancestor 3) and Karel in other places."""
    root, db_path = _seed_family(tmp_path)
    store = CanonicalStore(root)
    write_json_atomic(store.volumes_path(), {
        "v1": {"archive": "Example Archive", "title": "Horní Lhota N 1830", "url": "https://digi.ceskearchivy.cz/1"},
        "v2": {"title": "Films", "portal": "familysearch.org"},
        "v3": {"title": "Horní Lhota O 1830", "url": "https://digi.ceskearchivy.cz/2", "place_id": "pl_lhota"},
        "v4": {"title": "Family papers", "portal": "family", "place_id": "pl_region"},
    })
    write_json_atomic(store.places_path(), {
        "pl_lhota": {"name": "Horní Lhota", "country": "CZ", "jurisdictions": [
            {"kind": "parish", "name": "Horní Lhota", "volume_ids": ["v1", "v2"]}]},
        "pl_hamlet": {"name": "Dolní Ves", "country": "CZ", "jurisdictions": [
            {"kind": "parish", "name": "Horní Lhota", "seat_place_id": "pl_lhota"}]},
        "pl_file": {"name": "Malá Ves", "country": "CZ"},
        "pl_file_hamlet": {"name": "Horní Ves", "country": "CZ", "jurisdictions": [
            {"kind": "parish", "name": "Malá Ves", "seat_place_id": "pl_file"}]},
        "pl_region": {"name": "Green Vale", "country": "FR", "departement": "Isère", "region": "Alpes"},
        "pl_country": {"name": "Prairie Town", "country": "US"},
        "pl_none": {"name": "Nowhere"},
    })
    write_json_atomic(os.path.join(root, "data", "fary.json"), {"Malá Ves": {"fara": "X", "portal": "SOA Třeboň"}})
    return root, db_path


def _row(pid, place_id, k=None, place=None):
    return {"person_id": pid, "place_id": place_id, "place": place, "k": k}


def test_archive_comes_from_volumes_then_parish_then_region_and_is_never_guessed(tmp_path):
    root, db_path = _archive_workspace(tmp_path)
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        groups = group_by_archive(con, root, [
            _row("a", "pl_lhota", 9), _row("b", "pl_lhota", 5), _row("c", "pl_hamlet"), _row("d", "pl_file", 12),
            _row("e", "pl_region"), _row("f", "pl_country"), _row("g", "pl_none", 40), _row("h", None, None, "Somewhere"),
            _row("i", None)])
    finally:
        con.close()
    assert [(g["archive"], g["kind"], g["source"], g["people"], g["lowest_ancestor"]) for g in groups] == [
        ("soa-trebon", "archive", "soa-trebon", 4, 5), ("FR, Isère", "region", None, 1, None),
        ("US", "region", None, 1, None), ("unknown", "unknown", None, 3, 40)]
    trebon = groups[0]
    assert trebon["person_ids"] == ["b", "a", "d", "c"]
    assert [(p["name"], p["people"], p["lowest_ancestor"], p["from"], p["other_archives"]) for p in trebon["places"]] == [
        ("Horní Lhota", 2, 5, "volumes", ["familysearch"]), ("Malá Ves", 1, 12, "parish", []),
        ("Dolní Ves", 1, None, "parish", ["familysearch"])]
    assert [(p["place_id"], p["name"]) for p in groups[-1]["places"]] == [
        ("pl_none", "Nowhere"), (None, None), (None, "Somewhere")]


def test_a_village_takes_the_portal_named_for_its_parish_seat(tmp_path):
    root, db_path = _archive_workspace(tmp_path)
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        found = place_archives(con, root)["pl_file_hamlet"]      # the seat has a portal in the parish file, no volumes
    finally:
        con.close()
    assert (found["archive"], found["from"]) == ("soa-trebon", "parish")


def test_by_archive_outputs_and_filters(tmp_path, capsys):
    root, _ = _archive_workspace(tmp_path)
    _snapshot(root)
    full = json.loads(_run(capsys, root, "--json").out)
    data = json.loads(_run(capsys, root, "--by", "archive", "--json").out)
    assert sum(g["people"] for g in data["archives"]) == data["queue_total"] == full["queue_total"]
    assert data["archives"][0]["archive"] == "soa-trebon" and data["archives"][0]["lowest_ancestor"] == 2
    text = _run(capsys, root, "--by", "archive").out
    assert "soa-trebon" in text and "Horní Lhota" in text and "ancestor 2" in text
    assert "shown (--limit)" not in text and "1 shown (--limit)" in _run(capsys, root, "--by", "archive", "-n", "1").out
    table = _run(capsys, root, "--by", "archive", "--markdown").out
    assert "| soa-trebon |" in table
    assert _run(capsys, root, "--by", "archive", "--markdown", "--json").out == table       # as without --by
    one = json.loads(_run(capsys, root, "--by", "archive", "--step", "1", "--json").out)
    listed = json.loads(_run(capsys, root, "--step", "1", "--json").out)
    assert sorted(p for g in one["archives"] for p in g["person_ids"]) == sorted(r["person_id"] for r in listed["queue"])
    with pytest.raises(SystemExit):
        main(["--root", root, "coverage", "--by", "archive", "--diff", "x.json"])


# ---- row keys ----

def test_every_row_has_the_same_documented_keys(tmp_path, capsys):
    root, _ = _seed_family(tmp_path)
    _snapshot(root)
    queue = json.loads(_run(capsys, root, "--json").out)["queue"]
    assert len(queue) >= 2
    for row in queue:
        assert list(row) == list(ROW_KEYS)
        for czech, english in (("popis", "step_text"), ("krok", "step"), ("kroky", "steps"), ("zaznamy", "record_count"),
                               ("zapisy", "record_ids"), ("scitani_ctena", "census_read"),
                               ("scitani_chybi", "census_missing")):
            assert row[english] == row[czech]
    jan = next(r for r in queue if r["person_id"] == "I2")
    assert jan["birth_year"] == 1955 and jan["place_id"] == "pl_lhota" and jan["place"] == "Horní Lhota"
    assert jan["historie_badani"] is None and jan["research_history"] is None
    help_text = next(a for a in build_parser()._subparsers._group_actions[0].choices.items() if a[0] == "coverage")[1]
    help_text = help_text.format_help()
    for key in ROW_KEYS:
        assert f"  {key}" in help_text, key


def test_birth_year_is_there_for_a_person_with_nothing_else_to_do(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path)
    try:
        con.execute("UPDATE persons SET familysearch_id='FS-3' WHERE id='I3'")
        rows = build_coverage(con, root=root)["queue"]
    finally:
        con.close()
    jan = next(r for r in rows if r["person_id"] == "I2")          # documented birth and an FS ID: no priority
    assert jan["priority"] is None and jan["birth_year"] == jan["by"] == 1955 and jan["kekule"] == 2


def test_research_history_has_english_names():
    history = {"pokusy": 3, "bez_nalezu": 2, "mozne_zminky": 1}
    row = {"id": "I1", "name": "Anna", "historie_badani": history}
    full = cov_mod.complete_row(row)
    assert full["historie_badani"] == history
    assert full["research_history"] == {"attempts": 3, "no_result": 2, "possible_mentions": 1}
