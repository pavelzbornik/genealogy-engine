"""Phase 3: link structured open-data references into canonical organisations and events."""
from __future__ import annotations

import copy
import datetime
import glob
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .db import _volume_is_published
from .organizations import (
    IDENTIFIER_FORMATS,
    ORGANIZATION_KINDS,
    _all_records,
    derive_register_url,
    normalize_sensitive_category,
    organization_slug,
    sensitive_organization_category,
    validate_organization_entry,
)
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes

_LINKABLE_EVENT_KINDS = frozenset({"occupation", "military", "membership"})

_SKIP_SOLE_TRADER_KINDS = frozenset({"sole_trader", "osvc", "entrepreneur_individuel"})
_SKIP_DECORATION_KINDS = frozenset({"decoration", "award", "order"})
_SKIP_ARCHIVE_KINDS = frozenset({"resistance_file", "war_victim_file", "archive", "file", "dossier"})
_KIND_ALIASES: Dict[str, str] = {
    "epci": "municipality",
    "spolecnost s rucenim omezenym": "company",
    "akciova spolecnost": "company",
    "verejna obchodni spolecnost": "company",
    "komanditni spolecnost": "company",
    "evropska spolecnost": "company",
    "spolecenstvi vlastniku jednotek": "owners_association",
    "spolek": "association",
    "pobocny spolek": "association",
    "nadacni fond": "association",
    "nadace": "association",
    "obecne prospesna spolecnost": "association",
    "ustav": "association",
    "odborova organizace": "association",
    "druzstvo": "cooperative",
}
_CZ_SOLE_TRADER_RE = re.compile(
    r"(?:fyzicka\s+osoba\s+podnikajici|podnikajici\s+fyzicka\s+osoba|"
    r"zemedelsky\s+podnikatel|zahranicni\s+fyzicka\s+osoba)",
    re.I,
)
_ELECTION_KIND_RE = re.compile(
    r"(?:^(?:komunalni|krajske|senatni|prezidentske)\s+volby\b|^volby\s+do\b|"
    r"^evidence\s+osob\s+poslanecke\s+snemovny$|^(?:election|candidacy)$)",
    re.I,
)
_CZ_COMPANY_NAME_RE = re.compile(
    r"(?:(?<!\w)(?:spol\.\s*s\s*r\.\s*o\.|s\.\s*r\.\s*o\.|a\.\s*s\.|v\.\s*o\.\s*s\.|k\.\s*s\.)(?=\W|$)"
    r"|\b(?:spolecnost\s+s\s+rucenim\s+omezenym|akciova\s+spolecnost)\b)",
    re.I,
)
_CZ_ASSOC_NAME_RE = re.compile(r"(?:(?<!\w)z\.\s*s\.(?=\W|$)|\b(?:spolek|nadac\w*)\b)", re.I)
_CZ_SCHOOL_NAME_RE = re.compile(r"\b(?:skol[a-z]*|gymnazi[a-z]*|ucilist[a-z]*)\b", re.I)
_POLITICAL_KIND_RE = re.compile(r"\b(?:political[\s_]+part(?:y|ies)|politicka\s+strana|politicke\s+hnuti)\b", re.I)
_CONF_RANK: Dict[str, int] = {"doc": 0, "prob": 1, "fam": 2, "mh": 3, "unk": 4}

# Trailing parenthetical military unit abbreviations like "(101e RI)", "(9e GAC)", "(BA 901)"
_TRAILING_MIL_ABBR_RE = re.compile(
    r"\s*\((?:\d+(?:er|re|e|ème|eme)?\s+[A-Z]{2,8}|[A-Z]{2,5}\s+\d+)\)\s*$"
)
# Unexpanded dotted abbreviations like "1 X.Y.Z." or "2 A.B.C."
_DOTTED_ABBR_RE = re.compile(r"\b[A-Z]\.(?:\s*[A-Z]\.){1,}")
# Parenthetical year or year range like "(1914)" or "(1914-1918)"
_PAREN_YEAR_RE = re.compile(r"\(\s*\d{4}(?:\s*[-–]\s*\d{4})?\s*\)")
# Recognized parent unit nouns (FR / EN / CZ / DE); bat(?:tali|aill)on covers both EN and FR spelling
_PARENT_UNIT_NOUN_RE = re.compile(
    r"\b(?:r[ée]giment|bat(?:tali|aill)on|escadron|groupe|base\s+a[ée]rienne|flottille|escadrille|"
    r"brigade|division|corps|demi-brigade|l[ée]gion|"
    r"regiment|squadron|wing|air\s+base|"
    r"pluk\w*|prapor\w*|diviz\w*|brig[áa]d\w*|letk\w*)\b",
    re.I,
)
_ISO_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")
_FR_COMMUNE_ELISION_RE = re.compile(r"^(Commune)\s+de\s+([AEIOUYÀÂÄÉÈÊËÎÏÔÖÙÛÜŸŒÆ])", re.I)


def _fold_ascii(text: str) -> str:
    s = str(text or "").replace("\u2019", "'").replace("\u2018", "'")
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn").lower().strip()


def _slugify_org_id(
    name: str,
    existing_ids: Set[str],
    existing_slugs: Set[str],
    code_suffix: str = "",
) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", _fold_ascii(name)).strip("-")
    if not base:
        base = "org"
    base = base[:100].rstrip("-")

    def _free(oid: str) -> bool:
        return oid not in existing_ids and organization_slug(oid) not in existing_slugs

    cand = f"org_{base}"
    if _free(cand):
        return cand
    if code_suffix:
        c2 = f"org_{base}-{code_suffix}"[:120].rstrip("-")
        if _free(c2):
            return c2
    n = 2
    while True:
        c = f"org_{base}-{n}"[:120].rstrip("-")
        if _free(c):
            return c
        n += 1


def normalize_military_unit_name(raw_name: Any) -> Tuple[Optional[str], Optional[str]]:
    """Return `(canonical_name, None)` for a clear military unit, or `(None, reason)` if doubtful.

    Never guesses between similar units, unexpanded acronyms, compound strings, or generic branches.
    """
    if not isinstance(raw_name, str) or not raw_name.strip():
        return None, "empty"
    s = raw_name.replace("\u2019", "'").replace("\u2018", "'")
    s = re.sub(r"\s+", " ", s).strip()

    if any(sep in s for sep in (",", ";", "/")):
        return None, "compound_unit_string"
    if _DOTTED_ABBR_RE.search(s):
        return None, "unexpanded_abbreviation"

    cleaned = _TRAILING_MIL_ABBR_RE.sub("", s).strip()
    without_years = _PAREN_YEAR_RE.sub("", cleaned).strip()
    if not re.search(r"\d", without_years):
        return None, "missing_unit_number_or_generic_branch"
    if not _PARENT_UNIT_NOUN_RE.search(without_years):
        return None, "subunit_or_unrecognized_unit_type"

    if cleaned and cleaned[0].isalpha() and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned, None


def _extract_identifiers(
    ref: Dict[str, Any],
    kind: str,
    siren_map: Dict[str, str],
) -> Dict[str, str]:
    out: Dict[str, str] = {}
    raw_ids = ref.get("identifiers")
    if isinstance(raw_ids, dict):
        for scheme, code in raw_ids.items():
            if scheme in IDENTIFIER_FORMATS and isinstance(code, str):
                c = code.strip()
                if IDENTIFIER_FORMATS[scheme].fullmatch(c):
                    out[scheme] = c

    for key, scheme in (("ico", "cz_ico"), ("cz_ico", "cz_ico"), ("siren", "fr_siren"), ("fr_siren", "fr_siren")):
        val = ref.get(key)
        if isinstance(val, str) and val.strip():
            c = val.strip()
            if IDENTIFIER_FORMATS[scheme].fullmatch(c):
                out.setdefault(scheme, c)

    official_id = ref.get("official_id")
    if isinstance(official_id, str) and official_id.strip():
        c = official_id.strip()
        if IDENTIFIER_FORMATS["cz_ico"].fullmatch(c):
            out.setdefault("cz_ico", c)
        elif IDENTIFIER_FORMATS["fr_siren"].fullmatch(c):
            out.setdefault("fr_siren", c)

    if not out and kind == "municipality":
        commune_code = str(ref.get("commune_code") or official_id or "").strip()
        mapped = siren_map.get(commune_code, "").strip() if commune_code else ""
        if mapped and IDENTIFIER_FORMATS["fr_siren"].fullmatch(mapped):
            out["fr_siren"] = mapped

    return out


def _classify_ref_kind(raw_kind: str, official_name: str = "") -> Tuple[str, str]:
    """Return `("ok", canonical_org_kind)` or `("skip", skip_reason)`."""
    folded = _fold_ascii(raw_kind)
    if not folded:
        return "skip", "unsupported_kind"
    if "soukromy zaznam" in folded:
        return "skip", "private_record"
    if folded in _SKIP_SOLE_TRADER_KINDS or _CZ_SOLE_TRADER_RE.search(folded):
        return "skip", "sole_trader"
    if folded in _SKIP_DECORATION_KINDS:
        return "skip", "decoration"
    if folded in _SKIP_ARCHIVE_KINDS:
        return "skip", "archive_or_file"
    if _ELECTION_KIND_RE.search(folded):
        return "skip", "election_or_candidacy"
    if folded in ("political_party", "party") or _POLITICAL_KIND_RE.search(folded):
        return "skip", "political_party"
    if folded in ORGANIZATION_KINDS:
        return "ok", folded
    if folded in _KIND_ALIASES:
        return "ok", _KIND_ALIASES[folded]
    name_f = _fold_ascii(official_name)
    if folded == "prispevkova organizace":
        return "ok", "school" if _CZ_SCHOOL_NAME_RE.search(name_f) else "other"
    if folded == "organizace":
        if "spolecenstvi vlastniku" in name_f:
            return "ok", "owners_association"
        if "druzstvo" in name_f:
            return "ok", "cooperative"
        if _CZ_COMPANY_NAME_RE.search(name_f):
            return "ok", "company"
        if _CZ_ASSOC_NAME_RE.search(name_f):
            return "ok", "association"
        if _CZ_SCHOOL_NAME_RE.search(name_f):
            return "ok", "school"
        return "ok", "other"
    return "skip", "unsupported_kind"


def _record_is_private(rec_obj: Dict[str, Any], volumes: Any) -> bool:
    """Match engine/core/db.py canonical privacy rules (record.private, volume.private,
    volume.extra.private, unpublished family/gedcom portal, or missing volume)."""
    if bool(rec_obj.get("private")):
        return True
    vid = rec_obj.get("volume_id")
    vol_obj = volumes.get(vid) if isinstance(volumes, dict) and isinstance(vid, str) else None
    if not isinstance(vol_obj, dict):
        return True
    portal = str(vol_obj.get("portal") or "")
    return not _volume_is_published(portal, json.dumps(vol_obj, ensure_ascii=False))


def _shorten_summary(summary: str, max_len: int = 160) -> str:
    s = re.sub(r"\s+", " ", str(summary or "")).strip()
    if len(s) <= max_len:
        return s
    for sep in ("; ", ". "):
        idx = s.find(sep, 20)
        if 20 <= idx <= max_len:
            return s[:idx].rstrip(" ,;.")
    return s[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;.") + "…"


def _match_seat_place(ref: Dict[str, Any], places: Dict[str, Any]) -> Optional[str]:
    commune_code = str(ref.get("commune_code") or ref.get("municipality_code") or "").strip()
    if commune_code:
        code_matches: List[str] = []
        for pid, p in places.items():
            if not isinstance(p, dict):
                continue
            if f"_{commune_code}_" in pid or pid.endswith(f"_{commune_code}"):
                code_matches.append(pid)
                continue
            for field in ("admin_code", "insee_code", "commune_code", "code", "ruian_code"):
                if str(p.get(field) or "").strip() == commune_code:
                    code_matches.append(pid)
                    break
        if len(code_matches) == 1:
            return code_matches[0]

    seat_name = str(ref.get("commune") or ref.get("seat_municipality") or ref.get("seat_place") or "").strip()
    if seat_name:
        target = _fold_ascii(seat_name)
        name_matches = [
            pid for pid, p in places.items()
            if isinstance(p, dict) and _fold_ascii(str(p.get("name") or "")) == target
        ]
        if len(name_matches) == 1:
            return name_matches[0]
    return None


def _parse_iso_parts(val: Any) -> Optional[Tuple[str, int, Optional[int], Optional[int], str]]:
    if not isinstance(val, str) or not val.strip():
        return None
    s = val.strip()
    m = _ISO_DATE_RE.fullmatch(s)
    if not m:
        return None
    y = int(m.group(1))
    if not (1000 <= y <= 2100):
        return None
    mo = int(m.group(2)) if m.group(2) else None
    dy = int(m.group(3)) if m.group(3) else None
    if mo is not None and not (1 <= mo <= 12):
        return None
    if dy is not None:
        try:
            datetime.date(y, mo or 1, dy)
        except ValueError:
            return None
    prec = "exact" if dy is not None else ("month" if mo is not None else "year")
    return s, y, mo, dy, prec


def _parse_date_obj(from_val: Any, to_val: Any, fallback_date: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    p_from = _parse_iso_parts(from_val)
    p_to = _parse_iso_parts(to_val)
    if p_from:
        iso, y, mo, dy, prec = p_from
        d: Dict[str, Any] = {"iso": iso, "year": y, "precision": prec}
        if mo is not None:
            d["month"] = mo
        if dy is not None:
            d["day"] = dy
        if p_to and p_to[1] >= y:
            d["year_end"] = p_to[1]
            if p_to[1] > y and prec == "year":
                d["precision"] = "range"
        return d
    if p_to:
        iso, y, mo, dy, prec = p_to
        d = {"iso": iso, "year": y, "precision": prec}
        if mo is not None:
            d["month"] = mo
        if dy is not None:
            d["day"] = dy
        return d
    if isinstance(fallback_date, dict) and (fallback_date.get("iso") or fallback_date.get("year") is not None):
        return copy.deepcopy(fallback_date)
    return None


def _load_refs(refs_path: str) -> List[Tuple[str, Dict[str, Any]]]:
    raw = read_json(refs_path, None)
    if isinstance(raw, dict):
        out: List[Tuple[str, Dict[str, Any]]] = []
        for rid in sorted(raw.keys()):
            val = raw[rid]
            if isinstance(val, dict):
                out.append((str(rid), val))
        return out
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("record_id"), str) and item["record_id"].strip():
                out.append((item["record_id"].strip(), item))
        return out
    raise ValueError(f"Expected JSON object or list in {refs_path}")


def _compute_living_map(store: CanonicalStore, ev_shards: Dict[str, Dict[str, Any]]) -> Dict[str, bool]:
    """Compute living status directly from canonical persons + events using the engine's unified rule."""
    proj = read_json(store.project_path, {})
    living_policy = proj.get("living_policy") if isinstance(proj, dict) else {}
    presumed_dead_years = 100
    if isinstance(living_policy, dict) and living_policy.get("presumed_dead_after_years") is not None:
        try:
            presumed_dead_years = int(living_policy["presumed_dead_after_years"])
        except (TypeError, ValueError):
            presumed_dead_years = 100
    cutoff_year = datetime.date.today().year - presumed_dead_years

    has_death: Set[str] = set()
    birth_years: Dict[str, List[int]] = defaultdict(list)
    for data in ev_shards.values():
        for ev in data.values():
            if not isinstance(ev, dict) or ev.get("status") == "superseded":
                continue
            ekind = ev.get("kind")
            if ekind not in ("birth", "baptism", "death", "burial"):
                continue
            d = ev.get("date")
            yr: Optional[int] = None
            if isinstance(d, dict):
                if isinstance(d.get("year"), int):
                    yr = d["year"]
                elif isinstance(d.get("iso"), str) and len(d["iso"]) >= 4 and d["iso"][:4].isdigit():
                    yr = int(d["iso"][:4])
            for part in ev.get("participants") or []:
                if not isinstance(part, dict) or part.get("role") != "principal" or not part.get("person_id"):
                    continue
                pid = str(part["person_id"])
                if ekind in ("death", "burial") and ev.get("status") == "accepted":
                    has_death.add(pid)
                elif ekind in ("birth", "baptism") and yr is not None:
                    birth_years[pid].append(yr)

    living: Dict[str, bool] = {}
    for pfile in sorted(glob.glob(os.path.join(store.data_dir, "persons", "*.json"))):
        pdata = read_json(pfile, {})
        if not isinstance(pdata, dict):
            continue
        for pid, p in pdata.items():
            if not isinstance(p, dict):
                continue
            ov = p.get("living_override")
            if ov is not None:
                living[pid] = bool(ov)
            elif pid in has_death:
                living[pid] = False
            else:
                living[pid] = any(y > cutoff_year for y in birth_years.get(pid, ()))
    return living


def _write_orgs_first_with_rollback(changes: Dict[str, Any], org_path: str) -> None:
    """Write organizations.json before referencing event shards, restoring prior bytes on failure."""
    ordered = sorted(changes.keys(), key=lambda p: (p != org_path, p))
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


def _default_event_kind_for_org(org_kind: str) -> str:
    if org_kind == "military_unit":
        return "military"
    if org_kind in ("municipality", "association", "owners_association", "cooperative"):
        return "membership"
    return "occupation"


def link_open_data_organizations(
    root: str,
    refs_path: str,
    *,
    siren_map_path: Optional[str] = None,
    apply: bool = False,
    allow_soft: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Plan or apply Phase 3 links from structured open-data org references.

    Dry-run by default (`apply=False`). Never rewrites `data/records/*.json`.
    """
    from .edits import _sync_result

    ref_items = _load_refs(refs_path)
    siren_map: Dict[str, str] = {}
    if siren_map_path:
        raw_map = read_json(siren_map_path, None)
        if not isinstance(raw_map, dict):
            raise ValueError(f"Expected JSON object in {siren_map_path}")
        siren_map = {str(k).strip(): str(v).strip() for k, v in raw_map.items() if v is not None}

    store = CanonicalStore(root)
    org_path = store.organizations_path()

    with workspace_lock(root):
        orgs_orig = read_json(org_path, {})
        if not isinstance(orgs_orig, dict):
            orgs_orig = {}
        orgs = copy.deepcopy(orgs_orig)
        places = read_json(store.places_path(), {})
        addresses = read_json(store.addresses_path(), {})
        volumes = read_json(store.volumes_path(), {})
        records = _all_records(store)

        # Load all canonical event shards and index events by record_id and existing (person_id, org_id) links
        ev_shards: Dict[str, Dict[str, Any]] = {}
        events_by_record: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        linked_person_orgs: Set[Tuple[str, str]] = set()
        all_event_ids: Set[str] = set()
        for _rel, epath, kind in store.iter_canonical_files():
            if kind != "events":
                continue
            data = read_json(epath, {})
            if not isinstance(data, dict):
                continue
            ev_shards[epath] = data
            for eid, ev in data.items():
                all_event_ids.add(eid)
                if not isinstance(ev, dict) or ev.get("status") == "superseded":
                    continue
                seen_rids: Set[str] = set()
                for evi in ev.get("evidence") or []:
                    if isinstance(evi, dict) and isinstance(evi.get("record_id"), str) and evi["record_id"]:
                        rid_evi = evi["record_id"]
                        if rid_evi not in seen_rids:
                            seen_rids.add(rid_evi)
                            events_by_record[rid_evi].append((epath, eid))
                oid = ev.get("organization_id")
                if isinstance(oid, str) and oid:
                    for part in ev.get("participants") or []:
                        if isinstance(part, dict) and part.get("person_id"):
                            linked_person_orgs.add((str(part["person_id"]), oid))

        living_map = _compute_living_map(store, ev_shards)

        # Index existing orgs by (scheme, code) and by normalized military_unit name
        org_by_identifier: Dict[Tuple[str, str], str] = {}
        org_by_mil_key: Dict[str, str] = {}
        used_org_ids: Set[str] = set()
        used_org_slugs: Set[str] = set()
        for oid, o in orgs.items():
            used_org_ids.add(oid)
            if not isinstance(o, dict):
                used_org_slugs.add(organization_slug(oid))
                continue
            used_org_slugs.add(str(o.get("slug") or organization_slug(oid)))
            for scheme, code in (o.get("identifiers") or {}).items():
                if isinstance(code, str) and code.strip():
                    org_by_identifier[(scheme, code.strip())] = oid
            if o.get("kind") == "military_unit" and isinstance(o.get("name"), str):
                org_by_mil_key[_fold_ascii(o["name"])] = oid

        skipped: Counter[str] = Counter()
        doubtful_map: Dict[Tuple[str, str], List[str]] = defaultdict(list)
        sensitive_living_details: List[Dict[str, str]] = []

        # Candidate plans per record before finalising org creation (so empty/all-skipped orgs aren't created)
        resolved_refs: List[Tuple[str, Dict[str, Any], str, Any, Any]] = []

        for rid, ref in ref_items:
            raw_kind = str(ref.get("kind") or "").strip()
            raw_name = str(ref.get("official_name") or ref.get("name") or "").strip()

            # Private records (or records in unpublished/private/missing volumes) get no organisation entry and no link.
            rec_obj = records.get(rid)
            if isinstance(rec_obj, dict) and _record_is_private(rec_obj, volumes):
                skipped["private_record"] += 1
                continue

            status, mapped_kind = _classify_ref_kind(raw_kind, raw_name)
            if status == "skip":
                if mapped_kind == "political_party":
                    skipped["sensitive_living"] += 1
                    sensitive_living_details.append({
                        "record_id": rid,
                        "org_name": raw_name,
                        "category": "political_party",
                    })
                else:
                    skipped[mapped_kind] += 1
                continue

            kind = mapped_kind

            if rid not in records or rid not in events_by_record:
                skipped["no_record_in_workspace"] += 1
                continue

            role = str(ref.get("role") or "").strip()
            from_val = ref.get("from")
            to_val = ref.get("to")

            if kind == "military_unit":
                raw_unit = ref.get("official_name") or ref.get("official_id") or ""
                canon_name, doubt_reason = normalize_military_unit_name(raw_unit)
                if doubt_reason is not None or not canon_name:
                    doubtful_map[(str(raw_unit).strip(), doubt_reason or "doubtful")].append(rid)
                    continue
                org_spec = {
                    "lookup_key": ("mil", _fold_ascii(canon_name)),
                    "name": canon_name,
                    "kind": "military_unit",
                    "raw_kind": raw_kind,
                    "identifiers": {},
                    "seat_place_id": None,  # never copy soldier's recruitment/birth commune
                    "summary": "",
                    "raw_summary": "",
                }
            else:
                identifiers = _extract_identifiers(ref, kind, siren_map)
                if not identifiers:
                    skipped["missing_official_id"] += 1
                    continue
                name = raw_name
                if not name:
                    skipped["missing_name"] += 1
                    continue
                if kind == "municipality":
                    name = _FR_COMMUNE_ELISION_RE.sub(r"\1 d'\2", name)
                first_pair = next(iter(sorted(identifiers.items())))
                seat_place_id = _match_seat_place(ref, places)
                raw_summary = str(ref.get("summary") or "").strip()
                short_summary = _shorten_summary(raw_summary)
                # Preserve trade-union legal form in persisted summary so downstream checks keep the sensitivity signal.
                if not short_summary and _fold_ascii(raw_kind) == "odborova organizace":
                    short_summary = raw_kind
                org_spec = {
                    "lookup_key": ("id", first_pair[0], first_pair[1]),
                    "name": name,
                    "kind": kind,
                    "raw_kind": raw_kind,
                    "identifiers": identifiers,
                    "seat_place_id": seat_place_id,
                    "summary": short_summary,
                    "raw_summary": raw_summary,
                }

            resolved_refs.append((rid, org_spec, role, from_val, to_val))

        # Assign provisional org_ids per lookup_key / identifier (reusing existing orgs when present)
        key_to_org_id: Dict[Tuple[str, ...], str] = {}
        planned_by_identifier: Dict[Tuple[str, str], str] = {}
        new_org_entries: Dict[str, Dict[str, Any]] = {}

        def _find_existing_org(spec: Dict[str, Any]) -> Optional[str]:
            lk = spec["lookup_key"]
            if lk[0] == "mil":
                return org_by_mil_key.get(lk[1])
            for scheme, code in spec["identifiers"].items():
                if (scheme, code) in org_by_identifier:
                    return org_by_identifier[(scheme, code)]
            return None

        def _get_or_plan_org(spec: Dict[str, Any]) -> Tuple[str, bool]:
            lk = spec["lookup_key"]
            if lk in key_to_org_id:
                oid = key_to_org_id[lk]
                return oid, oid in new_org_entries
            existing_oid = _find_existing_org(spec)
            if existing_oid:
                key_to_org_id[lk] = existing_oid
                return existing_oid, False
            for scheme, code in spec["identifiers"].items():
                if (scheme, code) in planned_by_identifier:
                    oid = planned_by_identifier[(scheme, code)]
                    key_to_org_id[lk] = oid
                    # Merge any extra non-conflicting identifiers onto the planned org
                    existing_ids = new_org_entries[oid].setdefault("identifiers", {})
                    for s2, c2 in spec["identifiers"].items():
                        if s2 not in existing_ids and (s2, c2) not in org_by_identifier and (s2, c2) not in planned_by_identifier:
                            existing_ids[s2] = c2
                            planned_by_identifier[(s2, c2)] = oid
                    return oid, True

            code_suffix = next(iter(spec["identifiers"].values()), "")
            oid = _slugify_org_id(spec["name"], used_org_ids, used_org_slugs, code_suffix=code_suffix)
            used_org_ids.add(oid)
            used_org_slugs.add(organization_slug(oid))
            entry: Dict[str, Any] = {
                "id": oid,
                "name": spec["name"],
                "kind": spec["kind"],
            }
            if spec["identifiers"]:
                entry["identifiers"] = dict(spec["identifiers"])
                for scheme, code in spec["identifiers"].items():
                    planned_by_identifier[(scheme, code)] = oid
            if spec["seat_place_id"]:
                entry["seat_place_id"] = spec["seat_place_id"]
            if spec["summary"]:
                entry["summary"] = spec["summary"]
            sens_norm = normalize_sensitive_category(
                sensitive_organization_category(
                    spec["name"],
                    f"{spec.get('raw_summary', spec['summary'])} {spec.get('raw_kind', '')}".strip(),
                    spec["kind"],
                )
            )
            if sens_norm:
                entry["sensitive_category"] = sens_norm
            key_to_org_id[lk] = oid
            new_org_entries[oid] = entry
            return oid, True

        modified_shards: Set[str] = set()
        org_people: Dict[str, Set[str]] = defaultdict(set)
        linked_new_org_ids: Set[str] = set()
        reused_org_ids: Set[str] = set()
        events_updated = 0
        events_created = 0

        # Separate into Pass 1 (records with existing linkable events) and Pass 2 (death/burial-only records)
        pass1: List[Tuple[str, Dict[str, Any], str, Any, Any, List[Tuple[str, str]]]] = []
        pass2: List[Tuple[str, Dict[str, Any], str, Any, Any, List[Tuple[str, str]]]] = []

        for rid, spec, role, from_val, to_val in resolved_refs:
            ev_locs = events_by_record[rid]
            linkable_locs = [
                (ep, eid) for (ep, eid) in ev_locs
                if ev_shards[ep][eid].get("kind") in _LINKABLE_EVENT_KINDS
            ]
            if linkable_locs:
                pass1.append((rid, spec, role, from_val, to_val, linkable_locs))
            else:
                pass2.append((rid, spec, role, from_val, to_val, ev_locs))

        def _is_blocked_for_participants(spec: Dict[str, Any], person_ids: Iterable[str], rid: str) -> bool:
            cats: List[str] = []
            c_spec = sensitive_organization_category(
                spec["name"],
                f"{spec.get('raw_summary', spec['summary'])} {spec.get('raw_kind', '')}".strip(),
                spec["kind"],
            )
            if c_spec is not None:
                cats.append(c_spec)
            existing_oid = _find_existing_org(spec)
            if existing_oid and isinstance(orgs.get(existing_oid), dict):
                ex = orgs[existing_oid]
                c_ex = sensitive_organization_category(
                    str(ex.get("name") or ""),
                    str(ex.get("summary") or ""),
                    str(ex.get("kind") or ""),
                    ex.get("former_names") or (),
                )
                if c_ex is not None:
                    cats.append(c_ex)
            planned_oid = key_to_org_id.get(spec["lookup_key"])
            if planned_oid is None:
                for scheme, code in spec["identifiers"].items():
                    if (scheme, code) in planned_by_identifier:
                        planned_oid = planned_by_identifier[(scheme, code)]
                        break
            if planned_oid and isinstance(new_org_entries.get(planned_oid), dict):
                pl = new_org_entries[planned_oid]
                c_pl = sensitive_organization_category(
                    str(pl.get("name") or ""),
                    str(pl.get("summary") or ""),
                    str(pl.get("kind") or ""),
                    pl.get("former_names") or (),
                )
                if c_pl is not None:
                    cats.append(c_pl)
            if "political_party" in cats:
                skipped["sensitive_living"] += 1
                sensitive_living_details.append({"record_id": rid, "org_name": spec["name"], "category": "political_party"})
                return True
            return False

        # Pass 1: patch existing occupation / military / membership events
        for rid, spec, role, _from_val, to_val, locs in pass1:
            pids_all = [
                str(p["person_id"])
                for (ep, eid) in locs
                for p in (ev_shards[ep][eid].get("participants") or [])
                if isinstance(p, dict) and p.get("person_id")
            ]
            if _is_blocked_for_participants(spec, pids_all, rid):
                continue

            p_to = _parse_iso_parts(to_val)
            ref_end_year = p_to[1] if p_to is not None else None

            oid, is_new = _get_or_plan_org(spec)
            any_linked = False
            for ep, eid in locs:
                ev = ev_shards[ep][eid]
                cur_oid = ev.get("organization_id")
                if cur_oid and cur_oid != oid:
                    skipped["conflict_other_org"] += 1
                    continue
                changed = False
                if cur_oid != oid:
                    ev["organization_id"] = oid
                    changed = True
                if role and not ev.get("organization_role"):
                    ev["organization_role"] = role
                    changed = True
                if ref_end_year is not None and isinstance(ev.get("date"), dict):
                    ev_date = ev["date"]
                    ev_year = ev_date.get("year")
                    if (
                        isinstance(ev_year, int)
                        and not isinstance(ev_year, bool)
                        and ev_date.get("year_end") is None
                        and ref_end_year >= ev_year
                    ):
                        ev_date["year_end"] = ref_end_year
                        changed = True
                if changed:
                    modified_shards.add(ep)
                    events_updated += 1
                else:
                    skipped["already_linked"] += 1
                any_linked = True
                for part in ev.get("participants") or []:
                    if isinstance(part, dict) and part.get("person_id"):
                        pid = str(part["person_id"])
                        linked_person_orgs.add((pid, oid))
                        org_people[oid].add(pid)
            if any_linked:
                if is_new:
                    linked_new_org_ids.add(oid)
                else:
                    reused_org_ids.add(oid)

        # Pass 2: records with only death/burial/etc. events (e.g. war graves or MPF death cards)
        for rid, spec, role, from_val, to_val, locs in pass2:
            shard_path = locs[0][0]
            principals: List[str] = []
            confs_found: List[str] = []
            fallback_date: Optional[Dict[str, Any]] = None
            for ep, eid in locs:
                ev = ev_shards[ep][eid]
                # Only use a death date (not birth or post-death burial) as fallback date
                if fallback_date is None and ev.get("kind") == "death" and isinstance(ev.get("date"), dict):
                    fallback_date = ev["date"]
                for evi in ev.get("evidence") or []:
                    if isinstance(evi, dict) and evi.get("record_id") == rid and isinstance(evi.get("confidence"), str):
                        confs_found.append(evi["confidence"])
                for part in ev.get("participants") or []:
                    if isinstance(part, dict) and part.get("role") == "principal" and part.get("person_id"):
                        pid = str(part["person_id"])
                        if pid not in principals:
                            principals.append(pid)

            if not principals:
                skipped["no_principal_on_record"] += 1
                continue
            if _is_blocked_for_participants(spec, principals, rid):
                continue

            best_conf = min(confs_found, key=lambda c: _CONF_RANK.get(c, 99)) if confs_found else "prob"
            oid, is_new = _get_or_plan_org(spec)
            unlinked_principals = [pid for pid in principals if (pid, oid) not in linked_person_orgs]
            if not unlinked_principals:
                skipped["already_linked"] += 1
                for pid in principals:
                    org_people[oid].add(pid)
                if not is_new:
                    reused_org_ids.add(oid)
                continue

            ev_kind = _default_event_kind_for_org(spec["kind"])
            ev_date = _parse_date_obj(from_val, to_val, fallback_date=fallback_date)
            for pid in unlinked_principals:
                base_eid = f"ev_orglink_{rid}"
                new_eid = base_eid
                suffix = 2
                while new_eid in all_event_ids:
                    new_eid = f"{base_eid}_{suffix}"
                    suffix += 1
                all_event_ids.add(new_eid)
                new_ev: Dict[str, Any] = {
                    "id": new_eid,
                    "kind": ev_kind,
                    "status": "accepted",
                    "participants": [{"person_id": pid, "role": "principal"}],
                    "evidence": [{"record_id": rid, "confidence": best_conf}],
                    "organization_id": oid,
                }
                if ev_date is not None:
                    new_ev["date"] = ev_date
                if role:
                    new_ev["organization_role"] = role
                ev_shards[shard_path][new_eid] = new_ev
                modified_shards.add(shard_path)
                events_created += 1
                linked_person_orgs.add((pid, oid))
                org_people[oid].add(pid)

            if is_new:
                linked_new_org_ids.add(oid)
            else:
                reused_org_ids.add(oid)

        # Keep only newly planned orgs that actually received at least one linked person/event
        created_orgs: List[Dict[str, Any]] = []
        for oid in sorted(linked_new_org_ids):
            entry = new_org_entries[oid]
            orgs[oid] = entry
            created_orgs.append({
                "id": oid,
                "slug": organization_slug(oid),
                "name": entry["name"],
                "kind": entry["kind"],
                "identifiers": entry.get("identifiers", {}),
                "url": derive_register_url(entry.get("identifiers")),
                "seat_place_id": entry.get("seat_place_id"),
                "people_count": len(org_people.get(oid, ())),
            })

        # Also count existing people on reused orgs for accurate multi_person_organizations reporting
        for (pid, oid) in linked_person_orgs:
            if oid in org_people:
                org_people[oid].add(pid)

        pending_changes: Dict[str, Any] = {}
        if created_orgs:
            for oid in sorted(linked_new_org_ids):
                validate_organization_entry(oid, orgs[oid], orgs, places, addresses, records)
            pending_changes[org_path] = orgs
        for ep in sorted(modified_shards):
            pending_changes[ep] = ev_shards[ep]

        if pending_changes:
            check_changes(root, pending_changes, db_path=db_path, allow_soft=allow_soft)

        sync_info: Dict[str, Any] = {}
        if apply and pending_changes:
            _write_orgs_first_with_rollback(pending_changes, org_path)
            sync_info = _sync_result(root, db_path, reasoner=True)

        # Build summary counts & lists
        touched_org_ids = linked_new_org_ids | reused_org_ids
        counts_by_kind = dict(sorted(Counter(orgs[oid]["kind"] for oid in touched_org_ids if oid in orgs).items()))
        multi_person = sorted(
            [
                {
                    "id": oid,
                    "name": orgs[oid]["name"],
                    "kind": orgs[oid]["kind"],
                    "people_count": len(pids),
                    "person_ids": sorted(pids),
                }
                for oid, pids in org_people.items()
                if oid in orgs and len(pids) >= 2
            ],
            key=lambda x: (-x["people_count"], x["name"]),
        )
        doubtful_units = [
            {
                "raw_name": raw_name,
                "reason": reason,
                "count": len(rids),
                "record_ids": sorted(rids),
            }
            for (raw_name, reason), rids in sorted(doubtful_map.items(), key=lambda kv: (-len(kv[1]), kv[0][0]))
        ]

        return {
            "dry_run": not apply,
            "refs_total": len(ref_items),
            "counts_by_kind": counts_by_kind,
            "organizations_created": len(created_orgs),
            "organizations_reused": len(reused_org_ids),
            "events_updated": events_updated,
            "events_created": events_created,
            "created": created_orgs,
            "multi_person_organizations": multi_person,
            "doubtful_units": doubtful_units,
            "skipped": dict(sorted(skipped.items())),
            "sensitive_living_details": sensitive_living_details,
            **sync_info,
        }
