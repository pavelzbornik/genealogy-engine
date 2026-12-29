"""Inspect and ingest browser-downloaded archive scans into a workspace folder."""
from __future__ import annotations

import datetime
import fnmatch
import os
import shutil
import stat
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .cache import extension_of

SCAN_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".jp2", ".pdf"})
INCOMPLETE_SUFFIXES = frozenset({".crdownload", ".part", ".tmp", ".download"})
ENV_VARS = ("GENEALOGY_DOWNLOADS_DIR", "BROWSER_DOWNLOADS_DIR")


def resolve_downloads_dir(downloads_dir: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the browser downloads directory from argument, environment, or standard defaults."""
    if downloads_dir:
        return Path(downloads_dir).expanduser().resolve()
    for var in ENV_VARS:
        val = os.environ.get(var)
        if val:
            return Path(val).expanduser().resolve()
    t3_browser = Path.home() / ".t3" / "userdata" / "server-browser" / "downloads"
    if t3_browser.is_dir():
        return t3_browser.resolve()
    return (Path.home() / "Downloads").resolve()


def _is_incomplete(path: Path) -> bool:
    return path.suffix.lower() in INCOMPLETE_SUFFIXES or any(
        s.lower() in INCOMPLETE_SUFFIXES for s in path.suffixes
    )


def _sniff_scan_ext(path: Path) -> str:
    """Identify supported images and PDFs by their header."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
    except OSError:
        return ""
    if head.startswith(b"%PDF-"):
        return ".pdf"
    ext = extension_of(head)
    if (path.suffix.lower(), ext) in ((".jpeg", ".jpg"), (".tiff", ".tif")):
        return path.suffix.lower()
    return ext if ext in SCAN_EXTENSIONS else ""


def list_downloads(
    downloads_dir: Optional[Union[str, Path]] = None,
    *,
    pattern: Optional[str] = None,
    since_seconds: Optional[float] = None,
    limit: Optional[int] = 20,
    all_files: bool = False,
    now: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """List completed downloaded scan files under `downloads_dir`, newest first."""
    matches = _download_candidates(resolve_downloads_dir(downloads_dir), pattern, since_seconds, all_files, now)
    if not all_files:
        matches = [item for item in matches if item["ext"]]
    return matches[:limit] if limit and limit > 0 else matches


def _download_candidates(
    root: Path, pattern: Optional[str], since_seconds: Optional[float], all_files: bool, now: Optional[float],
) -> List[Dict[str, Any]]:
    """Keep mislabeled scans until ingest has selected the requested batch."""
    if not root.is_dir():
        raise ValueError(f"Downloads directory does not exist: {root}")

    ref_now = time.time() if now is None else float(now)
    matches: List[Dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            if fname.startswith("."):
                continue
            p = Path(dirpath) / fname
            if _is_incomplete(p):
                continue
            suffix = p.suffix.lower()
            if not all_files and suffix and suffix not in SCAN_EXTENSIONS:
                continue
            if pattern:
                rel = p.relative_to(root).as_posix()
                target_str = rel if "/" in pattern else fname
                if not fnmatch.fnmatch(target_str, pattern):
                    continue
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size <= 0 or not stat.S_ISREG(st.st_mode):
                continue
            if since_seconds is not None and (ref_now - st.st_mtime) > since_seconds:
                continue
            ext = _sniff_scan_ext(p) if not suffix or suffix in SCAN_EXTENSIONS else suffix
            if not all_files and not suffix and not ext:
                continue
            matches.append({
                "path": str(p),
                "name": fname,
                "size": st.st_size,
                "mtime": st.st_mtime,
                "mtime_iso": datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc).isoformat(),
                "ext": ext,
            })

    matches.sort(key=lambda item: (item["mtime"], item["path"]), reverse=True)
    return matches


def _dedupe_path(path: Path, claimed: set) -> Path:
    if not path.exists() and str(path.resolve()) not in claimed:
        return path
    stem, suffix, parent = path.stem, path.suffix, path.parent
    idx = 2
    while True:
        cand = parent / f"{stem}-{idx}{suffix}"
        if not cand.exists() and str(cand.resolve()) not in claimed:
            return cand
        idx += 1


def ingest_downloads(
    dest: Union[str, Path],
    *,
    downloads_dir: Optional[Union[str, Path]] = None,
    count: Optional[int] = None,
    pattern: Optional[str] = None,
    since_seconds: Optional[float] = None,
    prefix: Optional[str] = None,
    all_files: bool = False,
    move: bool = False,
    overwrite: bool = False,
    dry_run: bool = False,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Copy or move recently downloaded archive scans into `dest` (file path or folder)."""
    root = resolve_downloads_dir(downloads_dir)
    dest_path = Path(dest).expanduser()
    single_file_dest = (
        not dest_path.is_dir()
        and bool(dest_path.suffix)
        and prefix is None
        and (dest_path.suffix.lower() in SCAN_EXTENSIONS or all_files)
    )

    if count is not None and count < 1:
        raise ValueError("--count must be at least 1")

    effective_limit: Optional[int]
    if count is not None:
        effective_limit = count
    elif single_file_dest:
        effective_limit = 1
    elif since_seconds is not None or pattern is not None:
        effective_limit = None
    else:
        effective_limit = 1

    items = _download_candidates(root, pattern, since_seconds, all_files, now)[:effective_limit]
    if not items:
        raise ValueError(f"No matching download files found in {root}")

    if single_file_dest and len(items) > 1:
        raise ValueError(
            f"Destination '{dest_path}' looks like a single file, but {len(items)} files matched; "
            "pass a target folder or --count 1"
        )

    # Order oldest-to-newest so numbered prefixes follow download order.
    ordered = sorted(items, key=lambda item: (item["mtime"], item["path"]))
    selected_sources = {Path(item["path"]).resolve() for item in ordered}
    width = max(2, len(str(len(ordered))))
    claimed = set()
    plan: List[Dict[str, Any]] = []

    for idx, item in enumerate(ordered, start=1):
        src = Path(item["path"])
        if not item["ext"] and src.suffix.lower() in SCAN_EXTENSIONS:
            raise ValueError(f"Not a supported scan: {src.name}")
        if single_file_dest:
            target = dest_path
            if target.suffix.lower() in SCAN_EXTENSIONS and not _sniff_scan_ext(src):
                raise ValueError(f"Not a supported scan: {src.name}")
            if target.exists() and not overwrite:
                raise ValueError(f"Destination already exists: {target} (pass --overwrite to replace)")
        elif prefix:
            ext = item["ext"] or src.suffix
            target = dest_path / f"{prefix}-{idx:0{width}d}{ext}"
            if (target.exists() or str(target.resolve()) in claimed) and not overwrite:
                raise ValueError(f"Destination already exists: {target} (pass --overwrite to replace)")
        else:
            raw_target = dest_path / src.name
            target = raw_target if overwrite else _dedupe_path(raw_target, claimed)

        resolved_target = target.resolve()
        if resolved_target in selected_sources:
            raise ValueError(
                f"Destination '{target}' overlaps a selected source file; choose a separate target directory"
            )
        if str(resolved_target) in claimed:
            raise ValueError(
                f"Multiple selected downloads map to the same destination: {target} "
                "(use --prefix to disambiguate)"
            )
        claimed.add(str(resolved_target))
        plan.append({
            "src": str(src),
            "dest": str(target),
            "size": item["size"],
            "mtime_iso": item["mtime_iso"],
        })

    if not dry_run:
        for step in plan:
            target = Path(step["dest"])
            target.parent.mkdir(parents=True, exist_ok=True)
            if move:
                shutil.move(step["src"], str(target))
            else:
                shutil.copy2(step["src"], str(target))

    return {
        "downloads_dir": str(root),
        "mode": "move" if move else "copy",
        "dry_run": dry_run,
        "count": len(plan),
        "ingested": plan,
    }


def format_downloads_list(items: List[Dict[str, Any]]) -> str:
    """Format `list_downloads` output as a concise human-readable table."""
    if not items:
        return "No matching download files found."
    lines = []
    for item in items:
        lines.append(f"{item['mtime_iso']}  {item['size']:>10d}  {item['name']}  ({item['path']})")
    return "\n".join(lines)
