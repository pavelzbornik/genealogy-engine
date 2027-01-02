"""`migrate`: move a workspace from the Czech folder and file names to the English ones (issue #17)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import layout  # noqa: E402
from engine.core.migrate import migrate_workspace  # noqa: E402

GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


def git(root, *args):
    return subprocess.run(GIT + ["-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def czech_ws(tmp_path):
    """An unmigrated workspace in a Git repo, as created before the English names."""
    ws = tmp_path / "ws"
    write(ws / "project.json", json.dumps({"schema_version": 1, "id": "rodina", "locale": "cs"}, indent=1))
    write(ws / "data" / "novinky.md", "# Novinky\n\n## 2026-12-01\n- Nový zápis.\n")
    write(ws / "data" / "fary.json", json.dumps({"Vinice": {
        "fara": "Hořice", "portal": "SOA Třeboň", "id_mista": 7, "nazev_portal": "Vinice", "zjisteno": "2026-11-04",
        "knihy": [{"fara": "Hořice", "cislo": "1", "druhy": {"N": [1700, 1750], "Z": [1720, 1760]}, "rejstrik": False,
                   "id": 11, "online": True, "pozn": ""}]}}, ensure_ascii=False, indent=1))
    write(ws / "data" / "volumes.json", json.dumps({"v1": {"id": "v1", "title": "Book 1", "snimku": 120}}, indent=1))
    write(ws / "data" / "records" / "v1.json", json.dumps({"r1": {
        "id": "r1", "volume_id": "v1", "scan": "dokumenty/listiny/r1.jpg",
        "notes": "Copy in `dokumenty/listiny/r1.jpg`, crop in vyrezy/r1.jpg."}}, ensure_ascii=False, indent=1))
    write(ws / "data" / "log" / "2026.jsonl", json.dumps({"id": "l1", "text": "saved pracovni/x.html"}) + "\n")
    write(ws / "zdroje" / "r1.jpg", "scan")
    write(ws / "vyrezy" / "r1.jpg", "crop")
    write(ws / "dokumenty" / "listiny" / "r1.jpg", "doc")
    write(ws / ".gitattributes", "vyrezy/** filter=lfs diff=lfs merge=lfs -text\n"
                                 "zdroje/** filter=lfs diff=lfs merge=lfs -text\n"
                                 "dokumenty/** filter=lfs diff=lfs merge=lfs -text\n"
                                 "data/novinky.md merge=genealogy-news\n")
    write(ws / ".gitignore", "pracovni/\n__pycache__/\n")
    write(ws / "AGENTS.md", "Put scratch files in pracovni/.\n")
    git(ws, "init", "-q")
    git(ws, "add", "-A")
    git(ws, "commit", "-q", "-m", "workspace")
    write(ws / "pracovni" / "engine.sqlite", "db")   # git-ignored scratch
    return ws


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and ".git" not in p.parts}


def test_dry_run_changes_nothing_and_lists_the_steps(czech_ws):
    before = snapshot(czech_ws)
    res = migrate_workspace(str(czech_ws), dry_run=True)
    assert res["dry_run"] and snapshot(czech_ws) == before
    steps = "\n".join(res["steps"])
    for text in ("zdroje/ -> sources/", "vyrezy/ -> crops/", "dokumenty/ -> documents/", "pracovni/ -> work/",
                 "data/novinky.md -> data/news.md", "data/fary.json -> data/parishes.json", "project.json"):
        assert text in steps


def test_migrate_moves_everything_to_the_english_names(czech_ws):
    res = migrate_workspace(str(czech_ws))
    assert not res["dry_run"] and not layout.is_unmigrated(czech_ws)
    for old, new in (("zdroje", "sources"), ("vyrezy", "crops"), ("dokumenty", "documents"), ("pracovni", "work")):
        assert not (czech_ws / old).exists() and (czech_ws / new).is_dir()
    assert (czech_ws / "sources" / "r1.jpg").read_text() == "scan"
    assert (czech_ws / "work" / "engine.sqlite").read_text() == "db"
    assert (czech_ws / "data" / "news.md").read_text(encoding="utf-8").startswith("# Novinky")
    assert not (czech_ws / "data" / "novinky.md").exists()
    assert json.loads((czech_ws / "project.json").read_text())["layout"] == "english"


def test_migrate_converts_the_parish_file_and_volume_keys(czech_ws):
    migrate_workspace(str(czech_ws))
    assert not (czech_ws / "data" / "fary.json").exists()
    parishes = json.loads((czech_ws / "data" / "parishes.json").read_text(encoding="utf-8"))
    assert parishes["Vinice"] == {
        "parish": "Hořice", "portal": "SOA Třeboň", "place_id": 7, "portal_name": "Vinice", "found_on": "2026-11-04",
        "books": [{"parish": "Hořice", "number": "1", "kinds": {"B": [1700, 1750], "D": [1720, 1760]}, "index": False,
                   "id": 11, "online": True, "note": ""}]}
    assert json.loads((czech_ws / "data" / "volumes.json").read_text())["v1"] == {"id": "v1", "title": "Book 1", "scans": 120}


def test_migrate_rewrites_path_values_but_reports_text_mentions_and_leaves_logs(czech_ws):
    res = migrate_workspace(str(czech_ws))
    rec = json.loads((czech_ws / "data" / "records" / "v1.json").read_text(encoding="utf-8"))["r1"]
    assert rec["scan"] == "documents/listiny/r1.jpg"
    assert "dokumenty/listiny/r1.jpg" in rec["notes"]   # free text is reported, not rewritten
    assert "data/records/v1.json" in res["mentions_left"] and "AGENTS.md" in res["mentions_left"]
    assert "pracovni/x.html" in (czech_ws / "data" / "log" / "2026.jsonl").read_text()   # history stays as written


def test_migrate_updates_gitattributes_gitignore_and_the_changelog(czech_ws):
    migrate_workspace(str(czech_ws))
    attrs = (czech_ws / ".gitattributes").read_text()
    assert "sources/** filter=lfs" in attrs and "crops/** filter=lfs" in attrs and "documents/** filter=lfs" in attrs
    assert "zdroje/**" not in attrs and "data/novinky.md merge=genealogy-news" in attrs   # old news line stays harmless
    assert "work/" in (czech_ws / ".gitignore").read_text().split()
    assert "English folder names" in (czech_ws / "CHANGELOG.md").read_text(encoding="utf-8")


def test_migrate_moves_tracked_files_with_git(czech_ws):
    migrate_workspace(str(czech_ws))
    staged = git(czech_ws, "status", "--porcelain")
    assert "R  zdroje/r1.jpg -> sources/r1.jpg" in staged


def test_migrate_refuses_uncommitted_changes_unless_forced(czech_ws):
    write(czech_ws / "data" / "volumes.json", "{}")
    with pytest.raises(ValueError, match="uncommitted"):
        migrate_workspace(str(czech_ws))
    assert (czech_ws / "zdroje").is_dir()
    migrate_workspace(str(czech_ws), force=True)
    assert (czech_ws / "sources").is_dir()


def test_migrate_refuses_a_clash_with_a_non_empty_english_folder(czech_ws):
    write(czech_ws / "sources" / "other.jpg", "x")
    with pytest.raises(ValueError, match="sources/ already has files"):
        migrate_workspace(str(czech_ws), force=True)
    assert (czech_ws / "zdroje" / "r1.jpg").exists()


@pytest.mark.parametrize("destination", ["parishes.json", "fary.json.before-migrate", "novinky.md.before-migrate"])
@pytest.mark.parametrize("dry_run", [True, False])
def test_migrate_never_replaces_existing_parishes_or_recovery_files(czech_ws, destination, dry_run):
    if destination.endswith(".before-migrate"):
        git(czech_ws, "rm", "--cached", "data/" + destination.split(".before-migrate")[0])
        git(czech_ws, "commit", "-qm", "Leave the original outside Git")
    write(czech_ws / "data" / destination, '{"Other": {"parish": "Brook"}}')
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match=destination):
        migrate_workspace(str(czech_ws), dry_run=dry_run)
    assert snapshot(czech_ws) == before
    assert not git(czech_ws, "diff", "--cached", "--name-only")


def test_migrate_refuses_while_the_engine_lock_is_held(czech_ws):
    write(czech_ws / "pracovni" / "engine.lock", "123\n")
    with pytest.raises(ValueError, match="engine.lock"):
        migrate_workspace(str(czech_ws))


def test_a_migrated_workspace_is_left_alone(czech_ws):
    migrate_workspace(str(czech_ws))
    res = migrate_workspace(str(czech_ws))
    assert res["steps"] == [] and res["already_migrated"]


def test_init_scaffolds_the_english_layout(tmp_path):
    from engine.core.scaffold import init_workspace
    init_workspace(str(tmp_path / "new"), project_id="x", name="X", locale="en", build_db=False)
    ws = tmp_path / "new"
    for name in ("sources", "crops", "documents", "work"):
        assert (ws / name).is_dir()
    for name in ("zdroje", "vyrezy", "dokumenty", "pracovni"):
        assert not (ws / name).exists()
    assert json.loads((ws / "project.json").read_text())["layout"] == "english"
    attrs = (ws / ".gitattributes").read_text()
    assert "sources/** filter=lfs" in attrs and "zdroje" not in attrs
    assert "work/" in (ws / "AGENTS.md").read_text() and "pracovni" not in (ws / "AGENTS.md").read_text()


def test_cli_migrate_dry_run_and_refusal(czech_ws, capsys):
    from engine.__main__ import main
    assert main(["--root", str(czech_ws), "migrate", "--dry-run"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] and "zdroje/ -> sources/" in out["steps"]
    write(czech_ws / "data" / "volumes.json", "{}")
    assert main(["--root", str(czech_ws), "migrate"]) == 2
    assert "uncommitted" in capsys.readouterr().err


def test_a_dry_run_reports_the_same_mentions_left_as_a_real_run(czech_ws):
    dry = migrate_workspace(str(czech_ws), dry_run=True)["mentions_left"]
    assert dry == migrate_workspace(str(czech_ws))["mentions_left"]


def test_the_converted_parish_file_matches_what_fary_writes_in_an_english_workspace(tmp_path, monkeypatch):
    import importlib
    import engine.adapters.cz  # noqa: F401  (puts cz/ on sys.path)
    from engine.core.migrate import _english_parish
    fary = importlib.import_module("parishes")
    portal = {"obec": "Vinice", "portal": "SOA", "id_mista": 7, "nazev_portal": "Vinice",
              "skupiny": [{"nadpis": "Parish registers : Roman Catholic Church Hořice",
                           "knihy": [{"cislo": "1", "id": 11, "typ": "book index", "roky": ["B 1700-1750", "M 1701-1760"],
                                      "pozn": "x"}]}]}
    monkeypatch.setattr(fary, "DATA_FILE", str(tmp_path / "data" / "fary.json"))
    czech = fary.parse_portal(portal, found_on="2026-12-05")
    monkeypatch.setattr(fary, "DATA_FILE", str(tmp_path / "data" / "parishes.json"))
    assert _english_parish(czech) == fary.parse_portal(portal, found_on="2026-12-05")


def test_migrate_says_what_to_do_afterwards(czech_ws):
    notes = " ".join(migrate_workspace(str(czech_ws))["notes"])
    assert "Restart a running web server" in notes and "data/parishes.json" in notes and "git commit" in notes


# --- review round 1 -------------------------------------------------------------------------------------------------
def test_everything_migrate_writes_is_staged(czech_ws):
    migrate_workspace(str(czech_ws))
    status = git(czech_ws, "status", "--porcelain").splitlines()
    assert status and all(line[1] == " " for line in status), status   # nothing left unstaged or untracked


def test_a_broken_data_file_stops_migrate_before_anything_changes(czech_ws):
    write(czech_ws / "data" / "records" / "bad.json", '{"scan": "zdroje/x.jpg", <<<<<<< HEAD')
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "bad file")
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match="data/records/bad.json"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before and (czech_ws / "zdroje").is_dir()


def test_a_failure_mid_run_says_what_already_ran_and_how_to_undo_it(czech_ws, monkeypatch):
    import engine.core.migrate as m
    real = os.rename
    def failing(src, dst):
        if str(src).endswith("pracovni"):
            raise PermissionError("pracovni is in use")
        return real(src, dst)
    monkeypatch.setattr(m.os, "rename", failing)
    with pytest.raises(ValueError) as exc:
        migrate_workspace(str(czech_ws))
    text = str(exc.value)
    assert "pracovni is in use" in text and "zdroje/ -> sources/" in text and "git restore" in text


def test_the_volumes_file_keeps_the_engines_sorted_keys(czech_ws):
    write(czech_ws / "data" / "volumes.json", json.dumps({"v1": {"title": "Book 1", "snimku": 120, "id": "v1"}}, indent=1))
    git(czech_ws, "commit", "-qam", "unsorted")
    migrate_workspace(str(czech_ws))
    assert list(json.loads((czech_ws / "data" / "volumes.json").read_text())["v1"]) == ["id", "scans", "title"]


def test_the_dry_run_says_to_stop_the_engine_and_web_server_first(czech_ws):
    notes = " ".join(migrate_workspace(str(czech_ws), dry_run=True)["notes"])
    assert "Stop every engine process and the web server" in notes


def test_a_changelog_without_a_title_gets_one(czech_ws):
    write(czech_ws / "CHANGELOG.md", "Some note.\n")
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "changelog")
    migrate_workspace(str(czech_ws))
    text = (czech_ws / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text.startswith("# Changelog\n\n## ") and text.rstrip().endswith("Some note.")


# --- review round 2 -------------------------------------------------------------------------------------------------
def test_migrate_refuses_quickly_while_another_process_holds_the_lock(czech_ws, monkeypatch):
    import contextlib
    import engine.core.migrate as m
    @contextlib.contextmanager
    def busy(root, timeout_s=30.0):
        raise TimeoutError("Could not acquire lock")
        yield
    monkeypatch.setattr(m, "workspace_lock", busy)
    before = snapshot(czech_ws)
    with pytest.raises(ValueError) as exc:
        migrate_workspace(str(czech_ws))
    assert "another engine process" in str(exc.value) and "git restore" not in str(exc.value)
    assert snapshot(czech_ws) == before


def test_the_plan_is_made_while_holding_the_lock(czech_ws, monkeypatch):
    import contextlib
    import engine.core.migrate as m
    events = []
    real_read = m._read_json
    @contextlib.contextmanager
    def lock(root, timeout_s=30.0):
        events.append("lock")
        yield
        events.append("unlock")
    monkeypatch.setattr(m, "workspace_lock", lock)
    monkeypatch.setattr(m, "_read_json", lambda *a, **k: events.append("read") or real_read(*a, **k))
    migrate_workspace(str(czech_ws))
    assert events.index("lock") < events.index("read") < events.index("unlock")


def test_a_failure_gives_a_workspace_scoped_undo_that_lets_migrate_run_again(czech_ws, monkeypatch):
    import engine.core.migrate as m
    real = os.rename
    monkeypatch.setattr(m.os, "rename", lambda s, d: (_ for _ in ()).throw(PermissionError("busy"))
                        if str(s).endswith("pracovni") else real(s, d))
    with pytest.raises(ValueError) as exc:
        migrate_workspace(str(czech_ws))
    text = str(exc.value)
    assert "git restore --source=HEAD --staged --worktree -- ." in text and "--force" not in text
    monkeypatch.setattr(m.os, "rename", real)
    git(czech_ws, "restore", "--source=HEAD", "--staged", "--worktree", "--", ".")   # the printed recipe, nothing else
    assert not (czech_ws / "data" / "parishes.json").exists() and (czech_ws / "data" / "fary.json").exists()
    assert migrate_workspace(str(czech_ws))["steps"]


# --- escalation ruling -----------------------------------------------------------------------------------------------
def test_untracked_files_survive_undo_and_retry(czech_ws, monkeypatch):
    import engine.core.migrate as m
    git(czech_ws, "rm", "-q", "--cached", "data/novinky.md", "data/fary.json")
    git(czech_ws, "commit", "-q", "-m", "untrack news and parishes")
    original = snapshot(czech_ws)
    real = os.rename
    monkeypatch.setattr(m.os, "rename", lambda s, d: (_ for _ in ()).throw(PermissionError("busy"))
                        if str(s).endswith("pracovni") else real(s, d))
    with pytest.raises(ValueError, match="busy") as exc:
        migrate_workspace(str(czech_ws))
    monkeypatch.setattr(m.os, "rename", real)
    git(czech_ws, "restore", "--source=HEAD", "--staged", "--worktree", "--", ".")
    data = czech_ws / "data"
    for name in ("novinky.md", "fary.json"):
        assert f"data/{name}.before-migrate" in str(exc.value)
        assert not (data / name).exists()
        (data / (name + ".before-migrate")).rename(data / name)
    assert snapshot(czech_ws) == original
    steps = migrate_workspace(str(czech_ws), dry_run=True)["steps"]
    assert any(step.startswith("data/fary.json ->") for step in steps)
    assert "data/novinky.md -> data/news.md" in steps
    assert migrate_workspace(str(czech_ws))["steps"] == steps
    assert (data / "news.md").read_bytes() == (data / "novinky.md.before-migrate").read_bytes()
    assert json.loads((data / "parishes.json").read_bytes())["Vinice"]["parish"] == "Hořice"


def test_an_untracked_novinky_is_kept_as_before_migrate(czech_ws):
    git(czech_ws, "rm", "-q", "--cached", "data/novinky.md")
    git(czech_ws, "commit", "-q", "-m", "untrack novinky")
    original = (czech_ws / "data" / "novinky.md").read_text(encoding="utf-8")
    res = migrate_workspace(str(czech_ws))
    assert (czech_ws / "data" / "news.md").read_text(encoding="utf-8") == original
    assert (czech_ws / "data" / "novinky.md.before-migrate").is_file()
    assert any("novinky.md.before-migrate" in n for n in res["notes"])


def test_a_first_step_that_fails_halfway_does_not_claim_nothing_changed(czech_ws, monkeypatch):
    import engine.core.migrate as m
    real = m._git_ok

    def mv_then_fail(root, *args):   # the first folder move's git mv runs, then the step fails
        real(root, *args)
        if args[0] == "mv":
            raise OSError("disk full")
    monkeypatch.setattr(m, "_git_ok", mv_then_fail)
    with pytest.raises(ValueError) as exc:
        migrate_workspace(str(czech_ws))
    text = str(exc.value)
    assert "before changing anything" not in text and "git restore" in text and " -> " in text


def test_no_empty_pracovni_is_left_in_a_fresh_clone(czech_ws):
    import shutil
    shutil.rmtree(czech_ws / "pracovni")   # git-ignored, so a fresh clone has none
    migrate_workspace(str(czech_ws))
    assert not (czech_ws / "pracovni").exists()


def test_path_values_in_volumes_json_are_rewritten(czech_ws):
    write(czech_ws / "data" / "volumes.json", json.dumps({"v1": {"id": "v1", "cover": "zdroje/v1.jpg"}}))
    git(czech_ws, "commit", "-qam", "volume cover")
    migrate_workspace(str(czech_ws))
    assert json.loads((czech_ws / "data" / "volumes.json").read_text())["v1"]["cover"] == "sources/v1.jpg"


def test_a_changelog_with_a_bom_keeps_its_title(czech_ws):
    (czech_ws / "CHANGELOG.md").write_bytes("﻿# History\n".encode("utf-8"))
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "changelog")
    migrate_workspace(str(czech_ws))
    text = (czech_ws / "CHANGELOG.md").read_text(encoding="utf-8-sig")
    assert text.startswith("# History\n\n## ") and text.count("# ") == 2


def test_an_untracked_fary_json_is_kept_as_before_migrate(czech_ws):
    git(czech_ws, "rm", "-q", "--cached", "data/fary.json")
    git(czech_ws, "commit", "-q", "-m", "untrack fary")
    res = migrate_workspace(str(czech_ws))
    assert (czech_ws / "data" / "fary.json.before-migrate").is_file()
    assert any("before-migrate" in n for n in res["notes"])


def test_lfs_lines_starting_with_a_slash_are_rewritten(czech_ws):
    write(czech_ws / ".gitattributes", "/zdroje/** filter=lfs diff=lfs merge=lfs -text\n")
    git(czech_ws, "commit", "-qam", "slash lfs")
    migrate_workspace(str(czech_ws))
    assert (czech_ws / ".gitattributes").read_text() == "/sources/** filter=lfs diff=lfs merge=lfs -text\n"


# --- story, highlight and invite files, and ignore rules ------------------------------------------------------------
def add_texts(ws):
    write(ws / "data" / "pribeh.md", "# Hlavní příběh\n\nText.\n")
    write(ws / "data" / "zajimavosti.md", "# Zajímavosti\n\n## Mlýn\nText.\n")
    write(ws / "data" / "pribehy" / "novakovi.md", "# Novákovi\n")
    write(ws / "data" / "pribehy" / "novakovi" / "lhota.md", "# Lhota\n")
    write(ws / "data" / "pozvanky.json", json.dumps(
        [{"id": "p1", "jmeno": "Teta Jana", "otisk": "ab12", "vytvoreno": "2026-12-01"}], ensure_ascii=False))
    git(ws, "add", "-A")
    git(ws, "commit", "-q", "-m", "texts")


def test_migrate_moves_stories_highlights_and_invites(czech_ws):
    from engine.core import invites
    add_texts(czech_ws)
    before = invites.load(czech_ws)
    steps = migrate_workspace(str(czech_ws), dry_run=True)["steps"]
    for step in ("data/pribeh.md -> data/story.md", "data/zajimavosti.md -> data/curiosities.md", "data/pribehy/ -> data/stories/",
                 "data/pozvanky.json -> data/invites.json (English keys)"):
        assert step in steps
    migrate_workspace(str(czech_ws))
    data = czech_ws / "data"
    assert not [n for n in ("pribeh.md", "zajimavosti.md", "pribehy", "pozvanky.json") if (data / n).exists()]
    assert (data / "story.md").read_text(encoding="utf-8").startswith("# Hlavní příběh")
    assert (data / "curiosities.md").is_file() and (data / "stories" / "novakovi" / "lhota.md").is_file()
    assert json.loads((data / "invites.json").read_text(encoding="utf-8")) == [
        {"id": "p1", "name": "Teta Jana", "hash": "ab12", "created": "2026-12-01"}]
    assert invites.load(czech_ws) == before
    assert "R  data/pribehy/novakovi.md -> data/stories/novakovi.md" in git(czech_ws, "status", "--porcelain")


def test_migrate_replaces_the_empty_files_init_creates(czech_ws):
    add_texts(czech_ws)
    write(czech_ws / "data" / "invites.json", "[]\n")
    write(czech_ws / "data" / "news.md", "# News\n\n")
    (czech_ws / "data" / "stories").mkdir()
    migrate_workspace(str(czech_ws))
    assert json.loads((czech_ws / "data" / "invites.json").read_text(encoding="utf-8"))[0]["id"] == "p1"
    assert "Nový zápis" in (czech_ws / "data" / "news.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name, text", [("story.md", "# Story\n\nOther text.\n"), ("curiosities.md", "# Facts\n\nOther.\n"),
                                        ("story.md", "# My own title\n"), ("news.md", "# One\n# Two\n"),
                                        ("stories/other.md", "# Other\n"), ("invites.json", '[{"id": "p9"}]')])
def test_migrate_refuses_when_both_spellings_have_content(czech_ws, name, text):
    add_texts(czech_ws)
    write(czech_ws / "data" / name, text)
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match="by hand first"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before


def test_an_invite_list_outside_git_stays_outside_git(czech_ws):
    """The list names the people who may open a private site; migrate must not stage it for the next commit."""
    add_texts(czech_ws)
    git(czech_ws, "rm", "-q", "--cached", "data/pozvanky.json")
    git(czech_ws, "commit", "-q", "-m", "untrack invites")
    res = migrate_workspace(str(czech_ws))
    assert json.loads((czech_ws / "data" / "invites.json").read_text(encoding="utf-8"))[0]["name"] == "Teta Jana"
    assert (czech_ws / "data" / "pozvanky.json.before-migrate").is_file()
    assert "data/invites.json" not in git(czech_ws, "diff", "--cached", "--name-only")
    assert any("data/invites.json" in n and "not staged" in n for n in res["notes"])


def test_migrate_refuses_to_put_private_invites_into_a_tracked_file(czech_ws):
    add_texts(czech_ws)
    write(czech_ws / "data" / "invites.json", "[]\n")
    git(czech_ws, "rm", "-q", "--cached", "data/pozvanky.json")
    git(czech_ws, "add", "data/invites.json")
    git(czech_ws, "commit", "-q", "-m", "private invites")
    with pytest.raises(ValueError, match="next commit"):
        migrate_workspace(str(czech_ws))
    assert (czech_ws / "data" / "invites.json").read_text(encoding="utf-8") == "[]\n"


def test_ignore_rules_follow_the_renamed_folders_and_files(czech_ws):
    """Scans that Git ignored must stay ignored under the new folder name, or the next commit could publish them."""
    write(czech_ws / ".gitignore", "pracovni/\ndokumenty/Velké skeny/\n!/zdroje/keep.jpg\nweb/public/zdroje/\n"
                                   "data/pozvanky.json\n")
    git(czech_ws, "commit", "-qam", "ignore")
    write(czech_ws / "dokumenty" / "Velké skeny" / "s1.tif", "large private scan")
    write(czech_ws / "data" / "pozvanky.json", '[{"id": "p1", "jmeno": "Teta Jana", "otisk": "ab12", "vytvoreno": "2026-12-01"}]')
    assert any("ignore rules" in s for s in migrate_workspace(str(czech_ws), dry_run=True)["steps"])
    migrate_workspace(str(czech_ws))
    assert (czech_ws / ".gitignore").read_text(encoding="utf-8").splitlines() == [
        "pracovni/", "dokumenty/Velké skeny/", "!/zdroje/keep.jpg", "web/public/zdroje/", "data/pozvanky.json",
        "work/", "documents/Velké skeny/", "!/sources/keep.jpg", "data/invites.json"]   # old rules stay until committed
    assert (czech_ws / "documents" / "Velké skeny" / "s1.tif").is_file()
    status = git(czech_ws, "status", "--porcelain", "--untracked-files=all")
    assert "s1.tif" not in status and "data/invites.json" not in status and "before-migrate" not in status


def test_mentions_left_covers_markdown_and_the_moved_data_files(czech_ws):
    write(czech_ws / "data" / "family-notes.md", "Scan in `dokumenty/listiny/r1.jpg`, story in data/pribehy/novakovi.md, page /pribehy/novakovi/.\n")
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "notes")
    assert migrate_workspace(str(czech_ws), dry_run=True)["mentions_left"]["data/family-notes.md"] == 2


def test_settings_that_name_a_moved_file_follow_it(czech_ws):
    """Book settings name story files as values and as keys; page addresses such as /pribehy/ stay."""
    add_texts(czech_ws)
    project = json.loads((czech_ws / "project.json").read_text(encoding="utf-8"))
    project["book"] = {"story_titles": {"data/pribehy/novakovi.md": "Mlýn"}, "omit_stories": ["data/pribehy/novakovi/lhota.md"],
                       "cover": "zdroje/r1.jpg"}
    project["lineages"] = [{"slug": "novakovi", "story": "/pribehy/novakovi/"}]
    write(czech_ws / "project.json", json.dumps(project, ensure_ascii=False))
    write(czech_ws / "data" / "exceptions.json", json.dumps({"e1": {"entity": "data/pribeh.md", "note": "see data/pribeh.md"}}))
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "book settings")
    migrate_workspace(str(czech_ws))
    project = json.loads((czech_ws / "project.json").read_text(encoding="utf-8"))
    assert project["book"] == {"story_titles": {"data/stories/novakovi.md": "Mlýn"},
                               "omit_stories": ["data/stories/novakovi/lhota.md"], "cover": "sources/r1.jpg"}
    assert project["lineages"][0]["story"] == "/pribehy/novakovi/" and project["layout"] == "english"
    assert json.loads((czech_ws / "data" / "exceptions.json").read_text())["e1"] == {
        "entity": "data/story.md", "note": "see data/pribeh.md"}


def staged_or_visible(ws):
    return git(ws, "status", "--porcelain", "--untracked-files=all")


@pytest.mark.parametrize("rule", ["data/{}", "{}", "**/{}"])
def test_ignored_private_files_stay_out_of_git_whatever_the_rule_looks_like(czech_ws, rule):
    """Stories, highlights, invites, parishes and news that Git ignored are neither staged nor visible afterwards."""
    names = ("pribeh.md", "zajimavosti.md", "novinky.md", "pozvanky.json", "fary.json",
             "pribehy/private/" if "/" in rule else "private/")   # a rule with a slash inside is anchored
    add_texts(czech_ws)
    git(czech_ws, "rm", "-q", "--cached", *(f"data/{n}" for n in names[:5]))
    write(czech_ws / ".gitignore", "pracovni/\n" + "".join(rule.format(n) + "\n" for n in names))
    git(czech_ws, "add", ".gitignore")
    git(czech_ws, "commit", "-q", "-m", "keep private files out")
    write(czech_ws / "data" / "pribehy" / "private" / "secret.md", "# Secret\n")
    assert staged_or_visible(czech_ws) == ""
    migrate_workspace(str(czech_ws))
    data = czech_ws / "data"
    for name in ("story.md", "curiosities.md", "news.md", "invites.json", "parishes.json", "stories/private/secret.md"):
        assert (data / name).is_file(), name
        assert f"data/{name}" not in staged_or_visible(czech_ws), name
    assert "before-migrate" not in staged_or_visible(czech_ws)
    assert "data/stories/novakovi.md" in staged_or_visible(czech_ws)   # the tracked story still moves with Git


def test_an_ignored_text_is_refused_when_its_new_name_is_tracked(czech_ws):
    git(czech_ws, "rm", "-q", "--cached", "data/novinky.md")
    write(czech_ws / ".gitignore", "pracovni/\ndata/novinky.md\n")
    write(czech_ws / "data" / "news.md", "# News\n")
    git(czech_ws, "add", ".gitignore", "data/news.md")
    git(czech_ws, "commit", "-q", "-m", "private news")
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match="next commit"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before


def test_a_failure_says_how_to_put_ignored_files_back(czech_ws, monkeypatch):
    import engine.core.migrate as m
    git(czech_ws, "rm", "-q", "--cached", "data/novinky.md")
    write(czech_ws / ".gitignore", "pracovni/\ndata/novinky.md\n")
    git(czech_ws, "commit", "-qam", "private news")
    original, real = snapshot(czech_ws), os.rename
    monkeypatch.setattr(m.os, "rename", lambda s, d: (_ for _ in ()).throw(PermissionError("busy"))
                        if str(s).endswith("pracovni") else real(s, d))
    with pytest.raises(ValueError, match=r"rename data/news\.md back to data/novinky\.md"):
        migrate_workspace(str(czech_ws))
    monkeypatch.setattr(m.os, "rename", real)
    git(czech_ws, "restore", "--source=HEAD", "--staged", "--worktree", "--", ".")
    (czech_ws / "data" / "news.md").rename(czech_ws / "data" / "novinky.md")
    assert snapshot(czech_ws) == original
    assert migrate_workspace(str(czech_ws))["steps"]


def test_settings_under_both_spellings_of_a_file_are_refused(czech_ws):
    project = json.loads((czech_ws / "project.json").read_text(encoding="utf-8"))
    project["book"] = {"story_titles": {"data/pribeh.md": "Old", "data/story.md": "New"}}
    write(czech_ws / "project.json", json.dumps(project))
    git(czech_ws, "commit", "-qam", "both")
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match=r"data/pribeh\.md.*data/story\.md"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before


def test_a_data_file_outside_git_that_needs_a_new_path_is_refused(czech_ws):
    write(czech_ws / "data" / "exceptions.json", json.dumps({"e1": {"entity": "data/pribeh.md"}}))
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match=r"data/exceptions\.json is not in Git"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before


def test_prose_that_starts_with_an_old_path_is_left_alone(czech_ws):
    add_texts(czech_ws)
    text = "data/pribehy/novakovi.md was reviewed yesterday"
    write(czech_ws / "data" / "exceptions.json", json.dumps({"e1": {"note": text, "entity": "data/pribehy/novakovi.md"}}))
    write(czech_ws / "data" / "zajimavosti.md", "See data/pribeh.md.\n")
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "note")
    res = migrate_workspace(str(czech_ws))
    assert json.loads((czech_ws / "data" / "exceptions.json").read_text())["e1"] == {
        "note": text, "entity": "data/stories/novakovi.md"}
    assert res["mentions_left"]["data/curiosities.md"] == 1 and "data/zajimavosti.md" not in res["mentions_left"]


# --- round 2: Git decides what stays ignored ---------------------------------------------------------------------
def private_invites(ws, rules="pracovni/\ndata/pozvanky.json\n"):
    add_texts(ws)
    git(ws, "rm", "-q", "--cached", "data/pozvanky.json")
    write(ws / ".gitignore", rules)
    git(ws, "add", ".gitignore")
    git(ws, "commit", "-q", "-m", "private invites")
    assert "pozvanky" not in staged_or_visible(ws)


def test_a_failure_before_the_invites_move_leaves_them_ignored(czech_ws, monkeypatch):
    import engine.core.migrate as m
    private_invites(czech_ws)
    real = m._git_ok

    def fail_on_mv(root, *args):
        if args[0] == "mv":
            raise OSError("disk full")
        real(root, *args)
    monkeypatch.setattr(m, "_git_ok", fail_on_mv)
    with pytest.raises(ValueError, match="disk full"):
        migrate_workspace(str(czech_ws))
    assert (czech_ws / "data" / "pozvanky.json").is_file() and "pozvanky" not in staged_or_visible(czech_ws)


def test_a_root_rule_that_shows_the_new_name_does_not_win(czech_ws):
    """The copied rules come last, so an earlier !rule in the same file cannot show the renamed file."""
    private_invites(czech_ws, "pracovni/\ndata/pozvanky.json\n!data/invites.json\n")
    migrate_workspace(str(czech_ws))
    assert (czech_ws / "data" / "invites.json").is_file() and "invites" not in staged_or_visible(czech_ws)


def test_a_nested_gitignore_that_shows_the_new_name_is_refused(czech_ws):
    private_invites(czech_ws)
    write(czech_ws / "data" / ".gitignore", "!invites.json\n")
    git(czech_ws, "add", "data/.gitignore")
    git(czech_ws, "commit", "-q", "-m", "nested")
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match=r"would no longer be ignored.*data/invites\.json"):
        migrate_workspace(str(czech_ws), dry_run=True)
    with pytest.raises(ValueError, match="would no longer be ignored"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before


def test_local_exclusions_stay_local_and_no_file_name_reaches_gitignore(czech_ws):
    write(czech_ws / "zdroje" / "Private Name 1901.jpg", "scan")
    exclude = Path(git(czech_ws, "rev-parse", "--git-path", "info/exclude").strip())
    exclude = exclude if exclude.is_absolute() else czech_ws / exclude
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("zdroje/Private Name 1901.jpg\n", encoding="utf-8")
    assert staged_or_visible(czech_ws) == ""
    migrate_workspace(str(czech_ws))
    assert "Private" not in (czech_ws / ".gitignore").read_text(encoding="utf-8")
    assert "Private" not in git(czech_ws, "diff", "--cached")
    assert (czech_ws / "sources" / "Private Name 1901.jpg").is_file()
    assert "Private" not in staged_or_visible(czech_ws)
    assert "sources/Private Name 1901.jpg" in exclude.read_text(encoding="utf-8")


def test_settings_with_spaces_follow_a_moved_story(czech_ws):
    add_texts(czech_ws)
    write(czech_ws / "data" / "pribehy" / "Family history.md", "# History\n")
    project = json.loads((czech_ws / "project.json").read_text(encoding="utf-8"))
    project["book"] = {"omit_stories": ["data/pribehy/Family history.md", "data/pribehy/novakovi.md was read"]}
    write(czech_ws / "project.json", json.dumps(project))
    git(czech_ws, "add", "-A")
    git(czech_ws, "commit", "-q", "-m", "spaces")
    migrate_workspace(str(czech_ws))
    book = json.loads((czech_ws / "project.json").read_text(encoding="utf-8"))["book"]
    assert book["omit_stories"] == ["data/stories/Family history.md", "data/pribehy/novakovi.md was read"]


def test_a_file_name_with_brackets_is_not_taken_for_a_tracked_one(czech_ws):
    write(czech_ws / "data" / "record1.json", "{}")
    git(czech_ws, "add", "data/record1.json")
    git(czech_ws, "commit", "-q", "-m", "tracked")
    write(czech_ws / "data" / "record[1].json", json.dumps({"scan": "zdroje/r1.jpg"}))
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match=r"record\[1\]\.json is not in Git"):
        migrate_workspace(str(czech_ws))
    assert snapshot(czech_ws) == before


def test_a_tracked_parish_file_under_an_ignore_rule_is_converted_and_staged(czech_ws):
    write(czech_ws / ".gitignore", "pracovni/\ndata/fary.json\n")
    git(czech_ws, "commit", "-qam", "rule for a tracked file")
    assert migrate_workspace(str(czech_ws), dry_run=True)["steps"]
    migrate_workspace(str(czech_ws))
    assert "data/parishes.json" in git(czech_ws, "diff", "--cached", "--name-only")


def test_a_workspace_outside_git_is_told_to_use_its_backup(tmp_path, monkeypatch):
    import engine.core.migrate as m
    ws = tmp_path / "plain"
    write(ws / "project.json", json.dumps({"schema_version": 1, "id": "rodina"}))
    write(ws / "zdroje" / "r1.jpg", "scan")
    write(ws / "data" / "pozvanky.json", json.dumps([{"id": "p1", "jmeno": "Teta Jana", "otisk": "ab", "vytvoreno": "x"}]))
    write(ws / "pracovni" / "engine.sqlite", "db")
    real = os.rename
    monkeypatch.setattr(m.os, "rename", lambda s, d: (_ for _ in ()).throw(PermissionError("busy"))
                        if str(s).endswith("pracovni") else real(s, d))
    with pytest.raises(ValueError) as exc:
        migrate_workspace(str(ws))
    text = str(exc.value)
    assert "backup" in text and "git restore" not in text and "data/invites.json" in text


# --- escalation ruling: every ignored path, old and new, fail closed ------------------------------------------------
def commit_all(ws, message):
    git(ws, "add", "-A")
    git(ws, "commit", "-q", "-m", message)


def test_a_file_shown_by_an_exception_inside_the_new_folder_is_refused(czech_ws):
    write(czech_ws / "data" / ".gitignore", "pribehy/\nstories/*\n!stories/private.md\n")
    commit_all(czech_ws, "folder rules")
    write(czech_ws / "data" / "pribehy" / "private.md", "# Private\n")
    assert staged_or_visible(czech_ws) == ""
    before = snapshot(czech_ws)
    with pytest.raises(ValueError, match=r"would no longer be ignored.*data/stories/private\.md"):
        migrate_workspace(str(czech_ws), dry_run=True)
    assert snapshot(czech_ws) == before


def test_a_copied_exception_that_shows_an_old_file_is_refused(czech_ws):
    write(czech_ws / ".gitignore", "pracovni/\n!pribeh.md\nzdroje/story.md\n")
    commit_all(czech_ws, "rules")
    write(czech_ws / "zdroje" / "story.md", "private")
    assert staged_or_visible(czech_ws) == ""
    with pytest.raises(ValueError, match=r"would no longer be ignored.*zdroje/story\.md"):
        migrate_workspace(str(czech_ws), dry_run=True)


def test_a_copied_exception_that_shows_an_unrelated_file_is_refused(czech_ws):
    write(czech_ws / ".gitignore", "pracovni/\n*.json\n!pozvanky.json\n")
    commit_all(czech_ws, "rules")
    write(czech_ws / "archive" / "invites.json", "[]")
    assert staged_or_visible(czech_ws) == ""
    with pytest.raises(ValueError, match=r"would no longer be ignored.*archive/invites\.json"):
        migrate_workspace(str(czech_ws), dry_run=True)


def test_the_check_uses_the_workspace_ignore_case_setting(czech_ws):
    private_invites(czech_ws)
    git(czech_ws, "config", "core.ignoreCase", "true")
    write(czech_ws / "data" / ".gitignore", "!INVITES.JSON\n")
    commit_all(czech_ws, "nested")
    with pytest.raises(ValueError, match="would no longer be ignored"):
        migrate_workspace(str(czech_ws), dry_run=True)


def test_a_symlinked_gitignore_does_not_count_as_protection(czech_ws, tmp_path):
    add_texts(czech_ws)
    excludes = tmp_path / "excludes"
    excludes.write_text("pozvanky.json\n", encoding="utf-8")
    git(czech_ws, "config", "core.excludesFile", str(excludes))   # protected only by a rule migrate cannot copy
    git(czech_ws, "rm", "-q", "--cached", "data/pozvanky.json")
    git(czech_ws, "commit", "-q", "-m", "private invites")
    (tmp_path / "rules").write_text("invites.json\n", encoding="utf-8")
    os.symlink(tmp_path / "rules", czech_ws / "data" / ".gitignore")
    assert "pozvanky" not in staged_or_visible(czech_ws)
    with pytest.raises(ValueError, match=r"would no longer be ignored.*data/invites\.json"):
        migrate_workspace(str(czech_ws), dry_run=True)


def test_a_failed_git_listing_stops_migrate(czech_ws, monkeypatch):
    import engine.core.migrate as m
    private_invites(czech_ws)
    real = m._git
    monkeypatch.setattr(m, "_git", lambda root, *a, **k: subprocess.CompletedProcess(a, 128, "", "boom")
                        if "ls-files" in a and "--ignored" in a else real(root, *a, **k))
    with pytest.raises(ValueError, match="could not list the files Git ignores"):
        migrate_workspace(str(czech_ws), dry_run=True)


def test_copied_rules_keep_their_order_after_an_existing_exception(czech_ws):
    write(czech_ws / ".gitignore", "pracovni/\nzdroje/*\n!zdroje/keep.jpg\n!sources/keep.jpg\n")
    commit_all(czech_ws, "rules")
    write(czech_ws / "zdroje" / "keep.jpg", "visible on purpose")
    assert "zdroje/keep.jpg" in staged_or_visible(czech_ws)
    migrate_workspace(str(czech_ws))
    assert (czech_ws / ".gitignore").read_text(encoding="utf-8").splitlines()[-2:] == ["sources/*", "!sources/keep.jpg"]
    assert "sources/keep.jpg" in staged_or_visible(czech_ws)


def test_a_large_ignored_work_folder_is_not_listed_file_by_file(czech_ws, monkeypatch):
    import engine.core.migrate as m
    for i in range(50):
        write(czech_ws / "pracovni" / "cache" / f"{i}.html", "x")
    seen = []
    real = m._still_ignored
    monkeypatch.setattr(m, "_still_ignored", lambda root, g, e, units, extra: seen.append(units) or real(root, g, e, units, extra))
    migrate_workspace(str(czech_ws), dry_run=True)
    assert ("pracovni/", True) in seen[0] and not any(rel.startswith("pracovni/cache/") for rel, _ in seen[0])
