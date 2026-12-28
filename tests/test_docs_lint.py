"""Tests for executable agent-facing documentation & skill linter (`engine.core.docs_lint`)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main as cli_main  # noqa: E402
from engine.core.docs_lint import lint_workspace_docs  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402


def _make_clean_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    init_workspace(
        str(ws),
        project_id="demo",
        name="Demo Tree",
        locale="en",
        root_name="Jane Doe",
        build_db=False,
    )
    (ws / "AGENTS.md").write_text("# Demo\n\nFollow `project.json`.\n", encoding="utf-8")
    (ws / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    return ws


def test_clean_workspace_passes_docs_lint(tmp_path: Path):
    ws = _make_clean_ws(tmp_path)
    res = lint_workspace_docs(str(ws), max_root_bytes=4096)
    assert res["ok"], res["issues"]
    assert res["files_checked"] >= 2


def test_detects_broken_paths_windows_paths_and_claude_drift(tmp_path: Path):
    ws = _make_clean_ws(tmp_path)
    (ws / "AGENTS.md").write_text(
        "# Rules\n\nSee `tools/nonexistent.py` and [missing](docs/nope.md) and C:\\Users\\foo\\bar.md.\n",
        encoding="utf-8",
    )
    # Break a Claude pointer
    claude_core = ws / ".claude" / "skills" / "genealogy-core" / "SKILL.md"
    claude_core.write_text("---\nname: genealogy-core\ndescription: stale\n---\nWrong body.\n", encoding="utf-8")
    # Add an orphan Claude skill
    orphan = ws / ".claude" / "skills" / "ghost-skill"
    orphan.mkdir(parents=True, exist_ok=True)
    (orphan / "SKILL.md").write_text("---\nname: ghost-skill\ndescription: x\n---\nHi\n", encoding="utf-8")

    res = lint_workspace_docs(str(ws), max_root_bytes=20)
    assert not res["ok"]
    codes = {item["code"] for item in res["issues"]}
    assert "root_budget_exceeded" in codes
    assert "broken_path" in codes
    assert "broken_link" in codes
    assert "windows_path" in codes
    assert "claude_pointer_frontmatter_drift" in codes
    assert "claude_pointer_target_missing" in codes
    assert "orphan_claude_pointer" in codes


def test_cli_skills_check_exit_codes(tmp_path: Path, capsys):
    ws = _make_clean_ws(tmp_path)
    assert cli_main(["--root", str(ws), "skills", "check", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True

    assert cli_main(["--root", str(ws), "skills", "check", "--max-root-bytes", "5"]) == 1
    out = capsys.readouterr().out
    assert "root_budget_exceeded" in out


def test_engine_bundled_skills_have_valid_frontmatter_and_no_windows_paths(tmp_path: Path):
    # Lint engine's own canonical skills library via a fresh scaffold with all adapters
    ws = tmp_path / "all_adapters"
    init_workspace(
        str(ws),
        project_id="all",
        name="All Adapters",
        locale="en",
        root_name="Jane Doe",
        build_db=False,
    )
    from engine.core.skills_sync import sync_skills
    sync_skills(str(ws), adapters=["cz", "at", "de", "fr", "it", "global"])
    res = lint_workspace_docs(str(ws), check_paths=False)
    assert res["ok"], res["issues"]
    # Keep bundled core/web/common skills concise so they stay within tight context budgets.
    for name in ("genealogy-core", "genealogy-web", "genealogy-fs", "genealogy-places", "genealogy-requests"):
        size = (ws / ".agents" / "skills" / name / "SKILL.md").stat().st_size
        assert size <= 5120, f"{name}/SKILL.md is {size} B (budget <= 5120 B)"
    # Workspaces that use the Czech adapter lint each synced skill against 7500 B; longer guidance goes into
    # reference files beside SKILL.md (archives-cz/indexes.md), which the budget does not count.
    size = (ws / ".agents" / "skills" / "archives-cz" / "SKILL.md").stat().st_size
    assert size <= 7500, f"archives-cz/SKILL.md is {size} B (budget <= 7500 B)"


def test_skills_of_a_czech_and_austrian_workspace_leave_room_for_its_own_texts(tmp_path: Path):
    # Such a workspace caps AGENTS.md, CLAUDE.md and all synced SKILL.md files together at 38,500 B. Its root files
    # take about 3,400 B. Over that cap it refuses a rollout, so move detail into reference files, which don't count.
    from engine.core.skills_sync import sync_skills
    (tmp_path / "project.json").write_text(json.dumps({"adapters": ["cz", "at", "global"]}), encoding="utf-8")
    sync_skills(str(tmp_path))
    sizes = {p.parent.name: p.stat().st_size for p in (tmp_path / ".agents" / "skills").glob("*/SKILL.md")}
    assert {"archives-at", "archives-cz", "genealogy-core", "genealogy-web"} <= set(sizes)
    assert sum(sizes.values()) <= 35_000, sizes
