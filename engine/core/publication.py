"""Guided publishing: one headless API for the local command, the local connector and any host.

inspect_input(path)                  what an input holds, with named refusals, before anything is imported
build_proof(path, out_dir, settings) a private proof in a fresh temporary workspace (added in the next step)

Every file input goes through the import layer's package reader (engine.core.gedcom_package: open_package,
account, check_image and resolve_path). Nothing here touches the network.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional

from .import_gedcom import parse_gedcom
from .marks import photo_people
from .publication_input import IMAGE_SUFFIXES, check_assignment, resolve_manifest, validate_manifest

MAX_INPUT_BYTES = 50 * 1024 * 1024
MAX_FOCUS_CANDIDATES = 10
PROTECTED_LABEL = "Protected person"



def _refusal(field: str, reason: str, message: str) -> Dict[str, str]:
    return {"field": field, "reason": reason, "message": message}


def _package_reader():
    """The import layer's reader. A seam for tests; the engine always has it."""
    from . import gedcom_package
    return SimpleNamespace(open_package=gedcom_package.open_package, check_image=gedcom_package.check_image,
                           account=gedcom_package.account, resolve_path=gedcom_package.resolve_path)


def _attr(package: Any, name: str) -> Any:
    return package[name] if isinstance(package, dict) else getattr(package, name)


def _reader_refusal(r: Dict[str, Any]) -> Dict[str, str]:
    field = r.get("entry") or (f"line {r['line']}" if r.get("line") else "input")
    parts = [part.strip() for part in (r.get("message") or "", r.get("correction") or "") if part and part.strip()]
    text = " ".join(dict.fromkeys(parts))   # the importer sometimes repeats its message as the correction
    return _refusal(str(field), r.get("code") or r.get("reason") or "refused", text)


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


def _resolve_manifest_paths(reader: Any, package: Any, manifest: Dict[str, Any]):
    """Resolve every path publication.json names through the import layer, so path rules have one owner.
    Returns a copy with normalised paths, and refusals for unsafe or ambiguous ones."""
    out = json.loads(json.dumps(manifest))
    refusals: List[Dict[str, str]] = []

    def fix(field: str, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        res = reader.resolve_path(package, value, base="root")
        if res.get("outcome") in ("unsafe_path", "ambiguous_path"):
            refusals.append(_refusal(field, res["outcome"], f"{value} cannot be used as a path in the package."))
            return value
        return res.get("path") or value

    for i, chapter in enumerate(out.get("chapters") if isinstance(out.get("chapters"), list) else []):
        if isinstance(chapter, dict):
            chapter["file"] = fix(f"chapters[{i}].file", chapter.get("file"))
            if isinstance(chapter.get("illustrations"), list):
                for j, v in enumerate(chapter["illustrations"]):
                    if isinstance(v, dict):
                        v["file"] = fix(f"chapters[{i}].illustrations[{j}].file", v.get("file"))
                    else:
                        chapter["illustrations"][j] = fix(f"chapters[{i}].illustrations[{j}]", v)
    for i, entry in enumerate(out.get("media") if isinstance(out.get("media"), list) else []):
        if isinstance(entry, dict):
            entry["file"] = fix(f"media[{i}].file", entry.get("file"))
    return out, refusals


def _inspect_with_reader(reader: Any, path: Path, sha: str, profile: str) -> Dict[str, Any]:
    tmp = tempfile.mkdtemp(prefix="publish-inspect-")
    try:
        package = reader.open_package(str(path), tmp)
        base = _attr(package, "input_kind")
        report = reader.account(package, profile=profile)
        if report.get("verdict") != "accepted":
            refusals = [_reader_refusal(r) for r in report.get("refusals", [])] or [
                _refusal("input", "refused", "The input was refused.")]
            kind = "gedcom" if base == "gedcom" else f"tree_{base}"
            return _summary(kind, sha, refusals, {}, [], None, fidelity=report)
        root_value = _attr(package, "root")
        root = Path(root_value) if root_value else None
        inventory = inventory_from_account(report)
        manifest = None
        refusals: List[Dict[str, str]] = []
        if root is not None and "publication.json" in inventory["files"]:
            try:
                manifest = json.loads((root / "publication.json").read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                refusals.append(_refusal("publication.json", "manifest_invalid", "publication.json is not valid JSON."))
        if isinstance(manifest, dict) and hasattr(reader, "resolve_path"):
            manifest, path_refusals = _resolve_manifest_paths(reader, package, manifest)
            refusals.extend(path_refusals)
        # The published order: assignment (check 4), then the manifest (check 5), then images (check 6).
        if not refusals:
            refusals.extend(check_assignment(inventory, manifest if isinstance(manifest, dict) else None))
        if not refusals and manifest is not None:
            refusals.extend(validate_manifest(manifest, inventory, root))
        if not refusals and root is not None:
            # account() already decoded the images the GEDCOM links; decode the ones only the manifest declares.
            for i, entry in enumerate((manifest or {}).get("media", [])):
                rel = entry.get("file", "") if isinstance(entry, dict) else ""
                if rel in inventory["gedcom_media"] or not rel.lower().endswith(IMAGE_SUFFIXES):
                    continue
                result = reader.check_image(str(root / rel), profile) or {}
                if result.get("status") != "ok":
                    refusals.append(_refusal(f"media[{i}].file", result.get("status") or "image_invalid",
                                             result.get("message") or "The picture cannot be used."))
        kind = "gedcom" if base == "gedcom" else f"{'publication' if manifest is not None else 'tree'}_{base}"
        resolved = resolve_manifest(manifest) if manifest is not None and not refusals else None
        links = [link.get("outcome") for link in report["inventory"].get("media_links", [])]
        rights = {"permitted": 0, "review_required": 0, "withheld": 0}
        if resolved:
            for key in rights:
                rights[key] = len(resolved[key])
        parsed = parse_gedcom(str(_attr(package, "gedcom_path")))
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
    parents_of: Dict[str, set] = {}
    for shard in sorted(glob.glob(str(path / "data" / "relationships" / "*.json"))):
        for rel in json.loads(Path(shard).read_text(encoding="utf-8")).values():
            if rel.get("kind") == "parent_child":
                parents_of.setdefault(rel.get("to_person_id"), set()).add(rel.get("from_person_id"))
    for child, parents in sorted(parents_of.items()):
        for fam in families.values():           # a child belongs to the union of both its recorded parents only
            if {fam["husb"], fam["wife"]} <= parents:
                fam["children"].append(child)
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
    """Describe a GEDCOM, ZIP, package folder or engine workspace without importing it or writing anything.

    Every file input goes through open_package and account under `profile`, a plain GEDCOM included.
    """
    p = Path(path)
    if not p.exists():
        return _refused("unknown", "", _refusal("input", "not_found", "The chosen file or folder does not exist."))
    if p.is_dir() and (p / "project.json").is_file():
        return _inspect_workspace(p)
    if p.is_file() and p.stat().st_size > MAX_INPUT_BYTES:
        return _refused("unknown", "", _refusal("input", "input_too_large",
                                                "The file is larger than 50 MB. Export the tree without media, "
                                                "or choose fewer pictures."))
    return _inspect_with_reader(_package_reader(), p, _sha256(p) if p.is_file() else "", profile)


# --- build_proof --------------------------------------------------------------------------------------------------

REPORT_FORMAT = "genealogy-proof-report"
REPORT_VERSION = 1
SETTINGS_FORMAT = "genealogy-publish-settings"
# The chart words its warnings for people. Until it states codes itself (`warning_codes`), these phrases, pinned by
# the chart's own tests, map them to codes a host can rely on. Anything else is "chart_note".
CHART_WARNINGS = (("small part of the poster", "poster_underfilled"), ("requested generations", "generations_limited"),
                  ("Compact cards", "compact_cards"), ("partner is withheld", "partner_withheld"))
# The styles of the couple poster and the couple chart's name for each.
POSTER_STYLES = {"cards": "boxed", "wings": "wings", "tree": "tree"}
# The size an owner chooses for a poster, and the charts' own name for that paper.
POSTER_SIZES = {"a3": "a3", "a2": "a2", "50x70": "poster", "a1": "a1", "a0": "a0"}
REPRODUCIBLE_EPOCH = "946684800"   # 2000-01-01; any fixed value makes repeated builds byte-identical

# What an owner may answer to each kind of decision. Restricted people can only stay hidden; a blocked shared
# edition or a refused chart needs a change to the data, not an answer.
CHOICES: Dict[str, tuple] = {
    "restricted_confirm": ("keep_hidden",),
    "owner_review": ("reviewed",),
    "privacy_warning": ("acknowledged",),
    "media_rights": ("permit", "leave_out"),
    "media_permission_confirm": ("confirm", "leave_out"),
}


def load_publishing_settings(out_dir: Any) -> Dict[str, Any]:
    path = Path(out_dir) / "publish.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_publishing_settings(out_dir: Any, saved: Dict[str, Any]) -> None:
    (Path(out_dir) / "publish.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")


def _couple_chart():
    """The couple chart renderer, when this engine has it."""
    try:
        from . import couple_chart  # type: ignore
    except ImportError:
        return None
    return couple_chart


def _file_entry(out_dir: Path, path: Path, role: str) -> Dict[str, Any]:
    return {"path": path.relative_to(out_dir).as_posix(), "sha256": _sha256(path), "bytes": path.stat().st_size,
            "role": role}


def _write_report(out_dir: Path, report: Dict[str, Any]) -> Dict[str, Any]:
    proof = out_dir / "proof"
    proof.mkdir(parents=True, exist_ok=True)
    (proof / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _base_report(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "format": REPORT_FORMAT, "version": REPORT_VERSION,
        "verdict": summary["verdict"], "refusals": list(summary["refusals"]),
        "input": summary["input"], "counts": summary["counts"], "omissions": summary["omissions"],
        "settings": {}, "privacy": {}, "layouts": [], "decisions": [], "files": [],
        "redacted": summary["redacted"],
    }


def _chapter_markdown(title: Optional[str], body: str) -> str:
    front = f"---\ntitle: {title}\n---\n\n" if title else ""
    return front + body.replace("\r\n", "\n")


MARKER = ".genealogy-publication"


def _within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def _check_output(src: Path, out: Path) -> Optional[Dict[str, str]]:
    """The output folder must not overlap the input, and must be new, empty or one this command made."""
    if _within(src, out) or _within(out, src):
        return _refusal("output", "output_overlaps_input",
                        "Choose a publishing folder outside the input and not containing it.")
    if out.exists() and (not out.is_dir() or (any(out.iterdir()) and not (out / MARKER).is_file())):
        return _refusal("output", "output_not_empty",
                        "The publishing folder already holds other files. Choose a new or empty folder.")
    return None


def _snapshot(src: Path, target: Path) -> Path:
    """Copy the input once. Inspection and rendering both read this copy."""
    target.mkdir(parents=True, exist_ok=True)
    if src.is_file():
        dest = target / src.name
        shutil.copyfile(src, dest)
        return dest
    dest = target / (src.name or "input")
    if (src / "project.json").is_file():
        dest.mkdir()
        shutil.copyfile(src / "project.json", dest / "project.json")
        shutil.copytree(src / "data", dest / "data")
        (dest / ".source").write_text(str(src), encoding="utf-8")
        return dest
    shutil.copytree(src, dest, symlinks=True)
    return dest


def _refuse(out: Path, report: Dict[str, Any], refusal: Dict[str, str]) -> Dict[str, Any]:
    report["verdict"], report["refusals"] = "refused", [refusal]
    report["redacted"]["verdict"], report["redacted"]["refusals"] = "refused", [{"reason": refusal["reason"]}]
    return _write_report(out, report)


def _prepare_tree(path: Path, summary: Dict[str, Any], work: Path) -> Dict[str, Any]:
    """Put the snapshot's GEDCOM (and, for packages, its root folder) into work/. Returns {gedcom, root, workspace}."""
    kind = summary["input"]["kind"]
    if kind == "workspace":
        source = Path((path / ".source").read_text(encoding="utf-8")) if (path / ".source").is_file() else path
        return {"gedcom": None, "root": None, "workspace": path, "source": source}
    if kind == "gedcom":
        target = work / "input" / "tree.ged"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        return {"gedcom": target, "root": None, "workspace": None}
    reader = _package_reader()
    package = reader.open_package(str(path), str(work / "input"))
    return {"gedcom": Path(_attr(package, "gedcom_path")), "root": Path(_attr(package, "root")), "workspace": None,
            "package": package}


def _privacy(con: Any, restrictions_supported: bool) -> Dict[str, Any]:
    """Living and restricted counts. `restricted` is None when the importer cannot carry GEDCOM restrictions."""
    living = con.execute("SELECT COUNT(*) FROM person_computed WHERE is_living = 1").fetchone()[0]
    restricted = None
    if restrictions_supported:
        restricted = con.execute(
            "SELECT COUNT(*) FROM persons WHERE COALESCE(privacy, 'default') <> 'default'").fetchone()[0]
    return {"living": int(living), "restricted": restricted}


def _shared_clearance(renderer_report: Dict[str, Any]) -> Dict[str, Any]:
    """Clear an item for sharing only when its renderer states, in report version 1, a shared rendering whose
    privacy clearance ran and found nothing (`clearance == []`). The renderer raises SharedEditionBlocked instead of
    writing a file when clearance fails. Anything else fails closed: absent names are not proof of safety."""
    stated = (renderer_report.get("report_version") == 1 and renderer_report.get("audience") == "shared"
              and renderer_report.get("clearance") == [])
    if stated:
        return {"shared_clear": True, "audience": "shared", "clearance": "passed"}
    return {"shared_clear": False, "reason": "renderer_unverified"}


def chart_warning_codes(chart_report: Dict[str, Any]) -> List[str]:
    """Stable codes for the chart's warnings: its own `warning_codes` when it states them, else codes read from its
    wording, plus generations_limited when it drew fewer generations than both the request and the deepest side of
    the tree allow."""
    if chart_report.get("warning_codes") is not None:
        codes = [str(c) for c in chart_report["warning_codes"]]
    else:
        codes = [next((code for phrase, code in CHART_WARNINGS if phrase in str(note)), "chart_note")
                 for note in chart_report.get("warnings") or []]
    drawn, wanted = chart_report.get("generations"), chart_report.get("requested_generations")
    recorded = [v for side, v in (chart_report.get("recorded_generations") or {}).items()
                if side != "descendants" and isinstance(v, int)]
    if isinstance(drawn, int) and isinstance(wanted, int) and drawn < min([wanted] + ([max(recorded)] if recorded else [])):
        codes.append("generations_limited")
    return list(dict.fromkeys(codes))


def media_key(path: str) -> str:
    """A package path folded the way the package reader matches names (NFC, casefold)."""
    import unicodedata
    return unicodedata.normalize("NFC", path).casefold()


def gedcom_media_owners(raw: bytes, resolve: Any) -> Dict[str, set]:
    """Every person each linked media file belongs to, read from the original GEDCOM before any restriction or
    generation limit applies. The tree is decoded and parsed as the importer does, and every OBJE below an INDI or
    FAM record counts, at any depth, inline or as a pointer. A family's file belongs to both partners. `resolve`
    maps a FILE value to its package path (the package reader's resolve_path); keys are media_key(path)."""
    from .gedcom_fidelity import import_text, parse_lines

    def walk(node: Any) -> Iterable[Any]:
        todo = [node]
        while todo:
            current = todo.pop()
            yield current
            todo.extend(current.children)

    def files(node: Any) -> List[str]:
        return [d.value for d in walk(node) if d.tag == "FILE" and d.value]

    records = parse_lines(import_text(raw)[0]).records
    objects = {r.xref.strip("@"): files(r) for r in records if r.tag == "OBJE" and r.xref}
    owners: Dict[str, set] = {}
    for rec in records:
        if rec.tag not in ("INDI", "FAM") or not rec.xref:
            continue
        people = ({rec.xref.strip("@")} if rec.tag == "INDI" else
                  {c.value.strip("@") for c in rec.children if c.tag in ("HUSB", "WIFE") and c.value})
        for node in walk(rec):
            if node is rec or node.tag != "OBJE":
                continue
            for value in (objects.get(node.value.strip("@"), []) if node.pointer else files(node)):
                path = resolve(value)
                if path:
                    owners.setdefault(media_key(path), set()).update(people)
    return owners


def _media_arguments(manifest: Dict[str, Any], summary: Dict[str, Any], answers: Dict[str, str],
                     excluded: set, original_owners: Optional[Dict[str, set]] = None) -> Dict[str, Any]:
    """approved_media for permitted pictures the GEDCOM links (declared in publication.json, or permitted by the
    owner's answer), extra_media for permitted manifest-only pictures. A picture of anyone in `excluded` (restricted
    in the original tree, or cut by the generation limit) never reaches the importer, whatever its rights say."""
    links = [link for link in ((summary.get("fidelity") or {}).get("inventory") or {}).get("media_links", [])
             if link.get("outcome") == "present" and link.get("path")]
    owners: Dict[str, set] = {}
    for link in links:
        owners.setdefault(link["path"], set()).update(ref.strip("@") for ref in link.get("refs") or [])
    approved, extra = [], []
    permitted = {m["file"]: m for m in manifest.get("permitted") or []}
    for path in sorted(owners):
        if path not in permitted and answers.get(f"media:{path}") == "permit":
            permitted[path] = {"file": path, "caption": "", "kind": "photo"}
    for item in permitted.values():
        people = set(owners.get(item["file"], set())) | (original_owners or {}).get(media_key(item["file"]), set())
        if item.get("person"):
            people.add(item["person"].strip("@"))
        if people & excluded:
            continue
        entry = {"path": item["file"], "caption": item.get("caption", ""), "kind": item.get("kind", "photo"),
                 "rights": "permitted"}
        if item["file"] in owners:
            approved.append(entry)
        else:
            if item.get("person"):
                entry["person"] = item["person"]
            extra.append(entry)
    return {"approved_media": approved, "extra_media": extra}


def _apply_media_answers(manifest: Dict[str, Any], answers: Dict[str, str]) -> Dict[str, Any]:
    """The owner's answers on pictures override publication.json: "permit" makes a picture permitted, "leave_out"
    withholds it, and leaving the permitted pictures out withholds all of them."""
    if not manifest:
        return manifest
    out = json.loads(json.dumps(manifest))
    entries = {m["file"]: m for key in ("permitted", "review_required", "withheld") for m in out.get(key) or []}
    for file, entry in entries.items():
        choice = answers.get(f"media:{file}")
        if choice == "permit":
            entry["rights"] = "permitted"
        elif choice == "leave_out" or (answers.get("media:permitted") == "leave_out" and entry["rights"] == "permitted"):
            entry["rights"] = "withheld"
    for key in ("permitted", "review_required", "withheld"):
        out[key] = [e for e in entries.values() if e["rights"] == key]
    return out


def _linked_pictures(summary: Dict[str, Any]) -> List[str]:
    """Pictures the tree links to that are in the package."""
    return sorted({link["path"] for link in ((summary.get("fidelity") or {}).get("inventory") or {})
                   .get("media_links", []) if link.get("outcome") == "present" and link.get("path")})


def _needs_permission(manifest: Dict[str, Any], linked: List[str]) -> List[str]:
    declared = {m["file"] for key in ("permitted", "review_required", "withheld") for m in manifest.get(key) or []}
    return [m["file"] for m in manifest.get("review_required") or []] + [p for p in linked if p not in declared]


def pictures(summary: Dict[str, Any]) -> List[Dict[str, str]]:
    """Every picture of an inspected input that needs the owner's word, by file, with its rights before any answer:
    "permitted" (publication.json says so, `media:permitted` confirms them) or "review_required" (one
    `media:<file>` decision each). Pictures of restricted or left-out people are listed too, though no build prints
    them. File names can hold people's names: show them to the owner only."""
    manifest = summary.get("manifest") or {}
    rights = {m["file"]: "permitted" for m in manifest.get("permitted") or []}
    rights.update((file, "review_required") for file in _needs_permission(manifest, _linked_pictures(summary)))
    return [{"file": file, "rights": rights[file]} for file in sorted(rights)]


def _image_size(path: str) -> Optional[tuple]:
    """Pixel size from the image header, through the import layer (no decoder needed)."""
    from .gedcom_package import check_image
    info = check_image(path, profile="local")
    return (info["width"], info["height"]) if info.get("width") and info.get("height") else None


def _approved_photos(ws: Path, con: Any, manifest: Optional[Dict[str, Any]] = None) -> tuple:
    """Pictures the importer copied in with approved_for_book, minus any that show a withheld person, each with
    its placement from publication.json (matched by package path, never guessed). Returns (photos, left out)."""
    path = ws / "data" / "documents.json"
    if not path.is_file():
        return [], 0
    placements: Dict[str, Dict[str, Any]] = {}
    for n, chapter in enumerate((manifest or {}).get("chapters") or []):
        story = "data/story.md" if n == 0 else f"data/stories/{chapter['name']}.md"
        for spot in chapter.get("placements") or []:
            placements.setdefault(spot["file"], {"story": story, "section": spot["section"],
                                                 "paragraph": spot["paragraph"]})
    withheld = {row[0] for row in con.execute(
        "SELECT p.id FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id "
        "WHERE COALESCE(pc.is_living, 0) = 1 OR COALESCE(p.privacy, 'default') <> 'default'")}
    photos, hidden = [], 0
    for doc_id, doc in sorted(json.loads(path.read_text(encoding="utf-8")).items()):
        if not doc.get("approved_for_book"):
            continue
        files = sorted((ws / "documents").glob(f"{doc_id}.*"))
        if not files:
            continue
        if set(photo_people(doc)) & withheld:
            hidden += 1
            continue
        photo: Dict[str, Any] = {"path": str(files[0]), "caption": doc.get("caption") or "",
                                 "person_ids": photo_people(doc)}
        size = _image_size(str(files[0]))
        if size:
            photo["width_px"], photo["height_px"] = size
        photo.update(placements.get((doc.get("source") or {}).get("path"), {}))
        photos.append(photo)
    return photos, hidden


def _photo_facts(photos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Printed size and effective resolution of each picture, grouped as the book prints them."""
    from .export_book import photo_layout

    groups: Dict[Any, List[Dict[str, Any]]] = {}
    for n, p in enumerate(photos):
        key = (p.get("story"), p.get("section"), p.get("paragraph")) if p.get("story") else ("gallery", n)
        groups.setdefault(key, []).append(p)
    facts = []
    for group in groups.values():
        for p, size in zip(group, photo_layout(group)):
            placement = ({"section": p.get("section"), "paragraph": p.get("paragraph")} if p.get("story") else None)
            facts.append({"caption": p["caption"], "placement": placement, "width_px": p.get("width_px"),
                          "height_px": p.get("height_px"), **size})
    return facts


def _shared_photos(con: Any, ws: Path, edition: str, photos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pictures for the shared book: only those whose people the shared book itself prints, so ancestors it leaves
    out above restricted people cannot appear in a picture either."""
    import inspect
    from .book_model import build_book_model
    if not photos or "rendition" not in inspect.signature(build_book_model).parameters:
        return [p for p in photos if not p.get("person_ids")]
    model = build_book_model(con, str(ws), scope="family", edition=edition, rendition="shared")
    printed = {e.anchor_id[2:] for g in model.register_groups for e in g.entries if e.anchor_id.startswith("p-")}
    return [p for p in photos if set(p.get("person_ids") or []) <= printed]


def _shared_book(export_book: Any, con: Any, ws: Path, proof: Path, work: Path, edition: str,
                 photos: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Render the book a second time for other readers, when the exporter offers a shared rendition (privacy API
    version 1). Its PDFs go to proof/shared/ and its HTML and thumbnails to work/shared/, so a package can never pick
    up the proof's files. The book clears only on clearance "passed"; a refusal keeps it private with its problems."""
    import inspect

    result: Dict[str, Any] = {"item": {"shared_clear": False, "reason": "renderer_unverified"}, "files": [],
                              "decisions": [], "left_out_ancestors": None}
    if "rendition" not in inspect.signature(export_book).parameters:
        return result
    shared, scratch = proof / "shared", work / "shared"
    shared.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)
    try:
        exports = [export_book(con, str(ws), out_path=str(shared / f"book-{part}.pdf"), edition=edition,
                               cover=cover, rendition="shared", html_out=str(scratch / f"book-{part}.html"),
                               thumb_dir=str(scratch / "thumbs"), photos=photos if cover == "omit" else None)
                   for part, cover in (("interior", "omit"), ("cover", "only"))]
    except Exception as exc:  # SharedEditionBlocked from the privacy module, matched by name
        if type(exc).__name__ != "SharedEditionBlocked":
            raise
        shutil.rmtree(shared, ignore_errors=True)
        result["item"] = {"shared_clear": False, "reason": "shared_edition_blocked"}
        result["decisions"].append({"id": "book:shared", "kind": "shared_edition_blocked", "blocking": True,
                                    "problems": list(getattr(exc, "problems", []) or []),
                                    "message": "The book for other readers would give away something about a "
                                               "withheld person, so it was not made."})
        return result
    privacy = [e.get("privacy") or {} for e in exports]
    if all(p.get("version") == 1 and p.get("clearance") == "passed" for p in privacy):
        result["item"] = {"shared_clear": True, "rendition": "shared", "clearance": "passed"}
    result["files"] = [(shared / "book-interior.pdf", "shared_interior"), (shared / "book-cover.pdf", "shared_cover")]
    result["left_out_ancestors"] = privacy[0].get("left_out_ancestors")
    review_messages = {
        "stories": "Read the stories in the book yourself. The automatic check cannot judge free text.",
        "images": "Look at every picture in the book yourself. The automatic check cannot judge what a picture shows.",
    }
    for subject in privacy[0].get("needs_owner_review") or []:
        result["decisions"].append({"id": f"review:{subject}", "kind": "owner_review", "blocking": True,
                                    "subject": subject,
                                    "message": review_messages.get(subject, f"Check the {subject} in the book "
                                                                            "yourself before approving.")})
    return result


def _draw_couple_poster(con: Any, ws: Path, work: Path, out: Path, report: Dict[str, Any], partners: List[str],
                        language: str, size: str, style: str) -> Optional[Dict[str, Any]]:
    """Draw the couple's poster into out/proof and enter it in the report. Returns its clearance, or None when there
    is no poster; the report then says why."""
    from .pdf_facts import pdf_facts

    proof = out / "proof"
    from .charts import render_chart

    chart = _couple_chart()
    if chart is None or len(partners) != 2:
        report["layouts"].append({"id": "poster", "product": "poster", "available": False,
                                  "reason": "chart_unavailable" if chart is None else "no_couple_focus"})
    else:
        try:
            # The chart writes its HTML beside the PDF, and HTML can hold local paths: render in work/, keep the PDF.
            (work / "poster").mkdir(parents=True, exist_ok=True)
            pdf = str(work / "poster" / "poster.pdf")
            if style == "cards":
                chart_report = chart.render_couple_chart(con, str(ws), pdf, partners[0], partners[1],
                                                         layout=POSTER_SIZES[size], locale=language, audience="shared")
            else:
                chart_report = render_chart(con, str(ws), pdf, "couple", partners[0], partners[1],
                                            layout=POSTER_SIZES[size], variant=POSTER_STYLES[style], locale=language,
                                            audience="shared")
            if (work / "poster" / "poster.pdf").is_file():
                shutil.copyfile(work / "poster" / "poster.pdf", proof / "poster.pdf")
        except ValueError as exc:
            chart_report = {"unsupported": str(exc)}
        except Exception as exc:  # the chart's own exceptions, matched by name so neither module imports the other
            if type(exc).__name__ == "SharedEditionBlocked":
                chart_report = {"blocked": list(getattr(exc, "problems", []) or [])}
            elif type(exc).__name__ == "ChartDoesNotFit":
                chart_report = {"unsupported": str(exc)}
            else:
                raise
        if "blocked" in chart_report:
            report["layouts"].append({"id": "poster", "product": "poster", "available": False,
                                      "reason": "chart_blocked"})
            report["decisions"].append({"id": "poster:shared", "kind": "shared_edition_blocked", "blocking": True,
                                        "problems": chart_report["blocked"],
                                        "message": "The poster for sharing would give away something about a "
                                                   "withheld person, so it was not drawn."})
        elif chart_report.get("unsupported") or not (proof / "poster.pdf").exists():
            report["layouts"].append({"id": "poster", "product": "poster", "available": False,
                                      "reason": "chart_refused"})
            report["decisions"].append({"id": "poster", "kind": "chart_refused", "blocking": False,
                                        "message": chart_report.get("unsupported") or "The poster was not drawn."})
        else:
            facts = pdf_facts((proof / "poster.pdf").read_bytes()) or {}
            printed = chart_report.get("print") or {}
            layout = {"id": "poster", "product": "poster", "size": size, "style": style,
                      "trim_mm": printed.get("trim_mm") or facts.get("trim_mm"),
                      "bleed_mm": printed.get("bleed_mm", 0), "sheets": facts.get("pages", 1)}
            for key in ("generations", "requested_generations", "recorded_generations", "min_pt"):
                if chart_report.get(key) is not None:
                    layout[key] = chart_report[key]
            layout["warnings"] = chart_warning_codes(chart_report)
            layout["notes"] = list(dict.fromkeys(chart_report.get("warnings") or []))
            for n, note in enumerate(dict.fromkeys(chart_report.get("warnings") or [])):
                report["decisions"].append({"id": f"poster:note:{n}", "kind": "chart_note", "blocking": False,
                                            "message": note})
            if printed.get("trim_mm") and facts.get("trim_mm") and \
                    [round(v) for v in facts["trim_mm"]] != [round(v) for v in printed["trim_mm"]]:
                layout["warnings"].append("trim_box_mismatch")
                report["decisions"].append({
                    "id": "poster:trim", "kind": "trim_box_mismatch", "blocking": False, "blocks": ["print"],
                    "message": f"The poster file's trim box is {facts['trim_mm'][0]:g} x {facts['trim_mm'][1]:g} mm, but "
                               f"the chart reports {printed['trim_mm'][0]:g} x {printed['trim_mm'][1]:g} mm with "
                               f"{printed.get('bleed_mm', 0):g} mm bleed. It cannot go to a printer until they agree."})
            report["layouts"].append(layout)
            report["files"].append(_file_entry(out, proof / "poster.pdf", "poster"))
            return _shared_clearance(chart_report)
    return None


def build_proof(path: Any, out_dir: Any, settings: Optional[Dict[str, Any]] = None,
                answers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Build a private proof from a GEDCOM, package or workspace in out_dir/work, writing out_dir/proof/.
    `answers` ({decision id: choice}) replaces the answers saved in out_dir, so an owner can settle the pictures
    before the first build. Without it the saved answers stay."""
    settings = dict(settings or {})
    if settings.get("poster_size") not in (None, *POSTER_SIZES):
        raise ValueError(f"A poster is one of: {', '.join(POSTER_SIZES)}.")
    if settings.get("poster_style") not in (None, *POSTER_STYLES):
        raise ValueError(f"A couple poster is one of: {', '.join(POSTER_STYLES)}.")
    # Fonts are subset with a timestamp; a fixed one makes the same input give the same PDF bytes.
    previous_epoch = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ.setdefault("SOURCE_DATE_EPOCH", REPRODUCIBLE_EPOCH)
    try:
        return _build_proof(path, out_dir, settings, answers)
    finally:
        if previous_epoch is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)


def _build_proof(path: Any, out_dir: Any, settings: Dict[str, Any],
                 given: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    from .db import connect_db, sync_db
    from .export_book import export_book
    from .import_gedcom import import_gedcom_to_workspace
    from .pdf_facts import pdf_facts
    from .publication_select import filter_gedcom, select_people
    from .scaffold import init_workspace

    src, out = Path(path).resolve(), Path(out_dir).resolve()
    if not src.exists():
        return {**_base_report(_refused("unknown", "", _refusal(
            "input", "not_found", "The chosen file or folder does not exist."))), "written": False}

    # Never touch anything this command did not create, and never let the output overlap the input.
    output_problem = _check_output(src, out)
    if output_problem:
        return {**_base_report(_refused("unknown", "", output_problem)), "written": False}
    out.mkdir(parents=True, exist_ok=True)
    (out / MARKER).write_text("genealogy-engine publishing folder\n", encoding="utf-8")
    saved = load_publishing_settings(out)
    answers: Dict[str, str] = dict((saved.get("answers") if given is None else given) or {})
    saved.update({"format": SETTINGS_FORMAT, "version": 1, "input": str(src),
                  "settings": {k: v for k, v in settings.items()},
                  "publication_id": saved.get("publication_id") or hashlib.sha256(os.urandom(16)).hexdigest()[:12],
                  "answers": answers})
    saved.setdefault("edition_version", 0)
    # Before the new answers are saved: the approval and the proof belong to the old ones.
    (out / "approval.json").unlink(missing_ok=True)
    for name in ("proof", "work"):
        shutil.rmtree(out / name, ignore_errors=True)
    save_publishing_settings(out, saved)

    # Inspect and render one snapshot, so a file that changes meanwhile cannot slip past the checks.
    work = out / "work"
    snapshot = _snapshot(src, work / "snapshot")
    summary = inspect_input(snapshot, profile=settings.get("profile", "publication"))
    report = _base_report(summary)
    if summary["verdict"] == "refused":
        return _write_report(out, report)
    kind = summary["input"]["kind"]

    manifest = _apply_media_answers(summary.get("manifest") or {}, answers)
    if len(manifest.get("chapters") or []) > 1:
        return _refuse(out, report, _refusal(
            "chapters[1]", "chapters_unsupported",
            "This engine version can print one chapter. Keep one chapter in publication.json, or send the tree "
            "alone."))
    if kind == "workspace" and (settings.get("focus") or settings.get("generations")):
        return _refuse(out, report, _refusal(
            "settings", "setting_unsupported_for_workspace",
            "Focus and generations apply to GEDCOM and ZIP inputs in this engine version. Export the workspace "
            "with `export gedcom` to choose them."))
    focus = settings.get("focus") or summary.get("focus") or {}
    tree = _prepare_tree(snapshot, summary, work)
    ws = work / "ws"
    title = settings.get("title") or manifest.get("title")

    selection: Dict[str, Any] = {"partners": [], "anchor": None, "keep": None, "repeated_ancestors": []}
    if tree["gedcom"] is not None:
        language = settings.get("language") or manifest.get("language") or "en"
        from .gedcom_fidelity import import_text
        parsed = parse_gedcom(str(tree["gedcom"]))
        original_raw = tree["gedcom"].read_bytes()
        text = import_text(original_raw)[0]          # decoded as the importer decodes it, UTF-16 included
        restricted_ids = {pid for pid, ind in parsed["individuals"].items()
                          if (ind.get("privacy") or "default") != "default"}
        restricted_ids |= set(re.findall(r"^0 @([^@]+)@ INDI\b(?:(?!^0 ).)*?^1 RESN\b", text, re.M | re.S))
        if focus:
            selection = select_people(parsed, focus, settings.get("generations"))
            if selection["refusals"]:
                report["verdict"], report["refusals"] = "refused", selection["refusals"]
                return _write_report(out, report)
        if selection["keep"] is not None:
            if tree["root"] is not None:
                # The package is our own extracted copy: filter its tree in place so photo paths still resolve.
                tree["gedcom"].write_text(filter_gedcom(text, selection["keep"]), encoding="utf-8")
            else:
                filtered = work / "input" / "selected.ged"
                filtered.parent.mkdir(parents=True, exist_ok=True)
                filtered.write_text(filter_gedcom(text, selection["keep"]), encoding="utf-8")
                tree["gedcom"] = filtered
        init_workspace(str(ws), project_id="publication", name=title or "Family book", locale=language,
                       build_db=False, merge_drivers=False)
        media_args: Dict[str, Any] = {}
        source = tree["gedcom"]
        if tree["root"] is not None:
            # The importer reads the whole package and copies in only the pictures passed here.
            source = tree["root"]
            cut = set(parsed["individuals"]) - selection["keep"] if selection["keep"] is not None else set()
            reader, package = _package_reader(), tree["package"]
            original_owners = gedcom_media_owners(
                original_raw, lambda value: (reader.resolve_path(package, value, base="gedcom") or {}).get("path"))
            media_args = _media_arguments(manifest, summary, answers, restricted_ids | cut, original_owners)
        imported = import_gedcom_to_workspace(str(source), str(ws), root_person=selection["anchor"], **media_args)
        restrictions_supported = "restricted" in imported.get("counts", {})
        has_resn = bool(re.search(r"^1 RESN\b", text, re.M))
    else:
        ws.mkdir(parents=True)
        project = json.loads((tree["workspace"] / "project.json").read_text(encoding="utf-8"))
        language = settings.get("language") or project.get("locale") or "en"
        project["locale"] = language
        if title:
            project["name"] = title
        (ws / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        shutil.copytree(tree["workspace"] / "data", ws / "data")
        for media_dir in ("crops", "sources", "documents"):
            if (tree["source"] / media_dir).is_dir():
                (ws / media_dir).symlink_to((tree["source"] / media_dir).resolve(), target_is_directory=True)
        (ws / "work").mkdir()
        restrictions_supported, has_resn = True, False

    chapters = manifest.get("chapters") or []
    for n, chapter in enumerate(chapters):
        body = (tree["root"] / chapter["file"]).read_text(encoding="utf-8")
        target = ws / "data" / ("story.md" if n == 0 else f"stories/{chapter['name']}.md")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_chapter_markdown(chapter.get("title"), body), encoding="utf-8")

    db_path = str(work / "engine.sqlite")
    sync_db(str(ws), db_path=db_path, force=True)
    con = connect_db(db_path, read_only=True)
    try:
        photos, hidden_photos = _approved_photos(ws, con, manifest)
    finally:
        con.close()
    proof = out / "proof"
    proof.mkdir(parents=True, exist_ok=True)
    con = connect_db(db_path, read_only=True)
    try:
        edition = settings.get("edition", "general")
        exported = [
            export_book(con, str(ws), out_path=str(proof / "book-interior.pdf"), edition=edition, cover="omit",
                        html_out=str(work / "book-interior.html"), thumb_dir=str(work / "thumbs"), photos=photos),
            export_book(con, str(ws), out_path=str(proof / "book-cover.pdf"), edition=edition, cover="only",
                        html_out=str(work / "book-cover.html"), thumb_dir=str(work / "thumbs")),
        ]
        shared_photos = _shared_photos(con, ws, edition, photos)
        shared_book = _shared_book(export_book, con, ws, proof, work, edition, shared_photos)
        if shared_book["item"].get("shared_clear"):
            from .publication_package import prepare_reader
            shared_book["files"] += prepare_reader(out, con, ws, edition, shared_photos, selection["partners"])
        privacy = _privacy(con, restrictions_supported)
        kept_people = con.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
    finally:
        con.close()

    interior = pdf_facts((proof / "book-interior.pdf").read_bytes()) or {"pages": 0, "trim_mm": []}
    shared_pdf = proof / "shared" / "book-interior.pdf"
    shared = pdf_facts(shared_pdf.read_bytes()) if shared_pdf.is_file() else None
    facts = shared or interior          # a printer and a reader receive the shared book, so its pages are quoted
    report["layouts"].append({
        "id": "book", "product": "book", "trim_mm": facts["trim_mm"], "bleed_mm": 0,
        "volumes": [{"volume": 1, "interior_pages": facts["pages"],
                     "chapters": [c["name"] for c in chapters], "cover": "separate"}],
        "proof_interior_pages": interior["pages"],
    })
    report["files"] += [_file_entry(out, proof / "book-interior.pdf", "interior"),
                        _file_entry(out, proof / "book-cover.pdf", "cover")]
    items: Dict[str, Any] = {"book": shared_book["item"]}
    for path, role in shared_book["files"]:
        report["files"].append(_file_entry(out, path, role))
    report["decisions"].extend(shared_book["decisions"])

    partners = selection["partners"] or (focus.get("couple") or [])
    size, style = settings.get("poster_size") or "50x70", settings.get("poster_style") or "cards"
    con = connect_db(db_path, read_only=True)
    try:
        cleared = _draw_couple_poster(con, ws, work, out, report, partners, language, size, style)
    finally:
        con.close()
    if cleared is not None:
        items["poster"] = (cleared if restrictions_supported or not has_resn
                           else {"shared_clear": False, "reason": "restrictions_not_preserved"})

    report["privacy"] = dict(privacy, items=items)
    if shared_book.get("left_out_ancestors") is not None:
        report["privacy"]["left_out_ancestors"] = shared_book["left_out_ancestors"]
    if privacy["restricted"] is None and has_resn:
        report["decisions"].append({"id": "restrictions", "kind": "restrictions_not_enforced", "blocking": True,
                                    "message": "The tree marks some people as private, and this engine version cannot "
                                               "hide them yet. Do not approve this proof."})
    elif privacy["restricted"]:
        report["decisions"].append({"id": "restricted", "kind": "restricted_confirm", "blocking": True,
                                    "message": ("1 person is marked private and stays hidden."
                                                if privacy["restricted"] == 1 else
                                                f"{privacy['restricted']} people are marked private and stay hidden.")
                                               + " Confirm before approving."})
    warnings: List[str] = []
    for result in exported:
        for warning in result.get("privacy_warnings") or []:
            if warning not in warnings:
                warnings.append(warning)
    for n, warning in enumerate(warnings):
        report["decisions"].append({"id": f"privacy:{n}", "kind": "privacy_warning", "blocking": True,
                                    "message": warning})
    linked = _linked_pictures(summary)
    review = _needs_permission(manifest, linked)
    for rel in review:
        report["decisions"].append({"id": f"media:{rel}", "kind": "media_rights", "blocking": True, "file": rel,
                                    "message": "This picture has no recorded permission. Leave it out, or confirm "
                                               "you may reproduce it."})
    report["counts"]["photos_printed"] = len(photos)
    report["photos"] = _photo_facts(photos)
    for fact in report["photos"]:
        if fact["low_resolution"]:
            report["decisions"].append({
                "id": f"photo:{fact['caption']}", "kind": "low_resolution", "blocking": False,
                "message": f'"{fact["caption"]}" prints at {fact["effective_ppi"]} ppi, below the 200 ppi most printers '
                           "need. Use a larger scan if you have one."})
    if photos and not any(d["kind"] == "owner_review" and d.get("subject") == "images" for d in report["decisions"]):
        report["decisions"].append({"id": "review:images", "kind": "owner_review", "blocking": True,
                                    "subject": "images",
                                    "message": "Look at every picture in the book yourself. The automatic check "
                                               "cannot judge what a picture shows."})
    if hidden_photos:
        report["omissions"].append(f"{hidden_photos} picture{' shows' if hidden_photos == 1 else 's show'} someone "
                                   "who is hidden, so " + ("it was" if hidden_photos == 1 else "they were") + " left out.")
    accepted = len(set(linked) | {m["file"] for key in ("permitted", "review_required") for m in manifest.get(key) or []})
    if accepted and not photos and not hidden_photos:
        report["omissions"].append(f"{accepted} picture{'s' if accepted != 1 else ''} accepted, but none is printed "
                                   "until you confirm you may reproduce it.")
    # A picture the owner permitted by name needs no second word, and leaving the others out does not cover it.
    to_confirm = [m["file"] for m in manifest.get("permitted") or [] if answers.get(f"media:{m['file']}") != "permit"]
    if to_confirm:
        report["decisions"].append({"id": "media:permitted", "kind": "media_permission_confirm", "blocking": True,
                                    "files": to_confirm,
                                    "message": "Confirm you may reproduce this picture." if len(to_confirm) == 1
                                    else f"Confirm you may reproduce these {len(to_confirm)} pictures."})
    report["settings"] = {"title": title or "Family book", "focus": focus, "language": language,
                          "edition": settings.get("edition", "general"),
                          "profile": settings.get("profile", "publication"),
                          "poster_size": size, "poster_style": style,
                          "generations": settings.get("generations"), "anchor": selection["anchor"],
                          "partners": selection["partners"], "kept_people": int(kept_people),
                          "repeated_ancestors": selection["repeated_ancestors"]}
    for decision in report["decisions"]:
        choice = answers.get(decision["id"])
        if choice and choice in CHOICES.get(decision["kind"], ()):
            decision["answer"], decision["blocking"] = choice, False
    report["redacted"]["decisions"] = [{"kind": d["kind"], "blocking": d["blocking"]} for d in report["decisions"]]
    return _write_report(out, report)


def cleanup(out_dir: Any) -> None:
    """Remove the temporary workspace and input copies of a publishing folder. The proof and its report stay.
    Refuses (ValueError) a folder this command did not create."""
    out = Path(out_dir)
    if not (out / MARKER).is_file():
        raise ValueError(f"{out} is not a publishing folder made by `publish`; nothing was removed.")
    shutil.rmtree(out / "work", ignore_errors=True)


def print_summary(report: Dict[str, Any], out_dir: Any) -> None:
    """A short private summary for the terminal. Names stay in the proof; the summary lists counts and next steps."""
    out = Path(out_dir)
    if report["verdict"] == "refused":
        print("This input cannot be used yet:")
        for r in report["refusals"]:
            print(f"  {r['reason']}: {r['message']} ({r['field']})")
        return
    print(f"Private proof in {out / 'proof'} (only on this computer)")
    for layout in report["layouts"]:
        if layout["id"] == "book":
            vol = layout["volumes"][0]
            print(f"  Book: {vol['interior_pages']} interior pages, {layout['trim_mm'][0]:g} x {layout['trim_mm'][1]:g} mm,"
                  f" cover separate")
            print(f"    {out / 'proof' / 'book-interior.pdf'}")
        elif layout.get("available") is False:
            print(f"  Poster: not drawn ({layout['reason']})")
        else:
            print(f"  Poster: {layout['trim_mm'][0]:g} x {layout['trim_mm'][1]:g} mm, bleed {layout['bleed_mm']:g} mm")
    privacy = report["privacy"]
    restricted = "unknown" if privacy.get("restricted") is None else privacy["restricted"]
    print(f"  Hidden: {privacy.get('living', 0)} living, {restricted} restricted")
    for line in report["omissions"]:
        print(f"  Left out: {line}")
    for note in (d for d in report["decisions"] if not d["blocking"] and not d.get("answer")):
        print(f"  Note: {note['message']}")
    blocking = [d for d in report["decisions"] if d["blocking"]]
    if blocking:
        print(f"Before approving, {len(blocking)} decision{'s' if len(blocking) != 1 else ''}:")
        for d in blocking:
            print(f"  - {d['message']}")
    print(f"Full report: {out / 'proof' / 'report.json'}")
