"""Owner answers and approval of a publishing proof.

answer(out_dir, decision_id, choice)  records the owner's answer to one decision
answer_all(out_dir, answers)          records several; the proof is rebuilt only when a picture answer changes it
approve(out_dir, expected_hashes)     approves the exact shareable files the person was shown
approval_status(out_dir)              whether an approval still matches the files on disk

Approval never publishes or sends anything. It fixes the shared rendition's files by their SHA-256, so a package
can later prove it carries exactly what the owner approved. Any rebuild deletes the approval.
"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Dict, Optional

from .publication import CHOICES, _sha256, build_proof, load_publishing_settings, save_publishing_settings, _write_report

APPROVAL_FORMAT = "genealogy-approval"
PICTURE_KINDS = ("media_rights", "media_permission_confirm")
# Pictures publication.json permits are printed until the owner leaves them out.
_DEFAULTS = {"media_permission_confirm": "confirm"}


def _report(out: Path) -> Dict[str, Any]:
    return json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))


def answer(out_dir: Any, decision_id: str, choice: str) -> Dict[str, Any]:
    """Record one answer. Raises ValueError for an unknown decision or a choice it does not allow."""
    return answer_all(out_dir, {decision_id: choice})


def answer_all(out_dir: Any, answers: Dict[str, str]) -> Dict[str, Any]:
    """Record several answers, or none of them when one is not allowed (ValueError). Only pictures change what the
    book prints: a new picture answer rebuilds the proof, and reopens the check of its pictures when others are
    printed than before. Any other answer is recorded in the report, and the files stay as the owner saw them."""
    out = Path(out_dir)
    report = _report(out)
    decisions = {d["id"]: d for d in report.get("decisions", [])}
    for decision_id, choice in answers.items():
        decision = decisions.get(decision_id)
        if decision is None or decision["kind"] not in CHOICES:
            raise ValueError(f"There is no open decision {decision_id!r} that an answer can settle.")
        allowed = CHOICES[decision["kind"]]
        if choice not in allowed:
            raise ValueError(f"{decision_id!r} accepts only: {', '.join(allowed)}.")
    saved = load_publishing_settings(out)
    after = {**(saved.get("answers") or {}), **answers}
    # What the current proof was built with, as its report says: a build that never ran leaves no trace there.
    pictures = [(d.get("answer") or _DEFAULTS.get(d["kind"]), answers[i])
                for i, d in decisions.items() if i in answers and d["kind"] in PICTURE_KINDS]
    if any(_printed(old) != _printed(new) for old, new in pictures):
        after.pop("review:images", None)
    if any(old != new for old, new in pictures):
        return build_proof(saved["input"], out, saved.get("settings") or {}, answers=after)
    saved["answers"] = after
    save_publishing_settings(out, saved)
    for decision_id, choice in answers.items():
        decisions[decision_id].update(answer=choice, blocking=False)
    report["redacted"]["decisions"] = [{"kind": d["kind"], "blocking": d["blocking"]} for d in report["decisions"]]
    return _write_report(out, report)


def _printed(choice: Optional[str]) -> bool:
    return choice in ("permit", "confirm")


def shared_files(report: Dict[str, Any]) -> Dict[str, str]:
    """The files others may receive: the cleared shared book, and each poster that cleared with a matching trim box.
    The list of who is who goes with its poster."""
    items = (report.get("privacy") or {}).get("items") or {}
    files: Dict[str, str] = {}
    if (items.get("book") or {}).get("shared_clear"):
        files.update({f["path"]: f["sha256"] for f in report.get("files", [])
                      if f["role"].startswith(("shared_", "reader_"))})
    mismatched = {d["id"] for d in report.get("decisions", []) if d["kind"] == "trim_box_mismatch"}
    for item, roles in (("poster", ("poster",)), ("name-poster", ("name_poster", "name_list"))):
        if (items.get(item) or {}).get("shared_clear") and f"{item}:trim" not in mismatched:
            files.update({f["path"]: f["sha256"] for f in report.get("files", []) if f["role"] in roles})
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
