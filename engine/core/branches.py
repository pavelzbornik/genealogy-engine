"""Family branches derived from the relationships.

For each lineage every person who bears the surname gets exactly one place: on the direct line, in a side branch, in
a family without a link to the line, or among the rest. The website, the printed chart and the book read the same
result, so their counts cannot drift apart. `data/branches.json` only adds what a person writes: names, texts, slugs.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median
from typing import AbstractSet, Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .calendars import fold_ascii

GENERATION = 30         # years between a parent and a child, for estimated years only
UNLINKED_MIN = 15       # an unlinked family from this size gets its own tree and page
SHOW_SINGLE_MIN = 15    # one side branch alone shows the section from this size

_ROLE_ORDER = {"father": 0, "mother": 1}


def fold(value: Any) -> str:
    return fold_ascii(str(value or "")).lower().strip()


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    surname: str
    maiden: str = ""
    sex: str = "U"
    year: Optional[int] = None
    slug: str = ""
    place: str = ""
    living: bool = False
    restricted: bool = False
    hidden_events: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class Link:
    id: str
    parent: str
    child: str
    role: str
    confidence: str


@dataclass
class Inputs:
    lineages: List[Dict[str, Any]]
    people: Mapping[str, Person]
    links: Sequence[Link]
    by_kekule: Mapping[int, str]
    entries: List[Dict[str, Any]] = field(default_factory=list)
    surnames: Mapping[str, Dict[str, Any]] = field(default_factory=dict)
    couples: Sequence[Tuple[str, str]] = ()
    skipped: Sequence[Tuple[str, str, str, str, str]] = ()   # (id, from, to, kind, status) of ignored relationships


@dataclass
class Member:
    id: str
    parent: Optional[str]
    part: str = "rest"              # line, side, twig, unlinked, rest
    branch: str = ""
    prob: bool = False              # the link to `parent` is only probable
    year: int = 0
    estimated: bool = False


@dataclass
class Branch:
    slug: str
    kind: str                       # side, unlinked, part
    root: str
    attach: Optional[str]           # the person on the line a side branch leaves
    people: int
    probable: bool = False
    year_from: Optional[int] = None
    year_to: Optional[int] = None
    name: str = ""
    auto_name: bool = True
    entry: Optional[str] = None
    parent_slug: str = ""           # the branch a part belongs to
    married_in: List[str] = field(default_factory=list)   # entries of in-law families, linked from this page


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    ids: Tuple[str, ...] = ()


@dataclass
class LineageBranches:
    slug: str
    line: List[str]
    members: Dict[str, Member]
    branches: List[Branch]
    children: Dict[str, List[str]]
    problems: List[Problem] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.members)

    @property
    def shown(self) -> bool:
        side = [b for b in self.branches if b.kind == "side"]
        return len(side) >= 2 or any(b.people >= SHOW_SINGLE_MIN for b in side) or any(
            b.kind == "unlinked" and b.people >= UNLINKED_MIN for b in self.branches)

    def branch(self, root: str) -> Branch:
        return next(b for b in self.branches if b.root == root)

    def subtree(self, root: str) -> List[str]:
        out, stack = [], [root]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(reversed(self.children.get(cur, ())))
        return out


def surname_forms(line: Mapping[str, Any], data: Mapping[str, Any], root: Optional[Person]) -> Set[str]:
    """The folded spellings of a lineage's surname: `surnames.json`, the lineage's `forms`, else the root person's."""
    names = data.get("names") or (data.get("stats") or {}).get("by_name") or []
    forms = list(names) + list(line.get("forms") or [])
    if not forms:
        forms = [root.maiden or root.surname] if root else [line["slug"]]
    return {fold(name) for name in forms if name}


def is_bearer(person: Person, forms: AbstractSet[str]) -> bool:
    """True when the person was born with the name. A name taken by marriage does not count."""
    return fold(person.maiden or person.surname).removesuffix(" (?)") in forms


def _anchor(line: Mapping[str, Any], inputs: Inputs) -> Tuple[int, Optional[str]]:
    pid = line.get("anchor_person_id")
    if pid in inputs.people:
        ks = [k for k, p in inputs.by_kekule.items() if p == pid]
        return (min(ks) if ks else 0), pid
    k = int(line.get("legacy_k") or line.get("root_kekule") or 0)
    return k, inputs.by_kekule.get(k)


def _estimate_years(members: Dict[str, Member], children: Mapping[str, List[str]], known: Mapping[str, int],
                    order: Sequence[str]) -> None:
    """Fill in a year for everyone: known, else parent plus 30, else oldest child minus 30, else the median."""
    years = dict(known)

    def down() -> None:
        for pid in order:
            parent = members[pid].parent
            if pid not in years and parent in years:
                years[pid] = years[parent] + GENERATION

    down()
    for pid in reversed(order):
        if pid not in years:
            below = [years[c] for c in children.get(pid, ()) if c in years]
            if below:
                years[pid] = min(below) - GENERATION
    down()
    everyone = int(median(known.values())) if known else 1800
    for pid in order:
        m = members[pid]
        m.year = years.get(pid, everyone)
        m.estimated = pid not in known


def derive(inputs: Inputs, exclude: Iterable[str] = (), hide_year: Iterable[str] = ()) -> Dict[str, LineageBranches]:
    """Branches of every lineage. `exclude` leaves people and all their descendants out of everything; `hide_year`
    places people at an estimate made without their own year."""
    kids: Dict[str, Set[str]] = defaultdict(set)
    for link in inputs.links:
        kids[link.parent].add(link.child)
    gone: Set[str] = set()
    stack = [p for p in exclude]
    while stack:
        cur = stack.pop()
        if cur not in gone:
            gone.add(cur)
            stack.extend(kids.get(cur, ()))
    hidden = set(hide_year)
    return {line["slug"]: _derive_line(line, inputs, gone, hidden) for line in inputs.lineages if line.get("slug")}


def _derive_line(line: Mapping[str, Any], inputs: Inputs, gone: Set[str], hidden: Set[str]) -> LineageBranches:
    people = inputs.people
    anchor_k, anchor = _anchor(line, inputs)
    forms = surname_forms(line, inputs.surnames.get(line["slug"]) or {}, people.get(anchor or ""))
    bearers = {pid for pid, p in people.items() if is_bearer(p, forms)} - gone
    problems: List[Problem] = []

    parents: Dict[str, List[Link]] = defaultdict(list)
    for link in inputs.links:
        if link.parent in bearers and link.child in bearers and link.parent != link.child:
            parents[link.child].append(link)

    # The direct line, from the youngest bearer below the anchor up to the earliest.
    own_line: List[str] = []
    if anchor in bearers:
        own_line = [anchor]
        k = anchor_k // 2
        while k >= 1 and inputs.by_kekule.get(k) in bearers and inputs.by_kekule[k] not in own_line \
                and any(x.parent == own_line[0] for x in parents[inputs.by_kekule[k]]):
            own_line.insert(0, inputs.by_kekule[k])
            k //= 2
        while True:
            up = [x for x in parents[own_line[-1]] if x.role in _ROLE_ORDER]
            if not up:
                break
            best = min(up, key=lambda x: (_ROLE_ORDER[x.role], x.parent))
            if best.parent in own_line:
                break
            own_line.append(best.parent)
        own_line.reverse()
    on_line = {pid: n for n, pid in enumerate(own_line)}

    # One parent each: the line, then the father, then the lower ID.
    parent: Dict[str, Link] = {}
    for child, links in parents.items():
        if child in on_line:
            if on_line[child]:
                above = own_line[on_line[child] - 1]
                parent[child] = min((x for x in links if x.parent == above), key=lambda x: x.id)
            continue
        parent[child] = min(links, key=lambda x: (x.parent not in on_line, _ROLE_ORDER.get(x.role, 2), x.parent, x.id))

    known = {pid: people[pid].year for pid in bearers if people[pid].year is not None and pid not in hidden}
    children: Dict[str, List[str]] = defaultdict(list)
    for child, link in parent.items():
        children[link.parent].append(child)

    # Walk from the roots. Whoever no root reaches is in a cycle, which is cut at its lowest ID.
    order: List[str] = []
    seen: Set[str] = set()

    def walk(root: str) -> None:
        todo = [root]
        while todo:
            cur = todo.pop()
            if cur in seen:
                continue
            seen.add(cur)
            order.append(cur)
            todo.extend(children.get(cur, ()))

    for pid in sorted(bearers):
        if pid not in parent:
            walk(pid)
    for pid in sorted(bearers):
        if pid not in seen:
            trail: List[str] = []
            cur = pid
            while cur not in trail:
                trail.append(cur)
                cur = parent[cur].parent
            loop = sorted(trail[trail.index(cur):])
            children[parent[loop[0]].parent].remove(loop[0])
            del parent[loop[0]]
            problems.append(Problem("cycle", "These people are recorded as each other's ancestors", tuple(loop)))
            walk(loop[0])

    members = {pid: Member(pid, parent[pid].parent if pid in parent else None,
                           prob=pid in parent and parent[pid].confidence == "prob") for pid in order}
    _estimate_years(members, children, known, order)
    for pid, ids in children.items():
        ids.sort(key=lambda c: (members[c].year, c))
    result = LineageBranches(line["slug"], own_line, members, [], dict(children), problems)

    def add(root: str, kind: str, attach: Optional[str], probable: bool) -> Branch:
        ids = result.subtree(root)
        years = [known[i] for i in ids if i in known]
        branch = Branch(slug=auto_slug(root), kind=kind, root=root, attach=attach, people=len(ids), probable=probable,
                        year_from=min(years) if years else None, year_to=max(years) if years else None,
                        name=_auto_name(people[root], hidden))
        for i in ids:
            members[i].part, members[i].branch = kind, branch.slug
        result.branches.append(branch)
        return branch

    # A probable link on the line puts everything that joins above it in doubt.
    doubtful = 0
    for n, pid in enumerate(own_line):
        members[pid].part = "line"
        if members[pid].prob:
            doubtful = n
    for n, pid in enumerate(own_line):
        for child in children.get(pid, ()):
            if child in on_line:
                continue
            if children.get(child):
                add(child, "side", pid, members[child].prob or n < doubtful)
            else:
                members[child].part = "twig"

    # Everyone else: groups connected by any parent link, each drawn from its largest earliest ancestor.
    others = [pid for pid in order if members[pid].part == "rest"]
    group: Dict[str, str] = {pid: pid for pid in others}

    def find(pid: str) -> str:
        while group[pid] != pid:
            group[pid] = group[group[pid]]
            pid = group[pid]
        return pid

    for child, links in parents.items():
        for link in links:
            if child in group and link.parent in group:
                group[find(child)] = find(link.parent)
    roots: Dict[str, List[str]] = defaultdict(list)
    for pid in others:
        if members[pid].parent is None or members[pid].parent not in group:
            roots[find(pid)].append(pid)
    named = {f for e in inputs.entries if e.get("line_slug") == line["slug"] for f in e.get("founder_ids") or ()}
    for tops in roots.values():
        top = min(tops, key=lambda r: (-len(result.subtree(r)), members[r].year, r))
        ids = result.subtree(top)
        if len(ids) >= UNLINKED_MIN or (len(ids) >= 2 and named & set(ids)):
            add(top, "unlinked", None, False)
    rank = {"side": 0, "unlinked": 1}
    result.branches.sort(key=lambda b: (rank[b.kind], -b.people, members[b.root].year, b.root))
    return result


def auto_slug(person_id: str) -> str:
    """A slug that stays the same as long as the founder's ID does."""
    return "b-" + (re.sub(r"[^a-z0-9]+", "-", fold(person_id)).strip("-") or "x")


def _auto_name(person: Person, hidden: AbstractSet[str]) -> str:
    dated = person.id not in hidden and "birth" not in person.hidden_events
    name = person.name or person.surname
    if dated and person.year is not None:
        name += f" {person.year}"
    if dated and person.place:
        name += f", {person.place}"
    return name
