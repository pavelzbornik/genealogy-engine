"""Read-only family explorer for a single private desk snapshot."""
from collections import Counter, defaultdict
import json

from .branches import fold, surname_forms
from .desk_family import FamilyIndex
from .unnamed import reader_label


def _places(con):
    rows = con.execute("SELECT id,name,parent_place_id,country,lat,lon,extra_json FROM places ORDER BY id").fetchall()
    names = {key: name for key, name, *_ in rows}
    duplicates = Counter(names.values())
    result = {}
    for key, name, parent, country, lat, lon, extra in rows:
        meta = json.loads(extra)
        if not isinstance(meta, dict):
            meta = {}
        area = next((v for v in (meta.get("area"), meta.get("region"), meta.get("district"),
                                meta.get("departement"), meta.get("department"),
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
    if kind in ("residence", "census") and role in ("principal", "resident", "household_head", "spouse", "child"):
        return "residence"
    if role == "principal" and kind in ("birth", "baptism"):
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
        self.uncited = set()
        self.gaps = {pid for pid, (_, _, missing) in facts.items() if missing}
        self.branches = {g["key"]: g for g in groups}
        self.places = _places(con)
        self.names, self.surname, self.spellings, self.search = {}, {}, {}, {}
        self.aliases = _spellings(project, surnames)
        uncertain = set()
        for pid, name, surname, maiden, variants, reader_facts in con.execute("""
                SELECT p.id,p.full_name,p.surname,p.maiden_surname,p.name_variants_json,c.reader_facts_json
                FROM persons p LEFT JOIN person_computed c ON c.person_id=p.id ORDER BY p.id"""):
            birth, death, _ = facts[pid]
            original = (maiden or surname or "").strip() or "?"
            form = fold(original).removesuffix(" (?)") or original
            if original.startswith("(") or original.endswith(" (?)") or original == "??":
                uncertain.add(pid)
            canonical, forms = self.aliases.get(form, (form, {form}))
            self.surname[pid] = canonical
            self.spellings.setdefault(canonical, original)
            self.names[pid] = reader_label(name, reader_facts, project.get("locale"))
            self.search[pid] = fold(" ".join(str(v) for v in (
                name, surname, maiden, json.loads(variants), birth, death, *forms) if v))
        self.jurisdictions = defaultdict(list)
        self.parishes = {}
        for place, name, start, end, seat in con.execute("""
                SELECT place_id,name,from_year,to_year,seat_place_id FROM place_jurisdictions
                WHERE kind='parish' ORDER BY place_id,name,from_year"""):
            town = "p:" + place
            if town not in self.places:
                continue
            area = self.places[town]["area"]
            key = "j:" + json.dumps([seat or place, name, area], separators=(",", ":"))
            seat_label = self.places.get("p:" + (seat or place), self.places[town])["label"]
            self.parishes[key] = dict(area=area, label=f"{name} · {seat_label}")
            self.jurisdictions[town].append((key, start, end))
        self.bounds = {}
        for axis in ("lat", "lon"):
            coords = [v[axis] for v in self.places.values() if v[axis] is not None]
            if coords:
                self.bounds[axis] = min(coords), max(coords)
        self._locations(con)
        self._families(con)
        self.index = FamilyIndex(self, con, project, surnames, uncertain)
        self.options = dict(surname=self.spellings, branch={k: g["label"] for k, g in self.index.filters.items()},
                            area={p["area"]: p["area"] for p in self.places.values() if p["area"]},
                            place={k: p["label"] for k, p in self.places.items()})
        self.options["place"].update({k: p["label"] for k, p in self.parishes.items()})
        self.sorted_keys = {field: sorted(opts, key=lambda k: (fold(opts[k]), k))
                            for field, opts in self.options.items()}

    def _locations(self, con):
        self.events = defaultdict(list)
        self.locations = defaultdict(lambda: defaultdict(set))
        guests_by_event = defaultdict(list)
        subjects = defaultdict(list)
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
                    guests_by_event[eid].append((pid, role))
                elif role in ("principal", "spouse", "bride", "groom"):
                    subjects[eid].append(pid)
            if not place:
                continue
            key = "p:" + place
            self.places.setdefault(key, dict(label=place, area="?", lat=None, lon=None))
            self.locations[pid][key].add(_connection(kind, role))
            parishes = {j for j, start, end in self.jurisdictions.get(key, ())
                        if (start is None or year is not None and year >= start)
                        and (end is None or year is not None and year <= end)}
            self.events[pid].append(dict(id=eid, parishes=parishes, role=role, kind=kind, year=year, place=key,
                                         address=address, records=proofs[eid]))
        for pid in self.names:
            if not self.locations[pid]:
                self.locations[pid]["?"] = set()
            self.search[pid] += " " + fold(" ".join(self.places[k]["label"] for k in self.locations[pid]))
        self.appearances = defaultdict(list)
        self.visitors = defaultdict(list)
        for eid, guests in guests_by_event.items():
            for pid in subjects.get(eid, []):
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
                self.uncited.update((a, b))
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

    def picker(self, filters, offset):
        return self.index.page(filters, offset)

    def select(self, filters):
        branch, surname, area, place, role = (filters.get(k) for k in ("branch", "surname", "area", "place", "role"))
        candidates = self.index.filters.get(branch, {}).get("ids", ()) if branch else self.names
        tokens = fold(filters.get("search")).split()
        result = {}
        for pid in candidates:
            if surname and self.surname[pid] != surname:
                continue
            if tokens and not all(s in self.search[pid] or s == fold(pid) for s in tokens):
                continue
            # Intersect at the event location before projecting to people.
            locations = self.locations[pid]
            if place in self.parishes:
                locations = defaultdict(set)
                for event in self.events[pid]:
                    if place in event["parishes"]:
                        locations[event["place"]].add(_connection(event["kind"], event["role"]))
            elif place:
                locations = {place: locations[place]} if place in locations else {}
            if area:
                locations = {k: v for k, v in locations.items() if self.places[k]["area"] == area}
            if role == "witness" and (area or place) and any(v != {"witness"} for v in locations.values()):
                continue
            hits = {key for key, roles in locations.items()
                    if not role or (roles == {"witness"} if role == "witness" else role in roles)}
            if hits:
                result[pid] = hits
        return result

    def _event_matches(self, event, filters):
        area, place, role = (filters.get(k) for k in ("area", "place", "role"))
        return ((not area or self.places[event["place"]]["area"] == area)
                and (not place or place == event["place"] or place in event["parishes"])
                and (not role or _connection(event["kind"], event["role"]) == role))

    def _area(self, key):
        return (self.places.get(key) or self.parishes.get(key) or {}).get("area")

    def _person(self, pid):
        birth, death, _ = self.facts[pid]
        return dict(id=pid, name=self.names[pid], birth=birth, death=death, gap=pid in self.gaps)

    def _homes(self, ids):
        return {key for pid in ids for key in self.homes[pid]}

    def _home(self, key, matches, place):
        adults, kids, year = self.families[key]
        members = (*adults, *kids)
        focus = next(p for p in members if p in matches)
        address = next((e["address"] for p in members if p in matches for e in self.events.get(p, ())
                        if e["place"] == place and e["address"]
                        and _connection(e["kind"], e["role"]) == "residence"), None)
        return dict(key=key, adults=len(adults), children=len(kids), year=year if year != 9999 else None,
                    title=" & ".join(self.names[p] for p in (adults or kids)[:3]), address=address,
                    focus=focus, count=sum(pid in matches for pid in members), total=len(members))

    def choices(self, field, area, search, offset, limit=40):
        if field not in self.options:
            raise ValueError("Unknown filter")
        options = self.options[field]
        query = fold(search)
        keys = self.sorted_keys[field]
        if field == "place" and area:
            keys = [k for k in keys if self._area(k) == area]
        if query:
            keys = [k for k in keys if query in fold(options[k])]
        rows = [dict(key=k, label=options[k]) for k in keys[offset:offset + limit]]
        if field == "branch":
            for row in rows:
                row["kind"] = self.index.filters[row["key"]].get("kind")
        return dict(rows=rows, total=len(keys))

    def _markers(self, places):
        mapped = [k for k in places if self.places[k]["lat"] is not None]
        if not mapped:
            return []
        def positions(axis):
            values = [self.places[k][axis] for k in mapped]
            lo, hi = self.bounds[axis]
            return [(v - lo) / (hi - lo) if hi > lo else .5 for v in values]
        grid = defaultdict(list)
        for key, x, y in zip(mapped, positions("lon"), positions("lat")):
            grid[int(x * 9.99), int((1 - y) * 5.99)].append((key, x, 1 - y))
        markers = []
        for points in grid.values():
            keys, xs, ys = zip(*points)
            markers.append(dict(x=sum(xs) / len(keys), y=sum(ys) / len(keys), towns=len(keys),
                                place=keys[0], members=keys, count=len(set().union(*(places[k] for k in keys)))))
        return markers

    def report(self, filters, kind="groups", value="", offset=0, history_offset=0):
        f = dict(filters)
        moved = False
        for field in ("area", "branch", "surname", "place"):
            if f.get(field) and f[field] not in self.options[field]:
                del f[field]
                moved = True
        options = self.options
        matches = self.select(f)
        groups, places, surnames = defaultdict(set), defaultdict(set), Counter()
        for pid, keys in matches.items():
            name = self.surname[pid]
            surnames[name] += 1
            for key in keys:
                groups[name, key].add(pid)
                places[key].add(pid)
        names = sorted(surnames, key=self.index.keys.get)
        towns = sorted(places, key=lambda k: (-len(places[k]), k))
        bucket = (f.get("gs"), f.get("gp"))
        if kind == "graph" and value not in self.names:
            kind, moved = ("homes" if bucket in groups else "groups"), True
        if kind == "homes" and bucket not in groups:
            kind, moved = "groups", True
        out = dict(size=len(matches), population=len(self.names), households=len(self._homes(matches)),
                   unplaced=len(places.get("?", ())), mode=kind, moved_tree=moved, filters=f,
                   selected_area=self._area(f.get("place")),
                   branch_kind=self.index.filters.get(f.get("branch"), {}).get("kind"),
                   active={k: opts[f[k]] for k, opts in options.items() if f.get(k)},
                   options={k: self.choices(k, f.get("area"), "", 0) for k in options})
        def page(rows, render, limit=8):
            start = offset if offset < len(rows) else 0
            if start != offset:
                out["moved_tree"] = True
            out["page"] = dict(total=len(rows), offset=start, rows=[render(k) for k in rows[start:start + limit]])

        def counts(ids):
            return dict(count=len(ids), households=len(self._homes(ids)), gaps=len(ids & self.gaps))

        def group(pair):
            name, town = pair
            ids = groups[pair]
            homes = self._ordered_homes(ids)
            preview = [self._home(key, ids, town) for key in homes[:4]]
            return dict(surname=name, label=self.spellings[name], place=town, town=self.places[town]["label"],
                        preview=preview, **counts(ids))

        if kind == "groups":
            out["picker"] = self.picker(f, history_offset)
            rank = {key: i for i, key in enumerate(names)}
            page(sorted(groups, key=lambda pair: (rank[pair[0]], -len(groups[pair]), pair[1])), group)
        elif kind == "branches":
            rows = []
            for key, g in self.branches.items():
                ids = g["ids"] & matches.keys()
                if ids:
                    rows.append(dict(key=key, label=g["label"], parent=g.get("parent"), kind=g.get("kind"),
                                     surnames=len({self.surname[p] for p in ids}),
                                     places=len({k for p in ids for k in matches[p] if k != "?"}), **counts(ids)))
            page(rows, lambda r: r)
        elif kind == "places":
            out["markers"] = self._markers(places)
            areas = defaultdict(set)
            for key in towns:
                areas[self.places[key]["area"]].update(places[key])
            ordered = sorted(towns, key=lambda k: (self.places[k]["area"], self.places[k]["label"], k))
            for marker in out["markers"]:
                marker["label"] = self.places[marker["place"]]["label"]
                members = marker.pop("members")
                if f.get("cluster") == marker["place"]:
                    ordered = sorted(members, key=lambda k: (self.places[k]["area"], self.places[k]["label"], k))
                    out["cluster"] = True

            def town(k):
                info = self.places[k]
                return dict(key=k, label=info["label"], area=info["area"], mapped=info["lat"] is not None,
                            count=len(places[k]), area_count=len(areas[info["area"]]))
            page(ordered, town, 12)
        elif kind == "index":
            start = history_offset if history_offset < len(towns) else 0
            columns = towns[start:start + 6]
            out.update(columns=[dict(key=k, label=self.places[k]["label"]) for k in columns],
                       column_count=len(towns), column_start=start)
            page(names, lambda k: dict(key=k, label=self.spellings[k],
                                      cells=[counts(groups.get((k, place), set())) for place in columns]))
        elif kind == "people":
            query = f.get("search", "").strip()
            page(sorted(matches, key=lambda k: (k != query, self.names[k], self._age(k))),
                 lambda k: dict(self._person(k), place=self.places[min(matches[k])]["label"]))
        elif kind in ("homes", "graph"):
            homes = []
            if bucket in groups:
                ids = groups[bucket]
                homes = self._ordered_homes(ids)
                out["group_label"] = [self.spellings[bucket[0]], self.places[bucket[1]]["label"]]
            if kind == "homes":
                page(homes, lambda key: self._home(key, ids, bucket[1]))
            else:
                center = f.get("center") or value
                if center not in self.names:
                    center = value
                    out["moved_tree"] = True
                key = f.get("home")
                if key not in self.homes[center]:
                    if key:
                        out["moved_tree"] = True
                    key = min(self.homes[center], key=lambda k: (-len(self.families[k][1]), k))
                out["household"] = self._home(key, groups[bucket] if key in homes else {center}, bucket[1])
                if key in homes and homes.index(key) + 1 < len(homes):
                    out["next_home"] = self._home(homes[homes.index(key) + 1], ids, bucket[1])
                out.update(self._graph(center, key, value, matches, offset, history_offset, f))
        else:
            raise ValueError("Unknown tree view")
        return out

    def _ordered_homes(self, ids):
        return sorted(self._homes(ids), key=lambda k: (self.families[k][2], k))

    def _leads(self, pid, matches):
        seen = set()
        for guest, role, eid in self.visitors.get(pid, ()):
            for other, event in self.appearances[guest, role]:
                if (event == eid or other == pid or other in seen or self.homes[other] & self.homes[pid]):
                    continue
                pair = next(([a, b] for a in self.proofs[eid] for b in self.proofs[event] if a != b), None)
                if pair:
                    seen.add(other)
                    yield dict(person=self._person(other), guest=self.names[guest], role=role,
                               records=pair, outside=other not in matches)
                if len(seen) == 4:
                    return

    def _graph(self, center, key, value, matches, offset, history_offset, filters):
        adults, kids, _ = self.families[key]
        start = offset if offset < len(kids) else 0
        levels = {p: 0 for p in adults[:4]}
        levels.update({p: 1 for p in kids[start:start + 8]})
        levels.setdefault(center, 0 if center in adults else 1)
        # Keep the household in place while inspecting one of its members.
        # Each adjacent generation gets a bounded number of additional cards.
        for pid, level in list(levels.items()):
            for other, role, _ in self.edges[pid]:
                if other in levels or (role == "child" and pid in adults):
                    continue
                if len(levels) >= 24:
                    break
                levels[other] = level + (1 if role == "child" else 0 if role == "couple" else -1)
        links = [dict(id=rid, a=p, b=other, couple=role == "couple", cited=bool(self.citations.get(rid)))
                 for p in levels for other, role, rid in self.edges[p]
                 if other in levels and (role == "child" or (role == "couple" and p < other))]
        nodes = [dict(self._person(p), level=level, outside=p not in matches) for p, level in levels.items()]
        relatives = self.edges[value]
        def step(up):
            for pid, role, _ in relatives:
                if role == "couple" or (role == "child") == up:
                    continue
                # Move the window towards the adjoining household, if recorded.
                home = next((h for h in sorted(self.homes[pid])
                             if (pid in self.families[h][1]) == up), key if key in self.homes[pid] else "")
                return dict(id=pid, home=home)

        rows = [dict(self._person(p), role=role, records=self.citations.get(rid, [])[:4], outside=p not in matches)
                for p, role, rid in relatives[history_offset:history_offset + 8]]
        def event_rank(event):
            return not self._event_matches(event, filters), event["place"] != filters.get("gp")

        events = [dict(id=e["id"], kind=e["kind"], year=e["year"], role=e["role"], address=e["address"],
                       records=e["records"][:4], place=self.places[e["place"]]["label"])
                  for e in sorted(self.events.get(value, []), key=event_rank)[:8]]
        return dict(earlier=step(True), later=step(False), uncited=value in self.uncited,
                    graph=dict(home=key, center=center, nodes=nodes, links=links,
                               siblings=len(kids), offset=start, missing_parent=len(adults) == 1),
                    events=events, leads=list(self._leads(value, matches)), outside=value not in matches,
                    relatives=dict(rows=rows, total=len(relatives)))
