"""Rules for associating a group card's records with a person."""
import re
import unicodedata

from .vocab import DEATH_RECORD_TOKENS, MARRIAGE_RECORD_TOKENS


def fold(text):
    value = unicodedata.normalize('NFKD', (text or '').replace('(?)', ' '))
    return ' '.join(''.join(c for c in value if not unicodedata.combining(c)).lower().split())


NAME_GROUPS = [g.split() for g in (
    "jan johann johannes joannes hans", "josef joseph josephus", "frantisek franz franciscus", "marie maria",
    "marianna mariana", "anna", "antonin anton antonius", "antonie antonia", "karel karl carl carolus",
    "matej mathias matthias matthaeus", "katerina katharina katherina catharina", "alzbeta elisabeth elisabetha",
    "vaclav wenzel wenzl wenceslaus", "jakub jakob jacob jacobus", "terezie theresia therese", "barbora barbara",
    "bartolomej bartholomaus bartholomaeus", "johana johanna jana", "filip philipp filipp", "pavel paul paulus",
    "tomas thomas", "vojtech adalbert", "rozalie rosalie rosalia", "ludmila ludmilla lidmila", "magdalena", "anezka agnes", "juliana julianna",
    "albina albine", "pavlina pauline paulina", "valburga walburga walburka", "lorenc lorenz vavrinec", "simon",
    "martin", "leonard leonhard", "mikulas nikolaus", "jiri georg", "petr peter", "ondrej andreas", "ignac ignaz", "augustin augustyn augustinus")]
_CANON = {v: g[0] for g in NAME_GROUPS for v in g}


def first_key(name):
    """The first given name in one shared form without diacritics: Maria -> marie, Johann -> jan."""
    words = fold(name).split()
    return _CANON.get(words[0], words[0]) if words else ""



def record_of(key, vr_p):
    """Whether a record of a group card belongs to this person. A key without a given name (a census sheet) belongs to
    everybody. Any other key must name the person, in any form, and hold a year that fits: the birth, the death in a
    death record's key, or a plausible wedding year in a marriage record's key. "lhota_krest_mariana_novak_1798" is a
    birth. When no year is known for the person, the name alone decides."""
    tokens = key.split("_")
    names = [t for t in tokens if t in _CANON]
    if not names:
        return True
    key_first = first_key(vr_p["name"])
    years = {str(vr_p["by"])} if vr_p.get("by") else set()
    if DEATH_RECORD_TOKENS.intersection(tokens):            # the key of a death/burial record has the year of death
        years |= set(re.findall(r"\d{4}", (vr_p.get("death") or [""])[0] or ""))
    if MARRIAGE_RECORD_TOKENS.intersection(tokens) and vr_p.get("by"):  # a marriage record has the wedding year, at age 14 to 80
        years |= {t for t in tokens if t.isdigit() and vr_p["by"] + 14 <= int(t) <= vr_p["by"] + 80}
    return any(_CANON[t] == key_first for t in names) and (not years or bool(years & set(tokens)))


