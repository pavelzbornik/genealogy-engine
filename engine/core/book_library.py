"""Publish an immutable set of downloads for the SSR site from a synced workspace."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid

from .db import connect_db
from .export_book import export_book

REGISTER_VERSION = 7


def revision(db):
    # Same ordered projection as web/src/lib/bookLibrary.ts.
    row = db.execute("""
        SELECT (SELECT value FROM _meta WHERE key='project_json'),
               coalesce(group_concat(path || ':' || sha1, char(10)), '')
        FROM (SELECT path,sha1 FROM _file_manifest ORDER BY path)
    """).fetchone()
    return sha256((row[0] + "\n" + row[1]).encode()).hexdigest()


def _render(job):
    root, snapshot, dest, target, edition = job
    with closing(connect_db(str(snapshot), read_only=True)) as db:
        result = export_book(db, root, str(dest), scope="family" if target is None else "lineage",
                             target=target, edition=edition, basemap=True,
                             thumb_dir=str(dest.parent / ".book_thumbs" / dest.stem))
    dest.with_suffix(".html").unlink()
    images = []
    import pymupdf
    with pymupdf.open(dest) as doc:
        count = len(doc)
        for page in (1, 2, 4, 7):
            if page <= count:
                image = dest.with_name(f"{dest.stem}-{page}.jpg")
                doc[page - 1].get_pixmap().save(image, jpg_quality=85)
                images.append(image.name)
    return dict(slug=target, edition=edition, file=dest.name, images=images,
                pages=count, size=dest.stat().st_size, years=result["years"], direct=result["direct"],
                proof_checks=result.get("proof_checks"))


def publish(root, db_path, jobs=2, force=False):
    """Switch the catalog only after all volumes succeed against one database snapshot."""
    output = db_path.parent / "books"
    output.mkdir(mode=0o700, exist_ok=True)
    manifest = output / "catalog.json"
    old = json.loads(manifest.read_text()) if manifest.exists() else {}
    with tempfile.TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        snapshot = stage / "snapshot.sqlite"
        with closing(connect_db(str(db_path), read_only=True)) as db:
            if not force and old.get("register_version") == REGISTER_VERSION and revision(db) == old.get("revision"):
                return False
            with closing(sqlite3.connect(snapshot)) as copy:
                db.backup(copy)
                version = revision(copy)
                cfg = json.loads(copy.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
        editions = ["general"]
        if (cfg.get("living_policy") or {}).get("show_on_web") is True:
            editions.append("personal")
        targets = [None] + [line["slug"] for line in cfg.get("lineages") or [] if line.get("slug")]
        generation = uuid.uuid4().hex
        files = stage / generation
        files.mkdir()
        tasks = [(root, snapshot, files / f"{i}.pdf", slug, edition)
                 for i, (slug, edition) in enumerate((s, e) for s in targets for e in editions)]
        if jobs == 1:
            volumes = list(map(_render, tasks))
        else:
            with ProcessPoolExecutor(max_workers=jobs) as pool:
                volumes = list(pool.map(_render, tasks))
        shutil.rmtree(files / ".book_thumbs", ignore_errors=True)
        with closing(connect_db(str(db_path), read_only=True)) as db:
            if revision(db) != version:
                raise RuntimeError("Workspace changed during rendering. Run publication again.")
        data = {"id": generation, "revision": version, "register_version": REGISTER_VERSION, "volumes": volumes}
        pending = stage / manifest.name
        pending.write_text(json.dumps(data), encoding="utf-8")
        files.rename(output / generation)
        pending.replace(manifest)
        previous = old.get("id", "")
        if len(previous) == 32 and all(c in "0123456789abcdef" for c in previous):
            shutil.rmtree(output / previous, ignore_errors=True)
        return True
