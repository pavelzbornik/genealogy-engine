"""GEDCOM 5.5.1 exporter reading directly from unified genealogy-engine SQLite.

Implements:
- Living person privacy redaction (under the default `web` profile when
  `living_policy.gedcom_redact_living` is True, living persons appear only as
  locale-labeled masked entries with opaque xrefs and family links, with no
  name, sex, dates, notes, sources, media, or custom tags; `private` also masks
  people deceased within 30 years; all profiles respect explicit restrictions).
- A check of every text a redacting profile writes: when one names a person the profile withholds, nothing is
  exported and `SharedEditionBlocked` lists the entries to edit.
- Source citations with PAGE (volume + scan) and QUAY (3=doc, 2=prob, 1=fam, 0=mh).
- _FSFTID tag for FamilySearch IDs.
- ASSO tags with RELA Godparent / RELA Witness for event participants.
"""
from __future__ import annotations

import datetime
import json
import re
import os
import shutil
import sqlite3
import zipfile
from pathlib import Path
from collections import Counter, defaultdict
from typing import Any, Callable, Collection, Dict, List, Optional, Set, Tuple

from .calendars import gedcom_text_calendar
from .gedcom_review import Findings, NamesakeTexts
from .layout import find_media
from .publication_privacy import SharedEditionBlocked, WithheldNames

MONTH_ABBR = ["", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
DATE_WORDS = {*MONTH_ABBR, "ABT", "BEF", "AFT", "BET", "AND"}
# Only a single GEDCOM date can pass through verbatim. Exclude notes, ranges and line breaks.
_TEXT_DATE = re.compile(
    r"(?:(?:ABT|BEF|AFT|CAL|EST) +)?(?:@#D(?:JULIAN|GREGORIAN)@ +)?"
    rf"(?:(?:(?:0?[1-9]|[12][0-9]|3[01]) +)?(?:{'|'.join(MONTH_ABBR[1:])}) +)?"
    r"[0-9]{3,4}(?:/(?:[0-9]{2}|[0-9]{4}))?", re.I | re.ASCII)
QUAY_MAP = {"doc": "3", "prob": "2", "fam": "1", "mh": "0", "unk": "0"}

# Locale-specific labels matching engine/core/book_model.py and engine/web/src/i18n/.
MASKED_LABELS: Dict[str, Tuple[str, str]] = {
    "cs": ("Žijící osoba", "Chráněná osoba"),
    "fr": ("Personne vivante", "Personne protégée"),
    "en": ("Living person", "Protected person"),
}
LIVING_MASKED_NAMES = frozenset(pair[0].casefold() for pair in MASKED_LABELS.values())
PROTECTED_MASKED_NAMES = frozenset(pair[1].casefold() for pair in MASKED_LABELS.values())
ALL_MASKED_NAMES = LIVING_MASKED_NAMES | PROTECTED_MASKED_NAMES


def _masked_labels(locale: Optional[str]) -> Tuple[str, str]:
    key = (locale or "cs").lower().split("-")[0].split("_")[0]
    return MASKED_LABELS.get(key, MASKED_LABELS["en"])


def _ged_date(iso: Optional[str], precision: str = "exact", orig_text: str = "") -> str:
    if not iso:
        return ""
    parts = iso.split("-")
    try:
        y = int(parts[0])
        m = int(parts[1]) if len(parts) >= 2 else None
        d = int(parts[2]) if len(parts) >= 3 else None
    except ValueError:
        return orig_text
    if m and d and 1 <= m <= 12:
        core = f"{d} {MONTH_ABBR[m]} {y}"
    elif m and 1 <= m <= 12:
        core = f"{MONTH_ABBR[m]} {y}"
    else:
        core = str(y)
    if precision == "approx":
        return f"ABT {core}"
    if precision == "before":
        return f"BEF {core}"
    if precision == "after":
        return f"AFT {core}"
    return core


def _ged_lines(level: int, tag: str, value: str) -> List[str]:
    text = (value or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = text.split("\n")
    out = []
    for index, part in enumerate(parts):
        head = f"{level} {tag}" if index == 0 else f"{level + 1} CONT"
        while len(part) > 240:
            cut = 240
            while cut > 120 and (part[cut - 1].isspace() or part[cut].isspace()):
                cut -= 1
            out.append(f"{head} {part[:cut]}")
            part = part[cut:]
            head = f"{level + 1} CONC"
        out.append(f"{head} {part}" if part else head)
    return out


def _withheld_names(con: sqlite3.Connection, hidden: Set[str], published: List[str], czech: bool) -> WithheldNames:
    people = []
    for row in con.execute("""
        SELECT p.id, p.sex, p.given_name, p.surname, p.maiden_surname, p.full_name, p.name_variants_json, pc.birth_year
        FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
    """):
        if row["id"] not in hidden or (row["full_name"] or "").strip().casefold() in ALL_MASKED_NAMES:
            continue
        try:
            variants = json.loads(row["name_variants_json"] or "[]")
        except ValueError:
            variants = []
        people.append({**dict(row), "name_variants": variants if isinstance(variants, list) else []})
    return WithheldNames(people, published, czech=czech)


def _recent_deaths(con: sqlite3.Connection, cutoff: int) -> Set[str]:
    """Check each accepted death independently, even when another date wins the display preference."""
    from .ontology import load_ontology
    from .reasoner import latest_year, life_bounds

    recent, unbounded = set(), set()
    for pid, year, precision, end in con.execute("""
            SELECT ep.person_id, e.year, e.precision, e.year_end
            FROM events e JOIN event_participants ep ON ep.event_id = e.id
            WHERE e.kind = 'death' AND e.status = 'accepted' AND ep.role = 'principal'
    """):
        latest = latest_year(year, precision, end) if year is not None else None
        if (end or year or 0) > cutoff or (latest is not None and latest > cutoff):
            recent.add(pid)
        elif latest is None:
            unbounded.add(pid)

    unbounded -= recent
    if not unbounded:
        return recent

    # Only the person's own accepted events can close an open or undated death.
    # Leave relatives out and allow a spare year for a birthday late in the year.
    events = defaultdict(list)
    for row in con.execute("""
            SELECT ep.person_id, ep.role, e.id, e.kind, e.year, e.precision, e.year_end
            FROM events e JOIN event_participants ep ON ep.event_id = e.id
            WHERE e.status = 'accepted'
    """):
        if row["person_id"] in unbounded:
            events[row["person_id"]].append((dict(row), row["role"]))
    bounds = life_bounds(unbounded, events, {}, {}, load_ontology(), spare_years=1)
    for pid in unbounded:
        if (bounds.d_max[pid] > cutoff or bounds.d_min[pid] > bounds.d_max[pid]
                or bounds.b_min[pid] > bounds.b_max[pid]):
            recent.add(pid)
    return recent


def export_gedcom(con: sqlite3.Connection, only_main_component: bool = True, redact_living: Optional[bool] = None,
                  privacy: Optional[str] = None, root_person_id: Optional[str] = None,
                  house_in_place: bool = False, today_year: Optional[int] = None,
                  _media_root: Optional[str] = None, _media: Optional[Dict[str, str]] = None,
                  _full_res: bool = False, reviewed: Callable[[], Collection[str]] = tuple) -> str:
    """Export canonical SQLite tree to UTF-8 GEDCOM 5.5.1 text.

    Raises `SharedEditionBlocked` when a text for the `web` or `private` profile names a person it withholds. The
    exception's `review` has the findings grouped by person. `reviewed` gives the codes a person has
    cleared (`gedcom_review.reviewed_codes`), besides those in project.json. It is called only when there are findings.
    """
    proj_row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    proj = json.loads(proj_row[0]) if proj_row else {}
    if redact_living is None:
        redact_living = bool((proj.get("living_policy") or {}).get("gedcom_redact_living", True))
    privacy = privacy or ("web" if redact_living else "full")
    if privacy not in ("web", "private", "full"):
        raise ValueError("Unknown privacy profile: " + privacy)
    today_year = today_year or datetime.date.today().year

    where_scope = "WHERE pc.in_main_component = 1" if only_main_component and root_person_id is None else ""
    persons = [
        dict(r)
        for r in con.execute(f"""
            SELECT p.*, pc.in_main_component, pc.is_living, pc.death_year
            FROM persons p
            LEFT JOIN person_computed pc ON pc.person_id = p.id
            {where_scope}
            ORDER BY p.id
        """)
    ]
    if root_person_id is not None:
        root = str(root_person_id)
        ids = {p["id"] for p in persons}
        if root not in ids:
            key = root[2:] if root.startswith("k:") else root
            row = con.execute("SELECT person_id FROM person_computed WHERE primary_kekule = ?", (key,)).fetchone() if key.isdigit() else None
            if not row:
                row = con.execute("SELECT person_id FROM person_legacy_ids WHERE legacy_id = ?", (root,)).fetchone()
            if not row:
                raise ValueError("Unknown root person: " + root)
            root = row[0]
        selected = {root}
        parents = defaultdict(list)
        for r in con.execute("SELECT from_person_id, to_person_id FROM relationships WHERE kind='parent_child' AND status='accepted'"):
            parents[r[1]].append(r[0])
        todo = [root]
        while todo:
            for parent in parents[todo.pop()]:
                if parent not in selected:
                    selected.add(parent)
                    todo.append(parent)
        persons = [p for p in persons if p['id'] in selected]
    pid_set: Set[str] = {p["id"] for p in persons}

    from .restricted import event_marks, restricted_ids
    restricted = restricted_ids(con)
    living_label, protected_label = _masked_labels(proj.get("locale"))
    recent_events = set()
    if privacy == 'private':
        from .unnamed import birth_claims

        # A conflict withholds the reader label, but the accepted claim still
        # protects the child and references outside the exported subtree.
        claims, _, _ = birth_claims(con)
        stillbirths = {pid for pid, rows in claims.items() if any(kind == 'stillborn' for kind, _, _ in rows)}
        recent_events = _recent_deaths(con, today_year - 30)
        for pid, kind, status in con.execute("""
                SELECT ep.person_id, e.kind, e.status FROM events e JOIN event_participants ep ON ep.event_id = e.id
                WHERE ep.role = 'principal' AND coalesce(e.year_end, e.year) > ?
                AND e.kind IN ('birth','baptism','burial') AND e.status <> 'superseded'
        """, (today_year - 30,)):
            if kind == 'burial' or (status == 'accepted' and pid in stillbirths):
                recent_events.add(pid)
    protected = {p['id']: ('living' if p.get('is_living') else 'recent' if
                 p['id'] in recent_events or (p.get('death_year') and today_year - p['death_year'] < 30)
                 else '') for p in persons}

    def hidden(pid):
        if restricted and pid in restricted.persons:
            return True
        return privacy == 'private' and bool(protected[pid]) or privacy == 'web' and protected[pid] == 'living'

    # Collect DB-wide hidden person ids so scoped/subtree exports never leak them via embedded ids or shared records.
    all_hidden_pids: Set[str] = set()
    if privacy in ('web', 'private'):
        all_hidden_pids = {
            r[0] for r in con.execute("SELECT person_id FROM person_computed WHERE is_living = 1")
        }
        if privacy == 'private':
            all_hidden_pids |= recent_events
            all_hidden_pids |= {
                r[0] for r in con.execute(
                    "SELECT person_id FROM person_computed WHERE death_year IS NOT NULL AND death_year > ?",
                    (today_year - 30,),
                )
            }

    if restricted:
        all_hidden_pids.update(restricted.persons)

    # The names of withheld people, looked for in every text below. The full profile has nothing to look for.
    withheld: Optional[WithheldNames] = None
    czech = (proj.get("locale") or "cs").lower().startswith("cs")
    namesakes: Dict[str, List[str]] = defaultdict(list)
    if privacy != 'full':
        for p in persons:
            if not hidden(p['id']):
                namesakes[' '.join((p.get('full_name') or '').split()).casefold()].append(p['id'])
        withheld = _withheld_names(con, all_hidden_pids, list(namesakes), czech=czech)
    findings: Set[Tuple[str, str, str]] = set()  # (entry and field, its text, id of the withheld person)
    settled: Dict[Tuple[str, str, str], str] = {}  # the same, for texts that cannot mean the person, with the reason
    kept: Dict[Tuple[str, str, str], str] = {}   # why a finding about a record is not settled

    def text_lines(level: int, tag: str, value: str, *sources: Tuple[Any, ...]) -> List[str]:
        """The lines of a text from the workspace. `sources` are the entries it comes from, each with its part and, for
        a part of a record or note, a method of `NamesakeTexts` that tells whether it can mean a person."""
        named = withheld.matches(value) if withheld else {}
        # Side by side, two parts can also hide a name: a title that ends in "Jan" before the text "Pavel Novák".
        if named or withheld and any(withheld.find(part) for _, part, *_ in sources):
            for where, part, *dated in sources:
                for pid in withheld.find(part):
                    finding = (where, str(part), pid)
                    reason, doubt = dated[0](part, pid) if dated else (None, "")
                    if reason:
                        settled[finding] = reason
                        continue
                    findings.add(finding)
                    if doubt:
                        kept[finding] = doubt
            # Two parts can name someone only together, or say more than each did: a name and, beside it, the year.
            # Each part takes its own piece of the text, so a part held by two fields but written once counts once.
            rest, used, alone = value, [], Counter()
            for where, part, *_ in sorted(sources, key=lambda s: -len(str(s[1] or ''))):
                if part and str(part) in rest:
                    rest = rest.replace(str(part), '\0', 1)
                    used.append(where)
                    alone.update(withheld.matches(part))
            if any(count > alone[pid] for pid, count in named.items()):
                fields = ' + '.join(dict.fromkeys(where for where, *_ in sources if where in used)) or sources[0][0]
                findings.update((fields, value, pid) for pid, count in named.items() if count > alone[pid])
        return _ged_lines(level, tag, value)

    # Map persons -> safe GEDCOM @I...@ xref.
    # Hidden persons (and any relative whose id embeds a hidden person's named id) get opaque sequential xrefs
    # so person ids containing names or years never leak.
    dated_ids = set()
    if restricted:
        # A scoped export can include a relative whose id embeds a marked person's year, but not that person.
        dated_ids.update(pid for pid in restricted.persons if re.search(r"\d{4}", pid))
        dated_ids.update(pid for pid, extra in con.execute(
            "SELECT id, extra_json FROM persons WHERE instr(extra_json, 'restricted_events') > 0"
        ) if re.search(r"\d{4}", pid) and event_marks(extra))
    # As in restricted.ts, no letter or number before a dated id, and no digit after it.
    dated = re.compile(r"(?<![^\W_])(?:%s)(?!\d)" % "|".join(map(re.escape, dated_ids))) if dated_ids else None
    named_hidden_ids = [
        pid for pid in all_hidden_pids - dated_ids
        if len(pid) >= 5 and not re.fullmatch(r'I?\d+', pid)
    ]

    own_names = {p['id']: f"{p.get('given_name') or ''} {p.get('surname') or ''}" for p in persons}

    def _needs_opaque_xref(pid: str) -> bool:
        if hidden(pid) or bool(dated and dated.search(pid)) or any(hid in pid for hid in named_hidden_ids):
            return True
        # An id made of the person's own name is fine, also when a withheld person has the same name.
        return bool(withheld and withheld.find(pid) - withheld.find(own_names.get(pid)))

    xref_p: Dict[str, str] = {}
    used_xrefs: Set[str] = set()
    for p in persons:
        if _needs_opaque_xref(p['id']):
            continue
        clean = re.sub(r'[^A-Za-z0-9_]', '_', p['id'].strip('@'))[:100]
        clean = clean if clean.startswith('I') else 'I' + clean
        candidate = clean
        suffix = 2
        while candidate in used_xrefs:
            candidate = clean + '_' + str(suffix)
            suffix += 1
        used_xrefs.add(candidate)
        xref_p[p['id']] = '@' + candidate + '@'
    hidden_seq = 1
    for p in persons:
        if not _needs_opaque_xref(p['id']):
            continue
        while f'I{hidden_seq}' in used_xrefs:
            hidden_seq += 1
        candidate = f'I{hidden_seq}'
        hidden_seq += 1
        used_xrefs.add(candidate)
        xref_p[p['id']] = '@' + candidate + '@'

    # Reconstruct families (HUSB, WIFE, CHIL) from relationships
    parents_by_child: Dict[str, Dict[str, str]] = defaultdict(dict)
    couple_pairs: Set[Tuple[str, str]] = set()
    for r in con.execute(
        "SELECT kind, from_person_id, to_person_id, role FROM relationships WHERE status='accepted'"
    ):
        a, b = r["from_person_id"], r["to_person_id"]
        if a not in pid_set or b not in pid_set:
            continue
        if r["kind"] == "parent_child" and r["role"] in ("father", "mother"):
            parents_by_child[b][r["role"]] = a
        elif r["kind"] == "couple":
            couple_pairs.add((min(a, b), max(a, b)))

    sex_map = {p["id"]: p["sex"] for p in persons}
    fam_map: Dict[Tuple[Optional[str], Optional[str]], List[str]] = defaultdict(list)
    for child_id, pr in parents_by_child.items():
        key = (pr.get("father"), pr.get("mother"))
        fam_map[key].append(child_id)
    for a, b in sorted(couple_pairs):
        if sex_map.get(a) == "F" and sex_map.get(b) != "F":
            key = (b, a)
        else:
            key = (a, b)
        fam_map.setdefault(key, [])

    fam_list: List[Tuple[str, Optional[str], Optional[str], List[str]]] = []
    famc_by_person: Dict[str, List[str]] = defaultdict(list)
    fams_by_person: Dict[str, List[str]] = defaultdict(list)
    for idx, ((husb, wife), children) in enumerate(sorted(fam_map.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")), 1):
        fid = f"@F{idx}@"
        fam_list.append((fid, husb, wife, sorted(set(children))))
        if husb:
            fams_by_person[husb].append(fid)
        if wife:
            fams_by_person[wife].append(fid)
        for ch in sorted(set(children)):
            famc_by_person[ch].append(fid)

    # Load places, addresses, organizations, events, evidence, and records
    places = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM places")}
    addresses = {r["id"]: r["label"] for r in con.execute("SELECT id, label FROM addresses")}
    try:
        organizations = {
            r["id"]: dict(r)
            for r in con.execute(
                "SELECT id, name, kind, url, identifiers_json, summary, former_names_json, sensitive_category FROM organizations"
            )
        }
    except sqlite3.OperationalError:
        try:
            organizations = {
                r["id"]: dict(r)
                for r in con.execute("SELECT id, name, kind, url, identifiers_json, summary, former_names_json FROM organizations")
            }
        except sqlite3.OperationalError:
            organizations = {}
    from .election_party import (
        extract_election_party,
        format_election_party_event_detail,
        format_election_party_summary,
        format_election_party_title,
    )
    from .organizations import (
        is_sensitive_category_hidden_for_living,
        sensitive_organization_category,
    )
    living_policy = proj.get("living_policy") if isinstance(proj.get("living_policy"), dict) else {}
    party_hidden_for_living = is_sensitive_category_hidden_for_living("party", living_policy)

    def _org_hidden_for_living(org_row: Optional[Dict[str, Any]]) -> bool:
        if not org_row:
            return False
        cat = org_row.get("sensitive_category") or ""
        if not cat:
            try:
                fn = json.loads(org_row.get("former_names_json") or "[]")
            except (TypeError, ValueError):
                fn = []
            cat = sensitive_organization_category(
                org_row.get("name", ""), org_row.get("summary", ""), org_row.get("kind", ""), fn
            ) or ""
        return is_sensitive_category_hidden_for_living(cat, living_policy)
    records = {
        r["id"]: dict(r)
        for r in con.execute("""
            SELECT r.*, v.title AS vol_title, v.archive
            FROM records r LEFT JOIN volumes v ON v.id = r.volume_id
        """)
    }
    namesake_texts = NamesakeTexts(con, records, withheld, all_hidden_pids, czech) if withheld else None

    def meant(field: str, entry: str) -> Tuple[Callable[[Any, str], Tuple[Optional[str], str]], ...]:
        if namesake_texts is None:
            return ()
        check = getattr(namesake_texts, field)
        return (lambda text, pid: check(entry, text, pid),)

    # Ids of records and documents become xrefs and file names. One that holds a withheld name gets a neutral one.
    neutral_ids: Dict[str, str] = {}
    media_ids = set(records) | {r[0] for r in con.execute("SELECT id FROM documents")} if withheld else set()

    def public_id(key: str) -> str:
        if not (withheld and withheld.find(key)):
            return key
        if key not in neutral_ids:
            number = len(neutral_ids) + 1
            while f'x{number}' in media_ids:
                number += 1
            neutral_ids[key] = f'x{number}'
            media_ids.add(neutral_ids[key])
        return neutral_ids[key]

    xref_s = {}
    used_xrefs = set()
    for rid in sorted(records):
        base = 'S_' + re.sub(r'[^A-Za-z0-9_]', '_', public_id(rid))[:100]
        candidate, suffix = base, 2
        while candidate in used_xrefs:
            candidate, suffix = base + '_' + str(suffix), suffix + 1
        used_xrefs.add(candidate)
        xref_s[rid] = '@' + candidate + '@'

    ev_evidence: Dict[str, List[Tuple[Optional[str], str]]] = defaultdict(list)
    for r in con.execute("SELECT event_id, record_id, confidence FROM event_evidence"):
        ev_evidence[r["event_id"]].append((r["record_id"], r["confidence"]))

    ev_by_person: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    asso_by_person: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    ev_parts_all: Dict[str, List[Tuple[str, str]]] = defaultdict(list)

    try:
        ev_rows = con.execute("""
            SELECT e.id, e.kind, e.date_iso, e.year, e.month, e.day, e.year_end,
                   e.precision, e.orig_date, e.place_id, e.address_id,
                   e.organization_id, e.organization_role, e.occupation, e.detail,
                   ep.person_id, ep.role
            FROM events e
            JOIN event_participants ep ON ep.event_id = e.id
            WHERE e.status = 'accepted'
        """).fetchall()
    except sqlite3.OperationalError:
        ev_rows = con.execute("""
            SELECT e.id, e.kind, e.date_iso, e.year, e.month, e.day, e.year_end,
                   e.precision, e.orig_date, e.place_id, e.address_id,
                   NULL AS organization_id, NULL AS organization_role, NULL AS occupation, e.detail,
                   ep.person_id, ep.role
            FROM events e
            JOIN event_participants ep ON ep.event_id = e.id
            WHERE e.status = 'accepted'
        """).fetchall()

    for r in ev_rows:
        eid, pid, role = r["id"], r["person_id"], r["role"]
        if pid not in pid_set or (restricted and eid in restricted.events):
            continue
        ev_parts_all[eid].append((pid, role))
        if role in ("principal", "groom", "bride"):
            ev_by_person[pid].append(dict(r))

    for eid, parts in ev_parts_all.items():
        principals = [pid for pid, role in parts if role in ("principal", "groom", "bride")]
        for pid, role in parts:
            if role in ("godparent", "witness"):
                rela = "Godparent" if role == "godparent" else "Witness"
                for pr_id in principals:
                    if pr_id != pid:
                        asso_by_person[pr_id].append((pid, rela))

    used_records: Set[str] = set()

    # Scans and photos of private family records stay out of the export, like their text.
    private_records = {row[0] for row in con.execute("SELECT id FROM records WHERE private <> 0")}

    # Records linked to any hidden person stay out of citations, SOUR records, and media.
    hidden_records: Set[str] = set()
    if restricted:
        hidden_records.update(restricted.records | restricted.blank_records)
    if all_hidden_pids:
        for rid, pid_r in con.execute("SELECT record_id, person_id FROM person_records"):
            if rid and pid_r in all_hidden_pids:
                hidden_records.add(rid)
        for rid, pid_r in con.execute("""
            SELECT ee.record_id, ep.person_id
            FROM event_evidence ee
            JOIN event_participants ep ON ep.event_id = ee.event_id
            WHERE ee.record_id IS NOT NULL
        """):
            if pid_r in all_hidden_pids:
                hidden_records.add(rid)
        for rid, a_id, b_id in con.execute("""
            SELECT re.record_id, r.from_person_id, r.to_person_id
            FROM relationship_evidence re
            JOIN relationships r ON r.id = re.relationship_id
            WHERE re.record_id IS NOT NULL
        """):
            if a_id in all_hidden_pids or b_id in all_hidden_pids:
                hidden_records.add(rid)

    # Also hide records that back any hidden sensitive-organisation event of living people
    # and have no deceased participant anywhere on the record (e.g. a register record backing
    # both a living person's membership and their birth/residence events), EXCEPT election
    # candidacy records whose party facts live in structured extra.election_party.
    election_party_by_rec: Dict[str, Dict[str, Any]] = {}
    for rid_r, rec_r in records.items():
        if restricted and rid_r in hidden_records:
            continue
        ep_obj = extract_election_party(rec_r.get("extra_json"))
        if ep_obj is not None:
            election_party_by_rec[rid_r] = ep_obj
    living_by_pid = {
        r[0]: bool(r[1])
        for r in con.execute("SELECT person_id, is_living FROM person_computed")
    }
    rec_has_dead_part: Set[str] = set()
    hidden_records_by_person: Dict[str, Set[str]] = defaultdict(set)
    if organizations:
        rec_has_hidden_sens: Set[str] = set()
        person_rec_hidden: Dict[Tuple[str, str], bool] = {}
        person_rec_visible: Set[Tuple[str, str]] = set()
        for rid, eid, oid in con.execute("""
            SELECT ee.record_id, e.id, e.organization_id
            FROM event_evidence ee
            JOIN events e ON e.id = ee.event_id
            WHERE ee.record_id IS NOT NULL AND e.status <> 'superseded'
        """):
            org_row = organizations.get(oid) if oid else None
            ep_pids = [
                r[0] for r in con.execute("SELECT person_id FROM event_participants WHERE event_id=?", (eid,))
            ]
            has_liv = any(living_by_pid.get(p_id, True) for p_id in ep_pids)
            has_dead = any(not living_by_pid.get(p_id, True) for p_id in ep_pids)
            if has_dead:
                rec_has_dead_part.add(rid)
            is_ep_rec = rid in election_party_by_rec
            org_cat = str((org_row or {}).get("sensitive_category") or "").strip().lower()
            is_sens_org_hidden = (
                org_row is not None
                and _org_hidden_for_living(org_row)
                and not (is_ep_rec and org_cat == "party")
            )
            if is_sens_org_hidden and has_liv and not has_dead:
                rec_has_hidden_sens.add(rid)
            for p_id in ep_pids:
                if is_sens_org_hidden and living_by_pid.get(p_id, True):
                    person_rec_hidden[(p_id, rid)] = True
                else:
                    person_rec_visible.add((p_id, rid))
        for rid in rec_has_hidden_sens:
            if rid not in rec_has_dead_part:
                hidden_records.add(rid)
        for (p_id, rid) in person_rec_hidden:
            if (p_id, rid) not in person_rec_visible:
                hidden_records_by_person[p_id].add(rid)
    else:
        for rid, eid in con.execute("""
            SELECT ee.record_id, e.id
            FROM event_evidence ee
            JOIN events e ON e.id = ee.event_id
            WHERE ee.record_id IS NOT NULL AND e.status <> 'superseded'
        """):
            ep_pids = [
                r[0] for r in con.execute("SELECT person_id FROM event_participants WHERE event_id=?", (eid,))
            ]
            if any(not living_by_pid.get(p_id, True) for p_id in ep_pids):
                rec_has_dead_part.add(rid)

    def media_lines(key):
        if (_media_root is None or _media is None or not key or Path(key).name != key
                or key in private_records or key in hidden_records):
            return []
        for kind in (('sources', 'crops') if _full_res else ('crops',)):
            found = find_media(_media_root, kind, key + '.jpg')
            path = Path(found) if found else None
            if path is not None:
                dest = 'media/' + public_id(key) + '.jpg'
                _media[dest] = str(path)
                return ['1 OBJE'] + _ged_lines(2, 'FILE', dest) + ['3 FORM jpeg']
        return []

    def citation(level, rec_id, conf):
        if rec_id not in records or rec_id in hidden_records:
            return []
        used_records.add(rec_id)
        rec = records[rec_id]
        result = [f'{level} SOUR {xref_s[rec_id]}']
        page = ' '.join(x for x in [rec.get('vol_title'), f"sn. {rec['scan']}" if rec.get('scan') else ''] if x)
        if page:
            result.extend(text_lines(level + 1, 'PAGE', page, (f"volume {rec['volume_id']}, title", rec.get('vol_title')),
                                     (f'record {rec_id}, scan', rec.get('scan'))))
        result.append(f"{level + 1} QUAY {QUAY_MAP.get(conf, '0')}")
        return result

    def event_lines(level, ev):
        result = []
        iso = ev.get('date_iso')
        if not iso and ev.get('year'):
            iso = str(ev['year'])
            if ev.get('month'):
                iso += f"-{ev['month']}"
                if ev.get('day'):
                    iso += f"-{ev['day']}"
        date = _ged_date(iso, ev.get('precision', 'exact'), ev.get('orig_date', ''))
        if privacy == 'full' and not iso and ev.get('precision') == 'unknown':
            original = ev.get('orig_date') or ''
            if gedcom_text_calendar(original) and _TEXT_DATE.fullmatch(original):
                date = original
        if not ev.get('date_iso') and (ev.get('precision') == 'range' or ev.get('year_end')):
            date = f"BET {date} AND {ev['year_end']}" if date and ev.get('year_end') else ''
        if date:
            # JAN 1955 is a month. Only a date that could not be read is somebody's text.
            free = not set(re.findall(r'[^\W\d_]+', date)) <= DATE_WORDS
            result.extend(text_lines(level, 'DATE', date, (f"event {ev['id']}, date", date)) if free
                          else _ged_lines(level, 'DATE', date))
        place = places.get(ev.get('place_id') or '', '')
        address = addresses.get(ev.get('address_id') or '', '')
        where = ((f"place {ev.get('place_id')}, name", place), (f"address {ev.get('address_id')}, label", address))
        if house_in_place and address:
            place = ', '.join(x for x in (place, address) if x)
        if place:
            result.extend(text_lines(level, 'PLAC', place, *where[:2 if house_in_place else 1]))
        if address:
            result.extend(text_lines(level, 'ADDR', address, where[1]))
        for rec_id, conf in ev_evidence.get(ev['id'], []):
            result.extend(citation(level, rec_id, conf))
        return result
    lines: List[str] = [
        "0 HEAD",
        "1 SOUR genealogy-engine",
        "2 NAME genealogy-engine",
        f"1 DATE {datetime.date.today().strftime('%d %b %Y').upper()}",
        "1 GEDC",
        "2 VERS 5.5.1",
        "2 FORM LINEAGE-LINKED",
        "1 CHAR UTF-8",
    ]

    tag_map = {"birth": "BIRT", "baptism": "CHR", "death": "DEAT", "burial": "BURI", "residence": "RESI", "occupation": "OCCU"}

    def _party_sources(rid, ep):
        return tuple((f"record {rid}, election party", text)
                     for text in sorted({v for v in (ep or {}).values() if isinstance(v, str)}))

    for p in persons:
        pid = p["id"]
        is_living = bool(p.get("is_living"))
        lines.append(f"0 {xref_p[pid]} INDI")
        given = (p.get("given_name") or "").strip()
        surname = (p.get("surname") or "").strip()
        original_name = ' '.join(x for x in (given, surname) if x)
        given = re.sub(r'\s*\([^)]*\)', '', given).strip()
        surname = re.sub(r'\s*\([^)]*\)', '', surname).strip()
        name = f"{given} /{surname}/".strip() if given or surname else (
            "" if original_name else (p.get("full_name") or "").strip())
        if hidden(pid):
            name = protected_label if restricted and pid in restricted.persons else (
                living_label if protected[pid] == 'living' else protected_label)
        if name:
            lines.extend(_ged_lines(1, 'NAME', name))
        if not hidden(pid) and p.get("sex") in ("M", "F"):
            lines.append(f"1 SEX {p['sex']}")
        if p.get("familysearch_id") and not hidden(pid):
            lines.extend(text_lines(1, '_FSFTID', p['familysearch_id'],
                                    (f'person {pid}, FamilySearch id', p['familysearch_id'])))

        if not hidden(pid):
            emitted_event_ids: Set[str] = set()
            for ev in ev_by_person.get(pid, []):
                ev_ep = None
                if ev["kind"] == "membership":
                    for rid_e, _ in ev_evidence.get(ev["id"], []):
                        if rid_e and rid_e in election_party_by_rec:
                            ev_ep = election_party_by_rec[rid_e]
                            break
                detail_source = (f"event {ev['id']}, detail", ev.get("detail"))
                party_sources = _party_sources(next((rid for rid, _ in ev_evidence.get(ev["id"], [])
                                                     if ev_ep and election_party_by_rec.get(rid) is ev_ep), None), ev_ep)
                show_ev_ep = ev_ep is not None and (not is_living or not party_hidden_for_living)
                org_id = ev.get("organization_id")
                org = organizations.get(org_id) if org_id else None
                if org is not None:
                    if is_living and _org_hidden_for_living(org):
                        org_cat = str(org.get("sensitive_category") or "").strip().lower()
                        if ev_ep is not None and org_cat == "party":
                            # Keep the neutral candidacy event without party/list info.
                            lines.append("1 EVEN")
                            lines.extend(_ged_lines(2, "TYPE", "Membership"))
                            lines.extend(event_lines(2, ev))
                            if (ev.get("detail") or "").strip():
                                lines.extend(text_lines(2, "NOTE", ev["detail"].strip(), detail_source))
                            emitted_event_ids.add(ev["id"])
                        continue
                    reg_parts = []
                    try:
                        org_ids = json.loads(org.get("identifiers_json") or "{}")
                    except (TypeError, ValueError):
                        org_ids = {}
                    for scheme, code in sorted(org_ids.items()):
                        if code:
                            reg_parts.append(f"{scheme}: {code}")
                    if org.get("url"):
                        reg_parts.append(org["url"])
                    reg_note = " | ".join(reg_parts)
                    org_name = (f"organization {org_id}, name", org["name"])
                    reg_sources = (*((f"organization {org_id}, identifiers", code) for code in org_ids.values()),
                                   (f"organization {org_id}, url", org.get("url")))
                    role_val = (ev.get("organization_role") or ev.get("occupation") or "").strip()
                    role_source = (f"event {ev['id']}, role", role_val)
                    if ev["kind"] == "occupation":
                        lines.extend(text_lines(1, "OCCU", role_val, role_source) if role_val else ["1 OCCU"])
                        lines.extend(text_lines(2, "AGNC", org["name"], org_name))
                        lines.extend(event_lines(2, ev))
                        if reg_note:
                            lines.extend(text_lines(2, "NOTE", reg_note, *reg_sources))
                        emitted_event_ids.add(ev["id"])
                    elif ev["kind"] in ("military", "membership"):
                        ev_type = "Military service" if ev["kind"] == "military" else "Membership"
                        lines.append("1 EVEN")
                        lines.extend(_ged_lines(2, "TYPE", ev_type))
                        lines.extend(text_lines(2, "AGNC", org["name"], org_name))
                        lines.extend(event_lines(2, ev))
                        ep_detail = (
                            format_election_party_event_detail(ev.get("detail") or "", ev_ep)
                            if show_ev_ep else ""
                        )
                        note_text = " | ".join(x for x in (role_val, ep_detail, reg_note) if x)
                        if note_text:
                            lines.extend(text_lines(2, "NOTE", note_text, role_source, *(
                                (detail_source, *party_sources) if ep_detail else ()), *reg_sources))
                        emitted_event_ids.add(ev["id"])
                    else:
                        gtag = tag_map.get(ev["kind"])
                        if not gtag:
                            continue
                        lines.append(f"1 {gtag}")
                        lines.extend(text_lines(2, "AGNC", org["name"], org_name))
                        lines.extend(event_lines(2, ev))
                        if reg_note:
                            lines.extend(text_lines(2, "NOTE", reg_note, *reg_sources))
                        emitted_event_ids.add(ev["id"])
                    continue
                if ev_ep is not None:
                    lines.append("1 EVEN")
                    lines.extend(_ged_lines(2, "TYPE", "Membership"))
                    lines.extend(event_lines(2, ev))
                    ev_note = (
                        format_election_party_event_detail(ev.get("detail") or "", ev_ep)
                        if show_ev_ep else (ev.get("detail") or "").strip()
                    )
                    if ev_note:
                        lines.extend(text_lines(2, "NOTE", ev_note, detail_source,
                                                *(party_sources if show_ev_ep else ())))
                    emitted_event_ids.add(ev["id"])
                    continue
                gtag = tag_map.get(ev["kind"])
                if not gtag:
                    continue
                lines.append(f"1 {gtag}")
                lines.extend(event_lines(2, ev))
                emitted_event_ids.add(ev["id"])

            notes = None if restricted and pid in restricted.quiet_persons else p.get('notes')
            if notes:
                lines.extend(text_lines(1, 'NOTE', notes, (f'person {pid}, notes', notes, *meant('notes', pid))))
            if '(' in original_name:
                # The name itself is published anyway. Only what was added to it can name someone else.
                added = ' '.join(re.findall(r'\(.*', original_name, flags=re.S))
                text_lines(1, 'NOTE', added, (f'person {pid}, name', added))
                lines.extend(_ged_lines(1, 'NOTE', original_name))
            cited = {rid for ev in ev_by_person.get(pid, []) if ev['id'] in emitted_event_ids
                     for rid, _ in ev_evidence.get(ev['id'], []) if rid and rid not in hidden_records}
            for rec in con.execute('SELECT DISTINCT record_id, confidence FROM person_records WHERE person_id=?', (pid,)):
                rid_pr = rec['record_id']
                if (rid_pr and rid_pr not in cited and rid_pr not in hidden_records
                        and rid_pr not in hidden_records_by_person.get(pid, ())):
                    lines.extend(citation(1, rid_pr, rec['confidence']))
                    cited.add(rid_pr)
            for rid in sorted(cited):
                lines.extend(media_lines(rid))
            for doc in con.execute('SELECT document_id FROM document_persons WHERE person_id=?', (pid,)):
                people = con.execute('SELECT person_id FROM document_persons WHERE document_id=?', (doc[0],)).fetchall()
                if all(row[0] in protected and not hidden(row[0]) for row in people):
                    lines.extend(media_lines(doc[0]))

            for other_pid, rela in sorted(set(asso_by_person.get(pid, []))):
                if other_pid in xref_p and not hidden(other_pid):
                    lines.append(f"1 ASSO {xref_p[other_pid]}")
                    lines.append(f"2 RELA {rela}")

        for fid in famc_by_person.get(pid, []):
            lines.append(f"1 FAMC {fid}")
        for fid in fams_by_person.get(pid, []):
            lines.append(f"1 FAMS {fid}")

    for fid, husb, wife, children in fam_list:
        lines.append(f"0 {fid} FAM")
        if husb:
            lines.append(f"1 HUSB {xref_p[husb]}")
        if wife:
            lines.append(f"1 WIFE {xref_p[wife]}")
        if husb and wife and not hidden(husb) and not hidden(wife):
            seen = set()
            husband_events = [e for e in ev_by_person.get(husb, []) if e['kind'] == 'marriage']
            wife_events = [e for e in ev_by_person.get(wife, []) if e['kind'] == 'marriage']
            matched = {(e['date_iso'], e['place_id']) for e in husband_events if e.get('date_iso')}
            matched &= {(e['date_iso'], e['place_id']) for e in wife_events if e.get('date_iso')}
            emitted_matches = set()
            for ev in ev_by_person.get(husb, []) + ev_by_person.get(wife, []):
                participants = {pid for pid, role in ev_parts_all[ev['id']] if role in ('principal', 'groom', 'bride')}
                match = (ev.get('date_iso'), ev.get('place_id'))
                shared = {husb, wife} <= participants
                if ev['kind'] == 'marriage' and ev['id'] not in seen and (shared or match in matched and match not in emitted_matches):
                    lines.append('1 MARR')
                    lines.extend(event_lines(2, ev))
                    seen.add(ev['id'])
                    emitted_matches.add(match)
        for ch in children:
            lines.append(f"1 CHIL {xref_p[ch]}")

    for rec_id in sorted(used_records):
        rec = records[rec_id]
        ep_rec = election_party_by_rec.get(rec_id)
        show_ep_rec = ep_rec is not None and (not party_hidden_for_living or rec_id in rec_has_dead_part)
        lines.append(f"0 {xref_s[rec_id]} SOUR")
        base_title = rec.get('title') or public_id(rec_id)
        title = format_election_party_title(base_title, ep_rec) if show_ep_rec else base_title
        if rec.get('date_iso') or rec.get('date_text'):
            title += ' ' + (rec.get('date_text') or rec['date_iso'])
        party = _party_sources(rec_id, ep_rec) if show_ep_rec else ()
        lines.extend(text_lines(1, "TITL", title, (f'record {rec_id}, title', rec.get('title'), *meant('title', rec_id)),
                                (f'record {rec_id}, date text', rec['date_text']) if rec.get('date_text')
                                else (f'record {rec_id}, date', rec.get('date_iso')), *party))
        publ = ', '.join(x for x in (rec.get('archive'), rec.get('vol_title'), rec.get('scan')) if x)
        if publ:
            lines.extend(text_lines(1, 'PUBL', publ, (f"volume {rec['volume_id']}, archive", rec.get('archive')),
                                    (f"volume {rec['volume_id']}, title", rec.get('vol_title')),
                                    (f'record {rec_id}, scan', rec.get('scan'))))
        text_val = rec.get('translation_text') or rec.get('summary') or ''
        if show_ep_rec and not rec.get('translation_text') and text_val:
            text_val = format_election_party_summary(text_val, ep_rec)
        if text_val:
            source = 'translation' if rec.get('translation_text') else 'summary'
            lines.extend(text_lines(1, 'TEXT', text_val, (f'record {rec_id}, {source}', rec.get('translation_text')
                                                          or rec.get('summary'), *meant(source, rec_id)),
                                    *party))
        if rec.get("url"):
            lines.extend(text_lines(1, "NOTE", rec["url"], (f'record {rec_id}, url', rec['url'])))

    if findings:
        listed = proj.get("gedcom_reviewed_texts")
        names = dict(con.execute("SELECT id, full_name FROM persons"))
        left = Findings(findings, settled, {*reviewed(), *(map(str, listed) if isinstance(listed, list) else ())}, names, namesakes,
                        withheld, kept)
        if left:
            blocked = SharedEditionBlocked(left.problems())
            blocked.review = left.report()
            raise blocked

    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def export_gedcom_bundle(con: sqlite3.Connection, output, root, bundle_mode: str = 'zip',
                         full_res: bool = False, overwrite: bool = False, **kwargs) -> None:
    """Write a GEDCOM and its referenced media to a directory or ZIP archive."""
    if bundle_mode not in ('zip', 'dir'):
        raise ValueError('Unknown bundle mode: ' + bundle_mode)
    output = Path(output)
    if output.exists() and not overwrite:
        raise FileExistsError(str(output))
    if output.exists() and bundle_mode == 'dir':
        if not output.is_dir() or any(p.name not in ('rodokmen.ged', 'media') for p in output.iterdir()):
            raise FileExistsError('Directory contains unrelated files: ' + str(output))
    media: Dict[str, str] = {}
    ged = export_gedcom(con, _media_root=str(root), _media=media, _full_res=full_res, **kwargs)
    if bundle_mode == 'zip':
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(output), 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('rodokmen.ged', ged.encode('utf-8'))
            for name, source in sorted(media.items()):
                archive.write(source, name)
    else:
        output.mkdir(parents=True, exist_ok=True)
        target_media = output / 'media'
        if target_media.exists():
            shutil.rmtree(str(target_media))
        target_media.mkdir()
        with (output / 'rodokmen.ged').open('w', encoding='utf-8', newline='\n') as stream:
            stream.write(ged)
        for name, source in sorted(media.items()):
            shutil.copyfile(source, str(output / name))
