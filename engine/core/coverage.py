"""Unified research coverage and prioritized worklist over engine.sqlite (replaces legacy pokryti.py).

Leverages CSP-inferred birth/death search windows (`est_birth_min..est_birth_max`) and
time-bounded place jurisdictions so agents immediately know WHICH years and WHICH parish book to search.
"""
from __future__ import annotations

import json
import glob
import hashlib
import os
import sys
import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Set, Union
from .side_records import record_of
from .vocab import CENSUS_KEY_RE, CENSUS_MARKER_RE, canonical_side_match
from .storage import write_json_atomic
from .layout import folder as layout_folder, main_checkout, parishes_file
import re
import unicodedata
from collections import deque

# Every key of a `coverage --json` queue row, with the text `coverage --help` prints. Rows always have all of them,
# with null where there is no value. The Czech keys stay until every workspace has moved to the English ones (#17).
ROW_KEYS = {
    "priority": "1 (conflict) to 50, lower first; null when the person has a documented birth and an FS ID",
    "person_id": "person ID",
    "full_name": "name",
    "kekule": "ancestor number (1 = root person), null outside the direct line",
    "status": "best evidence for the person: doc, prob, fam, mh, unk",
    "birth_year": "birth year, null when unknown",
    "est_birth_window": "[from, to] inferred birth years",
    "next_step": "text of the first step to do (same as step_text)",
    "profile_url": "website path",
    "source_hints": "[text] extra sources worth trying",
    "id": "same as person_id",
    "gid": "ID in the tree the workspace was migrated from, else person_id",
    "name": "same as full_name",
    "by": "same as birth_year",
    "k": "same as kekule",
    "blood": "true for a blood relative",
    "fs": "FamilySearch ID",
    "zaznamy": "Czech key of record_count",
    "zapisy": "Czech key of record_ids",
    "scitani_ctena": "Czech key of census_read",
    "scitani_chybi": "Czech key of census_missing",
    "census_searched": "[[year, place, log_id]] searched without a result",
    "census_not_online": "[[year, place]] lost or not online",
    "census_houses_read": "[[year, place, [houses]]] houses already read for a missing year",
    "kroky": "Czech key of steps",
    "krok": "Czech key of step",
    "popis": "Czech key of step_text",
    "historie_badani": "Czech key of research_history {pokusy, bez_nalezu, mozne_zminky}",
    "place_id": "place that --by archive files the person under: birth, else death, residence, any other event",
    "place": "its catalogue name, or the text as written when the catalogue does not know it",
    "record_count": "number of records linked to the person",
    "record_ids": "[record ID]",
    "census_read": "[year] censuses read",
    "census_missing": "[[year, place]] censuses still to read",
    "steps": "[[step, text]] everything to do, 1 to 5",
    "step": "first step to do, 1 to 5; an unknown step 2 gives way to a later step",
    "step_text": "its text",
    "research_history": "{attempts, no_result, possible_mentions} from the search log, null without entries",
}
ENGLISH_KEYS = {"record_count": "zaznamy", "record_ids": "zapisy", "census_read": "scitani_ctena",
                "census_missing": "scitani_chybi", "steps": "kroky", "step": "krok", "step_text": "popis"}
STEP_2_UNKNOWN = "Step 2 is unknown: no FamilySearch snapshot was found, so nothing says which profiles were read."
STEP_2_UNREAD = "přečíst připojené zdroje a shody (snapshot nečten)"


def complete_row(row):
    """`row` with every key of ROW_KEYS in that order: English names beside the Czech ones, None where empty."""
    row = dict(row, **{english: row.get(czech) for english, czech in ENGLISH_KEYS.items()})
    history = row.get("historie_badani")
    if history:
        row["research_history"] = {"attempts": history["pokusy"], "no_result": history["bez_nalezu"],
                                   "possible_mentions": history["mozne_zminky"]}
    return {key: row.get(key) for key in ROW_KEYS}


CENSUS_YEARS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ontology",
                                 "census_years.json")
_CALENDAR: Dict[str, Any] = {}


def census_calendar():
    """Census years per country code (engine/ontology/census_years.json): {country: {years, lost, regions}}."""
    if not _CALENDAR:
        with open(CENSUS_YEARS_PATH, encoding="utf-8") as f:
            _CALENDAR.update(json.load(f)["countries"])
    return _CALENDAR


def census_rule(country, admin_code, departement, year):
    """(census years, lost years) that apply to a place of `country` in `year`, or None when the country has no
    calendar. A region entry (by admin_code prefix or departement) replaces the country's years up to its `until`."""
    entry = census_calendar().get((country or "").upper())
    if not entry:
        return None
    for region in entry.get("regions") or ():
        if year <= region.get("until", 9999) and (
                any(str(admin_code or "").startswith(p) for p in region.get("admin_code_prefix") or ())
                or (departement and departement in (region.get("departement") or ()))):
            return set(region["years"]), set(region.get("lost") or ())
    return set(entry["years"]), set(entry.get("lost") or ())


def census_candidate_years():
    """Every census year any calendar knows, for trying each one against the person's place in that year."""
    cal = census_calendar()
    return {y for e in cal.values() for part in [e] + list(e.get("regions") or ()) for y in part["years"]}


CZ_CENSUS_YEARS = tuple(census_calendar()["CZ"]["years"])


def census_year(key):
    """Census year of a record key: the part right after "_scitani_" or "_census_"
    ("x_scitani_1900_cp13", "x_census_1900_cp13"), else the last year part after it
    ("x_scitani_family_1900", "x_census_house_1850_owner_1910"). None without either marker."""
    text = key or ""
    m = CENSUS_KEY_RE.search(text)
    if m:
        return int(m.group(1))
    marker = CENSUS_MARKER_RE.search(text)
    if not marker:
        return None
    later = re.findall(r"(?<=_)(1[89]\d\d)(?=_|$)", text[marker.end():])
    return int(later[-1]) if later else None


def record_census_year(key, year, volume):
    """Census year of a census record: `_scitani_` keys (unchanged) and explicit `_census_<YYYY>` keys first, then
    the record's date year, then its census volume's `year`, then the loose `_census_` trailing-year fallback."""
    text = key or ""
    if "_scitani_" in text or CENSUS_KEY_RE.search(text):
        cy = census_year(text)
        if cy:
            return cy
    if isinstance(year, int) and not isinstance(year, bool):
        return year
    volume = volume if isinstance(volume, dict) else {}
    vy = volume.get("year")
    if isinstance(vy, int) and not isinstance(vy, bool):
        return vy
    return census_year(text)


def _census_volumes(con):
    return {r["id"]: json.loads(r["extra_json"] or "{}") for r in con.execute("SELECT id, extra_json FROM volumes")}


def _fold(t):
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


def _year_of(d):
    m = re.search(r"\d{4}", d or "")
    return int(m.group(0)) if m else None


def _place_name(text):
    """"Lhota 48" -> "Lhota", "Nová Ves 46, Okres" -> "Nová Ves"."""
    m = re.match(r"^\s*([^\d,(]+)", text or "")
    return re.sub(r"\s+(?:čp|č|No)\.?$", "", m.group(1).strip()) if m else ""


class PlaceCatalogue:
    """Map raw place text to a place of the workspace catalogue (data/places.json, `places` table).

    A text resolves when, after house numbers and anything after a comma are dropped, it or one part of a
    "Name/ OtherName" spelling equals the folded name, an alias or a historical name of exactly one place, or
    fully matches exactly one place's `declension_re`. Anything else stays unresolved.
    """

    def __init__(self, rows):
        self._names: Dict[str, str] = {}
        self._folded: Dict[str, Set[str]] = defaultdict(set)
        self._patterns: List[tuple] = []
        self._not_online: Dict[str, Any] = {}
        self._region: Dict[str, tuple] = {}
        self._pattern_hits: Dict[str, Optional[str]] = {}    # names and patterns never change after this
        exact: Dict[str, Set[str]] = defaultdict(set)
        for row in rows:
            pid = row["id"]
            self._names[pid] = row.get("name") or pid
            self._region[pid] = (row.get("country"), row.get("admin_code"), row.get("departement"))
            names = [row.get("name") or pid] + list(row.get("aliases") or [])
            for hist in row.get("historical_names") or []:
                names.append(hist.get("name") if isinstance(hist, dict) else hist)
            for name in names:
                key = _fold(str(name or "")).strip()
                if key:
                    exact[key].add(pid)
                    self._folded[pid].add(key)
            if row.get("declension_re"):
                try:
                    self._patterns.append((pid, re.compile(row["declension_re"], re.I)))
                except re.error:
                    pass
            if row.get("census_not_online"):
                self._not_online[pid] = row["census_not_online"]
        self._exact = {key: next(iter(ids)) for key, ids in exact.items() if len(ids) == 1}
        self._ambiguous = {key for key, ids in exact.items() if len(ids) > 1}

    @classmethod
    def from_db(cls, con):
        rows = []
        for r in con.execute("SELECT id, name, country, admin_code, aliases_json, historical_names_json, extra_json "
                             "FROM places"):
            extra = json.loads(r["extra_json"] or "{}")
            rows.append(dict(id=r["id"], name=r["name"], country=r["country"], admin_code=r["admin_code"],
                             departement=extra.get("departement"), aliases=json.loads(r["aliases_json"] or "[]"),
                             historical_names=json.loads(r["historical_names_json"] or "[]"),
                             declension_re=extra.get("declension_re") or extra.get("re"),
                             census_not_online=extra.get("census_not_online")))
        catalogue = cls(rows)
        for r in con.execute("SELECT extra_json FROM volumes"):
            vol = json.loads(r["extra_json"] or "{}")
            if vol.get("kind") == "census" and vol.get("online") is False and vol.get("place_id") \
                    and isinstance(vol.get("year"), int):
                catalogue.mark_not_online(vol["place_id"], vol["year"])
        return catalogue

    def mark_not_online(self, pid, year):
        current = self._not_online.get(pid)
        if current is not True:
            self._not_online[pid] = sorted(set(current or []) | {year})

    def exact(self, text):
        """Place ID whose name, alias or historical name is exactly `text` (folded), or None."""
        return self._exact.get(_fold(text).strip())

    def _match(self, part):
        key = _fold(part).strip()
        if not key or key in self._ambiguous:
            return None
        if key in self._exact:
            return self._exact[key]
        if part not in self._pattern_hits:
            stems = _stems(part) + _stems(key)
            ids = {pid for pid, pat in self._patterns if any(pat.fullmatch(stem) for stem in stems)}
            self._pattern_hits[part] = ids.pop() if len(ids) == 1 else None
        return self._pattern_hits[part]

    def resolve(self, text):
        text = text or ""
        if _fold(text).strip() in self._ambiguous:
            return None
        pid = self.exact(text)            # a full catalogue name such as "Name (District)" or "Name 1"
        if pid:
            return pid
        base = _place_name(text)
        pid = self._match(base)
        if pid or "/" not in base:
            return pid
        ids = {self._match(part.strip()) for part in base.split("/")} - {None}
        return ids.pop() if len(ids) == 1 else None

    def name(self, pid):
        return self._names.get(pid, pid)

    def has(self, pid):
        return pid in self._names

    def census_rule(self, pid, year):
        """(census years, lost years) for this place in `year` from its country, or None (no calendar)."""
        return census_rule(*self._region[pid], year) if pid in self._region else None

    def not_online(self, pid, year):
        marker = self._not_online.get(pid)
        return marker is True or (isinstance(marker, list) and year in marker)

    def query_names(self, query):
        """Folded names to look for when filtering by `query`: the query itself plus every name of its place."""
        pid = self.resolve(query)
        return {_fold(query)} | (self._folded[pid] if pid else set())


def _stems(text):
    """`text` whole and without a short ending of up to three letters. A place's declension_re has to match one of
    them in full: workspace patterns are often stems ("Name Ostrov" for "Name Ostrovci")."""
    stems = []
    for cut in range(4):                  # try each ending so the pattern's alternatives can backtrack
        stem, ending = (text[:-cut], text[-cut:]) if cut else (text, "")
        if stem and re.fullmatch(r"[^\W\d_]*", ending):
            stems.append(stem)
    return stems


def _canon(text, places):
    """Place text with its leading place name replaced by the catalogue name, and the place ID (or None)."""
    if not places or not text:
        return text, None
    pid = places.resolve(text)
    if not pid:
        return text, None
    if places.exact(text):
        return places.name(pid), pid
    # _place_name(text) is a prefix of the first name-like run; whatever follows it (" čp. 13") stays.
    start = re.match(r"^\s*", text).end()
    return places.name(pid) + text[start + len(_place_name(text)):].rstrip(), pid


def _sheet_place(key, titles):
    """What a census sheet covers, from its record title ("Sčítání 1900: Křepice čp. 13" -> "Křepice čp. 13")."""
    return (titles.get(key, "").split(":", 1)[-1].strip()) or key


def _distances(people):
    root = next((i for i, p in people.items() if p.get("k") == 1), None)
    dist, q = {}, deque([(root, 0)] if root else [])
    while q:
        i, d = q.popleft()
        if i in dist or i not in people:
            continue
        dist[i] = d
        p = people[i]
        for j in p.get("parents", []) + p.get("children", []) + [s["id"] for s in p.get("spouses", [])]:
            q.append((j, d + 1))
    return dist


def load_parishes(root):
    """Village -> parish record from the workspace's parish file (layout.parishes_file, the same file cz/parishes.py
    uses): data/fary.json while it uses the Czech names, data/parishes.json in an English one, else the other one if
    only it exists.
    Only the parish name is read here, so only that key is given its English name (fara -> parish)."""
    path = parishes_file(root)
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {village: {("parish" if k == "fara" else k): v for k, v in rec.items()} for village, rec in data.items()}


def _same_place(search, pid, text):
    """Whether a logged census search covers the place coverage suggests for that year. No place on either side
    counts as the same place; a catalogue place on only one side does not."""
    if not text or not (search.get("place_id") or search.get("place")):
        return True
    if search.get("place_id") or pid:
        return search.get("place_id") == pid
    return _fold(_place_name(search.get("place") or "")) == _fold(_place_name(text))


def worklist_rows(people, records, snapshot, parishes, census_years_override=None, places=None, searches=None, houses=None):
    """One row per deceased person of the connected family with what is done and the steps left. Direct ancestors come
    first, then blood relatives, then people related by marriage, the closest first.

    `places` (a PlaceCatalogue) turns place text into catalogue names. `searches` maps a person ID to logged census
    searches without a result ({year, place_id, place, log_id}); such a year goes to `census_searched` instead of
    `scitani_chybi`, and a year whose place has no census online goes to `census_not_online`. `houses` maps
    (place ID, year) to house numbers already read; a missing year in that place lists them in `census_houses_read`.
    """
    census_list = tuple(census_years_override) if census_years_override is not None else CZ_CENSUS_YEARS
    # a year counts when the person's place that year held a census (census_years.json); with no known place or
    # no calendar for its country, the workspace list decides
    candidates = sorted(set(census_list) | census_candidate_years()) if places else census_list
    searches = searches or {}
    houses = houses or {}

    def main_place(p):
        ids = p.get("place_ids") or {}
        spots = [(ids.get(kind), (p.get(kind) or ["", ""])[1]) for kind in ("birth", "death", "resi")]
        spots = [(pid or (places.resolve(text) if places else None), text) for pid, text in spots]
        spots.append((ids.get("event"), ""))
        pid = next((pid for pid, _ in spots if pid), None)
        if pid:
            return pid, places.name(pid) if places else None
        return None, next((_place_name(text) or text for _, text in spots if text), None)

    def place_of(text):
        pid = places.resolve(text) if places else None
        return (places.name(pid) if pid else _place_name(text)), pid

    titles = {z["klic"]: z.get("nazev", "") for z in records}
    census_records = {z["klic"]: census_year(z["klic"]) or z.get("rok") for z in records
               if z.get("druh") == "S" and (census_year(z["klic"]) or z.get("rok"))}
    census_place = {z["klic"]: z["place_id"] for z in records if z.get("place_id")}
    read_by_person = {i: {census_records[r]: r for r in p.get("records", []) if r in census_records} for i, p in people.items()}
    dist = _distances(people)
    rows = []
    for i, p in people.items():
        if p.get("living"):
            continue
        by, dy = p.get("by"), _year_of((p.get("death") or ["", ""])[0])
        steps = []
        if not p.get("fs"):
            relatives = [people[x] for x in p.get("parents", []) + [s["id"] for s in p.get("spouses", [])] if people.get(x, {}).get("fs")]
            hint = ", ".join(f"{r['name']} má FS ID {r['fs']}" for r in relatives[:2])
            steps.append((1, "dohledat na FamilySearch" + (f" ({hint})" if hint else "")))
        elif snapshot is None:
            steps.append((2, STEP_2_UNREAD))
        else:
            # a channel counts only when at least one run read it (else it was off); 0 matches still means read
            unread = [label for label, channel, enabled in (
                ("zdroje", "sources", True),
                ("shody záznamů", "record_matches_read", bool(snapshot.get("record_matches_read"))),
                ("shody MyHeritage", "myheritage", bool(snapshot.get("myheritage"))))
                if enabled and p["fs"] not in snapshot.get(channel, {})]
            if unread:
                steps.append((2, "přečíst na FS: " + ", ".join(unread) + " (sloučené snapshoty je nemají)"))
        missing_census, searched_census, offline, houses_read = [], [], [], []
        for y in candidates if by else ():
            if not (by <= y and (dy or by + 90) >= y) or y in read_by_person.get(i, {}):
                continue
            where, place_text, pid = "", "", None
            # a spouse only after the wedding (from age 25 when it has no date), parents only until it
            spouses = [s["id"] for s in p.get("spouses", [])
                       if (_year_of(s.get("marr")) or 0) and _year_of(s["marr"]) <= y or not _year_of(s.get("marr")) and y - by >= 25]
            married = any((_year_of(s.get("marr")) or 9999) < y for s in p.get("spouses", []))
            household = spouses + ([] if married else p.get("parents", []))
            for j in household:
                if y in read_by_person.get(j, {}):
                    place_text, pid = _canon(_sheet_place(read_by_person[j][y], titles), places)
                    if not pid and places and places.has(census_place.get(read_by_person[j][y])):
                        pid = census_place[read_by_person[j][y]]          # the title does not name a place: use the volume
                        place_text = places.name(pid)
                    where = f"{place_text} (domácnost {people[j]['name']})"
                    break
            if not where:                                  # a child born around the census year shows where the family lived
                for c in sorted(p.get("children", []), key=lambda c: abs((people.get(c, {}).get("by") or 0) - y)):
                    d = people.get(c, {})
                    if d.get("by") and y - 3 <= d["by"] <= y + 1 and _place_name((d.get("birth") or ["", ""])[1]):
                        place_text, pid = place_of(d["birth"][1])
                        where = f"{place_text} (rodiště dítěte {d['name']})"
                        break
            if not where and _place_name(p.get("resi", ["", ""])[1]) and abs((_year_of(p["resi"][0]) or -99) - y) <= 10:
                place_text, pid = place_of(p["resi"][1])
                where = f"{place_text} (bydliště)"
            if not where and _place_name(p.get("birth", ["", ""])[1]) and y - by <= 10:
                place_text, pid = place_of(p["birth"][1])
                where = f"{place_text} (rodiště)"
            if not where and dy and _place_name(p.get("death", ["", ""])[1]) and dy - y <= 10:
                place_text, pid = place_of(p["death"][1])
                where = f"{place_text} (místo úmrtí)"
            rule = places.census_rule(pid, y) if pid and places else None
            if (y not in rule[0]) if rule else (y not in census_list):
                continue                                 # no census in that place's country that year
            hit = next((s for s in searches.get(i, ()) if s.get("year") == y and not s.get("houses")
                        and _same_place(s, pid, place_text)), None)
            if hit:
                searched_census.append((y, where or hit.get("place") or "obec neznámá", hit.get("log_id")))
                continue
            if rule and y in rule[1] or pid and places and places.not_online(pid, y):   # lost name lists too
                offline.append((y, where))
                continue
            missing_census.append((y, where or "obec neznámá"))
            if pid and (pid, y) in houses:
                houses_read.append((y, where, houses[(pid, y)]))
        known = [(y, where) for y, where in missing_census if where != "obec neznámá"]
        if known:
            steps.append((3, "; ".join(f"sčítání {y}, {where}" for y, where in known)))
        birthplace = _place_name((p.get("birth") or ["", ""])[1])
        if not p.get("records") and by and birthplace in parishes:
            steps.append((4, f"křest {by}: fara {parishes[birthplace].get('parish', birthplace)} (obec {birthplace})"))
        if not steps:
            steps.append((5, "zatím bez stopy"))
        steps.sort()
        # an unknown step 2 stays listed, but it must not hide a later step that is known to be open
        first = steps[1] if steps[0][1] == STEP_2_UNREAD and len(steps) > 1 else steps[0]
        place_id, place = main_place(p)
        group = 0 if p.get("k") else 1 if p.get("blood") else 2
        rows.append(dict(id=i, gid=p.get("gid") or i, name=p["name"], by=by, k=p.get("k"), blood=bool(p.get("blood")),
                         fs=p.get("fs"), zaznamy=len(p.get("records", [])), zapisy=list(p.get("records", [])),
                         scitani_ctena=sorted(read_by_person.get(i, {})), scitani_chybi=missing_census,
                         census_searched=searched_census, census_not_online=offline,
                         census_houses_read=houses_read,
                         kroky=steps, krok=first[0], popis=first[1], place_id=place_id, place=place,
                         _order=(group, p.get("k") or 0, dist.get(i, 99), by or 9999, p["name"])))
        if p.get("historie_badani"):
            rows[-1]["historie_badani"] = p["historie_badani"]
    rows.sort(key=lambda r: r["_order"])
    for r in rows:
        del r["_order"]
    return rows


# The old Czech names, kept until every known workspace uses the English ones (issue #17)
SCITANI, KLIC_SCITANI = CZ_CENSUS_YEARS, CENSUS_KEY_RE


def stav(people, zaznamy, snapshot, fary, *args, **kwargs):
    """Old name of worklist_rows, with its old argument names."""
    return worklist_rows(people, zaznamy, snapshot, fary, *args, **kwargs)


def build_coverage(con: sqlite3.Connection, limit: Optional[int] = None, root: Optional[str] = None,
                   snapshots: Optional[str] = None, legacy_before=None) -> Dict[str, Any]:
    """Compute prioritized research worklist across the connected family (`in_main_component=1`)."""
    persons = [
        dict(r)
        for r in con.execute("""
            SELECT p.id, p.full_name, p.familysearch_id,
                   pc.is_direct_ancestor, pc.primary_kekule, pc.is_blood, pc.is_living,
                   pc.derived_status, pc.birth_year, pc.birth_place_id, pc.death_year,
                   pc.est_birth_min, pc.est_birth_max, pc.has_conflict, pc.profile_url
            FROM persons p
            JOIN person_computed pc ON pc.person_id = p.id
            WHERE pc.in_main_component = 1
            ORDER BY CASE WHEN pc.is_direct_ancestor=1 THEN 0 WHEN pc.is_blood=1 THEN 1 ELSE 2 END,
                     COALESCE(pc.primary_kekule, 999999), COALESCE(pc.birth_year, 9999), p.id
        """)
    ]

    # Track documented event kinds per person
    doc_kinds: Dict[str, Set[str]] = defaultdict(set)
    for r in con.execute("""
        SELECT ep.person_id, e.kind
        FROM event_participants ep
        JOIN events e ON e.id = ep.event_id
        JOIN event_evidence ee ON ee.event_id = e.id
        WHERE e.status = 'accepted' AND ee.confidence = 'doc' AND ep.role IN ('principal', 'groom', 'bride')
    """):
        doc_kinds[r["person_id"]].add(r["kind"])

    # Places & jurisdictions for actionable parish hints
    places: Dict[str, str] = {}
    place_countries: Dict[str, str] = {}
    for r in con.execute("SELECT id, name, country FROM places"):
        places[r["id"]] = r["name"]
        place_countries[r["id"]] = (r["country"] or "").upper()
    jurs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in con.execute("SELECT place_id, kind, name, from_year, to_year FROM place_jurisdictions"):
        jurs[r["place_id"]].append(dict(r))

    # Active hard/soft reasoner findings per person
    hard_persons: Set[str] = set()
    for r in con.execute("SELECT entity_ids_json FROM reasoner_findings WHERE severity='hard'"):
        for eid in json.loads(r["entity_ids_json"] or "[]"):
            hard_persons.add(eid)

    backfill_records = con.execute(
        "SELECT COUNT(*) FROM records WHERE extraction_state='legacy_backfill'"
    ).fetchone()[0]

    items: List[Dict[str, Any]] = []
    summary = {
        "total_main_family": len(persons),
        "documented": 0,
        "missing_birth_doc": 0,
        "missing_fs_id": 0,
        "with_inferred_window": 0,
        "with_hard_conflict": 0,
        "legacy_backfill_records": backfill_records,
    }

    for p in persons:
        pid = p["id"]
        dk = doc_kinds.get(pid, set())
        has_birth_doc = bool(dk & {"birth", "baptism"})
        if p["derived_status"] == "doc":
            summary["documented"] += 1
        if not has_birth_doc and not p["is_living"]:
            summary["missing_birth_doc"] += 1
        if not p["familysearch_id"] and not p["is_living"]:
            summary["missing_fs_id"] += 1
        if p["birth_year"] is None and p["est_birth_min"] and p["est_birth_max"]:
            summary["with_inferred_window"] += 1
        if pid in hard_persons or p["has_conflict"]:
            summary["with_hard_conflict"] += 1

        next_step = None
        priority = 100
        if pid in hard_persons or p["has_conflict"]:
            next_step = "Resolve hard ontology/date conflict"
            priority = 1
        elif not has_birth_doc and not p["is_living"]:
            yr_hint = (
                str(p["birth_year"])
                if p["birth_year"]
                else (f"{p['est_birth_min']}..{p['est_birth_max']} (inferred)" if p["est_birth_min"] and p["est_birth_max"] else "year unknown")
            )
            pl_id = p.get("birth_place_id")
            pl_hint = places.get(pl_id, "") if pl_id else ""
            parish_hint = ""
            if pl_id and pl_id in jurs and (p["birth_year"] or p["est_birth_min"]):
                ref_y = p["birth_year"] or p["est_birth_min"]
                matched = [j["name"] for j in jurs[pl_id] if (not j["from_year"] or ref_y >= j["from_year"]) and (not j["to_year"] or ref_y <= j["to_year"])]
                if matched:
                    parish_hint = f" [parish: {', '.join(sorted(set(matched))[:2])}]"
            next_step = f"Find birth/baptism record ({yr_hint}{' in ' + pl_hint if pl_hint else ''}{parish_hint})"
            priority = 10 if p["is_direct_ancestor"] else (20 if p["is_blood"] else 40)
        elif not p["familysearch_id"] and not p["is_living"]:
            next_step = "Match or create FamilySearch ID"
            priority = 30 if p["is_direct_ancestor"] else 50

        if next_step:
            source_hints: List[str] = []
            pl_id = p.get("birth_place_id")
            ctry = place_countries.get(pl_id, "") if pl_id else ""
            b_lo = p["birth_year"] if p["birth_year"] is not None else p["est_birth_min"]
            b_hi = p["birth_year"] if p["birth_year"] is not None else p["est_birth_max"]
            if (
                not has_birth_doc
                and not p["is_living"]
                and ctry == "CZ"
                and b_lo is not None
                and b_hi is not None
                and b_lo <= 1735
                and b_hi >= 1640
            ):
                source_hints.append(
                    "Tereziánský katastr český (1713–1757, Bohemia only, landed householders only; "
                    "Národní archiv digitalnibadatelna.nacr.cz)"
                )
            item = {
                "priority": priority,
                "person_id": pid,
                "full_name": p["full_name"],
                "kekule": p["primary_kekule"],
                "status": p["derived_status"],
                "birth_year": p["birth_year"],
                "est_birth_window": [p["est_birth_min"], p["est_birth_max"]] if p["est_birth_min"] and p["est_birth_max"] else None,
                "next_step": next_step,
                "profile_url": p["profile_url"],
            }
            if source_hints:
                item["source_hints"] = source_hints
            items.append(item)

    items.sort(key=lambda x: (x["priority"], x["kekule"] or 999999, x["birth_year"] or 9999, x["person_id"]))
    prior = {item["person_id"]: item for item in items}
    source = find_snapshots(root, snapshots)
    read, files = read_snapshots(source["paths"], snapshot_cache_path(con)) if source["paths"] else (None, 0)
    rows = coverage_rows(con, root, legacy_before=legacy_before, snapshot=read)
    basics = {p["id"]: dict(kekule=p["primary_kekule"], status=p["derived_status"], birth_year=p["birth_year"],
                            est_birth_window=[p["est_birth_min"], p["est_birth_max"]]
                            if p["est_birth_min"] and p["est_birth_max"] else None,
                            profile_url=p["profile_url"]) for p in persons}
    items = [complete_row(dict(basics[row["id"]], **dict(prior.get(row["id"], {}), **row, person_id=row["id"],
                                                         full_name=row["name"], next_step=row["popis"])))
             for row in rows]
    by_step: Dict[str, Optional[int]] = {str(s): 0 for s in (1, 2, 3, 4, 5)}
    for item in items:
        krok = str(item.get("krok", 5))
        by_step[krok] = by_step.get(krok, 0) + 1
    if read is None:
        by_step["2"] = None
    summary["by_step"] = by_step
    return {
        "summary": summary,
        "snapshots": {"step_2": "unknown" if read is None else "known", "from": source["from"], "files": files},
        "queue_total": len(items),
        "queue": items[:limit] if limit else items,
    }


def filter_coverage_queue(
    items: List[Dict[str, Any]],
    *,
    surname: Optional[str] = None,
    step: Optional[int] = None,
    place: Union[str, Sequence[str], None] = None,
    places: Optional[PlaceCatalogue] = None,
) -> List[Dict[str, Any]]:
    """Filter coverage queue rows by surname, step number (1..5), and/or place substring (any of several).

    With a place catalogue, a place that resolves also matches rows naming it under any of its catalogue names.
    """
    s_fold = _fold(surname) if surname else ""
    queries = [q for q in ([place] if isinstance(place, str) else place or ()) if q]
    p_names = {name for q in queries for name in (places.query_names(q) if places else {_fold(q)})}
    out: List[Dict[str, Any]] = []
    for row in items:
        if step is not None:
            steps_here = {k for k, _ in (row.get("kroky") or [])}
            if int(step) not in steps_here and row.get("krok") != int(step):
                continue
        if s_fold and s_fold not in _fold(row.get("name") or row.get("full_name") or ""):
            continue
        if p_names:
            hay = _fold(
                " ".join(
                    [row.get("popis") or ""]
                    + [txt for _, txt in (row.get("kroky") or [])]
                    + [entry[1] for key in ("scitani_chybi", "census_searched", "census_not_online")
                       for entry in (row.get(key) or [])]
                )
            )
            if not any(name in hay for name in p_names):
                continue
        out.append(row)
    return out


def _census_cell(row):
    """Census years still missing, searched without a result (with the log ID) and not online, for one row."""
    parts = []
    missing = [str(e[0]) for e in row.get("scitani_chybi") or []]
    if missing:
        parts.append("missing " + ", ".join(missing))
    searched = [f"{e[0]} ({e[2]})" for e in row.get("census_searched") or []]
    if searched:
        parts.append("searched " + ", ".join(searched))
    offline = [str(e[0]) for e in row.get("census_not_online") or []]
    if offline:
        parts.append("not online " + ", ".join(offline))
    parts.extend(f"houses read {e[0]}: " + ", ".join(e[2]) for e in row.get("census_houses_read") or [])
    return "; ".join(parts).replace("|", "\\|")


def step_2_unknown(cov):
    return (cov.get("snapshots") or {}).get("step_2") == "unknown"


def format_coverage_markdown(cov: Dict[str, Any], limit: Optional[int] = 30) -> str:
    """Format a coverage snapshot as a concise Markdown worklist with per-step counts."""
    s = cov.get("summary") or {}
    by_step = s.get("by_step") or {}
    lines = [
        f"# Pokrytí Velké rodiny ({s.get('total_main_family', 0)} osob, doloženo {s.get('documented', 0)})",
        "",
        "Počty podle prvního kroku: "
        + ", ".join(f"krok {k}: **{'?' if by_step.get(str(k), 0) is None else by_step.get(str(k), 0)}**"
                    for k in (1, 2, 3, 4, 5)),
        "",
        *([STEP_2_UNKNOWN, ""] if step_2_unknown(cov) else []),
        "| # | Osoba | Rok | Krok | Další krok | Census |",
        "|---:|---|---:|---:|---|---|",
    ]
    rows = cov.get("queue") or []
    shown = rows[:limit] if limit else rows
    for idx, r in enumerate(shown, 1):
        nm = r.get("name") or r.get("full_name") or r.get("person_id")
        yr = r.get("by") or r.get("birth_year") or ""
        krok = r.get("krok") or ""
        desc = (r.get("popis") or r.get("next_step") or "").replace("|", "\\|")
        lines.append(f"| {idx} | {nm} | {yr} | {krok} | {desc} | {_census_cell(r)} |")
    if limit and len(rows) > limit:
        lines.append("")
        lines.append(f"*Zobrazeno {limit} z {len(rows)} položek.*")
    return "\n".join(lines) + "\n"


def find_snapshots(root=None, snapshots=None):
    """FamilySearch snapshot files as {"paths", "from"}: only the `snapshots` glob when given, else those in the
    workspace's work folder and, in a linked Git worktree (whose work folder is ignored and so starts empty), those
    of the main checkout too. The files are only read. Says on stderr when the main checkout's were used or nothing
    was found."""
    root = root or "."
    pattern = snapshots or os.path.join(layout_folder(root, "work"), "fs_sync", "snapshot-*.json")
    if not os.path.isabs(pattern):
        pattern = os.path.join(root, pattern)
    paths = sorted(glob.glob(pattern))
    main_root = None if snapshots else main_checkout(root)
    folder = os.path.join(layout_folder(main_root, "work"), "fs_sync") if main_root else ""
    shared = sorted(glob.glob(os.path.join(glob.escape(folder), "snapshot-*.json"))) if folder else []
    if shared:
        print("coverage: reading the FamilySearch snapshots of the main checkout: " + folder
              + (f" and of this worktree: {os.path.dirname(pattern)}" if paths else " (this worktree has none)"),
              file=sys.stderr)
        return {"paths": paths + shared, "from": "workspace and main checkout" if paths else "main checkout"}
    if paths:
        return {"paths": paths, "from": "--snapshots" if snapshots else "workspace"}
    print(f"coverage: step 2 is unknown, no FamilySearch snapshot matches {pattern}"
          + (f" or is in {folder}" if folder else ""), file=sys.stderr)
    return {"paths": [], "from": None}


def coverage_rows(con, root=None, *, legacy_before=None, snapshot=None):
    """Build the legacy worklist from canonical persons, relationships and records."""
    root = root or "."
    dates_path = os.path.join(root, "data", "research", "coverage-marriages.json")
    legacy_dates = {}
    if os.path.isfile(dates_path):
        with open(dates_path, encoding="utf-8") as f:
            legacy_dates = json.load(f)
    places = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM places")}
    legacy = {}
    for r in con.execute("SELECT person_id, legacy_id FROM person_legacy_ids ORDER BY person_id, legacy_id"):
        if r["legacy_id"].startswith("@"):
            if r["legacy_id"] == "@" + r["person_id"] + "@" or r["person_id"] not in legacy:
                legacy[r["person_id"]] = r["legacy_id"]
    people = {}
    for r in con.execute("""SELECT p.id, p.full_name, p.familysearch_id, p.extra_json, pc.*
                            FROM persons p JOIN person_computed pc ON pc.person_id=p.id
                            WHERE pc.in_main_component=1"""):
        pid = r["id"]
        if legacy_before is not None and json.loads(r["extra_json"] or "{}").get("legacy_synthetic"):
            continue
        k = r["primary_kekule"]
        people[pid] = dict(gid=legacy.get(pid, pid), name=r["full_name"], k=k,
                           blood=bool(r["is_blood"]), living=bool(r["is_living"]), fs=r["familysearch_id"],
                           by=r["birth_year"], birth=[r["birth_date"] or "", places.get(r["birth_place_id"], "")],
                           death=["", ""], place_ids={"birth": r["birth_place_id"]},
                           resi=["", ""], parents=[], children=[], spouses=[], records=[])
    marriages = {}
    for r in con.execute("""SELECT a.person_id AS a, b.person_id AS b, e.date_iso, e.year
                            FROM events e JOIN event_participants a ON a.event_id=e.id
                            JOIN event_participants b ON b.event_id=e.id AND a.person_id < b.person_id
                            WHERE e.kind='marriage' AND e.status='accepted'
                            AND a.role IN ('principal','groom','bride') AND b.role IN ('principal','groom','bride')
                            ORDER BY (e.date_iso IS NULL AND e.year IS NULL), e.date_iso, e.year, e.id"""):
        marriages.setdefault((r['a'], r['b']), r['date_iso'] or str(r['year'] or ''))
    for r in con.execute("""SELECT kind, from_person_id, to_person_id FROM relationships WHERE status='accepted'
                            ORDER BY CASE role WHEN 'father' THEN 0 WHEN 'mother' THEN 1 ELSE 2 END, id"""):
        a, b = r["from_person_id"], r["to_person_id"]
        if a not in people or b not in people:
            continue
        if r["kind"] == "parent_child":
            people[a]["children"].append(b)
            people[b]["parents"].append(a)
        elif r["kind"] == "couple":
            date = marriages.get(tuple(sorted((a, b)))) or legacy_dates.get(a, {}).get(b)
            people[a]["spouses"].append({"id": b, "marr": date})
            people[b]["spouses"].append({"id": a, "marr": date})
    for r in con.execute("SELECT DISTINCT person_id, record_id FROM person_records WHERE via <> 'relationship' ORDER BY person_id, record_id"):
        if r["person_id"] in people:
            people[r["person_id"]]["records"].append(r["record_id"])
    death_candidates = defaultdict(list)
    # Legacy osoby.py facts override GEDCOM, even when the stronger death has no date.
    for r in con.execute("""SELECT ep.person_id, e.id, e.date_iso, e.year, e.precision, e.place_id, e.detail,
                                   ee.confidence, ee.note FROM events e
                            JOIN event_participants ep ON ep.event_id=e.id
                            LEFT JOIN event_evidence ee ON ee.event_id=e.id
                            WHERE e.kind='death' AND e.status='accepted' AND ep.role='principal'
                            ORDER BY e.id"""):
        rank = {"doc": 0, "prob": 1, "fam": 2, "mh": 3, "unk": 4}.get(r["confidence"] or "unk", 99)
        death_candidates[r["person_id"]].append((rank, r["precision"] not in ("exact", "month", "year"),
                                                  not bool(r["date_iso"]), r["id"], dict(r)))
    for pid, candidates in death_candidates.items():
        if pid in people:
            r = min(candidates, key=lambda x: x[:4])[4]
            place = places.get(r["place_id"], "")
            if not place and r["note"] == "migrated:gedcom":
                place = r["detail"] or ""
            people[pid]["death"] = [r["date_iso"] or str(r["year"] or ""), place]
            people[pid]["place_ids"]["death"] = r["place_id"]
    for r in con.execute("""SELECT ep.person_id, e.kind, e.detail FROM events e
                            JOIN event_participants ep ON ep.event_id=e.id
                            JOIN event_evidence ee ON ee.event_id=e.id AND ee.note='migrated:gedcom'
                            WHERE e.kind='birth' AND e.status='accepted'
                            AND ep.role='principal' ORDER BY e.rowid"""):
        p = people.get(r["person_id"])
        if p and not p[r["kind"]][1] and r["detail"]:
            p[r["kind"]][1] = r["detail"]
    vitals_path = os.path.join(root, "data", "research", "coverage-legacy-vitals.json")
    if os.path.isfile(vitals_path):
        with open(vitals_path, encoding="utf-8") as f:
            vitals = json.load(f)
        for pid, facts in vitals.items():
            p = people.get(pid)
            if not p:
                continue
            for kind in ("birth", "death"):
                old = facts.get(kind) or []
                year = p["by"] if kind == "birth" else _year_of(p["death"][0])
                if len(old) > 1 and not p[kind][1] and year and _year_of(old[0]) == year:
                    p[kind][1] = old[1]
    for r in con.execute("""SELECT ep.person_id, e.date_iso, e.year, e.place_id, e.detail,
                                   EXISTS(SELECT 1 FROM event_evidence ee WHERE ee.event_id=e.id
                                          AND ee.note='migrated:gedcom') AS is_gedcom FROM events e
                            JOIN event_participants ep ON ep.event_id=e.id
                            WHERE e.kind='residence' AND e.status='accepted' AND ep.role='principal'
                            ORDER BY is_gedcom DESC, e.rowid"""):
        if r["person_id"] in people and not people[r["person_id"]]["resi"][1]:
            place = places.get(r["place_id"], "") or (r["detail"] if r["is_gedcom"] else "")
            people[r["person_id"]]["resi"] = [r["date_iso"] or str(r["year"] or ""), place or ""]
            people[r["person_id"]]["place_ids"]["resi"] = r["place_id"]
    for r in con.execute("""SELECT ep.person_id, e.place_id FROM events e JOIN event_participants ep ON ep.event_id=e.id
                            WHERE e.status='accepted' AND COALESCE(e.place_id, '') <> ''
                            AND ep.role IN ('principal','groom','bride','resident')
                            ORDER BY e.year IS NULL, e.year, e.id"""):
        if r["person_id"] in people:
            people[r["person_id"]]["place_ids"].setdefault("event", r["place_id"])
    volumes = _census_volumes(con)
    records = []
    for r in con.execute("SELECT id, title, kind, year, volume_id FROM records"):
        rec = dict(klic=r["id"], nazev=r["title"], druh="S" if r["kind"] == "census" else "")
        if r["kind"] == "census":
            volume = volumes.get(r["volume_id"]) or {}
            volume = volume if volume.get("kind") == "census" else {}
            rec["rok"] = record_census_year(r["id"], r["year"], volume)
            if volume.get("place_id"):
                rec["place_id"] = volume["place_id"]
        records.append(rec)
    valid_records = {r["klic"] for r in records}
    for r in con.execute("SELECT extra_json FROM persons"):
        extra = json.loads(r["extra_json"] or "{}")
        for card in extra.get("side_notes", []):
            for pid, how in (card.get("matches") or {}).items():
                p = people.get(pid)
                canon_how = canonical_side_match(how)
                if p and not p.get("k") and canon_how in ("vlastni", "skupina"):
                    p["records"] = list(dict.fromkeys(p["records"] +
                                        [rec for rec in card.get("records", []) if rec in valid_records
                                         and (canon_how == "vlastni" or record_of(rec, p))]))
    root = root or "."
    links_path = os.path.join(root, "data", "research", "coverage-legacy-links.json")
    if legacy_before is not None and os.path.isfile(links_path):
        with open(links_path, encoding="utf-8") as f:
            links = json.load(f)
        for pid, p in people.items():
            p["records"] = list(dict.fromkeys(p["records"] + [r for r in links.get(pid, []) if r in valid_records]))
    baseline_path = os.path.join(root, "data", "research", "coverage-legacy-extra.json")
    if legacy_before is not None and os.path.isfile(baseline_path):
        with open(baseline_path, encoding="utf-8") as f:
            extras = json.load(f)
        previous = {r.get("gid") or r.get("id"): set(r.get("zapisy", [])) for r in legacy_before}
        for pid, p in people.items():
            excluded = set(extras.get(pid, [])) - previous.get(p["gid"], set())
            p["records"] = [rec for rec in p["records"] if rec not in excluded]
    for pid, history in coverage_history(con).items():
        if pid in people:
            people[pid]["historie_badani"] = history
    parishes = load_parishes(root)
    # Select regional census years from project.json adapters (FR 5-year vs CZ decennial)
    census_override = None
    meta_row = con.execute("SELECT value FROM _meta WHERE key = 'project_json'").fetchone()
    if meta_row and meta_row["value"]:
        try:
            proj_meta = json.loads(meta_row["value"])
            ad = {str(a).lower() for a in (proj_meta.get("adapters") or [])}
            if "fr" in ad and "cz" not in ad:
                from ..adapters.fr.tables_decennales import FR_CENSUS_YEARS
                census_override = FR_CENSUS_YEARS
        except Exception:
            pass
    catalogue = PlaceCatalogue.from_db(con)
    return worklist_rows(people, records, snapshot, parishes, census_years_override=census_override,
                places=catalogue, searches=census_searches(con, catalogue),
                houses=census_houses_read(con, catalogue))


# A census search counts as done only when nothing was found there; `limited` (partly checked) stays missing.
CENSUS_NO_RESULT = ("not_found", "found_elsewhere")


def census_of(census, volume, places=None):
    """Census year, place ID and place text of a log entry: its `census` object first, then its census volume
    (a volume with `kind: "census"`, `year` and `place_id`). Returns None when no year is known."""
    census = census if isinstance(census, dict) else {}
    volume = volume if isinstance(volume, dict) and volume.get("kind") == "census" else {}
    year = census.get("year") if "year" in census else volume.get("year")
    if not isinstance(year, int) or isinstance(year, bool):
        return None
    place = census.get("place") or ""
    place_id = census.get("place_id") or (places.resolve(place) if places and place else None)
    if not place_id and not place:
        place_id = volume.get("place_id")
    if place_id and places:
        canon, canon_id = _canon(place, places)
        place = canon if place and canon_id == place_id else (place or places.name(place_id))
    houses = [h.strip() for h in census.get("houses") or [] if isinstance(h, str) and h.strip()]
    if not houses and place:             # entries written before `houses`: "Name čp. 7" checked one house
        place, houses = _split_houses(place, places)
    return {"year": year, "place_id": place_id, "place": place, "houses": houses}


CENSUS_FIELDS = ("year", "place_id", "place", "houses")
_HOUSE_MARKER = re.compile(r"(?:^|[\s,])(?:čp|č\.\s*p|No|Nr|č)\.?\s*(?=\d)", re.I)
_BARE_NUMBER = re.compile(r"(?<=[^\W\d_])\s+(?=\d)")


def _split_houses(place, places=None):
    """("Name čp. 92 a 93" or "Name 7") -> ("Name", ["92", "93"] or ["7"]). A text that is a full catalogue name
    ("Name 1") or has no house number comes back whole with no houses."""
    if not place or (places and places.exact(place)):
        return place, []
    m = _HOUSE_MARKER.search(place) or _BARE_NUMBER.search(place)
    if not m:
        return place, []
    one = r"\d+[a-z]?(?:\s*[–-]\s*\d+)?"
    run = re.match(rf"{one}(?:\s*(?:,|a|and|und|&)\s*{one})*", place[m.end():])   # stops at descriptive text
    houses = [re.sub(r"\s+", "", h) for h in re.findall(one, run.group(0))] if run else []
    return (place[:m.start()].strip(" ,"), houses) if houses else (place, [])


def _house_key(house):
    m = re.match(r"\d+", house)
    return (int(m.group(0)) if m else 10 ** 9, house)


def check_census(con, entry):
    """Validate a log entry's `census` object and return it with `place_id` filled in when its place text
    resolves through the place catalogue. Raises ValueError."""
    census = entry.get("census")
    if not isinstance(census, dict):
        raise ValueError('census must be an object: {"year": 1900, "place_id": "...", "place": "..."}')
    unknown = set(census) - set(CENSUS_FIELDS)
    if unknown:
        raise ValueError("unknown census field: " + ", ".join(sorted(unknown))
                         + " (use " + ", ".join(CENSUS_FIELDS) + ")")
    for key in ("place_id", "place"):
        if census.get(key) is not None and not isinstance(census[key], str):
            raise ValueError(f"census.{key} must be a string")
    houses = census.get("houses")
    if houses is not None and (not isinstance(houses, list)
                               or not all(isinstance(h, str) and h.strip() for h in houses)):
        raise ValueError('census.houses must be a list of house numbers as strings, for example ["14", "194"]')
    volume = None
    if entry.get("volume_id"):
        row = con.execute("SELECT extra_json FROM volumes WHERE id=?", (entry["volume_id"],)).fetchone()
        volume = json.loads(row["extra_json"] or "{}") if row else None
    places = PlaceCatalogue.from_db(con)
    if census.get("place_id") and not places.has(census["place_id"]):
        raise ValueError("unknown census place_id: " + str(census["place_id"]))
    if not houses and census.get("place") and _split_houses(census["place"], places)[1]:
        raise ValueError("census.place names a house number; a search of some houses goes in census.houses "
                         '(for example {"place": "<village>", "houses": ["7"]}), so it does not mark the whole '
                         "place searched")
    info = census_of(census, volume, places)
    if not info:
        raise ValueError("census needs a census year as a whole number, in census.year or on a census volume "
                         '(volume_id of a volume with "kind": "census" and "year")')
    if houses and not (info["place_id"] or info["place"]):
        raise ValueError("census houses need a place: add census.place_id or census.place, or a census volume "
                         "with place_id")
    census = dict(census)
    if census.get("place") and not census.get("place_id"):
        pid = places.resolve(census["place"])
        if pid:
            census["place_id"] = pid
    return census


def census_searches(con, places=None):
    """Person ID -> census searches without a result ({year, place_id, place, log_id}) from the search log."""
    volumes = {r["id"]: json.loads(r["extra_json"] or "{}") for r in con.execute("SELECT id, extra_json FROM volumes")}
    result = defaultdict(list)
    ph = ",".join("?" for _ in CENSUS_NO_RESULT)
    for r in con.execute(f"""SELECT l.id, l.volume_id, l.census_json, p.person_id
                             FROM search_log l JOIN search_log_persons p ON p.log_id=l.id
                             WHERE p.role='searched' AND l.outcome IN ({ph})
                             ORDER BY l.log_date, l.id""", CENSUS_NO_RESULT):
        census = census_of(json.loads(r["census_json"] or "{}"), volumes.get(r["volume_id"]), places)
        if census and not census["houses"]:      # a search of some houses does not cover the whole place
            result[r["person_id"]].append(dict(census, log_id=r["id"]))
    return dict(result)


def census_houses_read(con, places):
    """(place ID, census year) -> house numbers already read: census records whose title names a house
    ("Sčítání 1900: Name čp. 13"), and logged census searches with `houses`."""
    found = defaultdict(set)
    volumes = _census_volumes(con)
    for r in con.execute("SELECT id, title, year, volume_id FROM records WHERE kind='census'"):
        volume = volumes.get(r["volume_id"]) or {}
        year = record_census_year(r["id"], r["year"], volume if volume.get("kind") == "census" else {})
        place, houses = _split_houses((r["title"] or "").split(":", 1)[-1].strip(), places)
        pid = places.resolve(place) if year and houses else None
        if pid:
            found[(pid, year)].update(houses)
    for r in con.execute("SELECT volume_id, census_json FROM search_log WHERE census_json NOT IN ('', '{}')"):
        census = census_of(json.loads(r["census_json"]), volumes.get(r["volume_id"]), places)
        if census and census["houses"] and census["place_id"]:
            found[(census["place_id"], census["year"])].update(h.strip() for h in census["houses"])
    return {key: sorted(houses, key=_house_key) for key, houses in found.items()}


def coverage_history(con):
    return {pid: dict(pokusy=attempts, bez_nalezu=negative, mozne_zminky=mentions)
            for pid, attempts, negative, mentions in con.execute("""
        SELECT p.person_id,
          COUNT(DISTINCT CASE WHEN p.role='searched' THEN COALESCE(NULLIF(l.same_attempt,''), l.id) END),
          COUNT(DISTINCT CASE WHEN p.role='searched' AND l.outcome IN ('not_found','found_elsewhere')
                              THEN COALESCE(NULLIF(l.same_attempt,''), l.id) END),
          COUNT(DISTINCT CASE WHEN p.how='name' THEN l.id END)
        FROM search_log_persons p JOIN search_log l ON l.id=p.log_id GROUP BY p.person_id
    """)}


SNAPSHOT_CHANNELS = ("sources", "record_matches_read", "myheritage")
SNAPSHOT_CACHE_VERSION = 2


def snapshot_cache_path(con):
    """The snapshot cache sits beside the database (the workspace's own work folder), or None for one in memory."""
    db_file = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "")
    return os.path.join(os.path.dirname(db_file), "coverage-snapshots.json") if db_file else None


def _snapshot_ids(path, seen=()):
    """(digest of one snapshot file, channel -> FamilySearch IDs it has an answer for); no IDs when it is a copy of a
    file whose digest is in `seen`."""
    with open(path, "rb") as f:
        raw = f.read()
    digest = hashlib.sha1(raw).hexdigest()
    if digest in seen:
        return digest, {}
    data = json.loads(raw)
    return digest, {key: set(data.get(key) or ()) for key in SNAPSHOT_CHANNELS}


def read_snapshots(paths, cache_path=None):
    """(channel -> set of FamilySearch IDs that at least one of the snapshot files has, number of different files).

    An ID counts as read once any snapshot has it, whatever that reading says, so the files need no order: neither
    `captured_at` nor the mtime of a copy matters. A linked or copied file counts once.

    The files are large and never change once written, so the merged IDs are kept in `cache_path` with the path, size,
    mtime and digest of every file they came from. New files are added to them; when a cached file changed or is gone,
    everything is read again. A cache that cannot be read or written is ignored."""
    stats = {}
    for path in paths:
        stat = os.stat(path)              # before reading: a file that changes meanwhile differs next time
        stats[os.path.realpath(path)] = [stat.st_size, stat.st_mtime_ns]
    files, ids = {}, {key: set() for key in SNAPSHOT_CHANNELS}
    try:
        with open(cache_path or "", encoding="utf-8") as f:
            cached = json.load(f)
        if cached["version"] == SNAPSHOT_CACHE_VERSION and all(
                stats.get(path) == [size, mtime] for path, (size, mtime, _) in cached["files"].items()):
            ids = {key: set(cached["ids"][key]) for key in SNAPSHOT_CHANNELS}
            files = cached["files"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    new = [path for path in stats if path not in files]
    seen = {digest for *_, digest in files.values()}
    for path in new:
        digest, found = _snapshot_ids(path, seen)
        files[path] = [*stats[path], digest]
        seen.add(digest)
        for key in found:
            ids[key] |= found[key]
    if new and cache_path:
        try:
            write_json_atomic(cache_path, {"version": SNAPSHOT_CACHE_VERSION, "files": files,
                                           "ids": {key: sorted(found) for key, found in ids.items()}})
        except OSError:
            pass
    return ids, len(seen)


def diff_coverage(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two coverage JSON snapshots (for end-of-round research log summary)."""
    if isinstance(before, dict):
        before = before.get("queue")
    if isinstance(after, dict):
        after = after.get("queue")
    if isinstance(before, list) and isinstance(after, list):
        def summary(rows):
            result = {}
            for name, predicate in (
                ("predci", lambda r: r.get("k")),
                ("pokrevni", lambda r: not r.get("k") and r.get("blood")),
                ("prizeneni", lambda r: not r.get("k") and not r.get("blood")),
            ):
                group = [r for r in rows if predicate(r)]
                result[name] = {"celkem": len(group),
                                "zapis": sum(bool(r.get("zaznamy")) for r in group),
                                "fs": sum(bool(r.get("fs")) for r in group)}
            return result

        old = {r.get("gid") or r.get("id"): r for r in before}
        records, fs_ids, completed = [], [], []
        for row in after:
            previous = old.get(row.get("gid") or row.get("id"), {})
            current_records = set(row.get("zapisy", []))
            current_count = len(current_records) if "zapisy" in row else row["zaznamy"]
            added = (len(current_records - set(previous["zapisy"]))
                     if "zapisy" in previous else current_count - previous.get("zaznamy", 0))
            if current_count and not previous.get("zaznamy"):
                records.append(row["name"])
            elif added > 0:
                records.append(f"{row['name']} (+{added})")
            if row.get("fs") and not previous.get("fs"):
                fs_ids.append(row["name"])
            steps = {k for k, _ in row["kroky"]}
            completed.extend(f"{row['name']}: krok {k} ({text})"
                             for k, text in previous.get("kroky", [])
                             if k not in steps and k != 5 and text != STEP_2_UNREAD)
            if 3 in steps:
                years = {y for y, _ in row.get("scitani_chybi", [])}
                completed.extend(f"{row['name']}: sčítání {y}"
                                 for y, place in previous.get("scitani_chybi", [])
                                 if place != "obec neznámá" and y not in years)
        return {"nove_zapisy": records, "nove_fs": fs_ids, "splnene_kroky": completed,
                "souhrn_pred": summary(before), "souhrn_po": summary(after)}
    raise ValueError("Coverage snapshots must be lists or objects containing a queue")
