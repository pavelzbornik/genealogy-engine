"""Find families through witness IDs. Only materialize evidence for the requested page."""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict
from itertools import combinations, groupby, product

from . import branches
from .connection_index import GUESTS

UNAVAILABLE = "Connection query unavailable."


def branch_trees(con, index):
    """Derive membership again so a hidden parent cannot bridge two visible families."""
    inputs = branches.load_inputs(con)
    inputs.people = {p: v for p, v in inputs.people.items() if p in index.names}
    inputs.links = [link for link in inputs.links if link.id in index.links]
    inputs.couples = [(a, b) for a, b in inputs.couples if a in index.names and b in index.names]
    inputs.by_kekule = {k: p for k, p in inputs.by_kekule.items() if p in index.names}
    inputs.entries = [e for e in inputs.entries if all(p in index.names for p in e["founder_ids"])]
    return branches.derive(inputs, hide_year=branches.protected_years(inputs))


def _paired(left, right):
    """Require a different event AND a different record, without forming a cross product."""
    if not right:
        return set()
    events = Counter(r.event for r in right)
    records = Counter(r.record for r in right)
    both = Counter((r.event, r.record) for r in right)
    return {r for r in left if len(right) > events[r.event] + records[r.record] - both[r.event, r.record]}


class Leads:
    def __init__(self, con, index, mode, ids, expand):
        self.index = index
        self.mode = mode
        self.anchors = {}
        self.source = set()
        self.target = None
        self.line = set()
        members = None
        if mode == "branch":
            tree = branch_trees(con, index).get(ids[0])
            matching = [b for b in tree.branches if b.slug == ids[1]] if tree else []
            if len(matching) != 1:
                raise ValueError(UNAVAILABLE)
            root = matching[0].root
            members = set(tree.subtree(root))
            self.source = {index.family[p] for p in members}
            self.line = {index.family[p] for p in tree.line}
            self.anchors[index.family[root]] = root
        elif ids:
            if any(p not in index.names for p in ids):
                raise ValueError(UNAVAILABLE)
            self.source = {index.family[ids[0]]}
            self.anchors = {index.family[p]: p for p in ids}
            if mode == "between":
                self.target = index.family[ids[1]]

        guests = defaultdict(lambda: defaultdict(set))
        for row in index.rows:
            if row.role in GUESTS and row.subject and row.subject != row.participant:
                guests[row.participant][index.family[row.subject]].add(row)
        self.groups = {}
        self.owners = {}
        self.folded = {}
        self.expanded = set()
        for pid, groups in guests.items():
            owner = index.family[pid] if index.adj[pid] else None
            frequency = len(groups)
            if members is not None:
                for family in self.source.intersection(groups):
                    groups[family] = {r for r in groups[family] if r.subject in members}
                    if not groups[family]:
                        del groups[family]
                if owner in self.source and pid not in members:
                    owner = None
            keys = set(groups)
            if owner:
                keys.add(owner)
            if len(keys) < 2 or (self.source and (not keys & self.source or not keys - self.source)):
                continue
            if self.target and self.target not in keys:
                continue
            if frequency > 3 and mode != "between":
                # Only fold a witness if expansion could actually reveal a lead.
                # Without an owner, one shared act or event cannot establish recurrence.
                if not owner:
                    rows = set().union(*groups.values())
                    if len({r.record for r in rows}) < 2 or len({r.event for r in rows}) < 2:
                        continue
                    if self.source:
                        local = set().union(*(groups[f] for f in self.source & keys))
                        if not _paired(local, rows - local):
                            continue
                if pid not in expand:
                    self.folded[pid] = frequency
                    continue
                self.expanded.add(pid)
            self.groups[pid] = groups
            self.owners[pid] = owner
        if set(expand) != self.expanded:
            raise ValueError(UNAVAILABLE)

    def frequent(self):
        return [
            {"person_id": p, "name": self.index.names[p], "families": n}
            for p, n in sorted(self.folded.items(), key=lambda item: (item[1], item[0]))
        ]

    def _evidence(self, pid, a, b):
        groups = self.groups[pid]
        left, right = groups.get(a, set()), groups.get(b, set())
        owner = self.owners[pid]
        return (left if owner == b else _paired(left, right)) | (right if owner == a else _paired(right, left))

    def _pairs(self, pid):
        keys = set(self.groups[pid])
        if self.owners[pid]:
            keys.add(self.owners[pid])
        if not self.source:
            pairs = combinations(sorted(keys), 2)
        else:
            targets = {self.target} if self.target else keys - self.source
            # A named branch is a subtree of one connected family.
            pairs = (tuple(sorted(pair)) for pair in product(sorted(self.source & keys), sorted(targets)))
        for a, b in pairs:
            if self._evidence(pid, a, b):
                yield (a, b), pid

    def ranked(self):
        # Merge sorted pair streams. Even a witness in thousands of families
        # only holds the current pair while scanning the candidate space.
        streams = (self._pairs(pid) for pid in sorted(self.groups))
        for pair, matches in groupby(heapq.merge(*streams), key=lambda item: item[0]):
            via = tuple(p for _, p in matches)
            yield -len(via), pair, via

    def detail(self, pair, via, tied):
        rows = set()
        for p in via:
            rows.update(self._evidence(p, *pair))
        info = {"connections": len(via), "tied": tied}
        if self.mode == "branch":
            info["to_line"] = bool((set(pair) - self.source) & self.line)
        return rows, info

    def explain(self, pair, shown):
        steps = {}
        for row in shown:
            for pid in (row.subject, row.participant):
                family = self.index.family[pid]
                if family not in pair:
                    continue
                anchor = self.anchors.get(family, family)
                path = self.index.path(anchor, pid)
                if pid == row.participant and not path and family != self.index.family[row.subject]:
                    # The witness may be the representative of their own family.
                    path = self.index.path(pid, self.index.adj[pid][0][0])
                for step in path:
                    steps[step["relationship_id"]] = step
        return {"steps": list(steps.values()), "via": sorted({r.participant for r in shown})}
