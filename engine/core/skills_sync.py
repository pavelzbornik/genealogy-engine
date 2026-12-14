"""Synchronize canonical genealogy-engine skills into a family repository.

Copies skills matching `project.json -> adapters` from `engine/skills/` into
`<workspace>/.agents/skills/<name>/` and mirrors lightweight Claude Code
pointer stubs into `<workspace>/.claude/skills/<name>/SKILL.md`.

Never touches custom local family skills outside `.engine_managed.json`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .storage import read_json, write_json_atomic

ENGINE_SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
MANAGED_MARKER = ".engine_managed.json"

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n", re.S)


def load_skill_manifest() -> Dict[str, Any]:
    path = ENGINE_SKILLS_DIR / "manifest.json"
    if not path.is_file():
        return {"schema_version": 1, "skills": []}
    return json.loads(path.read_text(encoding="utf-8"))


def list_available_skills(adapters: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """Return skills from engine/skills/manifest.json filtered by adapters (or all if adapters is None)."""
    manifest = load_skill_manifest()
    skills = list(manifest.get("skills") or [])
    if adapters is None:
        return skills
    adapter_set = {str(a).strip().lower() for a in adapters if str(a).strip()}
    return [
        s for s in skills
        if str(s.get("group") or "common").lower() == "common"
        or str(s.get("group") or "").lower() in adapter_set
    ]


def _extract_frontmatter_block(skill_md_text: str) -> str:
    m = _FRONTMATTER_RE.match(skill_md_text)
    if not m:
        raise ValueError("SKILL.md is missing YAML frontmatter block")
    return m.group(1).strip()


def _write_text_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _sync_skill_dir(src_dir: Path, dst_dir: Path) -> bool:
    """Copy skill directory contents deterministically; return True if any file changed."""
    changed = False
    dst_dir.mkdir(parents=True, exist_ok=True)
    for root, _, filenames in os.walk(src_dir):
        rel_dir = Path(root).relative_to(src_dir)
        for fn in sorted(filenames):
            src_file = Path(root) / fn
            dst_file = dst_dir / rel_dir / fn
            src_bytes = src_file.read_bytes()
            if dst_file.is_file() and dst_file.read_bytes() == src_bytes:
                continue
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            dst_file.write_bytes(src_bytes)
            changed = True
    return changed


def sync_skills(
    workspace_root: str,
    *,
    adapters: Optional[Sequence[str]] = None,
    claude_pointers: bool = True,
    dry_run: bool = False,
    prune: bool = False,
) -> Dict[str, Any]:
    """Install/update engine skills for `workspace_root` according to `project.json -> adapters`."""
    ws = Path(workspace_root).resolve()
    proj_cfg = read_json(str(ws / "project.json"), {}) or {}
    if adapters is not None:
        eff_adapters = [str(a).strip().lower() for a in adapters if str(a).strip()]
    else:
        raw_ad = proj_cfg.get("adapters")
        eff_adapters = [str(a).strip().lower() for a in (raw_ad if isinstance(raw_ad, list) else ["global"]) if str(a).strip()]

    selected = list_available_skills(eff_adapters)
    selected_names = [str(s["name"]) for s in selected]

    agents_skills_dir = ws / ".agents" / "skills"
    claude_skills_dir = ws / ".claude" / "skills"
    marker_path = agents_skills_dir / MANAGED_MARKER
    prev_managed_doc = read_json(str(marker_path), {}) or {}
    prev_managed = list(prev_managed_doc.get("managed_skills") or [])

    updated: List[str] = []
    unchanged: List[str] = []
    pruned: List[str] = []

    if not dry_run:
        agents_skills_dir.mkdir(parents=True, exist_ok=True)
        if claude_pointers:
            claude_skills_dir.mkdir(parents=True, exist_ok=True)

    for skill in selected:
        name = str(skill["name"])
        src_dir = ENGINE_SKILLS_DIR / name
        src_md = src_dir / "SKILL.md"
        if not src_md.is_file():
            raise FileNotFoundError(f"Engine skill source missing: {src_md}")

        dst_dir = agents_skills_dir / name
        skill_text = src_md.read_text(encoding="utf-8")
        fm = _extract_frontmatter_block(skill_text)
        pointer_text = f"---\n{fm}\n---\n\nRead `.agents/skills/{name}/SKILL.md` and follow it.\n"
        pointer_path = claude_skills_dir / name / "SKILL.md"

        if dry_run:
            dst_md = dst_dir / "SKILL.md"
            same_main = dst_md.is_file() and dst_md.read_text(encoding="utf-8") == skill_text
            same_ptr = (not claude_pointers) or (pointer_path.is_file() and pointer_path.read_text(encoding="utf-8") == pointer_text)
            if same_main and same_ptr:
                unchanged.append(name)
            else:
                updated.append(name)
            continue

        dir_changed = _sync_skill_dir(src_dir, dst_dir)
        ptr_changed = False
        if claude_pointers:
            if not pointer_path.is_file() or pointer_path.read_text(encoding="utf-8") != pointer_text:
                _write_text_lf(pointer_path, pointer_text)
                ptr_changed = True
        if dir_changed or ptr_changed:
            updated.append(name)
        else:
            unchanged.append(name)

    if prune:
        selected_set = set(selected_names)
        for old_name in prev_managed:
            if old_name in selected_set:
                continue
            pruned.append(old_name)
            if not dry_run:
                old_agent_dir = agents_skills_dir / old_name
                if old_agent_dir.is_dir():
                    shutil.rmtree(old_agent_dir)
                old_claude_dir = claude_skills_dir / old_name
                if old_claude_dir.is_dir():
                    shutil.rmtree(old_claude_dir)

    if not dry_run:
        write_json_atomic(str(marker_path), {
            "schema_version": 1,
            "adapters": eff_adapters,
            "managed_skills": sorted(selected_names),
        })

    return {
        "workspace": str(ws),
        "adapters": eff_adapters,
        "dry_run": dry_run,
        "selected": selected_names,
        "updated": updated,
        "unchanged": unchanged,
        "pruned": pruned,
    }


def _expected_skill_files(ws: Path) -> Dict[str, bytes]:
    """Map each workspace skill path a sync would write to its expected bytes; {} if not managed."""
    agents_skills_dir = ws / ".agents" / "skills"
    if not (agents_skills_dir / MANAGED_MARKER).is_file():
        return {}
    try:
        proj_cfg = read_json(str(ws / "project.json"), {}) or {}
    except (ValueError, UnicodeDecodeError):
        return {}
    raw_ad = proj_cfg.get("adapters") if isinstance(proj_cfg, dict) else None
    adapters = [str(a).strip().lower() for a in (raw_ad if isinstance(raw_ad, list) else ["global"]) if str(a).strip()]
    selected = [str(s["name"]) for s in list_available_skills(adapters)]
    # Workspaces synced with --no-claude-pointers have none of the engine's pointers.
    pointers = any((ws / ".claude" / "skills" / name / "SKILL.md").is_file() for name in selected)

    expected: Dict[str, bytes] = {}
    for name in selected:
        src_dir = ENGINE_SKILLS_DIR / name
        for src_file in sorted(p for p in src_dir.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            expected[f".agents/skills/{name}/{src_file.relative_to(src_dir).as_posix()}"] = src_file.read_bytes()
        if pointers:
            fm = _extract_frontmatter_block((src_dir / "SKILL.md").read_text(encoding="utf-8"))
            expected[f".claude/skills/{name}/SKILL.md"] = (
                f"---\n{fm}\n---\n\nRead `.agents/skills/{name}/SKILL.md` and follow it.\n"
            ).encode("utf-8")
    return expected


def _lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def skills_drift(workspace_root: str, index_blobs: Optional[Dict[str, str]] = None) -> List[str]:
    """Return workspace skill files that `sync_skills` would add or change.

    Only workspaces that hold engine-managed skills (`.agents/skills/.engine_managed.json`)
    are checked, and Claude pointers only when the workspace has them. Extra local files
    are ignored, since a sync leaves them alone, and CRLF line endings count as equal.
    With `index_blobs` (path -> blob SHA from `git ls-files -s`), the Git index is
    compared instead of the working tree.
    """
    ws = Path(workspace_root).resolve()
    drift: List[str] = []
    for rel, want in _expected_skill_files(ws).items():
        if index_blobs is not None:
            have = index_blobs.get(rel)
            ok = have is not None and have in (_git_blob_sha(want), _git_blob_sha(_lf(want)))
        else:
            dst = ws / rel
            ok = dst.is_file() and _lf(dst.read_bytes()) == _lf(want)
        if not ok:
            drift.append(rel)
    return sorted(drift)
