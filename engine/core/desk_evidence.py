"""Event evidence for a private desk snapshot. Relationship citations have their own index."""
from collections import Counter, defaultdict

KINDS = ("birth", "death", "baptism", "marriage", "burial", "census", "residence", "occupation")
_STATES = ("na", "ok", "partial", "absent")
_HOUSEHOLD = {"principal", "resident", "household_head", "spouse", "child"}


def _subject(kind, role):
    if kind == "marriage":
        return role in {"bride", "groom", "spouse", "principal"}
    if kind in {"census", "residence"}:
        return role in _HOUSEHOLD
    return role == "principal"


def _direct(kind, record):
    if record["confidence"] in ("prob", "mh", "fam", "disputed") or record["portal"] == "gedcom":
        return False
    return record["kind"] == kind or (kind in ("occupation", "residence") and record["kind"] == "census")


class Evidence:
    def __init__(self, con):
        proofs = defaultdict(list)
        for row in con.execute("""
            SELECT x.event_id,r.id,r.kind,x.confidence,r.scan,r.volume_id,v.portal,
                   coalesce(nullif(p.title,''),r.title) title,v.title volume
            FROM event_evidence x JOIN records r ON r.id=x.record_id
            LEFT JOIN private_record_texts p ON p.record_id=r.id
            LEFT JOIN volumes v ON v.id=r.volume_id ORDER BY r.id"""):
            proofs[row["event_id"]].append(dict(row))
        self.events = defaultdict(list)
        self.states = {}
        for pid, living, birth, birthplace, death, deathplace in con.execute("""
            SELECT person_id,is_living,birth_year,birth_place_id,death_year,death_place_id FROM person_computed"""):
            self.states[pid] = dict(birth="partial" if birth or birthplace else "absent",
                                    death="partial" if death or deathplace else "na" if living else "absent")
        seen = set()
        for row in con.execute("""
            SELECT p.person_id,e.id,e.kind,e.year,e.date_iso,e.orig_date,e.precision,e.year_end,
                   e.detail,e.conflict_note,p.role,pl.name place,coalesce(p.occupation,e.occupation) occupation
            FROM events e JOIN event_participants p ON p.event_id=e.id
            LEFT JOIN addresses a ON a.id=e.address_id
            LEFT JOIN places pl ON pl.id=coalesce(nullif(e.place_id,''),a.place_id)
            WHERE e.status='accepted' ORDER BY e.year IS NULL,e.year,e.date_iso,e.id,p.role"""):
            pid, eid, kind = row["person_id"], row["id"], row["kind"]
            if pid not in self.states or not _subject(kind, row["role"]):
                continue
            for key in {kind, "occupation"} if row["occupation"] else (kind,):
                if key not in KINDS or (pid, eid, key) in seen:
                    continue
                seen.add((pid, eid, key))
                records = proofs.get(eid, [])
                status = "ok" if any(_direct(key, r) for r in records) else "partial"
                self.events[pid].append(dict(row, kind=key, state=status, records=records))
        for pid, events in self.events.items():
            for kind in KINDS:
                occurrences = [e["state"] for e in events if e["kind"] == kind]
                if occurrences:
                    self.states[pid][kind] = max(occurrences, key=_STATES.index)

    def timeline(self, pid):
        return self.events.get(pid, [])

    def coverage(self, ids):
        people = set(ids)
        result = {}
        for kind in KINDS:
            counts = Counter(self.states[p].get(kind, "na") for p in people)
            if kind in ("birth", "death") or counts["na"] != len(people):
                result[kind] = {k: counts[k] for k in _STATES}
        return result

    def summary(self, ids):
        return {p: self.states[p] for p in ids if p in self.states}
