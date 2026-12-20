"""Who a publication is about: the focus, the numbering anchor and the generations kept.

A family focus keeps that exact family record. Its partners become Ahnentafel 2 and 3 because the book is anchored on
one of that family's own children; the chosen family is never swapped for another union of either partner. A family
with no child in the tree is refused with a correction, rather than guessed.

`generations` counts the focus couple (or the focus person) as generation 1. Their ancestors beyond that depth are
removed from the temporary copy of the tree. Children of a family focus stay. People kept keep every parent link
between them, so a child whose sibling is left out still has both parents.

Walking up the tree, a person reached again on the same line is a parentage cycle: the data says someone is their own
ancestor, and the build stops with a diagnostic. A person reached on two different lines is a repeated ancestor (for
example after a marriage between cousins); that is normal and is only reported.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set


def _refusal(field: str, reason: str, message: str) -> Dict[str, str]:
    return {"field": field, "reason": reason, "message": message}


def _parents(parsed: Dict[str, Any]) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for fam in parsed["families"].values():
        for child in fam.get("children", []):
            out.setdefault(child, []).extend(p for p in (fam.get("husb"), fam.get("wife")) if p)
    return out


def _has_death(ind: Dict[str, Any]) -> bool:
    return bool(ind.get("dead_flag")) or any(e.get("kind") == "death" for e in ind.get("events", []))


def select_people(parsed: Dict[str, Any], focus: Dict[str, str], generations: Optional[int] = None) -> Dict[str, Any]:
    """Resolve a focus against a parsed GEDCOM. Returns partners, anchor, keep (None = everyone), refusals."""
    indis, fams = parsed["individuals"], parsed["families"]
    result: Dict[str, Any] = {"partners": [], "anchor": None, "keep": None, "refusals": [], "repeated_ancestors": []}
    if "family" in focus:
        fid = focus["family"].strip("@")
        fam = fams.get(fid)
        if fam is None:
            result["refusals"].append(_refusal("focus", "focus_unknown", f"{focus['family']} is not a family in the tree."))
            return result
        result["partners"] = [p for p in (fam.get("husb"), fam.get("wife")) if p]
        children = [c for c in fam.get("children", []) if c in indis]
        if not children:
            result["refusals"].append(_refusal(
                "focus", "focus_family_childless",
                "This couple has no child in the tree, so the book cannot number both partners' ancestors. "
                "Choose one partner as the focus."))
            return result
        result["anchor"] = next((c for c in children if _has_death(indis[c])), children[0])
        starts, extra = list(result["partners"]), set(children)
    else:
        pid = focus.get("person", "").strip("@")
        if pid not in indis:
            result["refusals"].append(_refusal("focus", "focus_unknown", f"{focus.get('person')} is not a person in the tree."))
            return result
        result["anchor"] = pid
        starts, extra = [pid], set()

    parents = _parents(parsed)
    cycle = _find_cycle(starts, parents)
    if cycle:
        result["refusals"].append(_refusal(
            "tree", "parentage_cycle",
            "The tree records someone as their own ancestor: " + " → ".join(cycle) + ". Fix the parent links."))
        return result

    # Breadth first from the focus, so each ancestor is visited once, at its nearest generation.
    keep: Set[str] = set(starts) | extra
    depth: Dict[str, int] = {pid: 0 for pid in starts}
    queue = list(starts)
    repeated: Set[str] = set()
    reached_from: Dict[str, Set[str]] = {}
    while queue:
        pid = queue.pop(0)
        if generations is not None and depth[pid] + 1 >= generations:
            continue
        for parent in parents.get(pid, []):
            reached_from.setdefault(parent, set()).add(pid)
            if len(reached_from[parent]) > 1:
                repeated.add(parent)
            if parent not in depth:
                depth[parent] = depth[pid] + 1
                keep.add(parent)
                queue.append(parent)
    result["repeated_ancestors"] = sorted(repeated)
    if generations is not None:
        result["keep"] = keep
    return result


def _find_cycle(starts: List[str], parents: Dict[str, List[str]]) -> Optional[List[str]]:
    """Search the whole ancestry of `starts`, whatever the generation limit, for someone who is their own ancestor.
    Iterative depth-first search with three colours, so repeated ancestors cost nothing extra."""
    state: Dict[str, int] = {}   # 1 = on the current line, 2 = done
    for start in starts:
        if state.get(start):
            continue
        stack: List[tuple] = [(start, iter(parents.get(start, [])))]
        line = [start]
        state[start] = 1
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[node] = 2
                stack.pop()
                line.pop()
                continue
            if state.get(nxt) == 1:
                return line[line.index(nxt):] + [nxt]
            if not state.get(nxt):
                state[nxt] = 1
                line.append(nxt)
                stack.append((nxt, iter(parents.get(nxt, []))))
    return None


_RECORD = re.compile(r"^0 @([^@]+)@ (INDI|FAM)\b")
_POINTER = re.compile(r"^1 (FAMC|FAMS|HUSB|WIFE|CHIL) @([^@]+)@\s*$")


def filter_gedcom(text: str, keep: Set[str]) -> str:
    """Remove people not in `keep`, the links to them, and families left without a partner, from GEDCOM text."""
    lines = text.splitlines()
    records: List[List[str]] = []
    for line in lines:
        if line.startswith("0 ") or not records:
            records.append([line])
        else:
            records[-1].append(line)
    fam_members: Dict[str, Set[str]] = {}
    for record in records:
        head = _RECORD.match(record[0])
        if head and head.group(2) == "FAM":
            fam_members[head.group(1)] = {m.group(2) for m in map(_POINTER.match, record[1:])
                                          if m and m.group(1) in ("HUSB", "WIFE")} & keep
    live_fams = {fid for fid, partners in fam_members.items() if partners}   # a family without a kept partner links nobody
    out: List[str] = []
    for record in records:
        head = _RECORD.match(record[0])
        if head and head.group(2) == "INDI" and head.group(1) not in keep:
            continue
        if head and head.group(2) == "FAM" and head.group(1) not in live_fams:
            continue
        body = [record[0]]
        skip_level: Optional[int] = None
        for line in record[1:]:
            level = int(line.split(" ", 1)[0]) if line[:1].isdigit() else 99
            if skip_level is not None and level > skip_level:
                continue
            skip_level = None
            pointer = _POINTER.match(line)
            if pointer:
                target = pointer.group(2)
                dropped = (target not in keep) if pointer.group(1) in ("HUSB", "WIFE", "CHIL") else (target not in live_fams)
                if dropped:
                    skip_level = level
                    continue
            body.append(line)
        out.extend(body)
    return "\n".join(out) + "\n"
