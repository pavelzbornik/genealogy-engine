"""Calendar conversion and multi-locale historical date parsing.

Supports:
- Gregorian ISO, Czech ("12. 3. 1873", "24. dubna 1861"), German, French, and GEDCOM ("12 MAR 1873", "ABT 1830", "BEF 1785") dates.
- French Republican Calendar (1 Vendemiaire An I = 1792-09-22 through 10 Nivose An XIV = 1805-12-31, plus Romme rule for An XV+).
"""
from __future__ import annotations

import datetime
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

# Exact historical start dates (1 Vendemiaire) for Republican Years I..XIV
REPUBLICAN_YEAR_START: Dict[int, datetime.date] = {
    1: datetime.date(1792, 9, 22),
    2: datetime.date(1793, 9, 22),
    3: datetime.date(1794, 9, 22),   # leap (366 days)
    4: datetime.date(1795, 9, 23),
    5: datetime.date(1796, 9, 22),
    6: datetime.date(1797, 9, 22),
    7: datetime.date(1798, 9, 22),   # leap (366 days)
    8: datetime.date(1799, 9, 23),
    9: datetime.date(1800, 9, 23),
    10: datetime.date(1801, 9, 23),
    11: datetime.date(1802, 9, 23),  # leap (366 days)
    12: datetime.date(1803, 9, 24),
    13: datetime.date(1804, 9, 23),
    14: datetime.date(1805, 9, 23),
}

REPUBLICAN_MONTHS: Dict[str, int] = {
    "vendemiaire": 1, "brumaire": 2, "frimaire": 3,
    "nivose": 4, "pluviose": 5, "ventose": 6,
    "germinal": 7, "floreal": 8, "prairial": 9,
    "messidor": 10, "thermidor": 11, "fructidor": 12,
    "sansculottide": 13, "sansculottides": 13, "complementaire": 13, "complementaires": 13,
}

ROMAN_MAP: Dict[str, int] = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7,
    "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12, "XIII": 13, "XIV": 14,
    "XV": 15, "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20,
}

MONTH_NAMES: Dict[str, int] = {
    # GEDCOM / English
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    # Czech (folded ASCII)
    "leden": 1, "ledna": 1, "unor": 2, "unora": 2, "brezen": 3, "brezna": 3,
    "duben": 4, "dubna": 4, "kveten": 5, "kvetna": 5, "cerven": 6, "cervna": 6,
    "cervenec": 7, "cervence": 7, "srpen": 8, "srpna": 8, "zari": 9,
    "rijen": 10, "rijna": 10, "listopad": 11, "listopadu": 11, "prosinec": 12, "prosince": 12,
    # French (folded ASCII)
    "janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12,
    # German (folded ASCII)
    "januar": 1, "janner": 1, "februar": 2, "marz": 3, "juni": 6,
    "juli": 7, "oktober": 10, "dezember": 12,
}


def fold_ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()


def _is_republican_leap(year: int) -> bool:
    if year in (3, 7, 11):
        return True
    if year <= 14:
        return False
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def republican_to_gregorian(year: int, month: int, day: int) -> datetime.date:
    """Convert French Republican (year, month 1..13, day) to Gregorian datetime.date."""
    if year < 1:
        raise ValueError(f"Invalid Republican year: {year}")
    if month < 1 or month > 13:
        raise ValueError(f"Invalid Republican month: {month}")
    max_day = (6 if _is_republican_leap(year) else 5) if month == 13 else 30
    if day < 1 or day > max_day:
        raise ValueError(f"Invalid Republican day {day} for month {month}, year {year}")

    if year in REPUBLICAN_YEAR_START:
        start = REPUBLICAN_YEAR_START[year]
    else:
        # Extrapolate from An XIV using Romme leap rule
        start = REPUBLICAN_YEAR_START[14]
        for y in range(14, year):
            start += datetime.timedelta(days=366 if _is_republican_leap(y) else 365)
    offset = (month - 1) * 30 + (day - 1)
    return start + datetime.timedelta(days=offset)


def gregorian_to_republican(d: datetime.date) -> Optional[Tuple[int, int, int]]:
    """Convert a Gregorian date within 1792-09-22 .. 1805-12-31 to (an, month, day)."""
    if d < datetime.date(1792, 9, 22) or d > datetime.date(1805, 12, 31):
        return None
    for y in range(14, 0, -1):
        start = REPUBLICAN_YEAR_START[y]
        if d >= start:
            delta = (d - start).days
            month = delta // 30 + 1
            day = delta % 30 + 1
            return (y, month, day)
    return None


_REP_RE = re.compile(
    r"^\s*(?:le\s+)?(\d{1,2})(?:er|e)?\s+([a-z]+)(?:\s+(?:de\s+l['’])?|\s+)(?:an\s+)?([ivx]+|\d{1,2})\s*$",
    re.I,
)
_ISO_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")
_DMY_NUM_RE = re.compile(r"^(\d{1,2})\.\s*(?:\(\?\)\s*)?(\d{1,2})\.\s*(?:\(\?\)\s*)?(\d{4})\b")
_MY_NUM_RE = re.compile(r"^(\d{1,2})[/.]\s*(\d{4})\b")
_DMY_WORD_RE = re.compile(r"^(\d{1,2})(?:\.|er|st|nd|rd|th|ten|te)?\s+(?:of\s+|de\s+)?([a-z]+)\.?\s+(\d{4})\b")
_MY_WORD_RE = re.compile(r"^([a-z]+)\.?\s+(\d{4})\b")
_BET_RE = re.compile(r"^(?:bet|between|mezi|entre|zwischen|from|od|de|von)\b\.?\s+.*?(\d{4})"
                     r"(?:\s+(?:and|a|et|und|to|do|bis)\s+|\s*-\s*).*?(\d{4})\b", re.I)
_RANGE_RE = re.compile(r"^(\d{4})\s*-\s*(\d{4})\b")
_YEAR_RE = re.compile(r"\b(1[4-9]\d{2}|20\d{2})\b")


def gedcom_text_calendar(text: str) -> Optional[str]:
    """Keep Julian dates and dual years as text before the ordinary parser takes a year."""
    if "@#DJULIAN@" in text.upper():
        return "julian"
    if re.search(r"\b\d{3,4}\s*/\s*(?:\d{2}|\d{4})\b(?!\s*/)", text):
        return "gregorian"
    return None


# Words in front of a date, folded: Czech, French, English, German and GEDCOM.
_DATE_WORDS: Dict[str, str] = {word: precision for precision, words in {
    "approx": "abt about approx approximately around c ca cca circa cirka zirka cal calculated est estimated int "
              "perhaps maybe possibly probably "
              "asi kol kolem okolo priblizne zhruba mozna snad pravdepodobne "
              "alentours autour env environ environs vers peut-etre probablement "
              "etwa gegen um ungefahr vielleicht vermutlich wahrscheinlich",
    "before": "bef before prior until till to pred do av avant jusque jusqu vor bis",
    "after": "aft after since from po od ap apres depuis nach seit",
}.items() for word in words.split()}
# Words that say nothing about precision: "v roce 1716", "en l'an 1716", "im Jahre 1716".
_DATE_FILLERS = frozenset("in on of the year v ve dne r rok roce roku rokem lety letech en le la l an annee du de d aux "
                          "im am den dem der jahr jahre anno".split())
_RANGE_WORDS = frozenset("bet between mezi entre zwischen von and a et und".split())
_LEAD_WORD_RE = re.compile(r"(peut-etre|[^\W\d_]+)(?:\.\s*|\s+|'|(?=\d))")
# Letters that belong to the number in front of them ("1er", "2nd", "5ten") are no words.
_WORD_RE = re.compile(r"(?<=\d)(?:er|e|st|nd|rd|th|ten|te)\b|(peut-etre|[^\W\d_]+)")


# Every precision a stored date can have, and the words older bundles used for one of them.
PRECISIONS = ("exact", "month", "year", "approx", "before", "after", "range", "unknown")
OLD_PRECISIONS = {"about": "approx", "circa": "approx"}


def read_precision(value: Any) -> Any:
    """The precision a stored date means. A word that is not in the list stays as it is; `check` reports it."""
    return OLD_PRECISIONS.get(value, value) if isinstance(value, str) and value else "unknown"


def _fold_date(text: str) -> str:
    """Folded text that keeps letters outside ASCII, so a word in another script still counts as a word."""
    text = re.sub(r"[≈~±]", " ca ", text).replace("’", "'")
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    return "".join(c for c in unicodedata.normalize("NFKD", text) if c.isascii() or c.isalpha()).lower()


def _read_date(text: Optional[str]) -> Tuple[Dict[str, Any], List[str]]:
    """The date in a text as far as it can be read, and the folded words that were not understood."""
    raw = (text or "").strip()
    empty: Dict[str, Any] = {
        "iso": None, "year": None, "month": None, "day": None,
        "precision": "unknown", "orig_calendar": "gregorian", "orig_text": raw,
    }
    if not raw:
        return empty, []

    folded = _fold_date(raw).lstrip(" ([")

    # Qualifiers and fillers in front of the date. A second bound ("after before") is not understood.
    body, bound, about = folded, None, False
    while True:
        m = _LEAD_WORD_RE.match(body)
        meaning = _DATE_WORDS.get(m.group(1)) if m else None
        if not m or (meaning is None and m.group(1) not in _DATE_FILLERS):
            break
        if meaning == "approx":
            about = True
        elif meaning:
            if bound not in (None, meaning):
                break
            bound = meaning
        body = body[m.end():].strip()

    between = _BET_RE.match(folded)
    known = set(MONTH_NAMES) | {"of", "de"} | {w for w, meaning in _DATE_WORDS.items() if meaning == "approx"}
    if between:
        known |= set(_DATE_WORDS) | _DATE_FILLERS | _RANGE_WORDS
    words = [m.group(1) for m in _WORD_RE.finditer(folded if between else body) if m.group(1)]
    about = about or any(_DATE_WORDS.get(w) == "approx" for w in words)
    qualifier = bound or ("approx" if about else None)

    # French Republican calendar (e.g. "14 Nivose An VII", "9 thermidor an II")
    m = _REP_RE.match(body)
    if m:
        day_n = int(m.group(1))
        mon_name = m.group(2).lower()
        yr_tok = m.group(3).upper()
        mon_n = REPUBLICAN_MONTHS.get(mon_name)
        yr_n = ROMAN_MAP.get(yr_tok) if yr_tok in ROMAN_MAP else (int(yr_tok) if yr_tok.isdigit() else None)
        if mon_n and yr_n:
            g = republican_to_gregorian(yr_n, mon_n, day_n)
            return {
                "iso": g.isoformat(),
                "year": g.year,
                "month": g.month,
                "day": g.day,
                "precision": qualifier or "exact",
                "orig_calendar": "republican",
                "orig_text": raw,
            }, []

    return _read_gregorian(raw, body, between, qualifier) or empty, [w for w in words if w not in known]


def parse_date(text: Optional[str]) -> Dict[str, Any]:
    """Parse free-form historical date into canonical structured date dict.

    Returns dict with keys:
      iso, year, month, day, precision, orig_calendar, orig_text, year_end (for ranges)

    A text with a word that is not understood never gives a firm date: its precision is "approx".
    Commands that store what a user typed refuse such a text instead (`date_text_error`).
    """
    date, unknown = _read_date(text)
    if unknown and date["precision"] in ("exact", "month", "year"):
        date["precision"] = "approx"
    return date


def date_text_error(text: str) -> Optional[str]:
    """Why a date text can't be stored: it has words that are not understood. None when it can."""
    unknown = _read_date(text)[1]
    if not unknown:
        return None
    named = [w for w in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text)) if _fold_date(w) in unknown]
    return (f"Unrecognized date \"{text}\". The engine doesn't know "
            + ", ".join(f'"{w}"' for w in dict.fromkeys(named or unknown))
            + ". Write 1716, 4. 1716, May 1716, 5 May 1716 or 1716-05-05. In front of it you can put about, before, after, "
              "between ... and; asi, před, po, mezi ... a; vers, avant, après, entre ... et; "
              "um, vor, nach, zwischen ... und. Leave the date out when it is not known.")


def _read_gregorian(raw: str, body: str, between: Optional["re.Match[str]"],
                    qualifier: Optional[str]) -> Optional[Dict[str, Any]]:
    uncertain = "?" in raw

    # Range ("BET 1620 AND 1630", "1620-1630")
    m = between or _RANGE_RE.match(body)
    if m:
        y1, y2 = int(m.group(1)), int(m.group(2))
        return {
            "iso": f"{y1:04d}",
            "year": y1,
            "year_end": y2,
            "month": None,
            "day": None,
            "precision": "range",
            "orig_calendar": "gregorian",
            "orig_text": raw,
        }

    # ISO YYYY-MM-DD / YYYY-MM / YYYY
    m = _ISO_RE.match(body)
    if m:
        y = int(m.group(1))
        mo = int(m.group(2)) if m.group(2) else None
        da = int(m.group(3)) if m.group(3) else None
        prec = qualifier or ("approx" if uncertain else ("exact" if da else ("month" if mo else "year")))
        iso = f"{y:04d}-{mo:02d}-{da:02d}" if (mo and da) else (f"{y:04d}-{mo:02d}" if mo else f"{y:04d}")
        return {
            "iso": iso, "year": y, "month": mo, "day": da,
            "precision": prec, "orig_calendar": "gregorian", "orig_text": raw,
        }

    # Numeric D. M. YYYY
    m = _DMY_NUM_RE.match(body)
    if m:
        da, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            d = datetime.date(y, mo, da)
            prec = qualifier or ("approx" if uncertain else "exact")
            return {
                "iso": d.isoformat(), "year": y, "month": mo, "day": da,
                "precision": prec, "orig_calendar": "gregorian", "orig_text": raw,
            }
        except ValueError:
            pass

    # Word month: "12 MAR 1873", "24. dubna 1861", "14 avril 1789"
    m = _DMY_WORD_RE.match(body)
    if m and m.group(2) in MONTH_NAMES:
        da, mo, y = int(m.group(1)), MONTH_NAMES[m.group(2)], int(m.group(3))
        try:
            d = datetime.date(y, mo, da)
            prec = qualifier or ("approx" if uncertain else "exact")
            return {
                "iso": d.isoformat(), "year": y, "month": mo, "day": da,
                "precision": prec, "orig_calendar": "gregorian", "orig_text": raw,
            }
        except ValueError:
            pass

    # Month + Year ("1. 1779", "MAR 1873", "dubna 1861")
    m = _MY_NUM_RE.match(body)
    if m and 1 <= int(m.group(1)) <= 12:
        mo, y = int(m.group(1)), int(m.group(2))
        prec = qualifier or ("approx" if uncertain else "month")
        return {
            "iso": f"{y:04d}-{mo:02d}", "year": y, "month": mo, "day": None,
            "precision": prec, "orig_calendar": "gregorian", "orig_text": raw,
        }
    m = _MY_WORD_RE.match(body)
    if m and m.group(1) in MONTH_NAMES:
        mo, y = MONTH_NAMES[m.group(1)], int(m.group(2))
        prec = qualifier or ("approx" if uncertain else "month")
        return {
            "iso": f"{y:04d}-{mo:02d}", "year": y, "month": mo, "day": None,
            "precision": prec, "orig_calendar": "gregorian", "orig_text": raw,
        }

    # Year fallback
    m = _YEAR_RE.search(body)
    if m:
        y = int(m.group(1))
        prec = qualifier or ("approx" if uncertain else "year")
        return {
            "iso": f"{y:04d}", "year": y, "month": None, "day": None,
            "precision": prec, "orig_calendar": "gregorian", "orig_text": raw,
        }

    return None


def to_ordinal_date(date_obj: Optional[Dict[str, Any]]) -> Optional[datetime.date]:
    """Return datetime.date if date_obj has exact year/month/day, else None."""
    if not date_obj:
        return None
    y, m, d = date_obj.get("year"), date_obj.get("month"), date_obj.get("day")
    if y and m and d:
        try:
            return datetime.date(int(y), int(m), int(d))
        except ValueError:
            return None
    return None


_BAPTISED_RE = re.compile(r"pokrt|krest|krt[eě]n|bapt|getauft|tauf|christen", re.I)
# A "birth / baptism" day pair at the head of a register entry: "Februarii 6. / 7.", "20/21. Julii".
_DAY_PAIR_RE = re.compile(r"(?<![\d/.])(\d{1,2})\.?\s*/\s*(\d{1,2})\.(?!\d)")
# The pair counts only in a column that also names a month or a birth/baptism label, so a house
# number ("č. 6/7."), a page reference or a fraction elsewhere in the entry is not read as one.
_PAIR_CONTEXT_RE = re.compile(
    r"januar|februar|febr|martii|marz|marec|march|april|aprilis|maj|mai\b|juni|juli|august|septem|octob|oktob|"
    r"novem|decem|dezem|[789x]bris|10bris|leden|ledna|unor|unora|brez|duben|dubna|kveten|kvetna|"
    r"c[z]?er[vw]en|c[z]?er[vw]na|c[z]?er[vw]ence|srpen|srpna|zari|rijen|rijna|listopad|prosin|"
    r"naroz|krest|krtu|krten|pokrt|datum|nat\.|bapt|geburt|taufe|"
    # Full month names the date parser knows ("Jänner", "avril"); three-letter ones would match "Jan".
    + r"\b(?:" + "|".join(sorted((m for m in MONTH_NAMES if len(m) > 3), key=len, reverse=True)) + r")"
)
_PAIR_NOT_AFTER_RE = re.compile(r"(?:\bc\.|\bn\.|\bno\.?|\bnro\.?|\bcis\.?|\bstr\.|\bfol\.|\d)\s*$")


def baptism_date_from_birth_pair(date_iso: Optional[str], date_text: str = "", transcription: str = "") -> Optional[str]:
    """Return the baptism date when `date_iso` is the birth day of a born/baptised pair, else None.

    Registers often give the birth and baptism days together. The pair shows up either in the
    structured date text ("6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)") or as a day pair in the
    transcription ("Februarii 6. / 7.", "20/21. Julii"): the first day is the birth, the second the
    baptism, at most a week later.
    """
    if not date_iso or len(str(date_iso)) != 10:
        return None
    try:
        first = datetime.date.fromisoformat(str(date_iso))
    except ValueError:
        return None
    for part in re.split(r"[;,]", fold_ascii(date_text or "")):
        if _BAPTISED_RE.search(part):
            parsed, _ = _read_date(re.sub(r"\(.*?\)", "", part).strip())
            iso = parsed.get("iso")
            if parsed.get("precision") == "exact" and iso and iso != first.isoformat():
                try:
                    if 0 < (datetime.date.fromisoformat(iso) - first).days <= 7:
                        return iso
                except ValueError:
                    pass
            return None
    text = transcription or ""
    for m in _DAY_PAIR_RE.finditer(text):
        if int(m.group(1)) != first.day or re.match(r"\s*\d{4}\b", text[m.end():]):
            continue  # "25/2. 1922" is a day and a month
        start = max(text.rfind(sep, 0, m.start()) for sep in "|\n;") + 1
        ends = [i for i in (text.find(sep, m.end()) for sep in "|\n;") if i >= 0]
        cell = fold_ascii(text[start:min(ends) if ends else len(text)])
        before = fold_ascii(text[start:m.start()])
        if not _PAIR_CONTEXT_RE.search(cell) or _PAIR_NOT_AFTER_RE.search(before):
            continue
        for days in range(1, 8):
            later = first + datetime.timedelta(days=days)
            if later.day == int(m.group(2)):
                return later.isoformat()
    return None
