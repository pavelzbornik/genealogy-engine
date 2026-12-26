"""Git pre-commit data quality guard for canonical genealogy workspaces.

Checks ONLY staged changes in `project.json` and `data/` (ignoring unstaged
working-tree edits from concurrent research threads):
  1. Valid UTF-8 JSON/JSONL syntax and zero Git conflict markers.
  2. Zero duplicate FamilySearch IDs across `data/persons/*.json`, and no
     newly staged event id that another event file also holds.
  3. Ontology & graph reasoner (`run_reasoner`):
     - Zero HARD violations allowed.
     - Zero NEW SOFT violations compared to HEAD (catches reversed birth/baptism
       or death/burial dates, geographic jumps, place/country homonym mix-ups,
       and parish/jurisdiction mismatches).
  4. Audit error-severity guard (`graph`, `references`, `research`, `links`):
     - Zero new `error`-severity findings compared to HEAD.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .audit import run_audit
from .event_copies import copy_message, event_copies, is_event_shard
from .db import (
    _delete_for_file,
    _load_file_into_db,
    _recompute_derived,
    connect_db,
    default_db_path,
    sync_db,
)
from .interpreter import (GUARD_HOOKS, GUARD_SCRIPT, HOOK_MARKER, hook_file, launch_command, registered_hook_command,
                          require_repository_top)
from .ontology import load_ontology
from .reasoner import run_reasoner
from .skills_sync import ENGINE_SKILLS_DIR, skills_drift
from .storage import CanonicalStore
from .write_checks import _kind_for_rel
from .writer import id_error

CONFLICT_MARKER_RE = re.compile(r"^(?:<<<<<<< |=======$|>>>>>>> )", re.M)
AUDIT_PRECOMMIT_SECTIONS = ("graph", "references", "research", "links")
_ID_CHECKED_PREFIXES = (
    ("data/persons/", "person"),
    ("data/events/", "event"),
    ("data/records/", "record"),
    ("data/relationships/", "relationship"),
)


def _is_canonical_data_path(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    return rel == "project.json" or rel.startswith("data/")


def _git(root: str, *args: str, binary: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", root, *args],
        capture_output=True,
        text=not binary,
    )


def _git_staged_changes(root: str) -> List[Tuple[str, str]]:
    """Return list of (status, rel_path) for staged changes in project.json and data/."""
    proc = _git(root, "diff", "--cached", "--name-status", "-z", "--", "project.json", "data")
    if proc.returncode != 0:
        raise RuntimeError(f"git diff --cached failed: {proc.stderr.strip()}")
    tokens = [t for t in proc.stdout.split("\0") if t]
    out: List[Tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        status = tokens[i]
        code = status[0]
        if code in ("R", "C") and i + 2 < len(tokens):
            old_p, new_p = tokens[i + 1], tokens[i + 2]
            out.append(("D", old_p.replace("\\", "/")))
            out.append(("A", new_p.replace("\\", "/")))
            i += 3
        elif i + 1 < len(tokens):
            out.append((code, tokens[i + 1].replace("\\", "/")))
            i += 2
        else:
            break
    return [(st, p) for st, p in out if _is_canonical_data_path(p)]


def _git_dirty_data_paths(root: str) -> Set[str]:
    """Return all data/ and project.json paths that differ between HEAD and index or worktree."""
    paths: Set[str] = set()
    for extra in (
        ("diff", "--cached", "--name-only", "-z", "--", "project.json", "data"),
        ("diff", "--name-only", "-z", "--", "project.json", "data"),
        ("ls-files", "--others", "--exclude-standard", "-z", "--", "project.json", "data"),
    ):
        proc = _git(root, *extra)
        if proc.returncode == 0:
            for p in proc.stdout.split("\0"):
                if p and _is_canonical_data_path(p):
                    paths.add(p.replace("\\", "/"))
    return paths


def _git_has_head(root: str) -> bool:
    return _git(root, "rev-parse", "--verify", "HEAD").returncode == 0


def _git_show_bytes(root: str, rev_spec: str) -> Optional[bytes]:
    proc = _git(root, "show", rev_spec, binary=True)
    if proc.returncode != 0:
        return None
    return proc.stdout


def _check_syntax_and_markers(files: Dict[str, bytes]) -> List[str]:
    """Validate UTF-8, Git conflict markers, and JSON/JSONL syntax for changed files."""
    errors: List[str] = []
    for rel, raw in sorted(files.items()):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"[syntax] {rel}: invalid UTF-8 ({exc})")
            continue
        if CONFLICT_MARKER_RE.search(text):
            errors.append(f"[conflict] {rel}: contains Git merge conflict markers (<<<<<<< / ======= / >>>>>>>)")
            continue
        if rel.endswith(".json"):
            try:
                json.loads(text.lstrip("\ufeff"))
            except ValueError as exc:
                errors.append(f"[json] {rel}: invalid JSON ({exc})")
        elif rel.endswith(".jsonl"):
            for lineno, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    if not isinstance(obj, dict):
                        errors.append(f"[jsonl] {rel}:{lineno}: row must be a JSON object")
                except ValueError as exc:
                    errors.append(f"[jsonl] {rel}:{lineno}: invalid JSON ({exc})")
    return errors


def _check_new_entity_ids(root: str, staged_non_deleted: Dict[str, bytes]) -> List[str]:
    """Validate that newly added canonical entity keys in staged JSON shards are plain ASCII."""
    errors: List[str] = []
    has_head = _git_has_head(root)
    for rel, raw in sorted(staged_non_deleted.items()):
        entity_kind = next((k for pref, k in _ID_CHECKED_PREFIXES if rel.startswith(pref) and rel.endswith(".json")), None)
        if not entity_kind:
            continue
        staged_obj = json.loads(raw.decode("utf-8").lstrip("\ufeff"))
        if not isinstance(staged_obj, dict):
            continue
        head_keys: Set[str] = set()
        if has_head:
            head_raw = _git_show_bytes(root, f"HEAD:{rel}")
            if head_raw:
                try:
                    head_obj = json.loads(head_raw.decode("utf-8").lstrip("\ufeff"))
                    if isinstance(head_obj, dict):
                        head_keys = set(head_obj.keys())
                except ValueError:
                    pass
        for key in sorted(set(staged_obj.keys()) - head_keys):
            err = id_error(entity_kind, key)
            if err:
                errors.append(f"[invalid_id] {rel}: {err['message']}")
    return errors


def _check_new_event_copies(root: str, staged_non_deleted: Dict[str, bytes]) -> List[str]:
    """An event ID newly added to a staged event file must not also be in another event file of the index."""
    new_ids: Set[str] = set()
    has_head = _git_has_head(root)
    for rel, raw in staged_non_deleted.items():
        if not is_event_shard(rel):
            continue
        staged_obj = json.loads(raw.decode("utf-8").lstrip("\ufeff"))
        head_raw = _git_show_bytes(root, f"HEAD:{rel}") if has_head else None
        head_obj = json.loads(head_raw.decode("utf-8").lstrip("\ufeff")) if head_raw else {}
        if isinstance(staged_obj, dict):
            new_ids |= set(staged_obj) - set(head_obj if isinstance(head_obj, dict) else {})
    if not new_ids:
        return []
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.write("".join(f'"{eid}"\n' for eid in sorted(new_ids)))
    try:
        grep = _git(root, "grep", "--cached", "-l", "-F", "-f", f.name, "--", "data/events")
    finally:
        os.unlink(f.name)
    files: Dict[str, List[str]] = defaultdict(list)
    for rel in sorted(grep.stdout.splitlines()):
        if not is_event_shard(rel):
            continue
        raw = _git_show_bytes(root, f":{rel}")
        obj = json.loads(raw.decode("utf-8").lstrip("\ufeff")) if raw else {}
        for eid in new_ids & set(obj if isinstance(obj, dict) else {}):
            files[eid].append(rel)
    return [f"[duplicate_event_copy] {copy_message(eid, rels)}" for eid, rels in sorted(files.items()) if len(rels) > 1]


def _check_duplicate_fs_ids(con) -> List[str]:
    """Ensure zero duplicate FamilySearch IDs exist in the candidate database."""
    rows = con.execute(
        "SELECT familysearch_id, id, full_name FROM persons "
        "WHERE familysearch_id IS NOT NULL AND familysearch_id != '' "
        "ORDER BY familysearch_id, id"
    ).fetchall()
    by_fs: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for fs_id, pid, name in rows:
        by_fs[fs_id].append((pid, name))
    errors: List[str] = []
    for fs_id, items in sorted(by_fs.items()):
        if len(items) > 1:
            desc = ", ".join(f"{pid} ({name})" for pid, name in items)
            errors.append(f"[duplicate_fs_id] Duplicate FamilySearch ID {fs_id}: {desc}")
    return errors


def _apply_blob_map(con, temp_dir: str, blobs: Dict[str, Optional[bytes]], ont) -> None:
    """Apply a map of {rel_path: bytes_or_None_for_delete} into a temporary SQLite DB."""
    if not blobs:
        return
    with con:
        for rel, raw in sorted(blobs.items()):
            kind = _kind_for_rel(rel)
            _delete_for_file(con, rel, kind)
            if raw is None:
                continue
            target = os.path.join(temp_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(raw)
            _load_file_into_db(con, rel, target, kind)
        _recompute_derived(con, ont)


def _finding_key(finding: Dict[str, Any]) -> Tuple[str, Tuple[str, ...]]:
    return (str(finding.get("rule_id") or ""), tuple(sorted(finding.get("entity_ids") or [])))


def _audit_key(finding: Dict[str, Any]) -> Tuple[str, str, Tuple[str, ...]]:
    return (
        str(finding.get("category") or ""),
        str(finding.get("code") or ""),
        tuple(sorted(finding.get("entity_ids") or [])),
    )


def _build_head_db(root: str, temp_dir: str, tmp_db: str, dirty: Set[str], ont, db_path: Optional[str] = None) -> None:
    """Build a temporary SQLite DB matching pure HEAD without touching dirty worktree files."""
    live_db = db_path or default_db_path(root)
    has_head = _git_has_head(root)
    if os.path.isfile(live_db):
        shutil.copy2(live_db, tmp_db)
        for ext in ("-wal", "-shm"):
            if os.path.isfile(live_db + ext):
                shutil.copy2(live_db + ext, tmp_db + ext)
        if not dirty:
            sync_db(root, db_path=tmp_db)
        elif has_head:
            con = connect_db(tmp_db, read_only=False)
            try:
                head_blobs = {rel: _git_show_bytes(root, f"HEAD:{rel}") for rel in sorted(dirty)}
                _apply_blob_map(con, os.path.join(temp_dir, "head"), head_blobs, ont)
            finally:
                con.close()
        return

    if has_head:
        head_root = os.path.join(temp_dir, "head_root")
        os.makedirs(head_root, exist_ok=True)
        proc = _git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", "project.json", "data")
        if proc.returncode == 0:
            for rel in proc.stdout.split("\0"):
                if not rel:
                    continue
                raw = _git_show_bytes(root, f"HEAD:{rel}")
                if raw is None:
                    continue
                dst = os.path.join(head_root, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(raw)
        sync_db(head_root, db_path=tmp_db)
    else:
        sync_db(root, db_path=tmp_db)


_FAMILY_DATA_PREFIXES = ("data/records/", "data/events/", "data/persons/")
_NEWS_CANDIDATES = ("data/novinky.md", "data/news.md")


def _news_reminder(root: str, staged_paths: List[str]) -> List[str]:
    """Return a non-blocking reminder when family data is staged without updating news/novinky."""
    family_files = [p for p in staged_paths if p.startswith(_FAMILY_DATA_PREFIXES)]
    if not family_files:
        return []
    if any(p in _NEWS_CANDIDATES for p in staged_paths):
        return []
    news_rel = next(
        (cand for cand in _NEWS_CANDIDATES if os.path.isfile(os.path.join(root, *cand.split("/")))),
        "data/news.md",
    )
    return [
        f"[REMINDER] This commit updates {len(family_files)} canonical family data file(s) without updating "
        f"{news_rel}. If this round uncovered family-worthy findings or corrections, add a short entry to "
        f"{news_rel} before finishing."
    ]


_SKILL_PREFIXES = (".agents/skills/", ".claude/skills/")


def _index_skill_blobs(root: str) -> Optional[Dict[str, str]]:
    """Map staged skill paths to their blob SHA; None when Git cannot list the index."""
    res = _git(root, "ls-files", "-s", "-z", "--", ".agents/skills", ".claude/skills")
    if res.returncode != 0:
        return None
    blobs: Dict[str, str] = {}
    for entry in res.stdout.split("\0"):
        meta, sep, path = entry.partition("\t")
        parts = meta.split()
        if sep and len(parts) >= 2:
            blobs[path.replace("\\", "/")] = parts[1]
    return blobs


def _default_engine_path(root: str) -> Optional[str]:
    """Return the engine checkout's path relative to the workspace, or None if it lies outside."""
    engine_dir = ENGINE_SKILLS_DIR.parents[1]
    try:
        return engine_dir.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return None


def _skills_drift_findings(root: str, engine_path: Optional[str] = None) -> Tuple[List[str], List[str]]:
    """Report workspace skills that differ from the engine's.

    Blocks a commit that stages skills or bumps the engine submodule while the
    staged skills are stale, and only warns otherwise, so unrelated commits are
    not held up.
    """
    blobs = _index_skill_blobs(root)
    staged_drift = skills_drift(root, index_blobs=blobs) if blobs is not None else []
    drift = sorted(set(staged_drift) | set(skills_drift(root)))
    if not drift:
        return [], []
    if engine_path is None:
        engine_path = _default_engine_path(root)
    blocking = False
    if staged_drift:
        names = _git(root, "diff", "--cached", "--name-only", "-z")
        if names.returncode == 0:
            blocking = any(p.replace("\\", "/").startswith(_SKILL_PREFIXES) for p in names.stdout.split("\0") if p)
        if not blocking:
            raw = _git(root, "diff", "--cached", "--raw", "--no-renames", "-z")
            if raw.returncode == 0:
                fields = raw.stdout.split("\0")
                for meta, path in zip(fields[::2], fields[1::2]):
                    modes = meta.lstrip(":").split(" ")
                    if "160000" in modes[:2] and (engine_path is None or path.replace("\\", "/") == engine_path):
                        blocking = True
                        break
    shown_from = staged_drift if blocking else drift
    shown = ", ".join(shown_from[:10]) + (f" and {len(shown_from) - 10} more" if len(shown_from) > 10 else "")
    msg = (
        f"[SKILLS DRIFT] {len(shown_from)} workspace skill file(s) differ from the engine: {shown}. "
        "Run `python -I -X utf8 vendor/engine/cli.py skills sync` (or `engine skills sync`) and stage the result."
    )
    return ([msg], []) if blocking else ([], [msg])


def check_staged(root: str, db_path: Optional[str] = None, engine_path: Optional[str] = None) -> Dict[str, Any]:
    """Run all pre-commit checks on staged changes."""
    res = _check_staged_data(root, db_path=db_path)
    errors, warnings = _skills_drift_findings(os.path.abspath(root), engine_path=engine_path)
    if errors or warnings:
        res = dict(res)
        res["errors"] = list(res.get("errors") or []) + errors
        res["warnings"] = list(res.get("warnings") or []) + warnings
        res["ok"] = not res["errors"]
    return res


def _check_staged_data(root: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Run all pre-commit checks on staged canonical data changes."""
    root = os.path.abspath(root)
    t0 = time.monotonic()
    staged = _git_staged_changes(root)
    if not staged:
        return {"ok": True, "errors": [], "warnings": [], "checked_files": 0, "elapsed_s": round(time.monotonic() - t0, 3)}

    staged_blobs: Dict[str, Optional[bytes]] = {}
    staged_non_deleted: Dict[str, bytes] = {}
    for status, rel in staged:
        if status == "D":
            staged_blobs[rel] = None
        else:
            raw = _git_show_bytes(root, f":{rel}")
            if raw is None:
                staged_blobs[rel] = None
            else:
                staged_blobs[rel] = raw
                staged_non_deleted[rel] = raw

    errors = _check_syntax_and_markers(staged_non_deleted)
    if not errors:
        errors.extend(_check_new_entity_ids(root, staged_non_deleted))
        errors.extend(_check_new_event_copies(root, staged_non_deleted))
    if errors:
        return {
            "ok": False,
            "errors": errors,
            "checked_files": len(staged),
            "elapsed_s": round(time.monotonic() - t0, 3),
        }

    store = CanonicalStore(root)
    proj_raw = staged_blobs.get("project.json")
    proj = json.loads(proj_raw.decode("utf-8").lstrip("\ufeff")) if proj_raw else store.load_project()
    ont = load_ontology(proj.get("adapters") or ("cz", "fr"))

    dirty = _git_dirty_data_paths(root) | set(staged_blobs.keys())

    with tempfile.TemporaryDirectory(prefix="engine_precommit_") as temp_dir:
        tmp_db = os.path.join(temp_dir, "engine.sqlite")
        _build_head_db(root, temp_dir, tmp_db, dirty, ont, db_path=db_path)
        con = connect_db(tmp_db, read_only=False)
        try:
            before_reasoner = run_reasoner(con, write_results=False)
            before_soft_keys = {_finding_key(f) for f in before_reasoner["soft"]}
            before_audit = run_audit(con, root, sections=AUDIT_PRECOMMIT_SECTIONS)
            before_audit_errors = {
                _audit_key(f) for f in before_audit["findings"] if f.get("severity") == "error"
            }

            _apply_blob_map(con, os.path.join(temp_dir, "staged"), staged_blobs, ont)

            errors.extend(_check_duplicate_fs_ids(con))

            after_reasoner = run_reasoner(con, write_results=False)
            for f in after_reasoner["hard"]:
                errors.append(f"[HARD:{f['rule_id']}] {f['message']}")
            for f in after_reasoner["soft"]:
                if _finding_key(f) not in before_soft_keys:
                    errors.append(f"[NEW SOFT:{f['rule_id']}] {f['message']}")

            after_audit = run_audit(con, root, sections=AUDIT_PRECOMMIT_SECTIONS)
            for f in after_audit["findings"]:
                if f.get("severity") == "error" and _audit_key(f) not in before_audit_errors:
                    errors.append(f"[AUDIT ERROR:{f['category']}/{f['code']}] {f['message']}")
        finally:
            con.close()

    warnings = _news_reminder(root, [rel for _, rel in staged])
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checked_files": len(staged),
        "elapsed_s": round(time.monotonic() - t0, 3),
    }


def check_working_tree(root: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Run full non-diff checks on the current working tree."""
    root = os.path.abspath(root)
    t0 = time.monotonic()
    errors: List[str] = []
    checked = 0
    data_dir = os.path.join(root, "data")
    if os.path.isdir(data_dir):
        for dirpath, _, filenames in os.walk(data_dir):
            for fn in sorted(filenames):
                if not fn.endswith((".json", ".jsonl", ".md")):
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root).replace("\\", "/")
                with open(full, "rb") as f:
                    errors.extend(_check_syntax_and_markers({rel: f.read()}))
                checked += 1
    proj_path = os.path.join(root, "project.json")
    if os.path.isfile(proj_path):
        with open(proj_path, "rb") as f:
            errors.extend(_check_syntax_and_markers({"project.json": f.read()}))
        checked += 1
    errors.extend(f"[duplicate_event_copy] {copy_message(eid, rels)}" for eid, rels in event_copies(root).items())
    if errors:
        return {"ok": False, "errors": errors, "checked_files": checked, "elapsed_s": round(time.monotonic() - t0, 3)}

    live_db = db_path or default_db_path(root)
    with tempfile.TemporaryDirectory(prefix="engine_checkall_") as temp_dir:
        tmp_db = os.path.join(temp_dir, "engine.sqlite")
        if os.path.isfile(live_db):
            shutil.copy2(live_db, tmp_db)
            for ext in ("-wal", "-shm"):
                if os.path.isfile(live_db + ext):
                    shutil.copy2(live_db + ext, tmp_db + ext)
        sync_db(root, db_path=tmp_db)
        con = connect_db(tmp_db, read_only=True)
        try:
            errors.extend(_check_duplicate_fs_ids(con))
            res = run_reasoner(con, write_results=False)
            for f in res["hard"]:
                errors.append(f"[HARD:{f['rule_id']}] {f['message']}")
            aud = run_audit(con, root, sections=AUDIT_PRECOMMIT_SECTIONS)
            for f in aud["findings"]:
                if f.get("severity") == "error":
                    errors.append(f"[AUDIT ERROR:{f['category']}/{f['code']}] {f['message']}")
        finally:
            con.close()

    return {"ok": not errors, "errors": errors, "checked_files": checked, "elapsed_s": round(time.monotonic() - t0, 3)}


def hook_command(root: str) -> str:
    """Portable shell command Git runs for pre-commit; uses a Python that stays and this engine checkout."""
    return f"{launch_command(root, registered_hook_command(_hook_path(root)) or '')} hook check"


_SKIP = ('if [ "${SKIP_GENEALOGY_HOOK:-0}" = "1" ]; then\n'
         '  echo "genealogy {name}: skipped via env var" >&2\n'
         "  exit 0\n"
         "fi\n")


def _hook_script_content(command: str) -> str:
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER}\n"
        "# Installed by `python -I -X utf8 -m engine hook install`\n"
        "set -e\n"
        + _SKIP.replace("{name}", "pre-commit") + GUARD_SCRIPT +
        f"set -- {command.split(' -I -X utf8 ')[0]}\n"   # quoted already
        'if ! "$1" -I -c "" >/dev/null 2>&1; then\n'
        '  echo "genealogy pre-commit: the hook can\'t start its Python: $1" >&2\n'
        '  echo "  Nothing was checked or committed. Repair it: python3 -I -X utf8 <engine>/cli.py hook install" >&2\n'
        "  exit 1\n"
        "fi\n"
        f"exec {command}\n"
    )


def _guard_script_content(name: str) -> str:
    """A hook in plain shell. `git rebase --continue` runs prepare-commit-msg but not pre-commit."""
    return ("#!/bin/sh\n" f"{HOOK_MARKER}\n" "# Installed by `python -I -X utf8 -m engine hook install`\n"
            + _SKIP.replace("{name}", name) + GUARD_SCRIPT)


def _write_hook(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    try:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def _is_managed(path: str) -> bool:
    with open(path, encoding="utf-8", errors="replace") as f:
        return HOOK_MARKER in f.read()


def _hook_path(root: str) -> str:
    proc = _git(root, "rev-parse", "--git-path", "hooks/pre-commit")
    if proc.returncode != 0:
        raise RuntimeError(f"Not a git repository: {proc.stderr.strip()}")
    rel_or_abs = proc.stdout.strip()
    return rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(root, rel_or_abs)


def install_hook(root: str, force: bool = False, subfolder: bool = False) -> Dict[str, Any]:
    """Install the managed Git pre-commit hook into `.git/hooks/pre-commit`."""
    root = os.path.abspath(root)
    require_repository_top(root, "hook install", subfolder)
    path = _hook_path(root)
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            existing = f.read()
        if HOOK_MARKER not in existing and not force:
            raise RuntimeError(
                f"Existing unmanaged pre-commit hook at {path}. Re-run with --force to replace it."
            )
    command = hook_command(root)
    _write_hook(path, _hook_script_content(command))
    guards = {}
    for name in GUARD_HOOKS:
        guard = hook_file(root, name)
        managed = not os.path.exists(guard) or _is_managed(guard)
        if managed:
            _write_hook(guard, _guard_script_content(name))
        guards[name] = "installed" if managed else "skipped: another hook is there"
    return {"hook": path, "command": command, "installed": True, "guards": guards}


def uninstall_hook(root: str) -> Dict[str, Any]:
    """Remove the managed Git pre-commit hook if present."""
    root = os.path.abspath(root)
    path = _hook_path(root)
    if not os.path.isfile(path):
        return {"hook": path, "removed": False}
    with open(path, encoding="utf-8", errors="replace") as f:
        existing = f.read()
    if HOOK_MARKER not in existing:
        raise RuntimeError(f"Refusing to remove unmanaged pre-commit hook at {path}")
    os.remove(path)
    for name in GUARD_HOOKS:
        guard = hook_file(root, name)
        if os.path.isfile(guard) and _is_managed(guard):
            os.remove(guard)
    return {"hook": path, "removed": True}


def format_hook_result(res: Dict[str, Any], label: str = "genealogy pre-commit") -> str:
    if res["ok"]:
        lines = [f"{label}: OK ({res['checked_files']} files, {res['elapsed_s']:.1f}s)"]
        for warn in res.get("warnings") or []:
            lines.append(f"  {warn}")
        return "\n".join(lines)
    lines = [f"{label}: REJECTED ({len(res['errors'])} problem(s), {res['elapsed_s']:.1f}s):"]
    for err in res["errors"][:30]:
        lines.append(f"  - {err}")
    if len(res["errors"]) > 30:
        lines.append(f"  ... and {len(res['errors']) - 30} more.")
    lines.append(
        "\nFix the data (e.g. `person correct-event`, `registry upsert places`, or add a confirmed exception "
        "in `data/exceptions.json`). Bypass in an emergency with `git commit --no-verify`."
    )
    return "\n".join(lines)
