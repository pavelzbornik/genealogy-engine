"""Move a workspace from the Czech folder and file names to the English ones (issue #17).

Run it one workspace at a time, after a backup, with a clean Git working tree, and with every engine process and the
web server stopped:

    python -I -X utf8 -m engine migrate --dry-run     # the steps, nothing changed
    python -I -X utf8 -m engine migrate

Steps: pracovni/ -> work/, zdroje/ -> sources/, vyrezy/ -> crops/, dokumenty/ -> documents/ (tracked files with
`git mv`); data/novinky.md -> data/news.md; data/pribeh.md -> data/story.md; data/zajimavosti.md ->
data/curiosities.md; data/pribehy/ -> data/stories/; data/fary.json -> data/parishes.json with English keys and B/M/D
codes; data/pozvanky.json -> data/invites.json with English keys; the snimku key in data/volumes.json -> scans; path
values in data/ and project.json that start with an old folder or name a moved file; the LFS lines in .gitattributes; the renamed paths and work/ in .gitignore; "layout": "english" in project.json; a note in CHANGELOG.md. Everything it writes
is staged, ready for `git commit`. Free-text mentions of the old names (notes, transcriptions, AGENTS.md ...) are
listed, not rewritten, and logs stay as written.

It reads and checks everything before it changes anything. If a step still fails (a file held open on Windows, a
full disk), the error lists the steps that ran and how to put the workspace back (see UNDO).
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import shutil
import subprocess
from typing import Any, Callable, Dict, List, Optional, Tuple

from .layout import FOLDERS, is_unmigrated
from .storage import workspace_lock

# English key -> the key data/fary.json uses (cz/parishes.py has the same map), and its record-type codes
PARISH_KEYS = {"parish": "fara", "place_id": "id_mista", "portal_name": "nazev_portal", "found_on": "zjisteno",
               "books": "knihy", "number": "cislo", "kinds": "druhy", "index": "rejstrik", "note": "pozn"}
PARISH_CODES = {"N": "B", "O": "M", "Z": "D"}
MEDIA_KINDS = ("sources", "crops", "documents")
OLD_PREFIX = re.compile(r"^(pracovni|zdroje|vyrezy|dokumenty)/")
TEXTS = (("data/novinky.md", "data/news.md"), ("data/pribeh.md", "data/story.md"),
         ("data/zajimavosti.md", "data/curiosities.md"))
STORIES = ("data/pribehy", "data/stories")
INVITES = ("data/pozvanky.json", "data/invites.json")
INVITE_KEYS = {"jmeno": "name", "otisk": "hash", "vytvoreno": "created"}   # as in core/invites.py
MENTION = re.compile(r"(?<![\w/.-])(pracovni|zdroje|vyrezy|dokumenty)/|data/(?:pribehy/|(?:novinky|pribeh|zajimavosti)\.md|"
                     r"(?:fary|pozvanky)\.json)")
HISTORY = ("data/log/", "data/merges/")   # what happened then, under the names used then
NEW_NAME = {old: new for new, old in FOLDERS.values()}
TEXT_FILES = ("AGENTS.md", "CLAUDE.md", "README.md")
UNDO = ("To put the workspace back, run `git restore --source=HEAD --staged --worktree -- .` in the workspace folder, "
        "move work/ back to pracovni/ if it was moved, and move back the untracked files that went into sources/, "
        "crops/, documents/ or data/stories/ (`git status` lists them). Check data/novinky.md.before-migrate, "
        "data/fary.json.before-migrate and the other data/*.before-migrate files. Only if this run created the backup and the original is absent, "
        "rename it back by removing .before-migrate. Never overwrite a file. Fix the cause and run "
        "`migrate --dry-run` before retrying.")
LOCK_WAIT_S = 2.0   # an engine process holding the lock longer than this is busy: refuse rather than wait


def _git(root: str, *args: str) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    except OSError:
        return None


def _git_ok(root: str, *args: str) -> None:
    r = _git(root, *args)
    if r is None or r.returncode != 0:
        raise OSError(f"git {' '.join(args)} failed: {r.stderr.strip() if r else 'git not found'}")


def _in_git(root: str) -> bool:
    r = _git(root, "rev-parse", "--is-inside-work-tree")
    return bool(r and r.returncode == 0 and r.stdout.strip() == "true")


def _uncommitted(root: str) -> List[str]:
    r = _git(root, "status", "--porcelain", "--untracked-files=no", "--", ".")
    return [line for line in (r.stdout.splitlines() if r and r.returncode == 0 else []) if line.strip()]


def _tracked(root: str, rel: str) -> bool:
    r = _git(root, "ls-files", "--", rel)
    return bool(r and r.returncode == 0 and r.stdout.strip())


def _read_json(path: str, default: Any, rel: str) -> Any:
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as exc:
        raise ValueError(f"{rel} is not valid JSON ({exc}); fix it, then run migrate again") from None


def _json_text(data: Any, sort_keys: bool = False) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1, sort_keys=sort_keys) + "\n"


def _write_text(path: str, text: str) -> None:
    """Write through a temp file, so a failure never leaves half a file."""
    tmp = path + ".tmp_migrate"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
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


def _moved_text(value: str) -> str:
    """The new path of a moved story, news, highlights or invite file, when `value` is exactly such a path."""
    if value.startswith(STORIES[0] + "/"):
        return STORIES[1] + value[len(STORIES[0]):]
    return dict(TEXTS + (INVITES,)).get(value, value)


def _rewrite_paths(value: Any) -> Any:
    """Path values that start with an old folder or name a moved file get the new path, and so do keys that name a moved
    file (book settings); everything else is left as it is."""
    if isinstance(value, str):
        m = OLD_PREFIX.match(value)
        return NEW_NAME[m.group(1)] + "/" + value[m.end():] if m else _moved_text(value)
    if isinstance(value, list):
        return [_rewrite_paths(v) for v in value]
    if isinstance(value, dict):
        return {_moved_text(k): _rewrite_paths(v) for k, v in value.items()}
    return value


def _ignore_rules(text: str) -> str:
    """.gitignore rules for a renamed folder or file, under its new name: what Git ignored must stay ignored."""
    text = re.sub(r"(?m)^(!?/?)(vyrezy|zdroje|dokumenty)(?=/|\s*$)", lambda m: m.group(1) + NEW_NAME[m.group(2)], text)
    for old, new in TEXTS + (STORIES, INVITES, ("data/fary.json", "data/parishes.json")):
        text = re.sub(rf"(?m)^(!?/?){re.escape(old)}(?=/|\s*$)", lambda m: m.group(1) + new, text)
    return text


def _data_files(root: str, suffixes: Tuple[str, ...] = (".json", ".jsonl")):
    for dirpath, _, names in os.walk(os.path.join(root, "data")):
        for name in sorted(names):
            if name.endswith(suffixes) and not name.startswith(".tmp"):
                path = os.path.join(dirpath, name)
                yield os.path.relpath(path, root).replace(os.sep, "/"), path


def _heading_only(path: str) -> bool:
    with open(path, encoding="utf-8-sig") as f:
        return all(not line.strip() or line.startswith("# ") for line in f)


def _merge_move(src: str, dst: str) -> None:
    """Move what is left in src into dst, merging folders file by file (git mv moved the tracked files already)."""
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if os.path.isdir(s) and os.path.isdir(d):
            _merge_move(s, d)
        elif os.path.exists(d):
            raise OSError(f"{d} exists already; {s} was left where it is")
        else:
            shutil.move(s, d)
    os.rmdir(src)


def _changelog_text(old: Optional[str], note: str) -> str:
    if not old or not old.strip():
        return f"# Changelog\n\n{note}"
    first, _, rest = old.partition("\n")
    if first.startswith("# "):
        return f"{first}\n\n{note}\n{rest.lstrip()}" if rest.strip() else f"{first}\n\n{note}"
    return f"# Changelog\n\n{note}\n{old.lstrip()}"


def migrate_workspace(root: str, dry_run: bool = False, force: bool = False) -> Dict[str, Any]:
    """Migrate one workspace; with dry_run, only report the steps. Raises ValueError when it must not run or when a
    step fails (the message then lists the steps that ran and how to undo them)."""
    root = os.path.abspath(root)
    res: Dict[str, Any] = {"root": root, "dry_run": dry_run, "already_migrated": False, "steps": [],
                           "mentions_left": {}, "notes": []}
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
        raise ValueError("pracovni/engine.lock exists: another engine process is writing; stop every engine process "
                         "and the web server, or delete the lock if no process is running")
    for kind in ("work",) + MEDIA_KINDS:
        new, old = FOLDERS[kind]
        if os.path.isdir(os.path.join(root, old)) and os.path.isdir(os.path.join(root, new)) and os.listdir(os.path.join(root, new)):
            raise ValueError(f"{new}/ already has files and {old}/ exists too; merge them by hand first")
    for old, new in TEXTS:
        new_path = os.path.join(root, new)
        if os.path.isfile(os.path.join(root, old)) and os.path.isfile(new_path) and not _heading_only(new_path):
            raise ValueError(f"{new} and {old} both have entries; merge them into {new} by hand first")
    old_stories, new_stories = (os.path.join(root, rel) for rel in STORIES)
    if os.path.isdir(old_stories) and os.path.isdir(new_stories) and os.listdir(new_stories):
        raise ValueError("data/stories/ already has files and data/pribehy/ exists too; merge them by hand first")
    if os.path.isfile(os.path.join(root, INVITES[0])) and _read_json(os.path.join(root, INVITES[1]), [], INVITES[1]):
        raise ValueError(f"{INVITES[1]} and {INVITES[0]} both list invites; merge them into {INVITES[1]} by hand first")

    pracovni = os.path.join(root, "pracovni")
    had_pracovni = os.path.isdir(pracovni)   # the lock below creates pracovni/ if it is missing
    lock = contextlib.ExitStack()
    if not dry_run:   # plan and the data steps under the lock, so no engine write lands in between
        try:
            lock.enter_context(workspace_lock(root, timeout_s=LOCK_WAIT_S))
        except TimeoutError:
            _drop_empty(pracovni, had_pracovni)
            raise ValueError("another engine process is writing (it holds the workspace lock); stop every engine "
                             "process and the web server, then run migrate again") from None
    try:
        return _migrate_locked(root, res, git, dry_run, had_pracovni, lock)
    finally:
        lock.close()
        _drop_empty(pracovni, had_pracovni)


def _drop_empty(path: str, existed: bool) -> None:
    """Remove a folder the workspace lock created, if it is empty (a fresh clone has no git-ignored pracovni/)."""
    if not existed and os.path.isdir(path) and not os.listdir(path):
        os.rmdir(path)


def _migrate_locked(root: str, res: Dict[str, Any], git: bool, dry_run: bool, had_pracovni: bool,
                    lock: contextlib.ExitStack) -> Dict[str, Any]:
    # --- plan: read and check everything first; nothing is written until the whole plan is known -----------------
    locked: List[Tuple[str, Callable[[], None]]] = []   # run while holding the workspace lock (in pracovni/)
    after: List[Tuple[str, Callable[[], None]]] = []    # pracovni/ itself, the layout marker, the changelog
    written: List[str] = []                             # files to stage

    def stage(rel: str) -> None:
        """Stage a written file at once, so `git restore` in the undo text also removes files migrate created."""
        written.append(rel)
        if git:
            _git_ok(root, "add", "--", rel)

    def put(rel: str, text: str) -> Callable[[], None]:
        def act():
            _write_text(os.path.join(root, rel), text)
            stage(rel)
        return act

    def move_folder(old: str, new: str) -> Callable[[], None]:
        def act():
            src, dst = os.path.join(root, old), os.path.join(root, new)
            if os.path.isdir(dst):
                os.rmdir(dst)   # empty (checked above)
            if git and _tracked(root, old):
                _git_ok(root, "mv", old, new)
                if os.path.isdir(src):   # untracked files git mv left behind
                    _merge_move(src, dst)
            else:
                os.rename(src, dst)
        return act

    for kind in MEDIA_KINDS:
        new, old = FOLDERS[kind]
        if os.path.isdir(os.path.join(root, old)):
            locked.append((f"{old}/ -> {new}/", move_folder(old, new)))

    def require_unused(rel: str) -> None:
        if os.path.lexists(os.path.join(root, rel)):
            raise ValueError(f"{rel} already exists; save it outside the workspace and resolve the conflict before retrying")

    def move_text(old: str, new: str, tracked: bool) -> Callable[[], None]:
        def act():
            src, dst = os.path.join(root, old), os.path.join(root, new)
            if os.path.isfile(dst):
                if git and _tracked(root, new):
                    _git_ok(root, "rm", "-q", new)   # only init's heading (checked above)
                else:
                    os.remove(dst)
            if tracked:
                _git_ok(root, "mv", old, new)
            else:   # no copy in Git: keep the original aside, so the undo recipe cannot delete the only copy
                shutil.copy2(src, dst)
                os.replace(src, src + ".before-migrate")
                stage(new)
        return act

    kept_aside: List[str] = []   # originals that were not in Git
    for old, new in TEXTS:
        if os.path.isfile(os.path.join(root, old)):
            tracked = bool(git and _tracked(root, old))
            if not tracked:
                require_unused(old + ".before-migrate")
                kept_aside.append(old)
            locked.append((f"{old} -> {new}", move_text(old, new, tracked)))
    if os.path.isdir(os.path.join(root, STORIES[0])):
        locked.append((f"{STORIES[0]}/ -> {STORIES[1]}/", move_folder(*STORIES)))

    invites_old = os.path.join(root, INVITES[0])
    invites_private = False
    if os.path.isfile(invites_old):
        invites_private = not (git and _tracked(root, INVITES[0]))
        if invites_private:
            require_unused(INVITES[0] + ".before-migrate")
            if git and _tracked(root, INVITES[1]):
                raise ValueError(f"{INVITES[0]} is not in Git but the empty {INVITES[1]} is, so the names would reach the "
                                 f"next commit; decide which it should be and remove {INVITES[1]} by hand first")
        invites_text = _json_text([{INVITE_KEYS.get(k, k): v for k, v in row.items()}
                                   for row in _read_json(invites_old, [], INVITES[0])])

        def convert_invites():
            if invites_private:   # the list names people: what was kept out of Git is not staged under its new name
                _write_text(os.path.join(root, INVITES[1]), invites_text)
                os.replace(invites_old, invites_old + ".before-migrate")
            else:
                put(INVITES[1], invites_text)()
                _git_ok(root, "rm", "-q", INVITES[0])
        locked.append((f"{INVITES[0]} -> {INVITES[1]} (English keys)", convert_invites))

    fary = os.path.join(root, "data", "fary.json")
    had_fary = os.path.isfile(fary)
    fary_tracked = had_fary and git and _tracked(root, "data/fary.json")
    if had_fary:
        require_unused("data/parishes.json")
        if not fary_tracked:
            require_unused("data/fary.json.before-migrate")
        parishes_text = _json_text({v: _english_parish(r) for v, r in _read_json(fary, {}, "data/fary.json").items()})

        def convert_parishes():
            put("data/parishes.json", parishes_text)()
            if fary_tracked:
                _git_ok(root, "rm", "-q", "data/fary.json")
            else:   # no copy in Git: keep the original next to the new file
                os.replace(fary, fary + ".before-migrate")
        locked.append(("data/fary.json -> data/parishes.json (English keys, B/M/D codes)", convert_parishes))

    volumes = _read_json(os.path.join(root, "data", "volumes.json"), {}, "data/volumes.json")
    renamed = _rewrite_paths({k: ({("scans" if f == "snimku" else f): x for f, x in v.items()} if isinstance(v, dict) else v)
                              for k, v in volumes.items()})
    if renamed != volumes:
        locked.append(("data/volumes.json: snimku -> scans, path values -> English folders",
                       put("data/volumes.json", _json_text(renamed, sort_keys=True))))

    # path values in data/ (records citing zdroje/<key>.jpg, documents ...); history files stay as written
    rewritten: Dict[str, str] = {}
    for rel, path in _data_files(root):
        if rel.startswith(HISTORY) or rel in ("data/fary.json", "data/volumes.json", INVITES[0]):
            continue
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
        if not re.search(r'"(pracovni|zdroje|vyrezy|dokumenty|data/pribehy)/|"data/\w+\.(md|json)"', text):
            continue   # no path value can start with an old folder
        try:
            if rel.endswith(".jsonl"):
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
                new_rows = [_rewrite_paths(r) for r in rows]
                new_text = "\n".join(json.dumps(r, ensure_ascii=False) for r in new_rows) + "\n" if new_rows != rows else None
            else:
                data = json.loads(text)
                new_data = _rewrite_paths(data)
                new_text = _json_text(new_data) if new_data != data else None
        except ValueError as exc:
            raise ValueError(f"{rel} is not valid JSON ({exc}); fix it, then run migrate again") from None
        if new_text is not None:
            rewritten[rel] = new_text
            locked.append((f"{rel}: path values -> English folders", put(rel, new_text)))

    attrs = os.path.join(root, ".gitattributes")
    if os.path.isfile(attrs):
        with open(attrs, encoding="utf-8") as f:
            text = f.read()
        new_text = re.sub(r"(?m)^(/?)(vyrezy|zdroje|dokumenty)/", lambda m: m.group(1) + NEW_NAME[m.group(2)] + "/", text)
        if new_text != text:
            locked.append((".gitattributes: Git LFS lines for sources/, crops/, documents/", put(".gitattributes", new_text)))

    ignore = os.path.join(root, ".gitignore")
    ignore_text = open(ignore, encoding="utf-8").read() if os.path.isfile(ignore) else ""
    new_ignore = _ignore_rules(ignore_text)
    ignore_step = ".gitignore: " + ("ignore rules for the renamed paths, " if new_ignore != ignore_text else "") + "work/"
    if "work/" not in ignore_text.split():
        new_ignore += ("" if not new_ignore or new_ignore.endswith("\n") else "\n") + "work/\n"
    if new_ignore != ignore_text:
        locked.append((ignore_step, put(".gitignore", new_ignore)))

    if had_pracovni:
        after.append(("pracovni/ -> work/", move_folder("pracovni", "work")))
    project = _read_json(os.path.join(root, "project.json"), {}, "project.json")
    moved = _rewrite_paths(project)
    after.append(('project.json: "layout": "english"' + (", paths of the renamed files" if moved != project else ""),
                  put("project.json", _json_text(dict(moved, layout="english")))))
    changelog = os.path.join(root, "CHANGELOG.md")
    old_log = open(changelog, encoding="utf-8-sig").read() if os.path.isfile(changelog) else None
    summary = "; ".join(text for text, _ in locked + after)
    note = (f"## {datetime.date.today().isoformat()}\n\n- Moved the workspace to the English folder names with "
            f"`engine migrate`: {summary}.\n")
    after.append(("CHANGELOG.md: a note about the migration", put("CHANGELOG.md", _changelog_text(old_log, note))))

    res["steps"] = [text for text, _ in locked + after]
    notes = res["notes"]
    if dry_run:
        notes.append("Stop every engine process and the web server before the real run, and back the workspace up.")
    notes.append("Review the staged changes with `git status`, then `git commit` them.")
    notes.append("Restart a running web server (astro dev, start:ssr): it keeps the folder layout it read at start.")
    if had_fary:
        notes.append("Workspace scripts and tests that read data/fary.json or its Czech keys (fara, knihy, druhy, N/O/Z) "
                     "must move to data/parishes.json (parish, books, kinds, B/M/D).")
        if not fary_tracked:
            notes.append("data/fary.json was not in Git, so the original stays as data/fary.json.before-migrate.")
    for old in kept_aside:
        notes.append(f"{old} was not in Git, so the original stays as {old}.before-migrate.")
    if invites_private:
        notes.append(f"{INVITES[0]} was not in Git, so {INVITES[1]} is not staged and the original stays as "
                     f"{INVITES[0]}.before-migrate. To undo, delete {INVITES[1]} and rename the original back.")
    notes.append("mentions_left lists files that still name the old folders in free text; look at them by hand.")

    # what still names the old folders in free text, after the path rewrites (also in a dry run)
    for rel, path in list(_data_files(root, (".json", ".jsonl", ".md"))) + [(n, os.path.join(root, n)) for n in TEXT_FILES]:
        if rel.startswith(HISTORY) or not os.path.isfile(path):
            continue
        if rel in rewritten:
            count = len(MENTION.findall(rewritten[rel]))
        else:
            with open(path, encoding="utf-8-sig") as f:
                count = len(MENTION.findall(f.read()))
        if count:
            res["mentions_left"][rel] = count
    if dry_run:
        return res

    # --- apply ------------------------------------------------------------------------------------------------------
    done: List[str] = []
    try:
        for text, act in locked:     # still under the lock taken before the plan
            act()
            done.append(text)
        lock.close()                 # pracovni/ holds the lock file, so it moves once the lock is released
        for text, act in after:
            act()
            done.append(text)
    except (OSError, ValueError, TimeoutError) as exc:
        steps = [text for text, _ in locked + after]
        failed = steps[len(done)] if len(done) < len(steps) else "staging"
        created = f" Files it wrote: {', '.join(dict.fromkeys(written))}." if written else ""
        if not done and not written and " -> " not in failed:   # a single atomic write that did not happen
            raise ValueError(f"migrate stopped at its first step ({failed}) before changing anything: {exc}") from None
        ran = "; ".join(done) or "none"
        undo = UNDO + (f" Delete {INVITES[1]} if this run wrote it." if invites_private else "")
        raise ValueError(f"migrate stopped at {failed}: {exc}. Steps that ran: {ran}.{created} {undo}") from None
    return res
