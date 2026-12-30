"""Shared country-agnostic open-data search, classification, clustering, and batch emission.

Connects the Czech (`engine/adapters/cz/open_data.py`) and French
(`engine/adapters/fr/open_data.py`) adapters through one pipeline:
  1. Load workspace surnames, places, and existing persons (read-only).
  2. Classify surnames as ``small_local`` vs ``common`` using configurable national
     counts, geographic radius (via ``PlaceIndexProvider``), and big-city guard.
  3. Search local official extracts read-only (no large network downloads).
  4. Cluster cross-dataset appearances with stated certainty and enforce the undated
     same-municipality ``< 18`` merge guard.
  5. Run the mandatory privacy, opt-out, allowlist, and age/date validator.
  6. Match candidates against existing workspace persons (avoiding duplicates of
     existing tree, ``Iod_cz_*``, and ``od_*`` entries) and surface shared-organisation
     research hints.
  7. Emit a dry-run report by default, or write ``report.json``, ``org_refs.json``,
     and ``batch.json`` into an explicit output directory (guarded by ``--confirm-bulk``).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..adapters.common.open_data_validator import (
    DEFAULT_BULK_THRESHOLD,
    can_merge_undated_candidate,
    check_bulk_threshold,
    compute_default_living,
    is_adult_role_entry,
    parse_iso_date,
    validate_open_data_person,
)
from ..adapters.cz.open_data import (
    CZ_BIG_CITIES,
    CZ_VOLUMES,
    DEFAULT_CZ_DATASETS,
    cz_cache_status,
    search_cz_open_data,
    surname_stem_cz,
)
from ..adapters.fr.cog import FrCogProvider
from ..adapters.fr.open_data import (
    FR_BIG_CITIES,
    FR_VOLUMES,
    fr_cache_status,
    load_fr_surname_counts,
    norm_fr_surname,
    search_fr_open_data,
)
from .place_index import get_place_index_provider
from .reasoner import _haversine_km
from .storage import CanonicalStore, read_json
from .writer import ascii_id


def _fold(text: Any) -> str:
    s = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip()


def _fold_place(text: Any) -> str:
    s = _fold(text).replace("-", " ")
    s = re.sub(r"\bst\b\.?", "saint", s)
    s = re.sub(r"\bste\b\.?", "sainte", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_token(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(text))


_TITLE_TOKEN_RE = re.compile(
    r"^(?:ing|mgr|mga|bc|bca|mudr|mddr|mvdr|judr|phdr|rndr|pharmdr|thdr|paeddr|"
    r"thlic|thmgr|phmr|rsdr|rcdr|doc|prof|dr|dis|phd|csc|drsc|mba|msc|bba|llm|"
    r"arch|akad|dipl|pater|msgr|plk|pplk|mjr|kpt|por|npor|gen|brig|ml|st|jr|sr|"
    r"ingarch|m|mme|mlle|mr|me)$"
)


def _first_given(given: str) -> str:
    raw = str(given or "").strip()
    if not raw:
        return ""
    # Split on whitespace/punctuation first, then hyphen if needed
    toks = [t for t in re.split(r"[\s,.;]+", _fold(raw)) if t]
    for t in toks:
        clean = t.strip("-")
        if not clean or _TITLE_TOKEN_RE.match(clean):
            continue
        sub = [p for p in clean.split("-") if p and not _TITLE_TOKEN_RE.match(p)]
        if sub:
            return sub[0]
    return toks[0].split("-")[0] if toks else ""


def _surname_key(surname: str, country: str) -> str:
    if country.upper() == "CZ":
        return surname_stem_cz(surname)
    return norm_fr_surname(surname).lower()


_MAIDEN_SPLIT_RE = re.compile(r"\b(?:roz\.?|n[ée]e|geb\.?|b\.?)\s+(.+)$", re.I)
_PAREN_RE = re.compile(r"\(([^)]+)\)")


def _add_name_keys_from_full(
    text: Any,
    first_givens: Set[str],
    surname_keys: Set[str],
    country: str,
) -> None:
    s = str(text or "").strip()
    if not s:
        return
    # Extract parenthetical maiden/alias names e.g. "Anna Nováková (roz. Svobodová)"
    for pm in _PAREN_RE.findall(s):
        mm = _MAIDEN_SPLIT_RE.search(pm)
        target = mm.group(1) if mm else pm
        sk = _surname_key(target, country)
        if sk:
            surname_keys.add(sk)
    s_no_paren = _PAREN_RE.sub(" ", s).strip()
    mm = _MAIDEN_SPLIT_RE.search(s_no_paren)
    if mm:
        sk_m = _surname_key(mm.group(1), country)
        if sk_m:
            surname_keys.add(sk_m)
        s_no_paren = s_no_paren[: mm.start()].strip(" ,;")
    raw_words = [w.strip(" ,;.") for w in re.split(r"\s+", s_no_paren) if w.strip(" ,;.")]
    words = [w for w in raw_words if not _TITLE_TOKEN_RE.match(_fold(w).strip("."))]
    if not words:
        return
    if len(words) == 1:
        sk = _surname_key(words[0], country)
        if sk:
            surname_keys.add(sk)
        return
    # Handle ALL-CAPS surname first (e.g. "NOVÁK Jan" or "MARCHAND-LEBLANC André")
    if words[0].isupper() and not words[-1].isupper():
        sk = _surname_key(words[0], country)
        fg = _first_given(" ".join(words[1:]))
        if sk:
            surname_keys.add(sk)
        if fg:
            first_givens.add(fg)
        return
    fg = _first_given(words[0])
    if fg:
        first_givens.add(fg)
    sk_last = _surname_key(words[-1], country)
    if sk_last:
        surname_keys.add(sk_last)
    if len(words) >= 3:
        sk_tail = _surname_key(" ".join(words[-2:]), country)
        if sk_tail:
            surname_keys.add(sk_tail)


def _is_bare_compound_fragment(form: str, lineage_name: str) -> bool:
    """True when ``form`` is a single-word fragment of a compound/hyphenated lineage name."""
    ln_parts = [p for p in re.split(r"[\s-]+", _fold(lineage_name)) if p and p != "dit"]
    f_parts = [p for p in re.split(r"[\s-]+", _fold(form)) if p and p != "dit"]
    return len(ln_parts) >= 2 and len(f_parts) == 1 and f_parts[0] in ln_parts


def _load_workspace_surnames(
    workspace_root: str,
    *,
    core_lineages: bool = False,
) -> Tuple[List[str], Dict[str, int]]:
    """Read target surnames and any stored national counts from data/surnames.json and project.json."""
    root = Path(workspace_root)
    names: List[str] = []
    seen: Set[str] = set()
    stored_counts: Dict[str, int] = {}

    def _add(raw: Any) -> None:
        s = str(raw or "").strip()
        k = _norm_token(s)
        if s and k and k not in seen:
            seen.add(k)
            names.append(s)

    proj = read_json(str(root / "project.json"), {}) or {}
    lineage_name_by_slug: Dict[str, str] = {}
    for line in proj.get("lineages") or []:
        if isinstance(line, dict) and line.get("slug") and line.get("name"):
            lineage_name_by_slug[str(line["slug"])] = str(line["name"]).strip()

    surnames_doc = read_json(str(root / "data" / "surnames.json"), {}) or {}
    configured_slugs: Set[str] = set()
    if isinstance(surnames_doc, dict):
        for slug, entry in surnames_doc.items():
            if not isinstance(entry, dict):
                continue
            slug_s = str(slug)
            configured_slugs.add(slug_s)
            stats = entry.get("stats") if isinstance(entry.get("stats"), dict) else {}
            total = stats.get("total")
            lname_s = lineage_name_by_slug.get(slug_s, "")
            for nm in entry.get("names") or []:
                nm_s = str(nm or "").strip()
                if core_lineages and lname_s and _is_bare_compound_fragment(nm_s, lname_s):
                    continue
                _add(nm_s)
                if isinstance(total, int) and not isinstance(total, bool) and total > 0:
                    stored_counts[nm_s] = total

    for line in proj.get("lineages") or []:
        if not isinstance(line, dict):
            continue
        slug = str(line.get("slug") or "")
        lname = str(line.get("name") or "").strip()
        forms = [f.strip() for f in (line.get("forms") or []) if isinstance(f, str) and f.strip()]
        if forms:
            for form in forms:
                if core_lineages and _is_bare_compound_fragment(form, lname):
                    continue
                _add(form)
        elif slug not in configured_slugs and lname:
            _add(lname)

    if not names:
        store = CanonicalStore(str(root))
        for _rel, path, kind in store.iter_canonical_files():
            if kind != "persons":
                continue
            shard = read_json(path, {}) or {}
            if isinstance(shard, dict):
                for p in shard.values():
                    if isinstance(p, dict):
                        _add(p.get("surname"))
                        _add(p.get("maiden_surname"))

    return names, stored_counts


def _load_workspace_places(workspace_root: str) -> Tuple[List[Tuple[float, float]], Dict[str, Tuple[float, float]], Dict[str, str]]:
    """Return ``(all_coords, folded_name -> (lat, lon), folded_name -> place_id)``."""
    store = CanonicalStore(workspace_root)
    places = read_json(store.places_path(), {}) or {}
    all_coords: List[Tuple[float, float]] = []
    coords_by_name: Dict[str, Tuple[float, float]] = {}
    id_by_name: Dict[str, str] = {}
    if not isinstance(places, dict):
        return all_coords, coords_by_name, id_by_name
    for pid, pl in places.items():
        if not isinstance(pl, dict):
            continue
        has_ll = pl.get("lat") is not None and pl.get("lon") is not None
        ll = (float(pl["lat"]), float(pl["lon"])) if has_ll else None
        if ll:
            all_coords.append(ll)
        for nm in [pl.get("name")] + list(pl.get("aliases") or []):
            for fn in (_fold(nm), _fold_place(nm)):
                if fn:
                    id_by_name.setdefault(fn, pid)
                    if ll:
                        coords_by_name.setdefault(fn, ll)
    return all_coords, coords_by_name, id_by_name


def _place_tokens(raw: Any) -> Set[str]:
    """Return folded place tokens including commune part of 'Dept, Commune' strings."""
    s = str(raw or "").strip()
    if not s:
        return set()
    out: Set[str] = set()
    for part in [s] + [p.strip() for p in s.split(",") if p.strip()]:
        fp = _fold_place(part)
        if fp:
            out.add(fp)
    return out


def _entry_years(entries: Sequence[Dict[str, Any]]) -> List[int]:
    years: List[int] = []
    for e in entries:
        for k in ("date_from", "record_date"):
            p = parse_iso_date(e.get(k))
            if p:
                years.append(p[0])
                break
    return years


def _lifespan_allows_undated(
    birth_dates: Iterable[str],
    birth_years: Iterable[int],
    death_years: Iterable[int],
    entries: Sequence[Dict[str, Any]],
) -> Tuple[bool, Optional[str]]:
    """Verify an undated candidate's dates are compatible with a dated person's birth/death."""
    b_dates = [b for b in birth_dates if b]
    b_years = [y for y in birth_years if isinstance(y, int) and not isinstance(y, bool)]
    d_years = [y for y in death_years if isinstance(y, int) and not isinstance(y, bool)]

    for bd in b_dates:
        ok, reason = can_merge_undated_candidate(bd, None, entries)
        if not ok:
            return False, reason
    if not b_dates:
        for by in b_years:
            ok, reason = can_merge_undated_candidate(None, by, entries)
            if not ok:
                return False, reason

    ev_years = _entry_years(entries)
    if ev_years and b_years:
        min_by = min(b_years)
        if any(ey - min_by > 110 for ey in ev_years):
            return False, "lifespan_exceeded"
    if ev_years and d_years:
        max_dy = max(d_years)
        for e in entries:
            if not is_adult_role_entry(e):
                continue
            for k in ("date_from", "record_date"):
                p = parse_iso_date(e.get(k))
                if p and p[0] > max_dy:
                    return False, "record_after_death"
    return True, None


_REC_ICO_QUERY_RE = re.compile(r"[?&]ico=(\d{1,8})\b")
_REC_ICO_RES_RE = re.compile(r"/res/(\d{1,8})\b")
_REC_ICO_ID_RE = re.compile(r"(?:^|_)(\d{8})$")
_REC_SIREN_URL_RE = re.compile(r"/entreprise/(\d{9})\b")
_REC_SIREN_ID_RE = re.compile(r"(?:^|_)(\d{9})$")
_REC_LEONORE_RE = re.compile(r"/notice/(\d+)\b")
_REC_PSP_URL_RE = re.compile(r"detail\.sqw\?id=(\d+)\b")
_REC_PSP_ID_RE = re.compile(r"(?:^|_)psp_(\d+)$", re.I)
_REC_ARK_RE = re.compile(r"(ark:/\d+/[A-Za-z0-9]+)", re.I)
_REC_GR16P_RE = re.compile(r"\bgr[\s_-]*16[\s_-]*p[\s_-]*(\d+)\b", re.I)
_REC_VOLBY_URL_YEAR_RE = re.compile(r"/(?:kv|kz|ps|ep|se)(\d{4})", re.I)
_REC_VOLBY_XOBEC_RE = re.compile(r"[?&]xobec=(\d+)\b")
_REC_RNE_COMMUNE_ID_RE = re.compile(r"^od_rne_.*_(\d{5})$", re.I)


def _norm_ico(val: Any) -> Optional[str]:
    digits = re.sub(r"[^0-9]", "", str(val or "").strip())
    if not digits or len(digits) > 8:
        return None
    return digits.zfill(8)


def _norm_siren(val: Any) -> Optional[str]:
    digits = re.sub(r"[^0-9]", "", str(val or "").strip())
    return digits if len(digits) == 9 else None


def _extract_url_keys(url: str) -> Set[str]:
    u = str(url or "").strip()
    if not u:
        return set()
    keys: Set[str] = set()
    for pat in (_REC_ICO_QUERY_RE, _REC_ICO_RES_RE):
        m = pat.search(u)
        if m:
            ico = _norm_ico(m.group(1))
            if ico:
                keys.add(f"ico:{ico}")
    m = _REC_SIREN_URL_RE.search(u)
    if m:
        keys.add(f"siren:{m.group(1)}")
    m = _REC_LEONORE_RE.search(u)
    if m:
        keys.add(f"leonore:{m.group(1)}")
    m = _REC_PSP_URL_RE.search(u)
    if m:
        keys.add(f"psp:{m.group(1)}")
    return keys


def _load_sidecar_org_maps(workspace_root: str) -> Dict[str, Dict[str, Any]]:
    """Load optional workspace open-data sidecar org maps (read-only) keyed by record_id."""
    out: Dict[str, Dict[str, Any]] = {}
    root = Path(workspace_root)
    for rel in ("tools/opendata_org_map.json", "scripts/french_open_data_org_refs.json"):
        p = root / rel
        if not p.is_file():
            continue
        doc = read_json(str(p), None)
        if isinstance(doc, dict):
            for rid, val in doc.items():
                if isinstance(val, dict):
                    out.setdefault(str(rid), val)
    return out


def _extract_record_metadata(
    rid: str,
    rec: Dict[str, Any],
    sidecar: Optional[Dict[str, Any]],
) -> Tuple[Set[str], Set[str], Set[str], Set[str], List[str]]:
    """Return ``(official_numbers, source_keys, places, muni_codes, extra_person_names)`` for one stored record."""
    official: Set[str] = set()
    sources: Set[str] = {f"rec_id:{rid}"}
    places: Set[str] = set()
    muni_codes: Set[str] = set()
    extra_names: List[str] = []

    url = str(rec.get("url") or "").strip()
    vol_id = str(rec.get("volume_id") or "").strip()
    extra = rec.get("extra") if isinstance(rec.get("extra"), dict) else {}
    sc = sidecar if isinstance(sidecar, dict) else {}

    official.update(_extract_url_keys(url))

    # Official numbers from extra / sidecar / record id
    for src_d in (extra, sc):
        ico = _norm_ico(src_d.get("ico"))
        if ico:
            official.add(f"ico:{ico}")
        siren = _norm_siren(src_d.get("siren"))
        if siren:
            official.add(f"siren:{siren}")
        oid = str(src_d.get("official_id") or "").strip()
        if len(oid) == 9 and oid.isdigit():
            official.add(f"siren:{oid}")
        elif len(oid) == 8 and oid.isdigit():
            official.add(f"ico:{oid}")
        psp = str(src_d.get("psp_person_id") or "").strip()
        if psp and psp.isdigit():
            official.add(f"psp:{psp}")
        leo = str(src_d.get("id_legionnaire") or "").strip()
        if leo and leo.isdigit():
            official.add(f"leonore:{leo}")

    if vol_id.startswith("od_cz_") or rid.startswith("rec_od_cz_"):
        m_ico = _REC_ICO_ID_RE.search(rid)
        if m_ico:
            official.add(f"ico:{m_ico.group(1)}")
        m_psp = _REC_PSP_ID_RE.search(rid)
        if m_psp:
            official.add(f"psp:{m_psp.group(1)}")
    if vol_id in ("insee_sirene", "mi_rne_elus") or rid.startswith(("od_sirene_", "od_rne_")):
        m_sir = _REC_SIREN_ID_RE.search(rid)
        if m_sir:
            official.add(f"siren:{m_sir.group(1)}")

    # Source IDs: ARK, GR 16 P, volby (year + commune), udhpsh (year), RNE commune, INSEE death date
    for txt in (url, str(sc.get("ark") or ""), str(extra.get("ark") or "")):
        m_ark = _REC_ARK_RE.search(txt)
        if m_ark:
            sources.add(f"ark:{m_ark.group(1).lower()}")
    for txt in (rid, url, str(rec.get("title") or ""), str(rec.get("summary") or "")):
        m_gr = _REC_GR16P_RE.search(txt)
        if m_gr:
            sources.add(f"gr16p:{m_gr.group(1).lstrip('0') or '0'}")

    # Places & municipality codes from extra / sidecar
    for src_d in (extra, sc):
        for pk in ("seat_municipality", "commune", "municipality"):
            places.update(_place_tokens(src_d.get(pk)))
        mc = re.sub(r"[^0-9]", "", str(src_d.get("municipality_code") or "").strip())
        if mc:
            muni_codes.add(mc)
    m_xob = _REC_VOLBY_XOBEC_RE.search(url)
    if m_xob:
        muni_codes.add(m_xob.group(1))
    m_rne_c = _REC_RNE_COMMUNE_ID_RE.match(rid)
    if m_rne_c:
        muni_codes.add(m_rne_c.group(1))
        sources.add(f"rne:{m_rne_c.group(1)}")

    rec_date = rec.get("date") if isinstance(rec.get("date"), dict) else {}
    rec_iso = str(rec_date.get("iso") or "").strip()
    from_str = str(extra.get("from") or sc.get("from") or rec_iso or "").strip()
    to_str = str(extra.get("to") or sc.get("to") or "").strip()
    from_yr = from_str[:4] if len(from_str) >= 4 and from_str[:4].isdigit() else ""
    to_yr = to_str[:4] if len(to_str) >= 4 and to_str[:4].isdigit() else ""
    if not from_yr:
        m_vy = _REC_VOLBY_URL_YEAR_RE.search(url)
        if m_vy:
            from_yr = m_vy.group(1)

    if vol_id == "od_cz_volby_2026" or str(extra.get("source_dataset") or "") == "volby":
        if from_yr:
            for mc in muni_codes:
                sources.add(f"volby:{from_yr}:{mc}")
            for pl in places:
                sources.add(f"volby:{from_yr}:{pl}")
    if vol_id == "od_cz_udhpsh_2026" or str(extra.get("source_dataset") or "") == "udhpsh":
        if from_yr:
            sources.add(f"udhpsh:{from_yr}")
        if to_yr:
            sources.add(f"udhpsh:{to_yr}")
    if vol_id == "mi_rne_elus":
        for mc in muni_codes:
            sources.add(f"rne:{mc}")
    if vol_id in ("insee_fichier_deces", "insee_deces") and len(rec_iso) == 10:
        sources.add(f"insee_death:{rec_iso}")
    if vol_id.startswith("mdh_"):
        if sc.get("official_id"):
            unit_f = _fold(sc.get("official_id"))
            if unit_f and (from_yr or to_yr):
                for yr in {from_yr, to_yr} - {""}:
                    sources.add(f"mdh:{unit_f}:{yr}")
        rid_low = rid.lower()
        for base_tok in ("aeronautique", "sepulture", "registres_matricules", "resistance", "mpf"):
            if base_tok in rid_low or base_tok in vol_id.lower():
                sources.add(f"mdh_base:{base_tok}")

    # Sole-trader official_name holds the person's full name as registered (incl. married/maiden forms)
    kind_low = _fold(extra.get("kind"))
    is_sole_rec = vol_id in ("od_cz_res_2026", "od_cz_eufondy_2026") or (
        vol_id == "od_cz_ares_2026" and ("fyzicka osoba" in kind_low or "podnikajici" in kind_low)
    )
    if is_sole_rec and extra.get("official_name"):
        extra_names.append(str(extra["official_name"]))

    return official, sources, places, muni_codes, extra_names


def _load_existing_persons(workspace_root: str, country: str) -> List[Dict[str, Any]]:
    """Load ALL workspace persons (including merged/renamed people) with full name variants, official numbers, and source keys."""
    store = CanonicalStore(workspace_root)
    persons: Dict[str, Dict[str, Any]] = {}
    places = read_json(store.places_path(), {}) or {}
    place_tokens_by_id: Dict[str, Set[str]] = {}
    if isinstance(places, dict):
        for pid, pl in places.items():
            if not isinstance(pl, dict):
                continue
            toks: Set[str] = set()
            for nm in [pl.get("name")] + list(pl.get("aliases") or []):
                toks.update(_place_tokens(nm))
            if toks:
                place_tokens_by_id[pid] = toks

    orgs = read_json(store.organizations_path(), {}) or {}
    org_official_by_id: Dict[str, Set[str]] = {}
    if isinstance(orgs, dict):
        for oid, org in orgs.items():
            if not isinstance(org, dict):
                continue
            ids = org.get("identifiers") if isinstance(org.get("identifiers"), dict) else {}
            o_keys: Set[str] = set()
            ico = _norm_ico(ids.get("cz_ico"))
            if ico:
                o_keys.add(f"ico:{ico}")
            siren = _norm_siren(ids.get("fr_siren"))
            if siren:
                o_keys.add(f"siren:{siren}")
            if o_keys:
                org_official_by_id[oid] = o_keys

    sidecar_maps = _load_sidecar_org_maps(workspace_root)
    rec_meta_by_id: Dict[str, Tuple[Set[str], Set[str], Set[str], Set[str], List[str]]] = {}
    for _rel, path, kind in store.iter_canonical_files():
        if kind != "records":
            continue
        shard = read_json(path, {}) or {}
        if not isinstance(shard, dict):
            continue
        for rid, rec in shard.items():
            if not isinstance(rec, dict):
                continue
            rec_meta_by_id[rid] = _extract_record_metadata(rid, rec, sidecar_maps.get(rid))

    for _rel, path, kind in store.iter_canonical_files():
        if kind != "persons":
            continue
        shard = read_json(path, {}) or {}
        if not isinstance(shard, dict):
            continue
        for pid, p in shard.items():
            if not isinstance(p, dict):
                continue
            first_givens: Set[str] = set()
            surname_keys: Set[str] = set()
            given_s = str(p.get("given_name") or "").strip()
            fg_primary = _first_given(given_s)
            if fg_primary:
                first_givens.add(fg_primary)
            for s in (p.get("surname"), p.get("maiden_surname")):
                if s:
                    sk = _surname_key(str(s), country)
                    if sk:
                        surname_keys.add(sk)
            if p.get("full_name"):
                _add_name_keys_from_full(p.get("full_name"), first_givens, surname_keys, country)
            for nv in p.get("name_variants") or []:
                if isinstance(nv, dict):
                    _add_name_keys_from_full(nv.get("name"), first_givens, surname_keys, country)
                elif isinstance(nv, str):
                    _add_name_keys_from_full(nv, first_givens, surname_keys, country)

            persons[pid] = {
                "id": pid,
                "given_name": given_s,
                "first_given": fg_primary,
                "first_givens": first_givens,
                "surname": str(p.get("surname") or ""),
                "surname_keys": surname_keys,
                "birth_dates": set(),
                "birth_years": set(),
                "death_dates": set(),
                "death_years": set(),
                "firm_death_dates": set(),
                "firm_death_years": set(),
                "places": set(),
                "muni_codes": set(),
                "official_numbers": set(),
                "source_keys": set(),
            }

    for _rel, path, kind in store.iter_canonical_files():
        if kind != "events":
            continue
        shard = read_json(path, {}) or {}
        if not isinstance(shard, dict):
            continue
        for ev in shard.values():
            if not isinstance(ev, dict) or ev.get("status") == "superseded":
                continue
            ek = str(ev.get("kind") or "")
            d = ev.get("date") or {}
            iso = str(d.get("iso") or "").strip() if isinstance(d, dict) else ""
            yr = d.get("year") if isinstance(d, dict) and isinstance(d.get("year"), int) and not isinstance(d.get("year"), bool) else None
            if (not iso or yr is None) and isinstance(d, dict) and d.get("raw"):
                parsed_raw = parse_iso_date(d.get("raw"))
                if parsed_raw:
                    if yr is None:
                        yr = parsed_raw[0]
                    if not iso and parsed_raw[1] and parsed_raw[2]:
                        iso = f"{parsed_raw[0]:04d}-{parsed_raw[1]:02d}-{parsed_raw[2]:02d}"

            pl_id = ev.get("place_id")
            ev_places = set(place_tokens_by_id.get(pl_id, set())) if isinstance(pl_id, str) else set()
            ev_muni_codes: Set[str] = set()
            ev_official: Set[str] = set()
            ev_sources: Set[str] = set()
            ev_extra_names: List[str] = []

            oid = ev.get("organization_id")
            if isinstance(oid, str) and oid in org_official_by_id:
                ev_official.update(org_official_by_id[oid])

            for evi in ev.get("evidence") or []:
                if not isinstance(evi, dict):
                    continue
                rid = evi.get("record_id")
                meta = rec_meta_by_id.get(rid) if isinstance(rid, str) else None
                if meta:
                    r_off, r_src, r_pl, r_mc, r_names = meta
                    ev_official.update(r_off)
                    ev_sources.update(r_src)
                    ev_places.update(r_pl)
                    ev_muni_codes.update(r_mc)
                    ev_extra_names.extend(r_names)

            for part in ev.get("participants") or []:
                if not isinstance(part, dict):
                    continue
                pid = part.get("person_id")
                rec = persons.get(pid)
                if not rec:
                    continue
                role = str(part.get("role") or "")
                # Collect recorded_as / alternate names from any participant role
                if part.get("recorded_as"):
                    _add_name_keys_from_full(part["recorded_as"], rec["first_givens"], rec["surname_keys"], country)
                # Official numbers & source keys attach to every participant (name match still required at match time)
                if ev_official:
                    rec["official_numbers"].update(ev_official)
                if ev_sources:
                    rec["source_keys"].update(ev_sources)
                if role == "principal":
                    if ev_places:
                        rec["places"].update(ev_places)
                    if ev_muni_codes:
                        rec["muni_codes"].update(ev_muni_codes)
                    for nm in ev_extra_names:
                        _add_name_keys_from_full(nm, rec["first_givens"], rec["surname_keys"], country)
                    if ek in ("birth", "baptism"):
                        if iso and len(iso) == 10:
                            rec["birth_dates"].add(iso)
                        if yr is not None:
                            rec["birth_years"].add(yr)
                    elif ek in ("death", "burial"):
                        if iso and len(iso) == 10:
                            rec["death_dates"].add(iso)
                        if yr is not None:
                            rec["death_years"].add(yr)
                        # A burial or a date bound does not establish when the person died.
                        precision = d.get("precision") if isinstance(d, dict) else None
                        if ek == "death" and precision in (None, "exact", "month", "year"):
                            if iso and len(iso) == 10:
                                rec["firm_death_dates"].add(iso)
                            if yr is not None:
                                rec["firm_death_years"].add(yr)

    return list(persons.values())


def classify_surnames(
    surnames: Sequence[str],
    entries: Sequence[Dict[str, Any]],
    *,
    country: str,
    national_counts: Optional[Dict[str, int]] = None,
    workspace_coords: Sequence[Tuple[float, float]] = (),
    workspace_place_coords: Optional[Dict[str, Tuple[float, float]]] = None,
    place_provider: Any = None,
    place_index_path: Optional[str] = None,
    max_national_count: int = 800,
    max_radius_km: float = 80.0,
    big_city_share_threshold: float = 0.5,
) -> Dict[str, Dict[str, Any]]:
    """Classify each surname as ``small_local`` vs ``common`` with transparent metrics."""
    cc = country.upper()
    big_cities = CZ_BIG_CITIES if cc == "CZ" else FR_BIG_CITIES
    nat = national_counts or {}
    ws_map = workspace_place_coords or {}

    by_key: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in entries:
        sk = _surname_key(str(e.get("surname") or ""), cc)
        if sk:
            by_key[sk].append(e)

    # Resolve place coordinates via workspace map or PlaceIndexProvider
    coord_cache: Dict[str, Optional[Tuple[float, float]]] = {}

    def _resolve_coord(muni: str, muni_code: Optional[str]) -> Optional[Tuple[float, float]]:
        cache_k = f"{muni_code or ''}|{_fold(muni)}"
        if cache_k in coord_cache:
            return coord_cache[cache_k]
        ll = ws_map.get(_fold(muni))
        if ll is None and place_provider is not None:
            cands = []
            if muni_code:
                cands = place_provider.lookup_by_code(muni_code, index_path=place_index_path)
            if not cands and muni:
                cands = place_provider.lookup_by_name(muni, index_path=place_index_path)
            if len(cands) == 1 and (cands[0].lat != 0.0 or cands[0].lon != 0.0):
                ll = (cands[0].lat, cands[0].lon)
        coord_cache[cache_k] = ll
        return ll

    results: Dict[str, Dict[str, Any]] = {}
    for sn in surnames:
        sk = _surname_key(sn, cc)
        sn_entries = by_key.get(sk, [])
        nat_cnt = nat.get(sn)
        if nat_cnt is None:
            for k, v in nat.items():
                if _surname_key(k, cc) == sk:
                    nat_cnt = v
                    break

        muni_list = [_fold(e.get("municipality")) for e in sn_entries if _fold(e.get("municipality"))]
        big_city_hits = sum(1 for m in muni_list if m in big_cities)
        big_city_share = (big_city_hits / len(muni_list)) if muni_list else 0.0

        # Compute median / max distance from hit municipalities to nearest workspace place
        dists: List[float] = []
        if workspace_coords:
            for e in sn_entries:
                ll = _resolve_coord(str(e.get("municipality") or ""), e.get("municipality_code"))
                if ll:
                    d_min = min(_haversine_km(ll[0], ll[1], wl[0], wl[1]) for wl in workspace_coords)
                    dists.append(d_min)
        median_km = round(sorted(dists)[len(dists) // 2], 1) if dists else None

        reasons: List[str] = []
        is_common = False
        if nat_cnt is not None and nat_cnt > max_national_count:
            is_common = True
            reasons.append(f"national_count={nat_cnt} > {max_national_count}")
        if median_km is not None and median_km > max_radius_km:
            is_common = True
            reasons.append(f"median_distance_km={median_km} > {max_radius_km}")
        if len(muni_list) >= 20 and (nat_cnt is None or nat_cnt > 500) and big_city_share >= big_city_share_threshold:
            is_common = True
            reasons.append(f"big_city_share={big_city_share:.2f} >= {big_city_share_threshold}")

        results[sn] = {
            "classification": "common" if is_common else "small_local",
            "entry_count": len(sn_entries),
            "national_count": nat_cnt,
            "median_distance_km": median_km,
            "big_city_share": round(big_city_share, 3),
            "reasons": reasons,
        }
    return results


def _cluster_entries(entries: Sequence[Dict[str, Any]], country: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Cluster open-data entries into candidate persons, enforcing the undated <18 merge guard."""
    clusters: List[Dict[str, Any]] = []
    blocked_merges: List[Dict[str, Any]] = []
    big_cities = CZ_BIG_CITIES if country.upper() == "CZ" else FR_BIG_CITIES

    # Process dated entries before undated ones so dated clusters are established first
    def _sort_key(e: Dict[str, Any]) -> Tuple[int, int, str, str]:
        has_bd = 0 if e.get("birth_date") else 1
        has_by = 0 if e.get("birth_year") is not None else 1
        return (has_bd, has_by, _surname_key(str(e.get("surname") or ""), country), _first_given(str(e.get("given_name") or "")))

    for entry in sorted(entries, key=_sort_key):
        sk = _surname_key(str(entry.get("surname") or ""), country)
        fg = _first_given(str(entry.get("given_name") or ""))
        b_date = entry.get("birth_date")
        b_year = entry.get("birth_year")
        d_date = entry.get("death_date")
        muni = _fold(entry.get("municipality"))
        if not sk or not fg:
            continue

        matched_cluster: Optional[Dict[str, Any]] = None
        match_certainty = "possible"

        for cl in clusters:
            if cl["surname_key"] != sk or cl["first_given"] != fg:
                continue
            # Never merge conflicting exact YYYY-MM-DD birth or death dates
            if (
                b_date and len(b_date) == 10
                and cl["birth_date"] and len(cl["birth_date"]) == 10
                and b_date != cl["birth_date"]
            ):
                continue
            if (
                d_date and len(d_date) == 10
                and cl["death_date"] and len(cl["death_date"]) == 10
                and d_date != cl["death_date"]
            ):
                continue
            e_dy = entry.get("death_year")
            if e_dy is not None and cl["death_year"] is not None and abs(e_dy - cl["death_year"]) > 1:
                continue
            # Never merge two entries carrying conflicting sole-trader official numbers (distinct IČO / SIREN)
            e_sole_id = (
                f"ico:{entry['ico']}" if entry.get("is_sole_trader") and entry.get("ico")
                else (f"siren:{entry['siren']}" if entry.get("is_sole_trader") and entry.get("siren") else "")
            )
            if e_sole_id:
                cl_sole_ids = {
                    (f"ico:{s['ico']}" if s.get("is_sole_trader") and s.get("ico")
                     else (f"siren:{s['siren']}" if s.get("is_sole_trader") and s.get("siren") else ""))
                    for s in cl["sources"]
                } - {""}
                if cl_sole_ids and e_sole_id not in cl_sole_ids:
                    continue
            # 1. Exact birth date match -> strong
            if b_date and cl["birth_date"] and b_date == cl["birth_date"]:
                matched_cluster = cl
                match_certainty = "strong"
                break
            # 2. Exact death date match (and compatible birth year if both present) -> strong
            if d_date and cl["death_date"] and d_date == cl["death_date"]:
                if b_year is None or cl["birth_year"] is None or abs(b_year - cl["birth_year"]) <= 1:
                    matched_cluster = cl
                    match_certainty = "strong"
                    break
            # 2b. Same official number (ico/siren) + same name (e.g. undated ARES + dated Justice for same company)
            e_off_id = (
                f"ico:{entry['ico']}" if entry.get("ico")
                else (f"siren:{entry['siren']}" if entry.get("siren") else "")
            )
            if e_off_id:
                cl_off_ids = {
                    (f"ico:{s['ico']}" if s.get("ico") else (f"siren:{s['siren']}" if s.get("siren") else ""))
                    for s in cl["sources"]
                } - {""}
                if e_off_id in cl_off_ids:
                    # Never merge conflicting birth years (e.g. partial/year-only son onto dated father)
                    if b_year is not None and cl["birth_year"] is not None:
                        by_tol = 1 if (entry.get("birth_approx") or cl["birth_approx"]) else 0
                        if abs(b_year - cl["birth_year"]) > by_tol:
                            continue
                    cl_dated = bool(cl["birth_date"] or cl["birth_year"] is not None or cl["death_year"] is not None)
                    e_dated = bool(b_date or b_year is not None or d_date or e_dy is not None)
                    # Only merge undated onto dated when lifespan allows and no competing dated cluster shares (sk, fg, e_off_id)
                    if not e_dated and cl_dated:
                        ok_life, reason_life = _lifespan_allows_undated(
                            [cl["birth_date"]] if cl["birth_date"] else [],
                            [cl["birth_year"]] if cl["birth_year"] is not None else [],
                            [cl["death_year"]] if cl["death_year"] is not None else [],
                            [entry],
                        )
                        if not ok_life:
                            blocked_merges.append({
                                "source_id": entry.get("source_id"),
                                "candidate_key": cl["person_key"],
                                "reason": reason_life,
                            })
                            continue
                        competing = [
                            c2 for c2 in clusters
                            if c2["surname_key"] == sk and c2["first_given"] == fg
                            and (c2["birth_date"] or c2["birth_year"] is not None or c2["death_year"] is not None)
                            and any(
                                (f"ico:{s['ico']}" if s.get("ico") else (f"siren:{s['siren']}" if s.get("siren") else "")) == e_off_id
                                for s in c2["sources"]
                            )
                            and _lifespan_allows_undated(
                                [c2["birth_date"]] if c2["birth_date"] else [],
                                [c2["birth_year"]] if c2["birth_year"] is not None else [],
                                [c2["death_year"]] if c2["death_year"] is not None else [],
                                [entry],
                            )[0]
                        ]
                        if len(competing) > 1:
                            # Disambiguate only if exact date_from matches one dated cluster uniquely
                            e_df = entry.get("date_from") or entry.get("record_date")
                            if not e_df or not any((s.get("date_from") or s.get("record_date")) == e_df for s in cl["sources"]):
                                continue
                            df_matches = [
                                c2 for c2 in competing
                                if any((s.get("date_from") or s.get("record_date")) == e_df for s in c2["sources"])
                            ]
                            if len(df_matches) != 1:
                                continue
                    matched_cluster = cl
                    match_certainty = "strong" if (e_dated or cl_dated) else "probable"
                    break
            # 3. Same birth year (±1 when approx) + same municipality -> probable
            if b_year is not None and cl["birth_year"] is not None:
                tol = 1 if (entry.get("birth_approx") or cl["birth_approx"]) else 0
                if abs(b_year - cl["birth_year"]) <= tol and (not muni or not cl["municipality_fold"] or muni == cl["municipality_fold"]):
                    matched_cluster = cl
                    match_certainty = "probable"
                    break
            # 4. Undated entry + dated cluster in same non-big-city municipality -> check <18 & lifespan merge guard!
            # Do not merge undated entries in big cities or onto INSEE death-only clusters where homonyms are common.
            if (
                b_date is None and b_year is None
                and (cl["birth_date"] or cl["birth_year"] is not None or cl["death_year"] is not None)
                and muni and cl["municipality_fold"] and muni == cl["municipality_fold"]
                and muni not in big_cities
                and not (cl["death_date"] and entry.get("dataset") in ("sirene", "res"))
            ):
                ok, reason = _lifespan_allows_undated(
                    [cl["birth_date"]] if cl["birth_date"] else [],
                    [cl["birth_year"]] if cl["birth_year"] is not None else [],
                    [cl["death_year"]] if cl["death_year"] is not None else [],
                    [entry],
                )
                if not ok:
                    blocked_merges.append({
                        "source_id": entry.get("source_id"),
                        "candidate_key": cl["person_key"],
                        "reason": reason,
                    })
                    continue
                matched_cluster = cl
                match_certainty = "possible"
                break
            # 5. Both undated, same non-big-city municipality -> possible
            if (
                b_date is None and b_year is None and cl["birth_date"] is None and cl["birth_year"] is None
                and muni and cl["municipality_fold"] and muni == cl["municipality_fold"]
                and muni not in big_cities
            ):
                matched_cluster = cl
                match_certainty = "possible"
                break

        if matched_cluster is not None:
            matched_cluster["sources"].append(entry)
            if not matched_cluster["birth_date"] and b_date:
                matched_cluster["birth_date"] = b_date
            if matched_cluster["birth_year"] is None and b_year is not None:
                matched_cluster["birth_year"] = b_year
            if not matched_cluster["death_date"] and d_date:
                matched_cluster["death_date"] = d_date
            if matched_cluster["death_year"] is None and entry.get("death_year") is not None:
                matched_cluster["death_year"] = entry.get("death_year")
            if not matched_cluster["municipality"] and entry.get("municipality"):
                matched_cluster["municipality"] = entry.get("municipality")
                matched_cluster["municipality_fold"] = muni
            if not matched_cluster["municipality_code"] and entry.get("municipality_code"):
                matched_cluster["municipality_code"] = entry.get("municipality_code")
            if match_certainty == "strong" or (match_certainty == "probable" and matched_cluster["certainty"] == "possible"):
                matched_cluster["certainty"] = match_certainty
        else:
            key_parts = [
                sk, fg, str(b_date or b_year or ""), str(d_date or ""), muni,
            ]
            if b_date is None and b_year is None and not d_date and not muni:
                key_parts.append(str(entry.get("source_id") or ""))
            key_raw = "|".join(key_parts)
            pkey = hashlib.sha1(key_raw.encode("utf-8")).hexdigest()[:10]
            clusters.append({
                "person_key": pkey,
                "surname_key": sk,
                "first_given": fg,
                "given_name": str(entry.get("given_name") or "").strip(),
                "surname": str(entry.get("surname") or "").strip(),
                "sex": str(entry.get("sex") or "U"),
                "birth_date": b_date,
                "birth_year": b_year,
                "birth_approx": bool(entry.get("birth_approx")),
                "death_date": d_date,
                "death_year": entry.get("death_year"),
                "municipality": str(entry.get("municipality") or "").strip(),
                "municipality_fold": muni,
                "municipality_code": entry.get("municipality_code"),
                "birth_place": str(entry.get("birth_place") or "").strip(),
                "birth_place_code": entry.get("birth_place_code"),
                "death_place": str(entry.get("death_place") or "").strip(),
                "death_place_code": entry.get("death_place_code"),
                "certainty": "strong" if b_date else ("probable" if b_year is not None else "possible"),
                "sources": [entry],
            })

    return clusters, blocked_merges


def _candidate_name_sets(candidate: Dict[str, Any], country: str) -> Tuple[Set[str], Set[str]]:
    first_givens: Set[str] = set()
    surname_keys: Set[str] = set()
    fg = _first_given(str(candidate.get("given_name") or ""))
    if fg:
        first_givens.add(fg)
    for s in (candidate.get("surname"), candidate.get("maiden_surname")):
        if s:
            sk = _surname_key(str(s), country)
            if sk:
                surname_keys.add(sk)
    for src in candidate.get("sources") or []:
        if not isinstance(src, dict):
            continue
        fg_s = _first_given(str(src.get("given_name") or ""))
        if fg_s:
            first_givens.add(fg_s)
        for s in (src.get("surname"), src.get("maiden_surname")):
            if s:
                sk = _surname_key(str(s), country)
                if sk:
                    surname_keys.add(sk)
    return first_givens, surname_keys


def _names_match(
    cand_givens: Set[str],
    cand_surnames: Set[str],
    ex: Dict[str, Any],
) -> bool:
    ex_givens: Set[str] = ex.get("first_givens") or ({ex["first_given"]} if ex.get("first_given") else set())
    ex_surnames: Set[str] = ex.get("surname_keys") or set()
    if (cand_surnames & ex_surnames) and (cand_givens & ex_givens):
        return True
    # Also tolerate reversed name order (e.g. "SURNAME Given" stored in opposite fields)
    if (cand_givens & ex_surnames) and (cand_surnames & ex_givens):
        return True
    return False


def _extract_candidate_keys(
    candidate: Dict[str, Any],
) -> Tuple[Set[str], Set[str], Set[str], Set[str]]:
    """Return ``(official_numbers, source_keys, places, muni_codes)`` for a clustered candidate."""
    official: Set[str] = set()
    sources: Set[str] = set()
    places: Set[str] = set()
    muni_codes: Set[str] = set()

    for pk in ("municipality", "birth_place", "death_place"):
        places.update(_place_tokens(candidate.get(pk)))
    for ck in ("municipality_code", "birth_place_code", "death_place_code"):
        mc = re.sub(r"[^0-9]", "", str(candidate.get(ck) or "").strip())
        if mc:
            muni_codes.add(mc)

    for src in candidate.get("sources") or []:
        if not isinstance(src, dict):
            continue
        ds = str(src.get("dataset") or "").strip().lower()
        sid = str(src.get("source_id") or "").strip()
        url = str(src.get("url") or "").strip()
        ico = _norm_ico(src.get("ico"))
        if ico:
            official.add(f"ico:{ico}")
        siren = _norm_siren(src.get("siren"))
        if siren:
            official.add(f"siren:{siren}")
        official.update(_extract_url_keys(url))
        if sid.startswith("cz_psp_"):
            pnum = sid[len("cz_psp_"):]
            if pnum.isdigit():
                official.add(f"psp:{pnum}")
        if sid.startswith("fr_leonore_"):
            lnum = sid[len("fr_leonore_"):]
            if lnum.isdigit():
                official.add(f"leonore:{lnum}")

        if sid:
            sources.add(f"rec_id:rec_{sid}")
        m_ark = _REC_ARK_RE.search(url)
        if m_ark:
            sources.add(f"ark:{m_ark.group(1).lower()}")
        for txt in (sid, url, str(src.get("title") or ""), str(src.get("summary") or "")):
            m_gr = _REC_GR16P_RE.search(txt)
            if m_gr:
                sources.add(f"gr16p:{m_gr.group(1).lstrip('0') or '0'}")

        src_places: Set[str] = set()
        for pk in ("municipality", "birth_place", "death_place"):
            src_places.update(_place_tokens(src.get(pk)))
        places.update(src_places)
        src_mc = re.sub(r"[^0-9]", "", str(src.get("municipality_code") or "").strip())
        if src_mc:
            muni_codes.add(src_mc)

        from_str = str(src.get("date_from") or src.get("record_date") or "").strip()
        to_str = str(src.get("date_to") or "").strip()
        from_yr = from_str[:4] if len(from_str) >= 4 and from_str[:4].isdigit() else ""
        to_yr = to_str[:4] if len(to_str) >= 4 and to_str[:4].isdigit() else ""

        if ds == "volby" and from_yr:
            if src_mc:
                sources.add(f"volby:{from_yr}:{src_mc}")
            for pl in src_places:
                sources.add(f"volby:{from_yr}:{pl}")
        elif ds == "udhpsh" and from_yr and not src.get("birth_date"):
            sources.add(f"udhpsh:{from_yr}")
        elif ds == "rne_elus" and src_mc:
            sources.add(f"rne:{src_mc}")
        elif ds == "insee_deces":
            dd = str(src.get("death_date") or "").strip()
            if len(dd) == 10:
                sources.add(f"insee_death:{dd}")
        elif ds == "mdh":
            if src.get("organization_name"):
                uf = _fold(src.get("organization_name"))
                for yr in {from_yr, to_yr} - {""}:
                    sources.add(f"mdh:{uf}:{yr}")
            sid_low = sid.lower()
            title_low = _fold(src.get("title"))
            for base_tok in ("aeronautique", "sepulture", "registres_matricules", "resistance", "mpf"):
                if base_tok in sid_low or base_tok in title_low:
                    sources.add(f"mdh_base:{base_tok}")

    return official, sources, places, muni_codes


def _match_existing_person(
    candidate: Dict[str, Any],
    existing_persons: Sequence[Dict[str, Any]],
    country: str,
) -> Optional[Tuple[str, str, str]]:
    """Match a candidate against ALL existing workspace persons in strict priority order:

      1. Official number + name (IČO, SIREN, PSP ID, Léonore ID)
      2. Existing source record ID (record.extra, org_map/org_refs, ARK, GR16P, volby/udhpsh/rne) + name
      3. Exact birth date + name (then exact death date + name)
      4. Candidate list: birth/death year + municipality + name
      5. Third bucket ``maybe``: undated same name in the same municipality (never imported into batch)

    Birth and death matches check the other event's dates. Exact dates must
    agree, and the year check allows a difference of at most one year.

    Returns ``(existing_person_id, match_basis, bucket)`` where ``bucket`` is ``'matched'`` or ``'maybe'``,
    or ``None`` if genuinely new.
    """
    cand_givens, cand_surnames = _candidate_name_sets(candidate, country)
    if not cand_givens or not cand_surnames:
        return None
    b_date = candidate.get("birth_date")
    b_year = candidate.get("birth_year")
    d_date = candidate.get("death_date")
    d_year = candidate.get("death_year")
    cand_official, cand_sources, cand_places, cand_muni_codes = _extract_candidate_keys(candidate)

    name_matches = [ex for ex in existing_persons if _names_match(cand_givens, cand_surnames, ex)]
    if not name_matches:
        return None
    # Prefer existing persons whose exact birth date matches the candidate over undated persons
    if b_date and len(b_date) == 10:
        name_matches.sort(key=lambda ex: (0 if b_date in ex["birth_dates"] else (1 if ex["birth_dates"] else 2)))

    def _birth_conflict(ex: Dict[str, Any]) -> bool:
        return bool(b_date and len(b_date) == 10 and ex["birth_dates"] and b_date not in ex["birth_dates"])

    def _death_conflict(ex: Dict[str, Any]) -> bool:
        return bool(d_date and len(d_date) == 10 and ex["death_dates"] and d_date not in ex["death_dates"])

    def _year_conflict(year: Optional[int], years: Set[int], date: Optional[str] = None) -> bool:
        # A date can veto a match without supplying a new year match at priority 4.
        if year is None and date and len(date) == 10:
            parsed = parse_iso_date(date)
            if parsed and parsed[2] is not None:
                year = parsed[0]
        return bool(year is not None and years and not any(abs(year - y) <= 1 for y in years))

    def _death_conflicts_with_birth_match(ex: Dict[str, Any]) -> bool:
        dates = ex.get("firm_death_dates", ex["death_dates"])
        if d_date and len(d_date) == 10 and dates:
            return d_date not in dates
        return _year_conflict(d_year, ex.get("firm_death_years", ex["death_years"]), d_date)

    def _birth_allows_death_match(ex: Dict[str, Any]) -> bool:
        # Birth years include bounds and baptisms. A distant year can leave
        # too little support for an automatic match even if both records fit.
        return not _birth_conflict(ex) and not _year_conflict(b_year, ex["birth_years"], b_date)

    # Priority 1: Official number + name
    if cand_official:
        for ex in name_matches:
            if not _birth_conflict(ex) and not _death_conflict(ex) and (cand_official & ex.get("official_numbers", set())):
                return ex["id"], "official_number_and_name", "matched"

    # Priority 2: Existing source ID + name (checking birth-year and death-date/year compatibility)
    if cand_sources:
        tol_yr = 2 if candidate.get("birth_approx") else 0
        for ex in name_matches:
            if _birth_conflict(ex) or _death_conflict(ex):
                continue
            if b_year is not None and ex["birth_years"] and not any(abs(b_year - y) <= tol_yr for y in ex["birth_years"]):
                continue
            if b_date is None and _year_conflict(d_year, ex["death_years"]):
                continue
            if cand_sources & ex.get("source_keys", set()):
                return ex["id"], "existing_source_id", "matched"

    # Priority 3a: Exact birth date + name (when death dates and years do not conflict)
    if b_date and len(b_date) == 10:
        for ex in name_matches:
            if b_date in ex["birth_dates"] and not _death_conflicts_with_birth_match(ex):
                return ex["id"], "exact_birth_date_and_name", "matched"

    # Priority 3b: Exact death date + name
    if d_date and len(d_date) == 10:
        for ex in name_matches:
            if d_date in ex["death_dates"] and _birth_allows_death_match(ex):
                return ex["id"], "exact_death_date_and_name", "matched"

    # Priority 4: Birth/death year + municipality + name
    def _place_compatible(ex: Dict[str, Any]) -> bool:
        ex_places = ex.get("places") or set()
        ex_codes = ex.get("muni_codes") or set()
        if cand_muni_codes and ex_codes and bool(cand_muni_codes & ex_codes):
            return True
        if cand_places and ex_places and bool(cand_places & ex_places):
            return True
        if (not cand_places and not cand_muni_codes) or (not ex_places and not ex_codes):
            return True
        return False

    if b_year is not None:
        tol = 1 if candidate.get("birth_approx") else 0
        for ex in name_matches:
            if _birth_conflict(ex) or _death_conflict(ex) or _death_conflicts_with_birth_match(ex):
                continue
            if ex["birth_years"] and any(abs(b_year - y) <= tol for y in ex["birth_years"]) and _place_compatible(ex):
                return ex["id"], "birth_year_municipality_and_name", "matched"

    if d_year is not None:
        for ex in name_matches:
            if not _birth_allows_death_match(ex) or _death_conflict(ex):
                continue
            if d_year in ex["death_years"] and _place_compatible(ex):
                return ex["id"], "death_year_municipality_and_name", "matched"

    # Priority 5 (third group 'maybe'): Undated candidate with same name in the same municipality
    if b_date is None and b_year is None and d_date is None and d_year is None:
        for ex in name_matches:
            ex_places = ex.get("places") or set()
            ex_codes = ex.get("muni_codes") or set()
            same_muni = bool(
                (cand_muni_codes and ex_codes and (cand_muni_codes & ex_codes))
                or (cand_places and ex_places and (cand_places & ex_places))
            )
            if same_muni:
                ok, _reason = _lifespan_allows_undated(
                    ex["birth_dates"],
                    ex["birth_years"],
                    ex["death_years"],
                    candidate.get("sources") or [],
                )
                if ok:
                    return ex["id"], "undated_same_name_and_municipality", "maybe"
    return None


def _build_date_dict(
    date_from: Any,
    date_to: Any = None,
    *,
    approx: bool = False,
) -> Optional[Dict[str, Any]]:
    """Build a canonical engine date object accepted by `validate_record_bundle`."""
    p = parse_iso_date(date_from)
    p_to = parse_iso_date(date_to)
    if p is None:
        if p_to is not None:
            return {"precision": "unknown", "year_end": p_to[0]}
        return None
    y, mo, dy = p
    if mo is not None and dy is not None:
        d: Dict[str, Any] = {
            "iso": f"{y:04d}-{mo:02d}-{dy:02d}",
            "year": y,
            "month": mo,
            "day": dy,
            "precision": "exact",
        }
    elif mo is not None:
        d = {
            "iso": f"{y:04d}-{mo:02d}",
            "year": y,
            "month": mo,
            "precision": "month",
        }
    else:
        d = {
            "iso": f"{y:04d}",
            "year": y,
            "precision": "approx" if approx else "year",
        }
    if p_to is not None and p_to[0] >= y:
        d["year_end"] = p_to[0]
    return d


def _safe_id(prefix: str, raw: str, seen: Set[str]) -> str:
    base = ascii_id(f"{prefix}{raw}")
    if not base:
        base = f"{prefix}{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:10]}"
    cand = base
    n = 2
    while cand in seen:
        cand = f"{base}_{n}"
        n += 1
    seen.add(cand)
    return cand


def _build_batch_and_org_refs(
    new_candidates: Sequence[Dict[str, Any]],
    matched_candidates: Sequence[Dict[str, Any]],
    *,
    country: str,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Build valid per-person `engine batch` steps and Phase 3 `org_refs.json`."""
    cc = country.upper()
    vol_defs = CZ_VOLUMES if cc == "CZ" else FR_VOLUMES
    steps: List[Dict[str, Any]] = []
    org_refs: Dict[str, Dict[str, Any]] = {}
    used_volumes: Set[str] = set()
    seen_rids: Set[str] = set()
    seen_eids: Set[str] = set()
    seen_pids: Set[str] = set()

    # Only upsert volumes actually referenced by emitted new_candidates steps
    for cand in new_candidates:
        for e in cand.get("sources") or []:
            ds = str(e.get("dataset") or "")
            if ds in vol_defs and ds not in used_volumes:
                used_volumes.add(ds)
                vd = vol_defs[ds]
                vol_entry: Dict[str, Any] = {
                    "id": vd["id"],
                    "archive": vd["archive"],
                    "portal": vd["portal"],
                    "title": vd["title"],
                    "url": vd["url"],
                    "kind": "database",
                }
                if vd.get("private"):
                    vol_entry["private"] = True
                steps.append({
                    "op": "registry upsert",
                    "kind": "volumes",
                    "id": vd["id"],
                    "entry": vol_entry,
                })

    for cand in new_candidates:
        prefix = "Iod_cz_" if cc == "CZ" else "od_fr_"
        pid = _safe_id(prefix, str(cand["person_key"]), seen_pids)
        note = (
            "Náhodný nález z českých otevřených dat (vztah k naší rodině nedoložen)."
            if cc == "CZ"
            else "Mention issue de données publiques (aucun lien de parenté établi)."
        )
        sex = cand.get("sex") if cand.get("sex") in ("M", "F", "U") else "U"
        full_name = " ".join(p for p in (cand["given_name"], cand["surname"]) if p).strip()

        for idx, e in enumerate(cand.get("sources") or [], 1):
            rid = _safe_id("rec_", str(e["source_id"]), seen_rids)
            eid = _safe_id("ev_", str(e["source_id"]), seen_eids)
            ev_kind = str(e.get("event_kind") or "other")
            rec_date = _build_date_dict(e.get("record_date"))
            ev_date = _build_date_dict(e.get("date_from") or e.get("record_date"), e.get("date_to"))
            conf = str(e.get("confidence") or "prob")

            rec_obj: Dict[str, Any] = {
                "id": rid,
                "volume_id": e["volume_id"],
                "kind": ev_kind,
                "title": e["title"],
                "summary": e["summary"],
                "url": e.get("url") or "",
                "private": bool(e.get("private")),
            }
            if rec_date:
                rec_obj["date"] = rec_date
            if e.get("is_sole_trader"):
                st_extra: Dict[str, Any] = {
                    "sole_trader": True,
                    "kind": "entrepreneur_individuel" if cc == "FR" else "sole_trader",
                    "source_dataset": e.get("dataset"),
                }
                if e.get("siren"):
                    st_extra["siren"] = e["siren"]
                if e.get("ico"):
                    st_extra["ico"] = e["ico"]
                if e.get("activity"):
                    act_s = str(e["activity"]).strip()
                    if re.fullmatch(r"\d{2}\.?\d{2}[A-Za-z]?", act_s):
                        st_extra["ape_code"] = act_s
                    else:
                        st_extra["trade"] = act_s
                if e.get("date_from"):
                    st_extra["from"] = e["date_from"]
                if e.get("date_to"):
                    st_extra["to"] = e["date_to"]
                rec_obj["extra"] = st_extra

            ev_obj: Dict[str, Any] = {
                "id": eid,
                "kind": ev_kind,
                "status": "accepted",
                "detail": e.get("summary") or "",
                "participants": [{"person_id": pid, "role": "principal"}],
                "evidence": [{"record_id": rid, "confidence": conf}],
            }
            if ev_date:
                ev_obj["date"] = ev_date

            events: List[Dict[str, Any]] = [ev_obj]
            if idx == 1 and ev_kind != "birth":
                b_raw = cand.get("birth_date") or (
                    str(cand["birth_year"]) if cand.get("birth_year") is not None else None
                )
                b_date_obj = _build_date_dict(b_raw, approx=bool(cand.get("birth_approx")))
                if b_date_obj:
                    birth_ev: Dict[str, Any] = {
                        "id": _safe_id("ev_birth_", pid, seen_eids),
                        "kind": "birth",
                        "status": "accepted",
                        "date": b_date_obj,
                        "participants": [{"person_id": pid, "role": "principal"}],
                        "evidence": [{"record_id": rid, "confidence": conf}],
                    }
                    if rec_date:
                        birth_ev["date_mismatch_note"] = (
                            "Birth date stated in a later public register record."
                        )
                    events.append(birth_ev)

            bundle: Dict[str, Any] = {
                "record": rec_obj,
                "events": events,
            }
            if idx == 1:
                bundle["new_persons"] = [{
                    "id": pid,
                    "given_name": cand["given_name"],
                    "surname": cand["surname"],
                    "full_name": full_name,
                    "sex": sex,
                    "living_override": bool(cand["is_living"]),
                    "notes": note,
                }]

            steps.append({
                "op": "record apply",
                "bundle": bundle,
            })

            has_org_ref = (
                bool(e.get("ico"))
                or bool(e.get("siren"))
                or e.get("organization_kind") == "military_unit"
                or (
                    e.get("organization_kind") == "political_party"
                    and bool(e.get("organization_name"))
                )
                or (
                    e.get("organization_kind") == "municipality"
                    and bool(e.get("municipality_code"))
                    and bool(e.get("organization_name"))
                )
            )
            if not e.get("private") and has_org_ref:
                org_refs[rid] = {
                    "ico": e.get("ico"),
                    "siren": e.get("siren"),
                    "official_id": (
                        e.get("ico")
                        or e.get("siren")
                        or (
                            f"commune:{e['municipality_code']}"
                            if e.get("organization_kind") == "municipality" and e.get("municipality_code")
                            else e.get("organization_name")
                        )
                    ),
                    "official_name": e.get("organization_name"),
                    "kind": "sole_trader" if e.get("is_sole_trader") else (e.get("organization_kind") or "other"),
                    "seat_municipality": e.get("municipality") or "",
                    "municipality_code": e.get("municipality_code"),
                    "role": e.get("role") or "",
                    "from": e.get("date_from"),
                    "to": e.get("date_to"),
                    "source_dataset": e.get("dataset"),
                }

    return {"steps": steps}, org_refs


def open_data_status(country: str, *, data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Inspect local open-data cache and place-index availability without downloading."""
    cc = country.strip().upper()
    if cc == "CZ":
        default_dir = str(Path.home() / "data" / "czech-open-data")
        st = cz_cache_status(data_dir or default_dir)
    elif cc == "FR":
        default_dir = str(Path.home() / "data" / "french-open-data")
        st = fr_cache_status(data_dir or default_dir)
    else:
        raise ValueError(f"Unsupported open-data country '{country}' (supported: cz, fr)")
    prov = get_place_index_provider(cc)
    st["place_index"] = prov.status() if prov is not None else {"built": False}
    return st


def open_data_search(
    workspace_root: str,
    *,
    country: str,
    data_dir: str,
    surnames: Optional[Sequence[str]] = None,
    datasets: Optional[Sequence[str]] = None,
    include_sirene: bool = False,
    include_elus: bool = False,
    max_national_count: int = 800,
    max_radius_km: float = 80.0,
    common_radius_km: float = 15.0,
    core_lineages: bool = False,
    bulk_threshold: int = DEFAULT_BULK_THRESHOLD,
    confirm_bulk: bool = False,
    out_dir: Optional[str] = None,
    cog_index_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Run read-only open-data search, validation, clustering, dedup, and optional batch export."""
    cc = country.strip().upper()
    if cc not in ("CZ", "FR"):
        raise ValueError(f"Unsupported open-data country '{country}' (supported: cz, fr)")

    ws_surnames, stored_counts = _load_workspace_surnames(workspace_root, core_lineages=core_lineages)
    target_surnames = list(surnames) if surnames else ws_surnames
    ws_coords, ws_place_coords, _ws_place_ids = _load_workspace_places(workspace_root)
    existing_persons = _load_existing_persons(workspace_root, cc)
    place_provider = get_place_index_provider(cc)
    big_cities = CZ_BIG_CITIES if cc == "CZ" else FR_BIG_CITIES

    proj = read_json(os.path.join(workspace_root, "project.json"), {}) or {}
    presumed_dead = int((proj.get("living_policy") or {}).get("presumed_dead_after_years", 100))

    national_counts: Dict[str, int] = dict(stored_counts)
    with contextlib.ExitStack() as stack:
        if cc == "CZ":
            active_place_provider = place_provider if (place_provider and place_provider.is_built()) else None
            active_place_index = None
            raw_res = search_cz_open_data(
                data_dir,
                target_surnames,
                datasets=datasets or DEFAULT_CZ_DATASETS,
                place_provider=active_place_provider,
                place_index_path=active_place_index,
            )
            excluded_opposition = 0
            excluded_non_diffusible = 0
        else:
            for k, v in load_fr_surname_counts(data_dir, target_surnames).items():
                national_counts[k] = v
            cog_prov = FrCogProvider() if (cog_index_path or (place_provider and place_provider.is_built())) else None
            if cog_prov is not None and cog_prov.is_built(cog_index_path):
                stack.enter_context(cog_prov.session(cog_index_path))
            else:
                cog_prov = None
            raw_res = search_fr_open_data(
                data_dir,
                target_surnames,
                include_sirene=include_sirene,
                include_elus=include_elus,
                cog_provider=cog_prov,
                cog_index_path=cog_index_path,
            )
            excluded_opposition = raw_res.get("excluded_opposition", 0)
            excluded_non_diffusible = raw_res.get("excluded_non_diffusible", 0)
            active_place_provider = cog_prov
            active_place_index = cog_index_path

        raw_entries = raw_res["entries"]
        surname_classification = classify_surnames(
            target_surnames,
            raw_entries,
            country=cc,
            national_counts=national_counts,
            workspace_coords=ws_coords,
            workspace_place_coords=ws_place_coords,
            place_provider=active_place_provider,
            place_index_path=active_place_index,
            max_national_count=max_national_count,
            max_radius_km=max_radius_km,
        )

        # Filter entries for 'common' surnames: nationwide for small_local, common_radius_km around
        # non-big-city workspace places (excluding big cities) for common surnames.
        common_keys = {
            _surname_key(sn, cc)
            for sn, info in surname_classification.items()
            if info.get("classification") == "common"
        }
        filtered_entries: List[Dict[str, Any]] = []
        common_filtered_out = 0
        if common_keys and _ws_place_ids:
            non_big_ws_places = {k for k in _ws_place_ids.keys() if k not in big_cities}
            core_place_coords = [
                ll for nm, ll in ws_place_coords.items() if nm not in big_cities
            ]
            # Scope common-surname 15 km centers to that surname's own tree/lineage places when available
            # (falling back to all non-big-city workspace places when the surname has no own tree places).
            place_names_by_id: Dict[str, Set[str]] = defaultdict(set)
            for nm_f, pid_pl in _ws_place_ids.items():
                if nm_f not in big_cities:
                    place_names_by_id[pid_pl].add(nm_f)
            surname_places: Dict[str, Set[str]] = defaultdict(set)
            surnames_doc = read_json(str(Path(workspace_root) / "data" / "surnames.json"), {}) or {}
            for line in proj.get("lineages") or []:
                if not isinstance(line, dict):
                    continue
                origin = line.get("origin") if isinstance(line.get("origin"), dict) else {}
                orig_pids: List[str] = []
                if isinstance(origin.get("place_id"), str):
                    orig_pids.append(origin["place_id"])
                for op in origin.get("places") or []:
                    if isinstance(op, str):
                        orig_pids.append(op)
                if not orig_pids:
                    continue
                line_skeys: Set[str] = set()
                slug = str(line.get("slug") or "")
                sn_entry = surnames_doc.get(slug) if isinstance(surnames_doc, dict) else None
                for nm in (sn_entry.get("names") or []) if isinstance(sn_entry, dict) else []:
                    sk_l = _surname_key(str(nm), cc)
                    if sk_l:
                        line_skeys.add(sk_l)
                for fm in (line.get("forms") or []):
                    sk_l = _surname_key(str(fm), cc)
                    if sk_l:
                        line_skeys.add(sk_l)
                for sk_l in line_skeys:
                    for opid in orig_pids:
                        surname_places[sk_l].update(place_names_by_id.get(opid, set()))
            for ex in existing_persons:
                if str(ex.get("id") or "").startswith(("Iod_cz_", "od_")):
                    continue
                ex_non_big = {pl for pl in (ex.get("places") or set()) if pl not in big_cities}
                if not ex_non_big:
                    continue
                for sk_e in ex.get("surname_keys") or set():
                    surname_places[sk_e].update(ex_non_big)
            surname_coords: Dict[str, List[Tuple[float, float]]] = {}
            for sk_k, pl_set in surname_places.items():
                coords_k = [ws_place_coords[p] for p in pl_set if p in ws_place_coords]
                if coords_k:
                    surname_coords[sk_k] = coords_k

            entry_coord_cache: Dict[str, Optional[Tuple[float, float]]] = {}

            def _resolve_entry_coord(muni: str, code: Optional[str]) -> Optional[Tuple[float, float]]:
                ck = f"{code or ''}|{_fold_place(muni)}"
                if ck in entry_coord_cache:
                    return entry_coord_cache[ck]
                ll = ws_place_coords.get(_fold_place(muni))
                if ll is None and active_place_provider is not None:
                    cands = []
                    if code:
                        cands = active_place_provider.lookup_by_code(code, index_path=active_place_index)
                    if not cands and muni:
                        cands = active_place_provider.lookup_by_name(muni, index_path=active_place_index)
                    if len(cands) == 1 and (cands[0].lat != 0.0 or cands[0].lon != 0.0):
                        ll = (cands[0].lat, cands[0].lon)
                entry_coord_cache[ck] = ll
                return ll

            for e in raw_entries:
                sk = _surname_key(str(e.get("surname") or ""), cc)
                if sk in common_keys:
                    target_places = surname_places.get(sk) or non_big_ws_places
                    target_coords = surname_coords.get(sk) or core_place_coords
                    places_e: Set[str] = set()
                    for k in ("municipality", "birth_place", "death_place"):
                        places_e.update(_place_tokens(e.get(k)))
                    # Exclude big-city entries for common surnames
                    non_big_places_e = {p for p in places_e if p not in big_cities}
                    in_scope = bool(non_big_places_e & target_places)
                    if not in_scope and common_radius_km > 0 and target_coords:
                        for pk, ck_key in (
                            ("municipality", "municipality_code"),
                            ("birth_place", "birth_place_code"),
                            ("death_place", "death_place_code"),
                        ):
                            m_val = str(e.get(pk) or "").strip()
                            c_val = e.get(ck_key)
                            if m_val and _fold_place(m_val) in big_cities:
                                continue
                            if not m_val and not c_val:
                                continue
                            ll = _resolve_entry_coord(m_val, c_val)
                            if ll and any(
                                _haversine_km(ll[0], ll[1], wl[0], wl[1]) <= common_radius_km
                                for wl in target_coords
                            ):
                                in_scope = True
                                break
                    if not in_scope:
                        common_filtered_out += 1
                        continue
                filtered_entries.append(e)
        else:
            filtered_entries = list(raw_entries)

    clusters, blocked_merges = _cluster_entries(filtered_entries, cc)

    new_candidates: List[Dict[str, Any]] = []
    matched_existing: List[Dict[str, Any]] = []
    maybe_existing: List[Dict[str, Any]] = []
    rejected_candidates: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    org_to_persons: Dict[str, Set[str]] = defaultdict(set)
    org_names: Dict[str, str] = {}

    for cl in clusters:
        person_payload = {
            "person_key": cl["person_key"],
            "given_name": cl["given_name"],
            "surname": cl["surname"],
            "sex": cl["sex"],
            "birth_date": cl["birth_date"],
            "birth_year": cl["birth_year"],
            "birth_approx": cl["birth_approx"],
            "death_date": cl["death_date"],
            "death_year": cl["death_year"],
            "municipality": cl["municipality"],
            "municipality_code": cl["municipality_code"],
            "birth_place": cl["birth_place"],
            "birth_place_code": cl["birth_place_code"],
            "death_place": cl["death_place"],
            "death_place_code": cl["death_place_code"],
            "certainty": cl["certainty"],
            "confidence": "prob",
            "sources": cl["sources"],
        }
        person_payload["is_living"] = compute_default_living(
            person_payload, presumed_dead_after_years=presumed_dead,
        )
        vres = validate_open_data_person(
            person_payload, presumed_dead_after_years=presumed_dead,
        )
        for w in vres.warnings:
            warnings.append({"person_key": cl["person_key"], **w.to_dict()})

        if not vres.ok:
            rejected_candidates.append({
                "person_key": cl["person_key"],
                "name": f"{cl['given_name']} {cl['surname']}".strip(),
                "errors": [e.to_dict() for e in vres.errors],
                "rejected_entries": vres.rejected_entries,
            })
            continue

        person_payload["sources"] = vres.sanitized_entries
        if vres.rejected_entries:
            rejected_candidates.append({
                "person_key": cl["person_key"],
                "name": f"{cl['given_name']} {cl['surname']}".strip(),
                "partial": True,
                "rejected_entries": vres.rejected_entries,
            })

        ex_match = _match_existing_person(person_payload, existing_persons, cc)
        if ex_match is not None:
            ex_id, basis, bucket = ex_match
            person_payload["existing_person_id"] = ex_id
            entry_summary = {
                "existing_person_id": ex_id,
                "match_basis": basis,
                "person_key": cl["person_key"],
                "name": f"{cl['given_name']} {cl['surname']}".strip(),
                "municipality": cl["municipality"],
                "source_count": len(vres.sanitized_entries),
                "sources": vres.sanitized_entries,
            }
            if bucket == "maybe":
                maybe_existing.append(entry_summary)
                person_ref = f"maybe:{cl['person_key']}"
            else:
                matched_existing.append(entry_summary)
                person_ref = ex_id
        else:
            new_candidates.append(person_payload)
            person_ref = f"new:{cl['person_key']}"

        for e in vres.sanitized_entries:
            if e.get("is_sole_trader") or e.get("private"):
                continue
            oid_key = e.get("ico") or e.get("siren") or (
                _fold(e.get("organization_name")) if e.get("organization_kind") == "military_unit" else ""
            )
            if oid_key and e.get("organization_name"):
                org_to_persons[oid_key].add(person_ref)
                org_names[oid_key] = str(e["organization_name"])

    shared_org_hints = [
        {
            "org_key": ok,
            "organization_name": org_names[ok],
            "people_count": len(pids),
            "persons": sorted(pids),
            "note": "Research clue only; shared organisation does not prove family kinship.",
        }
        for ok, pids in sorted(org_to_persons.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if len(pids) >= 2
    ]

    report: Dict[str, Any] = {
        "dry_run": out_dir is None,
        "country": cc,
        "data_dir": str(Path(data_dir).expanduser().resolve()),
        "surnames_queried": target_surnames,
        "core_lineages": bool(core_lineages),
        "common_radius_km": common_radius_km,
        "surname_classification": surname_classification,
        "datasets_searched": raw_res["datasets_searched"],
        "datasets_missing": raw_res["datasets_missing"],
        "counts_by_dataset": raw_res["counts_by_dataset"],
        "raw_entries_count": len(raw_entries),
        "common_surname_filtered_out": common_filtered_out,
        "clusters_count": len(clusters),
        "matched_existing_count": len(matched_existing),
        "maybe_existing_count": len(maybe_existing),
        "new_candidates_count": len(new_candidates),
        "rejected_count": len(rejected_candidates),
        "blocked_undated_merges": blocked_merges,
        "excluded_opposition": excluded_opposition,
        "excluded_non_diffusible": excluded_non_diffusible,
        "warnings_count": len(warnings),
        "warnings": warnings[:100],
        "shared_organization_hints": shared_org_hints,
        "matched_existing": [
            {k: v for k, v in m.items() if k != "sources"} for m in matched_existing
        ],
        "maybe_existing": [
            {k: v for k, v in m.items() if k != "sources"} for m in maybe_existing
        ],
        "new_candidates": new_candidates,
        "rejected": rejected_candidates,
    }

    if out_dir is not None:
        check_bulk_threshold(
            len(new_candidates), confirm_bulk=confirm_bulk, threshold=bulk_threshold,
        )
        out_path = Path(out_dir).expanduser().resolve()
        out_path.mkdir(parents=True, exist_ok=True)
        batch_doc, org_refs = _build_batch_and_org_refs(new_candidates, matched_existing, country=cc)
        (out_path / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_path / "batch.json").write_text(json.dumps(batch_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_path / "org_refs.json").write_text(json.dumps(org_refs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["emitted_files"] = {
            "report": str(out_path / "report.json"),
            "batch": str(out_path / "batch.json"),
            "org_refs": str(out_path / "org_refs.json"),
            "batch_steps": len(batch_doc["steps"]),
            "org_refs_count": len(org_refs),
        }

    return report
