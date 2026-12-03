"""Rules for associating a group card's records with a person."""
import re
import unicodedata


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
    """Křestní jméno bez diakritiky v jednotné podobě: Maria → marie, Johann → jan."""
    words = fold(name).split()
    return _CANON.get(words[0], words[0]) if words else ""



def record_of(key, vr_p):
    """Zápis ze skupinového záznamu patří osobě: klíč bez křestního jména (arch sčítání) patří všem, jinak musí
    obsahovat její jméno (kterákoli podoba) a rok narození nebo úmrtí – „lhota_krest_mariana_novak_1798“."""
    tokens = key.split("_")
    names = [t for t in tokens if t in _CANON]
    if not names:
        return True
    key_first = first_key(vr_p["name"])
    years = {str(vr_p["by"])} if vr_p.get("by") else set()
    if "umrti" in tokens:                                  # zápis o úmrtí nese v klíči rok úmrtí
        years |= set(re.findall(r"\d{4}", (vr_p.get("death") or [""])[0] or ""))
    if "snatek" in tokens and vr_p.get("by"):              # zápis o sňatku nese rok svatby (14 až 80 let po narození)
        years |= {t for t in tokens if t.isdigit() and vr_p["by"] + 14 <= int(t) <= vr_p["by"] + 80}
    return any(_CANON[t] == key_first for t in names) and (not years or bool(years & set(tokens)))


