"""Numbers written out in French, Czech, Latin, German and Italian registers, for ages up to 120."""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from .calendars import fold_ascii

MAX_NUMBER = 120

_UNITS = {
    # French
    "zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
    "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
    "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60, "septante": 70,
    "octante": 80, "huitante": 80, "nonante": 90, "cent": 100,
    # Older French spellings, including u for v in quatre uingt.
    "huict": 8, "neufs": 9, "uingt": 20, "uint": 20, "vingte": 20, "trante": 30, "quarente": 40, "soisante": 60,
    # Czech (accent-folded)
    "jeden": 1, "jedna": 1, "jedno": 1, "dva": 2, "dve": 2, "tri": 3, "ctyri": 4, "pet": 5, "sest": 6, "sedm": 7,
    "osm": 8, "devet": 9, "deset": 10, "jedenact": 11, "dvanact": 12, "trinact": 13, "ctrnact": 14, "patnact": 15,
    "sestnact": 16, "sedmnact": 17, "osmnact": 18, "devatenact": 19, "dvacet": 20, "tricet": 30, "ctyricet": 40,
    "padesat": 50, "sedesat": 60, "sedmdesat": 70, "osmdesat": 80, "devadesat": 90, "sto": 100,
    # Latin
    "unus": 1, "unius": 1, "duo": 2, "duorum": 2, "duae": 2, "tres": 3, "trium": 3, "quattuor": 4, "quatuor": 4,
    "quinque": 5, "sex": 6, "septem": 7, "octo": 8, "novem": 9, "decem": 10, "undecim": 11, "duodecim": 12,
    "tredecim": 13, "quattuordecim": 14, "quatuordecim": 14, "quindecim": 15, "sedecim": 16, "septendecim": 17,
    "viginti": 20, "triginta": 30, "quadraginta": 40, "quinquaginta": 50, "sexaginta": 60, "septuaginta": 70,
    "octoginta": 80, "nonaginta": 90, "centum": 100,
    # German (accent-folded, ß as ss)
    "ein": 1, "eins": 1, "eine": 1, "einem": 1, "zwei": 2, "drei": 3, "vier": 4, "funf": 5, "fuenf": 5, "sechs": 6,
    "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwolf": 12, "zwoelf": 12, "dreizehn": 13,
    "vierzehn": 14, "funfzehn": 15, "fuenfzehn": 15, "sechzehn": 16, "siebzehn": 17, "achtzehn": 18,
    "neunzehn": 19, "zwanzig": 20, "dreissig": 30, "dreisig": 30, "vierzig": 40, "funfzig": 50, "fuenfzig": 50,
    "sechzig": 60, "siebzig": 70, "achtzig": 80, "neunzig": 90, "hundert": 100,
    # Italian, with the elided tens of "ventuno", "trentotto"
    "uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9,
    "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13, "quattordici": 14, "quindici": 15, "sedici": 16,
    "diciassette": 17, "diciotto": 18, "diciannove": 19, "venti": 20, "vent": 20, "trenta": 30, "trent": 30,
    "quaranta": 40, "quarant": 40, "cinquanta": 50, "cinquant": 50, "sessanta": 60, "sessant": 60,
    "settanta": 70, "settant": 70, "ottanta": 80, "ottant": 80, "novanta": 90, "novant": 90, "cento": 100,
}
# Latin subtractive tens: duodeviginti = 18, undetriginta = 29.
for _tens, _value in (("viginti", 20), ("triginta", 30), ("quadraginta", 40), ("quinquaginta", 50),
                      ("sexaginta", 60), ("septuaginta", 70), ("octoginta", 80), ("nonaginta", 90)):
    _UNITS["duode" + _tens] = _value - 2
    _UNITS["unde" + _tens] = _value - 1

# Words that join number words: "vingt et un", "einundzwanzig", "pětadvacet", "viginti et unus".
_JOINERS = ("und", "et", "a")
_VOCAB = sorted(list(_UNITS) + list(_JOINERS), key=len, reverse=True)


# Vulgar fractions ("1½ Jahr", "102 ½ let"): NFKD turns "½" into "1⁄2", which folds to the digits "12".
FRACTIONS_RE = re.compile("[\u00bc-\u00be\u2150-\u215f\u2189]")


def _fold(text: str) -> str:
    return fold_ascii(FRACTIONS_RE.sub(" ", (text or "").replace("ß", "ss")))


def _segment(word: str) -> Optional[List[int]]:
    """Values of the number words that make up `word`, or None when part of it is not a number word.

    Greedy longest match, so "dreizehn" is 13 and not 3 + 10. Joiners count only between number words."""
    values: List[int] = []
    pos = 0
    while pos < len(word):
        for token in _VOCAB:
            if word.startswith(token, pos):
                if token in _JOINERS:
                    if not values or pos + len(token) >= len(word):
                        return None
                else:
                    values.append(_UNITS[token])
                pos += len(token)
                break
        else:
            return None
    return values


def _sum(values: List[int]) -> Optional[int]:
    total = 0
    for i, v in enumerate(values):
        # French "quatre-vingt(s)" is 4 x 20.
        if v == 20 and i and values[i - 1] == 4:
            total += 76
            continue
        total += v
    return total if values and 0 <= total <= MAX_NUMBER else None


def _words(folded: str) -> List[str]:
    return re.findall(r"[a-z]+|\d+", folded)


def parse_number(text: str) -> Optional[int]:
    """The number in `text`, written in digits or in number words of any supported language; None if
    `text` holds anything else or the number is above 120."""
    words = _words(_fold(text))
    if not words:
        return None
    if len(words) == 1 and words[0].isdigit():
        value = int(words[0])
        return value if value <= MAX_NUMBER else None
    values: List[int] = []
    for i, word in enumerate(words):
        if word in _JOINERS and 0 < i < len(words) - 1:
            continue
        seg = _segment(word)
        if not seg:
            return None
        values.extend(seg)
    return _sum(values)


def parse_age(text: str, units: Dict[str, str]) -> Optional[Tuple[int, str]]:
    """The first (number, unit) of an age such as "81 ans 10 mois" or "environ 70"; the unit is the word
    right after the number looked up in `units` (folded word -> year, month, week, day, hour or minute), year by
    default."""
    ages = parse_ages(text, units)
    return ages[0] if ages else None


def parse_ages(text: str, units: Dict[str, str]) -> List[Tuple[int, str]]:
    """Every (number, unit) pair in an age: "20 a 3 měsíce" gives (20, year) and (3, month)."""
    words = _words(_fold(text))
    ages: List[Tuple[int, str]] = []
    start = 0
    while start < len(words):
        word = words[start]
        if word.isdigit():
            end = start + 1
        elif word not in _JOINERS and _segment(word):
            end = start + 1
            while end < len(words):
                nxt = words[end]
                if nxt in _JOINERS and end + 1 < len(words) and _segment(words[end + 1]):
                    end += 2
                elif not nxt.isdigit() and nxt not in _JOINERS and _segment(nxt):
                    end += 1
                else:
                    break
        else:
            start += 1
            continue
        value = parse_number(" ".join(words[start:end]))
        if value is None:
            start += 1
            continue
        unit = units.get(words[end], "year") if end < len(words) else "year"
        ages.append((value, unit))
        start = end
    return ages
