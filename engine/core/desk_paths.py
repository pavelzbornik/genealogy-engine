"""Root-relative paths inside the private desk's current snapshot."""
from collections import defaultdict, deque


def _walk(root, edges, citations=None):
    if not root:
        return {}
    previous = {root: None}
    todo = deque([root])
    while todo:
        here = todo.popleft()
        for other, rid, role in sorted(edges[here]):
            if other in previous or (citations is not None and rid not in citations):
                continue
            previous[other] = here, rid, role
            todo.append(other)
    return previous


def _term(roles, sex):
    if not roles:
        return "rootPerson"
    if "couple" in roles:
        return "marriage"
    if all(role in ("mother", "father") for role in roles):
        if len(roles) == 1:
            return roles[0]
        if len(roles) == 2:
            return "grand" + roles[-1]
        if len(roles) == 3:
            return "greatGrand" + roles[-1]
        return "ancestor"
    if roles[-1] == "child" and all(r in ("mother", "father") for r in roles[:-1]):
        terms = {1: "child", 2: "sibling", 3: {"M": "uncle", "F": "aunt"}.get(sex),
                 4: {"M": "greatUncle", "F": "greatAunt"}.get(sex)}
        return terms.get(len(roles)) or "relative"
    return "relative"


class Paths:
    def __init__(self, con, root, branches):
        self.people = {p: (name or p, sex) for p, name, sex in con.execute("SELECT id,full_name,sex FROM persons")}
        self.root = root if root in self.people else None
        edges = defaultdict(list)
        for rid, kind, a, b, role in con.execute("""
            SELECT id,kind,from_person_id,to_person_id,role FROM relationships
            WHERE status='accepted' AND kind IN ('parent_child','couple')"""):
            if a in self.people and b in self.people:
                edges[a].append((b, rid, "child" if kind == "parent_child" else "couple"))
                edges[b].append((a, rid, role if kind == "parent_child" else "couple"))
        self.records = defaultdict(list)
        for rid, record, title, summary, confidence in con.execute("""
            SELECT e.relationship_id,r.id,coalesce(p.title,r.title),coalesce(p.summary,r.summary),e.confidence
            FROM relationship_evidence e JOIN records r ON r.id=e.record_id
            LEFT JOIN private_record_texts p ON p.record_id=r.id ORDER BY e.relationship_id,r.id"""):
            self.records[rid].append(dict(id=record, title=title, summary=summary, confidence=confidence))
        self.connected = _walk(self.root, edges)
        self.previous = _walk(self.root, edges, self.records)
        self.terms = {}
        # BFS insertion order puts each predecessor before its children. Keep bounded metadata per person.
        for pid, step in self.previous.items():
            parent, _, role = step or (None, None, None)
            distance, prefix, married, direct = self.terms.get(parent, (-1, (), False, True))
            self.terms[pid] = (distance + 1, (prefix + (role,))[:4] if step else (),
                               married or role == "couple", direct and role not in ("child", "couple"))
        self.groups = {}
        self.members = defaultdict(list)
        for group in branches:
            if group.get("kind") == "part":
                continue
            self.groups[group["key"]] = group["label"]
            for pid in group["ids"]:
                self.members[pid].append(group["key"])
        self.groups.update(unmatched="Unmatched", unassigned="Unassigned")

    def info(self, pid):
        name, sex = self.people.get(pid, (pid, "U"))
        distance = None
        category = "unlinked"
        if pid not in self.people:
            relation = "missingPerson"
        elif not self.root:
            relation = "noRoot"
        elif pid not in self.connected:
            relation = "noPath"
        elif pid not in self.previous:
            relation, category = "uncited", "uncited"
        else:
            distance, roles, marriage, direct = self.terms[pid]
            category = "direct" if direct else "other"
            relation = ("marriage" if marriage else _term(roles, sex) if distance <= 4 else
                        "ancestor" if direct else "relative")
        return dict(id=pid, name=name, distance=distance, relation=relation, category=category)

    def path(self, pid):
        result = []
        while pid in self.previous:
            prev, rid, role = self.previous[pid] or (None, None, None)
            result.append(dict(id=pid, name=self.people[pid][0], role=role, records=self.records.get(rid, [])))
            pid = prev
        return result[::-1]

    def closest(self, ids):
        return min((self.info(pid) for pid in ids), key=lambda p: (
            p["distance"] is None, p["distance"], p["id"]), default=None)

    def grouped(self, rows, ids, filters, offset, limit, starts=None):
        grouped = defaultdict(list)
        count = 0
        for row in rows:
            matches = defaultdict(list)
            for pid in row["person_ids"]:
                if ids is not None and pid not in ids:
                    continue
                if filters.get("relation") and self.info(pid)["category"] != filters["relation"]:
                    continue
                for key in self.members.get(pid, ["unmatched"]):
                    matches[key].append(pid)
            if not row["person_ids"] and ids is None and not filters.get("relation"):
                matches["unassigned"] = []
            count += bool(matches)
            for key, participants in matches.items():
                grouped[key].append(dict(row, closest=self.closest(participants)))
        keys = [k for k in self.groups if grouped.get(k)]
        groups = []
        for key in keys[offset:offset + limit]:
            entries = grouped[key]
            if filters.get("sort") == "closest":
                entries.sort(key=lambda r: (r["closest"] or {}).get("distance") if
                             (r["closest"] or {}).get("distance") is not None else float("inf"))
            start = (starts or {}).get(key, 0)
            groups.append(dict(key=key, label=self.groups[key], total=len(entries), offset=start,
                               high=sum(r["priority"] == "high" for r in entries), rows=entries[start:start + limit]))
        return dict(rows=groups, total=len(keys), count=count)
