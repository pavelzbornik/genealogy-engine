"""Synthetic publishing inputs built from tests/fixtures/publication/ashwell.

Every person, place and picture is invented. `build(tmp_path, kind, fault=None)` returns the path of one input:

* kind "gedcom": the plain GEDCOM file
* kind "tree_zip": a ZIP with the GEDCOM and the one local image it references, no manifest
* kind "publication_zip": a ZIP with the GEDCOM, publication.json, the chapter and both images
* kind "folder": the publication package as an unpacked folder

Faults change one thing so a check can name it (see FAULTS).
"""
from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Callable, Dict, Optional

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "publication" / "ashwell"

PEOPLE = {
    "@I1@": "Tom Ashwell", "@I2@": "Ada Corran", "@I3@": "Ned Ashwell", "@I4@": "Mary Ashwell",
    "@I5@": "John Ashwell", "@I6@": "Ruth Penn", "@I7@": "Will Corran", "@I8@": "Jane Hale",
}
LIVING = {"@I4@"}       # born 1981, no death
RESTRICTED = {"@I8@"}   # RESN privacy


def _manifest(folder: Path) -> Dict:
    return json.loads((folder / "publication.json").read_text(encoding="utf-8"))


def _write_manifest(folder: Path, data: Dict) -> None:
    (folder / "publication.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def _set(path_and_value):
    def apply(folder: Path) -> None:
        data = _manifest(folder)
        target = data
        *keys, last = path_and_value[0]
        for key in keys:
            target = target[key]
        target[last] = path_and_value[1]
        _write_manifest(folder, data)
    return apply


def _drop_person(folder: Path) -> None:
    data = _manifest(folder)
    data["media"][1].pop("person")
    _write_manifest(folder, data)
    ged = folder / "family.ged"
    ged.write_text(ged.read_text(encoding="utf-8").replace("1 OBJE\n2 FILE media/tom-1950.jpg\n3 FORM jpeg\n2 TITL Tom Ashwell, 1950\n", ""),
                   encoding="utf-8")


FAULTS: Dict[str, Callable[[Path], None]] = {
    "version2": _set((["version"], 2)),
    "wrong_format": _set((["format"], "something-else")),
    "wrong_tree": _set((["tree"], "other.ged")),
    "shared_audience": _set((["audience"], "shared")),
    "bad_focus": _set((["focus"], {"family": "@F9@"})),
    "missing_chapter": lambda f: (f / "stories" / "wedding.md").unlink(),
    "bad_family": _set((["chapters", 0, "family"], "@F9@")),
    "missing_family": lambda f: (_write_manifest(f, {**_manifest(f), "chapters": [
        {k: v for k, v in _manifest(f)["chapters"][0].items() if k != "family"}]})),
    "bad_illustration": _set((["chapters", 0, "illustrations"], ["media/nowhere.jpg"])),
    "bad_rights": _set((["media", 0, "rights"], "cleared")),
    "bad_person": _set((["media", 1, "person"], "@I99@")),
    "unplaced_media": _drop_person,
    "corrupt_image": lambda f: (f / "media" / "brockmere.jpg").write_bytes(
        (f / "media" / "brockmere.jpg").read_bytes()[:300]),
    "unassigned_docx": lambda f: (f / "notes.docx").write_bytes(b"PK\x03\x04 not a real document"),
    "unassigned_text": lambda f: (f / "notes.txt").write_text("Remember to ask Aunt Ada.", encoding="utf-8"),
    "two_trees": lambda f: shutil.copy(f / "family.ged", f / "second.ged"),
    "no_tree": lambda f: (f / "family.ged").unlink(),
}


def build(tmp_path: Path, kind: str = "publication_zip", fault: Optional[str] = None) -> Path:
    """Write one synthetic input under tmp_path and return its path."""
    folder = tmp_path / f"ashwell-{kind}-{fault or 'ok'}"
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(FIXTURE, folder)
    if kind == "gedcom":
        out = tmp_path / "family.ged"
        shutil.copy(folder / "family.ged", out)
        return out
    if kind == "tree_zip":
        for path in (folder / "publication.json", folder / "stories" / "wedding.md", folder / "media" / "brockmere.jpg"):
            path.unlink()
        (folder / "stories").rmdir()
    if fault:
        FAULTS[fault](folder)
    if kind == "folder":
        return folder
    out = tmp_path / f"{folder.name}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(folder).as_posix())
    return out
