"""Read-only family explorer for a single private desk snapshot."""
from collections import Counter, defaultdict
import json

from .branches import fold, surname_forms


def _places(con):
    rows = con.execute("SELECT id,name,parent_place_id,country,lat,lon,extra_json FROM places ORDER BY id").fetchall()
    names = {key: name for key, name, *_ in rows}
    duplicates = Counter(names.values())
    result = {}
    for key, name, parent, country, lat, lon, extra in rows:
        meta = json.loads(extra)
        area = next((v for v in (meta.get("area"), meta.get("region"), meta.get("district"),
                                names.get(parent), country) if isinstance(v, str) and v.strip()), "?")
        label = name if duplicates[name] == 1 else f"{name} · {area} · {key}"
        if not (isinstance(lat, (float, int)) and isinstance(lon, (float, int))
                and -90 <= lat <= 90 and -180 <= lon <= 180):
            lat = lon = None
        result["p:" + key] = dict(label=label, area=area, lat=lat, lon=lon)
    result["?"] = dict(label="?", area="", lat=None, lon=None)
    return result


def _connection(kind, role):
    if role == "witness":
        return "witness"
    if kind == "marriage" and role in ("principal", "spouse", "bride", "groom"):
        return "marriage"
    if role == "principal" and kind in ("birth", "baptism", "residence"):
        return kind
    return "other"


def _spellings(project, data):
    aliases = {}
    for line in project.get("lineages") or []:
        if line.get("slug"):
            forms = surname_forms(line, data.get(line["slug"]) or {}, None)
            preferred = next((fold(v) for v in line.get("forms") or [] if v), None)
            for form in forms:
                aliases.setdefault(form, (preferred or min(forms), forms))
    return aliases


class Tree:
    def __init__(self, con, facts, groups, project, surnames):
        self.facts = facts
        self.gaps = {pid for pid, (_, _, missing) in facts.items() if missing}
        self.branches = {g["key"]: g for g in groups}
        self.places = _places(con)
        self.names, self.surname, self.spellings, self.search = {}, {}, {}, {}
        aliases = _spellings(project, surnames)
        for pid, name, surname, maiden, variants in con.execute("""
                SELECT id,full_name,surname,maiden_surname,name_variants_json FROM persons ORDER BY id"""):
            birth, death, _ = facts[pid]
            original = (maiden or surname or "").strip() or "?"
            form = fold(original).removesuffix(" (?)") or original
            canonical, forms = aliases.get(form, (form, {form}))
            self.surname[pid] = canonical
            self.spellings.setdefault(canonical, original)
            self.names[pid] = name or pid
            self.search[pid] = fold(" ".join(str(v) for v in (
                pid, name, surname, maiden, json.loads(variants), birth, death, *forms) if v))
        self._locations(con)
        self._families(con)

    def _locations(self, con):
        self.events = defaultdict(list)
        self.locations = defaultdict(lambda: defaultdict(set))
        self.guests = defaultdict(list)
        self.subjects = defaultdict(list)
        proofs = defaultdict(list)
        for event, rid in con.execute("""
                SELECT event_id,r.id FROM event_evidence x JOIN records r ON r.id=x.record_id ORDER BY r.id"""):
            proofs[event].append(rid)
        for pid, role, eid, kind, year, place, address in con.execute("""
                SELECT p.person_id,p.role,e.id,e.kind,e.year,coalesce(nullif(e.place_id,''),a.place_id),
                       coalesce(nullif(a.label,''),a.house_number)
                FROM event_participants p JOIN events e ON p.event_id=e.id
                LEFT JOIN addresses a ON a.id=e.address_id AND (a.place_id=e.place_id OR coalesce(e.place_id,'')='')
                WHERE e.status='accepted' ORDER BY e.year,e.id,p.person_id"""):
            if pid not in self.names:
                continue
            if proofs[eid]:
                if role in ("witness", "godparent"):
                    self.guests[eid].append((pid, role))
                elif role in ("principal", "spouse", "bride", "groom"):
                    self.subjects[eid].append(pid)
            if not place:
                continue
            key = "p:" + place
            self.places.setdefault(key, dict(label=place, area="?", lat=None, lon=None))
            self.locations[pid][key].add(_connection(kind, role))
            self.events[pid].append(dict(id=eid, role=role, kind=kind, year=year, place=key,
                                         address=address, records=proofs[eid]))
        for pid in self.names:
            if not self.locations[pid]:
                self.locations[pid]["?"] = set()
            self.search[pid] += " " + fold(" ".join(self.places[k]["label"] for k in self.locations[pid]))
        self.appearances = defaultdict(list)
        self.visitors = defaultdict(list)
        for eid, guests in self.guests.items():
            for pid in self.subjects.get(eid, []):
                for guest, role in guests:
                    if guest != pid:
                        self.appearances[guest, role].append((pid, eid))
                        self.visitors[pid].append((guest, role, eid))
        self.proofs = proofs

    def _families(self, con):
        parents = defaultdict(set)
        couples = set()
        self.edges = defaultdict(list)
        self.citations = defaultdict(list)
        for rid, record in con.execute("""
                SELECT relationship_id,r.id FROM relationship_evidence x
                JOIN records r ON r.id=x.record_id ORDER BY r.id"""):
            self.citations[rid].append(record)
        for rid, kind, a, b, role in con.execute("""
                SELECT id,kind,from_person_id,to_person_id,role FROM relationships
                WHERE status='accepted' AND kind IN ('parent_child','couple') ORDER BY id"""):
            if a not in self.names or b not in self.names or a == b:
                continue
            if kind == "couple":
                couples.add(tuple(sorted((a, b))))
            else:
                parents[b].add(a)
            if not self.citations.get(rid):
                self.gaps.update((a, b))
            self.edges[a].append((b, "couple" if kind == "couple" else "child", rid))
            self.edges[b].append((a, "couple" if kind == "couple" else role, rid))
        self.homes = defaultdict(set)
        self.families = {}
        children = {pair: [] for pair in couples}
        for child, adults in parents.items():
            children.setdefault(tuple(sorted(adults)), []).append(child)
        for adults, kids in children.items():
            self._family(adults, sorted(kids, key=self._age))
        for pid in self.names:
            if not self.homes[pid]:
                self._family((), [pid])

    def _age(self, pid):
        return self.facts[pid][0] or 9999, self.names[pid], pid

    def _family(self, adults, kids):
        members = (*adults, *kids)
        key = json.dumps(adults or (None, kids[0]), separators=(",", ":"))
        self.families[key] = (adults, kids, min(self._age(p)[0] for p in members))
        for pid in members:
            self.homes[pid].add(key)

    def select(self, filters):
        branch, surname, area, place, role = (filters.get(k) for k in ("branch", "surname", "area", "place", "role"))
        candidates = self.branches.get(branch, {}).get("ids", ()) if branch else self.names
        tokens = fold(filters.get("search")).split()
        result = {}
        for pid in candidates:
            if surname and self.surname[pid] != surname:
                continue
            if tokens and not all(s in self.search[pid] for s in tokens):
                continue
            # Intersect at the event location before projecting to people.
            hits = {key for key, roles in self.locations[pid].items()
                    if (not place or key == place) and (not area or self.places[key]["area"] == area)
                    and (not role or (roles == {"witness"} if role == "witness" else role in roles))}
            if hits:
                result[pid] = hits
        return result
