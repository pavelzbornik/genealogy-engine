"""Git merge drivers for workspace data: JSON maps, append-only JSONL logs and news.md.

Several research threads push to the same workspace branch. Git's line merge either
conflicts on every concurrent shard edit or, with `--union`, can drop or duplicate news
entries. These drivers merge by structure instead, and stop with a clear error whenever
both sides changed the same thing differently. They never pick a side silently.

Git calls a driver as `<command> %O %A %B %P` (base, ours, theirs, path). The driver writes
the result to %A and exits 0, or leaves conflict markers in %A and exits 1.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .interpreter import launch_command, require_repository_top

ABSENT = object()

DRIVERS: Dict[str, str] = {
    "json": "genealogy-engine key-wise merge for JSON maps",
    "jsonl": "genealogy-engine append-by-id merge for JSONL logs",
    "news": "genealogy-engine entry-wise merge for news.md",
}

ATTRIBUTE_LINES: Tuple[str, ...] = (
    "project.json merge=genealogy-json",
    "data/**/*.json merge=genealogy-json",
    "data/**/*.jsonl merge=genealogy-jsonl",
    "data/news.md merge=genealogy-news",
    "data/novinky.md merge=genealogy-news",
)


class MergeConflict(Exception):
    """Both sides changed the same key, row or entry differently."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


# ---- JSON ----

def _detect_indent(text: str) -> Optional[int]:
    lines = text.splitlines()
    if len(lines) < 2:
        return None
    return len(lines[1]) - len(lines[1].lstrip(" ")) or None


def _load_json(text: str, side: str) -> Any:
    if not text.strip():
        return ABSENT
    try:
        return json.loads(text.lstrip("﻿"))
    except ValueError as exc:
        raise MergeConflict([f"{side} is not valid JSON ({exc})"]) from None


def _same(a: Any, b: Any) -> bool:
    """JSON equality: unlike Python's `==`, false is not 0 and true is not 1."""
    if a is ABSENT or b is ABSENT:
        return a is b
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _is_id_list(value: Any) -> bool:
    if not isinstance(value, list):
        return False
    ids = [item.get("id") for item in value if isinstance(item, dict)]
    return len(ids) == len(value) and all(isinstance(i, str) for i in ids) and len(set(ids)) == len(ids)


def _merge_id_list(base: list, ours: list, theirs: list, path: str, problems: List[str]) -> list:
    by_id = [{item["id"]: item for item in side} for side in (base, ours, theirs)]
    merged: Dict[str, Any] = {}
    order = [item["id"] for item in ours] + [item["id"] for item in theirs if item["id"] not in by_id[1]]
    order += [i for i in by_id[0] if i not in order]
    for item_id in order:
        value = _merge_value(*(side.get(item_id, ABSENT) for side in by_id), f"{path}[id={item_id}]", problems)
        if value is not ABSENT:
            merged[item_id] = value
    return list(merged.values())


def _merge_value(base: Any, ours: Any, theirs: Any, path: str, problems: List[str]) -> Any:
    if _same(ours, theirs):
        return ours
    if _same(ours, base):
        return theirs
    if _same(theirs, base):
        return ours
    if all(isinstance(v, dict) for v in (base, ours, theirs)):
        return _merge_dict(base, ours, theirs, path, problems)
    if all(_is_id_list(v) for v in (base, ours, theirs)):
        return _merge_id_list(base, ours, theirs, path, problems)
    problems.append(f"both sides changed {path or 'the whole file'}")
    return ours


def _merge_dict(base: dict, ours: dict, theirs: dict, path: str, problems: List[str]) -> dict:
    merged: Dict[str, Any] = {}
    keys = list(ours) + [k for k in theirs if k not in ours] + [k for k in base if k not in ours and k not in theirs]
    for key in keys:
        sub = f"{path}.{key}" if path else str(key)
        value = _merge_value(base.get(key, ABSENT), ours.get(key, ABSENT), theirs.get(key, ABSENT), sub, problems)
        if value is not ABSENT:
            merged[key] = value
    return merged


def merge_json(base_text: str, ours_text: str, theirs_text: str) -> str:
    """Three-way merge of a JSON document by key (objects) or by `id` (lists of objects)."""
    base, ours, theirs = (_load_json(t, s) for t, s in ((base_text, "base"), (ours_text, "ours"), (theirs_text, "theirs")))
    if base is ABSENT:
        if isinstance(ours, dict) and isinstance(theirs, dict):
            base = {}
        elif isinstance(ours, list) and isinstance(theirs, list):
            base = []
    problems: List[str] = []
    merged = _merge_value(base, ours, theirs, "", problems)
    if problems:
        raise MergeConflict(problems)
    if merged is ABSENT:
        return ""
    model = ours_text if ours is not ABSENT else theirs_text
    indent = _detect_indent(model)
    sort_keys = False
    try:
        sort_keys = model.strip() == json.dumps(json.loads(model), ensure_ascii=False, indent=indent, sort_keys=True)
    except ValueError:
        pass
    return json.dumps(merged, ensure_ascii=False, indent=indent, sort_keys=sort_keys) + "\n"


# ---- JSONL ----

def _jsonl_rows(text: str, side: str) -> List[Tuple[str, Any, str]]:
    rows = []
    for n, line in enumerate(text.lstrip("﻿").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            raise MergeConflict([f"{side} line {n} is not valid JSON"]) from None
        row_id = obj.get("id") if isinstance(obj, dict) else None
        rows.append((row_id if isinstance(row_id, str) else f"<line {line.strip()}>", obj, line.rstrip("\r")))
    return rows


def merge_jsonl(base_text: str, ours_text: str, theirs_text: str) -> str:
    """Append-only merge: keep every row of ours, then append rows theirs added.

    Refuses when either side changed or removed an existing row, or when both sides added
    the same id with different content.
    """
    base, ours, theirs = (_jsonl_rows(t, s) for t, s in ((base_text, "base"), (ours_text, "ours"), (theirs_text, "theirs")))
    problems: List[str] = []
    base_ids = {row_id: obj for row_id, obj, _ in base}
    added: Dict[str, Dict[str, Any]] = {}
    for side, rows in (("ours", ours), ("theirs", theirs)):
        seen: Dict[str, Any] = {}
        for row_id, obj, _ in rows:
            if row_id in seen:
                problems.append(f"{side} has duplicate id {row_id}")
            seen[row_id] = obj
        for row_id, obj in base_ids.items():
            if row_id not in seen:
                problems.append(f"{side} removed existing row {row_id}")
            elif not _same(seen[row_id], obj):
                problems.append(f"{side} rewrote existing row {row_id}")
        added[side] = {k: v for k, v in seen.items() if k not in base_ids}
    for row_id, obj in added["theirs"].items():
        if row_id in added["ours"] and not _same(added["ours"][row_id], obj):
            problems.append(f"both sides added id {row_id} with different content")
    if problems:
        raise MergeConflict(problems)
    out = [line for _, _, line in ours]
    out += [line for row_id, _, line in theirs if row_id in added["theirs"] and row_id not in added["ours"]]
    return "".join(line + "\n" for line in out)


# ---- news.md ----

_BULLET_RE = re.compile(r"^\s{0,3}(?:[-*+]|\d+[.)])\s")


def _tokens(lines: List[str]) -> List[str]:
    """Split a section body into entries: a bullet with its continuation lines, a paragraph, or a blank line."""
    out: List[str] = []
    open_entry = False
    for line in lines:
        if not line.strip():
            out.append("")
            open_entry = False
        elif _BULLET_RE.match(line) or not open_entry:
            out.append(line)
            open_entry = True
        else:
            out[-1] += "\n" + line
    return out


def _parse_news(text: str) -> Tuple[List[str], List[Tuple[Tuple[str, int], List[str]]]]:
    text = text.replace("\r\n", "\n")
    lines = text[:-1].split("\n") if text.endswith("\n") else (text.split("\n") if text else [])
    preamble: List[str] = []
    sections: List[Tuple[Tuple[str, int], List[str]]] = []
    seen: Dict[str, int] = {}
    body: List[str] = []
    for line in lines:
        if line.startswith("## "):
            if sections:
                sections[-1] = (sections[-1][0], _tokens(body))
            else:
                preamble = list(body)
            key = line.rstrip()
            seen[key] = seen.get(key, 0) + 1
            sections.append(((key, seen[key]), []))
            body = []
        else:
            body.append(line)
    if sections:
        sections[-1] = (sections[-1][0], _tokens(body))
    else:
        preamble = list(body)
    return preamble, sections


def _matches(base: Sequence[Any], side: Sequence[Any]) -> Dict[int, int]:
    found: Dict[int, int] = {}
    for block in difflib.SequenceMatcher(None, base, side, autojunk=False).get_matching_blocks():
        for i in range(block.size):
            found[block.a + i] = block.b + i
    return found


def _weave(base: list, changed: list, inserted: list) -> Optional[list]:
    """`inserted` kept `base` intact and only added items around it: add them to `changed`."""
    pos = 0
    hits: List[int] = []
    for item in base:
        while pos < len(inserted) and inserted[pos] != item:
            pos += 1
        if pos == len(inserted):
            return None
        hits.append(pos)
        pos += 1
    if hits != list(range(hits[0], hits[-1] + 1)):
        return None
    return inserted[:hits[0]] + changed + inserted[hits[-1] + 1:]


def _concat(ours: list, theirs: list) -> list:
    """Both sides only inserted at the same place: keep ours, then theirs' new items."""
    core = list(ours)
    tail: List[str] = []
    while core and core[-1] == "":
        tail.append(core.pop())
    already = Counter(ours)
    extra = []
    for x in theirs:
        if x and already[x]:
            already[x] -= 1
        else:
            extra.append(x)
    while extra and extra[0] == "":
        extra.pop(0)
    while extra and extra[-1] == "":
        extra.pop()
    return core + extra + tail


def _merge_seq(base: list, ours: list, theirs: list, where: str, problems: List[str]) -> list:
    ma, mb = _matches(base, ours), _matches(base, theirs)
    out: List[Any] = []
    i = j = k = 0

    def chunk(bc: list, ac: list, tc: list) -> None:
        if ac == bc:
            out.extend(tc)
        elif tc == bc or ac == tc:
            out.extend(ac)
        elif not bc:
            out.extend(_concat(ac, tc))
        else:
            woven = _weave(bc, ac, tc)
            if woven is None:
                woven = _weave(bc, tc, ac)
            if woven is None:
                first = next((x for x in bc if x), "")
                problems.append(f"both sides changed {where}: {first.splitlines()[0][:70] if first else '(blank)'}")
                out.extend(ac)
            else:
                out.extend(woven)

    for o in sorted(ma):
        if o < i or o not in mb or ma[o] < j or mb[o] < k:
            continue
        chunk(base[i:o], ours[j:ma[o]], theirs[k:mb[o]])
        out.append(base[o])
        i, j, k = o + 1, ma[o] + 1, mb[o] + 1
    chunk(base[i:], ours[j:], theirs[k:])
    return out


def merge_news(base_text: str, ours_text: str, theirs_text: str) -> str:
    """Entry-wise merge of a dated news file (`## <date>` sections of bullet entries)."""
    if ours_text == theirs_text or theirs_text == base_text:
        return ours_text
    if ours_text == base_text:
        return theirs_text
    (bp, bs), (op, os_), (tp, ts) = (_parse_news(t) for t in (base_text, ours_text, theirs_text))
    problems: List[str] = []
    for label, sections in (("base", bs), ("ours", os_), ("theirs", ts)):
        for (heading, n) in (key for key, _ in sections):
            if n == 2:
                problems.append(f"heading {heading!r} appears more than once in {label}; merge this file by hand")
    if problems:
        raise MergeConflict(problems)
    preamble = _merge_seq(bp, op, tp, "the introduction", problems)
    bmap, omap, tmap = dict(bs), dict(os_), dict(ts)
    order = _merge_seq([k for k, _ in bs], [k for k, _ in os_], [k for k, _ in ts], "the section order", problems)
    for key in bmap:
        for side, other in ((omap, tmap), (tmap, omap)):
            if key not in side and key in other and other[key] != bmap[key]:
                problems.append(f"one side removed section {key[0]!r} that the other side changed")
    lines = list(preamble)
    for key in dict.fromkeys(order):
        body = _merge_seq(bmap.get(key, []), omap.get(key, []), tmap.get(key, []), f"section {key[0]!r}", problems)
        lines.append(key[0])
        lines.extend(body)
    if problems:
        raise MergeConflict(problems)
    return "\n".join(lines) + "\n" if lines else ""


# ---- driver entry point ----

MERGERS = {"json": merge_json, "jsonl": merge_jsonl, "news": merge_news}


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def run_driver(kind: str, base_path: str, ours_path: str, theirs_path: str, rel_path: str = "") -> int:
    """Merge the three versions into `ours_path`. Return 0 on success, 1 on conflict."""
    label = rel_path or ours_path
    texts = [_read(p) for p in (base_path, ours_path, theirs_path)]
    try:
        merged = MERGERS[kind](*texts)
    except (MergeConflict, UnicodeDecodeError) as exc:
        problems = exc.problems if isinstance(exc, MergeConflict) else [f"cannot decode as UTF-8 ({exc})"]
        print(f"genealogy merge driver ({kind}): CONFLICT in {label}", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("  Nothing was resolved automatically. Edit the file, keep the right version, then `git add` it.",
              file=sys.stderr)
        _leave_markers(base_path, ours_path, theirs_path)
        return 1
    _write(ours_path, merged)
    return 0


def _leave_markers(base_path: str, ours_path: str, theirs_path: str) -> None:
    try:
        res = subprocess.run(
            ["git", "merge-file", "-p", "-L", "ours", "-L", "base", "-L", "theirs", ours_path, base_path, theirs_path],
            capture_output=True,
        )
    except OSError:
        return
    if res.stdout:
        with open(ours_path, "wb") as f:
            f.write(res.stdout)


# ---- installation ----

def _git(root: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)


# Git runs the command in a shell, so this part works even when the engine can't start. The driver itself exits with 0,
# or with DRIVER_CONFLICT when it met a conflict and said so. Anything else means that it did not run: Git would then
# leave the file with only our side in it. Git puts temporary names for %O, %A and %B and a quoted path for %P.
DRIVER_CONFLICT = 3
_FALLBACK = (
    "; r=$?; [ $r -eq 0 ] && exit 0; [ $r -eq 3 ] && exit 1; "
    # 1 comes from a crash, or from an older engine that has written its own markers.
    "m=1; [ $r -eq 1 ] && grep -q '^<<<<<<< ' %A && grep -q '^>>>>>>> ' %A || { git merge-file -L ours -L base -L theirs %A %O %B; m=$?; }; "
    "[ $m -eq 0 ] && { echo '<<<<<<< genealogy-engine: the merge driver did not run; check this file and delete this line'; "
    "cat %A; } > %A.new && mv %A.new %A; "
    "echo 'genealogy-engine: the merge driver did not run for' %P >&2; "
    "if [ $m -gt 127 ]; then echo '  The file holds only one side, because Git could not merge it either.' >&2; "
    "else echo '  The file holds both sides, unchecked. Do not add it as it is.' >&2; fi; "
    "echo '  Run git rebase --abort (or git merge --abort), then merge-driver install with the Python of the system,"
    " and try again.' >&2; exit 1"
)


def driver_command(kind: str, root: str) -> str:
    """Shell command Git runs for a driver; uses a Python that stays and this engine checkout."""
    registered = _git(root, "config", "--get", f"merge.genealogy-{kind}.driver").stdout.strip()
    return f"{launch_command(root, registered)} merge-driver {kind} %O %A %B %P{_FALLBACK}"


def install_merge_drivers(root: str, subfolder: bool = False) -> Dict[str, Any]:
    """Add the merge attributes to `.gitattributes` and register the drivers in `.git/config`."""
    root = os.path.abspath(root)
    require_repository_top(root, "merge-driver install", subfolder)
    commands = {kind: driver_command(kind, root) for kind in DRIVERS}   # refuses before anything is written
    attrs_path = os.path.join(root, ".gitattributes")
    existing = _read(attrs_path)
    present = {line.strip() for line in existing.splitlines()}
    added = [line for line in ATTRIBUTE_LINES if line not in present]
    if added:
        prefix = existing if not existing or existing.endswith("\n") else existing + "\n"
        _write(attrs_path, prefix + "".join(line + "\n" for line in added))

    result: Dict[str, Any] = {"gitattributes": attrs_path, "gitattributes_added": added}
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree").stdout.strip() == "true"
    except OSError:
        inside = False
    if not inside:
        result["git_config"] = "skipped: not a git repository; run `merge-driver install` after `git init`"
        return result
    drivers = {}
    for kind, name in DRIVERS.items():
        command = commands[kind]
        for key, value in (("name", name), ("driver", command)):
            proc = _git(root, "config", "--local", f"merge.genealogy-{kind}.{key}", value)
            if proc.returncode:
                raise RuntimeError(f"git config failed: {proc.stderr.strip()}")
        drivers[f"genealogy-{kind}"] = command
    result["git_config"] = "registered"
    result["drivers"] = drivers
    return result
