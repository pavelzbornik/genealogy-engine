"""Read-only quality checks for the canonical genealogy projection."""
from __future__ import annotations

import datetime
import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .calendars import fold_ascii
from .edits import _NAME_PLACEHOLDERS, _is_placeholder_name_part
from .ideas import in_lineage
from .marks import face_problems, mark_problems
from .unnamed import birth_claims, linked_record, name_error
from .reasoner import _haversine_km
from .layout import find_media, folder_name, media_heads
from .vocab import (
    VALID_RESEARCH_STATUSES as _VOCAB_RESEARCH_STATUSES,
    canonical_historical_event_kind,
    read_field,
)


# A hamlet or house further than this from its commune's point is likely geocoded to the wrong place.
ADDRESS_MAX_KM_FROM_PLACE = 10.0

AUDIT_SECTIONS = ("graph", "duplicates", "godparents", "references", "media", "research", "content", "links",
                  "extraction", "consistency")

_STATIC_WEB_ROUTES = {
    "/",
    # Czech
    "/predci/", "/prehled/", "/rody/", "/velka-rodina/", "/vejir/", "/mapa/",
    "/domy/", "/obce/", "/hledame/", "/hledat/", "/denik/", "/novinky/",
    "/pribehy/", "/zajimavosti/", "/zapisy/", "/kniha/", "/organizace/",
    "/rodokmen.ged", "/plakat-vejir.svg", "/plakat-vejir.png",
    "/velka-rodina.json", "/denik-index.json",
    # English (canonical)
    "/ancestors/", "/overview/", "/lineages/", "/family-tree/", "/fan/", "/map/",
    "/houses/", "/places/", "/research/", "/search/", "/log/", "/news/",
    "/stories/", "/highlights/", "/records/", "/book/", "/organizations/",
    "/tree.ged", "/fan-poster.svg", "/fan-poster.png",
    "/family-tree.json", "/log-index.json",
    # French
    "/ancetres/", "/apercu/", "/lignees/", "/grande-famille/", "/eventail/", "/carte/",
    "/maisons/", "/communes/", "/recherches/", "/rechercher/", "/journal/", "/actualites/",
    "/recits/", "/curiosites/", "/actes/", "/livre/", "/organisations/",
    "/arbre.ged", "/poster-eventail.svg", "/poster-eventail.png",
    "/grande-famille.json", "/journal-index.json",
}
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\((/[^)\s]+)\)")
_HTML_ATTR_RE = re.compile(r"""(?:href|src)=["'](/[^"']+)["']""", re.I)

EVENT_KINDS = ("valka", "mor", "nemoc", "hlad", "pravo", "puda", "skola", "doprava", "stat", "prumysl", "kriz", "obecne")

VALID_RESEARCH_STATUSES = set(_VOCAB_RESEARCH_STATUSES)

_GODPARENT_LINE_RE = re.compile(
    r"^(?:\[?(?:Kmot(?:r|ra|ři)|Svěd(?:ek|ci|kyně)|Bába|Porodní bába|Pathen?|Taufpaten?|Zeugen?)\]?\s*:?)\s*(.+)$",
    re.M | re.I,
)

_SENSITIVE_RE = re.compile(
    r"sebevra|vzal[a]? si život|oběsil|zastřelil[a]? se|utopil[a]? se|alkohol|vězen|kriminál|"
    r"rozvod|rozvedl|psychiatr|léčebn|duševn|rakovin|nemanželsk|cizoložst|dluh|exekuc|interrupc|potrat",
    re.I,
)
_NEWS_JARGON_RE = re.compile(
    r"(?:(?:^|[\s(`\"'])(?:data|tools|pracovni|work)/[\w./-]+|"
    r"\b[\w-]+\.(?:json|jsonl|py|sqlite)\b|"
    r"\b(?:record\s+apply|engine\.py|git\s+commit|git\s+push)\b)",
    re.I,
)
_NEGATION_RE = re.compile(
    r"(?:^|\s)(?:bez|žádn\w*|nejsou|nebyl\w*|neměl\w*|nemá\w*|není)\s+(?:\w+\s+)?$",
    re.I,
)
_DATE_RE = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|\d{4}|\d{1,2}\.\s*\d{1,2}\.\s*\d{4})$")


@dataclass
class AuditFinding:
    category: str
    severity: str
    code: str
    message: str
    entity_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _main_person_set(con) -> Set[str]:
    return {
        str(r[0])
        for r in con.execute("SELECT person_id FROM person_computed WHERE in_main_component=1")
    }


def _project_json(con) -> Dict[str, Any]:
    try:
        row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
        if row and row[0]:
            return json.loads(row[0])
    except Exception:
        pass
    return {}


# Volume kinds with no archive scan to crop: family papers and testimony, online trees, database extracts.
FAMILY_VOLUME_KINDS = ("family_document", "family_tree", "interview", "gravestone")
NO_SCAN_VOLUME_KINDS = FAMILY_VOLUME_KINDS + ("external_tree", "database")


def _lang(code: str) -> str:
    return code.strip().lower().replace("_", "-").split("-")[0]


def address_slug(address_id: str, extra: Optional[Dict[str, Any]] = None) -> str:
    """The token of an address's web URL, as the web builds it (db.ts and views.ts addressSlug)."""
    if extra and extra.get("slug"):
        return str(extra["slug"])
    tail = address_id[5:] if address_id.startswith("addr_") else address_id
    idx = tail.rfind("_")
    return f"{tail[:idx]}-{tail[idx + 1:]}" if idx > 0 else tail


def _table_exists(con, table: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


# Keep in step with `stories` in engine/web/src/i18n/routes.ts.
_STORIES_ROUTE_BY_LOCALE = {"cs": "/pribehy/", "fr": "/recits/", "en": "/stories/"}
# The main story, in the order the web's getMainStory tries them (views.ts MAIN_STORY_PATHS).
_MAIN_STORY_PATHS = ("data/story.md", "data/pribeh.md")
_STORY_FILE_RE = re.compile(r"^data/(?:pribehy|stories)/(.+)\.md$")


def _stories_route(proj: Dict[str, Any]) -> str:
    """The locale's stories route, as the web's getRoutes picks it (unknown locales fall back to en)."""
    locale = str(proj.get("locale") or "cs").lower()[:2]
    return _STORIES_ROUTE_BY_LOCALE.get(locale, "/stories/")


def _resolve_story_link(url: Any, route: str, story_paths: Set[str]) -> Optional[str]:
    """Return the story row a web link points to, resolved the way the web's getStoryBySlug does."""
    u = str(url or "").strip().split("#", 1)[0].split("?", 1)[0]
    if u.rstrip("/") in {r.rstrip("/") for r in (route, "/stories/", "/pribehy/")}:
        # The bare stories route is the main story, as on the home page (index.astro, getMainStory).
        return next((p for p in _MAIN_STORY_PATHS if p in story_paths), None)
    if u.startswith(route):
        slug = u[len(route):].strip("/")
    else:
        return None
    if not slug:
        return None
    for cand in (f"data/pribehy/{slug}.md", f"data/stories/{slug}.md", f"data/{slug}.md"):
        if cand in story_paths:
            return cand
    return None


def check_cardinality_and_conflicts(con, main_only: bool = False) -> List[AuditFinding]:
    """Report parent conflicts and ancestors reached at multiple positions."""
    findings: List[AuditFinding] = []
    allowed = _main_person_set(con) if main_only else None
    parents: Dict[str, Set[str]] = defaultdict(set)
    links: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for ident, parent, child, status in con.execute(
        "SELECT id, from_person_id, to_person_id, status FROM relationships "
        "WHERE kind='parent_child' ORDER BY id"
    ):
        if allowed is not None and child not in allowed and parent not in allowed:
            continue
        if status == "accepted":
            parents[child].add(parent)
            links[(parent, child)].append(ident)
        else:
            findings.append(
                AuditFinding(
                    "graph",
                    "warning",
                    "conflicting_parent",
                    "Parent relationship is not accepted: " + ident,
                    [parent, child, ident],
                )
            )
    for child, values in sorted(parents.items()):
        if len(values) > 2:
            findings.append(
                AuditFinding(
                    "graph",
                    "error",
                    "too_many_parents",
                    "More than two accepted parents for " + child,
                    [child] + sorted(values),
                )
            )
    for (parent, child), ids in sorted(links.items()):
        if len(ids) > 1:
            findings.append(
                AuditFinding(
                    "graph",
                    "warning",
                    "duplicate_relationship",
                    "Multiple parent links between " + parent + " and " + child,
                    [parent, child] + ids,
                )
            )
    roles = {(child, role): ident for ident, child, role in con.execute(
        "SELECT id, to_person_id, role FROM relationships WHERE kind='parent_child' AND status='accepted' ORDER BY id"
    )}
    for person, extra in con.execute("SELECT id, extra_json FROM persons ORDER BY id"):
        if allowed is not None and person not in allowed:
            continue
        try:
            marks = json.loads(extra or "{}").get("unnamed_parents") or {}
        except (ValueError, AttributeError):
            continue
        for role in ("father", "mother"):
            if role in marks and (person, role) in roles:
                findings.append(
                    AuditFinding(
                        "graph",
                        "warning",
                        "unnamed_parent_conflict",
                        f"{person} is marked as having no named {role}, but relationship {roles[(person, role)]} "
                        f"gives one; run: person unnamed-parent {person} {role} --clear",
                        [person, roles[(person, role)]],
                    )
                )
    for person, positions in con.execute(
        "SELECT person_id, all_kekules_json FROM person_computed ORDER BY person_id"
    ):
        if allowed is not None and person not in allowed:
            continue
        if len(json.loads(positions or "[]")) > 1:
            findings.append(
                AuditFinding(
                    "graph",
                    "info",
                    "implex",
                    "Ancestor appears at multiple positions: " + person,
                    [person],
                )
            )
    return findings


def check_duplicates(con, main_only: bool = False) -> List[AuditFinding]:
    """Find possible duplicate people, repeated identifiers, and double links (`dvoji`)."""
    from .duplicates import DuplicateCheck
    from .ontology import load_ontology

    findings: List[AuditFinding] = []
    allowed = _main_person_set(con) if main_only else None
    groups: Dict[str, List[Any]] = defaultdict(list)
    for row in con.execute(
        "SELECT p.id, p.given_name, p.surname, c.birth_year, c.death_year, "
        "c.birth_date, c.death_date FROM persons p LEFT JOIN person_computed c ON c.person_id=p.id ORDER BY p.id"
    ):
        if allowed is not None and row[0] not in allowed:
            continue
        surname = fold_ascii(row[2] or "").strip().lower()
        if surname:
            groups[surname].append(row)

    linked = {
        frozenset((a, b))
        for a, b in con.execute("SELECT from_person_id, to_person_id FROM relationships WHERE status='accepted'")
    }
    check = DuplicateCheck(con, load_ontology(_project_json(con).get("adapters") or ("cz", "fr")))
    same_spelling: Set[frozenset] = set()
    for group in groups.values():
        # Large surname studies can have thousands of entries in one group. Index the
        # exact given-name matches once, preserving the existing pair order.
        names: Dict[str, List[Any]] = defaultdict(list)
        starts = []
        for row in group:
            matches = names[fold_ascii(row[1] or "").lower()]
            matches.append(row)
            starts.append((matches, len(matches)))
        for a, (matches, start) in zip(group, starts):
            if not a[1]:
                continue
            for b in matches[start:]:
                if frozenset((a[0], b[0])) in linked:
                    continue
                close = any(
                    x is not None and y is not None and abs(x - y) <= 3
                    for x, y in ((a[3], b[3]), (a[4], b[4]))
                )
                exact = any(
                    x and y and len(x) == 10 and x == y
                    for x, y in ((a[5], b[5]), (a[6], b[6]))
                )
                if (close or exact) and not check.parents_differ(a[0], b[0]):
                    same_spelling.add(frozenset((a[0], b[0])))
                    findings.append(
                        AuditFinding(
                            "duplicates",
                            "warning",
                            "candidate_duplicate",
                            f"Possible duplicate persons: {a[0]} / {b[0]}",
                            [a[0], b[0]],
                        )
                    )
    for a_id, b_id in check.spelling_variants(allowed, linked | same_spelling):
        findings.append(
            AuditFinding(
                "duplicates",
                "warning",
                "candidate_duplicate",
                f"Possible duplicate persons, spelled differently: {a_id} / {b_id}",
                [a_id, b_id],
            )
        )

    for fs_id, ids in con.execute(
        "SELECT familysearch_id, group_concat(id, char(31)) FROM persons "
        "WHERE familysearch_id IS NOT NULL AND familysearch_id <> '' "
        "GROUP BY familysearch_id HAVING count(*) > 1"
    ):
        id_list = sorted(x for x in ids.split("\x1f") if allowed is None or x in allowed)
        if len(id_list) > 1:
            findings.append(
                AuditFinding(
                    "duplicates",
                    "error",
                    "duplicate_familysearch_id",
                    "Repeated FamilySearch ID: " + fs_id,
                    id_list,
                )
            )

    # A person page opens by slug or by id, so two persons sharing one leave the second without a page.
    tokens: Dict[str, Set[str]] = defaultdict(set)
    for ident, slug in con.execute("SELECT id, slug FROM persons"):
        tokens[ident].add(ident)
        if slug:
            tokens[slug].add(ident)
    for token, owners in sorted(tokens.items()):
        if len(owners) > 1 and (allowed is None or owners & allowed):
            findings.append(
                AuditFinding(
                    "duplicates",
                    "error",
                    "duplicate_person_slug",
                    f"Persons share the page address '{token}': rename one with `person set-name <id> --refresh-slug`",
                    sorted(owners),
                )
            )

    if _table_exists(con, "person_legacy_ids"):
        for leg_id, ids in con.execute(
            "SELECT legacy_id, group_concat(DISTINCT person_id) FROM person_legacy_ids "
            "GROUP BY legacy_id HAVING count(DISTINCT person_id) > 1"
        ):
            id_list = sorted(x for x in str(ids).split(",") if allowed is None or x in allowed)
            if len(id_list) > 1:
                findings.append(
                    AuditFinding(
                        "duplicates",
                        "error",
                        "duplicate_legacy_id",
                        "Repeated legacy ID mapping: " + leg_id,
                        id_list,
                    )
                )

    # `dvoji`: pairs of persons connected by more than one distinct accepted relationship kind
    pair_kinds: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    for a, b, kind in con.execute(
        "SELECT from_person_id, to_person_id, kind FROM relationships WHERE status='accepted'"
    ):
        if allowed is not None and a not in allowed and b not in allowed:
            continue
        pair = (a, b) if a <= b else (b, a)
        pair_kinds[pair].add(kind)
    for (a, b), kinds in sorted(pair_kinds.items()):
        if len(kinds) > 1:
            findings.append(
                AuditFinding(
                    "duplicates",
                    "info",
                    "dvoji_relationship",
                    f"Persons share multiple relationship kinds ({', '.join(sorted(kinds))}): {a}, {b}",
                    [a, b],
                )
            )
    return findings


def check_recurring_godparents(con) -> List[AuditFinding]:
    """Port `graf_kontrola.py kmotri`: recurring godparents/witnesses/midwives across >=2 records."""
    findings: List[AuditFinding] = []
    by_norm: Dict[str, Dict[str, Any]] = {}

    def _add(name: str, rec_id: str) -> None:
        clean = " ".join(name.strip().split())
        if len(clean) < 3:
            return
        key = fold_ascii(clean).lower()
        if not key:
            return
        entry = by_norm.setdefault(key, {"name": clean, "records": set()})
        entry["records"].add(rec_id)

    for rec_id, orig_text in con.execute(
        "SELECT id, orig_text FROM records WHERE orig_text IS NOT NULL AND orig_text <> '' ORDER BY id"
    ):
        for match in _GODPARENT_LINE_RE.finditer(orig_text):
            head = match.group(1).split(",")[0]
            for part in re.split(r"\s+(?:a|und|et|&)\s+|;", head):
                part = re.sub(r"\([^)]*\)", "", part).strip(" .:-")
                if len(part.split()) >= 2:
                    _add(part, rec_id)

    for person_name, rec_id in con.execute(
        "SELECT DISTINCT p.full_name, ee.record_id "
        "FROM event_participants ep "
        "JOIN persons p ON p.id = ep.person_id "
        "JOIN event_evidence ee ON ee.event_id = ep.event_id "
        "WHERE ep.role IN ('godparent', 'witness') AND ee.record_id IS NOT NULL "
        "ORDER BY p.full_name, ee.record_id"
    ):
        if person_name and rec_id:
            _add(str(person_name), str(rec_id))

    for entry in sorted(by_norm.values(), key=lambda x: (-len(x["records"]), fold_ascii(x["name"]).lower())):
        recs = sorted(entry["records"])
        if len(recs) >= 2:
            findings.append(
                AuditFinding(
                    "godparents",
                    "info",
                    "recurring_godparent",
                    f"{entry['name']} appears in {len(recs)} records",
                    recs,
                )
            )
    return findings


def check_references_and_media(
    con, root: Any, *, include_references: bool = True, include_media: bool = True
) -> List[AuditFinding]:
    """Check referential integrity, media completeness, coordinates, and address evidence."""
    findings: List[AuditFinding] = []
    root_path = Path(root)

    if include_references:
        references = [
            ("records", "id", "volume_id", "volumes", "missing_volume"),
            ("person_records", "record_id", "person_id", "persons", "missing_person"),
            ("person_records", "person_id", "record_id", "records", "missing_record"),
            ("document_persons", "document_id", "person_id", "persons", "missing_person"),
            ("document_persons", "person_id", "document_id", "documents", "missing_document"),
            ("research_item_persons", "item_id", "person_id", "persons", "missing_person"),
            ("research_item_persons", "person_id", "item_id", "research_items", "missing_research_item"),
            ("events", "id", "place_id", "places", "missing_place"),
            ("events", "id", "address_id", "addresses", "missing_address"),
            ("events", "id", "organization_id", "organizations", "missing_organization"),
            ("organizations", "id", "seat_place_id", "places", "missing_place"),
            ("organizations", "id", "seat_address_id", "addresses", "missing_address"),
        ]
        for table, owner, ref, target, code in references:
            if not (_table_exists(con, table) and _table_exists(con, target)):
                continue
            query = (
                "SELECT a.{0}, a.{1} FROM {2} a LEFT JOIN {3} b ON b.id=a.{1} "
                "WHERE a.{1} IS NOT NULL AND a.{1} <> '' AND b.id IS NULL"
            ).format(owner, ref, table, target)
            for ident, missing in con.execute(query):
                findings.append(
                    AuditFinding(
                        "references",
                        "error",
                        code,
                        table + " references missing " + target,
                        [str(ident), str(missing)],
                    )
                )

        if _table_exists(con, "organizations"):
            seen_org_ids: Dict[Tuple[str, str], str] = {}
            for oid, raw_ids in con.execute("SELECT id, identifiers_json FROM organizations ORDER BY id"):
                try:
                    parsed = json.loads(raw_ids or "{}")
                except (TypeError, ValueError):
                    parsed = {}
                if not isinstance(parsed, dict):
                    continue
                for scheme, code in sorted(parsed.items()):
                    norm = str(code or "").strip()
                    if not norm:
                        continue
                    key = (str(scheme), norm)
                    if key in seen_org_ids:
                        findings.append(
                            AuditFinding(
                                "references",
                                "error",
                                "duplicate_organization_identifier",
                                f"Organizations {seen_org_ids[key]} and {oid} share {scheme}={norm}",
                                [seen_org_ids[key], oid],
                            )
                        )
                    else:
                        seen_org_ids[key] = oid

        for (ident,) in con.execute(
            "SELECT person_id FROM person_computed c WHERE is_direct_ancestor=1 "
            "AND derived_status='doc' AND NOT EXISTS "
            "(SELECT 1 FROM person_records p WHERE p.person_id=c.person_id)"
        ):
            findings.append(
                AuditFinding(
                    "references",
                    "warning",
                    "ancestor_without_record",
                    "Documented ancestor without record: " + ident,
                    [ident],
                )
            )
        for event, place in con.execute(
            "SELECT DISTINCT e.id, e.place_id FROM events e "
            "JOIN places p ON p.id=e.place_id JOIN event_participants ep ON ep.event_id=e.id "
            "JOIN person_computed c ON c.person_id=ep.person_id WHERE e.status='accepted' "
            "AND c.is_direct_ancestor=1 AND (p.lat IS NULL OR p.lon IS NULL)"
        ):
            findings.append(
                AuditFinding(
                    "references",
                    "warning",
                    "missing_coordinates",
                    "Place has no coordinates: " + place,
                    [event, place],
                )
            )
        if _table_exists(con, "addresses"):
            for aid, a_lat, a_lon, p_lat, p_lon in con.execute(
                "SELECT a.id, a.lat, a.lon, p.lat, p.lon FROM addresses a LEFT JOIN places p ON p.id=a.place_id "
                "ORDER BY a.id"
            ):
                if a_lat is None or a_lon is None:
                    findings.append(AuditFinding(
                        "references", "warning", "address_without_coordinates",
                        f"Address {aid} has no coordinates, so it is missing from the maps. Add lat/lon from "
                        "IGN Géoplateforme, the cadastre or OSM with `registry upsert addresses`.",
                        [aid],
                    ))
                elif p_lat is not None and p_lon is not None:
                    km = _haversine_km(a_lat, a_lon, p_lat, p_lon)
                    if km > ADDRESS_MAX_KM_FROM_PLACE:
                        findings.append(AuditFinding(
                            "references", "warning", "address_far_from_place",
                            f"Address {aid} is {km:.0f} km from its place; check its coordinates and place_id.",
                            [aid],
                        ))
        for event, address in con.execute(
            "SELECT e.id, e.address_id FROM events e WHERE e.address_id IS NOT NULL "
            "AND e.address_id <> '' AND NOT EXISTS (SELECT 1 FROM event_evidence v "
            "JOIN records r ON r.id=v.record_id WHERE v.event_id=e.id)"
        ):
            findings.append(
                AuditFinding(
                    "references",
                    "warning",
                    "address_without_evidence",
                    "Address has no record evidence: " + address,
                    [event, address],
                )
            )

    for code, rec_id, mark_id, problem in mark_problems(con):
        findings.append(AuditFinding("references", "warning", code, f"{rec_id}, mark {mark_id}: {problem}", [rec_id]))

    for code, doc_id, problem in face_problems(con):
        findings.append(AuditFinding("references", "warning", code, f"{doc_id}, {problem}", [doc_id]))

    if include_media:
        locale = _lang(_project_json(con).get("locale") or "")
        for ident, url, orig, translation, boxes, lang, portal, vol_extra in con.execute(
            "SELECT r.id, r.url, COALESCE(NULLIF(r.orig_text, ''), p.orig_text, ''), "
            "COALESCE(NULLIF(r.translation_text, ''), p.translation_text, ''), r.boxes_json, r.orig_lang, "
            "v.portal, v.extra_json "
            "FROM records r LEFT JOIN private_record_texts p ON p.record_id = r.id "
            "LEFT JOIN volumes v ON v.id = r.volume_id ORDER BY r.id"
        ):
            crop = Path(find_media(root_path, "crops", ident + ".jpg") or root_path / folder_name(root_path, "crops") / (ident + ".jpg"))
            scan = Path(find_media(root_path, "sources", ident + ".jpg") or root_path / folder_name(root_path, "sources") / (ident + ".jpg"))
            try:
                vol_kind = str((json.loads(vol_extra or "{}") or {}).get("kind") or "")
            except ValueError:
                vol_kind = ""
            # A family volume, a tree or a database extract has no archive scan; an unknown volume still counts as one.
            family = portal == "family" or vol_kind in FAMILY_VOLUME_KINDS
            scanless = portal is not None and (family or not portal or vol_kind in NO_SCAN_VOLUME_KINDS)
            checks = [
                ("missing_url", not url and not family),
                ("missing_crop", not crop.is_file() and not scanless),
                ("missing_scan", not scan.is_file() and not scanless),
                ("missing_boxes", crop.is_file() and not scanless and not json.loads(boxes or "[]")),
                ("missing_transcription", not orig),
                # Text in the workspace's own language (or family testimony with unspecified language) needs no translation.
                ("missing_translation", not translation and not (locale and _lang(lang or "") == locale) and not (family and not (lang or "").strip())),
            ]
            for code, missing in checks:
                if missing:
                    findings.append(
                        AuditFinding(
                            "media",
                            "warning",
                            code,
                            code.replace("_", " ") + ": " + ident,
                            [ident],
                        )
                    )

        if _table_exists(con, "documents"):
            for doc_id, caption in con.execute("SELECT id, caption FROM documents ORDER BY id"):
                if not (caption or "").strip():
                    findings.append(
                        AuditFinding(
                            "media",
                            "warning",
                            "document_missing_caption",
                            "Document missing caption: " + doc_id,
                            [doc_id],
                        )
                    )
                has_img = bool(find_media(root_path, "crops", doc_id + ".jpg") or find_media(root_path, "sources", doc_id + ".jpg"))
                if not has_img:
                    findings.append(
                        AuditFinding(
                            "media",
                            "warning",
                            "document_missing_image",
                            "Document missing image file: " + doc_id,
                            [doc_id],
                        )
                    )
    return findings


def _is_approved(text: str, match: re.Match, approved: Sequence[str]) -> bool:
    for snippet in approved:
        pos = text.find(snippet)
        while pos >= 0:
            if pos <= match.start() and match.end() <= pos + len(snippet):
                return True
            pos = text.find(snippet, pos + 1)
    return False


def _is_negated(text: str, match: re.Match) -> bool:
    prefix = text[max(0, match.start() - 30) : match.start()]
    return bool(_NEGATION_RE.search(prefix))


def check_research_and_content(
    con, root: Any, *, include_research: bool = True, include_content: bool = True
) -> List[AuditFinding]:
    """Validate research items/events, lineages/stories, historical events, and sensitive text."""
    findings: List[AuditFinding] = []
    root_path = Path(root)
    proj = _project_json(con)

    if include_research and _table_exists(con, "research_items"):
        for item_id, title, status in con.execute(
            "SELECT id, title, status FROM research_items ORDER BY id"
        ):
            if not (title or "").strip():
                findings.append(
                    AuditFinding("research", "error", "research_missing_title", f"Research item missing title: {item_id}", [item_id])
                )
            if status and str(status) not in VALID_RESEARCH_STATUSES:
                findings.append(
                    AuditFinding(
                        "research",
                        "error",
                        "research_invalid_status",
                        f"Research item {item_id} has unknown status: {status}",
                        [item_id],
                    )
                )
        if _table_exists(con, "research_events"):
            for ev_id, item_ids_json, ev_date in con.execute(
                "SELECT id, item_ids_json, event_date FROM research_events ORDER BY id"
            ):
                if ev_date and not _DATE_RE.match(str(ev_date).strip()):
                    ents = [str(ev_id)]
                    try:
                        ents = [str(x) for x in json.loads(item_ids_json or "[]")] + ents
                    except ValueError:
                        pass
                    findings.append(
                        AuditFinding(
                            "research",
                            "warning",
                            "research_invalid_date",
                            f"Research event {ev_id} has invalid date: {ev_date}",
                            ents,
                        )
                    )

    if include_content:
        lineages = proj.get("lineages") or []
        stories_route = _stories_route(proj)
        story_rows: List[Tuple[str, Any, Any]] = []
        if _table_exists(con, "stories"):
            story_rows = [
                (str(p).replace("\\", "/"), t, b)
                for p, t, b in con.execute("SELECT path, title, body FROM stories ORDER BY path")
            ]
        story_paths: Set[str] = {r[0] for r in story_rows}
        # Story rows the web builds a page for (views.ts listStories): no news or curiosities page,
        # and no data/pribeh.md page when data/story.md exists. Links resolve against these only.
        web_story_paths: Set[str] = {
            p for p in story_paths if not p.endswith(("novinky.md", "news.md", "zajimavosti.md", "curiosities.md"))
        }
        if _MAIN_STORY_PATHS[0] in web_story_paths:
            web_story_paths.difference_update(_MAIN_STORY_PATHS[1:])
        # Story rows something links to: lineages[].story and branches' extra.stories.
        linked_story_paths: Set[str] = set()
        seen_slugs: Set[str] = set()
        seen_names: Set[str] = set()
        lineage_slugs: Set[str] = set()
        lineage_k_by_slug: Dict[str, int] = {}
        linked_story_slugs: Set[str] = set()
        for lin in lineages:
            slug = str(lin.get("slug") or "").strip()
            name = str(lin.get("name") or "").strip()
            if slug:
                lineage_slugs.add(slug)
                if slug in seen_slugs:
                    findings.append(
                        AuditFinding("content", "error", "duplicate_lineage_slug", f"Duplicate lineage slug: {slug}", [slug])
                    )
                seen_slugs.add(slug)
                if lin.get("legacy_k"):
                    lineage_k_by_slug[slug] = int(lin["legacy_k"])
                story_url = str(lin.get("story") or "").strip()
                if story_url:
                    story_path = _resolve_story_link(story_url, stories_route, web_story_paths)
                    if story_path:
                        linked_story_slugs.add(slug)
                        linked_story_paths.add(story_path)
                    else:
                        findings.append(
                            AuditFinding(
                                "content",
                                "warning",
                                "lineage_story_link_broken",
                                f"Lineage {slug} links story {story_url}, which matches no story file",
                                [slug],
                            )
                        )
            if name:
                nf = fold_ascii(name).lower()
                if nf in seen_names:
                    findings.append(
                        AuditFinding("content", "error", "duplicate_lineage_name", f"Duplicate lineage name: {name}", [slug or name])
                    )
                seen_names.add(nf)

        # Stories a branch links in extra.stories.
        if _table_exists(con, "branches"):
            for (extra_json,) in con.execute("SELECT extra_json FROM branches"):
                try:
                    extra = json.loads(extra_json or "{}")
                except ValueError:
                    extra = {}
                linked = extra.get("stories") if isinstance(extra, dict) else None
                for url in linked if isinstance(linked, list) else []:
                    story_path = _resolve_story_link(url, stories_route, web_story_paths)
                    if story_path:
                        linked_story_paths.add(story_path)

        story_slugs: Set[str] = set()
        main_paths = {p for p in story_paths if p in _MAIN_STORY_PATHS}
        if len(main_paths) == 2:
            findings.append(
                AuditFinding(
                    "content",
                    "warning",
                    "duplicate_main_story",
                    "Both data/story.md and data/pribeh.md exist: the web shows data/story.md as the main story "
                    "and ignores data/pribeh.md. Merge them into data/story.md and delete data/pribeh.md.",
                    ["data/story.md", "data/pribeh.md"],
                )
            )
        for rel, title, body in story_rows:
            if not (title or "").strip() or not (body or "").strip():
                findings.append(
                    AuditFinding("content", "warning", "story_empty", f"Story missing title or body: {rel}", [rel])
                )
            # Only data/pribehy/ and data/stories/ hold lineage and branch stories; top-level
            # data/*.md files (pribeh.md, novinky.md, STAV.md, ...) are pages and workspace notes.
            m = _STORY_FILE_RE.match(rel)
            if not m:
                continue
            stem = m.group(1)
            if "/" not in stem:
                story_slugs.add(stem)
            if rel in linked_story_paths or not lineage_slugs:
                continue
            if "/" in stem:
                # data/pribehy/<lineage>/<name>.md: a branch story, a story a branch lists in
                # extra.stories, or a thematic story of the lineage (views.ts getLineageStoryGroups).
                rod_slug = stem.split("/", 1)[0]
                if rod_slug not in lineage_slugs:
                    findings.append(
                        AuditFinding(
                            "content",
                            "warning",
                            "story_unknown_lineage",
                            f"Story folder is not a lineage: {rel}",
                            [rel],
                        )
                    )
            elif stem != "pribeh" and stem not in lineage_slugs:
                findings.append(
                    AuditFinding(
                        "content",
                        "warning",
                        "story_unknown_lineage",
                        f"Lineage story references unknown lineage: {rel}",
                        [rel],
                    )
                )

        # A lineage with 5+ documented generations is ready for its story (rodokmen-skill's kontrola.py rule)
        if lineage_k_by_slug:
            max_gen_by_k: Dict[int, int] = defaultdict(int)
            for (k_val,) in con.execute(
                "SELECT primary_kekule FROM person_computed "
                "WHERE is_direct_ancestor=1 AND derived_status='doc' AND primary_kekule IS NOT NULL"
            ):
                k = int(k_val)
                for lk in set(lineage_k_by_slug.values()):
                    if in_lineage(k, lk):
                        max_gen_by_k[lk] = max(max_gen_by_k[lk], k.bit_length() - 1)
            for slug, lk in sorted(lineage_k_by_slug.items()):
                if max_gen_by_k.get(lk, 0) >= 5 and slug not in story_slugs and slug not in linked_story_slugs:
                    findings.append(
                        AuditFinding(
                            "content",
                            "warning",
                            "deep_lineage_without_story",
                            f"Lineage {slug} reaches generation {max_gen_by_k[lk]} without a story: write it "
                            "(genealogy-web skill, Lineage stories)",
                            [slug],
                        )
                    )

        # Historical events (data/udalosti.json if present)
        events_path = root_path / "data" / "udalosti.json"
        if events_path.is_file():
            try:
                events_data = json.loads(events_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                events_data = []
                findings.append(
                    AuditFinding("content", "error", "udalosti_invalid_json", "Invalid JSON in data/udalosti.json", [])
                )
            if isinstance(events_data, list):
                for idx, ev in enumerate(events_data):
                    title = read_field(ev, "title", "nazev")
                    label = str(title or f"#{idx}")
                    if not title:
                        findings.append(
                            AuditFinding("content", "error", "udalost_missing_name", f"Historical event missing nazev ({label})", [label])
                        )
                    od, do = read_field(ev, "from", "od"), read_field(ev, "to", "do")
                    if not (isinstance(od, int) and isinstance(do, int) and od <= do):
                        findings.append(
                            AuditFinding("content", "error", "udalost_invalid_range", f"Historical event needs od <= do ({label})", [label])
                        )
                    raw_kind = read_field(ev, "kind", "druh")
                    if canonical_historical_event_kind(raw_kind) not in EVENT_KINDS:
                        findings.append(
                            AuditFinding("content", "error", "udalost_invalid_kind", f"Unknown historical event kind: {raw_kind} ({label})", [label])
                        )
                    if "sentence" in ev or "veta" in ev:
                        sentence = ev["sentence"] if "sentence" in ev else ev["veta"]
                        if not (isinstance(sentence, str) and sentence.strip()):
                            findings.append(
                                AuditFinding("content", "error", "udalost_empty_veta", f"Historical event has empty veta ({label})", [label])
                            )
                    if ("families" in ev or "rody" in ev) and lineage_slugs:
                        families = ev["families"] if "families" in ev else ev["rody"]
                        if not (isinstance(families, list) and families and all(isinstance(s, str) for s in families)):
                            findings.append(
                                AuditFinding("content", "error", "udalost_invalid_rody", f"Historical event has invalid rody ({label})", [label])
                            )
                        else:
                            for rslug in families:
                                if rslug not in lineage_slugs:
                                    findings.append(
                                        AuditFinding("content", "error", "udalost_unknown_rod", f"Historical event references unknown lineage '{rslug}' ({label})", [label, rslug])
                                    )

        # Sensitive text scan on recent persons' notes & public stories
        approved: List[str] = []
        raw_appr = proj.get("citlive_schvaleno")
        if isinstance(raw_appr, list):
            approved.extend(s for s in raw_appr if isinstance(s, str) and len(s.strip()) >= 3)
        for cfg_name in ("data/web.json", "data/citlive_vyjimky.json"):
            p_cfg = root_path / cfg_name
            if p_cfg.is_file():
                try:
                    loaded = json.loads(p_cfg.read_text(encoding="utf-8"))
                    items = loaded.get("citlive_schvaleno", []) if isinstance(loaded, dict) else loaded
                    if isinstance(items, list):
                        approved.extend(s for s in items if isinstance(s, str) and len(s.strip()) >= 3)
                except (OSError, ValueError):
                    pass

        cutoff_year = datetime.date.today().year - 100
        for pid, full_name, notes, byear, dyear, is_living in con.execute(
            "SELECT p.id, p.full_name, p.notes, c.birth_year, c.death_year, c.is_living "
            "FROM persons p LEFT JOIN person_computed c ON c.person_id=p.id "
            "WHERE p.notes IS NOT NULL AND p.notes <> '' ORDER BY p.id"
        ):
            recent = bool(is_living) or (byear is not None and int(byear) >= cutoff_year - 30) or (dyear is not None and int(dyear) >= cutoff_year)
            if not recent:
                continue
            text = str(notes)
            match = next(
                (m for m in _SENSITIVE_RE.finditer(text) if not _is_approved(text, m, approved) and not _is_negated(text, m)),
                None,
            )
            if match:
                findings.append(
                    AuditFinding(
                        "content",
                        "warning",
                        "sensitive_text",
                        f"Sensitive term '{match.group(0)}' in notes of {full_name or pid}",
                        [str(pid)],
                    )
                )

        if _table_exists(con, "stories"):
            for spath, title, body in con.execute("SELECT path, title, body FROM stories ORDER BY path"):
                text = f"{title or ''}\n{body or ''}"
                match = next(
                    (m for m in _SENSITIVE_RE.finditer(text) if not _is_approved(text, m, approved) and not _is_negated(text, m)),
                    None,
                )
                if match:
                    findings.append(
                        AuditFinding(
                            "content",
                            "warning",
                            "sensitive_text",
                            f"Sensitive term '{match.group(0)}' in story {spath}",
                            [str(spath)],
                        )
                    )
                if spath in ("data/news.md", "data/novinky.md"):
                    visible = re.sub(r"<!--.*?-->", " ", body or "", flags=re.S)
                    jargon = _NEWS_JARGON_RE.search(visible)
                    if jargon:
                        findings.append(
                            AuditFinding(
                                "content",
                                "warning",
                                "news_technical_jargon",
                                f"Internal/technical reference '{jargon.group(0).strip()}' in public family news {spath}",
                                [str(spath)],
                            )
                        )

    return findings


def _normalize_internal_path(raw: str) -> str:
    path = raw.split("#", 1)[0].split("?", 1)[0].strip()
    if not path.startswith("/"):
        return ""
    if path != "/" and not re.search(r"\.[a-z0-9]{2,5}$", path, re.I) and not path.endswith("/"):
        path += "/"
    return path


def _extract_internal_links(text: str) -> List[str]:
    if not text or "/" not in text:
        return []
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    found: List[str] = []
    for rx in (_MD_LINK_RE, _HTML_ATTR_RE):
        for m in rx.finditer(text):
            raw = m.group(1)
            if raw.startswith("//"):
                continue
            norm = _normalize_internal_path(raw)
            if norm:
                found.append(norm)
    return found


def check_extraction(con) -> List[AuditFinding]:
    """Records marked complete whose text names a participant role or an address that no event of theirs has."""
    from .extraction import ACT_KINDS, address_mention, mask_ancestor_sequence, named_addresses, place_name_patterns, unextracted_roles
    from .extraction_coverage import COVERAGE_RULES, coverage_findings, participants_from_db
    from .ontology import load_ontology

    ont = load_ontology(_project_json(con).get("adapters") or ("cz", "fr"))
    roles_by_record: Dict[str, Set[str]] = defaultdict(set)
    for rid, role in con.execute(
        "SELECT ee.record_id, ep.role FROM event_evidence ee JOIN event_participants ep ON ep.event_id = ee.event_id"
    ):
        roles_by_record[str(rid)].add(str(role))
    events_by_record: Dict[str, List[Tuple[Any, Any, Any]]] = defaultdict(list)
    for rid, place, addr, why in con.execute(
        "SELECT ee.record_id, e.place_id, e.address_id, e.address_unresolved FROM event_evidence ee "
        "JOIN events e ON e.id = ee.event_id"
    ):
        events_by_record[str(rid)].append((place, addr, why))
    all_addresses: List[Tuple[str, str, List[str], str]] = []
    if _table_exists(con, "addresses"):
        for aid, place, label, ex_json in con.execute("SELECT id, place_id, label, extra_json FROM addresses"):
            aliases = (json.loads(ex_json or "{}") or {}).get("aliases") or []
            all_addresses.append((str(aid), label or "", aliases, str(place)))
    place_patterns = place_name_patterns({
        pid: {"name": name, "aliases": json.loads(al or "[]"), "historical_names": json.loads(hist or "[]"),
              "declension_re": (json.loads(ex or "{}") or {}).get("declension_re")}
        for pid, name, al, hist, ex in con.execute(
            "SELECT id, name, aliases_json, historical_names_json, extra_json FROM places")
    }) if _table_exists(con, "places") else []
    dismissed: Set[Tuple[str, ...]] = set()
    dismissed_rules: Set[Tuple[str, Tuple[str, ...]]] = set()
    if _table_exists(con, "exceptions"):
        for (eids,) in con.execute("SELECT entity_ids_json FROM exceptions WHERE rule_id = 'address_not_linked'"):
            dismissed.add(tuple(sorted(json.loads(eids or "[]"))))
        for rule, eids in con.execute("SELECT rule_id, entity_ids_json FROM exceptions WHERE rule_id IN (?, ?, ?)",
                                      ("extraction_incomplete", *COVERAGE_RULES.values())):
            dismissed_rules.add((rule, tuple(sorted(json.loads(eids or "[]")))))
    act_records = {str(rid) for (rid,) in con.execute(
        f"SELECT DISTINCT ee.record_id FROM event_evidence ee JOIN events e ON e.id = ee.event_id "
        f"WHERE e.kind IN ({','.join('?' * len(ACT_KINDS))})", ACT_KINDS)}
    findings: List[AuditFinding] = []
    for rid, orig, translation, summary in con.execute(
        "SELECT r.id, r.orig_text, r.translation_text, r.summary FROM records r "
        "LEFT JOIN volumes v ON v.id = r.volume_id "
        "WHERE COALESCE(NULLIF(r.extraction_state, ''), 'complete') = 'complete' AND r.kind NOT IN ('index', 'page_text') "
        "AND COALESCE(v.portal, '') <> 'family' ORDER BY r.id"
    ):
        text = f"{orig or ''}\n{translation or ''}"
        for role, word in unextracted_roles(text, roles_by_record.get(str(rid), ()), ont):
            if ("extraction_incomplete", tuple(sorted((str(rid), role)))) in dismissed_rules:
                continue
            findings.append(
                AuditFinding(
                    "extraction",
                    "warning",
                    "extraction_incomplete",
                    f"Record {rid} is marked complete, but its text names a {role} ('{word}') and none of its "
                    f"events has a {role} participant. Add them with `person add-participant`, set "
                    "extraction_state to partial, or add an `extraction_incomplete` exception naming the record "
                    "and the role if the text gives nobody to name.",
                    [str(rid), role],
                )
            )
        if str(rid) in act_records:
            participants, details = participants_from_db(con, str(rid))
            for f in coverage_findings(orig or "", translation or "", participants, ont, checks=("age", "occupation"),
                                       occupation_details=details):
                rule = COVERAGE_RULES[f.check]
                if (rule, tuple(sorted((str(rid), f.value)))) in dismissed_rules:
                    continue
                what, field = ("an age", "age_text") if f.check == "age" else ("an occupation", "occupation")
                findings.append(AuditFinding(
                    "extraction", "warning", rule,
                    f"Record {rid} is marked complete, but its text gives {what} ('{f.text}', {f.value}) that no "
                    f"participant's {field} holds. Add it to the participant, or add a `{rule}` exception.",
                    [str(rid), f.value],
                ))
        evs = events_by_record.get(str(rid), [])
        if not evs:
            continue
        linked = {addr for _, addr, _ in evs if addr}
        address_summary = mask_ancestor_sequence(summary or "")
        if not linked and not any(why for _, _, why in evs):
            mention = address_mention(f"{address_summary}\n{translation or ''}", ont, orig or "")
            if mention:
                findings.append(AuditFinding(
                    "extraction", "warning", "address_not_recorded",
                    f"Record {rid} is marked complete, but its text names an address ('{mention}') and none of its "
                    "events has an address_id or an address_unresolved reason. Register it with `registry upsert "
                    "addresses` and set address_id on the event.",
                    [str(rid)],
                ))
        home = {str(p) for p, _, _ in evs if p}
        for aid, name in named_addresses(f"{address_summary}\n{text}", all_addresses, linked, ont, place_patterns, home):
            if tuple(sorted((str(rid), aid))) in dismissed:
                continue
            findings.append(AuditFinding(
                "extraction", "warning", "address_not_linked",
                f"Record {rid} names the registered address {aid} ('{name}'), but none of its events links it. "
                "Set address_id on the event that took place there.",
                [str(rid), aid],
            ))
    return findings


def check_links(con, root: Any) -> List[AuditFinding]:
    """Validate every internal URL in stories (including novinky), notes, and research items against canonical routes."""
    findings: List[AuditFinding] = []
    root_path = Path(root)
    proj = _project_json(con)

    valid_person_tokens: Set[str] = set()
    slug_by_pid: Dict[str, str] = {}
    person_slug_base: Dict[str, List[str]] = defaultdict(list)

    for pid, slug in con.execute("SELECT id, slug FROM persons"):
        pid_s = str(pid)
        valid_person_tokens.add(pid_s)
        if slug:
            sl = str(slug)
            valid_person_tokens.add(sl)
            slug_by_pid[pid_s] = sl
            base = re.sub(r"-\d{4}(?:-\d+)?$", "", sl)
            person_slug_base[base].append(sl)

    if _table_exists(con, "person_legacy_ids"):
        for (leg,) in con.execute("SELECT legacy_id FROM person_legacy_ids"):
            if leg:
                valid_person_tokens.add(str(leg))

    valid_family_tokens: Set[str] = set()
    for rel_id, p1, p2 in con.execute(
        "SELECT id, from_person_id, to_person_id FROM relationships WHERE kind='couple' AND status='accepted'"
    ):
        valid_family_tokens.add(str(rel_id))
        s1, s2 = slug_by_pid.get(str(p1)), slug_by_pid.get(str(p2))
        if s1 and s2:
            valid_family_tokens.add(f"{s1}-a-{s2}")
            valid_family_tokens.add(f"{s2}-a-{s1}")

    valid_lineages: Set[str] = {str(l.get("slug")) for l in (proj.get("lineages") or []) if l.get("slug")}
    branch_redirects = proj.get("branch_redirects") or {}
    redirected_branches: Set[str] = set((branch_redirects.get("branches") or {}).keys())
    redirected_branch_persons: Set[str] = set((branch_redirects.get("persons") or {}).keys())
    valid_branches: Set[Tuple[str, str]] = set()
    valid_branch_persons: Set[Tuple[str, str, str]] = set()
    if _table_exists(con, "branches"):
        for line_slug, bslug, extra_json in con.execute("SELECT line_slug, slug, extra_json FROM branches"):
            ls, bs = str(line_slug), str(bslug)
            valid_branches.add((ls, bs))
            try:
                ex = json.loads(extra_json or "{}")
            except ValueError:
                ex = {}
            for ms in ex.get("member_slugs") or []:
                valid_branch_persons.add((ls, bs, str(ms)))
            for ps in (ex.get("persons") or {}).keys():
                valid_branch_persons.add((ls, bs, str(ps)))
    if _table_exists(con, "derived_branches"):
        for line_slug, bslug, auto in con.execute("SELECT line_slug, slug, auto_slug FROM derived_branches"):
            valid_branches.update({(str(line_slug), str(bslug)), (str(line_slug), str(auto))})

    valid_places: Set[str] = set()
    for pl_id, ex_json in con.execute("SELECT id, extra_json FROM places"):
        pid_s = str(pl_id)
        valid_places.add(pid_s)
        if pid_s.startswith("pl_"):
            valid_places.add(pid_s[3:])
        try:
            ex = json.loads(ex_json or "{}")
            if ex.get("slug"):
                valid_places.add(str(ex["slug"]))
        except ValueError:
            pass

    valid_orgs: Set[str] = set()
    if _table_exists(con, "organizations"):
        for oid, oslug in con.execute("SELECT id, slug FROM organizations"):
            oid_s = str(oid)
            valid_orgs.add(oid_s)
            if oid_s.startswith("org_"):
                valid_orgs.add(oid_s[4:])
            if oslug:
                valid_orgs.add(str(oslug))

    # Resolve house URLs the way the web does (db.ts getAddressPage): an id or a stored slug first,
    # then the slug derived from the id.
    addr_rows: List[Tuple[str, Dict[str, Any]]] = []
    if _table_exists(con, "addresses"):
        for aid, ex_json in con.execute("SELECT id, extra_json FROM addresses ORDER BY rowid"):
            try:
                ex = json.loads(ex_json or "{}")
            except ValueError:
                ex = {}
            addr_rows.append((str(aid), ex if isinstance(ex, dict) else {}))
    addr_by_key: Dict[str, str] = {}
    for aid, ex in addr_rows:
        addr_by_key.setdefault(aid, aid)
        if ex.get("slug"):
            addr_by_key.setdefault(str(ex["slug"]), aid)
    addr_by_derived: Dict[str, str] = {}
    for aid, ex in addr_rows:
        addr_by_derived.setdefault(address_slug(aid, ex), aid)

    def _resolve_address(token: str) -> Optional[str]:
        return addr_by_key.get(token) or addr_by_derived.get(token)

    valid_addresses: Set[str] = set(addr_by_key) | set(addr_by_derived)
    house_prefix = "/" + (str((proj.get("url_policy") or {}).get("house_prefix") or "/dum/").strip("/")) + "/"
    for aid, ex in addr_rows:
        token = address_slug(aid, ex)
        shown = _resolve_address(token)
        if shown != aid:
            url = f"{house_prefix}{token}/"
            findings.append(
                AuditFinding(
                    "links",
                    "error",
                    "address_page_unreachable",
                    f"Address {aid} links to {url}, but that URL opens address {shown}. "
                    "Give one of them a distinct `slug` with `registry upsert addresses`.",
                    [aid, url],
                )
            )

    valid_records: Set[str] = {str(r[0]) for r in con.execute("SELECT id FROM records")}
    valid_stories: Set[str] = set()
    if _table_exists(con, "stories"):
        for (spath,) in con.execute("SELECT path FROM stories"):
            rel = str(spath).replace("\\", "/")
            # Same slugs as the web (views.ts listStories/getStoryBySlug).
            for pref in ("data/stories/", "data/pribehy/", "pribehy/", "data/"):
                if rel.startswith(pref):
                    rel = rel[len(pref) :]
                    break
            if rel.endswith(".md"):
                rel = rel[:-3]
            if rel:
                valid_stories.add(rel)
        # The web ignores data/pribeh.md when data/story.md exists (duplicate_main_story).
        if "story" in valid_stories:
            valid_stories.discard("pribeh")

    def _suggest_person(token: str, prefix: str) -> str:
        base = re.sub(r"-\d{4}(?:-\d+)?$", "", token)
        cands = sorted(set(person_slug_base.get(base, [])))
        if cands:
            return f" (closest: {', '.join(prefix + c + '/' for c in cands[:3])})"
        return ""

    url_pol = proj.get("url_policy") or {}
    def _pref_token(key: str, defaults: Tuple[str, ...]) -> Set[str]:
        toks = set(defaults)
        val = str(url_pol.get(key) or "").strip("/")
        if val:
            toks.add(val)
        return toks

    person_heads = _pref_token("ancestor_prefix", ("osoba", "person", "personne")) | _pref_token("relative_prefix", ("pribuzny", "relative", "parent"))
    family_heads = {"rodina", "family", "famille"}
    line_heads = _pref_token("line_prefix", ("rod", "lineage", "lignee"))
    house_heads = _pref_token("house_prefix", ("dum", "house", "maison"))
    place_heads = _pref_token("place_prefix", ("obec", "place", "commune"))
    record_heads = _pref_token("record_prefix", ("zdroj", "zapis", "record", "acte"))
    org_heads = _pref_token("organization_prefix", ("organizace", "organization", "organisation"))
    story_heads = {"pribehy", "stories", "recits", "histoires"}
    source_heads = set(media_heads("sources"))

    def _check_path(path: str) -> Optional[str]:
        if path in _STATIC_WEB_ROUTES:
            return None
        parts = [p for p in path.strip("/").split("/") if p]
        if not parts:
            return None
        head = parts[0]
        if head in person_heads and len(parts) == 2:
            if parts[1] in valid_person_tokens:
                return None
            return f"unknown person slug '{parts[1]}'" + _suggest_person(parts[1], f"/{head}/")
        if head in family_heads and len(parts) == 2:
            return None if parts[1] in valid_family_tokens else f"unknown couple/family '{parts[1]}'"
        if head in line_heads:
            if len(parts) == 2:
                return None if parts[1] in valid_lineages else f"unknown lineage '{parts[1]}'"
            if len(parts) == 3:
                bkey = f"{parts[1]}/{parts[2]}"
                return None if ((parts[1], parts[2]) in valid_branches or bkey in redirected_branches) else f"unknown branch '{bkey}'"
            if len(parts) == 4:
                if (
                    (parts[1], parts[2], parts[3]) in valid_branch_persons
                    or parts[3] in valid_person_tokens
                    or path in redirected_branch_persons
                ):
                    return None
                return f"unknown branch person '{parts[1]}/{parts[2]}/{parts[3]}'"
        if head in house_heads and len(parts) == 2:
            return None if parts[1] in valid_addresses else f"unknown house '{parts[1]}'"
        if head in place_heads and len(parts) == 2:
            return None if parts[1] in valid_places else f"unknown place '{parts[1]}'"
        if head in record_heads and len(parts) == 2:
            return None if parts[1] in valid_records else f"unknown record '{parts[1]}'"
        if head in org_heads and len(parts) == 2:
            return None if parts[1] in valid_orgs else f"unknown organization '{parts[1]}'"
        if head in story_heads and len(parts) >= 2:
            stem = "/".join(parts[1:])
            return None if stem in valid_stories else f"unknown story '{stem}'"
        if head == "img" and len(parts) >= 2:
            rel = "/".join(parts[1:])
            if find_media(root_path, "crops", rel) or find_media(root_path, "sources", rel):
                return None
            return f"missing image file '{rel}'"
        if head in source_heads and len(parts) >= 2:
            rel = "/".join(parts[1:])
            return None if find_media(root_path, "sources", rel) else f"missing full scan '{rel}'"
        return f"unknown route '{path}'"

    sources_to_scan: List[Tuple[str, str]] = []
    if _table_exists(con, "stories"):
        for spath, body in con.execute("SELECT path, body FROM stories ORDER BY path"):
            sources_to_scan.append((f"story:{spath}", str(body or "")))
    for pid, notes in con.execute("SELECT id, notes FROM persons WHERE notes LIKE '%/%' ORDER BY id"):
        sources_to_scan.append((f"person:{pid}", str(notes or "")))
    if _table_exists(con, "research_items"):
        for rid, title, reason, nxt in con.execute("SELECT id, title, reason, next_step FROM research_items ORDER BY id"):
            blob = "\n".join(str(x or "") for x in (title, reason, nxt))
            if "/" in blob:
                sources_to_scan.append((f"research:{rid}", blob))

    seen_broken: Set[Tuple[str, str]] = set()
    for src_id, text in sources_to_scan:
        for path in _extract_internal_links(text):
            err = _check_path(path)
            if err and (src_id, path) not in seen_broken:
                seen_broken.add((src_id, path))
                findings.append(
                    AuditFinding(
                        "links",
                        "error",
                        "broken_internal_link",
                        f"{src_id} links to broken URL {path}: {err}",
                        [src_id, path],
                    )
                )
    return findings


_NON_SURNAME_TOKENS = frozenset({
    "ml", "st", "jr", "sr", "starsi", "mladsi", "elder", "younger", "aine", "cadet", "jeune",
    "roz", "geb", "nee", "vd", "vdova", "veuve", "witwe",
    "receny", "recena", "zvany", "zvana", "zv", "dit", "dite", "dict", "dictus", "dicta",
    "alias", "vulgo", "vulg", "genannt", "gen", "zw", "recte", "rect", "vel", "seu", "sive",
    "po", "chalupa", "chalupy",
    "i", "ii", "iii", "iv", "v",
})

_COMMON_COMPOUND_GIVEN_NAMES = frozenset({
    "anna", "anne", "maria", "marie", "josef", "joseph", "johann", "jan", "franz", "frantisek",
    "baptiste", "karel", "karl", "anton", "antonin", "elisabeth", "alzbeta", "katharina", "katerina",
    "catherine", "theresia", "terezie", "barbara", "barbora", "magdalena", "madeleine", "rosalia",
    "johanna", "jeanne", "franciska", "frantiska", "francois", "francoise", "louis", "louise",
    "pierre", "jean", "claude", "marguerite", "krtitel", "nepomuk", "evangelista",
})


def _name_tokens(text: str) -> List[str]:
    clean = re.sub(r"\([^)]*\)", " ", text or "")
    return re.findall(r"[a-z]+", fold_ascii(clean).lower())


def _variant_names(raw_json: Any) -> List[str]:
    try:
        items = json.loads(raw_json or "[]")
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    out: List[str] = []
    for item in items:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
        elif isinstance(item, str):
            name = item.strip()
        else:
            continue
        if name:
            out.append(name)
    return out


_DESCRIPTION = re.compile(
    r"(?:anonym(?:us|a|e)|unknown(?: (?:name|person|father|mother))?|name unknown|unnamed(?: child)?|"
    r"(?:stillborn|born dead)(?: (?:child|son|daughter|boy|girl))?|(?:father|mother|child|son|daughter) of .+|"
    r"enfant(?: sans vie| mort nee?)?|mort nee?|fille|fils|(?:prenom|nom) (?:inconnu|non indique)|"
    r"mrtve narozen[aye](?: (?:syn|dcera|dite))?|mrtvorozen[aye]|jmeno neuvedeno|dite|dcera|syn|"
    r"child|daughter|son|father|mother|baby|infans|inconnu|inconnue|neznam[aye]|otec|matka|n n|nn)"
)


def _placeholder(given, surname, full):
    def words(value):
        return " ".join(re.findall(r"\w+", fold_ascii(value or "").lower()))

    full = full or " ".join(filter(None, (given, surname)))
    if not full.strip():
        return "empty name"
    if not any(c.isalnum() for c in full):
        return "punctuation in place of a name"
    if (given and not any(c.isalnum() for c in given)) or re.match(r"^\s*\[?\?+\]?\s+\w", full):
        return "punctuation in place of a given name"
    text = words(full)
    if _DESCRIPTION.fullmatch(words(given)) or _DESCRIPTION.fullmatch(text):
        return "description in a name field"
    # Some imports only supplied a full name. Match a complete description before the surname.
    if not given and text and _DESCRIPTION.fullmatch(text.rpartition(" ")[0]):
        return "description followed by a surname"
    return None


def check_unnamed_people(con, main_only=False):
    """Review candidates without relying on variants or treating a label as evidence."""
    allowed = _main_person_set(con) if main_only else None
    result = []
    for pid, given, surname, full, raw in con.execute(
            "SELECT id,given_name,surname,full_name,extra_json FROM persons ORDER BY id"):
        if allowed is not None and pid not in allowed:
            continue
        extra = json.loads(raw or "{}")
        if "name_status" in extra:
            value = extra["name_status"]
            problem = name_error(dict(given_name=given, surname=surname, full_name=full, name_status=value))
            if problem:
                result.append(AuditFinding("content", "error", "invalid_name_status", f"{pid}: {problem}", [pid]))
            elif value.get("record_id") and not linked_record(con, pid, value["record_id"]):
                result.append(AuditFinding("content", "error", "missing_name_citation",
                                           f"{pid}: name_status lacks a linked record", [pid, value["record_id"]]))
            continue
        reason = _placeholder(given, surname, full)
        if not reason:
            continue
        parts = list(con.execute("SELECT event_id,role FROM event_participants WHERE person_id=?", (pid,)))
        roles = {role for _, role in parts}
        for kind, role, start in con.execute("""SELECT kind,role,from_person_id FROM relationships
                WHERE from_person_id=? OR to_person_id=?""", (pid, pid)):
            roles.add("child" if kind == "parent_child" and start != pid else role)
        refs = {eid for eid, _ in parts}
        refs.update(r[0] for r in con.execute("SELECT record_id FROM person_records WHERE person_id=?", (pid,)))
        context = ", ".join(sorted(roles)) or "no linked role"
        result.append(AuditFinding("content", "warning", "placeholder_name",
                                   f"{pid}: {reason} ({context}). Review the sources before setting name_status.",
                                   [pid, *sorted(refs)]))
    claims, conflicts, problems = birth_claims(con)
    for eid, pids, problem in problems:
        if allowed is None or allowed.intersection(pids):
            result.append(AuditFinding("content", "error", "invalid_birth_outcome", f"{eid}: {problem}", [eid, *pids]))
    for pid in sorted(conflicts):
        if allowed is None or pid in allowed:
            refs = sorted({ref for _, eid, rid in claims[pid] for ref in (eid, rid)})
            result.append(AuditFinding("content", "warning", "birth_outcome_conflict",
                                       f"{pid}: birth outcome contradicts other evidence. Review the events.", [pid, *refs]))
    return result


def check_incomplete_names(con, main_only: bool = False) -> List[AuditFinding]:
    """Flag persons whose primary given_name/surname looks incomplete or split while name_variants holds a fuller name."""
    findings: List[AuditFinding] = []
    allowed = _main_person_set(con) if main_only else None
    rows = list(
        con.execute(
            "SELECT id, given_name, surname, full_name, name_variants_json FROM persons ORDER BY id"
        )
    )
    db_given_tokens: Set[str] = set()
    db_surname_counts: Dict[str, int] = defaultdict(int)
    for _, given, surname, _, _ in rows:
        for tok in _name_tokens(given or ""):
            if tok not in _NAME_PLACEHOLDERS:
                db_given_tokens.add(tok)
        s_toks = _name_tokens(surname or "")
        if len(s_toks) == 1 and s_toks[0] not in _NAME_PLACEHOLDERS:
            db_surname_counts[s_toks[0]] += 1

    for pid, given, surname, full_name, variants_json in rows:
        pid_s = str(pid)
        if allowed is not None and pid_s not in allowed:
            continue
        variants = _variant_names(variants_json)
        if not variants:
            continue

        g = (given or "").strip()
        s = (surname or "").strip()
        g_missing = _is_placeholder_name_part(g)
        s_missing = _is_placeholder_name_part(s)
        duplicated = (not g_missing and not s_missing and fold_ascii(g).lower() == fold_ascii(s).lower())

        fuller: List[str] = []
        reason = ""
        if g_missing or s_missing or duplicated:
            if g_missing and s_missing:
                reason = "missing primary name"
            elif g_missing:
                reason = f"empty/placeholder given_name with surname '{s}'"
            elif s_missing:
                reason = f"empty/placeholder surname with given_name '{g}'"
            else:
                reason = f"repeated given_name/surname '{g} {s}'"
            existing_part = "" if (g_missing and s_missing) else (s if g_missing else g if s_missing else "")
            min_tokens = max(
                2,
                len([t for t in _name_tokens(existing_part) if t not in _NAME_PLACEHOLDERS and t not in _NON_SURNAME_TOKENS]) + 1,
            )
            for v in variants:
                toks = [t for t in _name_tokens(v) if t not in _NAME_PLACEHOLDERS and t not in _NON_SURNAME_TOKENS]
                if len(toks) >= min_tokens and len(set(toks)) >= 2:
                    fuller.append(v)
        else:
            g_toks = _name_tokens(g)
            s_toks = _name_tokens(s)
            if len(g_toks) == 1 and len(s_toks) == 1:
                g_tok, s_tok = g_toks[0], s_toks[0]
                pair = {g_tok, s_tok}
                s_is_given = (
                    s_tok in _COMMON_COMPOUND_GIVEN_NAMES
                    or (s_tok in db_given_tokens and db_surname_counts.get(s_tok, 0) <= 1)
                )
                for v in variants:
                    v_toks = _name_tokens(v)
                    if (
                        len(v_toks) >= 3
                        and {v_toks[0], v_toks[1]} == pair
                        and v_toks[2] not in _NON_SURNAME_TOKENS
                        and v_toks[2] not in _NAME_PLACEHOLDERS
                        and v_toks[2] not in pair
                        and (s_is_given or (v_toks[0] == s_tok and v_toks[1] == g_tok))
                    ):
                        fuller.append(v)
                if fuller:
                    reason = f"compound given name split as given_name='{g}', surname='{s}'"

        if fuller:
            sample = ", ".join(f"'{v}'" for v in fuller[:3])
            findings.append(
                AuditFinding(
                    "content",
                    "warning",
                    "incomplete_primary_name",
                    f"Person {pid_s} has {reason}, while name_variants has fuller name {sample}. "
                    f"Update with `engine person set-name {pid_s} --given ... --surname ...`.",
                    [pid_s],
                )
            )
    return findings


def check_unlinked_uncertain_readings(con) -> List[AuditFinding]:
    """Events citing no record whose text has "(?)", for a person with a reviewed record of the same year."""
    from .stale_copies import UNCERTAIN_MARK, fix_hint, unlinked_events

    reviewed: Dict[Tuple[str, int], List[str]] = defaultdict(list)
    for pid, rid, year in con.execute(
        "SELECT DISTINCT pr.person_id, r.id, r.year FROM person_records pr JOIN records r ON r.id = pr.record_id "
        "WHERE r.reading_review = 'reviewed' AND r.year IS NOT NULL ORDER BY r.id"
    ):
        reviewed[(str(pid), int(year))].append(str(rid))
    people = sorted({pid for pid, _ in reviewed})
    findings: List[AuditFinding] = []
    for ev in unlinked_events(con, people):
        if UNCERTAIN_MARK not in ev["text"] or ev["year"] is None:
            continue
        records = reviewed.get((ev["person_id"], int(ev["year"])))
        if not records:
            continue
        findings.append(AuditFinding(
            "extraction", "warning", "unlinked_event_uncertain_reading",
            f"Event {ev['event_id']} of {ev['person_id']} cites no record and its text has an uncertain reading "
            f"{UNCERTAIN_MARK}, but the reading of {', '.join(records)} from {ev['year']} has been reviewed. "
            "Check the event against that reading. " + fix_hint(ev["person_id"], ev["event_id"], records[0]),
            [ev["event_id"], ev["person_id"], *records],
        ))
    return findings


def check_consistency(con, main_only: bool = False, accepted: bool = False) -> List[AuditFinding]:
    """Persons whose records read their name, birth year or origin in conflicting ways, family first by Kekulé
    number. With `accepted`, only the conflicts an exception accepts, with its reason."""
    from .consistency import person_conflicts
    from .ontology import load_ontology

    proj_row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    proj = json.loads(proj_row[0]) if proj_row else {}
    ont = load_ontology(proj.get("adapters") or ("cz", "fr"))
    scope = _main_person_set(con) if main_only else None
    exceptions = {(rule, tuple(sorted(json.loads(eids or "[]")))): (exc_id, reason)
                  for exc_id, rule, eids, reason in con.execute(
                      "SELECT id, rule_id, entity_ids_json, reason FROM exceptions WHERE rule_id LIKE 'cross_record_%'")}
    kekule = {pid: k for pid, k in con.execute(
        "SELECT person_id, primary_kekule FROM person_computed WHERE primary_kekule IS NOT NULL")}
    names = {pid: name for pid, name in con.execute("SELECT id, full_name FROM persons")}
    out: List[Tuple[Tuple[int, int, str], AuditFinding]] = []
    for c in person_conflicts(con, ont, scope):
        exc = exceptions.get((c.rule_id, tuple(sorted([c.person_id, "forms:" + c.digest]))))
        if bool(exc) != accepted:
            continue
        message = f"{names.get(c.person_id) or c.person_id} — {c.message}"
        if exc:
            message += f" Accepted ({exc[0]}): {exc[1]}"
        records = sorted({f["record_id"] for f in c.forms if f.get("record_id")})
        k = kekule.get(c.person_id)
        out.append(((0 if k else 1, k or 0, c.person_id),
                    AuditFinding("consistency", "info", c.rule_id, message, [c.person_id, *records])))
    return [f for _, f in sorted(out, key=lambda item: item[0])]


def check_baptism_birth_day(con) -> List[AuditFinding]:
    """Baptism events dated with the birth day of a "born / baptised" pair in their date or record text."""
    from .calendars import baptism_date_from_birth_pair

    private = _table_exists(con, "private_record_texts")
    text_sql = ("COALESCE(NULLIF(r.orig_text, ''), pt.orig_text, '')" if private else "COALESCE(r.orig_text, '')")
    join_private = "LEFT JOIN private_record_texts pt ON pt.record_id = r.id " if private else ""
    texts: Dict[str, List[str]] = defaultdict(list)
    date_texts: Dict[str, List[str]] = defaultdict(list)
    isos: Dict[str, str] = {}
    for eid, iso, orig_date, record_date, text in con.execute(
        f"SELECT e.id, e.date_iso, e.orig_date, r.date_text, {text_sql} FROM events e "
        "LEFT JOIN event_evidence ee ON ee.event_id = e.id LEFT JOIN records r ON r.id = ee.record_id "
        f"{join_private}WHERE e.kind = 'baptism' AND e.status = 'accepted' ORDER BY e.id"
    ):
        isos[str(eid)] = iso or ""
        # The record's own date text can hold the labelled pair when the event's does not.
        for date_text in (orig_date, record_date):
            if date_text and date_text not in date_texts[str(eid)]:
                date_texts[str(eid)].append(date_text)
        if text:
            texts[str(eid)].append(text)
    findings: List[AuditFinding] = []
    for eid, iso in isos.items():
        baptised = baptism_date_from_birth_pair(iso, "; ".join(date_texts[eid]), "\n".join(texts.get(eid, [])))
        if baptised:
            findings.append(AuditFinding(
                "extraction", "warning", "baptism_dated_birth_day",
                f"Baptism event {eid} is dated {iso}, the birth day of a born/baptised pair in its date or "
                f"record text; the baptism was probably {baptised}. Check the record and correct the event date.",
                [eid, baptised],
            ))
    return findings


def check_surnames(con, *, include_content: bool, include_references: bool) -> List[AuditFinding]:
    """Surname entries: each belongs to a lineage, and imported figures were not edited by hand."""
    from .surnames import stats_checksum

    if not _table_exists(con, "surnames"):
        return []
    findings: List[AuditFinding] = []
    slugs = {str(l.get("slug")) for l in (_project_json(con).get("lineages") or []) if l.get("slug")}
    for slug, data_json in con.execute("SELECT line_slug, data_json FROM surnames ORDER BY line_slug"):
        if include_content and slug not in slugs:
            findings.append(AuditFinding(
                "content", "warning", "surname_unknown_lineage",
                f"data/surnames.json has an entry for {slug}, which is not a lineage; "
                f"remove it with `surname remove {slug}`", [slug]))
        stats = (json.loads(data_json or "{}") or {}).get("stats")
        if include_references and isinstance(stats, dict) and stats.get("checksum") != stats_checksum(stats):
            findings.append(AuditFinding(
                "references", "error", "surname_stats_edited",
                f"The figures for {slug} in data/surnames.json no longer match their import; "
                f"run `surname import` again or `surname clear-stats {slug}`", [slug]))
    return findings


def check_branches(con) -> List[AuditFinding]:
    """One warning when hand-written branch entries and the tree disagree; `report branches` has the details."""
    from .branches import derive, load_inputs

    found = {slug: len(tree.problems) for slug, tree in derive(load_inputs(con)).items() if tree.problems}
    if not found:
        return []
    count = sum(found.values())
    return [AuditFinding(
        "content", "warning", "branches_to_review",
        f"{count} thing{'s' if count > 1 else ''} to review in the family branches; run `report branches`",
        sorted(found))]


def run_audit(
    con,
    root: Any,
    sections: Optional[Iterable[str]] = None,
    main_only: bool = False,
    accepted: bool = False,
) -> Dict[str, Any]:
    """Run selected audit sections (default: all) and return structured summary + findings."""
    selected = set(sections or AUDIT_SECTIONS)
    if "all" in selected:
        selected = set(AUDIT_SECTIONS)
    unknown = selected - set(AUDIT_SECTIONS)
    if unknown:
        raise ValueError("Unknown audit section(s): " + ", ".join(sorted(unknown)))

    findings: List[AuditFinding] = []
    if "graph" in selected:
        findings.extend(check_cardinality_and_conflicts(con, main_only=main_only))
    if "extraction" in selected:
        findings.extend(check_extraction(con))
        findings.extend(check_unlinked_uncertain_readings(con))
        findings.extend(check_baptism_birth_day(con))
    if "duplicates" in selected:
        findings.extend(check_duplicates(con, main_only=main_only))
    if "godparents" in selected:
        findings.extend(check_recurring_godparents(con))
    if "references" in selected or "media" in selected:
        findings.extend(
            check_references_and_media(
                con,
                root,
                include_references="references" in selected,
                include_media="media" in selected,
            )
        )
    if "research" in selected or "content" in selected:
        findings.extend(
            check_research_and_content(
                con,
                root,
                include_research="research" in selected,
                include_content="content" in selected,
            )
        )
    if "content" in selected:
        findings.extend(check_incomplete_names(con, main_only=main_only))
        findings.extend(check_unnamed_people(con, main_only=main_only))
        findings.extend(check_branches(con))
    if "content" in selected or "references" in selected:
        findings.extend(check_surnames(con, include_content="content" in selected,
                                       include_references="references" in selected))
    if "links" in selected:
        findings.extend(check_links(con, root))
    if "consistency" in selected:
        findings.extend(check_consistency(con, main_only=main_only, accepted=accepted))

    by_severity = {"error": 0, "warning": 0, "info": 0}
    by_category: Dict[str, int] = defaultdict(int)
    for f in findings:
        if f.severity in by_severity:
            by_severity[f.severity] += 1
        by_category[f.category] += 1

    return {
        "summary": {
            "total": len(findings),
            "error": by_severity["error"],
            "warning": by_severity["warning"],
            "info": by_severity["info"],
            "by_category": dict(sorted(by_category.items())),
        },
        "findings": [f.to_dict() for f in findings],
    }


def format_audit(result: Dict[str, Any]) -> str:
    s = result["summary"]
    lines = [
        f"Audit: {s['total']} findings ({s['error']} errors, {s['warning']} warnings, {s['info']} info)",
    ]
    if s["by_category"]:
        cats = ", ".join(f"{k}={v}" for k, v in s["by_category"].items())
        lines.append(f"By category: {cats}")
    for f in result["findings"]:
        ents = f" [{', '.join(f['entity_ids'])}]" if f.get("entity_ids") else ""
        lines.append(f"  [{f['severity'].upper()}] {f['category']}/{f['code']}: {f['message']}{ents}")
    return "\n".join(lines)
