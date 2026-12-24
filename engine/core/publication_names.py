"""A second poster for a finished proof: everyone born with one family name, side branches included.

name_choices(path, focus)               the names of the subject's own line, and every spelling in the file
set_name_poster(path, out_dir, choice)  draw the poster and its "Who is who" beside the book, or remove them

The book holds only the chosen line, so the poster is drawn from the whole input in a workspace of its own. Nothing
else in the proof changes. The engine never decides that two spellings are one family: the owner ticks them.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .branches import fold
from .import_gedcom import _restricts, parse_gedcom
from .pdf_facts import pdf_facts
from .publication import (REPRODUCIBLE_EPOCH, _attr, _file_entry, _package_reader, _sha256, _shared_clearance,
                          _write_report, load_publishing_settings, save_publishing_settings)
from .publication_privacy import SharedEditionBlocked
from .publication_select import _parents, select_people

ITEM = "name-poster"
CHECK = "review:name-poster"
ROLES = ("name_poster", "name_list")
# The size an owner chooses, and the chart's own name for that paper.
SIZES = {"a3": "a3", "a2": "a2", "50x70": "poster", "a1": "a1", "a0": "a0"}
GENERATIONS_UP = 3      # up to the great-grandparents of the subject


class NamePosterRefused(Exception):
    """The poster cannot be drawn, and the proof stays as it was. `reason` is does_not_fit, nothing_to_draw, blocked,
    unknown_person or another_input."""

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
            year = next((e["date"].get("year") for e in person["events"]
                         if e.get("kind") == "birth" and e.get("date")), None)
            names.append({"person": pid, "name": usual[key], "year": year,
                          "label": f"{person['given_name']} {person['surname']}".strip(),
                          "line": _line(pid, key, selection["anchor"], people, parents)})
        row = [p for pid in row for p in parents.get(pid, []) if p in people and p not in seen]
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
    file. Raises NamePosterRefused, with the folder unchanged, when it cannot be drawn."""
    from .publication_approval import _report

    out = Path(out_dir).resolve()
    report = _report(out)
    if choice is None:
        _take_out(out, report)
        return _write_report(out, report)
    forms = [str(f).strip() for f in choice.get("forms") or [] if str(f).strip()]
    name = str(choice.get("name") or "").strip()
    if choice.get("size") not in SIZES:
        raise ValueError(f"A poster is one of: {', '.join(SIZES)}.")
    if not name or fold(name) not in {fold(f) for f in forms}:
        raise ValueError("The name on the poster must be one of its spellings.")
    if _sha256(Path(path)) != report["input"]["sha256"]:
        raise NamePosterRefused("another_input", "The proof was made from another file.")
    work = Path(tempfile.mkdtemp(prefix=".name-poster-", dir=str(out)))
    previous = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ.setdefault("SOURCE_DATE_EPOCH", REPRODUCIBLE_EPOCH)      # the same bytes for the same choice
    try:
        drawn = _draw(Path(path), work, report["settings"], dict(choice, name=name, forms=forms))
        _take_out(out, report)
        for made, kept in (("name-poster.pdf", "name-poster.pdf"), ("who-is-who.pdf", "who-is-who.pdf")):
            shutil.copyfile(work / made, out / "proof" / kept)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if previous is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
    _put_in(out, report, dict(choice, name=name), drawn)
    return _write_report(out, report)


def _draw(path: Path, work: Path, settings: Dict[str, Any], choice: Dict[str, Any]) -> Dict[str, Any]:
    from . import branch_chart
    from .branches import load_inputs
    from .db import connect_db, sync_db
    from .import_gedcom import import_gedcom_to_workspace
    from .scaffold import init_workspace
    from .storage import CanonicalStore

    ws, db_path = work / "ws", str(work / "engine.sqlite")
    init_workspace(str(ws), project_id="publication", name=choice["name"], locale=settings["language"],
                   build_db=False, merge_drivers=False)
    with _gedcom(path) as gedcom:
        import_gedcom_to_workspace(str(gedcom), str(ws), root_person=settings["anchor"], auto_lineages=False)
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
            raise NamePosterRefused("unknown_person", "The proof's file has no such person to start from.")
        report: Dict[str, Any] = {"report_version": 1}
        report = branch_chart.render_branch_tree(
            con, str(work / "name-poster.pdf"), ITEM, SIZES[choice["size"]], "shared", None, settings["language"],
            report, inputs=inputs, list_path=str(work / "who-is-who.pdf"))
    except SharedEditionBlocked as exc:
        raise NamePosterRefused("blocked", "The poster would give away something about a withheld person.") from exc
    finally:
        con.close()
    if report.get("reason"):
        raise NamePosterRefused(report["reason"], str(report.get("unsupported") or ""))
    return report


def _take_out(out: Path, report: Dict[str, Any]) -> None:
    """Remove the poster, its list and its check from the folder and from `report`, and any approval of them."""
    for entry in report["files"]:
        if entry["role"] in ROLES:
            (out / entry["path"]).unlink(missing_ok=True)
    report["files"] = [f for f in report["files"] if f["role"] not in ROLES]
    report["layouts"] = [x for x in report["layouts"] if x["id"] != ITEM]
    report["decisions"] = [d for d in report["decisions"] if d["id"] != CHECK and not d["id"].startswith(f"{ITEM}:")]
    report["privacy"]["items"].pop(ITEM, None)
    _redact(report)
    (out / "approval.json").unlink(missing_ok=True)
    saved = load_publishing_settings(out)
    if (saved.get("answers") or {}).pop(CHECK, None) is not None:
        save_publishing_settings(out, saved)


def _put_in(out: Path, report: Dict[str, Any], choice: Dict[str, Any], drawn: Dict[str, Any]) -> None:
    poster, listed = out / "proof" / "name-poster.pdf", out / "proof" / "who-is-who.pdf"
    printed, trim = drawn["print"], (pdf_facts(poster.read_bytes()) or {}).get("trim_mm")
    report["layouts"].append({
        "id": ITEM, "product": "poster", "name": choice["name"], "size": choice["size"],
        "trim_mm": printed["trim_mm"], "bleed_mm": printed["bleed_mm"], "sheets": printed["pages"],
        "people": drawn["total"], "named": drawn["named_on_tree"], "list_pages": drawn["list"]["pages"],
        "min_pt": drawn["min_pt"], "warnings": [], "notes": []})
    report["files"] += [_file_entry(out, poster, "name_poster"), _file_entry(out, listed, "name_list")]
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
