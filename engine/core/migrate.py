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
import tempfile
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
PARISHES = ("data/fary.json", "data/parishes.json")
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


def _git(root: str, *args: str, literal: bool = True) -> Optional[subprocess.CompletedProcess]:
    """Run git in the workspace. Paths are literal (a file named "a[1].json" is not a pattern), except for commands
    such as check-ignore that take plain paths and refuse that option."""
    try:
        return subprocess.run(["git", "-C", root, *(["--literal-pathspecs"] if literal else []), *args],
                              capture_output=True, text=True)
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


def _ignored(root: str, rel: str) -> bool:
    """Whether Git ignores `rel` or a folder above it (a tracked file counts as not ignored). Stops on a git error."""
    r = _git(root, "check-ignore", "-q", "--", rel, literal=False)
    if r is None or r.returncode not in (0, 1):
        raise ValueError(f"could not list the files Git ignores (git check-ignore {rel}: "
                         f"{r.stderr.strip() if r else 'git not found'}); fix that, then run migrate again")
    return r.returncode == 0


def _ignored_units(root: str) -> List[Tuple[str, bool]]:
    """Every path Git ignores in the workspace, as (path, is_folder): a folder that Git ignores as a whole, or a file.
    A folder Git lists although it ignores only some of the files in it gives those files. Stops on a git error."""
    def listing(*args: str) -> List[str]:
        r = _git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", *args)
        if r is None or r.returncode != 0:
            raise ValueError("could not list the files Git ignores (git ls-files: "
                             f"{r.stderr.strip() if r else 'git not found'}); fix that, then run migrate again")
        return [rel for rel in r.stdout.split("\0") if rel]
    units: Dict[str, bool] = {}
    for rel in listing("--directory", "--", "."):
        if not rel.endswith("/"):
            units[rel] = False
        elif _ignored(root, rel.rstrip("/")):
            units[rel] = True
        else:
            units.update((inner, False) for inner in listing("--", rel) if not inner.endswith("/"))
    return list(units.items())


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


def _moved_text(value: str, stories: frozenset = frozenset()) -> str:
    """The new path of a moved story, news, highlights or invite file, when `value` is exactly such a path. A story
    path counts only when it names a file or folder that moves, so prose that starts with one stays as written."""
    if value.rstrip("/") in stories:
        return STORIES[1] + value[len(STORIES[0]):]
    return dict(TEXTS + (INVITES,)).get(value, value)


def _rewrite_paths(value: Any, stories: frozenset = frozenset()) -> Any:
    """Path values that start with an old folder or name a moved file get the new path, and so do keys that name a moved
    file (book settings); everything else is left as it is."""
    if isinstance(value, str):
        m = OLD_PREFIX.match(value)
        return NEW_NAME[m.group(1)] + "/" + value[m.end():] if m else _moved_text(value, stories)
    if isinstance(value, list):
        return [_rewrite_paths(v, stories) for v in value]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        came_from: Dict[str, str] = {}
        for k, v in value.items():
            new = _moved_text(k, stories)
            if new in out:
                raise ValueError(f"settings exist for both {came_from[new]} and {k}, which become one file; "
                                 "merge them by hand first")
            out[new], came_from[new] = _rewrite_paths(v, stories), k
        return out
    return value


def _new_path(rel: str) -> str:
    """Where migrate puts a file or folder of the workspace."""
    m = OLD_PREFIX.match(rel)
    if m:
        return NEW_NAME[m.group(1)] + "/" + rel[m.end():]
    for old, new in TEXTS + (STORIES, INVITES, PARISHES):
        if rel == old or rel.startswith(old + "/"):
            return new + rel[len(old):]
    return rel


OLD_BASENAMES = {"pracovni": "work", "zdroje": "sources", "vyrezy": "crops", "dokumenty": "documents",
                 "pribehy": "stories", "novinky.md": "news.md", "pribeh.md": "story.md", "zajimavosti.md": "curiosities.md",
                 "fary.json": "parishes.json", "pozvanky.json": "invites.json"}
_ANCHORED = re.compile(r"^(!?/?(?:\*\*/)?)(data/(?:novinky|pribeh|zajimavosti)\.md|data/(?:fary|pozvanky)\.json|data/pribehy|"
                       r"zdroje|vyrezy|dokumenty|pracovni)(?=/|$)")
_UNANCHORED = re.compile(r"^(!?(?:\*\*/)?)(" + "|".join(re.escape(n) for n in OLD_BASENAMES) + r")(?=/|$)")


def _translated_rule(line: str) -> Optional[str]:
    """The same ignore rule for the English name of a renamed folder or file, or None when the rule names none."""
    if not line.strip() or line.startswith("#"):
        return None
    m = _ANCHORED.match(line)
    if m:
        return m.group(1) + _new_path(m.group(2) + "/")[:-1] + line[m.end():]
    m = _UNANCHORED.match(line)
    rest = line[m.end():] if m else ""
    if m and ("**/" in m.group(1) or "/" not in rest.rstrip("/")):   # a pattern without an inner slash matches anywhere
        return m.group(1) + OLD_BASENAMES[m.group(2)] + rest
    return None


def _with_translations(text: str, extra: Tuple[str, ...] = ()) -> str:
    """The rules as they are, then a copy of each rule that names an old path, under its new name and in the same order
    (also when the same line is already earlier in the file, so the copies keep their precedence). The old rules stay,
    so a file keeps its protection at every step and after a failed run."""
    lines = text.splitlines()
    added = [t for t in (_translated_rule(line) for line in lines) if t]
    added += [line for line in extra if line not in lines and line not in added]
    return "\n".join(lines + added) + "\n" if added else text


def _still_ignored(root: str, gitignore: str, exclude: str, units: List[Tuple[str, bool]], extra: List[str]) -> List[str]:
    """Which paths Git would not ignore under the planned rules, before or after the moves: every ignored file and
    ignored folder (`units`, as (path, is_folder)) at its old and at its new place, and `extra` paths where they are.

    A scratch repository gets the planned root .gitignore and local exclusions, each other .gitignore of the workspace
    (not a symlinked one, which Git does not read) at its old and new place, and the workspace's excludesFile and
    ignoreCase. A folder counts as ignored only when Git ignores the folder itself; otherwise each real file in it is
    checked."""
    def setting(key: str) -> str:
        r = _git(root, "config", "--get", key)
        return r.stdout.strip() if r and r.returncode == 0 else ""
    config = ["-c", f"core.ignoreCase={setting('core.ignoreCase') or 'false'}"]
    if setting("core.excludesFile"):
        config += ["-c", f"core.excludesFile={setting('core.excludesFile')}"]
    unit_folders = {rel.rstrip("/") for rel, folder in units if folder}
    with tempfile.TemporaryDirectory(prefix="migrate-check-") as scratch:
        def make(rel: str, text: str = "") -> None:
            path = os.path.join(scratch, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

        def scratch_git(*args: str, stdin: str = "") -> subprocess.CompletedProcess:
            return subprocess.run(["git", "-C", scratch, *config, *args], input=stdin, capture_output=True, text=True)
        subprocess.run(["git", "init", "-q", scratch], check=True, capture_output=True)
        make(".gitignore", gitignore)
        make(".git/info/exclude", exclude)
        for dirpath, dirnames, names in os.walk(root):
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
            dirnames[:] = [d for d in dirnames if d != ".git"
                           and (d if rel_dir == "." else f"{rel_dir}/{d}") not in unit_folders]   # Git does not look inside
            path = os.path.join(dirpath, ".gitignore")
            if rel_dir != "." and ".gitignore" in names and not os.path.islink(path):
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                for place in {rel_dir + "/", _new_path(rel_dir + "/")}:
                    make(place + ".gitignore", text)
        files: Dict[str, str] = {}    # scratch path -> path to report
        folders: Dict[str, str] = {}  # scratch folder -> workspace folder it holds
        for rel, folder in units:
            for place in dict.fromkeys((rel, _new_path(rel))):
                if folder:
                    make(place + "migrate-probe")
                    folders[place.rstrip("/")] = rel.rstrip("/")
                else:
                    make(place)
                    files[place] = place
        for rel in extra:
            make(rel)
            files[rel] = rel
        if folders:
            r = scratch_git("check-ignore", "-z", "--stdin", stdin="\0".join(folders) + "\0")
            if r.returncode not in (0, 1):
                raise ValueError(f"could not check the ignore rules (git check-ignore: {r.stderr.strip()})")
            for place in set(folders) - set(filter(None, r.stdout.split("\0"))):   # not ignored as a whole
                source = os.path.join(root, *folders[place].split("/"))
                for dirpath, _, names in os.walk(source):
                    for name in names:
                        inner = os.path.relpath(os.path.join(dirpath, name), source).replace(os.sep, "/")
                        make(f"{place}/{inner}")
                        files[f"{place}/{inner}"] = f"{place}/{inner}"
        r = scratch_git("--literal-pathspecs", "ls-files", "-z", "--others", "--exclude-standard")
        if r.returncode != 0:
            raise ValueError(f"could not check the ignore rules (git ls-files: {r.stderr.strip()})")
        return sorted(files[rel] for rel in r.stdout.split("\0") if rel in files)


def _data_files(root: str, suffixes: Tuple[str, ...] = (".json", ".jsonl")):
    for dirpath, _, names in os.walk(os.path.join(root, "data")):
        for name in sorted(names):
            if name.endswith(suffixes) and not name.startswith(".tmp"):
                path = os.path.join(dirpath, name)
                yield os.path.relpath(path, root).replace(os.sep, "/"), path


def _placeholder(path: str, heading: bool) -> bool:
    """Whether a file holds nothing to keep: it is empty or, for the news page that init creates, has one heading."""
    with open(path, encoding="utf-8-sig") as f:
        lines = [line for line in f if line.strip()]
    return not lines or (heading and len(lines) == 1 and lines[0].startswith("# "))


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
        if os.path.isfile(os.path.join(root, old)) and os.path.isfile(new_path) \
                and not _placeholder(new_path, heading=new == "data/news.md"):
            raise ValueError(f"{new} and {old} both have text; merge them into {new} by hand first")
    old_stories, new_stories = (os.path.join(root, rel) for rel in STORIES)
    if os.path.isdir(old_stories) and os.path.isdir(new_stories) and os.listdir(new_stories):
        raise ValueError("data/stories/ already has files and data/pribehy/ exists too; merge them by hand first")
    if os.path.isfile(os.path.join(root, INVITES[0])) and _read_json(os.path.join(root, INVITES[1]), [], INVITES[1]):
        raise ValueError(f"{INVITES[1]} and {INVITES[0]} both list invites; merge them into {INVITES[1]} by hand first")

    old_work = os.path.join(root, "pracovni")
    had_old_work = os.path.isdir(old_work)   # the lock below creates pracovni/ if it is missing
    lock = contextlib.ExitStack()
    if not dry_run:   # plan and the data steps under the lock, so no engine write lands in between
        try:
            lock.enter_context(workspace_lock(root, timeout_s=LOCK_WAIT_S))
        except TimeoutError:
            _drop_empty(old_work, had_old_work)
            raise ValueError("another engine process is writing (it holds the workspace lock); stop every engine "
                             "process and the web server, then run migrate again") from None
    try:
        return _migrate_locked(root, res, git, dry_run, had_old_work, lock)
    finally:
        lock.close()
        _drop_empty(old_work, had_old_work)


def _drop_empty(path: str, existed: bool) -> None:
    """Remove a folder the workspace lock created, if it is empty (a fresh clone has no git-ignored pracovni/)."""
    if not existed and os.path.isdir(path) and not os.listdir(path):
        os.rmdir(path)


def _migrate_locked(root: str, res: Dict[str, Any], git: bool, dry_run: bool, had_old_work: bool,
                    lock: contextlib.ExitStack) -> Dict[str, Any]:
    # --- plan: read and check everything first; nothing is written until the whole plan is known -----------------
    locked: List[Tuple[str, Callable[[], None]]] = []   # run while holding the workspace lock (in pracovni/)
    after: List[Tuple[str, Callable[[], None]]] = []    # pracovni/ itself, the layout marker, the changelog
    written: List[str] = []                             # files to stage

    def stage(rel: str, force: bool = False) -> None:
        """Stage a written file at once, so `git restore` in the undo text also removes files migrate created. `force`
        stages it although a rule covers it: the file it replaces was in Git despite that rule."""
        written.append(rel)
        if git:
            _git_ok(root, "add", *(["-f"] if force else []), "--", rel)

    def put(rel: str, text: str, force: bool = False) -> Callable[[], None]:
        def act():
            _write_text(os.path.join(root, rel), text)
            stage(rel, force)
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

    # Files that Git does not hold stay out of the next commit under their new names too.
    hidden: List[str] = []                # ignored files and folders that get a new name, and ignored recovery copies
    put_back: List[Tuple[str, str]] = []  # (new name, old name) of ignored files that were only renamed

    def keep_private(old: str, new: str) -> None:
        if _tracked(root, new):
            raise ValueError(f"{old} is not in Git but {new} is, so its text would reach the next commit; "
                             f"decide which it should be and remove {new} by hand first")

    def move_text(old: str, new: str, tracked: bool, ignored: bool) -> Callable[[], None]:
        def act():
            src, dst = os.path.join(root, old), os.path.join(root, new)
            if os.path.isfile(dst):
                if git and _tracked(root, new):
                    _git_ok(root, "rm", "-q", new)   # only a placeholder (checked above)
                else:
                    os.remove(dst)
            if tracked:
                _git_ok(root, "mv", old, new)
            elif ignored:
                os.rename(src, dst)
            else:   # no copy in Git: keep the original aside, so the undo recipe cannot delete the only copy
                shutil.copy2(src, dst)
                os.replace(src, src + ".before-migrate")
                stage(new)
        return act

    def convert(old: str, new: str, text: str, tracked: bool, private: bool) -> Callable[[], None]:
        def act():
            if private:
                _write_text(os.path.join(root, new), text)
            else:
                put(new, text, force=tracked)()
            if tracked:
                _git_ok(root, "rm", "-q", old)
            else:   # no copy in Git: keep the original next to the new file
                os.replace(os.path.join(root, old), os.path.join(root, old + ".before-migrate"))
        return act

    kept_aside: List[str] = []   # originals that were not in Git
    for old, new in TEXTS:
        if os.path.isfile(os.path.join(root, old)):
            tracked = bool(git and _tracked(root, old))
            ignored = bool(git and not tracked and _ignored(root, old))
            if ignored:
                keep_private(old, new)
                hidden.append(old)
                put_back.append((new, old))
            elif not tracked:
                require_unused(old + ".before-migrate")
                kept_aside.append(old)
            locked.append((f"{old} -> {new}", move_text(old, new, tracked, ignored)))
    if os.path.isdir(os.path.join(root, STORIES[0])):
        locked.append((f"{STORIES[0]}/ -> {STORIES[1]}/", move_folder(*STORIES)))

    had_parishes = os.path.isfile(os.path.join(root, PARISHES[0]))
    unstaged: List[Tuple[str, str]] = []   # converted files that are not staged
    for (old, new), step in ((INVITES, "English keys"), (PARISHES, "English keys, B/M/D codes")):
        if not os.path.isfile(os.path.join(root, old)):
            continue
        tracked = bool(git and _tracked(root, old))
        ignored = bool(git and not tracked and _ignored(root, old))
        private = ignored or bool(git and not tracked and old == INVITES[0])   # the invite list names people
        if old == PARISHES[0]:
            require_unused(new)
        if not tracked:
            require_unused(old + ".before-migrate")
        if private:
            keep_private(old, new)
            unstaged.append((old, new))
        elif not tracked:
            kept_aside.append(old)
        if ignored:
            hidden += [old, old + ".before-migrate"]
        content = _read_json(os.path.join(root, old), {}, old)
        text = _json_text([{INVITE_KEYS.get(k, k): v for k, v in row.items()} for row in content] if old == INVITES[0]
                          else {v: _english_parish(r) for v, r in content.items()})
        locked.append((f"{old} -> {new} ({step})", convert(old, new, text, tracked, private)))

    def require_in_git(rel: str) -> None:
        if git and not _tracked(root, rel):
            raise ValueError(f"{rel} is not in Git and names a renamed path, so a failed run could not restore it; commit "
                             "it, or move it out of the workspace until migrate is done")

    story_root = os.path.join(root, STORIES[0])
    stories = frozenset([STORIES[0]] + [os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")
                                        for d, dirs, files in os.walk(story_root) for n in dirs + files])
    volumes = _read_json(os.path.join(root, "data", "volumes.json"), {}, "data/volumes.json")
    renamed = _rewrite_paths({k: ({("scans" if f == "snimku" else f): x for f, x in v.items()} if isinstance(v, dict) else v)
                              for k, v in volumes.items()}, stories)
    if renamed != volumes:
        require_in_git("data/volumes.json")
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
                new_rows = [_rewrite_paths(r, stories) for r in rows]
                new_text = "\n".join(json.dumps(r, ensure_ascii=False) for r in new_rows) + "\n" if new_rows != rows else None
            else:
                data = json.loads(text)
                new_data = _rewrite_paths(data, stories)
                new_text = _json_text(new_data) if new_data != data else None
        except ValueError as exc:
            raise ValueError(f"{rel} is not valid JSON ({exc}); fix it, then run migrate again") from None
        if new_text is not None:
            require_in_git(rel)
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
    new_ignore = _with_translations(ignore_text, () if "work/" in ignore_text.split() else ("work/",))
    exclude_rel, exclude_text, new_exclude = "", "", ""
    if git:
        found = _git(root, "rev-parse", "--git-path", "info/exclude")
        exclude_rel = found.stdout.strip() if found and found.returncode == 0 else ""
        exclude_path = os.path.join(root, exclude_rel) if exclude_rel else ""
        exclude_text = open(exclude_path, encoding="utf-8").read() if exclude_path and os.path.isfile(exclude_path) else ""
        # local exclusions stay local; recovery copies of private files are never visible
        new_exclude = _with_translations(exclude_text, ("*.before-migrate",) if hidden else ())
        # Git decides: every path it ignores now must stay ignored, at its old and its new place, under the planned rules
        if os.path.islink(ignore):
            raise ValueError(".gitignore is a symbolic link; replace it with the file itself, then run migrate again")
        units = _ignored_units(root)
        known = {rel for rel, _ in units}
        extra = [rel for rel in hidden if rel.endswith(".before-migrate") or rel not in known]
        exposed = _still_ignored(root, new_ignore, new_exclude, units, extra)
        if exposed:
            raise ValueError("these paths are ignored now but would no longer be ignored under their new names: "
                             + ", ".join(exposed) + ". A later rule (!...) or another .gitignore shows them; add rules "
                             "that keep them ignored, commit, then run migrate again")
    if new_ignore != ignore_text:
        only_work = new_ignore.splitlines() == ignore_text.splitlines() + ["work/"]
        step = ".gitignore: " + ("" if only_work else "ignore rules for the renamed paths, ") + "work/"
        locked.insert(0, (step, put(".gitignore", new_ignore)))   # first, so nothing turns visible on the way
    if new_exclude != exclude_text:
        def write_exclude():
            os.makedirs(os.path.dirname(os.path.join(root, exclude_rel)), exist_ok=True)
            _write_text(os.path.join(root, exclude_rel), new_exclude)
        locked.insert(0, ("local Git exclusions (.git/info/exclude): the same rules for the renamed paths", write_exclude))

    if had_old_work:
        after.append(("pracovni/ -> work/", move_folder("pracovni", "work")))
    project = _read_json(os.path.join(root, "project.json"), {}, "project.json")
    moved = _rewrite_paths(project, stories)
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
    if had_parishes:
        notes.append("Workspace scripts and tests that read data/fary.json or its Czech keys (fara, knihy, druhy, N/O/Z) "
                     "must move to data/parishes.json (parish, books, kinds, B/M/D).")
    for old in kept_aside:
        notes.append(f"{old} was not in Git, so the original stays as {old}.before-migrate.")
    for old, new in unstaged:
        notes.append(f"{old} was not in Git, so {new} is not staged and the original stays as {old}.before-migrate. "
                     f"To undo, delete {new} and rename the original back.")
    for new, old in put_back:
        notes.append(f"Git ignored {old}, so {new} is not staged and stays ignored.")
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
            res["mentions_left"][_new_path(rel) if rel.startswith("data/") else rel] = count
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
        undo = (UNDO if git else "This workspace is not in Git: restore it from the backup you made before migrate.") + "".join(f" If this run moved it, rename {new} back to {old}." for new, old in put_back) \
            + "".join(f" Delete {new} if this run wrote it." for _, new in unstaged)
        raise ValueError(f"migrate stopped at {failed}: {exc}. Steps that ran: {ran}.{created} {undo}") from None
    return res
