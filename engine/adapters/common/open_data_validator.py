"""Built-in privacy, opt-out, field-allowlist, and age/date sanity validator for open data.

Every candidate person and source entry produced by country open-data adapters
passes through this validator before a report or import batch is emitted.
"""
from __future__ import annotations

import datetime
import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ...core.organizations import is_modern_official_role, sensitive_organization_category

ALLOWED_OPEN_DATA_CONFIDENCES = frozenset({"prob", "fam", "mh", "unk"})
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

DEFAULT_BULK_THRESHOLD = 25
DEFAULT_PRESUMED_DEAD_YEARS = 100
DEFAULT_ADULT_AGE = 18

ALLOWED_PERSON_FIELDS = frozenset({
    "person_key",
    "given_name",
    "surname",
    "maiden_surname",
    "sex",
    "birth_date",
    "birth_year",
    "birth_approx",
    "death_date",
    "death_year",
    "municipality",
    "municipality_code",
    "birth_place",
    "birth_place_code",
    "death_place",
    "death_place_code",
    "is_living",
    "confidence",
    "certainty",
    "existing_person_id",
    "sources",
    "notes",
})

ALLOWED_ENTRY_FIELDS = frozenset({
    "dataset",
    "source_id",
    "volume_id",
    "title",
    "summary",
    "record_date",
    "date_from",
    "date_to",
    "url",
    "municipality",
    "municipality_code",
    "role",
    "activity",
    "event_kind",
    "organization_name",
    "organization_kind",
    "ico",
    "siren",
    "is_sole_trader",
    "is_adult_role",
    "statut_diffusion",
    "insee_opposition",
    "private",
    "confidence",
    "birth_date",
    "birth_year",
    "birth_approx",
    "death_date",
    "death_year",
    "birth_place",
    "birth_place_code",
    "death_place",
    "death_place_code",
    "given_name",
    "surname",
    "maiden_surname",
    "sex",
})

FORBIDDEN_FIELD_KEYS = frozenset({
    # Political affiliation
    "party",
    "party_name",
    "political_party",
    "parti",
    "nuance",
    "nuance_politique",
    "pstrana",
    "nstrana",
    "vstrana",
    "strana",
    "estrana",
    "kstrana",
    "ostrana",
    # Money, finance, insolvency, donations
    "amount",
    "castka",
    "donation",
    "donation_amount",
    "capital",
    "revenue",
    "turnover",
    "debt",
    "insolvency",
    "insolvence",
    "exekuce",
    "konkurs",
    "bankruptcy",
    "financials",
    "hodnota",
    "vklad",
    # Home / street residential addresses
    "street",
    "ulice",
    "house_number",
    "cislo_popisne",
    "cislo_orientacni",
    "home_address",
    "residential_address",
    "bydliste_ulice",
    "adresa_ulice",
    "adresa",
    "numero_voie",
    "libelle_voie",
    "numerovoieetablissement",
    "libellevoieetablissement",
    # Open data never invents kinship
    "relationships",
    "parents",
    "children",
    "spouses",
})

_ADULT_ROLE_RE = re.compile(
    r"\b(?:candidate|kandid[aá]t\w*|candidat\w*|donor|d[aá]rce|donateur\w*|"
    r"sole\s+trader|trader|[zž]ivnostn[ií]k\w*|osv[cč]|entrepreneur\w*|podnikatel\w*|"
    r"director|managing\s+director|officer|president|chairman|chairperson|treasurer|trustee|"
    r"partner|founder|jednatel\w*|p[rř]edsed\w*|m[ií]stop[rř]edsed\w*|prokurist\w*|"
    r"spole[cč]n[ií]k\w*|statut[aá]r\w*|revizor\w*|dozor[cč][ií]|spr[aá]vn[ií]\s+rad\w*|"
    r"p[rř]edstavenstv\w*|v[yý]bor\w*|g[eé]rant\w*|pr[eé]sident\w*|administrateur\w*|"
    r"directeur\w*|associ[eé]\w*|maire|adjoint|conseiller\w*|d[eé]put[eé]\w*|s[eé]nateur\w*|"
    r"poslanec|poslankyn\w*|sen[aá]tor\w*|zastupitel\w*|starost\w*)\b",
    re.I,
)

_ISO_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


class BulkImportBlockedError(ValueError):
    """Raised when an open-data batch exceeds the bulk threshold without explicit confirmation."""


@dataclass
class ValidationIssue:
    code: str
    message: str
    severity: str = "error"  # "error" or "warning"
    source_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"code": self.code, "severity": self.severity, "message": self.message}
        if self.source_id:
            out["source_id"] = self.source_id
        return out


@dataclass
class ValidationResult:
    ok: bool
    errors: List[ValidationIssue] = field(default_factory=list)
    warnings: List[ValidationIssue] = field(default_factory=list)
    sanitized_entries: List[Dict[str, Any]] = field(default_factory=list)
    rejected_entries: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "accepted_count": len(self.sanitized_entries),
            "rejected_count": len(self.rejected_entries),
        }


def parse_iso_date(val: Any) -> Optional[Tuple[int, Optional[int], Optional[int]]]:
    """Parse ``YYYY``, ``YYYY-MM``, or ``YYYY-MM-DD`` and validate calendar dates."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return (val, None, None) if 1000 <= val <= 2100 else None
    s = str(val).strip()
    if not s:
        return None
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
    return y, mo, dy


def is_filler_birth_date(birth_date: Any) -> bool:
    """Return True when birth_date is an exact YYYY-01-01 date (possible placeholder/filler)."""
    parsed = parse_iso_date(birth_date)
    return bool(parsed and parsed[1] == 1 and parsed[2] == 1)


def is_adult_role_entry(entry: Dict[str, Any]) -> bool:
    """Return True if an entry represents an adult-only official/commercial/civic role."""
    if entry.get("is_adult_role") is True:
        return True
    if entry.get("is_adult_role") is False:
        return False
    if entry.get("is_sole_trader"):
        return True
    ds = str(entry.get("dataset") or "").strip().lower()
    if ds in ("justice", "volby", "psp", "udhpsh", "res", "ares", "sirene", "rne_elus"):
        return True
    role_text = " ".join(str(entry.get(k) or "") for k in ("role", "activity", "title")).strip()
    if role_text and _ADULT_ROLE_RE.search(role_text):
        return True
    org_kind = str(entry.get("organization_kind") or "").strip().lower()
    if org_kind and is_modern_official_role(org_kind, str(entry.get("role") or "")):
        return True
    return False


def _compare_birth_and_record(
    birth_date: Any,
    birth_year: Any,
    record_date: Any,
) -> Tuple[Optional[bool], Optional[int]]:
    """Return ``(birth_on_or_after_record, age_years_at_record)``."""
    b_parts = parse_iso_date(birth_date)
    if b_parts is None and birth_year is not None and not isinstance(birth_year, bool):
        try:
            by = int(birth_year)
            if 1000 <= by <= 2100:
                b_parts = (by, None, None)
        except (TypeError, ValueError):
            b_parts = None
    r_parts = parse_iso_date(record_date)
    if b_parts is None or r_parts is None:
        return None, None

    by, bm, bd = b_parts
    ry, rm, rd = r_parts
    if bm and bd and rm and rd:
        b_dt = datetime.date(by, bm, bd)
        r_dt = datetime.date(ry, rm, rd)
        if b_dt >= r_dt:
            return True, 0
        age = ry - by - (1 if (rm, rd) < (bm, bd) else 0)
        return False, age

    if by > ry:
        return True, 0
    if bm and rm:
        if by == ry and bm > rm:
            return True, 0
        if by == ry and bm == rm:
            return (True, 0) if (bd and rd and bd >= rd) else (False, 0)
        age = ry - by - (1 if rm < bm else 0)
        return False, age
    if by == ry:
        # Year-only record in birth year (e.g. infant death 1990 for birth 1990-01-10):
        # valid non-adult event (age 0), still rejected by age < 18 on adult roles.
        return False, 0
    return False, ry - by


def check_entry_age_and_dates(
    birth_date: Any,
    birth_year: Any,
    entry: Dict[str, Any],
    *,
    adult_age: int = DEFAULT_ADULT_AGE,
) -> Tuple[List[ValidationIssue], List[ValidationIssue]]:
    """Validate birth date against record/from dates for one entry."""
    errors: List[ValidationIssue] = []
    warnings: List[ValidationIssue] = []
    sid = str(entry.get("source_id") or "") or None
    adult = is_adult_role_entry(entry)

    if is_filler_birth_date(birth_date):
        warnings.append(ValidationIssue(
            code="possible_filler_birth_date",
            severity="warning",
            message=f"Exact 01-01 birth date ({birth_date}) may be a placeholder/filler value.",
            source_id=sid,
        ))

    check_dates: List[Tuple[str, Any]] = []
    for key in ("date_from", "record_date"):
        val = entry.get(key)
        if val is not None and str(val).strip():
            check_dates.append((key, val))

    for label, rec_val in check_dates:
        after, age = _compare_birth_and_record(birth_date, birth_year, rec_val)
        if after is True:
            errors.append(ValidationIssue(
                code="birth_on_or_after_record",
                severity="error",
                message=f"Birth ({birth_date or birth_year}) is on or after {label} ({rec_val}).",
                source_id=sid,
            ))
            break
        if adult and age is not None and age < adult_age:
            errors.append(ValidationIssue(
                code="under_18_adult_role",
                severity="error",
                message=f"Person is age {age} (< {adult_age}) at adult-role {label} ({rec_val}).",
                source_id=sid,
            ))
            break

    return errors, warnings


def can_merge_undated_candidate(
    dated_birth_date: Any,
    dated_birth_year: Any,
    undated_entries: Sequence[Dict[str, Any]],
    *,
    adult_age: int = DEFAULT_ADULT_AGE,
) -> Tuple[bool, Optional[str]]:
    """Return ``(allowed, reason)`` for merging an undated same-municipality candidate onto a dated person.

    Blocks the merge if any attached entry would put birth >= record date or make
    the merged person younger than ``adult_age`` at any adult-role record date.
    """
    for entry in undated_entries:
        errs, _ = check_entry_age_and_dates(
            dated_birth_date, dated_birth_year, entry, adult_age=adult_age,
        )
        if errs:
            return False, errs[0].code
    return True, None


def compute_default_living(
    person: Dict[str, Any],
    *,
    current_year: Optional[int] = None,
    presumed_dead_after_years: int = DEFAULT_PRESUMED_DEAD_YEARS,
) -> bool:
    """Default open-data persons to living unless death is recorded or birth is beyond cutoff."""
    if person.get("death_date") or person.get("death_year"):
        return False
    now_y = current_year if current_year is not None else datetime.date.today().year
    by = person.get("birth_year")
    if by is None and person.get("birth_date"):
        parsed = parse_iso_date(person.get("birth_date"))
        if parsed:
            by = parsed[0]
    if isinstance(by, int) and not isinstance(by, bool):
        if by <= now_y - presumed_dead_after_years:
            return False
    return True


def check_forbidden_keys(obj: Dict[str, Any], allowed: frozenset[str], label: str) -> List[ValidationIssue]:
    """Reject forbidden privacy keys and unknown non-allowlisted keys."""
    issues: List[ValidationIssue] = []
    for key, val in obj.items():
        kl = str(key).strip().lower()
        if kl in FORBIDDEN_FIELD_KEYS:
            if val not in (None, "", [], {}):
                issues.append(ValidationIssue(
                    code="forbidden_field",
                    severity="error",
                    message=f"{label} contains forbidden privacy field '{key}'.",
                ))
            continue
        if key not in allowed:
            issues.append(ValidationIssue(
                code="disallowed_field",
                severity="error",
                message=f"{label} contains non-allowlisted field '{key}'.",
            ))
    return issues


def validate_open_data_entry(
    entry: Dict[str, Any],
    *,
    is_living: bool = True,
    birth_date: Any = None,
    birth_year: Any = None,
    adult_age: int = DEFAULT_ADULT_AGE,
) -> Tuple[bool, List[ValidationIssue], List[ValidationIssue]]:
    """Validate a single open-data source entry against privacy, opt-out, and age rules."""
    errors: List[ValidationIssue] = []
    warnings: List[ValidationIssue] = []
    sid = str(entry.get("source_id") or "") or None

    errors.extend(check_forbidden_keys(entry, ALLOWED_ENTRY_FIELDS, f"entry {sid or ''}"))

    # Mandatory opt-outs
    if entry.get("insee_opposition") is True:
        errors.append(ValidationIssue(
            code="insee_opposition_excluded",
            severity="error",
            message="Excluded by INSEE death opposition list.",
            source_id=sid,
        ))
    ds_low = str(entry.get("dataset") or "").strip().lower()
    statut = entry.get("statut_diffusion")
    if ds_low == "sirene":
        if str(statut or "").strip().upper() != "O":
            errors.append(ValidationIssue(
                code="sirene_non_diffusible",
                severity="error",
                message=f"Excluded Sirene entry with statutDiffusion={statut!r} (must be 'O').",
                source_id=sid,
            ))
    elif statut is not None and str(statut).strip() != "" and str(statut).strip().upper() != "O":
        errors.append(ValidationIssue(
            code="sirene_non_diffusible",
            severity="error",
            message=f"Excluded entry with statutDiffusion={statut!r} (must be 'O').",
            source_id=sid,
        ))

    # Strict URL scheme validation (http/https only, no whitespace/control chars)
    raw_url = entry.get("url")
    if raw_url not in (None, ""):
        if not isinstance(raw_url, str) or any(ch.isspace() for ch in raw_url) or _CONTROL_CHAR_RE.search(raw_url):
            errors.append(ValidationIssue(
                code="invalid_url",
                severity="error",
                message="Entry URL must be a string without whitespace or control characters.",
                source_id=sid,
            ))
        else:
            parsed_u = urllib.parse.urlsplit(raw_url)
            if parsed_u.scheme.lower() not in ("http", "https") or not parsed_u.netloc:
                errors.append(ValidationIssue(
                    code="invalid_url",
                    severity="error",
                    message=f"Entry URL must use http:// or https:// with a host (got {parsed_u.scheme!r}).",
                    source_id=sid,
                ))

    # Confidence cap: open data is never 'doc' and must be a known engine confidence value
    conf = str(entry.get("confidence") or "prob").strip().lower()
    if conf == "doc":
        errors.append(ValidationIssue(
            code="confidence_exceeds_prob",
            severity="error",
            message="Open-data entries must not claim 'doc' confidence (max 'prob').",
            source_id=sid,
        ))
    elif conf not in ALLOWED_OPEN_DATA_CONFIDENCES:
        errors.append(ValidationIssue(
            code="invalid_confidence",
            severity="error",
            message=f"Unknown confidence value {conf!r} (expected one of {sorted(ALLOWED_OPEN_DATA_CONFIDENCES)}).",
            source_id=sid,
        ))

    # Sensitive organisation guard for living persons (and political parties for everyone)
    org_name = str(entry.get("organization_name") or "").strip()
    org_kind = str(entry.get("organization_kind") or "").strip()
    if org_name or org_kind:
        cat = sensitive_organization_category(org_name, str(entry.get("activity") or ""), org_kind)
        if cat == "political_party":
            errors.append(ValidationIssue(
                code="forbidden_political_party",
                severity="error",
                message="Political party entries are not permitted.",
                source_id=sid,
            ))
        elif cat is not None and is_living and not entry.get("private"):
            errors.append(ValidationIssue(
                code="sensitive_living_organization",
                severity="error",
                message=f"Living person cannot link to sensitive ({cat}) organisation.",
                source_id=sid,
            ))

    # Age & date checks
    b_date = birth_date if birth_date is not None else entry.get("birth_date")
    b_year = birth_year if birth_year is not None else entry.get("birth_year")
    age_errs, age_warns = check_entry_age_and_dates(b_date, b_year, entry, adult_age=adult_age)
    errors.extend(age_errs)
    warnings.extend(age_warns)

    return len(errors) == 0, errors, warnings


def validate_open_data_person(
    person: Dict[str, Any],
    *,
    current_year: Optional[int] = None,
    presumed_dead_after_years: int = DEFAULT_PRESUMED_DEAD_YEARS,
    adult_age: int = DEFAULT_ADULT_AGE,
) -> ValidationResult:
    """Validate and sanitize a candidate person plus all attached open-data entries."""
    errors: List[ValidationIssue] = []
    warnings: List[ValidationIssue] = []

    errors.extend(check_forbidden_keys(person, ALLOWED_PERSON_FIELDS, "person"))

    if str(person.get("confidence") or "prob").strip().lower() == "doc":
        errors.append(ValidationIssue(
            code="confidence_exceeds_prob",
            severity="error",
            message="Open-data candidate confidence must be capped at 'prob'.",
        ))

    is_living = person.get("is_living")
    if not isinstance(is_living, bool):
        is_living = compute_default_living(
            person,
            current_year=current_year,
            presumed_dead_after_years=presumed_dead_after_years,
        )

    b_date = person.get("birth_date")
    b_year = person.get("birth_year")
    if is_filler_birth_date(b_date):
        warnings.append(ValidationIssue(
            code="possible_filler_birth_date",
            severity="warning",
            message=f"Exact 01-01 birth date ({b_date}) may be a placeholder/filler value.",
        ))

    accepted: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    seen_filler = bool(warnings)
    for raw_entry in person.get("sources") or []:
        if not isinstance(raw_entry, dict):
            continue
        ok, e_errs, e_warns = validate_open_data_entry(
            raw_entry,
            is_living=is_living,
            birth_date=b_date,
            birth_year=b_year,
            adult_age=adult_age,
        )
        for w in e_warns:
            if w.code == "possible_filler_birth_date" and seen_filler:
                continue
            warnings.append(w)
            if w.code == "possible_filler_birth_date":
                seen_filler = True
        if ok:
            clean = {k: v for k, v in raw_entry.items() if k in ALLOWED_ENTRY_FIELDS}
            cur_conf = str(clean.get("confidence") or "prob").strip().lower()
            clean["confidence"] = cur_conf if cur_conf in ALLOWED_OPEN_DATA_CONFIDENCES else "prob"
            accepted.append(clean)
        else:
            rejected.append({
                "source_id": raw_entry.get("source_id"),
                "dataset": raw_entry.get("dataset"),
                "reasons": [e.code for e in e_errs],
                "messages": [e.message for e in e_errs],
            })

    person_ok = len(errors) == 0 and len(accepted) > 0
    return ValidationResult(
        ok=person_ok,
        errors=errors,
        warnings=warnings,
        sanitized_entries=accepted,
        rejected_entries=rejected,
    )


def check_bulk_threshold(
    person_count: int,
    *,
    confirm_bulk: bool = False,
    threshold: int = DEFAULT_BULK_THRESHOLD,
) -> None:
    """Refuse to emit a bulk import batch exceeding ``threshold`` persons without ``--confirm-bulk``."""
    if person_count > threshold and not confirm_bulk:
        raise BulkImportBlockedError(
            f"Refusing to emit batch for {person_count} new persons (threshold is {threshold}). "
            f"Inspect the report first and pass --confirm-bulk to allow bulk emission."
        )
