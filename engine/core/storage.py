"""Sharded, Git-friendly canonical JSON/JSONL storage with cross-process locking."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import tempfile
import time
from typing import Any, Dict, Iterator, List, Optional

SAFE_FILE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def bucket_for_id(entity_id: str) -> str:
    """Deterministic 16-way shard bucket ('0'..'f') based on SHA-1 of entity_id."""
    return hashlib.sha1(entity_id.encode("utf-8")).hexdigest()[0]


def safe_filename(token: str) -> str:
    """Convert volume_id or key into a portable filename stem."""
    cleaned = SAFE_FILE_RE.sub("_", (token or "unknown").strip()).strip("._")
    return cleaned or "unknown"


@contextlib.contextmanager
def workspace_lock(root: str, timeout_s: float = 30.0) -> Iterator[None]:
    """Cross-platform exclusive lockfile inside work/ (or pracovni/ in an unmigrated workspace) for atomic multi-file writes."""
    from .layout import folder
    lock_dir = folder(root, "work")
    os.makedirs(lock_dir, exist_ok=True)
    lock_path = os.path.join(lock_dir, "engine.lock")
    deadline = time.time() + timeout_s
    fd = None
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - os.path.getmtime(lock_path) > 300:
                    os.unlink(lock_path)
                    continue
            except OSError:
                pass
            if time.time() >= deadline:
                raise TimeoutError(f"Could not acquire lock {lock_path} within {timeout_s}s")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(lock_path)
        except OSError:
            pass


def read_json(path: str, default: Any = None) -> Any:
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def write_json_atomic(path: str, payload: Any) -> None:
    """Write deterministic sorted UTF-8 LF JSON via temp file + atomic replace."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    fd, tmp_path = tempfile.mkstemp(dir=parent, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def append_jsonl(path: str, row: Dict[str, Any]) -> None:
    """Append one deterministic JSON line to an append-only .jsonl file."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
    with open(path, "a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write(line.encode("utf-8"))


def read_jsonl(path: str) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    out: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


class CanonicalStore:
    """Accessor over a genealogy-engine project workspace (project.json + data/)."""

    def __init__(self, root: str) -> None:
        self.root = os.path.abspath(root)
        self.data_dir = os.path.join(self.root, "data")
        from .layout import folder
        self.work_dir = folder(self.root, "work")

    @property
    def project_path(self) -> str:
        return os.path.join(self.root, "project.json")

    def load_project(self) -> Dict[str, Any]:
        return read_json(self.project_path, {})

    def save_project(self, cfg: Dict[str, Any]) -> None:
        write_json_atomic(self.project_path, cfg)

    # ---- Sharded paths ----

    def person_shard_path(self, person_id: str) -> str:
        return os.path.join(self.data_dir, "persons", f"{bucket_for_id(person_id)}.json")

    def relationship_shard_path(self, rel_id: str) -> str:
        return os.path.join(self.data_dir, "relationships", f"{bucket_for_id(rel_id)}.json")

    def record_shard_path(self, volume_id: str) -> str:
        return os.path.join(self.data_dir, "records", f"{safe_filename(volume_id)}.json")

    def event_shard_path(self, event: Dict[str, Any], record_to_volume: Optional[Dict[str, str]] = None) -> str:
        ev_list = event.get("evidence") or []
        for ev in ev_list:
            rec_id = ev.get("record_id")
            if rec_id and record_to_volume and rec_id in record_to_volume:
                return os.path.join(
                    self.data_dir, "events", "by-volume", f"{safe_filename(record_to_volume[rec_id])}.json"
                )
        vol = event.get("volume_id")
        if vol:
            return os.path.join(self.data_dir, "events", "by-volume", f"{safe_filename(vol)}.json")
        return os.path.join(self.data_dir, "events", "unlinked", f"{bucket_for_id(event['id'])}.json")

    def log_month_path(self, year_month: str) -> str:
        return os.path.join(self.data_dir, "log", f"{safe_filename(year_month)}.jsonl")

    # ---- Single-file registries ----

    def volumes_path(self) -> str:
        return os.path.join(self.data_dir, "volumes.json")

    def places_path(self) -> str:
        return os.path.join(self.data_dir, "places.json")

    def addresses_path(self) -> str:
        return os.path.join(self.data_dir, "addresses.json")

    def organizations_path(self) -> str:
        return os.path.join(self.data_dir, "organizations.json")

    def branches_path(self) -> str:
        return os.path.join(self.data_dir, "branches.json")

    def exceptions_path(self) -> str:
        return os.path.join(self.data_dir, "exceptions.json")

    def documents_path(self) -> str:
        return os.path.join(self.data_dir, "documents.json")

    def surnames_path(self) -> str:
        return os.path.join(self.data_dir, "surnames.json")

    def legacy_record_links_path(self) -> str:
        return os.path.join(self.data_dir, "legacy_record_links.json")

    def research_dir(self) -> str:
        return os.path.join(self.data_dir, "research")

    # ---- Bulk upsert helpers (used by writer & migration) ----

    def upsert_sharded_dict(self, path: str, items: Dict[str, Dict[str, Any]]) -> None:
        current = read_json(path, {})
        current.update(items)
        write_json_atomic(path, current)

    def delete_from_sharded_dict(self, path: str, keys: List[str]) -> bool:
        if not os.path.isfile(path):
            return False
        current = read_json(path, {})
        changed = False
        for k in keys:
            if k in current:
                del current[k]
                changed = True
        if changed:
            write_json_atomic(path, current)
        return changed

    def iter_canonical_files(self) -> List[tuple]:
        """Return [(rel_path, abs_path, kind)] for all canonical data files indexed into SQLite."""
        found: List[tuple] = []
        if os.path.isfile(self.project_path):
            found.append(("project.json", self.project_path, "project"))

        single_files = (
            ("data/volumes.json", self.volumes_path(), "volumes"),
            ("data/places.json", self.places_path(), "places"),
            ("data/addresses.json", self.addresses_path(), "addresses"),
            ("data/organizations.json", self.organizations_path(), "organizations"),
            ("data/branches.json", self.branches_path(), "branches"),
            ("data/exceptions.json", self.exceptions_path(), "exceptions"),
            ("data/documents.json", self.documents_path(), "documents"),
            ("data/surnames.json", self.surnames_path(), "surnames"),
            ("data/legacy_record_links.json", self.legacy_record_links_path(), "record_links"),
        )
        for rel, abs_p, kind in single_files:
            if os.path.isfile(abs_p):
                found.append((rel, abs_p, kind))

        shard_dirs = (
            ("data/persons", "persons", ".json"),
            ("data/relationships", "relationships", ".json"),
            ("data/records", "records", ".json"),
            ("data/events/by-volume", "events", ".json"),
            ("data/events/unlinked", "events", ".json"),
            ("data/log", "log", ".jsonl"),
        )
        for rel_dir, kind, ext in shard_dirs:
            abs_dir = os.path.join(self.root, *rel_dir.split("/"))
            if not os.path.isdir(abs_dir):
                continue
            for name in sorted(os.listdir(abs_dir)):
                if name.endswith(ext) and not name.startswith(".tmp_"):
                    found.append((f"{rel_dir}/{name}", os.path.join(abs_dir, name), kind))

        res_dir = self.research_dir()
        if os.path.isdir(res_dir):
            for name in sorted(os.listdir(res_dir)):
                if name.endswith((".json", ".jsonl")) and not name.startswith(".tmp_"):
                    found.append((f"data/research/{name}", os.path.join(res_dir, name), "research"))

        # Stories & news for FTS5
        for md_rel in ("data/news.md", "data/story.md", "data/pribeh.md", "data/novinky.md", "data/curiosities.md", "data/zajimavosti.md"):
            abs_md = os.path.join(self.root, *md_rel.split("/"))
            if os.path.isfile(abs_md):
                found.append((md_rel, abs_md, "story"))
        for stories_rel in ("data/stories", "data/pribehy"):
            abs_s = os.path.join(self.root, *stories_rel.split("/"))
            if os.path.isdir(abs_s):
                for dirpath, _, fnames in os.walk(abs_s):
                    for fn in sorted(fnames):
                        if fn.endswith(".md"):
                            full = os.path.join(dirpath, fn)
                            rel = os.path.relpath(full, self.root).replace("\\", "/")
                            found.append((rel, full, "story"))

        found.sort(key=lambda x: x[0])
        return found
