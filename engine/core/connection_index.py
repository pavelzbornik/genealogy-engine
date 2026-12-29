"""A private, filtered view of a synchronized family projection for Connections."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import NamedTuple

from . import restricted
from .ontology import load_ontology

GUESTS = {"witness", "godparent"}


class Appearance(NamedTuple):
    event: str
    record: str
    subject: str | None
    participant: str
    role: str


def _citations(con, table, column, records):
    result = defaultdict(dict)
    ontology = load_ontology()
    for key, record, confidence in con.execute(f"SELECT {column},record_id,confidence FROM {table}"):
        if record in records:
            current = result[key].setdefault(record, confidence)
            if ontology.confidence_better(confidence, current):
                result[key][record] = confidence
    return result


def person_scope(con):
    """Return eligible names and the associated restrictions without building a graph."""
    excluded = {
        pid
        for pid, living, extra in con.execute(
            "SELECT p.id,c.is_living,p.extra_json FROM persons p LEFT JOIN person_computed c ON c.person_id=p.id"
        )
        if living != 0 or restricted.event_marks(extra) is None
    }
    mask = restricted.restricted_ids(con, also=excluded)
    if mask:
        excluded.update(mask.persons)
    return {p: name or p for p, name in con.execute("SELECT id,full_name FROM persons") if p not in excluded}, mask


class Index:
    """No unfiltered component identifiers, counts, record text or notes enter the index."""

    def __init__(self, con):
        self.names, mask = person_scope(con)
        self.mask = mask
        self.records = {
            rid
            for (rid,) in con.execute("SELECT id FROM records WHERE private=0 AND record_private=0")
            if not mask or (rid not in mask.records and rid not in mask.blank_records)
        }
        self.organizations = {
            oid
            for (oid,) in con.execute("SELECT id FROM organizations")
            if not mask or oid not in mask.organizations
        }
        self.places = dict(con.execute("SELECT id,name FROM places"))
        self.addresses = {aid for (aid,) in con.execute("SELECT id FROM addresses")}
        self._families(con)
        self._appearances(con, mask)

    def _families(self, con):
        refs = _citations(con, "relationship_evidence", "relationship_id", self.records)
        self.adj = {p: [] for p in self.names}
        self.links = {}
        for rid, kind, a, b, role in con.execute(
            "SELECT id,kind,from_person_id,to_person_id,role FROM relationships "
            "WHERE status='accepted' AND kind IN ('parent_child','couple')"
        ):
            if a not in self.names or b not in self.names or a == b:
                continue
            self.adj[a].append((b, rid))
            self.adj[b].append((a, rid))
            self.links[rid] = {
                "relationship_id": rid,
                "kind": kind,
                "from": a,
                "to": b,
                "role": role,
                "uncited": not refs[rid],
                "citations": [{"record_id": key, "confidence": conf} for key, conf in sorted(refs[rid].items())],
            }
        self.family = {}
        for root in sorted(self.names):
            if root in self.family:
                continue
            self.family[root] = root
            queue = [root]
            while queue:
                current = queue.pop()
                self.adj[current].sort()
                for neighbour, _ in self.adj[current]:
                    if neighbour not in self.family:
                        self.family[neighbour] = root
                        queue.append(neighbour)

    def path(self, start, end, allowed=None):
        """Shortest accepted path, keeping each relationship in its recorded direction."""
        prev = {start: None}
        queue = deque([start])
        while queue and end not in prev:
            current = queue.popleft()
            for neighbour, rid in self.adj[current]:
                if neighbour not in prev and (allowed is None or allowed(rid)):
                    prev[neighbour] = (current, rid)
                    queue.append(neighbour)
        if end not in prev:
            return None
        steps = []
        while end != start:
            end, rid = prev[end]
            steps.append(self.links[rid])
        return steps[::-1]

    def _appearances(self, con, mask):
        self.events = {}
        self.rows = set()
        self.confidence = _citations(con, "event_evidence", "event_id", self.records)
        participants = defaultdict(set)
        for event, pid, role in con.execute("SELECT event_id,person_id,role FROM event_participants"):
            participants[event].add((pid, role))
        for row in con.execute(
            "SELECT id,kind,year,year_end,date_iso,precision,place_id,address_id,organization_id,organization_role "
            "FROM events WHERE status='accepted'"
        ):
            eid = row["id"]
            parts = participants[eid]
            if not self.confidence.get(eid) or (mask and eid in mask.events):
                continue
            if any(p not in self.names for p, _ in parts):
                continue
            event = dict(row)
            if event["organization_id"] not in self.organizations:
                event["organization_id"] = event["organization_role"] = None
            if event["place_id"] not in self.places:
                event["place_id"] = None
            if event["address_id"] not in self.addresses:
                event["address_id"] = None
            subjects = restricted._subjects(row["kind"], parts)
            self.events[eid] = event
            for pid, role in parts:
                # A subject represents their own role. Never pair all residents of a census.
                targets = subjects if role in GUESTS else {pid} if pid in subjects else set()
                if not targets:
                    targets = {next(iter(subjects)) if len(subjects) == 1 else None}
                for subject in targets:
                    for rid in self.confidence[eid]:
                        self.rows.add(Appearance(eid, rid, subject, pid, role))
            if len(subjects) != 1:
                event["organization_role"] = None

    def order(self, row):
        event = self.events[row.event]
        year = event["year"]
        return (
            year is None,
            year or 0,
            event["date_iso"] or "",
            row.event,
            row.record,
            row.subject or "",
            row.participant,
            row.role,
        )

    def describe(self, row):
        event = self.events[row.event]
        detail = {k: v for k, v in event.items() if k != "id"}
        if row.participant != row.subject:
            detail["organization_role"] = None
        return dict(
            detail,
            event_id=row.event,
            record_id=row.record,
            subject_id=row.subject,
            subject_name=self.names.get(row.subject),
            participant_id=row.participant,
            participant_name=self.names[row.participant],
            role=row.role,
            residence=row.role in ("resident", "household_head")
            or (row.role == "principal" and event["kind"] in ("residence", "census")),
            confidence=self.confidence[row.event][row.record],
        )
