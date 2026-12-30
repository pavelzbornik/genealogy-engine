"""Offline scratch backup timings on a disposable projection. See docs/snapshot-performance.md."""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import os
import platform
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import sync_db
from engine.core.scaffold import init_workspace
from engine.core.scratch_snapshot import snapshot_db
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.write_checks import check_changes

TABLES = ("persons", "relationships", "events", "event_participants", "event_evidence",
          "records", "person_computed", "search_fts", "visitor_fts")


def _build(root, source, people):
    init_workspace(str(root), project_id="sample", name="Sample", root_name="Robin Vale1",
                   root_sex="M", build_db=False)
    store = CanonicalStore(str(root))
    shards = defaultdict(dict)
    volumes = {}
    for first in range(1, people + 1, 1000):
        volume = f"vol_{first}"
        volumes[volume] = {"id": volume, "title": f"Birth register {first}"}
        records, events = {}, {}
        for n in range(first, min(first + 1000, people + 1)):
            pid, eid, rid = f"I{n}", f"ev_{n}", f"rec_{n}"
            child = n % 2 == 0
            family = (n + 1) // 2
            year = 1750 + family % 100 + (27 if child else 0)
            date = {"iso": str(year), "year": year, "precision": "year"}
            given = "Anne" if child else "Robin"
            surname = f"Vale{family}"
            if n > 1:
                shards[store.person_shard_path(pid)][pid] = {
                    "id": pid, "given_name": given, "surname": surname, "sex": "F" if child else "M",
                }
            if child:
                rel = f"rel_{n}"
                shards[store.relationship_shard_path(rel)][rel] = {
                    "id": rel, "kind": "parent_child", "role": "father",
                    "from_person_id": f"I{n - 1}", "to_person_id": pid,
                }
            text = f"Birth of {given} {surname} at Brookford in {year}. Entry {n}."
            records[rid] = {"id": rid, "volume_id": volume, "kind": "birth", "date": date,
                            "title": f"Birth {n}", "summary": text, "transcription": {"orig": text}}
            events[eid] = {"id": eid, "kind": "birth", "date": date,
                           "participants": [{"person_id": pid, "role": "principal"}],
                           "evidence": [{"record_id": rid, "confidence": "high"}]}
        write_json_atomic(store.record_shard_path(volume), records)
        write_json_atomic(store.event_shard_path({"volume_id": volume}), events)
    write_json_atomic(store.volumes_path(), volumes)
    for path, rows in shards.items():
        store.upsert_sharded_dict(path, rows)
    shards.clear()
    sync_db(str(root), db_path=str(source))


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def _state(db):
    generation = db.execute("PRAGMA user_version").fetchone()[0]
    note = db.execute("SELECT notes FROM persons WHERE id='I1'").fetchone()[0]
    rows = {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in TABLES}
    return generation, note, rows


def _verify(db, expected):
    if _state(db) != expected:
        raise RuntimeError("Generation, marker or row counts changed")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite integrity check failed")


def _summary(samples):
    return {"samples": samples, "median": statistics.median(samples), "min": min(samples), "max": max(samples)}


def measure(people, pairs):
    with tempfile.TemporaryDirectory(prefix="snapshots-") as folder:
        root = Path(folder)
        # Allow for JSON, indexes, a WAL during sync, scratch and temporary files.
        budget = 128 * 1024**2 + people * 32768
        if shutil.disk_usage(root).free < budget:
            raise RuntimeError(f"Need {budget} free bytes on the temporary filesystem")
        source = root / "work" / "engine.sqlite"
        wal = Path(str(source) + "-wal")
        _build(root, source, people)
        with closing(sqlite3.connect(source)) as db:
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() != (0, 0, 0):
                raise RuntimeError("Could not checkpoint source")
            generation, note, rows = _state(db)
            if (generation <= 0 or rows["relationships"] != people // 2
                    or any(rows[t] != people for t in TABLES if t != "relationships" and not t.endswith("_fts"))
                    or min(rows["search_fts"], rows["visitor_fts"]) < people):
                raise RuntimeError(f"Incomplete projection: {rows}")
        original = _digest(source)
        size = source.stat().st_size
        samples = defaultdict(list)

        def trial(name, expected):
            if name == "copy" and wal.exists() and wal.stat().st_size:
                raise RuntimeError("Refusing file copy with a nonempty WAL")
            operation = shutil.copy2 if name == "copy" else snapshot_db
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                target = Path(scratch) / "scratch.sqlite"
                start = time.perf_counter_ns()
                operation(str(source), str(target))
                samples[name].append((time.perf_counter_ns() - start) / 1e6)
                scratch_size = target.stat().st_size
                if scratch_size != size:
                    raise RuntimeError("Unexpected scratch size")
                with closing(sqlite3.connect(target)) as copy:
                    _verify(copy, expected)
                return scratch_size

        for i in range(pairs):
            order = ("copy", "backup") if i % 2 == 0 else ("backup", "copy")
            for name in order:
                trial(name, (generation, note, rows))
        if _digest(source) != original:
            raise RuntimeError("Closed source changed")
        samples["paired_delta"] = [b - c for b, c in zip(samples["backup"], samples["copy"])]

        with closing(sqlite3.connect(source)) as writer, closing(sqlite3.connect(source)) as reader:
            writer.execute("PRAGMA wal_autocheckpoint=0")
            reader.execute("BEGIN")
            _verify(reader, (generation, note, rows))
            with writer:
                writer.execute("UPDATE persons SET notes='committed' WHERE id='I1'")
                writer.execute(f"PRAGMA user_version={generation + 1}")
            wal_bytes = wal.stat().st_size
            expected = (generation + 1, "committed", rows)
            writer.execute("UPDATE persons SET notes='pending' WHERE id='I1'")
            for _ in range(pairs):
                scratch_size = trial("wal", expected)
                start = time.perf_counter_ns()
                resolved = check_changes(str(root), {}, db_path=str(source))
                samples["validation"].append((time.perf_counter_ns() - start) / 1e6)
                if resolved:
                    raise RuntimeError("Unexpected findings change")
            if not writer.in_transaction or not wal_bytes or wal.stat().st_size != wal_bytes:
                raise RuntimeError("Writer or WAL changed")
            _verify(reader, (generation, note, rows))
            writer.rollback()
            reader.rollback()
            _verify(reader, expected)
            shm_bytes = Path(str(source) + "-shm").stat().st_size

        return {"rows": rows, "database_bytes": size, "wal_bytes": wal_bytes, "shm_bytes": shm_bytes,
                "scratch_bytes": scratch_size, "closed_generation": generation, "wal_generation": generation + 1,
                "workspace_bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file()),
                "ms": {name: _summary(values) for name, values in samples.items()}}


def _run(folder, people, pairs):
    tempfile.tempdir = folder
    os.environ.pop("GENEALOGY_ENGINE_DB", None)
    os.environ["SQLITE_TMPDIR"] = folder
    report = measure(people, pairs)
    if os.listdir(folder):
        raise RuntimeError("Scratch files left behind")
    report.update(python=platform.python_version(), sqlite=sqlite3.sqlite_version, platform=platform.system())
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--people", type=int, required=True)
    parser.add_argument("--pairs", type=int, default=6)
    args = parser.parse_args()
    if not 2 <= args.people <= 100000 or not 1 <= args.pairs <= 10:
        parser.error("Use 2 to 100000 people and 1 to 10 pairs")
    # Keep cleanup in the parent even if a SQLite call hangs in the worker.
    with tempfile.TemporaryDirectory(prefix="snapshot-benchmark-") as folder:
        worker = multiprocessing.get_context("spawn").Process(target=_run, args=(folder, args.people, args.pairs))
        worker.start()
        try:
            worker.join(300)
            if worker.is_alive():
                raise SystemExit("Benchmark exceeded 300 seconds")
            if worker.exitcode:
                raise SystemExit("Benchmark failed")
        finally:
            if worker.is_alive():
                worker.kill()
                worker.join()


if __name__ == "__main__":
    main()
