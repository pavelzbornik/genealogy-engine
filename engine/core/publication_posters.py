"""The posters of a finished proof: the couple's in another size, and a second one of everyone born with one name.

name_choices(path, focus)               the names of the subject's own line, and every spelling in the file
set_name_poster(path, out_dir, choice)  draw the name's poster and its "Who is who" beside the book, or remove them
set_couple_poster_size(path, out_dir, size, style)  draw the couple's poster again on other paper or in
                                                    another style

The book holds only the chosen line, so the name's poster is drawn from the whole input in a workspace of its own. Nothing
else in the proof changes. The engine never decides that two spellings are one family: the owner ticks them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

from .branches import fold, is_bearer
from .import_gedcom import _restricts, parse_gedcom
from .pdf_facts import pdf_facts
from .publication import (POSTER_SIZES, POSTER_STYLES, REPRODUCIBLE_EPOCH, _attr, _file_entry, _package_reader, _sha256,
                          _shared_clearance, load_publishing_settings)
from .publication_privacy import SharedEditionBlocked
from .publication_select import _parents, filter_gedcom, select_people

ITEM = "name-poster"
CHECK = "review:name-poster"
ROLES = ("name_poster", "name_list")
FILES = ("name-poster.pdf", "who-is-who.pdf")      # in proof/, in the order of ROLES
GENERATIONS_UP = 3      # up to the great-grandparents of the subject
# Far beyond what any paper holds legibly. The input comes from a stranger, and laying it out takes time.
MAX_PEOPLE = 3000       # born with the name
MAX_TEXT = 300          # characters in anyone's name, or in the birthplace of someone on the poster
MAX_NAME, MAX_FORMS = 100, 50


class PosterRefused(Exception):
    """The poster cannot be drawn, and the proof stays as it was. `reason` is does_not_fit, nothing_to_draw, blocked,
    unknown_person, another_input or no_poster."""

    def __init__(self, reason: str, message: str = "") -> None:
        self.reason = reason
        super().__init__(message or reason)


@contextmanager
def _gedcom(path: Any) -> Iterator[Path]:
    """The input's tree: the file itself, or a copy taken out of a package while it is read."""
    path = Path(path)
    if path.suffix.lower() == ".ged":
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="names-") as scratch:
        yield Path(_attr(_package_reader().open_package(str(path), scratch), "gedcom_path"))


def _spelling(person: Dict[str, Any]) -> str:
    name = re.sub(r"\s*\(\?\)$", "", str(person.get("surname") or "").strip())
    return name if re.search(r"\w", name) else ""


def name_choices(path: Any, focus: Dict[str, str]) -> Dict[str, Any]:
    """`names`: the family names of the subject's own line up to the great-grandparents, the nearest first. `line` is
    how many people of that line were born with the name: when no more people have it or a spelling of it, there is no
    branch to draw. `spellings`: how many people have each spelling, private and living people included. Spellings
    that differ only in case or accents count as one, as the chart treats them."""
    with _gedcom(path) as gedcom:
        parsed = parse_gedcom(str(gedcom))
    people = parsed["individuals"]
    written: Dict[str, Counter] = defaultdict(Counter)
    for person in people.values():
        if spelling := _spelling(person):
            written[fold(spelling)][spelling] += 1
    usual = {key: min(found, key=lambda s: (-found[s], s)) for key, found in written.items()}
    spellings = {usual[key]: sum(found.values()) for key, found in sorted(written.items())}

    selection = select_people(parsed, focus)
    row: List[str] = [] if selection["refusals"] else selection["partners"] or [selection["anchor"]]
    parents = _parents(parsed)
    names: List[Dict[str, Any]] = []
    seen, offered = set(row), set()
    for _ in range(GENERATIONS_UP + 1):
        for pid in row:
            person, key = people.get(pid) or {}, fold(_spelling(people.get(pid) or {}))
            if not key or key in offered or _restricts(person["resn"]):
                continue
            offered.add(key)
            year = next((e["date"].get("year") for e in person["events"] if e.get("kind") == "birth" and e.get("date")
                         and not _restricts(e.get("resn") or set())), None)
            names.append({"person": pid, "name": usual[key], "year": year,
                          "label": f"{person['given_name']} {person['surname']}".strip(),
                          "line": _line(pid, key, selection["anchor"], people, parents)})
        row = list(dict.fromkeys(p for pid in row for p in parents.get(pid, []) if p in people and p not in seen))
        seen.update(row)
    return {"names": names, "spellings": spellings}


def _line(pid: str, key: str, anchor: Optional[str], people: Dict[str, Any], parents: Dict[str, List[str]]) -> int:
    """How many people of the direct line have the name: `pid`, those above, and the subject's child below."""
    line = {pid}
    if anchor in people and fold(_spelling(people[anchor])) == key:
        line.add(anchor)
    todo = [pid]
    while todo:
        for parent in parents.get(todo.pop(), []):
            if parent in people and parent not in line and fold(_spelling(people[parent])) == key:
                line.add(parent)
                todo.append(parent)
    return len(line)


# --- drawing it ---------------------------------------------------------------------------------------------------

def set_name_poster(path: Any, out_dir: Any, choice: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Draw the poster of `choice` ({"person", "name", "forms", "size"}) into the finished proof in out_dir, from the
    file the proof was made from. It replaces an earlier one and opens its check again. None removes it, without the
    file. Raises PosterRefused, with the folder unchanged, when it cannot be drawn."""
    from .publication_approval import _report

    out = Path(out_dir).resolve()
    report, saved = _report(out), load_publishing_settings(out)
    if choice is None and not any(f["role"] in ROLES for f in report["files"]):
        return report
    (saved.get("answers") or {}).pop(CHECK, None)
    if choice is None:
        with _folder(out) as work:
            _take_out(report)
            return _save(out, work, report, saved, gone=FILES)
    forms = [str(f).strip() for f in choice.get("forms") or [] if str(f).strip()]
    name = str(choice.get("name") or "").strip()
    if choice.get("size") not in POSTER_SIZES:
        raise ValueError(f"A poster is one of: {', '.join(POSTER_SIZES)}.")
    if len(forms) > MAX_FORMS or max(map(len, [name, *forms])) > MAX_NAME:
        raise ValueError(f"A poster takes up to {MAX_FORMS} spellings of up to {MAX_NAME} characters.")
    if not name or fold(name) not in {fold(f) for f in forms}:
        raise ValueError("The name on the poster must be one of its spellings.")
    with _workshop(path, out, report) as work:
        drawn = _draw(Path(path), work, report["settings"], dict(choice, name=name, forms=forms))
        _take_out(report)
        _put_in(work, report, dict(choice, name=name), drawn)
        return _save(out, work, report, saved, new=FILES)


@contextmanager
def _folder(out: Path) -> Iterator[Path]:
    """A temporary folder on the proof's own disk, with a proof/ of its own."""
    work = Path(tempfile.mkdtemp(prefix=".poster-", dir=str(out)))
    try:
        (work / "proof").mkdir()
        yield work
    finally:
        shutil.rmtree(work, ignore_errors=True)


@contextmanager
def _workshop(path: Any, out: Path, report: Dict[str, Any]) -> Iterator[Path]:
    """A folder to draw in, once the input is known to be the proof's own. PDFs come out with the same bytes for the
    same choice. A proof made from a folder has no checksum to compare, so it keeps the posters it has."""
    if not Path(path).is_file() or _sha256(Path(path)) != report["input"]["sha256"]:
        raise PosterRefused("another_input", "The proof was not made from this file.")
    previous = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ.setdefault("SOURCE_DATE_EPOCH", REPRODUCIBLE_EPOCH)
    try:
        with _folder(out) as work:
            yield work
    finally:
        if previous is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)


def _stage(work: Path, name: str, value: Dict[str, Any]) -> Path:
    path = work / name
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _save(out: Path, work: Path, report: Dict[str, Any], saved: Dict[str, Any], new: Sequence[str] = (),
          gone: Sequence[str] = ()) -> Dict[str, Any]:
    """Put the finished change in place. Everything is written beside the proof first, so a full disk changes nothing,
    and the approval goes before any file it covers."""
    staged = [(work / "proof" / name, out / "proof" / name) for name in new]
    staged += [(_stage(work, "publish.json", saved), out / "publish.json"),
               (_stage(work, "report.json", report), out / "proof" / "report.json")]
    (out / "approval.json").unlink(missing_ok=True)
    for made, kept in staged:
        os.replace(made, kept)
    for name in gone:
        (out / "proof" / name).unlink(missing_ok=True)
    return report


def _workspace(gedcom: Path, work: Path, settings: Dict[str, Any], name: str) -> Path:
    """The tree in a workspace of its own, numbered from the book's anchor. No pictures: posters have none."""
    from .import_gedcom import import_gedcom_to_workspace
    from .scaffold import init_workspace

    ws = work / "ws"
    init_workspace(str(ws), project_id="publication", name=name, locale=settings["language"], build_db=False,
                   merge_drivers=False)
    import_gedcom_to_workspace(str(gedcom), str(ws), root_person=settings["anchor"], auto_lineages=False)
    return ws


def _draw(path: Path, work: Path, settings: Dict[str, Any], choice: Dict[str, Any]) -> Dict[str, Any]:
    from . import branch_chart
    from .branches import load_inputs
    from .db import connect_db, sync_db
    from .storage import CanonicalStore

    db_path = str(work / "engine.sqlite")
    too_much = PosterRefused("does_not_fit", "No paper size holds this many people, or a name this long.")
    with _gedcom(path) as gedcom:
        # Before the import, which compares the names of everyone in the file.
        if any(len(p["given_name"]) + len(p["surname"]) > MAX_TEXT
               for p in parse_gedcom(str(gedcom))["individuals"].values()):
            raise too_much
        ws = _workspace(gedcom, work, settings, choice["name"])
    store = CanonicalStore(str(ws))
    project = store.load_project()
    project["lineages"] = [{"slug": ITEM, "name": choice["name"], "anchor_person_id": choice["person"],
                            "forms": choice["forms"]}]
    store.save_project(project)
    sync_db(str(ws), db_path=db_path, force=True)
    con = connect_db(db_path, read_only=True)
    try:
        inputs = load_inputs(con)
        anchor = inputs.people.get(choice["person"])
        if anchor is None or anchor.restricted:
            raise PosterRefused("unknown_person", "The proof's file has no such person to start from.")
        spellings = {fold(form) for form in choice["forms"]}
        bearers = [p for p in inputs.people.values() if is_bearer(p, spellings)]
        if len(bearers) > MAX_PEOPLE or any(len(p.place) > MAX_TEXT for p in bearers):
            raise too_much
        report: Dict[str, Any] = {"report_version": 1}
        report = branch_chart.render_branch_tree(
            con, str(work / "proof" / FILES[0]), ITEM, POSTER_SIZES[choice["size"]], "shared", None, settings["language"],
            report, inputs=inputs, list_path=str(work / "proof" / FILES[1]))
    except SharedEditionBlocked as exc:
        raise PosterRefused("blocked", "The poster would give away something about a withheld person.") from exc
    finally:
        con.close()
    if report.get("reason"):
        raise PosterRefused(report["reason"], str(report.get("unsupported") or ""))
    return report


def _take_out(report: Dict[str, Any]) -> None:
    """Remove the poster, its list and its check from `report`."""
    report["files"] = [f for f in report["files"] if f["role"] not in ROLES]
    report["layouts"] = [x for x in report["layouts"] if x["id"] != ITEM]
    report["decisions"] = [d for d in report["decisions"] if d["id"] != CHECK and not d["id"].startswith(f"{ITEM}:")]
    report["privacy"]["items"].pop(ITEM, None)
    _redact(report)


def _put_in(work: Path, report: Dict[str, Any], choice: Dict[str, Any], drawn: Dict[str, Any]) -> None:
    poster, listed = (work / "proof" / name for name in FILES)
    printed, trim = drawn["print"], (pdf_facts(poster.read_bytes()) or {}).get("trim_mm")
    report["layouts"].append({
        "id": ITEM, "product": "poster", "name": choice["name"], "size": choice["size"],
        "trim_mm": printed["trim_mm"], "bleed_mm": printed["bleed_mm"], "sheets": printed["pages"],
        "people": drawn["total"], "named": drawn["named_on_tree"], "list_pages": drawn["list"]["pages"],
        "min_pt": drawn["min_pt"], "warnings": [], "notes": []})
    report["files"] += [_file_entry(work, path, role) for path, role in zip((poster, listed), ROLES)]
    report["privacy"]["items"][ITEM] = _shared_clearance(drawn)
    report["decisions"].append({
        "id": CHECK, "kind": "owner_review", "blocking": True, "subject": "name_poster",
        "message": "Look at the family-name poster and its list yourself. They name people who are not in the book."})
    if trim and [round(v) for v in trim] != [round(v) for v in printed["trim_mm"]]:
        report["layouts"][-1]["warnings"].append("trim_box_mismatch")
        report["decisions"].append({
            "id": f"{ITEM}:trim", "kind": "trim_box_mismatch", "blocking": False, "blocks": ["print"],
            "message": f"The family-name poster's trim box is {trim[0]:g} x {trim[1]:g} mm, but the chart reports "
                       f"{printed['trim_mm'][0]:g} x {printed['trim_mm'][1]:g} mm. It cannot go to a printer until "
                       "they agree."})
    _redact(report)


def _redact(report: Dict[str, Any]) -> None:
    report["redacted"]["decisions"] = [{"kind": d["kind"], "blocking": d["blocking"]} for d in report["decisions"]]


# --- the couple poster --------------------------------------------------------------------------------------------

def set_couple_poster_size(path: Any, out_dir: Any, size: str, style: Optional[str] = None) -> Dict[str, Any]:
    """Draw the couple poster of the finished proof in out_dir again in this size and style, with the people of the
    book. Without a style it keeps the one it has. Raises PosterRefused, with the folder unchanged, when it cannot be
    drawn."""
    from .db import connect_db, sync_db
    from .gedcom_fidelity import import_text
    from .publication import _draw_couple_poster
    from .publication_approval import _report

    if size not in POSTER_SIZES:
        raise ValueError(f"A poster is one of: {', '.join(POSTER_SIZES)}.")
    out = Path(out_dir).resolve()
    report = _report(out)
    settings = report["settings"]
    if style is None:
        style = settings.get("poster_style") or "cards"
    if style not in POSTER_STYLES:
        raise ValueError(f"A couple poster is one of: {', '.join(POSTER_STYLES)}.")
    if not any(f["role"] == "poster" for f in report["files"]) or settings["anchor"] is None:
        raise PosterRefused("no_poster", "This proof has no couple poster.")
    with _workshop(path, out, report) as work:
        with _gedcom(path) as gedcom:
            keep = select_people(parse_gedcom(str(gedcom)), settings["focus"], settings["generations"])["keep"]
            chosen = work / "selected.ged"
            text = import_text(gedcom.read_bytes())[0]
            chosen.write_text(text if keep is None else filter_gedcom(text, keep), encoding="utf-8")
        ws, db_path = _workspace(chosen, work, settings, settings["title"]), str(work / "engine.sqlite")
        sync_db(str(ws), db_path=db_path, force=True)
        drawn: Dict[str, Any] = {"layouts": [], "decisions": [], "files": []}
        con = connect_db(db_path, read_only=True)
        try:
            clearance = _draw_couple_poster(con, ws, work, work, drawn, settings["partners"], settings["language"], size,
                                            style)
        finally:
            con.close()
        if clearance is None:
            blocked = drawn["layouts"][0]["reason"] == "chart_blocked"
            raise PosterRefused("blocked" if blocked else "does_not_fit", drawn["decisions"][0]["message"])
        _enter(report, drawn, clearance)
        settings["poster_size"], settings["poster_style"] = size, style
        saved = load_publishing_settings(out)
        saved["settings"] = dict(saved.get("settings") or {}, poster_size=size, poster_style=style)
        return _save(out, work, report, saved, new=("poster.pdf",))


def _enter(report: Dict[str, Any], drawn: Dict[str, Any], clearance: Dict[str, Any]) -> None:
    """Put the new couple poster in the place of the old one in `report`."""
    report["layouts"] = [drawn["layouts"][0] if x["id"] == "poster" else x for x in report["layouts"]]
    report["files"] = [drawn["files"][0] if f["role"] == "poster" else f for f in report["files"]]
    own = [d["id"] == "poster" or d["id"].startswith("poster:") for d in report["decisions"]]
    others = [d for d, is_own in zip(report["decisions"], own) if not is_own]
    at = own.index(True) if any(own) else 0
    report["decisions"] = others[:at] + drawn["decisions"] + others[at:]
    report["privacy"]["items"]["poster"] = clearance
    _redact(report)
