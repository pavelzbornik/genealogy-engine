"""Publish an immutable set of downloads for the SSR site from a synced workspace.

A set stays online after the workspace changes, until the next one is ready. Its catalog therefore carries a guard:
what the set may show. The site hides the set as soon as the current database no longer allows something in it.

A build prints only the books that changed. Every book is worked out again from the current data, up to its finished
HTML. When the set online has a book with the same HTML and pictures, printed by the same engine and renderer, its PDF
is taken over. No book is taken over when anything about what may be shown has changed since: see `_same_permissions`.
Each lineage also gets posters of its tree. They are taken over by the same rules, but as a whole: any change to the
people and links that the trees are drawn from draws all of them again.
"""
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict
from functools import cached_property, lru_cache
import gc
from hashlib import sha256
import html
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import unquote
import uuid

from .book_model import public_questions
from .branch_chart import render_branch_tree
from .branches import load_inputs
from .db import connect_db
from .export_book import export_book
from .organizations import SENSITIVE_ORG_CATEGORIES, sensitive_organization_policy
from .publication_privacy import SharedEditionBlocked, is_restricted, is_withheld, restricted_events
from .restricted import restricted_evidence
from .scratch_snapshot import snapshot_db
from .year_text import RoughYear

REGISTER_VERSION = 9
GUARD_VERSION = 2
PICTURES = ".book_thumbs"  # the scaled pictures of one build
KEEP_LINKS = 20  # earlier sets whose links still lead to the same volume of the current one
POSTER_SIZES = ("a3", "a2", "a1", "a0")
POSTER_FILES = {"file": ".pdf", "image": ".jpg", "list": "-list.pdf"}


def revision(db):
    row = db.execute("""
        SELECT (SELECT value FROM _meta WHERE key='project_json'),
               coalesce(group_concat(path || ':' || sha1, char(10)), '')
        FROM (SELECT path,sha1 FROM _file_manifest ORDER BY path)
    """).fetchone()
    return sha256((row[0] + "\n" + row[1]).encode()).hexdigest()


def _living_policy(db):
    row = db.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    return json.loads(row[0]).get("living_policy")


def _people(db):
    """{id: (withheld, restricted, restricted kinds)}. A person without computed facts counts as living."""
    result = {}
    for pid, privacy, extra, living in db.execute(
            "SELECT p.id, p.privacy, p.extra_json, coalesce(c.is_living, 1) FROM persons p "
            "LEFT JOIN person_computed c ON c.person_id = p.id"):
        person = {"privacy": privacy, "extra_json": extra, "is_living": living}
        result[pid] = (is_withheld(person), is_restricted(person), sorted(restricted_events(person)))
    return result


def _withheld_on(db, record, people):
    return sorted({pid for (pid,) in db.execute("SELECT person_id FROM person_records WHERE record_id=?", (record,))
                   if pid not in people or people[pid][0]})


def _research(db, people, *, include_closed=False):
    """Check the exact public wording without copying it into the catalog. See bookLibrary.ts."""
    visible = {pid for pid, (withheld, _, _) in people.items() if not withheld}
    return {qid: sha256(json.dumps([title, detail], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            for qid, title, detail in public_questions(db, visible, include_closed=include_closed)}


def _facts(db):
    return {eid for (eid,) in db.execute(
        "SELECT id FROM events WHERE status='accepted' AND (occupation <> '' OR address_id <> '')")}


def _printed_pages(markup):
    """Stories can link to an archive page before any record cites it, even in a reused volume."""
    return {sha256(html.unescape(url).strip().encode()).hexdigest()
            for url in re.findall(r'href="([^"#][^"]*)"', markup)}


def _old_ids(db):
    """{old id: the people it leads to}. A merge or a rename leaves the old id with the person who is kept."""
    result = {}
    for old, pid in db.execute("SELECT legacy_id, person_id FROM person_legacy_ids"):
        result.setdefault(old, set()).add(pid)
    return result


def _current_id(pid, people, old_ids, unclear=()):
    """The id that `pid` has today, or None when that is not certain: the person was removed, the way there is broken
    or circular, or the id means more than one person. An id in `unclear` was a person and an old id at once when the
    set was made, so its old-id entry says nothing about a merge."""
    if pid in unclear:
        return pid if pid in people else None
    seen = set()
    while pid not in seen:
        seen.add(pid)
        targets = old_ids.get(pid, set()) | ({pid} if pid in people else set())
        if len(targets) != 1:
            return None
        if pid in people:
            return pid
        pid, = targets
    return None


def _restored(old, owners, people, old_ids, slugs):
    """Whom to judge for an old id that a set stored for `owners`: nobody while it still belongs to them, otherwise the
    one person who has it now, as id, old id or page name (a merge keeps that too). [None] when that is unclear."""
    targets = old_ids.get(old, set())
    if old not in people and targets and targets <= owners:
        return []
    if old in people or targets:
        return [_current_id(old, people, old_ids)]
    named = slugs.get(old, [])
    return named if len(named) == 1 else [None]


def _slugs(db):
    result = {}
    for pid, slug in db.execute("SELECT id, slug FROM persons WHERE slug IS NOT NULL"):
        result.setdefault(slug, []).append(pid)
    return result


def _place_images(db):
    return {item.get("img") for (raw,) in db.execute("SELECT maps_json FROM places")
            for item in json.loads(raw or "[]") or []}


def build_guard(db, root, images, links=()):
    """What a set made from this database may show. `bookLibrary.ts` checks the same fields on each request."""
    people = _people(db)
    old_ids = _old_ids(db)
    known_as = {}
    for old, targets in sorted(old_ids.items()):
        for pid in targets if old not in people else ():
            known_as.setdefault(pid, []).append(old)
    records = {rid for (rid,) in db.execute("SELECT id FROM records WHERE private=0")}
    hidden_records, hidden_events = restricted_evidence(db)
    listed = []
    for path in sorted(images):
        stem = Path(path).stem
        record = stem if stem in records else None
        listed.append({"path": Path(os.path.relpath(path, root)).as_posix(), "record": record,
                       "withheld": _withheld_on(db, record, people) if record else []})
    return {"version": GUARD_VERSION, "living_policy": _living_policy(db),
            "old_ids": known_as, "unclear_ids": sorted(old for old in old_ids if old in people),
            "people": sorted(pid for pid, (withheld, _, _) in people.items() if not withheld),
            "living": sorted(pid for pid, (withheld, restricted, _) in people.items() if withheld and not restricted),
            "restricted_events": {pid: kinds for pid, (withheld, _, kinds) in people.items() if kinds and not withheld},
            "living_events": {pid: kinds for pid, (withheld, restricted, kinds) in people.items()
                              if kinds and withheld and not restricted},
            "research": _research(db, people), "facts": sorted(_facts(db) - hidden_events),
            "pages": sorted(links),
            "records": sorted(records - hidden_records), "images": listed}


def _strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _lists(value):
    return isinstance(value, dict) and all(_strings(items) for items in value.values())


def _well_formed(guard):
    return (all(_strings(guard.get(key)) for key in ("people", "living", "records", "facts", "unclear_ids"))
            and all(_lists(guard.get(key)) for key in ("restricted_events", "living_events", "old_ids"))
            and isinstance(guard.get("research"), dict)
            and _strings(guard.get("pages"))
            and all(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
                    for value in (*guard["research"].values(), *guard["pages"]))
            and isinstance(guard.get("images"), list)
            and all(isinstance(image, dict) and isinstance(image.get("path"), str) and _strings(image.get("withheld"))
                    and "record" in image and isinstance(image["record"], (str, type(None)))
                    for image in guard["images"]))


def guard_problem(db, root, guard):
    """Why a set must not be shown with the current database, or None. Names rules, never people."""
    if not isinstance(guard, dict) or type(guard.get("version")) is not int or guard["version"] != GUARD_VERSION:
        return "it has no privacy guard"
    if not _well_formed(guard) or "living_policy" not in guard:
        return "its privacy guard is damaged"
    with _one_state(db):
        return _broken_rule(db, root, guard)


@contextmanager
def _one_state(db):
    """All queries see the same state of the database, even when a sync commits meanwhile."""
    if db.in_transaction:
        yield
        return
    db.execute("BEGIN")
    try:
        yield
    finally:
        db.rollback()


def _living_policy_allows_guard(current, guard_policy):
    """Allow an existing book set when non-sensitive policy keys match and no sensitive org category was tightened from show -> hide."""
    if current == guard_policy:
        return True
    if not isinstance(current, dict) or not isinstance(guard_policy, dict):
        return False
    cur_rest = {k: v for k, v in current.items() if k != "sensitive_organizations"}
    grd_rest = {k: v for k, v in guard_policy.items() if k != "sensitive_organizations"}
    if cur_rest != grd_rest:
        return False
    cur_sens = sensitive_organization_policy(current)
    grd_sens = sensitive_organization_policy(guard_policy)
    return all(cur_sens[cat] == "show" for cat in SENSITIVE_ORG_CATEGORIES if grd_sens[cat] == "show")


def _broken_rule(db, root, guard):
    if not _living_policy_allows_guard(_living_policy(db), guard["living_policy"]):
        return "the living policy changed"
    people = _people(db)
    known_as = guard["old_ids"]
    old_ids = _old_ids(db)
    slugs = _slugs(db) if known_as else {}
    unclear = set(guard["unclear_ids"])
    owners = {}
    for pid, names in known_as.items():
        for old in names:
            owners.setdefault(old, set()).add(pid)

    def restored(pid):
        """Undoing a merge gives an old id back to someone the set shows only as `pid`."""
        return [now for old in known_as.get(pid, []) for now in _restored(old, owners[old], people, old_ids, slugs)]

    for pid in guard["people"]:
        for now in (_current_id(pid, people, old_ids, unclear), *restored(pid)):
            withheld, _, kinds = people.get(now, (True, True, []))
            if withheld:
                return "a person in it became living or private, or was removed"
            if set(kinds) - set(guard["restricted_events"].get(pid, [])):
                return "an event in it became private"
    # A restricted person's records and lineage are left out, a living person's are not.
    for pid in guard["living"]:
        for now in (_current_id(pid, people, old_ids, unclear), *restored(pid)):
            if now is None or people[now][1]:
                return "a living person became private, or was removed"
            if set(people[now][2]) - set(guard["living_events"].get(pid, [])):
                return "an event in it became private"
    current = _research(db, people, include_closed=True)
    if any(current.get(qid) != wording for qid, wording in guard["research"].items()):
        return "a public question changed or became private"
    known = {rid: private for rid, private in db.execute("SELECT id, private FROM records")}
    restricted, hidden_events = restricted_evidence(db)
    if any(known.get(rid, True) or rid in restricted for rid in guard["records"]):
        return "a record in it became private or was removed"
    if restricted and guard["pages"]:
        pages = set(guard["pages"])
        for rid, url in db.execute("SELECT id, url FROM records WHERE url <> ''"):
            if rid in restricted and sha256(url.strip().encode()).hexdigest() in pages:
                return "an archive page in it now includes a restricted entry"
    if set(guard["facts"]) - (_facts(db) - hidden_events):
        return "an address or occupation in it became private or was removed"
    places = _place_images(db)
    for image in guard["images"]:
        record = image["record"]
        if not os.path.isfile(os.path.join(root, image["path"])):
            return "a scan in it was removed"
        if record is None:
            stem = Path(image["path"]).stem
            if stem not in places or stem in restricted:
                return "a map in it was removed or became restricted"
        elif record not in known or (set(_withheld_on(db, record, people)) - set(image["withheld"])
                                     - {_current_id(pid, people, old_ids, unclear) for pid in image["withheld"]}):
            return "a scan in it was removed or shows someone living or private"
    return None


# --- taking over printed books -------------------------------------------------------------------

def _permissions(db, salt):
    """Everything that decides what a book may show, for each person and record. The guard leaves restricted people
    out on purpose, so this names nobody: each entry is a salted checksum of an ID with its marks."""
    def mark(*entry):
        return sha256(json.dumps([salt, *entry], sort_keys=True).encode()).hexdigest()

    def state(privacy, extra, living):
        person = {"privacy": privacy, "extra_json": extra, "is_living": 1 if living is None else living}
        return [privacy, living, is_withheld(person), is_restricted(person), sorted(restricted_events(person))]

    restricted, _ = restricted_evidence(db)
    people = db.execute("SELECT p.id, p.privacy, p.extra_json, c.is_living FROM persons p "
                        "LEFT JOIN person_computed c ON c.person_id = p.id")
    return {"salt": salt, "living_policy": mark(_living_policy(db)),
            "people": sorted(mark(pid, state(*marks)) for pid, *marks in people),
            "old_ids": sorted(mark(*row) for row in db.execute("SELECT legacy_id, person_id FROM person_legacy_ids")),
            "records": sorted(mark(rid, private, rid in restricted)
                              for rid, private in db.execute("SELECT id, private FROM records"))}


def _same_permissions(old, db):
    """Whether every person, merged ID and record that the set online knew is still there with the same marks, and the
    living policy is the same. New people and records don't matter: they can only change a book through its HTML."""
    if not isinstance(old, dict) or not isinstance(old.get("salt"), str) or not old.get("people"):
        return False
    new = _permissions(db, old["salt"])
    return (old.get("living_policy") == new["living_policy"]
            and all(_strings(old.get(key)) and set(old[key]) <= set(new[key])
                    for key in ("people", "old_ids", "records")))


def _engine_code():
    """The engine's own files: any other version of the engine prints every book again."""
    engine, digest = Path(__file__).resolve().parent.parent, sha256()
    for folder in (engine / "core", engine / "database"):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(repr((path.relative_to(engine).as_posix(), sha256(path.read_bytes()).hexdigest())).encode())
    return digest.hexdigest()


def _renderer():
    """The Python packages, text libraries and fonts that make a PDF. None when they can't be told."""
    if not sys.platform.startswith("linux") or not shutil.which("fc-list"):
        return None
    try:
        import weasyprint  # noqa: F401  # loads the text libraries that are listed below
    except ImportError:
        return None
    digest = sha256(sys.version.encode())
    digest.update(repr(sorted((d.metadata["Name"] or "", d.version) for d in metadata.distributions())).encode())
    libraries = {line.split(maxsplit=5)[5].strip() for line in Path("/proc/self/maps").read_text().splitlines()
                 if re.search(r"/lib(pango|harfbuzz|fontconfig|freetype|fribidi|glib|gobject)[^/]*$", line)}
    fonts = subprocess.run(["fc-list", "--format", "%{file}\\n"], capture_output=True, text=True, check=True).stdout
    if not libraries or not fonts.strip():
        return None
    settings = [str(path) for folder in ("/etc/fonts", Path.home() / ".config/fontconfig")
                for path in Path(folder).rglob("*") if path.is_file()]
    for name in sorted({*libraries, *fonts.splitlines(), *settings} - {""}):
        state = os.stat(name)
        digest.update(repr((name, state.st_size, state.st_mtime_ns, state.st_ino)).encode())
    return digest.hexdigest()


def _maker():
    try:
        renderer = _renderer()
    except (OSError, subprocess.CalledProcessError):  # a font or library that is just being replaced, for example
        return None
    return renderer and sha256(f"{_engine_code()}{renderer}{REGISTER_VERSION}".encode()).hexdigest()


@lru_cache(maxsize=4096)
def _content(path, *_state):
    return sha256(Path(path).read_bytes()).hexdigest()


def _book_key(markup, maker):
    """Identifies a printed book, or None. The paths of its pictures give way to what is in them."""
    def picture(match):
        path = html.unescape(match[1])
        path = path if os.path.isfile(path) else unquote(path)
        state = os.stat(path)
        return "sha256:" + _content(path, state.st_mtime_ns, state.st_size, state.st_ino)
    try:
        content = re.sub(r'(?<=")file://([^"]+)', picture, markup)
    except OSError:
        return None
    # A picture that is named in another way would go unnoticed when it changes.
    return None if "file://" in content else sha256((maker + content).encode()).hexdigest()


def _reusable(output, old, maker, db, root):
    """What may be taken over from the set online, two empty dicts when nothing may:
    books {key: (PDF, its volume, its checksum)} and posters {key: (folder, poster, {its file: checksum})}."""
    if not _generation(old.get("id")) or not maker or guard_problem(db, root, old.get("guard")):
        return {}, {}
    folder = output / old["id"]
    try:
        kept = json.loads((folder / "reuse.json").read_text(encoding="utf-8"))
        if kept["maker"] != maker or not _same_permissions(kept["permissions"], db):
            return {}, {}
        kept_books, old_volumes = kept["books"], old["volumes"]
        kept_posters, old_posters = kept["posters"], old["posters"]
        if (not isinstance(kept_books, list) or not isinstance(old_volumes, list)
                or not isinstance(kept_posters, list) or not isinstance(old_posters, list)
                or len(kept_books) != len(old_volumes) or len(kept_posters) != len(old_posters)):
            return {}, {}
        books = {book["key"]: (str(folder / volume["file"]), volume, book["sha256"])
                 for book, volume in zip(kept_books, old_volumes)
                 if book["key"] and _strings(volume["images"]) and all("-" in name for name in volume["images"])}
        posters = {made["key"]: (str(folder), poster, made["sha256"])
                   for made, poster in zip(kept_posters, old_posters)
                   if made["key"] and all(re.fullmatch(r"p\d+(-list)?\.(pdf|jpg)", poster[name]) for name in POSTER_FILES)}
        return books, posters
    except (OSError, ValueError, KeyError, TypeError):
        return {}, {}


def _link(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


class _Press:
    """Stands in for the `BookLayout` of an export: it prints a book, or takes it over from the set online."""

    def __init__(self, reusable, maker):
        self.reusable, self.maker = reusable, maker
        self.key = self.taken = None

    @cached_property
    def layout(self):
        return _layout()

    def measure(self, markup):
        return self.layout.measure(markup)

    def write(self, html_path, pdf_path):
        self.taken = None
        self.key = self.maker and _book_key(Path(html_path).read_text(encoding="utf-8"), self.maker)
        pdf, volume, checksum = self.reusable.get(self.key) or (None, None, None)
        if pdf:
            try:
                if sha256(Path(pdf).read_bytes()).hexdigest() == checksum:
                    _link(pdf, pdf_path)
                    for name in volume["images"]:
                        _link(Path(pdf).with_name(name), self._image(pdf_path, name))
                    self.taken = volume
                    return
            except OSError:
                pass
            for left in Path(pdf_path).parent.glob(f"{Path(pdf_path).stem}[.-]*"):
                if left.suffix in (".pdf", ".jpg"):
                    left.unlink()
        self.layout.write(html_path, pdf_path)

    @staticmethod
    def _image(pdf_path, name):
        """The volume may have another number in the new set."""
        return Path(pdf_path).with_name(f"{Path(pdf_path).stem}-{name.rsplit('-', 1)[1]}")


# --- printing ------------------------------------------------------------------------------------

def _layout():
    from .book_layout import BookLayout
    return BookLayout()


def _previews(dest):
    import pymupdf
    images = []
    with pymupdf.open(dest) as doc:
        count = len(doc)
        for page in (1, 2, 4, 7):
            if page <= count:
                image = dest.with_name(f"{dest.stem}-{page}.jpg")
                doc[page - 1].get_pixmap().save(image, jpg_quality=85)
                images.append(image.name)
    return count, images


def _render(job, press=None):
    root, snapshot, dest, target, edition = job
    with closing(connect_db(str(snapshot), read_only=True)) as db:
        result = export_book(db, root, str(dest), scope="family" if target is None else "lineage",
                             target=target, edition=edition, basemap=True, layout=press,
                             thumb_dir=str(dest.parent / PICTURES))
    markup = dest.with_suffix(".html")
    content = markup.read_text(encoding="utf-8")
    maps = sorted(set(re.findall(r"topo-[0-9a-f]+\.jpg", content)))
    markup.unlink()
    if press and press.taken:
        pages, checks = press.taken["pages"], press.taken["proof_checks"]
        images = [press._image(dest, name).name for name in press.taken["images"]]
    else:
        (pages, images), checks = _previews(dest), result.get("proof_checks")
    volume = dict(slug=target, edition=edition, file=dest.name, images=images, pages=pages,
                  size=dest.stat().st_size, years=result["years"], direct=result["direct"], proof_checks=checks)
    restored = [r["id"] for r in result["privacy"]["living_records"] if r.get("overrides") == "left_out"]
    return {**volume, "sources": result["images"], "maps": maps, "links": _printed_pages(content), "restored": restored,
            "print": {"key": press and press.key, "sha256": sha256(dest.read_bytes()).hexdigest()}}


def _render_group(work):
    """The editions of one book share most pages, so one worker prints them one after the other."""
    jobs, reusable, maker = work
    collects = gc.isenabled()
    gc.disable()  # a book is millions of small objects that all stay until it is written; looking through them costs a fifth
    try:
        press = _Press(reusable, maker)
        return [_render(job, press) for job in jobs]
    finally:
        press = None
        if collects:
            gc.enable()
        gc.collect()


def _canonical(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(type(value).__name__)


def _as_written(fields):
    """JSON would drop the certainty of a rough year."""
    return {name: str(value) if isinstance(value, RoughYear) else value for name, value in fields}


def _poster_key(inputs, maker, *choice):
    """Identifies a poster by everything it is drawn from, or None."""
    return maker and sha256(json.dumps([maker, choice, asdict(inputs, dict_factory=_as_written)], sort_keys=True,
                                       default=_canonical).encode()).hexdigest()


def _poster_preview(pdf, image):
    """The sheet as it is after trimming, wide enough for the page."""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        page = doc[0]
        zoom = 1300 / page.trimbox.width
        page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=page.trimbox).save(image, jpg_quality=85)


def _take_poster(kept, paths):
    """Links the files of a poster of the set online. False when they are not what they were."""
    folder, poster, checksums = kept
    try:
        for name, path in paths.items():
            if sha256(Path(folder, poster[name]).read_bytes()).hexdigest() != checksums[name]:
                raise OSError
            _link(Path(folder, poster[name]), path)
    except (OSError, KeyError):
        for path in paths.values():
            path.unlink(missing_ok=True)
        return False
    return True


def _render_posters(work):
    """The posters of one lineage in one edition, one for each size on which its tree can be drawn."""
    snapshot, files, slug, edition, first, sizes, reusable, maker = work
    general, posters = edition == "general", []
    with closing(connect_db(str(snapshot), read_only=True)) as db:
        inputs = load_inputs(db)
        locale = db.execute("SELECT json_extract(value, '$.locale') FROM _meta WHERE key='project_json'").fetchone()[0]
        for number, size in enumerate(sizes, first):
            paths = {name: files / f"p{number}{suffix}" for name, suffix in POSTER_FILES.items()}
            key = _poster_key(inputs, maker, locale, slug, size, edition)
            if key not in reusable or not _take_poster(reusable[key], paths):
                try:
                    report = render_branch_tree(db, str(paths["file"]), slug, size, "shared" if general else "private",
                                                None, locale, {}, inputs=inputs, name_living=not general,
                                                list_path=str(paths["list"]))
                except SharedEditionBlocked:
                    # The problem names whom it is about, so only the poster is told.
                    print(f"Left out the general {size} poster of {slug}: it would show someone withheld.", file=sys.stderr)
                    continue
                finally:
                    for name in ("file", "list"):
                        paths[name].with_suffix(".html").unlink(missing_ok=True)
                if report.get("reason"):
                    continue
                _poster_preview(paths["file"], paths["image"])
            posters.append({"slug": slug, "edition": edition, "size": size, "bytes": paths["file"].stat().st_size,
                            **{name: path.name for name, path in paths.items()},
                            "print": {"key": key, "sha256": {name: sha256(path.read_bytes()).hexdigest()
                                                             for name, path in paths.items()}}})
    return posters


def _keep_maps(pictures, maps, used):
    """Public maps are downloaded once. Those that no book of the new set uses go."""
    maps.mkdir(mode=0o700, exist_ok=True)
    for path in maps.iterdir():
        if path.name not in used:
            path.unlink()
    for name in used:
        fresh, kept = pictures / name, maps / name
        if fresh.exists() and not (kept.exists() and fresh.samefile(kept)):
            new = maps / f"{name}.new"
            _link(fresh, new)
            os.replace(new, kept)


def _read_catalog(output):
    """The set online, or {} when there is none or its catalog is damaged: the next build replaces it."""
    try:
        data = json.loads((output / "catalog.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _require_synced(db):
    if db.execute("PRAGMA user_version").fetchone()[0] < 0:
        raise RuntimeError("Book publication paused because sync is pending or failed. Run sync successfully and retry.")


def _is_current(db, root, old):
    # The revision does not cover the scans, so a set that the guard hides is built again too.
    return (old.get("register_version") == REGISTER_VERSION and revision(db) == old.get("revision")
            and guard_problem(db, root, old.get("guard")) is None)


def _generation(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) is not None


def links(data):
    """{number in a set's file names: what it is}, so that a link to an earlier set finds the same thing today."""
    return {**{str(i): [v["slug"], v["edition"]] for i, v in enumerate(data["volumes"])},
            **{Path(p["file"]).stem: [p["slug"], f"{p['size']}-{p['edition']}"] for p in data.get("posters", [])}}


def _switch(root, db_path, stage, data):
    """Put a finished set online: files first, the catalog last. `stage` is a folder inside `books`."""
    output = db_path.parent / "books"
    old = _read_catalog(output)
    previous = dict(old["previous"]) if isinstance(old.get("previous"), dict) else {}
    if _generation(old.get("id")) and isinstance(old.get("volumes"), list):
        previous[old["id"]] = links(old)
    data["previous"] = dict(list(previous.items())[-KEEP_LINKS:])
    pending = stage / "catalog.json"
    pending.write_bytes(json.dumps(data).encode("utf-8"))
    # A WAL reader alone cannot stop sync committing between the guard and the catalog switch.
    # Reserve the writer slot without creating a database or changing its journal mode.
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        db.row_factory = sqlite3.Row
        _require_synced(db)  # Report a pending rebuild even while it holds the writer lock.
        db.execute("BEGIN IMMEDIATE")
        _require_synced(db)
        problem = guard_problem(db, root, data["guard"])
        if problem:
            raise RuntimeError(f"The new books are already private or out of date: {problem}. Run publication again.")
        (stage / data["id"]).rename(output / data["id"])
        pending.replace(output / "catalog.json")
    if _generation(old.get("id")):
        shutil.rmtree(output / old["id"], ignore_errors=True)


def publish(root, db_path, jobs=2, force=False):
    """Switch the catalog only after all volumes succeed against one database snapshot. Never run two at once."""
    output = db_path.parent / "books"
    output.mkdir(mode=0o700, exist_ok=True)
    old = _read_catalog(output)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        snapshot = stage / "snapshot.sqlite"
        with closing(connect_db(str(db_path), read_only=True)) as db:
            with _one_state(db):
                _require_synced(db)
                current = not force and _is_current(db, root, old)
            if current:
                _require_synced(db)  # Sync may have marked the live database while we checked the guard.
                return False
        snapshot_db(str(db_path), str(snapshot))
        with closing(sqlite3.connect(snapshot)) as copy:
            _require_synced(copy)
            version = revision(copy)
            cfg = json.loads(copy.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
        editions = ["general"]
        if (cfg.get("living_policy") or {}).get("show_on_web") is True:
            editions.append("personal")
        targets = [None] + [line["slug"] for line in cfg.get("lineages") or [] if line.get("slug")]
        generation = uuid.uuid4().hex
        files = stage / generation
        files.mkdir()
        pictures, maps = files / PICTURES, output / "maps"
        pictures.mkdir()
        if not force and maps.is_dir():
            for path in maps.glob("topo-*.jpg"):
                _link(path, pictures / path.name)
        with closing(connect_db(str(snapshot), read_only=True)) as db:
            permissions = _permissions(db, uuid.uuid4().hex)
            maker = _maker()
            reusable, kept_posters = ({}, {}) if force else _reusable(output, old, maker, db, root)
        tasks = [[(root, snapshot, files / f"{i * len(editions) + j}.pdf", slug, edition)
                  for j, edition in enumerate(editions)] for i, slug in enumerate(targets)]
        # The family book, by far the longest, comes first, so that it doesn't run on alone at the end.
        work = [(group, reusable, maker) for group in tasks]
        sheets = [(slug, edition) for slug in targets[1:] for edition in editions]
        posting = [(snapshot, files, slug, edition, i * len(POSTER_SIZES), POSTER_SIZES, kept_posters, maker)
                   for i, (slug, edition) in enumerate(sheets)]
        if jobs == 1:
            groups, posted = list(map(_render_group, work)), list(map(_render_posters, posting))
        else:
            with ProcessPoolExecutor(max_workers=jobs) as pool:
                books, drawn = pool.map(_render_group, work), pool.map(_render_posters, posting)
                groups, posted = list(books), list(drawn)
        posters = [poster for group in posted for poster in group]
        volumes = [volume for group in groups for volume in group]
        for rid in sorted({rid for volume in volumes for rid in volume.pop("restored", ())}):
            print(f"Printed {rid}, a record about a living person, because book.records.{rid}.publication asks for it.",
                  file=sys.stderr)
        _keep_maps(pictures, maps, {name for volume in volumes for name in volume.pop("maps", ())})
        shutil.rmtree(pictures, ignore_errors=True)
        images = {path for volume in volumes for path in volume.pop("sources")}
        pages = {digest for volume in volumes for digest in volume.pop("links", ())}
        memory = files / "reuse.json"
        memory.touch(mode=0o600)
        memory.write_bytes(json.dumps({
            "maker": maker, "permissions": permissions, "books": [volume.pop("print", {"key": None}) for volume in volumes],
            "posters": [poster.pop("print") for poster in posters],
        }).encode("utf-8"))
        with closing(connect_db(str(snapshot), read_only=True)) as db:
            guard = build_guard(db, root, images, pages)
        _switch(root, db_path, stage, {"id": generation, "revision": version, "register_version": REGISTER_VERSION,
                                       "guard": guard, "volumes": volumes, "posters": posters})
        return True
