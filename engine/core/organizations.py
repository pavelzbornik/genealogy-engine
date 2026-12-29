"""Organisations registry CRUD, merge, validation, and privacy guards."""
from __future__ import annotations

import copy
import glob
import os
import re
import urllib.parse
from typing import Any, Collection, Dict, Iterable, List, Optional, Tuple

from .merge import _unique
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes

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
    "political_party",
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
    "cz_ico": "https://or.justice.cz/ias/ui/rejstrik-$firma?ico={code}&jenPlatne=VSECHNY",
    "fr_siren": "https://annuaire-entreprises.data.gouv.fr/entreprise/{code}",
}

IDENTIFIER_FORMATS: Dict[str, re.Pattern[str]] = {
    "cz_ico": re.compile(r"^\d{8}$"),
    "cz_party_code": re.compile(r"^\d{1,5}$"),
    "fr_siren": re.compile(r"^\d{9}$"),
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

_NON_OFFICIAL_WORKER_RE = re.compile(
    r"\b(?:apprentice\w*|učeň\w*|ucen\w*|apprenti\w*|worker\w*|dělník\w*|delnik\w*|"
    r"tovaryš\w*|tovarys\w*|journeyman|compagnon\w*|ouvrier\w*|helper|pomocník\w*|pomocnik\w*)\b",
    re.I,
)

_POLITICAL_PARTY_RE = re.compile(
    r"\b(?:politick[aáeé]\s+(?:stran\w*|hnut\w*)|political\s+part(?:y|ies)|parti\s+politique|"
    r"politische\s+partei)\b",
    re.I,
)
_RELIGION_RE = re.compile(
    r"\b(?:církev\w*|cirkev\w*|farní\s+spolek|farni\s+spolek|farn[ií]\s+[uú][rř]ad\w*|farnost\w*|"
    r"nábožen\w*|nabozen\w*|řehol\w*|rehol\w*|klášter\w*|klaster\w*|synagog\w*|mešit\w*|mesit\w*|"
    r"église\w*|eglise\w*|paroiss\w*|culte\w*|congrégation\w*|congregation\w*|diocèse\w*|diocese\w*|"
    r"mosquée\w*|mosquee\w*|parish\w*|church\w*|cathedral\w*|mosque\w*|kirche\w*|pfarrei\w*)\b",
    re.I,
)
_TRADE_UNION_RE = re.compile(
    r"\b(?:odborov\w*|odbory|odborář\w*|odborar\w*|syndicat\w*|gewerkschaft\w*|"
    r"trade\s+union\w*|labou?r\s+union\w*)\b",
    re.I,
)
_HEALTH_RE = re.compile(
    r"\b(?:nemocnic\w*|sanatori\w*|léčebn\w*|lecebn\w*|poliklinik\w*|klinik\w*|psychiatr\w*|"
    r"psychosoci\w*|pacient\w*|syndrom\w*|hormon\w*|genetick\w*|onemocn\w*|postižen\w*|postizen\w*|"
    r"invalid[ůuí]\w*|invalidn[ií]\w*|"
    r"zdravotn\w*|lékárn\w*|lekarn\w*|hôpital\w*|hopital\w*|clinique\w*|santé|sante|"
    r"mutuelle\w*|hospital\w*|clinic\w*|medical\s+cent(?:er|re)|health\s+cent(?:er|re)|krankenhaus\w*)\b",
    re.I,
)

SENSITIVE_ORG_CATEGORIES = ("health", "religion", "union", "party")
_SENSITIVE_CATEGORY_ALIASES = {
    "health": "health",
    "religion": "religion",
    "union": "union",
    "trade_union": "union",
    "party": "party",
    "political_party": "party",
}


def normalize_sensitive_category(cat: Optional[str]) -> str:
    """Map raw sensitive category strings to canonical setting keys ('health'|'religion'|'union'|'party') or ''."""
    if not isinstance(cat, str):
        return ""
    return _SENSITIVE_CATEGORY_ALIASES.get(cat.strip().lower(), "")


def sensitive_organization_policy(living_policy: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Resolve `living_policy.sensitive_organizations` with fail-closed 'hide' default for every category."""
    raw = living_policy.get("sensitive_organizations") if isinstance(living_policy, dict) else None
    raw_map = raw if isinstance(raw, dict) else {}
    out: Dict[str, str] = {}
    for cat in SENSITIVE_ORG_CATEGORIES:
        val = raw_map.get(cat)
        if val is None and cat == "union":
            val = raw_map.get("trade_union")
        elif val is None and cat == "party":
            val = raw_map.get("political_party")
        out[cat] = "show" if isinstance(val, str) and val.strip().lower() == "show" else "hide"
    return out


def is_sensitive_category_hidden_for_living(
    cat: Optional[str],
    living_policy: Optional[Dict[str, Any]],
) -> bool:
    """Return True when `cat` is a sensitive category configured to 'hide' for living people."""
    norm = normalize_sensitive_category(cat)
    if not norm:
        return False
    return sensitive_organization_policy(living_policy).get(norm, "hide") != "show"

_ORG_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,120}$")
_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,120}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


def organization_slug(org_id: str) -> str:
    """Return URL slug for an organisation id (strips leading `org_`)."""
    s = str(org_id or "").strip()
    return s[4:] if s.startswith("org_") and len(s) > 4 else s


def derive_register_url(identifiers: Optional[Dict[str, Any]], kind: str = "") -> str:
    """Derive official register URL from structured `identifiers` when no explicit URL is set."""
    if not isinstance(identifiers, dict):
        return ""
    k = str(kind or "").strip().lower()
    for scheme, template in REGISTER_URL_TEMPLATES.items():
        if scheme == "cz_ico" and k == "political_party":
            # Czech political parties are not listed in the commercial register (or.justice.cz).
            continue
        code = identifiers.get(scheme)
        if isinstance(code, str) and code.strip():
            encoded = urllib.parse.quote(code.strip(), safe="")
            return template.format(code=encoded)
    return ""


def _validate_http_url(val: Any, label: str) -> None:
    if not isinstance(val, str):
        raise ValueError(f"{label} must be a string")
    if not val:
        return
    if any(ch.isspace() for ch in val) or _CONTROL_CHAR_RE.search(val):
        raise ValueError(f"{label} must not contain whitespace or control characters")
    parsed = urllib.parse.urlsplit(val)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{label} must be an http:// or https:// URL with a host")


def _extract_former_name_texts(former_names: Any) -> List[str]:
    if not isinstance(former_names, (list, tuple)):
        return []
    out: List[str] = []
    for item in former_names:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            out.append(item["name"].strip())
        elif isinstance(item, str) and item.strip():
            out.append(item.strip())
    return out


def sensitive_organization_category(
    name: str,
    summary: str = "",
    kind: str = "",
    former_names: Any = (),
) -> Optional[str]:
    """Return sensitive category if organisation reveals political party, religion, trade union, or health."""
    k = str(kind or "").lower()
    if k == "political_party":
        return "political_party"
    parts = [str(name or ""), str(summary or ""), str(kind or ""), *_extract_former_name_texts(former_names)]
    text = " ".join(p for p in parts if p).strip()
    if text and _POLITICAL_PARTY_RE.search(text):
        return "political_party"
    if k == "parish":
        return "religion"
    if not text:
        return None
    if _RELIGION_RE.search(text):
        return "religion"
    if _TRADE_UNION_RE.search(text):
        return "trade_union"
    if _HEALTH_RE.search(text):
        return "health"
    return None


def is_modern_official_role(org_kind: str, role: Optional[str] = None) -> bool:
    """Whether the organisation kind or role represents a modern official role subject to >= 18 soft check."""
    k = str(org_kind or "").lower()
    if role:
        if OFFICIAL_ROLE_RE.search(str(role)):
            return True
        if k == "trade" and _NON_OFFICIAL_WORKER_RE.search(str(role)):
            return False
    return k in MODERN_OFFICIAL_ORG_KINDS


def _validate_year(val: Any, label: str) -> Optional[int]:
    if val is None:
        return None
    if type(val) is not int or not (1000 <= val <= 2100):
        raise ValueError(f"Invalid {label}: expected integer year 1000..2100")
    return val


def _find_forbidden_keys(obj: Any, prefix: str = "") -> List[str]:
    found: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            k_str = str(k)
            full = f"{prefix}.{k_str}" if prefix else k_str
            if k_str.strip().lower() in FORBIDDEN_ORG_FIELDS:
                found.append(full)
            found.extend(_find_forbidden_keys(v, full))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_find_forbidden_keys(item, f"{prefix}[{idx}]"))
    return found


def validate_organization_entry(
    org_id: str,
    entry: Dict[str, Any],
    all_orgs: Dict[str, Dict[str, Any]],
    places: Dict[str, Any],
    addresses: Dict[str, Any],
    records: Optional[Dict[str, Any]] = None,
    *,
    stored_links: Collection[Tuple[str, str]] = (),
) -> None:
    """Validate one organisation registry entry against schema, uniqueness, URL, slug, and privacy rules."""
    if not isinstance(org_id, str) or not _ORG_ID_RE.fullmatch(org_id):
        raise ValueError(f"Invalid organization ID: {org_id!r}")
    if not isinstance(entry, dict):
        raise ValueError(f"Organization {org_id} must be an object")

    bad_fields = sorted(set(_find_forbidden_keys(entry)))
    if bad_fields:
        raise ValueError(f"Forbidden privacy fields in organization {org_id}: {', '.join(bad_fields)}")

    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Organization {org_id} requires a non-empty name")

    summary = entry.get("summary")
    if summary is not None and not isinstance(summary, str):
        raise ValueError(f"Organization {org_id}.summary must be a string")

    raw_kind = entry.get("kind")
    kind = "other" if raw_kind is None else raw_kind
    if not isinstance(kind, str):
        raise ValueError(f"Organization {org_id}.kind must be a string")
    if kind not in ORGANIZATION_KINDS:
        raise ValueError(f"Unknown organization kind '{kind}'. Choose from: {', '.join(sorted(ORGANIZATION_KINDS))}")

    slug_val = entry.get("slug")
    if slug_val is not None:
        if not isinstance(slug_val, str) or not _SLUG_RE.fullmatch(slug_val):
            raise ValueError(f"Invalid organization slug for {org_id}: {slug_val!r}")
    effective_slug = slug_val or organization_slug(org_id)
    for other_id, other in all_orgs.items():
        if other_id == org_id or not isinstance(other, dict):
            continue
        other_slug = other.get("slug") or organization_slug(other_id)
        if other_slug == effective_slug:
            raise ValueError(f"Organization slug '{effective_slug}' is already used by '{other_id}'")

    url_val = entry.get("url")
    if url_val is not None:
        _validate_http_url(url_val, f"Organization {org_id}.url")

    sens_val = entry.get("sensitive_category")
    if sens_val is not None and sens_val != "":
        if not isinstance(sens_val, str) or not normalize_sensitive_category(sens_val):
            raise ValueError(
                f"Invalid sensitive_category for {org_id}: {sens_val!r} "
                f"(expected one of {', '.join(SENSITIVE_ORG_CATEGORIES)})"
            )

    from_y = _validate_year(entry.get("from_year"), f"{org_id}.from_year")
    to_y = _validate_year(entry.get("to_year"), f"{org_id}.to_year")
    if from_y is not None and to_y is not None and to_y < from_y:
        raise ValueError(f"Organization {org_id}: to_year ({to_y}) precedes from_year ({from_y})")

    seat_place = entry.get("seat_place_id")
    if seat_place is not None:
        if not isinstance(seat_place, str) or (seat_place not in places and ("places", seat_place) not in stored_links):
            raise ValueError(f"Unknown place: {seat_place}")
    seat_addr = entry.get("seat_address_id")
    if seat_addr is not None:
        if not isinstance(seat_addr, str) or (seat_addr not in addresses and ("addresses", seat_addr) not in stored_links):
            raise ValueError(f"Unknown address: {seat_addr}")
        if seat_place and seat_addr in addresses and addresses[seat_addr].get("place_id") != seat_place:
            raise ValueError(f"Address {seat_addr} belongs to {addresses[seat_addr].get('place_id')}, not {seat_place}")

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
            if not isinstance(scheme, str) or not scheme.strip() or scheme != scheme.strip():
                raise ValueError(f"Organization {org_id}.identifiers scheme must be a trimmed non-empty string")
            if not isinstance(code, str) or not code.strip() or code != code.strip():
                raise ValueError(f"Organization {org_id}.identifiers[{scheme!r}] must be a trimmed non-empty string")
            fmt = IDENTIFIER_FORMATS.get(scheme)
            if fmt and not fmt.fullmatch(code):
                raise ValueError(f"Invalid {scheme} format for {org_id}: {code!r}")
            for other_id, other in all_orgs.items():
                if other_id == org_id or not isinstance(other, dict):
                    continue
                other_ids = other.get("identifiers") or {}
                if isinstance(other_ids, dict) and str(other_ids.get(scheme) or "").strip() == code:
                    raise ValueError(
                        f"Identifier {scheme}={code} is already used by organization '{other_id}' (duplicate)"
                    )

    sources = entry.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            raise ValueError(f"Organization {org_id}.sources must be a list")
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                if records is not None and src not in records and ("records", src) not in stored_links:
                    raise ValueError(f"Unknown record in {org_id}.sources[{idx}]: {src}")
            elif isinstance(src, dict):
                if not isinstance(src.get("title"), str) or not src["title"].strip():
                    raise ValueError(f"Organization {org_id}.sources[{idx}] requires title")
                if src.get("url") is not None:
                    _validate_http_url(src["url"], f"Organization {org_id}.sources[{idx}].url")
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
        derived = derive_register_url(out.get("identifiers"), kind=str(out.get("kind") or ""))
        if derived:
            out["url"] = derived
    return out


def _write_changes_with_rollback(changes: Dict[str, Any], last_path: str) -> None:
    """Write referrer files before the registry file, restoring originals on any write error."""
    ordered = sorted(changes.keys(), key=lambda p: (p == last_path, p))
    originals: Dict[str, Optional[bytes]] = {}
    for path in ordered:
        if os.path.isfile(path):
            with open(path, "rb") as f:
                originals[path] = f.read()
        else:
            originals[path] = None
    written: List[str] = []
    try:
        for path in ordered:
            write_json_atomic(path, changes[path])
            written.append(path)
    except Exception:
        for path in reversed(written):
            orig = originals[path]
            try:
                if orig is None:
                    if os.path.exists(path):
                        os.unlink(path)
                else:
                    tmp = path + ".rollback"
                    with open(tmp, "wb") as f:
                        f.write(orig)
                    os.replace(tmp, path)
            except OSError:
                pass
        raise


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
    from .edits import _sync_result

    if not isinstance(fields, dict):
        raise ValueError("Organization fields must be a JSON object")
    if fields.get("id", org_id) != org_id:
        raise ValueError(f"Organization ID in payload ({fields.get('id')!r}) does not match key ({org_id!r})")
    store = CanonicalStore(root)
    path = store.organizations_path()
    with workspace_lock(root):
        orgs = read_json(path, {})
        if org_id in orgs:
            raise ValueError(f"Organization already exists: {org_id}")
        entry = copy.deepcopy(fields)
        entry["id"] = org_id
        entry.setdefault("kind", "other")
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
    if fields.get("id", org_id) != org_id:
        raise ValueError(f"Organization ID in payload ({fields.get('id')!r}) does not match key ({org_id!r})")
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
            parts = field.split(".")
            obj: Any = entry
            for part in parts[:-1]:
                obj = obj.get(part) if isinstance(obj, dict) else None
            if not isinstance(obj, dict) or parts[-1] not in obj or not all(parts):
                raise ValueError(f"Unknown field: {field}")
            if any(field == name or field.startswith(name + ".") or name.startswith(field + ".")
                   for name in changed):
                raise ValueError(f"Cannot set and unset {field}")
            del obj[parts[-1]]
            changed.append(field)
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
        fy_vals = [y for y in (kept.get("from_year"), dropped.get("from_year")) if type(y) is int]
        ty_vals = [y for y in (kept.get("to_year"), dropped.get("to_year")) if type(y) is int]
        if fy_vals:
            kept["from_year"] = min(fy_vals)
        if ty_vals:
            kept["to_year"] = max(ty_vals)
        for field in ("seat_place_id", "seat_address_id", "url", "summary", "sensitive_category"):
            if not kept.get(field) and dropped.get(field):
                kept[field] = dropped[field]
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

        # Repoint referencing events and exceptions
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

        exceptions_updated: List[str] = []
        exc_path = store.exceptions_path()
        if os.path.isfile(exc_path):
            exc_data = read_json(exc_path, [])
            exc_items = list(exc_data.values()) if isinstance(exc_data, dict) else (exc_data if isinstance(exc_data, list) else [])
            exc_changed = False
            for ex in exc_items:
                if isinstance(ex, dict) and isinstance(ex.get("entity_ids"), list) and drop_id in ex["entity_ids"]:
                    ex["entity_ids"] = _unique([keep_id if x == drop_id else x for x in ex["entity_ids"]])
                    if ex.get("id"):
                        exceptions_updated.append(str(ex["id"]))
                    exc_changed = True
            if exc_changed:
                changes[exc_path] = exc_data

        check_changes(root, changes, db_path=db_path, allow_soft=True)
        rel_files = sorted(os.path.relpath(p, root).replace("\\", "/") for p in changes)
        plan = {
            "keep_id": keep_id,
            "drop_id": drop_id,
            "events_updated": sorted(events_updated),
            "exceptions_updated": sorted(exceptions_updated),
            "files": rel_files,
            "merged": _with_derived_url(keep_id, kept),
            "dry_run": dry_run,
        }
        if dry_run:
            return plan
        _write_changes_with_rollback(changes, org_path)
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

        exc_path = store.exceptions_path()
        exc_data = read_json(exc_path, []) if os.path.isfile(exc_path) else []
        exc_items = list(exc_data.values()) if isinstance(exc_data, dict) else (exc_data if isinstance(exc_data, list) else [])
        referencing_exceptions = [
            str(ex.get("id") or "")
            for ex in exc_items
            if isinstance(ex, dict) and isinstance(ex.get("entity_ids"), list) and org_id in ex["entity_ids"]
        ]

        if (referencing_events or referencing_exceptions) and not force:
            blockers: List[str] = []
            if referencing_events:
                ev_ids = sorted(eid for _, eid in referencing_events)
                blockers.append(f"{len(ev_ids)} event(s): {', '.join(ev_ids)}")
            if referencing_exceptions:
                blockers.append(f"{len(referencing_exceptions)} exception(s): {', '.join(sorted(referencing_exceptions))}")
            raise ValueError(
                f"Organization {org_id} is still referenced by " + "; ".join(blockers)
                + ". Pass --force to clear references, or use `organization merge`."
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

        exceptions_cleared: List[str] = []
        if force and referencing_exceptions:
            exceptions_cleared = sorted(referencing_exceptions)
            if isinstance(exc_data, dict):
                changes[exc_path] = {
                    k: v for k, v in exc_data.items()
                    if not (isinstance(v, dict) and isinstance(v.get("entity_ids"), list) and org_id in v["entity_ids"])
                }
            else:
                changes[exc_path] = [
                    ex for ex in exc_data
                    if not (isinstance(ex, dict) and isinstance(ex.get("entity_ids"), list) and org_id in ex["entity_ids"])
                ]

        check_changes(root, changes, db_path=db_path, allow_soft=True)
        rel_files = sorted(os.path.relpath(p, root).replace("\\", "/") for p in changes)
        plan = {
            "id": org_id,
            "force": force,
            "events_cleared": sorted(events_cleared),
            "exceptions_cleared": exceptions_cleared,
            "files": rel_files,
            "dry_run": dry_run,
        }
        if dry_run:
            return plan
        _write_changes_with_rollback(changes, org_path)
        plan["log_id"] = _log(store, "removal", _removal_text("organization", org_id, reason))
        return dict(plan, **_sync_result(root, db_path, reasoner=True))
