"""Lightweight upstream watcher for sarsonj/rodokmen-skill.

Watches ONLY archive knowledge (skills/rodokmen/reference/*), standalone archive tools and the
highlight suggester ported as `engine ideas`, replacing the legacy .skill_sablona/ three-way template merge.
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from typing import Any, Dict, List, Optional

UPSTREAM_REPO = "sarsonj/rodokmen-skill"
WATCHED_PREFIXES = (
    "skills/rodokmen/reference/",
)
WATCHED_TOOLS = frozenset({
    "skills/rodokmen/tools/ahmp_parse.py",
    "skills/rodokmen/tools/ahmp_scan.py",
    "skills/rodokmen/tools/ahmp_search.sh",
    "skills/rodokmen/tools/anno.py",
    "skills/rodokmen/tools/anno_snap.py",
    "skills/rodokmen/tools/aron_img.py",
    "skills/rodokmen/tools/aron_search.py",
    "skills/rodokmen/tools/cache.py",
    "skills/rodokmen/tools/ebadatelna.py",
    "skills/rodokmen/tools/folio.py",
    "skills/rodokmen/tools/hlidac_site.py",
    "skills/rodokmen/tools/kramerius.py",
    "skills/rodokmen/tools/mapa_knihy.py",
    "skills/rodokmen/tools/matricula_batch.sh",
    "skills/rodokmen/tools/matricula_dl.sh",
    "skills/rodokmen/tools/napady.py",
    "skills/rodokmen/tools/policie_prihlasky.py",
    "skills/rodokmen/tools/portafontium.py",
    "skills/rodokmen/tools/ramecek.py",
    "skills/rodokmen/tools/slusne.py",
    "skills/rodokmen/tools/soal_zoomify.py",
    "skills/rodokmen/tools/vyrez.py",
})


def is_watched_path(path: str) -> bool:
    """Return True if an upstream file belongs to watched reference docs or archive tools."""
    if path in WATCHED_TOOLS:
        return True
    return any(path.startswith(p) for p in WATCHED_PREFIXES)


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
    """Filter GitHub compare `files` list to only watched archive knowledge/tools."""
    return [
        {
            "filename": f["filename"],
            "status": f.get("status", "modified"),
            "additions": f.get("additions", 0),
            "deletions": f.get("deletions", 0),
        }
        for f in files
        if is_watched_path(f.get("filename", ""))
    ]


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
