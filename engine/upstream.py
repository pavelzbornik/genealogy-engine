"""Lightweight upstream watcher for sarsonj/rodokmen-skill.

Watches archive knowledge (skills/rodokmen/reference/*), process/skill guidance
(skills/rodokmen/SKILL.md, CHANGELOG.md), and archive/imaging tools under
skills/rodokmen/tools/ (excluding storage/web/GEDCOM tools replaced by
genealogy-engine), replacing the legacy .skill_sablona/ three-way template merge.
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from typing import Any, Dict, List, Optional

UPSTREAM_REPO = "sarsonj/rodokmen-skill"
WATCHED_FILES = frozenset({
    "CHANGELOG.md",
    "skills/rodokmen/SKILL.md",
})
WATCHED_PREFIXES = (
    "skills/rodokmen/reference/",
    "skills/rodokmen/tools/",
)
IGNORED_TOOLS = frozenset({
    "skills/rodokmen/tools/export_web.py",
    "skills/rodokmen/tools/fan_chart.py",
    "skills/rodokmen/tools/ftb_export.py",
    "skills/rodokmen/tools/ged_export.py",
    "skills/rodokmen/tools/ged_import.py",
    "skills/rodokmen/tools/kontrola.py",
    "skills/rodokmen/tools/mista.py",
    "skills/rodokmen/tools/novy_projekt.py",
    "skills/rodokmen/tools/overit.py",
    "skills/rodokmen/tools/verze.py",
    "skills/rodokmen/tools/zapis.py",
})


def classify_watched_path(path: str) -> Optional[str]:
    """Return triage category ('process', 'reference', 'tool') or None if ignored."""
    if path in IGNORED_TOOLS:
        return None
    if path in WATCHED_FILES:
        return "process"
    if path.startswith("skills/rodokmen/reference/"):
        return "reference"
    if path.startswith("skills/rodokmen/tools/"):
        return "tool"
    return None


def is_watched_path(path: str) -> bool:
    """Return True if an upstream file belongs to watched process, reference docs, or archive tools."""
    return classify_watched_path(path) is not None


def _github_json(endpoint: str) -> Any:
    try:
        r = subprocess.run(
            ["gh", "api", endpoint],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return json.loads(r.stdout)
    except Exception:
        url = f"https://api.github.com/{endpoint.lstrip('/')}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "genealogy-engine", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))


def filter_watched_files(files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filter GitHub compare `files` list to only watched process, reference, or archive tool files."""
    out: List[Dict[str, Any]] = []
    for f in files:
        filename = f.get("filename", "")
        category = classify_watched_path(filename)
        if category is None:
            continue
        out.append({
            "filename": filename,
            "category": category,
            "status": f.get("status", "modified"),
            "additions": f.get("additions", 0),
            "deletions": f.get("deletions", 0),
        })
    return out


def check_upstream(since_tag: str = "v0.12.1") -> Dict[str, Any]:
    """Compare `since_tag` against latest release of sarsonj/rodokmen-skill."""
    latest = _github_json(f"repos/{UPSTREAM_REPO}/releases/latest")
    latest_tag = latest.get("tag_name", "")
    if not latest_tag or latest_tag == since_tag:
        return {
            "repo": UPSTREAM_REPO,
            "since": since_tag,
            "latest": latest_tag or since_tag,
            "up_to_date": True,
            "watched_changes": [],
            "ignored_changes_count": 0,
        }
    cmp = _github_json(f"repos/{UPSTREAM_REPO}/compare/{since_tag}...{latest_tag}")
    all_files = cmp.get("files", [])
    watched = filter_watched_files(all_files)
    return {
        "repo": UPSTREAM_REPO,
        "since": since_tag,
        "latest": latest_tag,
        "up_to_date": False,
        "watched_changes": watched,
        "ignored_changes_count": len(all_files) - len(watched),
        "commits": [
            c["commit"]["message"].splitlines()[0]
            for c in cmp.get("commits", [])
        ],
    }


def read_baseline_tag(root: str) -> str:
    """Read pinned upstream archive baseline tag from .upstream_archive_ref or default v0.12.1."""
    path = os.path.join(root, ".upstream_archive_ref")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            val = f.read().strip()
            if val:
                return val
    return "v0.12.1"
