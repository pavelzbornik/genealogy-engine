"""Query-local evidence and bounded paths over the eligible Connections index."""

import json
from collections import Counter, defaultdict

from . import restricted
from .connection_index import GUESTS, Index
from .connection_leads import UNAVAILABLE, _paired
from .ontology import load_ontology


def findings(report, items):
    """Page groups, or page observations after resolving the key in this snapshot."""
    for item in items:
        item["key"] = report.key(item["ids"])
    report.total = len(items)
    if report.evidence:
        items = [item for item in items if item["key"] == report.evidence]
    else:
        items = items[report.offset : report.end]
    for item in items:
        rows = item["observations"]
        if report.evidence:
            report.total = len(rows)
        shown = rows[report.offset : report.end] if report.evidence else rows[:5]
        if len(shown) < len(rows) and "partial_evidence" not in report.warnings:
            report.warnings.append("partial_evidence")
        records = {r["record_id"] for r in shown if r.get("record_id")}
        records.update(c["record_id"] for r in shown for c in r.get("citations", []))
        follow = item.setdefault("next_queries", [])
        follow.extend(["report", "record", r, "--json"] for r in sorted(records))
        report.groups.append(dict(item, evidence_count=len(rows), observations=shown))


class Graph(Index):
    def __init__(self, con):
        super().__init__(con)
        self.kinds = {r: kind for r, kind in con.execute("SELECT id,kind FROM records") if r in self.records}
        self.by_person = defaultdict(set)
        self.by_record = defaultdict(set)
        self.parts = defaultdict(set)
        for row in self.rows:
            self.by_person[row.participant].add(row.event)
            self.by_record[row.record].add(row.event)
            self.parts[row.event].add((row.participant, row.role))
        self.parents = defaultdict(set)
        self.rejected = {
            (child, role, parent)
            for child, role, parent in con.execute(
                "SELECT to_person_id,role,from_person_id FROM relationships "
                "WHERE kind='parent_child' AND status='rejected'"
            )
            if parent in self.names and child in self.names
        }
        self.copies = {}
        for rid, raw in con.execute("SELECT id,extra_json FROM records WHERE extra_json != '{}'"):
            if rid in self.records:
                extra = json.loads(raw)
                origin = extra.get("copy_of") if isinstance(extra, dict) else None
                if isinstance(origin, str) and origin in self.records:
                    self.copies[rid] = origin
        ranks = load_ontology().confidence_rank
        self.rank = {}
        for rid, step in self.links.items():
            step.update(type="relationship", status="accepted")
            if step["kind"] == "parent_child":
                self.parents[step["to"], step["role"]].add(step["from"])
            for citation in step["citations"]:
                citation["record_kind"] = self.kinds[citation["record_id"]]
            self.rank[rid] = min(
                (ranks.get(c["confidence"], len(ranks)) for c in step["citations"]), default=len(ranks) + 1
            )

    def observation(self, event, record, **fields):
        if record in self.copies:
            fields["copy_of"] = self.copies[record]
        return dict(
            self.events[event],
            event_id=event,
            record_id=record,
            record_kind=self.kinds[record],
            confidence=self.confidence[event][record],
            **fields,
        )

    def require(self, *people):
        if any(pid not in self.names for pid in people):
            raise ValueError(UNAVAILABLE)

    def prepare_text(self, con):
        self.hidden = restricted._called(con, self.mask.persons) if self.mask else None
        aliases = set()
        forms = defaultdict(set)
        for pid, raw in con.execute("SELECT id,name_variants_json FROM persons WHERE name_variants_json!='[]'"):
            for entry in json.loads(raw):
                variant = entry if isinstance(entry, dict) else {"name": entry}
                name = variant.get("name")
                if not isinstance(name, str) or not name:
                    continue
                if pid not in self.names:
                    aliases.add(restricted.fold_name(name))
                elif variant.get("record_id") in self.records:
                    forms[pid].add(name)
        self.aliases = restricted._Names(filter(None, aliases))
        self.forms = {
            pid: {restricted.fold_name(s) for s in forms[pid] | {name} if self.safe(s)}
            for pid, name in self.names.items()
        }
        self.extras = {
            pid: json.loads(raw)
            for pid, raw in con.execute("SELECT id,extra_json FROM persons")
            if pid in self.names
        }

    def safe(self, text):
        return (
            bool(text)
            and not (self.hidden and self.hidden.search(text))
            and not self.aliases.search(restricted.fold_name(text))
        )


def _path(g, steps, route):
    weakest = max((g.rank[s["relationship_id"]] for s in steps), default=None)
    records = Counter(c["record_id"] for s in steps for c in s["citations"])
    return {
        "kind": "path",
        "ids": [route],
        "route": route,
        "observations": steps,
        "weakest": [s["relationship_id"] for s in steps if g.rank[s["relationship_id"]] == weakest],
        "shared_records": sorted(r for r, n in records.items() if n > 1),
        "note": "Accepted family links. Check the weakest steps against their sources.",
    }


def explain(g, a, b):
    g.require(a, b)
    if g.family[a] != g.family[b]:
        return _social(g, a, b)
    short = g.path(a, b)
    paths = [_path(g, short, "shortest")]
    # The first connected threshold maximizes the minimum confidence. Sorted BFS resolves ties.
    for rank in sorted(set(g.rank.values())):
        best = g.path(a, b, lambda rid, limit=rank: g.rank[rid] <= limit)
        if best is not None:
            if best != short:
                paths.append(_path(g, best, "best_supported"))
            break
    return paths


def _social(g, a, b):
    """One direct or two independent appearances per intermediary, including singleton guests."""
    left, right = g.family[a], g.family[b]
    guests = defaultdict(lambda: defaultdict(set))
    for row in g.rows:
        if row.role in GUESTS and row.subject and g.family[row.subject] in (left, right):
            guests[row.participant][g.family[row.subject]].add(row)
    paths = []
    for pid, sides in sorted(guests.items()):
        owner = g.family[pid]
        if owner == right and sides[left]:
            first = min(sides[left], key=g.order)
            rows, start, end = [first], first.subject, pid
        elif owner == left and sides[right]:
            last = min(sides[right], key=g.order)
            rows, start, end = [last], pid, last.subject
        else:
            paired = _paired(sides[left], sides[right])
            if not paired:
                continue
            first = min(paired, key=g.order)
            last = min(_paired(sides[right], {first}), key=g.order)
            rows, start, end = [first, last], first.subject, last.subject
        acts = [dict(g.describe(r), type="appearance", record_kind=g.kinds[r.record]) for r in rows]
        paths.append(
            {
                "kind": "social",
                "ids": ["social", pid],
                "via": pid,
                "record_ids": sorted(r.record for r in rows),
                "observations": g.path(a, start) + acts + g.path(end, b),
                "note": "Witness or godparent appearances alone cannot establish kinship.",
            }
        )
    return paths
