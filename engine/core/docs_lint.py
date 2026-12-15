"""Executable linter for agent-facing documentation and skills.

Checks a workspace's `AGENTS.md`, `CLAUDE.md`, `.agents/skills/*/SKILL.md`, and
`.claude/skills/*/SKILL.md` for mechanical defects:
  1. Valid YAML frontmatter (`name` matches directory name, non-empty `description`).
  2. `.claude/skills/<name>/SKILL.md` pointer parity with `.agents/skills/<name>/SKILL.md`
     (and no orphan `.claude/skills/` directories).
  3. Zero broken local file references (markdown links or inline code paths to `tools/`,
     `docs/`, `data/`, `.agents/`, `.claude/`, `vendor/`, `tests/`).
  4. Zero hardcoded Windows drive paths (`C:\\...`, `D:\\...`) in portable agent docs/skills.
  5. Optional byte-size budgets (`max_root_bytes`, `max_skill_bytes`, `max_total_bytes`)
     to prevent unstructured prose bloat from creeping back in.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", re.S)
_FENCED_CODE_RE = re.compile(r"```.*?```", re.S)
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:\\[^\s`\"')>]+)")

# Repo-relative path prefixes worth verifying when referenced in inline code spans.
_CHECKED_PREFIXES = (
    "tools/",
    "docs/",
    "data/",
    ".agents/",
    ".claude/",
    ".codex/",
    "vendor/",
    "tests/",
)
# Path tokens that represent examples, templates, or runtime/gitignored artifacts.
_SKIP_TOKENS = ("<", ">", "*", "...", "…", "{", "}", "$", "YYYY", "NNNN", "XXXX")
# Known canonical files that may legitimately be absent in a minimal/fresh workspace
# unless created (or wildcard-like template references).
_SKIP_EXACT = {
    "data/news.md",
    "data/novinky.md",
    "data/story.md",
    "data/pribeh.md",
    "data/curiosities.md",
    "data/zajimavosti.md",
    "data/invites.json",
    "data/pozvanky.json",
    "data/fary.json",
    "data/exceptions.json",
    "data/legacy_record_links.json",
    "data/branches.json",
    "data/documents.json",
    "data/surnames.json",
    "data/places.json",
    "data/addresses.json",
    "data/volumes.json",
    "data/persons/",
    "data/events/",
    "data/records/",
    "data/relationships/",
    "data/research/",
    "data/log/",
    "data/stories/",
    "data/pribehy/",
    "vendor/engine",
    "vendor/engine/cli.py",
}


def _parse_frontmatter(text: str) -> Tuple[Optional[str], Dict[str, str], str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None, {}, text
    raw_fm = m.group(1).strip()
    body = m.group(2)
    fields: Dict[str, str] = {}
    current_key: Optional[str] = None
    for line in raw_fm.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace() and ":" in line:
            k, v = line.split(":", 1)
            current_key = k.strip()
            fields[current_key] = v.strip().strip("\"'")
        elif current_key is not None:
            fields[current_key] = (fields[current_key] + " " + line.strip()).strip()
    return raw_fm, fields, body


def _strip_fences(text: str) -> str:
    return _FENCED_CODE_RE.sub("", text)


def _is_placeholder_path(token: str) -> bool:
    if any(bad in token for bad in _SKIP_TOKENS):
        return True
    if token.endswith((".example", ".sample")):
        return True
    return False


def _extract_code_paths(text: str) -> List[str]:
    found: List[str] = []
    for m in _INLINE_CODE_RE.finditer(text):
        span = m.group(1).strip()
        for tok in re.split(r"[\s,;()]+", span):
            tok = tok.strip("\"'")
            if not tok or "://" in tok:
                continue
            # Strip trailing punctuation or anchor
            tok = tok.split("#", 1)[0].rstrip(".,;:")
            if not any(tok.startswith(pref) for pref in _CHECKED_PREFIXES):
                continue
            if _is_placeholder_path(tok):
                continue
            found.append(tok)
    return found


def _extract_md_links(text: str) -> List[str]:
    found: List[str] = []
    for m in _MD_LINK_RE.finditer(text):
        target = m.group(1).strip()
        if not target or target.startswith(("#", "/", "http://", "https://", "mailto:")):
            continue
        path_part = target.split("#", 1)[0].split("?", 1)[0]
        if not path_part or _is_placeholder_path(path_part):
            continue
        found.append(path_part)
    return found


def _check_file_refs(
    ws: Path,
    doc_path: Path,
    text: str,
    *,
    check_workspace_paths: bool = True,
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    rel_doc = doc_path.relative_to(ws).as_posix()
    body = _strip_fences(text)

    # 1. Hardcoded Windows paths
    for m in _WIN_PATH_RE.finditer(body):
        issues.append({
            "severity": "error",
            "code": "windows_path",
            "file": rel_doc,
            "message": f"Hardcoded Windows path '{m.group(1)}' in {rel_doc}",
        })

    # 2. Markdown relative links
    for link in _extract_md_links(body):
        resolved = (doc_path.parent / link).resolve()
        if not resolved.exists():
            issues.append({
                "severity": "error",
                "code": "broken_link",
                "file": rel_doc,
                "message": f"Broken relative link '{link}' in {rel_doc}",
            })

    # 3. Inline code repo-relative paths (workspace mode only)
    if check_workspace_paths:
        seen = set()
        for ref in _extract_code_paths(body):
            if ref in seen or ref in _SKIP_EXACT:
                continue
            seen.add(ref)
            # Only verify concrete file paths (with extension) or existing dir roots
            target = ws / ref
            if target.exists():
                continue
            # Also allow referencing engine modules via vendor/engine/
            if ref.startswith("engine/") and (ws / "vendor" / "engine" / ref).exists():
                continue
            issues.append({
                "severity": "error",
                "code": "broken_path",
                "file": rel_doc,
                "message": f"Referenced path '{ref}' does not exist (cited in {rel_doc})",
            })
    return issues


def lint_workspace_docs(
    workspace_root: str,
    *,
    max_root_bytes: Optional[int] = None,
    max_skill_bytes: Optional[int] = None,
    max_total_bytes: Optional[int] = None,
    check_claude_parity: bool = True,
    check_paths: bool = True,
    exclude_skills: Sequence[str] = (),
) -> Dict[str, Any]:
    """Lint AGENTS.md, CLAUDE.md, and `.agents/skills/` + `.claude/skills/` in a workspace."""
    ws = Path(workspace_root).resolve()
    issues: List[Dict[str, Any]] = []
    sizes: Dict[str, int] = {}
    excluded = set(exclude_skills)

    agents_md = ws / "AGENTS.md"
    if agents_md.is_file():
        raw = agents_md.read_bytes()
        sizes["AGENTS.md"] = len(raw)
        if max_root_bytes is not None and len(raw) > max_root_bytes:
            issues.append({
                "severity": "error",
                "code": "root_budget_exceeded",
                "file": "AGENTS.md",
                "message": f"AGENTS.md is {len(raw)} bytes (budget: {max_root_bytes})",
            })
        text = raw.decode("utf-8", errors="replace")
        if check_paths:
            issues.extend(_check_file_refs(ws, agents_md, text, check_workspace_paths=True))

    claude_md = ws / "CLAUDE.md"
    if claude_md.is_file():
        sizes["CLAUDE.md"] = claude_md.stat().st_size

    agents_skills_dir = ws / ".agents" / "skills"
    claude_skills_dir = ws / ".claude" / "skills"

    agent_skills: Dict[str, Path] = {}
    if agents_skills_dir.is_dir():
        for entry in sorted(agents_skills_dir.iterdir()):
            if entry.is_dir() and not entry.name.startswith(".") and entry.name not in excluded:
                agent_skills[entry.name] = entry / "SKILL.md"

    claude_skills: Dict[str, Path] = {}
    if claude_skills_dir.is_dir():
        for entry in sorted(claude_skills_dir.iterdir()):
            if entry.is_dir() and not entry.name.startswith(".") and entry.name not in excluded:
                claude_skills[entry.name] = entry / "SKILL.md"

    for name, skill_md in agent_skills.items():
        rel = f".agents/skills/{name}/SKILL.md"
        if not skill_md.is_file():
            issues.append({
                "severity": "error",
                "code": "missing_skill_md",
                "file": rel,
                "message": f"Skill directory '.agents/skills/{name}' is missing SKILL.md",
            })
            continue
        raw = skill_md.read_bytes()
        sizes[rel] = len(raw)
        if max_skill_bytes is not None and len(raw) > max_skill_bytes:
            issues.append({
                "severity": "error",
                "code": "skill_budget_exceeded",
                "file": rel,
                "message": f"{rel} is {len(raw)} bytes (budget: {max_skill_bytes})",
            })
        text = raw.decode("utf-8", errors="replace")
        raw_fm, fields, body = _parse_frontmatter(text)
        if raw_fm is None:
            issues.append({
                "severity": "error",
                "code": "missing_frontmatter",
                "file": rel,
                "message": f"{rel} is missing YAML frontmatter",
            })
        else:
            if fields.get("name") != name:
                issues.append({
                    "severity": "error",
                    "code": "frontmatter_name_mismatch",
                    "file": rel,
                    "message": f"{rel} frontmatter name '{fields.get('name')}' != directory '{name}'",
                })
            if not fields.get("description"):
                issues.append({
                    "severity": "error",
                    "code": "missing_description",
                    "file": rel,
                    "message": f"{rel} frontmatter is missing description",
                })
        if not body.strip():
            issues.append({
                "severity": "error",
                "code": "empty_skill_body",
                "file": rel,
                "message": f"{rel} has an empty body",
            })
        if check_paths:
            issues.extend(_check_file_refs(ws, skill_md, text, check_workspace_paths=True))

        if check_claude_parity:
            ptr = claude_skills.get(name)
            if ptr is None or not ptr.is_file():
                issues.append({
                    "severity": "error",
                    "code": "missing_claude_pointer",
                    "file": f".claude/skills/{name}/SKILL.md",
                    "message": f"Missing Claude pointer for skill '{name}' (.claude/skills/{name}/SKILL.md)",
                })
            else:
                ptr_text = ptr.read_text(encoding="utf-8", errors="replace")
                ptr_fm, _, ptr_body = _parse_frontmatter(ptr_text)
                if raw_fm is not None and ptr_fm != raw_fm:
                    issues.append({
                        "severity": "error",
                        "code": "claude_pointer_frontmatter_drift",
                        "file": f".claude/skills/{name}/SKILL.md",
                        "message": f"Claude pointer frontmatter for '{name}' differs from .agents/skills/{name}/SKILL.md",
                    })
                if rel not in ptr_body:
                    issues.append({
                        "severity": "error",
                        "code": "claude_pointer_target_missing",
                        "file": f".claude/skills/{name}/SKILL.md",
                        "message": f"Claude pointer for '{name}' does not reference '{rel}'",
                    })

    if check_claude_parity:
        for name in sorted(set(claude_skills) - set(agent_skills)):
            issues.append({
                "severity": "error",
                "code": "orphan_claude_pointer",
                "file": f".claude/skills/{name}/SKILL.md",
                "message": f"Orphan Claude skill pointer '{name}' has no counterpart in .agents/skills/",
            })

    total_bytes = sum(sizes.values())
    if max_total_bytes is not None and total_bytes > max_total_bytes:
        issues.append({
            "severity": "error",
            "code": "total_budget_exceeded",
            "file": ".",
            "message": f"Total agent-facing text is {total_bytes} bytes (budget: {max_total_bytes})",
        })

    return {
        "ok": not issues,
        "workspace": str(ws),
        "files_checked": len(sizes),
        "total_bytes": total_bytes,
        "sizes": sizes,
        "issues": issues,
    }


def format_docs_lint(res: Dict[str, Any]) -> str:
    if res["ok"]:
        return f"docs-lint: OK ({res['files_checked']} files, {res['total_bytes']:,} bytes)"
    lines = [
        f"docs-lint: FAILED ({len(res['issues'])} issue(s), {res['files_checked']} files, {res['total_bytes']:,} bytes):"
    ]
    for item in res["issues"]:
        lines.append(f"  - [{item['code']}] {item['message']}")
    return "\n".join(lines)
