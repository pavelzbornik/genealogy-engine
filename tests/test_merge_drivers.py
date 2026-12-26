"""Tests for the workspace Git merge drivers (JSON maps, JSONL logs, news.md)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.merge_driver import (
    MergeConflict,
    install_merge_drivers,
    merge_json,
    merge_jsonl,
    merge_news,
    run_driver,
)
from engine.core.scaffold import init_workspace


def dumps(obj, indent=1):
    return json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=True) + "\n"


def jsonl(*rows):
    return "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)


# ---- JSON maps ----

def test_json_both_sides_add_different_keys():
    base = dumps({"I1": {"id": "I1"}})
    ours = dumps({"I1": {"id": "I1"}, "I2": {"id": "I2"}})
    theirs = dumps({"I1": {"id": "I1"}, "I3": {"id": "I3"}})
    assert json.loads(merge_json(base, ours, theirs)) == {"I1": {"id": "I1"}, "I2": {"id": "I2"}, "I3": {"id": "I3"}}


def test_json_edits_to_different_fields_of_one_entity_merge():
    base = dumps({"I1": {"id": "I1", "notes": "", "name_variants": []}})
    ours = dumps({"I1": {"id": "I1", "notes": "vigneron", "name_variants": []}})
    theirs = dumps({"I1": {"id": "I1", "notes": "", "name_variants": ["Baty"]}})
    merged = json.loads(merge_json(base, ours, theirs))
    assert merged == {"I1": {"id": "I1", "notes": "vigneron", "name_variants": ["Baty"]}}


def test_json_same_field_changed_both_sides_is_a_conflict():
    base = dumps({"I1": {"notes": ""}})
    ours = dumps({"I1": {"notes": "a"}})
    theirs = dumps({"I1": {"notes": "b"}})
    with pytest.raises(MergeConflict) as exc:
        merge_json(base, ours, theirs)
    assert "I1.notes" in str(exc.value)


def test_json_same_change_on_both_sides_is_not_a_conflict():
    base = dumps({"I1": {"notes": ""}})
    both = dumps({"I1": {"notes": "a"}})
    assert json.loads(merge_json(base, both, both)) == {"I1": {"notes": "a"}}


def test_json_delete_versus_edit_is_a_conflict():
    base = dumps({"I1": {"notes": ""}, "I2": {}})
    ours = dumps({"I2": {}})
    theirs = dumps({"I1": {"notes": "changed"}, "I2": {}})
    with pytest.raises(MergeConflict) as exc:
        merge_json(base, ours, theirs)
    assert "I1" in str(exc.value)


def test_json_one_side_delete_is_kept():
    base = dumps({"I1": {}, "I2": {}})
    ours = dumps({"I2": {}})
    theirs = dumps({"I1": {}, "I2": {}, "I3": {}})
    assert json.loads(merge_json(base, ours, theirs)) == {"I2": {}, "I3": {}}


def test_json_list_of_objects_merges_by_id():
    base = dumps([{"id": "exc_a", "reason": "x"}])
    ours = dumps([{"id": "exc_a", "reason": "x"}, {"id": "exc_b", "reason": "y"}])
    theirs = dumps([{"id": "exc_a", "reason": "x"}, {"id": "exc_c", "reason": "z"}])
    merged = json.loads(merge_json(base, ours, theirs))
    assert [r["id"] for r in merged] == ["exc_a", "exc_b", "exc_c"]


def test_json_list_same_id_added_differently_is_a_conflict():
    base = dumps([])
    ours = dumps([{"id": "exc_b", "reason": "y"}])
    theirs = dumps([{"id": "exc_b", "reason": "z"}])
    with pytest.raises(MergeConflict):
        merge_json(base, ours, theirs)


def test_json_keeps_the_files_indent():
    base = dumps({"a": {"id": "a"}}, indent=2)
    ours = dumps({"a": {"id": "a"}, "b": {"id": "b"}}, indent=2)
    theirs = dumps({"a": {"id": "a"}, "c": {"id": "c"}}, indent=2)
    out = merge_json(base, ours, theirs)
    assert out.splitlines()[1].startswith('  "a"')


def test_json_new_file_on_both_sides_without_base():
    ours = dumps({"a": 1})
    theirs = dumps({"b": 2})
    assert json.loads(merge_json("", ours, theirs)) == {"a": 1, "b": 2}


# ---- JSONL append-only logs ----

def test_jsonl_appends_from_both_sides_keep_every_row():
    base = jsonl({"id": "l1", "text": "a"})
    ours = base + jsonl({"id": "l2", "text": "b"})
    theirs = base + jsonl({"id": "l3", "text": "c"})
    rows = [json.loads(line) for line in merge_jsonl(base, ours, theirs).splitlines()]
    assert [r["id"] for r in rows] == ["l1", "l2", "l3"]


def test_jsonl_duplicate_id_with_different_content_is_refused():
    base = jsonl({"id": "l1"})
    ours = base + jsonl({"id": "l2", "text": "b"})
    theirs = base + jsonl({"id": "l2", "text": "c"})
    with pytest.raises(MergeConflict) as exc:
        merge_jsonl(base, ours, theirs)
    assert "l2" in str(exc.value)


def test_jsonl_identical_row_added_on_both_sides_is_kept_once():
    base = jsonl({"id": "l1"})
    ours = base + jsonl({"id": "l2", "text": "b"})
    rows = merge_jsonl(base, ours, ours).splitlines()
    assert len(rows) == 2


def test_jsonl_rewriting_an_existing_row_is_refused():
    base = jsonl({"id": "l1", "text": "a"})
    ours = jsonl({"id": "l1", "text": "edited"})
    theirs = base + jsonl({"id": "l2"})
    with pytest.raises(MergeConflict) as exc:
        merge_jsonl(base, ours, theirs)
    assert "l1" in str(exc.value)


# ---- news.md ----

NEWS_BASE = (
    "# Actualités\n\n<!-- intro -->\n\n"
    "## 4 décembre 2026\n\n"
    "- Old entry one.\n"
    "- Old entry two.\n"
)


def news_with(today_entries, old_section="- Old entry one.\n- Old entry two.\n"):
    head = "# Actualités\n\n<!-- intro -->\n\n"
    today = ""
    if today_entries:
        today = "## 5 décembre 2026\n\n" + "".join(f"- {e}\n" for e in today_entries) + "\n"
    return head + today + "## 4 décembre 2026\n\n" + old_section


def entries_of(text):
    return [line[2:] for line in text.splitlines() if line.startswith("- ")]


def test_news_both_sides_add_the_same_new_day_section():
    ours = news_with([f"ours {i}" for i in range(40)])
    theirs = news_with([f"theirs {i}" for i in range(40)])
    merged = merge_news(NEWS_BASE, ours, theirs)
    got = entries_of(merged)
    assert len(got) == 82
    assert merged.count("## 5 décembre 2026") == 1
    assert set(got) >= {f"ours {i}" for i in range(40)} | {f"theirs {i}" for i in range(40)}


def test_news_many_entries_in_different_sections_are_all_kept():
    base = news_with(["today base"])
    ours = news_with([f"new {i}" for i in range(80)] + ["today base"])
    theirs = news_with(["today base"], old_section="- Added to old section.\n- Old entry one.\n- Old entry two.\n")
    got = entries_of(merge_news(base, ours, theirs))
    assert len(got) == 84
    assert "Added to old section." in got


def test_news_edit_on_one_side_and_prepend_on_other_both_land():
    ours = NEWS_BASE.replace("Old entry two.", "Old entry two, corrected.")
    theirs = NEWS_BASE.replace("- Old entry one.\n", "- Brand new.\n- Old entry one.\n")
    got = entries_of(merge_news(NEWS_BASE, ours, theirs))
    assert got == ["Brand new.", "Old entry one.", "Old entry two, corrected."]


def test_news_same_entry_edited_differently_is_a_conflict():
    ours = NEWS_BASE.replace("Old entry two.", "Version A.")
    theirs = NEWS_BASE.replace("Old entry two.", "Version B.")
    with pytest.raises(MergeConflict):
        merge_news(NEWS_BASE, ours, theirs)


def test_news_delete_versus_edit_is_a_conflict():
    ours = NEWS_BASE.replace("- Old entry two.\n", "")
    theirs = NEWS_BASE.replace("Old entry two.", "Old entry two, corrected.")
    with pytest.raises(MergeConflict):
        merge_news(NEWS_BASE, ours, theirs)


def test_news_multiline_entry_is_one_unit():
    base = NEWS_BASE
    ours = base.replace("- Old entry one.\n", "- Old entry one.\n  continued here.\n")
    theirs = base.replace("- Old entry one.\n", "- Fresh.\n- Old entry one.\n")
    merged = merge_news(base, ours, theirs)
    assert "- Fresh.\n- Old entry one.\n  continued here.\n" in merged


# ---- driver entry point ----

def test_run_driver_writes_result_and_returns_zero(tmp_path: Path):
    o, a, b = (tmp_path / n for n in ("o", "a", "b"))
    o.write_text(dumps({"x": 1}), encoding="utf-8")
    a.write_text(dumps({"x": 1, "y": 2}), encoding="utf-8")
    b.write_text(dumps({"x": 1, "z": 3}), encoding="utf-8")
    assert run_driver("json", str(o), str(a), str(b), "data/places.json") == 0
    assert json.loads(a.read_text(encoding="utf-8")) == {"x": 1, "y": 2, "z": 3}


def test_run_driver_conflict_leaves_markers_and_names_the_key(tmp_path: Path, capsys):
    o, a, b = (tmp_path / n for n in ("o", "a", "b"))
    o.write_text(dumps({"x": 1}), encoding="utf-8")
    a.write_text(dumps({"x": 2}), encoding="utf-8")
    b.write_text(dumps({"x": 3}), encoding="utf-8")
    assert run_driver("json", str(o), str(a), str(b), "data/places.json") != 0
    assert "<<<<<<<" in a.read_text(encoding="utf-8")
    err = capsys.readouterr().err
    assert "data/places.json" in err and "x" in err


# ---- installation and real git merges ----

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "ws"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitattributes").write_text("zdroje/** filter=lfs diff=lfs merge=lfs -text\n", encoding="utf-8")
    return repo


@needs_git
def test_install_merges_gitattributes_and_is_idempotent(tmp_path: Path):
    repo = make_repo(tmp_path)
    install_merge_drivers(str(repo))
    res = install_merge_drivers(str(repo))
    attrs = (repo / ".gitattributes").read_text(encoding="utf-8")
    assert attrs.startswith("zdroje/** filter=lfs")
    assert attrs.splitlines().count("data/**/*.json merge=genealogy-json") == 1
    assert "data/news.md merge=genealogy-news" in attrs
    assert res["gitattributes_added"] == []
    driver = git(repo, "config", "--get", "merge.genealogy-json.driver")
    assert "merge-driver json %O %A %B %P" in driver


@needs_git
def test_real_rebase_keeps_news_and_log_from_both_branches(tmp_path: Path):
    repo = make_repo(tmp_path)
    (repo / "data" / "log").mkdir(parents=True)
    (repo / "data" / "news.md").write_text(NEWS_BASE, encoding="utf-8")
    (repo / "data" / "places.json").write_text(dumps({"pl_a": {"id": "pl_a"}}), encoding="utf-8")
    (repo / "data" / "log" / "2026-12.jsonl").write_text(jsonl({"id": "l1"}), encoding="utf-8")
    install_merge_drivers(str(repo))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")

    git(repo, "checkout", "-qb", "thread")
    (repo / "data" / "news.md").write_text(news_with([f"thread {i}" for i in range(50)]), encoding="utf-8")
    (repo / "data" / "places.json").write_text(dumps({"pl_a": {"id": "pl_a"}, "pl_t": {"id": "pl_t"}}), encoding="utf-8")
    (repo / "data" / "log" / "2026-12.jsonl").write_text(jsonl({"id": "l1"}, {"id": "lt"}), encoding="utf-8")
    git(repo, "commit", "-qam", "thread work")

    git(repo, "checkout", "-q", "main")
    (repo / "data" / "news.md").write_text(news_with([f"main {i}" for i in range(50)]), encoding="utf-8")
    (repo / "data" / "places.json").write_text(dumps({"pl_a": {"id": "pl_a"}, "pl_m": {"id": "pl_m"}}), encoding="utf-8")
    (repo / "data" / "log" / "2026-12.jsonl").write_text(jsonl({"id": "l1"}, {"id": "lm"}), encoding="utf-8")
    git(repo, "commit", "-qam", "main work")

    git(repo, "checkout", "-q", "thread")
    git(repo, "rebase", "-q", "main")
    assert len(entries_of((repo / "data" / "news.md").read_text(encoding="utf-8"))) == 102
    assert set(json.loads((repo / "data" / "places.json").read_text(encoding="utf-8"))) == {"pl_a", "pl_t", "pl_m"}
    log_ids = [json.loads(x)["id"] for x in (repo / "data" / "log" / "2026-12.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(log_ids) == ["l1", "lm", "lt"]


@needs_git
def test_real_merge_stops_on_same_key_conflict(tmp_path: Path):
    repo = make_repo(tmp_path)
    (repo / "data").mkdir()
    (repo / "data" / "places.json").write_text(dumps({"pl_a": {"name": "A"}}), encoding="utf-8")
    install_merge_drivers(str(repo))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "checkout", "-qb", "other")
    (repo / "data" / "places.json").write_text(dumps({"pl_a": {"name": "B"}}), encoding="utf-8")
    git(repo, "commit", "-qam", "other")
    git(repo, "checkout", "-q", "main")
    (repo / "data" / "places.json").write_text(dumps({"pl_a": {"name": "C"}}), encoding="utf-8")
    git(repo, "commit", "-qam", "main")
    proc = subprocess.run(["git", "-C", str(repo), "merge", "other"], capture_output=True, text=True)
    assert proc.returncode != 0
    assert "pl_a.name" in proc.stdout + proc.stderr
    assert "data/places.json" in git(repo, "diff", "--name-only", "--diff-filter=U")


@needs_git
def test_init_scaffolds_merge_attributes(tmp_path: Path):
    ws = tmp_path / "fam"
    ws.mkdir()
    subprocess.run(["git", "-C", str(ws), "init", "-q"], check=True)
    res = init_workspace(str(ws), project_id="fam", name="Fam", build_db=False, merge_drivers=True)
    attrs = (ws / ".gitattributes").read_text(encoding="utf-8")
    assert "merge=genealogy-jsonl" in attrs and "merge=lfs" in attrs
    assert res["merge_drivers"]["git_config"] == "registered"
    assert git(ws, "config", "--get", "merge.genealogy-news.driver")


# ---- review round 1 ----

def test_json_boolean_and_number_are_different_values():
    with pytest.raises(MergeConflict):
        merge_json('{"x": 0}', '{"x": false}', '{"x": 2}')


def test_jsonl_boolean_and_number_are_different_rows():
    with pytest.raises(MergeConflict):
        merge_jsonl("", '{"id": "x", "v": 0}\n', '{"id": "x", "v": false}\n')
    with pytest.raises(MergeConflict):
        merge_jsonl('{"id": "x", "v": 0}\n', '{"id": "x", "v": false}\n', '{"id": "x", "v": 0}\n{"id": "y"}\n')


def test_news_repeated_heading_is_a_conflict():
    base = "## D\n- A\n## D\n- B\n"
    ours = "## D\n- A\n"
    theirs = "## D\n- C\n"
    with pytest.raises(MergeConflict, match="more than once"):
        merge_news(base, ours, theirs)


def test_news_extra_copy_of_an_entry_is_kept():
    merged = merge_news("## D\n", "## D\n- A\n", "## D\n- A\n- A\n")
    assert entries_of(merged) == ["A", "A"]


@needs_git
def test_driver_command_survives_shell_characters_in_paths(tmp_path: Path, monkeypatch):
    from engine.core import interpreter, merge_driver
    weird = tmp_path / "py $HOME `x` 'q'"
    weird.mkdir()
    py = weird / "python"
    py.symlink_to(sys.executable)
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(py))
    repo = make_repo(tmp_path)
    cmd = merge_driver.driver_command("json", str(repo))
    for name, obj in (("o", {"x": 1}), ("a", {"x": 1, "y": 2}), ("b", {"x": 1, "z": 3})):
        (tmp_path / name).write_text(dumps(obj), encoding="utf-8")
    line = (cmd.replace("%O", str(tmp_path / "o")).replace("%A", str(tmp_path / "a"))
            .replace("%B", str(tmp_path / "b")).replace("%P", "data/x.json"))
    subprocess.run(line, shell=True, check=True, cwd=str(repo))
    assert json.loads((tmp_path / "a").read_text(encoding="utf-8")) == {"x": 1, "y": 2, "z": 3}
