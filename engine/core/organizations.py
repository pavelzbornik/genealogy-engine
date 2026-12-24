"""Organisations registry CRUD, merge, validation, and privacy guards."""
from __future__ import annotations

import copy
import glob
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .merge import _unique
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes, refresh_reasoner

ORGANIZATION_KINDS = frozenset({
    "company",
    "trade",
    "association",
    "owners_association",
    "cooperative",
    "military_unit",
    "factory",
    "school",
    "guild",
    "parish",
    "municipality",
    "estate",
    "other",
})

MODERN_OFFICIAL_ORG_KINDS = frozenset({
    "company",
    "owners_association",
    "cooperative",
    "trade",
})

FORBIDDEN_ORG_FIELDS = frozenset({
    "political_party",
    "party",
    "party_name",
    "party_affiliation",
    "insolvency",
    "bankruptcy",
    "debt",
    "capital",
    "revenue",
    "turnover",
    "profit",
    "financials",
    "home_address",
    "residential_address",
})

REGISTER_URL_TEMPLATES: Dict[str, str] = {
    "cz_ico": "https://or.justice.cz/ias/ui/rejstrik-$firma?ico={code}",
    "fr_siren": "https://annuaire-entreprises.data.gouv.fr/entreprise/{code}",
}

OFFICIAL_ROLE_RE = re.compile(
    r"\b(?:director|managing\s+director|officer|president|chairman|chairperson|treasurer|trustee|"
    r"partner|founder|candidate|donor|sole\s+trader|trader|"
    r"jednatel\w*|předsed\w*|predsed\w*|místopředsed\w*|mistopredsed\w*|člen\s+představenstva|"
    r"clen\s+predstavenstva|dozorčí\s+rad\w*|dozorci\s+rad\w*|prokurist\w*|statutár\w*|statutar\w*|"
    r"kandidát\w*|kandidat\w*|dárce|darce|živnostník\w*|zivnostnik\w*|osvč|osvc|"
    r"gérant\w*|gerant\w*|président\w*|administrateur\w*|directeur\w*|associé\w*|associe\w*|"
    r"candidat\w*|donateur\w*|entrepreneur\w*)\b",
    re.I,
)

_POLITICAL_PARTY_RE = re.compile(
    r"\b(?:politick[aáeé]\s+(?:stran\w*|hnut\w*)|political\s+part(?:y|ies)|parti\s+politique|"
    r"politische\s+partei)\b",
    re.I,
)
_RELIGION_RE = re.compile(
    r"\b(?:církev\w*|cirkev\w*|farní\s+spolek|farni\s+spolek|nábožen\w*|nabozen\w*|"
    r"řehol\w*|rehol\w*|klášter\w*|klaster\w*|synagog\w*|mešit\w*|mesit\w*|"
    r"église\w*|eglise\w*|culte\w*|congrégation\w*|congregation\w*|diocèse\w*|diocese\w*|"
    r"mosquée\w*|mosquee\w*|church\w*|cathedral\w*|mosque\w*|kirche\w*|pfarrei\w*)\b",
    re.I,
)
_TRADE_UNION_RE = re.compile(
    r"\b(?:odborov\w*|odbory|odborář\w*|odborar\w*|syndicat\w*|gewerkschaft\w*|"
    r"trade\s+union\w*|labou?r\s+union\w*)\b",
    re.I,
)
_HEALTH_RE = re.compile(
    r"\b(?:nemocnic\w*|sanatori\w*|léčebn\w*|lecebn\w*|poliklinik\w*|klinik\w*|psychiatr\w*|"
    r"zdravotn\w*|lékárn\w*|lekarn\w*|hôpital\w*|hopital\w*|clinique\w*|santé|sante|"
    r"mutuelle\w*|hospital\w*|clinic\w*|medical\s+cent(?:er|re)|health\s+cent(?:er|re)|krankenhaus\w*)\b",
    re.I,
)

_ORG_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,120}$")


def organization_slug(org_id: str) -> str:
    """Return URL slug for an organisation id (strips leading `org_`)."""
    s = str(org_id or "").strip()
    return s[4:] if s.startswith("org_") and len(s) > 4 else s


def derive_register_url(identifiers: Optional[Dict[str, Any]]) -> str:
    """Derive official register URL from structured `identifiers` when no explicit URL is set."""
    if not isinstance(identifiers, dict):
        return ""
    for scheme, template in REGISTER_URL_TEMPLATES.items():
        code = identifiers.get(scheme)
        if code is not None and str(code).strip():
            return template.format(code=str(code).strip())
    return ""


def sensitive_organization_category(
    name: str,
    summary: str = "",
    kind: str = "",
) -> Optional[str]:
    """Return sensitive category if organisation reveals political party, religion, trade union, or health."""
    if str(kind or "").lower() == "political_party":
        return "political_party"
    text = f"{name or ''} {summary or ''}".strip()
    if not text:
        return None
    if _POLITICAL_PARTY_RE.search(text):
        return "political_party"
    if _RELIGION_RE.search(text):
        return "religion"
    if _TRADE_UNION_RE.search(text):
        return "trade_union"
    if _HEALTH_RE.search(text):
        return "health"
    return None


def is_modern_official_role(org_kind: str, role: Optional[str] = None) -> bool:
    """Whether the organisation kind or role represents a modern official role subject to >= 18 soft check."""
    if str(org_kind or "").lower() in MODERN_OFFICIAL_ORG_KINDS:
        return True
    if role and OFFICIAL_ROLE_RE.search(str(role)):
        return True
    return False


def _validate_year(val: Any, label: str) -> Optional[int]:
    if val is None:
        return None
    if type(val) is not int or not (1000 <= val <= 2100):
        raise ValueError(f"Invalid {label}: expected integer year 1000..2100")
    return val


def validate_organization_entry(
    org_id: str,
    entry: Dict[str, Any],
    all_orgs: Dict[str, Dict[str, Any]],
    places: Dict[str, Any],
    addresses: Dict[str, Any],
    records: Optional[Dict[str, Any]] = None,
) -> None:
    """Validate one organisation registry entry against schema, uniqueness, and privacy rules."""
    if not isinstance(org_id, str) or not _ORG_ID_RE.fullmatch(org_id):
        raise ValueError(f"Invalid organization ID: {org_id!r}")
    if not isinstance(entry, dict):
        raise ValueError(f"Organization {org_id} must be an object")

    bad_fields = sorted(set(entry.keys()) & FORBIDDEN_ORG_FIELDS)
    if bad_fields:
        raise ValueError(f"Forbidden privacy fields in organization {org_id}: {', '.join(bad_fields)}")

    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Organization {org_id} requires a non-empty name")

    kind = entry.get("kind") or "other"
    if kind == "political_party" or _POLITICAL_PARTY_RE.search(f"{name} {entry.get('summary') or ''}"):
        raise ValueError(f"Political parties are forbidden as organization entries ({org_id})")
    if kind not in ORGANIZATION_KINDS:
        raise ValueError(f"Unknown organization kind '{kind}'. Choose from: {', '.join(sorted(ORGANIZATION_KINDS))}")

    from_y = _validate_year(entry.get("from_year"), f"{org_id}.from_year")
    to_y = _validate_year(entry.get("to_year"), f"{org_id}.to_year")
    if from_y is not None and to_y is not None and to_y < from_y:
        raise ValueError(f"Organization {org_id}: to_year ({to_y}) precedes from_year ({from_y})")

    seat_place = entry.get("seat_place_id")
    if seat_place is not None:
        if not isinstance(seat_place, str) or seat_place not in places:
            raise ValueError(f"Unknown place: {seat_place}")
    seat_addr = entry.get("seat_address_id")
    if seat_addr is not None:
        if not isinstance(seat_addr, str) or seat_addr not in addresses:
            raise ValueError(f"Unknown address: {seat_addr}")
        if seat_place and addresses[seat_addr].get("place_id") != seat_place:
            raise ValueError(f"Address {seat_addr} belongs to {addresses[seat_addr].get('place_id')}, not {seat_place}")

    for str_field in ("url", "summary", "slug"):
        val = entry.get(str_field)
        if val is not None and not isinstance(val, str):
            raise ValueError(f"Organization {org_id}.{str_field} must be a string")

    former = entry.get("former_names")
    if former is not None:
        if not isinstance(former, list):
            raise ValueError(f"Organization {org_id}.former_names must be a list")
        for idx, item in enumerate(former):
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
                raise ValueError(f"Organization {org_id}.former_names[{idx}] requires a non-empty name")
            fy = _validate_year(item.get("from_year"), f"{org_id}.former_names[{idx}].from_year")
            ty = _validate_year(item.get("to_year"), f"{org_id}.former_names[{idx}].to_year")
            if fy is not None and ty is not None and ty < fy:
                raise ValueError(f"Organization {org_id}.former_names[{idx}]: to_year ({ty}) precedes from_year ({fy})")

    identifiers = entry.get("identifiers")
    if identifiers is not None:
        if not isinstance(identifiers, dict):
            raise ValueError(f"Organization {org_id}.identifiers must be an object")
        for scheme, code in identifiers.items():
            if not isinstance(scheme, str) or not scheme.strip():
                raise ValueError(f"Organization {org_id}.identifiers scheme must be non-empty string")
            if not isinstance(code, str) or not code.strip():
                raise ValueError(f"Organization {org_id}.identifiers[{scheme!r}] must be non-empty string")
            norm_code = code.strip()
            for other_id, other in all_orgs.items():
                if other_id == org_id or not isinstance(other, dict):
                    continue
                other_ids = other.get("identifiers") or {}
                if isinstance(other_ids, dict) and str(other_ids.get(scheme) or "").strip() == norm_code:
                    raise ValueError(
                        f"Identifier {scheme}={norm_code} is already used by organization '{other_id}' (duplicate)"
                    )

    sources = entry.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            raise ValueError(f"Organization {org_id}.sources must be a list")
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                if records is not None and src not in records:
                    raise ValueError(f"Unknown record in {org_id}.sources[{idx}]: {src}")
            elif isinstance(src, dict):
                if not isinstance(src.get("title"), str) or not src["title"].strip():
                    raise ValueError(f"Organization {org_id}.sources[{idx}] requires title")
            else:
                raise ValueError(f"Organization {org_id}.sources[{idx}] must be a record ID or object")


def _all_records(store: CanonicalStore) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for path in sorted(glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
        data = read_json(path, {})
        if isinstance(data, dict):
            out.update(data)
    return out


def _event_shards(store: CanonicalStore) -> Dict[str, Dict[str, Any]]:
    shards: Dict[str, Dict[str, Any]] = {}
    for _rel, abs_p, kind in store.iter_canonical_files():
        if kind == "events":
            shards[abs_p] = read_json(abs_p, {})
    return shards


def _with_derived_url(org_id: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(entry)
    out.setdefault("id", org_id)
    out.setdefault("slug", organization_slug(org_id))
    if not out.get("url"):
        derived = derive_register_url(out.get("identifiers"))
        if derived:
            out["url"] = derived
    return out


def list_organizations(
    root: str,
    *,
    kind: Optional[str] = None,
    place_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    store = CanonicalStore(root)
    orgs = read_json(store.organizations_path(), {})
    out: List[Dict[str, Any]] = []
    for oid in sorted(orgs):
        entry = orgs[oid]
        if not isinstance(entry, dict):
            continue
        if kind and entry.get("kind") != kind:
            continue
        if place_id and entry.get("seat_place_id") != place_id:
            continue
        out.append(_with_derived_url(oid, entry))
    return out


def show_organization(root: str, org_id: str) -> Dict[str, Any]:
    store = CanonicalStore(root)
    orgs = read_json(store.organizations_path(), {})
    if org_id not in orgs:
        raise ValueError(f"Unknown organization: {org_id}")
    return _with_derived_url(org_id, orgs[org_id])


def add_organization(
    root: str,
    org_id: str,
    fields: Dict[str, Any],
    *,
    dry_run: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    if not isinstance(fields, dict):
        raise ValueError("Organization fields must be a JSON object")
    store = CanonicalStore(root)
    path = store.organizations_path()
    with workspace_lock(root):
        orgs = read_json(path, {})
        if org_id in orgs:
            raise ValueError(f"Organization already exists: {org_id}")
        entry = copy.deepcopy(fields)
        entry["id"] = org_id
        entry.setdefault("kind", "other")
        if not entry.get("url"):
            derived = derive_register_url(entry.get("identifiers"))
            if derived:
                entry["url"] = derived
        orgs[org_id] = entry
        places = read_json(store.places_path(), {})
        addresses = read_json(store.addresses_path(), {})
        records = _all_records(store)
        validate_organization_entry(org_id, entry, orgs, places, addresses, records)
        check_changes(root, {path: orgs}, db_path=db_path, allow_soft=True)
        result = {"id": org_id, "file": "data/organizations.json", "dry_run": dry_run}
        if dry_run:
            return result
        write_json_atomic(path, orgs)
    from .edits import _sync_result
    return dict(result, **_sync_result(root, db_path))


def edit_organization(
    root: str,
    org_id: str,
    fields: Dict[str, Any],
    *,
    unset: Iterable[str] = (),
    dry_run: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    from .edits import _patch_fields, _sync_result

    if not isinstance(fields, dict):
        raise ValueError("Organization patch must be a JSON object")
    store = CanonicalStore(root)
    path = store.organizations_path()
    with workspace_lock(root):
        orgs = read_json(path, {})
        if org_id not in orgs:
            raise ValueError(f"Unknown organization: {org_id}")
        entry = copy.deepcopy(orgs[org_id])
        changed = _patch_fields(entry, dict(fields, id=org_id))
        for field in unset:
            if field in ("id", "name"):
                raise ValueError(f"Cannot unset {field}")
            if field not in entry:
                raise ValueError(f"Unknown field: {field}")
            del entry[field]
            changed.append(field)
        if not entry.get("url"):
            derived = derive_register_url(entry.get("identifiers"))
            if derived:
                entry["url"] = derived
        orgs[org_id] = entry
        places = read_json(store.places_path(), {})
        addresses = read_json(store.addresses_path(), {})
        records = _all_records(store)
        validate_organization_entry(org_id, entry, orgs, places, addresses, records)
        check_changes(root, {path: orgs}, db_path=db_path, allow_soft=True)
        result = {"id": org_id, "file": "data/organizations.json", "changed": sorted(changed), "dry_run": dry_run}
        if dry_run:
            return result
        write_json_atomic(path, orgs)
    return dict(result, **_sync_result(root, db_path))


def merge_organizations(
    root: str,
    keep_id: str,
    drop_id: str,
    *,
    reason: Optional[str] = None,
    dry_run: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Merge duplicate organisation `drop_id` into `keep_id`, keeping both names and repointing references."""
    from .edits import _sync_result
    from .place_merge import _log

    if keep_id == drop_id:
        raise ValueError("Cannot merge an organization into itself")
    store = CanonicalStore(root)
    org_path = store.organizations_path()
    with workspace_lock(root):
        orgs = read_json(org_path, {})
        if keep_id not in orgs:
            raise ValueError(f"Unknown organization: {keep_id}")
        if drop_id not in orgs:
            raise ValueError(f"Unknown organization: {drop_id}")

        kept = copy.deepcopy(orgs[keep_id])
        dropped = copy.deepcopy(orgs[drop_id])

        # Merge identifiers (reject conflicting code for the same scheme)
        kept_ids = dict(kept.get("identifiers") or {})
        drop_ids = dict(dropped.get("identifiers") or {})
        for scheme, code in drop_ids.items():
            if scheme in kept_ids and str(kept_ids[scheme]).strip() != str(code).strip():
                raise ValueError(
                    f"Conflicting identifier {scheme}: {kept_ids[scheme]!r} vs {code!r}"
                )
            kept_ids[scheme] = code
        if kept_ids:
            kept["identifiers"] = kept_ids

        # Keep BOTH names: preserve dropped name in former_names if distinct
        former = list(kept.get("former_names") or [])
        existing_lower = {str(kept.get("name") or "").strip().lower()} | {
            str(fn.get("name") or "").strip().lower() for fn in former if isinstance(fn, dict)
        }
        drop_name = str(dropped.get("name") or "").strip()
        if drop_name and drop_name.lower() not in existing_lower:
            fn_entry: Dict[str, Any] = {"name": drop_name}
            if dropped.get("from_year") is not None:
                fn_entry["from_year"] = dropped["from_year"]
            if dropped.get("to_year") is not None:
                fn_entry["to_year"] = dropped["to_year"]
            former.append(fn_entry)
            existing_lower.add(drop_name.lower())
        for fn in dropped.get("former_names") or []:
            if isinstance(fn, dict):
                nm = str(fn.get("name") or "").strip()
                if nm and nm.lower() not in existing_lower:
                    former.append(copy.deepcopy(fn))
                    existing_lower.add(nm.lower())
        if former:
            kept["former_names"] = former

        # Combine active years span and inherit missing scalar metadata
        fy_vals = [y for y in (kept.get("from_year"), dropped.get("from_year")) if isinstance(y, int)]
        ty_vals = [y for y in (kept.get("to_year"), dropped.get("to_year")) if isinstance(y, int)]
        if fy_vals:
            kept["from_year"] = min(fy_vals)
        if ty_vals:
            kept["to_year"] = max(ty_vals)
        for field in ("seat_place_id", "seat_address_id", "url", "summary"):
            if not kept.get(field) and dropped.get(field):
                kept[field] = dropped[field]
        if not kept.get("url"):
            derived = derive_register_url(kept.get("identifiers"))
            if derived:
                kept["url"] = derived
        if kept.get("kind") in (None, "", "other") and dropped.get("kind") not in (None, "", "other"):
            kept["kind"] = dropped["kind"]

        # Union sources
        merged_sources = _unique(list(kept.get("sources") or []) + list(dropped.get("sources") or []))
        if merged_sources:
            kept["sources"] = merged_sources

        orgs[keep_id] = kept
        del orgs[drop_id]

        places = read_json(store.places_path(), {})
        addresses = read_json(store.addresses_path(), {})
        records = _all_records(store)
        validate_organization_entry(keep_id, kept, orgs, places, addresses, records)

        # Repoint referencing events
        changes: Dict[str, Any] = {org_path: orgs}
        events_updated: List[str] = []
        for path, shard in _event_shards(store).items():
            shard_changed = False
            for eid, ev in shard.items():
                if isinstance(ev, dict) and ev.get("organization_id") == drop_id:
                    ev["organization_id"] = keep_id
                    events_updated.append(eid)
                    shard_changed = True
            if shard_changed:
                changes[path] = shard

        exc_path = store.exceptions_path()
        if os.path.isfile(exc_path):
            exc_data = read_json(exc_path, [])
            exc_items = list(exc_data.values()) if isinstance(exc_data, dict) else (exc_data if isinstance(exc_data, list) else [])
            exc_changed = False
            for ex in exc_items:
                if isinstance(ex, dict) and isinstance(ex.get("entity_ids"), list) and drop_id in ex["entity_ids"]:
                    ex["entity_ids"] = _unique([keep_id if x == drop_id else x for x in ex["entity_ids"]])
                    exc_changed = True
            if exc_changed:
                changes[exc_path] = exc_data

        check_changes(root, changes, db_path=db_path, allow_soft=True)
        rel_files = sorted(os.path.relpath(p, root).replace("\\", "/") for p in changes)
        plan = {
            "keep_id": keep_id,
            "drop_id": drop_id,
            "events_updated": sorted(events_updated),
            "files": rel_files,
            "merged": _with_derived_url(keep_id, kept),
            "dry_run": dry_run,
        }
        if dry_run:
            return plan
        for path, data in changes.items():
            write_json_atomic(path, data)
        note = f"Merged organization {drop_id} into {keep_id}" + (f": {reason}" if reason else "")
        plan["log_id"] = _log(store, "merge", note)
    return dict(plan, **_sync_result(root, db_path, reasoner=True))


def remove_organization(
    root: str,
    org_id: str,
    *,
    force: bool = False,
    reason: Optional[str] = None,
    dry_run: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Remove an organisation; refuses while referenced unless `force=True` (with `--dry-run` preview)."""
    from .edits import _removal_text, _sync_result
    from .place_merge import _log

    store = CanonicalStore(root)
    org_path = store.organizations_path()
    with workspace_lock(root):
        orgs = read_json(org_path, {})
        if org_id not in orgs:
            raise ValueError(f"Unknown organization: {org_id}")

        referencing_events: List[Tuple[str, str]] = []
        shards = _event_shards(store)
        for path, shard in shards.items():
            for eid, ev in shard.items():
                if isinstance(ev, dict) and ev.get("organization_id") == org_id:
                    referencing_events.append((path, eid))

        if referencing_events and not force:
            ev_ids = sorted(eid for _, eid in referencing_events)
            raise ValueError(
                f"Organization {org_id} is still referenced by {len(ev_ids)} event(s): "
                + ", ".join(ev_ids)
                + ". Pass --force to clear organization_id on those events, or use `organization merge`."
            )

        del orgs[org_id]
        changes: Dict[str, Any] = {org_path: orgs}
        events_cleared: List[str] = []
        if force and referencing_events:
            by_path: Dict[str, List[str]] = {}
            for path, eid in referencing_events:
                by_path.setdefault(path, []).append(eid)
            for path, eids in by_path.items():
                shard = copy.deepcopy(shards[path])
                for eid in eids:
                    shard[eid].pop("organization_id", None)
                    shard[eid].pop("organization_role", None)
                    events_cleared.append(eid)
                changes[path] = shard

        check_changes(root, changes, db_path=db_path, allow_soft=True)
        rel_files = sorted(os.path.relpath(p, root).replace("\\", "/") for p in changes)
        plan = {
            "id": org_id,
            "force": force,
            "events_cleared": sorted(events_cleared),
            "files": rel_files,
            "dry_run": dry_run,
        }
        if dry_run:
            return plan
        for path, data in changes.items():
            write_json_atomic(path, data)
        plan["log_id"] = _log(store, "removal", _removal_text("organization", org_id, reason))
    return dict(plan, **_sync_result(root, db_path, reasoner=True))
