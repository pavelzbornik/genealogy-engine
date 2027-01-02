"""Clean-room read-only Czech open-data adapter (`justice`, `ares`, `volby`, `res`, `psp`, `udhpsh`).

Reads official Czech open-data extracts (DuckDB caches or plain JSONL/CSV fixtures)
without copying any external code. Strictly excludes financial amounts,
insolvency data, and residential street addresses, tags health, religion,
trade union, and political party entries for `living_policy.sensitive_organizations`,
and emits one plain-Czech record per person and source entry plus structured
organisation references for Phase 3 linking.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ...core.organizations import normalize_sensitive_category, sensitive_organization_category

CZ_BIG_CITIES = frozenset({"praha", "brno", "ostrava", "plzen"})

CZ_VOLUMES = {
    "justice": {
        "id": "od_cz_justice_2026",
        "archive": "Ministerstvo spravedlnosti ČR",
        "portal": "dataor.justice.cz",
        "title": "Veřejný rejstřík – otevřená data",
        "url": "https://dataor.justice.cz/",
    },
    "ares": {
        "id": "od_cz_ares_2026",
        "archive": "Ministerstvo financí ČR",
        "portal": "ares.gov.cz",
        "title": "Administrativní registr ekonomických subjektů",
        "url": "https://ares.gov.cz/",
    },
    "volby": {
        "id": "od_cz_volby_2026",
        "archive": "Český statistický úřad",
        "portal": "volby.cz",
        "title": "Otevřená data voleb – kandidátní listiny",
        "url": "https://www.volby.cz/opendata/opendata.htm",
    },
    "res": {
        "id": "od_cz_res_2026",
        "archive": "Český statistický úřad",
        "portal": "opendata.czso.cz",
        "title": "Registr ekonomických subjektů (RES)",
        "url": "https://www.czso.cz/csu/res/registr_ekonomickych_subjektu",
    },
    "psp": {
        "id": "od_cz_psp_2026",
        "archive": "Poslanecká sněmovna PČR",
        "portal": "psp.cz",
        "title": "Otevřená data PSP – osoby",
        "url": "https://www.psp.cz/sqw/hp.sqw?k=1300",
    },
    "udhpsh": {
        "id": "od_cz_udhpsh_2026",
        "archive": "Úřad pro dohled nad hospodařením politických stran a hnutí",
        "portal": "udh.gov.cz",
        "title": "Evidence dárců politických stran a hnutí (ÚDHPSH)",
        "url": "",
    },
}

DEFAULT_CZ_DATASETS = ("justice", "ares", "volby", "res", "psp", "udhpsh")

_CZ_SOLE_TRADER_LEGAL_RE = re.compile(r"fyzick[aá]\s+osoba|podnikaj[ií]c[ií]|živnost", re.I)
_CZ_SOLE_TRADER_CODES = frozenset({"101", "102", "105", "107", "108", "424"})
_CZ_FEMALE_SUFFIXES = ("ova", "ska", "cka")
_CZ_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


def fold_cz(text: Any) -> str:
    s = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip()


def surname_stem_cz(surname: str) -> str:
    """Fold Czech masculine/feminine surname variants to a common stem for lookup."""
    f = fold_cz(surname)
    f = re.sub(r"[^a-z0-9]", "", f)
    if len(f) > 4 and f.endswith("ova"):
        f = f[:-3]
    if len(f) > 4 and f.endswith("a") and f[:-1].endswith(("sk", "ck")):
        return f[:-1] + "y"
    if len(f) > 4 and f.endswith("ek"):
        return f[:-2] + "k"
    if len(f) > 3 and f.endswith("a"):
        return f[:-1]
    return f


def expand_cz_surname_variants(surnames: Iterable[str]) -> Set[str]:
    """Expand base Czech surnames to folded masculine and feminine spelling variants."""
    variants: Set[str] = set()
    for raw in surnames:
        f = re.sub(r"[^a-z0-9]", "", fold_cz(raw))
        if not f:
            continue
        variants.add(f)
        if f.endswith("ova") and len(f) > 4:
            stem = f[:-3]
            variants.add(stem)
        elif f.endswith("ek") and len(f) > 4:
            # e.g. Nováček -> Nováčková, Nováčeková
            variants.add(f[:-2] + "kova")
            variants.add(f + "ova")
        elif f.endswith(("sky", "cky")) and len(f) > 4:
            variants.add(f[:-1] + "a")
        elif f.endswith("a") and len(f) > 3:
            variants.add(f[:-1] + "ova")
            variants.add(f + "ova")
        else:
            variants.add(f + "ova")
    return variants


def _clean_date_iso(val: Any) -> Tuple[Optional[str], Optional[int]]:
    if val is None or isinstance(val, bool):
        return None, None
    if isinstance(val, (datetime.date, datetime.datetime)):
        d = val.date() if isinstance(val, datetime.datetime) else val
        if 1800 <= d.year <= 2100:
            return d.isoformat(), d.year
        return None, None
    s = str(val).strip()
    if not s:
        return None, None
    m = _CZ_DATE_RE.match(s[:10])
    if m:
        y = int(m.group(1))
        if 1800 <= y <= 2100:
            if m.group(2) and m.group(3):
                mo, dy = int(m.group(2)), int(m.group(3))
                try:
                    datetime.date(y, mo, dy)
                except ValueError:
                    return None, None
                return f"{y:04d}-{mo:02d}-{dy:02d}", y
            if m.group(2):
                mo = int(m.group(2))
                if not (1 <= mo <= 12):
                    return None, None
                return f"{y:04d}-{mo:02d}", y
            return f"{y:04d}", y
    return None, None


_CZ_POSTCODE_RE = re.compile(r"\b\d{3}\s?\d{2}\b")
_CZ_BIG_CITY_DISTRICT_RE = re.compile(
    r"^(Praha|Brno|Ostrava|Plze[ňn])(?:\s+(?:\d{1,2}|[IVX]+)(?:\s*[-–].*)?|\s*[-–]\s*(?!venkov\b)\S.*)$",
    re.I,
)
_CZ_BIG_CITY_CANON = {"praha": "Praha", "brno": "Brno", "ostrava": "Ostrava", "plzen": "Plzeň"}
_CZ_STREET_PART_RE = re.compile(
    r"(?:\bč\.?\s*[peo]\.?|\bul\.|\bnám\.|\btř\.|\d+[a-z]?/\d+|\b\d+[a-z]?\s*$)",
    re.I,
)
_CZ_TRAILING_HOUSE_RE = re.compile(r"\s+(?:č\.?\s*[peo]\.?\s*)?\d+[a-z]?(?:/\d+[a-z]?)?$", re.I)


def _normalize_muni_segment(seg: str) -> str:
    s = _CZ_POSTCODE_RE.sub("", seg)
    s = re.sub(r"\s+", " ", s).strip(" ,;.-")
    m = _CZ_BIG_CITY_DISTRICT_RE.match(s)
    if m:
        return _CZ_BIG_CITY_CANON.get(fold_cz(m.group(1)), m.group(1))
    return s


def _clean_municipality(raw: Any) -> str:
    """Keep municipality name only, stripping street/house fragments and postal codes."""
    if raw is None:
        return ""
    if isinstance(raw, dict):
        for k in ("obec", "nazev_obce", "mesto", "municipality"):
            if raw.get(k):
                return _clean_municipality(raw[k])
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    if s.startswith("{") and s.endswith("}"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return _clean_municipality(obj)
        except Exception:
            pass
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if not parts:
        return ""
    if len(parts) > 1:
        # Prefer segment carrying a Czech postal code (e.g. '110 00 Praha 1')
        for part in parts:
            if _CZ_POSTCODE_RE.search(part):
                cleaned = _normalize_muni_segment(part)
                if cleaned and not _CZ_STREET_PART_RE.search(cleaned):
                    return cleaned
        # Otherwise pick first segment that does not look like a street/house fragment
        for part in parts:
            cleaned = _normalize_muni_segment(part)
            if cleaned and (_CZ_BIG_CITY_DISTRICT_RE.match(part.strip()) or not _CZ_STREET_PART_RE.search(cleaned)):
                return cleaned
        return ""
    cleaned = _normalize_muni_segment(parts[0])
    if fold_cz(cleaned) in _CZ_BIG_CITY_CANON:
        return cleaned
    cleaned = _CZ_TRAILING_HOUSE_RE.sub("", cleaned).strip(" ,;.-")
    if not cleaned or _CZ_STREET_PART_RE.search(cleaned):
        return ""
    return cleaned


def _stable_cz_id(prefix: str, *parts: Any) -> str:
    key = "|".join(str(p or "").strip() for p in parts)
    return f"{prefix}_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:12]}"


_CZ_TITLE_RE = re.compile(
    r"(?<!\w)(?:Ing\.?\s*arch|Ing|Mgr|MgA|BcA?|MUDr|MDDr|MVDr|JUDr|PhDr|RNDr|PharmDr|ThDr|PaedDr|"
    r"ThLic|ThMgr|PhMr|RSDr|RCDr|Doc|Prof|Dr|DiS|Ph\.?\s*D|CSc|DrSc|MBA|MSc|BBA|LL\.?\s*M|"
    r"akad\.?\s*arch|akad|arch|dipl|pater|msgr|plk|pplk|mjr|kpt|por|npor|gen|brig|ml|st|jr|sr)(?:\.(?!\w)|\b)\,?\s*",
    re.I,
)


_CZ_LIST_PREFIX_RE = re.compile(r"^\s*\d+\s*\)\s*")


def _split_cz_name(full_name: str) -> Tuple[str, str]:
    """Split Czech 'Jméno Příjmení' or 'PŘÍJMENÍ Jméno' into (given_name, surname)."""
    raw_clean = _CZ_LIST_PREFIX_RE.sub("", str(full_name or ""))
    cleaned = _CZ_TITLE_RE.sub(" ", raw_clean).strip(" ,;")
    parts = [p.strip(",;") for p in re.split(r"\s+", cleaned) if p.strip(",;")]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return "", parts[0]
    # Handle ALL-CAPS surname first (e.g. 'NOVÁK Jan')
    if parts[0].isupper() and not parts[-1].isupper():
        return " ".join(parts[1:]), parts[0].title()
    return " ".join(parts[:-1]), parts[-1]


def _infer_sex(given: str, surname: str, hint: Any = None) -> str:
    h = str(hint or "").strip().upper()
    if h in ("M", "F"):
        return h
    if h in ("1", "MUŽ", "MUZ"):
        return "M"
    if h in ("2", "ŽENA", "ZENA"):
        return "F"
    sf = fold_cz(surname)
    if sf.endswith(_CZ_FEMALE_SUFFIXES):
        return "F"
    return "U"


def _format_cz_years(from_iso: Optional[str], to_iso: Optional[str]) -> str:
    fy = from_iso[:4] if from_iso and len(from_iso) >= 4 else ""
    ty = to_iso[:4] if to_iso and len(to_iso) >= 4 else ""
    if fy and ty:
        return fy if fy == ty else f"{fy}–{ty}"
    if fy:
        return f"od roku {fy}"
    if ty:
        return ty
    return ""


def _format_ico(val: Any) -> Optional[str]:
    digits = re.sub(r"[^0-9]", "", str(val or "").strip())
    if not digits or len(digits) > 8:
        return None
    return digits.zfill(8)


def _require_duckdb() -> Any:
    try:
        import duckdb  # type: ignore[import-not-found]
        return duckdb
    except ImportError as exc:
        raise RuntimeError(
            "Reading Czech open-data DuckDB caches requires optional package 'duckdb'. "
            "Install duckdb in your Python environment (core engine stays stdlib-only)."
        ) from exc


def cz_cache_status(data_dir: Path | str) -> Dict[str, Any]:
    """Inspect local Czech open-data cache availability without modifying anything."""
    base = Path(data_dir).expanduser().resolve()
    db_dir = base / "db" if (base / "db").is_dir() else base
    datasets: Dict[str, Any] = {}
    for ds in DEFAULT_CZ_DATASETS:
        duck = db_dir / f"od_{ds}.duckdb"
        jsonl = base / f"{ds}.jsonl"
        if duck.is_file():
            datasets[ds] = {"available": True, "format": "duckdb", "path": str(duck), "size_bytes": duck.stat().st_size}
        elif jsonl.is_file():
            datasets[ds] = {"available": True, "format": "jsonl", "path": str(jsonl), "size_bytes": jsonl.stat().st_size}
        else:
            datasets[ds] = {"available": False, "format": None, "path": str(duck)}
    try:
        import duckdb  # type: ignore[import-not-found]  # noqa: F401
        has_duckdb = True
    except ImportError:
        has_duckdb = False
    return {
        "country": "CZ",
        "data_dir": str(base),
        "duckdb_installed": has_duckdb,
        "datasets": datasets,
    }


def _match_surname_variants(surname: str, wanted_variants: Set[str]) -> bool:
    f = re.sub(r"[^a-z0-9]", "", fold_cz(surname))
    return bool(f and f in wanted_variants)


def _build_cz_entry(
    *,
    dataset: str,
    source_id: str,
    given_name: str,
    surname: str,
    sex: str,
    birth_date: Optional[str],
    birth_year: Optional[int],
    birth_approx: bool = False,
    death_date: Optional[str] = None,
    death_year: Optional[int] = None,
    municipality: str = "",
    municipality_code: Optional[str] = None,
    role: str = "",
    activity: str = "",
    event_kind: str = "membership",
    record_date: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    organization_name: Optional[str] = None,
    organization_kind: Optional[str] = None,
    ico: Optional[str] = None,
    is_sole_trader: bool = False,
    url: str = "",
    private: bool = False,
) -> Dict[str, Any]:
    """Emit one plain-Czech per-person record matching the approved per-person workspace layout."""
    full_name = " ".join(p for p in (given_name.strip(), surname.strip()) if p).strip()
    years_lbl = _format_cz_years(date_from or record_date, date_to)
    org_clean = str(organization_name or "").strip()

    # Tag sensitive categories (health, religion, union, party) rather than neutralizing:
    # site-level `living_policy.sensitive_organizations` decides display.
    if dataset == "udhpsh" and not organization_kind:
        organization_kind = "political_party"
    sens_cat = "party" if dataset == "udhpsh" else ""
    if not sens_cat and (org_clean or organization_kind):
        sens_cat = normalize_sensitive_category(
            sensitive_organization_category(org_clean, activity, str(organization_kind or ""))
        )
    if sens_cat == "party" and url and "or.justice.cz" in url.lower():
        url = ""
    # Fail closed if an UDHPSH donor row lacks a party name (no party org can be linked to govern visibility).
    if dataset == "udhpsh" and not org_clean:
        private = True

    if dataset == "udhpsh":
        role_txt = role or "dárce"
        if role_txt.strip().lower() == "donor":
            role_txt = "dárce"
        role = role_txt
        title = (
            f"{full_name}, {role_txt} – {org_clean}" + (f" ({years_lbl})" if years_lbl else "")
            if org_clean
            else (f"{full_name}, {role_txt}" + (f" ({years_lbl})" if years_lbl else ""))
        )
        summary = (
            f"Evidence dárců politických stran a hnutí (ÚDHPSH) uvádí osobu {full_name} jako dárce"
            + (f" subjektu {org_clean}" if org_clean else "")
            + (f" (obec {municipality})" if municipality else "")
            + (f" ({years_lbl})" if years_lbl else "")
            + "."
        )
    elif dataset == "volby":
        role_txt = role or "kandidát"
        title = ", ".join(p for p in (full_name, role_txt, municipality, years_lbl) if p)
        summary = (
            f"Kandidátní listina uvádí osobu {full_name}"
            + (f", {role_txt}" if role_txt else "")
            + (f", obec {municipality}" if municipality else "")
            + (f" ({years_lbl})" if years_lbl else "")
            + "."
        )
    elif dataset == "psp":
        role_txt = role or "poslanec"
        title = ", ".join(p for p in (full_name, role_txt, years_lbl) if p)
        summary = f"Parlamentní přehled uvádí osobu {full_name} ({role_txt}" + (f", {years_lbl}" if years_lbl else "") + ")."
    elif is_sole_trader:
        role_txt = role or "živnostník"
        title = ", ".join(p for p in (full_name, role_txt, municipality, years_lbl) if p)
        summary = (
            f"Registr ekonomických subjektů uvádí podnikání osoby {full_name}"
            + (f" ({activity})" if activity else "")
            + (f", obec {municipality}" if municipality else "")
            + (f", {years_lbl}" if years_lbl else "")
            + "."
        )
    else:
        role_txt = role or "člen orgánu"
        title = ", ".join(p for p in (full_name, role_txt, org_clean, municipality, years_lbl) if p)
        summary = (
            f"Veřejný rejstřík uvádí osobu {full_name}"
            + (f" v organizaci {org_clean}" if org_clean else "")
            + (f" (sídlo {municipality})" if municipality else "")
            + (f". Role: {role_txt}" if role_txt else "")
            + (f" ({years_lbl})" if years_lbl else "")
            + "."
        )

    entry: Dict[str, Any] = {
        "dataset": dataset,
        "source_id": source_id,
        "volume_id": CZ_VOLUMES.get(dataset, {}).get("id", f"od_cz_{dataset}_2026"),
        "title": title,
        "summary": summary,
        "record_date": record_date or date_from,
        "date_from": date_from,
        "date_to": date_to,
        "url": url,
        "municipality": municipality,
        "municipality_code": municipality_code,
        "role": role,
        "activity": activity,
        "event_kind": event_kind,
        "organization_name": org_clean or None,
        "organization_kind": organization_kind,
        "ico": ico,
        "is_sole_trader": bool(is_sole_trader),
        "is_adult_role": True,
        "private": bool(private),
        "confidence": "prob",
        "given_name": given_name.strip(),
        "surname": surname.strip(),
        "sex": sex,
        "birth_date": birth_date,
        "birth_year": birth_year,
        "birth_approx": bool(birth_approx),
        "death_date": death_date,
        "death_year": death_year,
    }
    if sens_cat:
        entry["sensitive_category"] = sens_cat
    return entry


def _read_jsonl_fixture(path: Path, dataset: str, wanted_variants: Set[str]) -> List[Dict[str, Any]]:
    """Read normalized or raw Czech JSONL fixture records for offline/stdlib testing."""
    out: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for idx, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            if not isinstance(raw, dict):
                continue
            given = str(raw.get("given_name") or "").strip()
            surname = str(raw.get("surname") or "").strip()
            if not surname and raw.get("jmeno_prijmeni"):
                given, surname = _split_cz_name(str(raw["jmeno_prijmeni"]))
            if not _match_surname_variants(surname, wanted_variants):
                continue
            b_iso, b_year = _clean_date_iso(raw.get("birth_date") or raw.get("datum_narozeni"))
            if b_year is None and raw.get("birth_year") is not None:
                try:
                    b_year = int(raw["birth_year"])
                except (TypeError, ValueError):
                    b_year = None
            d_iso, d_year = _clean_date_iso(raw.get("death_date") or raw.get("umrti"))
            rec_iso, _ = _clean_date_iso(raw.get("record_date") or raw.get("datum"))
            from_iso, _ = _clean_date_iso(raw.get("date_from") or raw.get("from") or raw.get("funkce_od") or raw.get("datum_vznik"))
            to_iso, _ = _clean_date_iso(raw.get("date_to") or raw.get("to") or raw.get("funkce_do") or raw.get("datum_zanik"))
            ico = _format_ico(raw.get("ico"))
            is_sole = bool(raw.get("is_sole_trader")) or (
                str(raw.get("pravni_forma") or "") in _CZ_SOLE_TRADER_CODES
                or bool(_CZ_SOLE_TRADER_LEGAL_RE.search(str(raw.get("organization_kind") or "")))
            )
            url = str(raw.get("url") or "").strip()
            raw_org_kind = str(raw.get("organization_kind") or "").strip()
            raw_org_name = None if is_sole else (str(raw.get("organization_name") or raw.get("nazev") or "").strip() or None)
            raw_activity = str(raw.get("activity") or "").strip()
            is_party_entry = (
                dataset == "udhpsh"
                or sensitive_organization_category(raw_org_name or "", raw_activity, raw_org_kind) == "political_party"
            )
            if not url and ico and not is_party_entry:
                if dataset == "res" and is_sole:
                    url = f"https://ares.gov.cz/ekonomicke-subjekty?ico={ico}"
                elif dataset in ("justice", "ares", "res"):
                    url = f"https://or.justice.cz/ias/ui/rejstrik-$firma?ico={ico}&jenPlatne=VSECHNY"
            default_ev_kind = "other" if dataset == "udhpsh" else "membership"
            out.append(_build_cz_entry(
                dataset=dataset,
                source_id=str(raw.get("source_id") or f"cz_{dataset}_{idx}"),
                given_name=given,
                surname=surname,
                sex=_infer_sex(given, surname, raw.get("sex")),
                birth_date=b_iso,
                birth_year=b_year,
                birth_approx=bool(raw.get("birth_approx")),
                death_date=d_iso,
                death_year=d_year,
                municipality=_clean_municipality(raw.get("municipality") or raw.get("obec")),
                municipality_code=str(raw.get("municipality_code") or "").strip() or None,
                role=str(raw.get("role") or raw.get("funkce") or "").strip(),
                activity=raw_activity,
                event_kind="occupation" if is_sole else str(raw.get("event_kind") or default_ev_kind),
                record_date=rec_iso,
                date_from=from_iso,
                date_to=to_iso,
                organization_name=raw_org_name,
                organization_kind=raw_org_kind or None,
                ico=ico,
                is_sole_trader=is_sole,
                url=url,
                private=bool(raw.get("private")),
            ))
    return out


def _search_cz_duckdb_justice(db_path: Path, wanted_variants: Set[str]) -> List[Dict[str, Any]]:
    duckdb = _require_duckdb()
    con = duckdb.connect(str(db_path), read_only=True)
    out: List[Dict[str, Any]] = []
    try:
        # Filter cleanly by folded surname token; never select insolvency/exekuce/street addresses
        like_clauses = " OR ".join("lower(strip_accents(coalesce(a.jmeno_prijmeni, ''))) LIKE ?" for _ in wanted_variants)
        params = [f"%{v}%" for v in sorted(wanted_variants)]
        sql = f"""
            SELECT a.ico, a.jmeno_prijmeni, a.datum_narozeni, a.funkce,
                   a.funkce_od, a.funkce_do, a.clenstvi_od, a.clenstvi_do,
                   a.datum_zapis, a.datum_vymaz, a.bydliste, a.adresa,
                   s.nazev AS org_name
            FROM justice.angazovane_osoby a
            LEFT JOIN (
                SELECT ico, MIN(nazev) AS nazev
                FROM justice.subjekty
                GROUP BY ico
            ) s ON s.ico = a.ico
            WHERE a.jmeno_prijmeni IS NOT NULL AND ({like_clauses})
            ORDER BY a.ico, a.jmeno_prijmeni, a.datum_narozeni, a.funkce, a.funkce_od, a.clenstvi_od, a.datum_zapis
        """
        for row in con.execute(sql, params).fetchall():
            ico_raw, jp, born, position, f_od, f_do, c_od, c_do, d_entered, d_deleted, residence, address, org_name = row
            given, surname = _split_cz_name(str(jp or ""))
            if not _match_surname_variants(surname, wanted_variants):
                continue
            ico = _format_ico(ico_raw)
            b_iso, b_year = _clean_date_iso(born)
            from_iso, _ = _clean_date_iso(f_od or c_od or d_entered)
            to_iso, _ = _clean_date_iso(f_do or c_do or d_deleted)
            rec_iso, _ = _clean_date_iso(d_entered or f_od or c_od)
            # Keep municipality name only (never street/house number); fall back from bydliste to adresa.obec
            muni = _clean_municipality(residence) or _clean_municipality(address)
            org_name_clean = str(org_name or "").strip() or None
            is_party = sensitive_organization_category(org_name_clean or "", "", "organizace") == "political_party"
            url = f"https://or.justice.cz/ias/ui/rejstrik-$firma?ico={ico}&jenPlatne=VSECHNY" if (ico and not is_party) else ""
            out.append(_build_cz_entry(
                dataset="justice",
                source_id=_stable_cz_id("cz_justice", ico, jp, b_iso, position, from_iso, to_iso, rec_iso),
                given_name=given,
                surname=surname,
                sex=_infer_sex(given, surname),
                birth_date=b_iso,
                birth_year=b_year,
                municipality=muni,
                role=str(position or "").strip(),
                event_kind="membership",
                record_date=rec_iso,
                date_from=from_iso,
                date_to=to_iso,
                organization_name=org_name_clean,
                organization_kind="political_party" if is_party else "organizace",
                ico=ico,
                is_sole_trader=False,
                url=url,
            ))
    finally:
        con.close()
    return out


def _resolve_cz_muni_code(
    code: Optional[str],
    place_provider: Any,
    place_index_path: Optional[str],
    cache: Dict[str, str],
) -> str:
    c = str(code or "").strip()
    if not c or place_provider is None:
        return ""
    if c in cache:
        return cache[c]
    name = ""
    try:
        cands = place_provider.lookup_by_code(c, index_path=place_index_path)
        if cands:
            name = str(cands[0].municipality_name or cands[0].name or "").strip()
    except Exception:
        name = ""
    cache[c] = name
    return name


def _resolve_cz_muni_name(
    raw_muni: str,
    place_provider: Any,
    place_index_path: Optional[str],
    cache: Dict[str, Tuple[Optional[str], str]],
) -> Tuple[Optional[str], str]:
    muni = _clean_municipality(raw_muni)
    if not muni or place_provider is None:
        return None, muni
    if muni in cache:
        return cache[muni]
    result: Tuple[Optional[str], str] = (None, muni)
    queries = [muni]
    stripped_paren = re.sub(r"\s*\([^)]*\)\s*$", "", muni).strip()
    if stripped_paren and stripped_paren != muni:
        queries.append(stripped_paren)
    try:
        for q in queries:
            cands = place_provider.lookup_by_name(q, index_path=place_index_path)
            if not cands:
                continue
            munis = {
                (str(c.municipality_code or "").strip() or None, str(c.municipality_name or "").strip())
                for c in cands
                if str(c.municipality_name or "").strip()
            }
            if len(munis) == 1:
                cand_code, cand_name = next(iter(munis))
                result = (cand_code, _clean_municipality(cand_name))
                break
    except Exception:
        result = (None, muni)
    cache[muni] = result
    return result


def _search_cz_duckdb_ares(
    db_path: Path,
    wanted_variants: Set[str],
    *,
    place_provider: Any = None,
    place_index_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    duckdb = _require_duckdb()
    con = duckdb.connect(str(db_path), read_only=True)
    out: List[Dict[str, Any]] = []
    muni_name_cache: Dict[str, Tuple[Optional[str], str]] = {}
    try:
        like_clauses = " OR ".join("lower(strip_accents(coalesce(f.prijmeni, ''))) LIKE ?" for _ in wanted_variants)
        params = [f"%{v}%" for v in sorted(wanted_variants)]
        sql = f"""
            SELECT f.ico, f.jmeno, f.prijmeni, f.nazev_funkce, f.nazev_organu,
                   f.datum_zapisu, f.datum_vymazu, f.bydliste, f.adresa,
                   c.obchodni_firma, c.sidlo
            FROM ares.fosoby f
            LEFT JOIN (
                SELECT ico, MIN(obchodni_firma) AS obchodni_firma, MIN(sidlo) AS sidlo
                FROM ares.firmy
                GROUP BY ico
            ) c ON c.ico = f.ico
            WHERE f.prijmeni IS NOT NULL AND ({like_clauses})
            ORDER BY f.ico, f.prijmeni, f.jmeno, f.nazev_funkce, f.datum_zapisu
        """
        for row in con.execute(sql, params).fetchall():
            ico_raw, first_name, last_name, position, body, d_entered, d_deleted, residence, address, org_name, seat = row
            first_clean = _CZ_TITLE_RE.sub(" ", _CZ_LIST_PREFIX_RE.sub("", str(first_name or ""))).strip(" ,;")
            last_clean = _CZ_TITLE_RE.sub(" ", _CZ_LIST_PREFIX_RE.sub("", str(last_name or ""))).strip(" ,;")
            if first_clean.isupper():
                first_clean = first_clean.title()
            if last_clean.isupper():
                last_clean = last_clean.title()
            if first_clean and last_clean:
                given, surname = first_clean, last_clean
            else:
                given, surname = _split_cz_name(f"{first_clean} {last_clean}".strip())
            if not given or not _match_surname_variants(surname, wanted_variants):
                continue
            ico = _format_ico(ico_raw)
            from_iso, _ = _clean_date_iso(d_entered)
            to_iso, _ = _clean_date_iso(d_deleted)
            raw_muni = _clean_municipality(residence) or _clean_municipality(address) or _clean_municipality(seat)
            mcode, muni = _resolve_cz_muni_name(raw_muni, place_provider, place_index_path, muni_name_cache)
            role_txt = str(position or body or "").strip() or "člen orgánu"
            org_name_clean = str(org_name or "").strip() or None
            is_party = sensitive_organization_category(org_name_clean or "", "", "organizace") == "political_party"
            url = f"https://or.justice.cz/ias/ui/rejstrik-$firma?ico={ico}&jenPlatne=VSECHNY" if (ico and not is_party) else ""
            out.append(_build_cz_entry(
                dataset="ares",
                source_id=_stable_cz_id("cz_ares", ico, given, surname, role_txt, from_iso, to_iso),
                given_name=given,
                surname=surname,
                sex=_infer_sex(given, surname),
                birth_date=None,
                birth_year=None,
                municipality=muni,
                municipality_code=mcode,
                role=role_txt,
                event_kind="membership",
                record_date=from_iso,
                date_from=from_iso,
                date_to=to_iso,
                organization_name=org_name_clean,
                organization_kind="political_party" if is_party else "organizace",
                ico=ico,
                url=url,
            ))
    finally:
        con.close()
    return out


def _search_cz_duckdb_volby(
    db_path: Path,
    wanted_variants: Set[str],
    *,
    place_provider: Any = None,
    place_index_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    duckdb = _require_duckdb()
    con = duckdb.connect(str(db_path), read_only=True)
    out: List[Dict[str, Any]] = []
    muni_cache: Dict[str, str] = {}
    tables = [
        ("komunalni_kandidati", "kandidát do zastupitelstva", "kodzastup"),
        ("kraje_kandidati", "kandidát do krajského zastupitelstva", "bydlistek"),
        ("psp_kandidati", "kandidát do Poslanecké sněmovny", "bydlistek"),
        ("senat_kandidati", "kandidát do Senátu", "bydlistek"),
        ("ep_kandidati", "kandidát do Evropského parlamentu", "bydlistek"),
    ]
    try:
        cols_by_tbl: Dict[str, Set[str]] = {}
        for tname, cname in con.execute(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='volby'"
        ).fetchall():
            cols_by_tbl.setdefault(tname, set()).add(cname)
        like_clauses = " OR ".join("lower(strip_accents(coalesce(jmeno_prijmeni, ''))) LIKE ?" for _ in wanted_variants)
        params = [f"%{v}%" for v in sorted(wanted_variants)]
        for tbl, role_lbl, code_col in tables:
            tcols = cols_by_tbl.get(tbl)
            if not tcols:
                continue
            code_expr = f"CAST({code_col} AS VARCHAR)" if code_col in tcols else "NULL"
            # Strictly omit party columns (pstrana, nstrana, vstrana, estrana, kstrana, ostrana)
            sql = f"""
                SELECT datum, jmeno_prijmeni, vek, povolani, bydlisten, {code_expr} AS muni_code
                FROM volby."{tbl}"
                WHERE jmeno_prijmeni IS NOT NULL AND ({like_clauses})
                ORDER BY datum, jmeno_prijmeni, vek, bydlisten, povolani
            """
            for row in con.execute(sql, params).fetchall():
                election_date, jp, age, occupation, residence, mcode_raw = row
                given, surname = _split_cz_name(str(jp or ""))
                if not _match_surname_variants(surname, wanted_variants):
                    continue
                rec_iso, rec_year = _clean_date_iso(election_date)
                b_year: Optional[int] = None
                if rec_year and age is not None:
                    try:
                        age_i = int(age)
                        if 18 <= age_i <= 110:
                            b_year = rec_year - age_i
                    except (TypeError, ValueError):
                        pass
                mcode = re.sub(r"[^0-9]", "", str(mcode_raw or "").strip()) or None
                # Resolve canonical municipality from kodzastup/bydlistek first (bydlisten often holds a sub-part name)
                resolved_muni = _resolve_cz_muni_code(mcode, place_provider, place_index_path, muni_cache) if mcode else ""
                muni = _clean_municipality(resolved_muni) if resolved_muni else _clean_municipality(residence)
                out.append(_build_cz_entry(
                    dataset="volby",
                    source_id=_stable_cz_id(f"cz_volby_{tbl}", rec_iso, jp, age, residence, mcode, occupation),
                    given_name=given,
                    surname=surname,
                    sex=_infer_sex(given, surname),
                    birth_date=None,
                    birth_year=b_year,
                    birth_approx=b_year is not None,
                    municipality=muni,
                    municipality_code=mcode,
                    role=role_lbl,
                    activity=str(occupation or "").strip(),
                    event_kind="membership",
                    record_date=rec_iso,
                    date_from=rec_iso,
                    date_to=rec_iso,
                    url="https://www.volby.cz/",
                ))
    finally:
        con.close()
    return out


def _search_cz_duckdb_res(
    db_path: Path,
    wanted_variants: Set[str],
    *,
    place_provider: Any = None,
    place_index_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    duckdb = _require_duckdb()
    con = duckdb.connect(str(db_path), read_only=True)
    out: List[Dict[str, Any]] = []
    muni_cache: Dict[str, str] = {}
    muni_name_cache: Dict[str, Tuple[Optional[str], str]] = {}
    try:
        like_clauses = " OR ".join("lower(strip_accents(coalesce(firma, ''))) LIKE ?" for _ in wanted_variants)
        params = [f"%{v}%" for v in sorted(wanted_variants)]
        sql = f"""
            SELECT ico, firma, pravni_forma, datum_vznik, datum_zanik, ic_zuj
            FROM res.subjekty
            WHERE (
                CAST(pravni_forma AS VARCHAR) IN ('101', '102', '105', '107', '108')
                OR lower(strip_accents(coalesce(CAST(pravni_forma AS VARCHAR), ''))) LIKE '%fyzicka osoba%'
                OR lower(strip_accents(coalesce(CAST(pravni_forma AS VARCHAR), ''))) LIKE '%podnikajici%'
            )
              AND firma IS NOT NULL AND ({like_clauses})
            ORDER BY ico, firma, datum_vznik
        """
        for row in con.execute(sql, params).fetchall():
            ico_raw, business_name, pforma, d_founded, d_dissolved, zuj_raw = row
            # The business name of a sole trader sometimes appends a profession after a comma (e.g. 'Bc. Jana Nováková, advokát')
            business_person = str(business_name or "").split(",", 1)[0].strip()
            given, surname = _split_cz_name(business_person)
            if not given or not _match_surname_variants(surname, wanted_variants):
                continue
            ico = _format_ico(ico_raw)
            from_iso, _ = _clean_date_iso(d_founded)
            to_iso, _ = _clean_date_iso(d_dissolved)
            zuj_code = str(zuj_raw or "").strip()
            if zuj_code and zuj_code.isdigit():
                mcode = zuj_code
                muni = _clean_municipality(_resolve_cz_muni_code(mcode, place_provider, place_index_path, muni_cache))
            else:
                mcode, muni = _resolve_cz_muni_name(zuj_code, place_provider, place_index_path, muni_name_cache)
            url = f"https://ares.gov.cz/ekonomicke-subjekty?ico={ico}" if ico else ""
            out.append(_build_cz_entry(
                dataset="res",
                source_id=f"cz_res_{ico}" if ico else _stable_cz_id("cz_res", business_name, from_iso, to_iso, zuj_raw),
                given_name=given,
                surname=surname,
                sex=_infer_sex(given, surname),
                birth_date=None,
                birth_year=None,
                municipality=muni,
                municipality_code=mcode,
                role="živnostník",
                event_kind="occupation",
                record_date=from_iso,
                date_from=from_iso,
                date_to=to_iso,
                ico=ico,
                is_sole_trader=True,
                url=url,
            ))
    finally:
        con.close()
    return out


def _search_cz_duckdb_psp(db_path: Path, wanted_variants: Set[str]) -> List[Dict[str, Any]]:
    duckdb = _require_duckdb()
    con = duckdb.connect(str(db_path), read_only=True)
    out: List[Dict[str, Any]] = []
    try:
        like_clauses = " OR ".join("lower(strip_accents(coalesce(jmeno_prijmeni, ''))) LIKE ?" for _ in wanted_variants)
        params = [f"%{v}%" for v in sorted(wanted_variants)]
        sql = f"""
            SELECT id_osoba, jmeno_prijmeni, narozeni, pohlavi, umrti
            FROM psp.poslanci_osoby
            WHERE jmeno_prijmeni IS NOT NULL AND ({like_clauses})
            ORDER BY id_osoba, jmeno_prijmeni
        """
        for row in con.execute(sql, params).fetchall():
            oid, jp, born, sex_raw, died = row
            given, surname = _split_cz_name(str(jp or ""))
            if not _match_surname_variants(surname, wanted_variants):
                continue
            b_iso, b_year = _clean_date_iso(born)
            d_iso, d_year = _clean_date_iso(died)
            url = f"https://www.psp.cz/sqw/detail.sqw?id={oid}" if oid else ""
            out.append(_build_cz_entry(
                dataset="psp",
                source_id=f"cz_psp_{oid}",
                given_name=given,
                surname=surname,
                sex=_infer_sex(given, surname, sex_raw),
                birth_date=b_iso,
                birth_year=b_year,
                death_date=d_iso,
                death_year=d_year,
                role="poslanec",
                event_kind="membership",
                url=url,
            ))
    finally:
        con.close()
    return out


def _search_cz_duckdb_udhpsh(db_path: Path, wanted_variants: Set[str]) -> List[Dict[str, Any]]:
    duckdb = _require_duckdb()
    con = duckdb.connect(str(db_path), read_only=True)
    out: List[Dict[str, Any]] = []
    try:
        # Strictly omit castka (money); party visibility is governed by living_policy.sensitive_organizations.party
        like_clauses = " OR ".join("lower(strip_accents(coalesce(jmeno_prijmeni, ''))) LIKE ?" for _ in wanted_variants)
        params = [f"%{v}%" for v in sorted(wanted_variants)]
        sql = f"""
            SELECT rok, ico_prijemce, nazev_prijemce, datum, jmeno_prijmeni, datum_narozeni, adresa_mesto
            FROM udhpsh.penizefo
            WHERE jmeno_prijmeni IS NOT NULL AND ({like_clauses})
            ORDER BY rok, datum, jmeno_prijmeni, datum_narozeni, adresa_mesto, ico_prijemce
        """
        for row in con.execute(sql, params).fetchall():
            year_raw, ico_raw, party_raw, donated_on, jp, born, town = row
            given, surname = _split_cz_name(str(jp or ""))
            if not _match_surname_variants(surname, wanted_variants):
                continue
            b_iso, b_year = _clean_date_iso(born)
            rec_iso, _ = _clean_date_iso(donated_on or (str(year_raw) if year_raw else None))
            ico_str = _format_ico(ico_raw)
            party_name = str(party_raw or "").strip() or None
            out.append(_build_cz_entry(
                dataset="udhpsh",
                source_id=_stable_cz_id("cz_udhpsh", year_raw, rec_iso, jp, b_iso, town, ico_str or party_name or ""),
                given_name=given,
                surname=surname,
                sex=_infer_sex(given, surname),
                birth_date=b_iso,
                birth_year=b_year,
                municipality=_clean_municipality(town),
                role="dárce",
                event_kind="other",
                record_date=rec_iso,
                date_from=rec_iso,
                organization_name=party_name,
                organization_kind="political_party",
                ico=ico_str,
                private=False,
            ))
    finally:
        con.close()
    return out


def search_cz_open_data(
    data_dir: Path | str,
    surnames: Iterable[str],
    *,
    datasets: Sequence[str] = DEFAULT_CZ_DATASETS,
    place_provider: Any = None,
    place_index_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Search local Czech open-data extracts read-only for ``surnames``."""
    allowed = set(DEFAULT_CZ_DATASETS)
    for ds in datasets:
        if ds not in allowed:
            raise ValueError(
                f"Unknown Czech open-data dataset {ds!r} (expected one of {', '.join(DEFAULT_CZ_DATASETS)})"
            )
    base = Path(data_dir).expanduser().resolve()
    db_dir = base / "db" if (base / "db").is_dir() else base
    wanted = expand_cz_surname_variants(surnames)
    if not wanted:
        return {"entries": [], "datasets_searched": [], "datasets_missing": list(datasets), "counts_by_dataset": {}}

    entries: List[Dict[str, Any]] = []
    searched: List[str] = []
    missing: List[str] = []
    counts: Dict[str, int] = {}

    for ds in datasets:
        jsonl = base / f"{ds}.jsonl"
        duck = db_dir / f"od_{ds}.duckdb"
        if jsonl.is_file():
            ds_hits = _read_jsonl_fixture(jsonl, ds, wanted)
            searched.append(ds)
            counts[ds] = len(ds_hits)
            entries.extend(ds_hits)
        elif duck.is_file():
            if ds == "justice":
                ds_hits = _search_cz_duckdb_justice(duck, wanted)
            elif ds == "ares":
                ds_hits = _search_cz_duckdb_ares(
                    duck, wanted, place_provider=place_provider, place_index_path=place_index_path,
                )
            elif ds == "volby":
                ds_hits = _search_cz_duckdb_volby(
                    duck, wanted, place_provider=place_provider, place_index_path=place_index_path,
                )
            elif ds == "res":
                ds_hits = _search_cz_duckdb_res(
                    duck, wanted, place_provider=place_provider, place_index_path=place_index_path,
                )
            elif ds == "psp":
                ds_hits = _search_cz_duckdb_psp(duck, wanted)
            else:
                ds_hits = _search_cz_duckdb_udhpsh(duck, wanted)
            searched.append(ds)
            counts[ds] = len(ds_hits)
            entries.extend(ds_hits)
        else:
            missing.append(ds)

    return {
        "entries": entries,
        "datasets_searched": searched,
        "datasets_missing": missing,
        "counts_by_dataset": counts,
    }
