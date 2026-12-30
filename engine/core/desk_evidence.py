"""Event evidence for a private desk snapshot. Relationship citations have their own index."""
import base64
from collections import Counter, defaultdict
import json
from pathlib import Path

from .layout import media_heads
from .marks import readable_marks

KINDS = ("birth", "death", "baptism", "marriage", "burial", "census", "residence", "occupation")
_STATES = ("na", "ok", "partial", "absent")
_HOUSEHOLD = {"principal", "resident", "household_head", "spouse", "child"}


def _subject(kind, role):
    if kind == "marriage":
        return role in {"bride", "groom", "spouse", "principal"}
    if kind in {"census", "residence"}:
        return role in _HOUSEHOLD
    return role == "principal"


def _direct(kind, event_kind, record):
    if record["confidence"] != "doc" or record["portal"] == "gedcom":
        return False
    # Only an explicit citation of this accepted event can support it. A baptism
    # alone still does not create a birth, nor a burial a death.
    if kind == "occupation" and record["kind"] == event_kind:
        return True
    related = {"birth": "baptism", "death": "burial", "residence": "census", "occupation": "census"}
    return record["kind"] == kind or record["kind"] == related.get(kind, "-")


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
                   e.detail,e.conflict_note,p.role,pl.name place,
                   coalesce(p.occupation, CASE WHEN e.kind='occupation' AND p.role='principal'
                                               THEN e.occupation END) occupation
            FROM events e JOIN event_participants p ON p.event_id=e.id
            LEFT JOIN addresses a ON a.id=e.address_id
            LEFT JOIN places pl ON pl.id=coalesce(nullif(e.place_id,''),a.place_id)
            WHERE e.status='accepted' ORDER BY e.year IS NULL,e.year,e.date_iso,e.id,p.role"""):
            pid, eid, kind = row["person_id"], row["id"], row["kind"]
            if pid not in self.states:
                continue
            keys = [kind] if _subject(kind, row["role"]) else []
            if row["occupation"] and "occupation" not in keys:
                keys.append("occupation")
            for key in keys:
                if key not in KINDS or (pid, eid, key) in seen:
                    continue
                seen.add((pid, eid, key))
                records = proofs.get(eid, [])
                status = "ok" if any(_direct(key, kind, r) for r in records) else "partial"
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


def _image(root, rid):
    if not rid or "/" in rid or "\\" in rid or "\x00" in rid:
        return None
    for kind in ("crops", "sources"):
        for folder in media_heads(kind):
            path = Path(root, folder, rid + ".jpg")
            try:
                if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
                    continue
                with path.open("rb") as stream:
                    data = stream.read(24 * 1024 * 1024 + 1)
                if data.startswith(b"\xff\xd8\xff") and len(data) <= 24 * 1024 * 1024:
                    return base64.b64encode(data).decode("ascii")
            except OSError:
                continue
    return None


def source(con, root, pid, rid, offset):
    """Select one linked record. Read media only after resolving the person's record ID."""
    entries = {}
    for key, role, via, title, kind, year, scan in con.execute("""
        SELECT r.id,pr.role,pr.via,coalesce(nullif(p.title,''),r.title),r.kind,coalesce(p.year,r.year),r.scan
        FROM person_records pr JOIN records r ON pr.record_id=r.id
        LEFT JOIN private_record_texts p ON p.record_id=r.id WHERE pr.person_id=?
        ORDER BY coalesce(p.year,r.year) IS NULL,coalesce(p.year,r.year),r.id,pr.role,pr.via""", (pid,)):
        item = entries.setdefault(key, dict(id=key, title=title, kind=kind, year=year, scan=scan,
                                            roles=[], relationships=[]))
        roles = item["relationships" if via == "relationship" else "roles"]
        if (role or via) not in roles:
            roles.append(role or via)
    if rid and rid not in entries:
        raise ValueError("Record is not linked")
    if not entries:
        return dict(total=0, record=None, rows=[])
    if rid:
        offset = list(entries).index(rid)
    if offset >= len(entries):
        raise ValueError("Unknown record")
    items = list(entries.values())
    record = dict(items[offset])
    key = record["id"]
    row = con.execute("""
        SELECT coalesce(nullif(p.orig_text,''),r.orig_text) orig_text,
               coalesce(nullif(p.translation_text,''),r.translation_text) translation_text,
               coalesce(nullif(p.summary,''),r.summary) summary,
               coalesce(nullif(p.date_text,''),p.date_iso,nullif(r.date_text,''),r.date_iso) date,
               r.volume_id,v.title volume,v.archive,r.reading_note,r.reading_confidence,
               coalesce(m.marks_json,r.marks_json) marks
        FROM records r LEFT JOIN volumes v ON r.volume_id=v.id
        LEFT JOIN private_record_texts p ON p.record_id=r.id
        LEFT JOIN private_record_marks m ON m.record_id=r.id WHERE r.id=?""", (key,)).fetchone()
    record.update(row)
    record["marks"] = readable_marks(json.loads(record["marks"]))
    record["image"] = _image(root, key)
    start = offset // 40 * 40
    return dict(total=len(items), offset=offset, record=record, rows=items[start:start + 40], start=start)
