"""Owner answers and approval of a publishing proof.

answer(out_dir, decision_id, choice)  records the owner's answer to one decision and rebuilds the proof
approve(out_dir, expected_hashes)     approves the exact shareable files the person was shown
approval_status(out_dir)              whether an approval still matches the files on disk

Approval never publishes or sends anything. It fixes the shared rendition's files by their SHA-256, so a package
can later prove it carries exactly what the owner approved. Any rebuild deletes the approval.
"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Dict

from .publication import CHOICES, _sha256, build_proof, load_publishing_settings, save_publishing_settings

APPROVAL_FORMAT = "genealogy-approval"


def _report(out: Path) -> Dict[str, Any]:
    return json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))


def answer(out_dir: Any, decision_id: str, choice: str) -> Dict[str, Any]:
    """Record an answer and rebuild. Raises ValueError for an unknown decision or a choice it does not allow."""
    out = Path(out_dir)
    report = _report(out)
    decision = next((d for d in report.get("decisions", []) if d["id"] == decision_id), None)
    if decision is None or decision["kind"] not in CHOICES:
        raise ValueError(f"There is no open decision {decision_id!r} that an answer can settle.")
    allowed = CHOICES[decision["kind"]]
    if choice not in allowed:
        raise ValueError(f"{decision_id!r} accepts only: {', '.join(allowed)}.")
    saved = load_publishing_settings(out)
    saved.setdefault("answers", {})[decision_id] = choice
    save_publishing_settings(out, saved)
    return build_proof(saved["input"], out, saved.get("settings") or {})


def shared_files(report: Dict[str, Any]) -> Dict[str, str]:
    """The files others may receive: the cleared shared book, and a poster that cleared with a matching trim box."""
    items = (report.get("privacy") or {}).get("items") or {}
    files: Dict[str, str] = {}
    if (items.get("book") or {}).get("shared_clear"):
        files.update({f["path"]: f["sha256"] for f in report.get("files", [])
                      if f["role"].startswith(("shared_", "reader_"))})
    poster_ok = (items.get("poster") or {}).get("shared_clear") and not any(
        d["kind"] == "trim_box_mismatch" for d in report.get("decisions", []))
    if poster_ok:
        files.update({f["path"]: f["sha256"] for f in report.get("files", []) if f["role"] == "poster"})
    return files


def approve(out_dir: Any, expected_hashes: Dict[str, str]) -> Dict[str, Any]:
    """Approve the shareable files, if no decision is open and they are exactly the ones the person was shown."""
    out = Path(out_dir)
    report = _report(out)
    if report.get("verdict") == "refused" or any(d["blocking"] for d in report.get("decisions", [])):
        return {"approved": False, "reason": "decisions_open"}
    files = shared_files(report)
    if not files:
        return {"approved": False, "reason": "nothing_shared"}
    current = {path: _sha256(out / path) for path in files}
    if current != files or dict(expected_hashes) != current:
        return {"approved": False, "reason": "files_changed"}
    saved = load_publishing_settings(out)
    saved["edition_version"] = int(saved.get("edition_version") or 0) + 1
    approval = {"format": APPROVAL_FORMAT, "version": 1, "rendition": "shared",
                "publication_id": saved["publication_id"], "edition_version": saved["edition_version"],
                "approved_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
                "files": current}
    (out / "approval.json").write_text(json.dumps(approval, indent=2), encoding="utf-8")
    save_publishing_settings(out, saved)
    return {"approved": True, **approval}


def approval_status(out_dir: Any) -> Dict[str, Any]:
    out = Path(out_dir)
    path = out / "approval.json"
    if not path.is_file():
        return {"valid": False, "reason": "not_approved"}
    approval = json.loads(path.read_text(encoding="utf-8"))
    for rel, sha in approval["files"].items():
        if not (out / rel).is_file() or _sha256(out / rel) != sha:
            return {"valid": False, "reason": "files_changed"}
    return {"valid": True, **approval}
