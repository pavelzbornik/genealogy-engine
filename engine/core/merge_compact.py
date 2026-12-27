"""Prove an old merge against its first Git commit before replacing the whole-file record."""
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from . import merge_records
from .merge import _write, merge_person, rename_person
from .place_merge import merge_address, merge_place
from .storage import read_json, workspace_lock, write_json_atomic


def _git(root, *args):
    try:
        return subprocess.run(["git", "-C", str(root), "--literal-pathspecs", *args],
                              capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("Git history unavailable") from exc


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _read(blob, name):
    text = blob.decode("utf-8-sig")
    if name.endswith(".jsonl"):
        return [json.loads(line, object_pairs_hook=_unique) for line in text.split("\n") if line.strip()]
    return json.loads(text, object_pairs_hook=_unique)


def _replay(temp, record, kind):
    """Run today's merger on the saved inputs in isolation. No workspace database or working files."""
    keep, drop = record["keep_id"], record["drop_id"]
    options = dict(reason=record.get("reason", ""), db_path=str(temp / "replay.sqlite"))
    if record.get("renamed"):
        if kind != "person":
            raise ValueError("Unknown rename")
        result = rename_person(str(temp), drop, keep, **options)
    else:
        merge = {"person": merge_person, "place": merge_place, "address": merge_address}[kind]
        result = merge(str(temp), keep, drop, **options)
    return read_json(temp / "data/merges" / (result["merge_id"] + ".json"))


def _prove(root, path, raw, record):
    name = path.relative_to(root).as_posix()
    if not re.fullmatch(r"[\w-]+", path.stem):
        raise ValueError("Unsafe record path")
    if _git(root, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Incomplete Git history")
    commits = _git(root, "log", "--diff-filter=A", "--format=%H", "--", name).decode().splitlines()
    if len(commits) != 1:
        raise ValueError("No unique adding commit")
    commit, = commits
    if _git(root, "show", f"{commit}:{name}").replace(b"\r\n", b"\n") != raw.replace(b"\r\n", b"\n"):
        raise ValueError("Record changed since its adding commit")
    before = record["before"]
    if not before or sorted(before) != sorted(record["files"]) or {"undone", "changes", "resolved"} & record.keys():
        raise ValueError("Incomplete or retired record")
    kind = record.get("kind", "person")
    with TemporaryDirectory(prefix="merge-replay-") as directory:
        temp = Path(directory)
        for rel, data in before.items():
            if rel != "project.json" and not re.fullmatch(r"data/(?!merges/)(?:[\w-]+/)*[\w.-]+\.jsonl?", rel):
                raise ValueError("Unsafe snapshot path")
            target = temp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            _write(str(target), data)
        if kind == "address" and "data/places.json" not in before:
            # Address validation needs the registry even though the merge left it alone.
            (temp / "data/places.json").write_bytes(_git(root, "show", f"{commit}:data/places.json"))
        replay = _replay(temp, record, kind)
        if set(replay["changes"]) != set(before):
            raise ValueError("Replay changed a different set of files")
        for rel, change in replay["changes"].items():
            written = _read((temp / rel).read_bytes(), rel)
            restored, conflicts = merge_records.revert_changes(written, change)
            if conflicts or merge_records._key(restored) != merge_records._key(before[rel]):
                raise ValueError("Undo did not reproduce the snapshot")
            # Check only the entries the merger wrote. The commit can also contain unrelated edits.
            committed = _read(_git(root, "show", f"{commit}:{rel}"), rel)
            _, conflicts = merge_records.revert_changes(committed, change)
            if conflicts or not change["entries"]:
                raise ValueError("Commit disagrees with replay")
            if change["type"] == "list":
                # Undo can reinsert a deleted row without an ID even if the commit still has it.
                actual = Counter(map(merge_records._key, committed))
                expected = Counter(map(merge_records._key, written))
                for entry in change["entries"]:
                    if "old" in entry:
                        key = merge_records._key(entry["old"])
                        if actual[key] != expected[key]:
                            raise ValueError("Commit disagrees with removed or replaced row")
    # Partial snapshots cannot prove which consistency findings the original merge resolved.
    # Give undo no exemptions. Preserve the original timestamp, actor and other audit fields.
    compact = {key: value for key, value in record.items() if key != "before"}
    compact.update(version=merge_records.VERSION, kind=kind, changes=replay["changes"],
                   resolved={"findings": [], "problems": []})
    return compact, commit


def compact_merges(root, apply=False):
    root = Path(root).resolve()
    records = []
    report = dict(dry_run=not apply, proven=0, converted=0, skipped=0, current=0, bytes_saved=0, records=records)
    for path in sorted((root / "data/merges").glob("*.json")):
        row = {"merge_id": path.stem}
        records.append(row)
        try:
            if path.resolve() != path:
                raise ValueError("Unsafe record path")
            raw = path.read_bytes()
            record = _read(raw, path.name)
            if "version" in record:
                if record["version"] != merge_records.VERSION:
                    raise ValueError("Unknown record version")
                report["current"] += 1
                row.update(state="current")
                continue
            compact, commit = _prove(root, path, raw, record)
            size = len((json.dumps(compact, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode())
            if apply:
                with workspace_lock(str(root)):
                    if path.resolve() != path or path.read_bytes() != raw:
                        raise ValueError("Record changed during conversion")
                    write_json_atomic(path, compact)
                report["converted"] += 1
            report["proven"] += 1
            report["bytes_saved"] += len(raw) - size
            row.update(state="converted" if apply else "proven", commit=commit, old_bytes=len(raw), new_bytes=size)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, sqlite3.Error) as exc:
            report["skipped"] += 1
            row.update(state="skipped", reason=str(exc))
    return report
