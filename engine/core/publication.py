"""Guided publishing: one headless API for the local command, the local connector and any host.

inspect_input(path)                  what an input holds, with named refusals, before anything is imported
build_proof(path, out_dir, settings) a private proof in a fresh temporary workspace (added in the next step)

ZIP and folder packages are read by the import layer's package reader (engine.core.gedcom_package: open_package,
account and check_image). Until that module exists, packages are refused with `package_reader_unavailable`. A plain
GEDCOM is read with the existing parser. Nothing here touches the network.
"""
from __future__ import annotations

import glob
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .import_gedcom import parse_gedcom
from .publication_input import IMAGE_SUFFIXES, check_assignment, resolve_manifest, validate_manifest

MAX_INPUT_BYTES = 50 * 1024 * 1024
MAX_FOCUS_CANDIDATES = 10
PROTECTED_LABEL = "Protected person"

_VERSION = re.compile(r"^1 GEDC\s*$.*?^2 VERS\s+(\S+)", re.M | re.S)
_FILE = re.compile(r"^\s*\d+\s+FILE\s+(.+?)\s*$", re.M)
_HEAD = re.compile(r"^\s*0\s+HEAD\b")

NOT_A_TREE = "We need your family tree. Choose the .ged file exported by your genealogy program."
VERSION_UNSUPPORTED = "GEDCOM 7 and GEDZIP are not supported yet. Export GEDCOM 5.5.1 from your genealogy program."


def _refusal(field: str, reason: str, message: str) -> Dict[str, str]:
    return {"field": field, "reason": reason, "message": message}


def _package_reader():
    """The import layer's package reader, when it is installed."""
    try:
        from . import gedcom_package  # type: ignore
    except ImportError:
        return None
    return gedcom_package


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def inventory_from_account(report: Dict[str, Any]) -> Dict[str, Any]:
    """Map the package reader's report (full view, schema 1) to the inventory the manifest checks use."""
    inv = report["inventory"]
    return {
        "gedcom": inv["gedcom"],
        "files": list(inv["files"]),
        "individuals": set(inv["individuals"]),
        "families": set(inv["families"]),
        "gedcom_media": {link["path"] for link in inv.get("media_links", [])
                         if link.get("outcome") == "present" and link.get("path")},
    }


def _link_counts(links: Iterable[str]) -> Dict[str, int]:
    counts = {"present": 0, "missing_file": 0, "remote_not_fetched": 0}
    for outcome in links:
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def _omission_sentences(link_counts: Dict[str, int]) -> List[str]:
    parts = []
    remote, missing = link_counts.get("remote_not_fetched", 0), link_counts.get("missing_file", 0)
    if remote:
        parts.append(f"{remote} photo link{'s' if remote != 1 else ''} not fetched.")
    if missing:
        parts.append(f"{missing} linked file{'s' if missing != 1 else ''} not included.")
    return [" ".join(parts)] if parts else []


def _display(ind: Dict[str, Any]) -> str:
    if (ind.get("privacy") or "default") != "default":
        return PROTECTED_LABEL
    return f"{ind.get('given_name', '')} {ind.get('surname', '')}".strip() or "Unnamed"


def _focus_candidates(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Couples with both partners recorded, those with the most recorded ancestors first."""
    indis, fams = parsed["individuals"], parsed["families"]
    parents: Dict[str, List[str]] = {}
    for fam in fams.values():
        for child in fam.get("children", []):
            parents.setdefault(child, []).extend(p for p in (fam.get("husb"), fam.get("wife")) if p)

    def ancestors(pid: str) -> int:
        seen, stack = set(), list(parents.get(pid, []))
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(parents.get(cur, []))
        return len(seen)

    out = []
    for fid, fam in fams.items():
        husb, wife = fam.get("husb"), fam.get("wife")
        if not (husb in indis and wife in indis):
            continue
        year = next((e["date"].get("year") for e in fam.get("events", [])
                     if e.get("kind") == "marriage" and e.get("date")), None)
        out.append((-(ancestors(husb) + ancestors(wife)), year or 9999, fid,
                    {"family": f"@{fid}@", "label": f"{_display(indis[husb])} & {_display(indis[wife])}", "year": year}))
    out.sort(key=lambda row: row[:3])
    return [row[3] for row in out[:MAX_FOCUS_CANDIDATES]]


def _default_focus(candidate: Dict[str, Any]) -> Dict[str, Any]:
    return {"family": candidate["family"]} if "family" in candidate else {"couple": candidate["couple"]}


def _summary(kind: str, sha: str, refusals: List[Dict[str, str]], counts: Dict[str, Any],
             candidates: List[Dict[str, Any]], focus: Optional[Dict[str, str]],
             manifest: Optional[Dict[str, Any]] = None, fidelity: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    links = counts.get("media_links", {})
    summary = {
        "verdict": "refused" if refusals else "accepted",
        "input": {"kind": kind, "sha256": sha},
        "refusals": refusals,
        "counts": counts,
        "omissions": _omission_sentences(links),
        "focus_candidates": candidates,
        "focus": focus or (_default_focus(candidates[0]) if candidates else None),
        "manifest": manifest,
        "fidelity": fidelity,
    }
    summary["redacted"] = {
        "verdict": summary["verdict"],
        "input": {"kind": kind},
        "refusals": [{"reason": r["reason"]} for r in refusals],
        "counts": counts,
    }
    return summary


def _refused(kind: str, sha: str, refusal: Dict[str, str]) -> Dict[str, Any]:
    return _summary(kind, sha, [refusal], {}, [], None)


def _inspect_gedcom(path: Path, sha: str) -> Dict[str, Any]:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    version = _VERSION.search(text)
    if version and version.group(1).startswith("7"):
        return _refused("gedcom", sha, _refusal("input", "version_unsupported", VERSION_UNSUPPORTED))
    parsed = parse_gedcom(str(path))
    if not parsed["individuals"]:
        return _refused("gedcom", sha, _refusal("input", "structure_invalid",
                                                "The family tree has no people in it. Export it again."))
    links = ["remote_not_fetched" if re.match(r"(?i)^[a-z][a-z0-9+.-]*://", f) else "missing_file"
             for f in _FILE.findall(text)]
    counts = {"people": len(parsed["individuals"]), "families": len(parsed["families"]), "chapters": 0,
              "media_links": _link_counts(links)}
    candidates = _focus_candidates(parsed)
    return _summary("gedcom", sha, [], counts, candidates, None)


def _inspect_package(path: Path, kind_base: str, sha: str, profile: str) -> Dict[str, Any]:
    reader = _package_reader()
    if reader is None:
        return _refused(f"{kind_base}", sha, _refusal(
            "input", "package_reader_unavailable",
            "This engine version cannot read ZIP or folder packages yet. Choose the .ged file instead."))
    tmp = tempfile.mkdtemp(prefix="publish-inspect-")
    try:
        package = reader.open_package(str(path), tmp)
        report = reader.account(package, profile=profile)
        if report.get("verdict") != "accepted":
            refusals = [_refusal(str(r.get("entry") or r.get("line") or "input"), r.get("reason", "refused"),
                                 r.get("correction") or r.get("message") or "")
                        for r in report.get("refusals", [])]
            return _summary(f"tree_{kind_base}", sha, refusals, {}, [], None, fidelity=report)
        root = Path(package["root"] if isinstance(package, dict) else package.root)
        inventory = inventory_from_account(report)
        manifest = None
        refusals: List[Dict[str, str]] = []
        if "publication.json" in inventory["files"]:
            try:
                manifest = json.loads((root / "publication.json").read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                refusals.append(_refusal("publication.json", "manifest_invalid", "publication.json is not valid JSON."))
            else:
                refusals.extend(validate_manifest(manifest, inventory, root))
        if not refusals:
            refusals.extend(check_assignment(inventory, manifest))
        if not refusals:
            declared = {m["file"] for m in (manifest or {}).get("media", []) if isinstance(m, dict)}
            for rel in sorted(inventory["gedcom_media"] | declared):
                if rel.lower().endswith(IMAGE_SUFFIXES):
                    problem = reader.check_image(str(root / rel), profile)
                    if problem:
                        refusals.append(_refusal(rel, problem.get("reason", "image_invalid"),
                                                 problem.get("correction") or problem.get("message") or ""))
        kind = f"{'publication' if manifest is not None else 'tree'}_{kind_base}"
        resolved = resolve_manifest(manifest) if manifest is not None and not refusals else None
        links = [link.get("outcome") for link in report["inventory"].get("media_links", [])]
        rights = {"permitted": 0, "review_required": 0, "withheld": 0}
        if resolved:
            for key in rights:
                rights[key] = len(resolved[key])
        parsed = parse_gedcom(str(root / inventory["gedcom"]))
        counts = {"people": len(inventory["individuals"]), "families": len(inventory["families"]),
                  "chapters": len(resolved["chapters"]) if resolved else 0, "media_links": _link_counts(links),
                  "media_rights": rights}
        focus = (resolved or {}).get("focus")
        return _summary(kind, sha, refusals, counts, _focus_candidates(parsed), focus, resolved, report)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _inspect_workspace(path: Path) -> Dict[str, Any]:
    people: Dict[str, Dict[str, Any]] = {}
    for shard in sorted(glob.glob(str(path / "data" / "persons" / "*.json"))):
        people.update(json.loads(Path(shard).read_text(encoding="utf-8")))
    families: Dict[str, Dict[str, Any]] = {}
    for shard in sorted(glob.glob(str(path / "data" / "relationships" / "*.json"))):
        for rel in json.loads(Path(shard).read_text(encoding="utf-8")).values():
            if rel.get("kind") == "couple":
                families[rel["id"]] = {"husb": rel.get("from_person_id"), "wife": rel.get("to_person_id"),
                                       "children": [], "events": []}
    for shard in sorted(glob.glob(str(path / "data" / "relationships" / "*.json"))):
        for rel in json.loads(Path(shard).read_text(encoding="utf-8")).values():
            if rel.get("kind") == "parent_child":
                for fam in families.values():
                    if rel.get("from_person_id") in (fam["husb"], fam["wife"]):
                        fam["children"].append(rel.get("to_person_id"))
    parsed = {"individuals": people, "families": families}
    candidates = [dict(c, family=None, couple=[families[c["family"].strip("@")]["husb"],
                                                families[c["family"].strip("@")]["wife"]])
                  for c in _focus_candidates(parsed)]
    for c in candidates:
        c.pop("family")
    counts = {"people": len(people), "families": len(families), "chapters": 0,
              "media_links": _link_counts([])}
    return _summary("workspace", "", [], counts, candidates, None)


def inspect_input(path: Any, *, profile: str = "publication") -> Dict[str, Any]:
    """Describe a GEDCOM, ZIP, package folder or engine workspace without importing it or writing anything."""
    p = Path(path)
    if not p.exists():
        return _refused("unknown", "", _refusal("input", "not_found", "The chosen file or folder does not exist."))
    if p.is_dir():
        if (p / "project.json").is_file():
            return _inspect_workspace(p)
        return _inspect_package(p, "folder", "", profile)
    if p.stat().st_size > MAX_INPUT_BYTES:
        return _refused("unknown", "", _refusal("input", "input_too_large",
                                                "The file is larger than 50 MB. Export the tree without media, "
                                                "or choose fewer pictures."))
    sha = _sha256(p)
    if p.suffix.lower() == ".gdz":
        return _refused("unknown", sha, _refusal("input", "version_unsupported", VERSION_UNSUPPORTED))
    with open(p, "rb") as f:
        head = f.read(64)
    if head.startswith(b"PK\x03\x04"):
        return _inspect_package(p, "zip", sha, profile)
    if _HEAD.match(head.decode("utf-8-sig", errors="replace")):
        return _inspect_gedcom(p, sha)
    return _refused("unknown", sha, _refusal("input", "not_a_tree", NOT_A_TREE))
