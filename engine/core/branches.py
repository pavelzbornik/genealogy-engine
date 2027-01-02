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
from .publication_privacy import is_restricted, restricted_events
from .year_text import written_year

GENERATION = 30         # years between a parent and a child, for estimated years only
UNLINKED_MIN = 15       # an unlinked family from this size gets its own tree and page
SHOW_SINGLE_MIN = 15    # one side branch alone fills a book page from this size
LARGE_MIN = 12          # a branch from this size is worth a name and a text

_ROLE_ORDER = {"father": 0, "mother": 1}
_DECIDED = {"accepted", "disputed", "superseded", "rejected", "proposed"}   # a status somebody chose on purpose
_STATUSES = {"side": {"collateral", "bocni", "side"}, "probable": {"probable", "prob"}, "unlinked": {"unlinked", "none"}}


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
    given: str = ""
    death: Optional[int] = None
    description: str = ""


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
    auto_slug: str = ""             # its address before an entry named it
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
    unplaced: List[str] = field(default_factory=list)     # entries with no place in the drawing

    @property
    def total(self) -> int:
        return len(self.members)

    @property
    def fills_a_page(self) -> bool:
        """Enough branches for a page of their own in a book. The website draws every lineage."""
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
    result = {}
    for line in inputs.lineages:
        if line.get("slug"):
            tree = result[line["slug"]] = _derive_line(line, inputs, gone, hidden)
            _place_entries(tree, inputs, kids)
    return result


def _derive_line(line: Mapping[str, Any], inputs: Inputs, gone: Set[str], hidden: Set[str]) -> LineageBranches:
    people = inputs.people
    anchor_k, anchor = _anchor(line, inputs)
    forms = surname_forms(line, inputs.surnames.get(line["slug"]) or {}, people.get(anchor or ""))
    named = {pid for pid, p in people.items() if is_bearer(p, forms)}
    bearers = named - gone
    problems: List[Problem] = []

    parents: Dict[str, List[Link]] = defaultdict(list)
    for link in inputs.links:
        if link.parent in named and link.child in named and link.parent != link.child:
            parents[link.child].append(link)

    # The direct line, from the youngest bearer below the anchor up to the earliest.
    own_line: List[str] = []
    if anchor in named:
        own_line = [anchor]
        k = anchor_k // 2
        while k >= 1 and inputs.by_kekule.get(k) in named and inputs.by_kekule[k] not in own_line \
                and any(x.parent == own_line[0] for x in parents[inputs.by_kekule[k]]):
            own_line.insert(0, inputs.by_kekule[k])
            k //= 2
        while True:
            up = [x for x in parents[own_line[-1]] if x.role in _ROLE_ORDER]
            if not up:
                break
            best = min(up, key=lambda x: (_ROLE_ORDER[x.role], x.parent))
            if best.parent in own_line:
                loop = own_line[own_line.index(best.parent):]
                if not gone.intersection(loop):
                    problems.append(Problem("cycle", "These people are recorded as each other's ancestors", tuple(sorted(loop))))
                break
            own_line.append(best.parent)
        own_line.reverse()
    # Found among everyone, so leaving out its youngest people does not lose the rest of it.
    own_line = [pid for pid in own_line if pid not in gone]
    parents = defaultdict(list, {pid: links for pid, links in parents.items() if pid not in gone})
    on_line = {pid: n for n, pid in enumerate(own_line)}

    # One parent each: on the line, descended from it, the father, then the lower ID. A man recorded under his wife's
    # name must not cut their children off from her family.
    below: Dict[str, List[str]] = defaultdict(list)
    for child, links in parents.items():
        for link in links:
            below[link.parent].append(child)
    descended: Set[str] = set()
    todo = list(own_line)
    while todo:
        cur = todo.pop()
        if cur not in descended:
            descended.add(cur)
            todo.extend(below.get(cur, ()))
    parent: Dict[str, Link] = {}
    for child, links in parents.items():
        if child in on_line:
            if on_line[child]:
                above = own_line[on_line[child] - 1]
                parent[child] = min((x for x in links if x.parent == above), key=lambda x: x.id)
            continue
        parent[child] = min(links, key=lambda x: (x.parent not in on_line, x.parent not in descended,
                                                  _ROLE_ORDER.get(x.role, 2), x.parent, x.id))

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
        branch = Branch(slug="", kind=kind, root=root, attach=attach, people=len(ids), probable=probable,
                        year_from=min(years) if years else None, year_to=max(years) if years else None,
                        name=_auto_name(people[root], hidden))
        for i in ids:
            members[i].part = kind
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
    founders = {f for e in inputs.entries if e.get("line_slug") == line["slug"] for f in e.get("founder_ids") or ()}
    for tops in roots.values():
        top = min(tops, key=lambda r: (-len(result.subtree(r)), members[r].year, r))
        ids = result.subtree(top)
        if len(ids) >= UNLINKED_MIN or (len(ids) >= 2 and founders & set(ids)):
            add(top, "unlinked", None, False)
    rank = {"side": 0, "unlinked": 1}
    result.branches.sort(key=lambda b: (rank[b.kind], -b.people, members[b.root].year, b.root))
    taken = {e.get("slug") for e in inputs.entries if e.get("line_slug") == line["slug"]}
    for branch in result.branches:
        slug, n = auto_slug(branch.root), 1
        while slug in taken:
            n += 1
            slug = f"{auto_slug(branch.root)}-{n}"
        taken.add(slug)
        branch.slug = branch.auto_slug = slug
        for pid in result.subtree(branch.root):
            members[pid].branch = slug
    return result


def _place_entries(tree: LineageBranches, inputs: Inputs, kids: Mapping[str, AbstractSet[str]]) -> None:
    """Give each hand-written entry its place: it names a branch, is a part of one, or is linked from one."""
    members, problems = tree.members, tree.problems
    by_slug = {b.slug: b for b in tree.branches}

    def report(code: str, message: str, *ids: str) -> None:
        problems.append(Problem(code, message, ids))

    def depth(pid: str) -> int:
        n = 0
        while members[pid].branch and pid != by_slug[members[pid].branch].root:
            pid, n = members[pid].parent or "", n + 1
        return n

    entries = sorted((e for e in inputs.entries if e.get("line_slug") == tree.slug), key=lambda e: str(e["id"]))
    claims: Dict[str, List[Tuple[int, str, str, Dict[str, Any]]]] = defaultdict(list)
    for entry in entries:
        eid, name, status = str(entry["id"]), str(entry.get("name") or entry["id"]), entry.get("relation_type") or ""
        founders = [f for f in entry.get("founder_ids") or () if f in inputs.people]
        placed = [f for f in founders if f in members and members[f].branch]
        if placed:
            best = min(placed, key=lambda f: (depth(f), f))
            claims[members[best].branch].append((depth(best), eid, best, entry))
            continue
        bearers = [f for f in founders if f in members]
        host = _married_into(tree, inputs, kids, founders) if founders and not bearers else None
        if host:
            by_slug[host].married_in.append(eid)
        else:
            tree.unplaced.append(eid)
        if not founders:
            report("no_founders", f"{name} names no founder who is in the tree, so its page keeps the stored text "
                                  "and figures", eid)
        elif any(members[f].part == "line" for f in bearers):
            if status != "direct":
                report("founder_on_line", f"The founder of {name} is on the direct line, not in a branch", eid)
        elif bearers:
            report("founder_alone", f"The founder of {name} has no recorded descendants or relatives with the name", eid)

    for slug, found in claims.items():
        branch = by_slug[slug]
        found.sort(key=lambda c: c[:2])
        expected = "probable" if branch.kind == "side" and branch.probable else branch.kind
        for n, (level, eid, founder, entry) in enumerate(found):
            name, status = str(entry.get("name") or eid), entry.get("relation_type") or ""
            if n == 0:
                branch.entry, branch.name, branch.auto_name = eid, name, False
                branch.slug = str(entry.get("slug") or branch.slug)
            else:
                ids = tree.subtree(founder)
                years = [members[i].year for i in ids if not members[i].estimated]
                tree.branches.append(Branch(
                    slug=str(entry.get("slug") or eid), kind="part", root=founder, attach=None, people=len(ids),
                    probable=branch.probable, year_from=min(years) if years else None,
                    year_to=max(years) if years else None, name=name, auto_name=False, entry=eid,
                    parent_slug=branch.slug, auto_slug=auto_slug(founder)))
                if level == found[0][0]:
                    report("two_entries", f"{found[0][3].get('name') or found[0][1]} and {name} describe the same branch",
                           found[0][1], eid)
            if status and status not in _STATUSES[expected]:
                truth = {"side": "it descends from the direct line", "probable": "its link to the direct line is probable",
                         "unlinked": "it has no link to the direct line"}[expected]
                report("status_conflict", f"{name} is stored as {status!r}, but {truth}", eid)
        for pid in tree.subtree(branch.root):
            members[pid].branch = branch.slug
    for branch in tree.branches:
        if branch.kind != "part" and not branch.entry and branch.people >= LARGE_MIN:
            report("large_unnamed", f"The branch of {branch.name} has {branch.people} people and no name or text",
                   branch.root)
    for rid, a, b, kind, status in inputs.skipped:
        if a in members or b in members:
            report("skipped_relationship", f"The tree ignores this relationship because of its type {kind!r} or status "
                                           f"{status!r}", rid)


def _married_into(tree: LineageBranches, inputs: Inputs, kids: Mapping[str, AbstractSet[str]],
                  founders: Iterable[str]) -> Optional[str]:
    """The branch a family of another name is most often tied to, by a marriage or a common child."""
    family: Set[str] = set()
    todo = list(founders)
    while todo:
        cur = todo.pop()
        if cur not in family and cur not in tree.members:
            family.add(cur)
            todo.extend(kids.get(cur, ()))
    ties = [b if a in family else a for a, b in inputs.couples if (a in family) != (b in family)]
    ties += [c for a in family for c in kids.get(a, ())]
    found: Dict[str, int] = defaultdict(int)
    for pid in ties:
        if pid in tree.members and tree.members[pid].branch:
            found[tree.members[pid].branch] += 1
    return min(found, key=lambda s: (-found[s], s)) if found else None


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


def _hidden_events(extra: Optional[str]) -> FrozenSet[str]:
    """The restricted events; a baptism dates the birth and a burial the death, so these go with them."""
    person = {"extra_json": extra}
    if is_restricted(person):  # an unreadable event mark hides both
        return frozenset(("birth", "death"))
    kinds = restricted_events(person)
    return kinds | ({"birth"} if "baptism" in kinds else set()) | ({"death"} if "burial" in kinds else set())


def load_inputs(con: sqlite3.Connection) -> Inputs:
    """Everything the derivation reads, from a synced database."""
    row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    project = json.loads(row[0]) if row else {}
    places = dict(con.execute("SELECT id, name FROM places").fetchall())
    people: Dict[str, Person] = {}
    by_kekule: Dict[int, str] = {}
    from .unnamed import reader_label

    for pid, slug, name, surname, maiden, sex, privacy, extra, year, place, living, kekules, given, death, facts, *rough in con.execute(
            "SELECT p.id, p.slug, p.full_name, p.surname, p.maiden_surname, p.sex, p.privacy, p.extra_json, "
            "pc.birth_year, pc.birth_place_id, pc.is_living, pc.all_kekules_json, p.given_name, pc.death_year, pc.reader_facts_json, "
            "pc.birth_precision, pc.birth_year_end, pc.death_precision, pc.death_year_end "
            "FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id ORDER BY p.id"):
        description = reader_label(name, facts, project.get("locale")) if not name or facts and facts != "{}" else ""
        people[pid] = Person(
            description=description,
            id=pid, name=name or "", surname=surname or "", maiden=maiden or "", sex=sex or "U",
            year=written_year(year, rough[0], rough[1], project.get("locale")),
            slug=slug or pid, place=places.get(place) or "", living=bool(living),
            restricted=is_restricted({"privacy": privacy, "extra_json": extra}), hidden_events=_hidden_events(extra),
            given=given or "", death=written_year(death, rough[2], rough[3], project.get("locale")))
        for k in json.loads(kekules or "[]"):
            by_kekule.setdefault(k, pid)
    evidence: Dict[str, Set[str]] = defaultdict(set)
    for rid, confidence in con.execute("SELECT relationship_id, confidence FROM relationship_evidence"):
        evidence[rid].add(confidence)
    links, couples, skipped = [], [], []
    for rid, kind, a, b, role, status in con.execute(
            "SELECT id, kind, from_person_id, to_person_id, role, status FROM relationships ORDER BY id"):
        if kind not in ("parent_child", "couple") or status not in _DECIDED:
            skipped.append((rid, a, b, kind, status))
        elif status == "accepted" and a in people and b in people:
            if kind == "couple":
                couples.append((a, b))
            else:
                # Only "probable" matters here: the best evidence decides, and anything better than it makes the link sure.
                found = evidence[rid]
                links.append(Link(rid, a, b, role, "prob" if "prob" in found and "doc" not in found else "doc"))
    entries = [dict(id=eid, line_slug=line, slug=slug, name=name, founder_ids=json.loads(founders or "[]"),
                    relation_type=relation, extra=json.loads(extra or "{}"))
               for eid, line, slug, name, founders, relation, extra in con.execute(
                   "SELECT id, line_slug, slug, name, founder_ids_json, relation_type, extra_json FROM branches ORDER BY id")]
    surnames = {slug: json.loads(data or "{}") or {} for slug, data in
                con.execute("SELECT line_slug, data_json FROM surnames")}
    return Inputs(lineages=project.get("lineages") or [], people=people, links=links, by_kekule=by_kekule,
                  entries=entries, surnames=surnames, couples=couples, skipped=skipped)


def protected_years(inputs: Inputs) -> Set[str]:
    """People whose own birth year must not decide where they stand."""
    return {pid for pid, p in inputs.people.items() if p.restricted or "birth" in p.hidden_events}


def recompute(con: sqlite3.Connection) -> None:
    """Rebuild the derived tables the website reads."""
    from .branch_layout import drawings      # these two import this module
    from .branch_names import web_names
    from .restricted import living_ids

    con.execute("DELETE FROM branch_drawings")
    con.execute("DELETE FROM derived_branches")
    con.execute("DELETE FROM derived_branch_members")
    inputs = load_inputs(con)
    # A dot's distance from the middle is a year, so living people stand at an estimate too while the site hides them.
    hidden = protected_years(inputs) | living_ids(con)
    for slug, tree in derive(inputs, hide_year=hidden).items():
        con.executemany(
            "INSERT INTO derived_branches(line_slug, position, slug, kind, root_person_id, attach_person_id, people, "
            "probable, year_from, year_to, name, auto_name, entry_id, parent_slug, auto_slug, married_in_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(slug, n, b.slug, b.kind, b.root, b.attach, b.people, int(b.probable), b.year_from, b.year_to, b.name,
              int(b.auto_name), b.entry, b.parent_slug, b.auto_slug, json.dumps(b.married_in))
             for n, b in enumerate(tree.branches)])
        con.executemany(
            "INSERT INTO derived_branch_members(line_slug, person_id, parent_id, part, branch_slug, probable, year, "
            "estimated) VALUES (?,?,?,?,?,?,?,?)",
            [(slug, m.id, m.parent, m.part, m.branch, int(m.prob), m.year, int(m.estimated))
             for m in tree.members.values()])
        if tree.members:
            data = drawings(tree, lambda wide: web_names(tree, inputs.people, wide, hidden))
            con.execute("INSERT INTO branch_drawings(line_slug, data_json) VALUES (?,?)",
                        (slug, json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
