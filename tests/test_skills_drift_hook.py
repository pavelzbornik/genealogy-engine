"""Pre-commit check: workspace skills must match the engine's skills."""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.hooks import check_staged
from engine.core.skills_sync import skills_drift, sync_skills


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _init_ws(tmp_path, *, synced=True):
    root = tmp_path / "ws"
    root.mkdir()
    (root / "project.json").write_text(
        json.dumps({"id": "test", "name": "Test", "adapters": ["global"]}), encoding="utf-8"
    )
    (root / "README.md").write_text("# Test\n", encoding="utf-8")
    if synced:
        sync_skills(str(root))
    _git(root, "init")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")
    return root


def _touch_readme(root):
    (root / "README.md").write_text("# Test\n\nMore.\n", encoding="utf-8")
    _git(root, "add", "README.md")


def test_synced_workspace_has_no_drift(tmp_path):
    root = _init_ws(tmp_path)
    assert skills_drift(str(root)) == []
    _touch_readme(root)
    res = check_staged(str(root))
    assert res["ok"] is True
    assert res["warnings"] == []


def test_workspace_without_managed_skills_is_not_checked(tmp_path):
    root = _init_ws(tmp_path, synced=False)
    assert skills_drift(str(root)) == []
    _touch_readme(root)
    assert check_staged(str(root))["ok"] is True


def test_stale_skill_file_blocks_a_commit_that_stages_skills(tmp_path):
    root = _init_ws(tmp_path)
    skill = root / ".agents" / "skills" / "genealogy-core" / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "\nLocal edit.\n", encoding="utf-8")
    assert skills_drift(str(root)) == [".agents/skills/genealogy-core/SKILL.md"]
    _git(root, "add", ".agents/skills")
    res = check_staged(str(root))
    assert res["ok"] is False
    assert any("genealogy-core/SKILL.md" in e and "skills sync" in e for e in res["errors"])


def test_missing_skill_file_and_pointer_count_as_drift(tmp_path):
    root = _init_ws(tmp_path)
    core = root / ".agents" / "skills" / "genealogy-core"
    extra = sorted(p.name for p in core.iterdir() if p.name != "SKILL.md")
    assert extra, "engine genealogy-core is expected to ship more than SKILL.md"
    (core / extra[0]).unlink()
    (root / ".claude" / "skills" / "genealogy-fs" / "SKILL.md").unlink()
    assert skills_drift(str(root)) == [
        f".agents/skills/genealogy-core/{extra[0]}",
        ".claude/skills/genealogy-fs/SKILL.md",
    ]


def test_engine_gitlink_bump_without_sync_is_blocked(tmp_path):
    root = _init_ws(tmp_path)
    _git(root, "rm", "-q", ".agents/skills/genealogy-web/SKILL.md")
    _git(root, "commit", "-q", "-m", "drop a skill file")
    sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{sha},vendor/engine")
    res = check_staged(str(root))
    assert res["ok"] is False
    assert any("genealogy-web/SKILL.md" in e for e in res["errors"])


def test_drift_only_warns_on_unrelated_commits(tmp_path):
    root = _init_ws(tmp_path)
    (root / ".agents" / "skills" / "genealogy-web" / "SKILL.md").unlink()
    _touch_readme(root)
    res = check_staged(str(root))
    assert res["ok"] is True
    assert any("genealogy-web/SKILL.md" in w and "skills sync" in w for w in res["warnings"])


def test_synced_but_unstaged_skills_still_block_an_engine_bump(tmp_path):
    root = _init_ws(tmp_path)
    skill = root / ".agents" / "skills" / "genealogy-web" / "SKILL.md"
    good = skill.read_bytes()
    skill.write_text("stale\n", encoding="utf-8")
    _git(root, "add", ".agents/skills")
    _git(root, "commit", "-m", "stale skill")
    skill.write_bytes(good)  # synced in the working tree, never staged
    sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{sha},vendor/engine")
    res = check_staged(str(root))
    assert res["ok"] is False
    assert any("genealogy-web/SKILL.md" in e for e in res["errors"])


def test_crlf_copy_of_a_skill_is_not_drift(tmp_path):
    root = _init_ws(tmp_path)
    skill = root / ".agents" / "skills" / "genealogy-web" / "SKILL.md"
    skill.write_bytes(skill.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert skills_drift(str(root)) == []


def test_workspace_without_engine_pointers_is_not_flagged(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    (root / "project.json").write_text(json.dumps({"id": "t", "adapters": ["global"]}), encoding="utf-8")
    sync_skills(str(root), claude_pointers=False)
    custom = root / ".claude" / "skills" / "my-own"
    custom.mkdir(parents=True)
    (custom / "SKILL.md").write_text("---\nname: my-own\n---\n", encoding="utf-8")
    assert skills_drift(str(root)) == []


def test_broken_project_json_does_not_crash_the_drift_check(tmp_path):
    root = _init_ws(tmp_path)
    (root / "project.json").write_text("{ broken", encoding="utf-8")
    assert skills_drift(str(root)) == []


def test_other_submodule_bump_only_warns(tmp_path):
    root = _init_ws(tmp_path)
    _git(root, "rm", "-q", ".agents/skills/genealogy-web/SKILL.md")
    _git(root, "commit", "-q", "-m", "drop a skill file")
    sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{sha},vendor/other")
    res = check_staged(str(root), engine_path="vendor/engine")
    assert res["ok"] is True
    assert any("SKILLS DRIFT" in w for w in res["warnings"])
    assert check_staged(str(root), engine_path="vendor/other")["ok"] is False


def test_hook_check_cli_prints_warnings(tmp_path):
    root = _init_ws(tmp_path)
    (root / ".agents" / "skills" / "genealogy-web" / "SKILL.md").unlink()
    _touch_readme(root)
    proc = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", os.path.join(ROOT, "cli.py"), "--root", str(root), "hook", "check"],
        capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "SKILLS DRIFT" in proc.stdout + proc.stderr
