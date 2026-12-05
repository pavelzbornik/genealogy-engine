"""Move a workspace from the Czech folder and file names to the English ones (issue #17).

Run it one workspace at a time, after a backup, with a clean Git working tree:

    python -I -X utf8 -m engine migrate --dry-run     # the steps, nothing changed
    python -I -X utf8 -m engine migrate

Steps: pracovni/ -> work/, zdroje/ -> sources/, vyrezy/ -> crops/, dokumenty/ -> documents/ (tracked files with
`git mv`); data/novinky.md -> data/news.md; data/fary.json -> data/parishes.json with English keys and B/M/D codes;
the snimku key in data/volumes.json -> scans; path values in data/ that start with an old folder; the LFS lines in
.gitattributes; work/ in .gitignore; "layout": "english" in project.json; a note in CHANGELOG.md. Free-text mentions
of the old names (notes, transcriptions, AGENTS.md ...) are listed, not rewritten, and logs stay as written.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from .layout import FOLDERS, is_unmigrated

# English key -> the key data/fary.json uses (cz/fary.py has the same map), and its record-type codes
PARISH_KEYS = {"parish": "fara", "place_id": "id_mista", "portal_name": "nazev_portal", "found_on": "zjisteno",
               "books": "knihy", "number": "cislo", "kinds": "druhy", "index": "rejstrik", "note": "pozn"}
PARISH_CODES = {"N": "B", "O": "M", "Z": "D"}
FOLDER_ORDER = ("work", "sources", "crops", "documents")
OLD_PREFIX = re.compile(r"^(pracovni|zdroje|vyrezy|dokumenty)/")
MENTION = re.compile(r"(?<![\w/.-])(pracovni|zdroje|vyrezy|dokumenty)/|data/novinky\.md|data/fary\.json")
HISTORY = ("data/log/", "data/merges/")   # what happened then, under the names used then
NEW_NAME = {old: new for new, old in FOLDERS.values()}
TEXT_FILES = ("AGENTS.md", "CLAUDE.md", "README.md")


def _git(root: str, *args: str) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    except OSError:
        return None


def _in_git(root: str) -> bool:
    r = _git(root, "rev-parse", "--show-toplevel")
    return bool(r and r.returncode == 0 and os.path.samefile(r.stdout.strip(), root))


def _uncommitted(root: str) -> List[str]:
    r = _git(root, "status", "--porcelain", "--untracked-files=no")
    return [line for line in (r.stdout.splitlines() if r and r.returncode == 0 else []) if line.strip()]


def _tracked(root: str, rel: str) -> bool:
    r = _git(root, "ls-files", "--", rel)
    return bool(r and r.returncode == 0 and r.stdout.strip())


def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _write_json(path: str, data: Any) -> None:
    tmp = path + ".tmp_migrate"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, path)


def _english_parish(record: Dict[str, Any]) -> Dict[str, Any]:
    czech = {v: k for k, v in PARISH_KEYS.items()}
    out = {}
    for key, value in record.items():
        key = czech.get(key, key)
        if key == "books":
            value = [_english_parish(b) for b in value]
        elif key == "kinds" and isinstance(value, dict):
            value = {PARISH_CODES.get(c, c): years for c, years in value.items()}
        out[key] = value
    return out


def _rewrite_paths(value: Any) -> Any:
    """Path values that start with an old folder get the new folder; everything else is left as it is."""
    if isinstance(value, str):
        m = OLD_PREFIX.match(value)
        return NEW_NAME[m.group(1)] + "/" + value[m.end():] if m else value
    if isinstance(value, list):
        return [_rewrite_paths(v) for v in value]
    if isinstance(value, dict):
        return {k: _rewrite_paths(v) for k, v in value.items()}
    return value


def _data_files(root: str):
    for dirpath, _, names in os.walk(os.path.join(root, "data")):
        for name in sorted(names):
            if name.endswith((".json", ".jsonl")) and not name.startswith(".tmp"):
                path = os.path.join(dirpath, name)
                yield os.path.relpath(path, root).replace(os.sep, "/"), path


def _heading_only(path: str) -> bool:
    with open(path, encoding="utf-8-sig") as f:
        return all(not line.strip() or line.startswith("# ") for line in f)


def migrate_workspace(root: str, dry_run: bool = False, force: bool = False) -> Dict[str, Any]:
    """Migrate one workspace; with dry_run, only report the steps. Raises ValueError when it must not run."""
    root = os.path.abspath(root)
    res: Dict[str, Any] = {"root": root, "dry_run": dry_run, "already_migrated": False, "steps": [], "mentions_left": {},
                           "notes": []}
    if not os.path.isfile(os.path.join(root, "project.json")):
        raise ValueError(f"{root} has no project.json; is it a workspace?")
    if not is_unmigrated(root):
        res["already_migrated"] = True
        return res
    git = _in_git(root)
    if git and not force and _uncommitted(root):
        raise ValueError("the workspace has uncommitted changes to tracked files; commit them first, so the migration "
                         "can be undone with Git (or pass --force)")
    if os.path.exists(os.path.join(root, "pracovni", "engine.lock")):
        raise ValueError("pracovni/engine.lock exists: another engine process is writing; wait for it, or delete the "
                         "lock if no process is running")
    for kind in FOLDER_ORDER:
        new, old = FOLDERS[kind]
        if os.path.isdir(os.path.join(root, old)) and os.path.isdir(os.path.join(root, new)) and os.listdir(os.path.join(root, new)):
            raise ValueError(f"{new}/ already has files and {old}/ exists too; merge them by hand first")
    news_new, news_old = os.path.join(root, "data", "news.md"), os.path.join(root, "data", "novinky.md")
    if os.path.isfile(news_old) and os.path.isfile(news_new) and not _heading_only(news_new):
        raise ValueError("data/news.md and data/novinky.md both have entries; merge them into data/news.md by hand first")
    steps: List[str] = res["steps"]

    def step(text: str, action=None) -> None:
        steps.append(text)
        if action is not None and not dry_run:
            action()

    # folders (tracked ones with git mv, so Git records renames)
    for kind in FOLDER_ORDER:
        new, old = FOLDERS[kind]
        src, dst = os.path.join(root, old), os.path.join(root, new)
        if not os.path.isdir(src):
            continue

        def move(src=src, dst=dst, old=old, new=new):
            if os.path.isdir(dst):
                os.rmdir(dst)   # empty (checked above)
            if git and _tracked(root, old):
                r = _git(root, "mv", old, new)
                if r is None or r.returncode != 0:
                    raise ValueError(f"git mv {old} {new} failed: {r.stderr.strip() if r else 'git not found'}")
                if os.path.isdir(src):   # untracked files git mv left behind
                    for name in os.listdir(src):
                        shutil.move(os.path.join(src, name), os.path.join(dst, name))
                    os.rmdir(src)
            else:
                os.rename(src, dst)
        step(f"{old}/ -> {new}/", move)

    if os.path.isfile(news_old):
        def move_news():
            if os.path.isfile(news_new):
                os.remove(news_new)   # only init's heading (checked above)
            if git and _tracked(root, "data/novinky.md"):
                if _tracked(root, "data/news.md"):
                    _git(root, "rm", "-q", "--cached", "data/news.md")
                r = _git(root, "mv", "data/novinky.md", "data/news.md")
                if r is None or r.returncode != 0:
                    raise ValueError(f"git mv data/novinky.md failed: {r.stderr.strip() if r else 'git not found'}")
            else:
                os.rename(news_old, news_new)
        step("data/novinky.md -> data/news.md", move_news)

    fary = os.path.join(root, "data", "fary.json")
    had_fary = os.path.isfile(fary)
    if had_fary:
        def convert_parishes():
            data = _read_json(fary, {})
            _write_json(os.path.join(root, "data", "parishes.json"), {v: _english_parish(r) for v, r in data.items()})
            if git and _tracked(root, "data/fary.json"):
                _git(root, "rm", "-q", "data/fary.json")
                _git(root, "add", "data/parishes.json")
            else:
                os.remove(fary)
        step("data/fary.json -> data/parishes.json (English keys, B/M/D codes)", convert_parishes)

    volumes_path = os.path.join(root, "data", "volumes.json")
    volumes = _read_json(volumes_path, {})
    if any(isinstance(v, dict) and "snimku" in v for v in volumes.values()):
        def rename_scans():
            _write_json(volumes_path, {k: ({("scans" if f == "snimku" else f): x for f, x in v.items()}
                                           if isinstance(v, dict) else v) for k, v in volumes.items()})
        step("data/volumes.json: snimku -> scans", rename_scans)

    # path values in data/ (records citing zdroje/<key>.jpg, documents ...); history files stay as written
    rewrites = []
    for rel, path in _data_files(root):
        if rel.startswith(HISTORY):
            continue
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
        if not re.search(r'"(pracovni|zdroje|vyrezy|dokumenty)/', text):   # no path value can start with one
            continue
        if rel.endswith(".jsonl"):
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            new_rows = [_rewrite_paths(r) for r in rows]
            if new_rows != rows:
                rewrites.append((rel, path, "\n".join(json.dumps(r, ensure_ascii=False) for r in new_rows) + "\n"))
        else:
            data = json.loads(text)
            new_data = _rewrite_paths(data)
            if new_data != data:
                rewrites.append((rel, path, json.dumps(new_data, ensure_ascii=False, indent=1) + "\n"))
    for rel, path, new_text in rewrites:
        def write(path=path, new_text=new_text):
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(new_text)
        step(f"{rel}: path values -> English folders", write)

    attrs = os.path.join(root, ".gitattributes")
    if os.path.isfile(attrs):
        with open(attrs, encoding="utf-8") as f:
            text = f.read()
        new_text = re.sub(r"(?m)^(vyrezy|zdroje|dokumenty)/", lambda m: NEW_NAME[m.group(1)] + "/", text)
        if new_text != text:
            def write_attrs():
                with open(attrs, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new_text)
            step(".gitattributes: Git LFS lines for sources/, crops/, documents/", write_attrs)

    ignore = os.path.join(root, ".gitignore")
    ignored = open(ignore, encoding="utf-8").read().split() if os.path.isfile(ignore) else []
    if "work/" not in ignored:
        def add_ignore():
            with open(ignore, "a", encoding="utf-8", newline="\n") as f:
                f.write(("" if not ignored else "\n") + "work/\n")
        step(".gitignore: work/", add_ignore)

    def mark_project():
        path = os.path.join(root, "project.json")
        cfg = _read_json(path, {})
        cfg["layout"] = "english"
        _write_json(path, cfg)
    step('project.json: "layout": "english"', mark_project)

    def changelog():
        path = os.path.join(root, "CHANGELOG.md")
        note = (f"## {datetime.date.today().isoformat()}\n\n- Moved the workspace to the English folder names with "
                "`engine migrate`: " + "; ".join(s for s in steps if not s.startswith("CHANGELOG")) + ".\n")
        old = open(path, encoding="utf-8").read() if os.path.isfile(path) else "# Changelog\n"
        head, _, rest = old.partition("\n")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{head}\n\n{note}" + (f"\n{rest.lstrip()}" if rest.strip() else ""))
    step("CHANGELOG.md: a note about the migration", changelog)

    notes = res["notes"]
    notes.append("Review the staged changes with `git status`, then `git commit` them.")
    notes.append("Restart a running web server (astro dev, start:ssr): it keeps the folder layout it read at start.")
    if had_fary:
        notes.append("Workspace scripts and tests that read data/fary.json or its Czech keys (fara, knihy, druhy, N/O/Z) "
                     "must move to data/parishes.json (parish, books, kinds, B/M/D).")
    notes.append("mentions_left lists files that still name the old folders in free text; look at them by hand.")

    # what still names the old folders in free text: listed for the user to look at (after the path rewrites,
    # also in a dry run)
    rewritten = {rel: text for rel, _, text in rewrites}
    for rel, path in list(_data_files(root)) + [(n, os.path.join(root, n)) for n in TEXT_FILES]:
        if rel.startswith(HISTORY) or not os.path.isfile(path):
            continue
        if rel in rewritten:
            count = len(MENTION.findall(rewritten[rel]))
        else:
            with open(path, encoding="utf-8-sig") as f:
                count = len(MENTION.findall(f.read()))
        if count:
            res["mentions_left"][rel] = count
    return res
