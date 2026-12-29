"""Anchor a parent cue to an explicit participant spelling in the same act."""

import json
import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import cache

from .connection_index import GUESTS
from .consistency import name_stems
from .extraction_coverage import occupations_for
from .ontology import load_ontology
from .restricted import fold_name

ACTS = {"birth", "baptism", "marriage", "death", "burial"}
SPEAKERS = {"principal", "father", "mother", "bride", "groom", "spouse"}
CUES = {
    "cs": ("syn", "dcera", "dite"),
    "fr": ("fils de", "fille de", "fils du", "fille du"),
    "it": ("figlio di", "figlia di"),
    "de": ("sohn des", "tochter der", "sohn der", "tochter des"),
    "la": ("filius", "filia"),
    "en": ("son of", "daughter of"),
}
RULES = {tuple(cue.split()): lang for lang, cues in CUES.items() for cue in cues}
WORD = re.compile(r"[\w\u0300-\u036f]+(?:[-’'][\w\u0300-\u036f]+)*")
AND = {"en": "and", "cs": "a", "fr": "et", "la": "et", "it": "e", "de": "und"}
SPOUSE_CUES = {
    ("widow", "of"), ("widower", "of"), ("veuve", "de"), ("veuf", "de"),
    ("marie", "avec"), ("mariee", "avec"),
    ("vedova", "di"), ("vedovo", "di"), ("vedova", "del", "fu"),
    ("witwe", "des"), ("witwer", "der"), ("witwe", "von"), ("witwe", "des", "verstorbenen"),
    ("vdova", "po"), ("vidua",),
}
CS_PREFIXES = {"pana", "pani", "zemreleho", "zemrele", "zesnuleho", "zesnule", "sedlaka"}
CS_BAPTIZED = {"krten", "krtena", "pokrten", "pokrtena", "pokrteno"}
FR_STATUS = re.compile(r"(?:feue?|deff?unc?te?|vivante?)")
FR_ELISION = ("d'", "d’")


def _tokens(form):
    return tuple(m.group() for m in WORD.finditer(form))


def _recorded(con, g):
    names = defaultdict(set)
    for eid, pid, raw in con.execute(
        "SELECT event_id,person_id,recorded_json FROM event_participants WHERE recorded_json IS NOT NULL"
    ):
        if eid not in g.events or pid not in g.names:
            continue
        data = json.loads(raw)
        if data.get("given") and data.get("surname"):
            name = f"{data['given']} {data['surname']}"
            if g.safe(name):
                names[eid, pid].add(fold_name(name))
    return names


def _passages(source, language):
    # Tokenize before folding so indices still refer to the unmodified field.
    segments = re.sub(r"(?i)(?<=\broz)\.(?=\s+\w)", " ", source) if language in ("cs", "") else source
    for segment in re.finditer(r"[^;.!?]+", segments):
        tokens = list(WORD.finditer(source, segment.start(), segment.end()))
        words = tuple(fold_name(m.group()) for m in tokens)
        for i in range(len(words)):
            for length in (2, 1):
                cue = words[i : i + length]
                if len(cue) == 2 and cue[0] in ("fille", "fils") and cue[1].startswith(FR_ELISION):
                    cue, length = (cue[0], "de"), 1
                lang = RULES.get(cue)
                if not lang or (language and lang != language):
                    continue
                if cue == ("dite",) and language != "cs" and "í" not in tokens[i].group().lower():
                    continue
                if i + length < len(words):
                    yield tokens, words, i, i + length, lang + "_" + "_".join(cue)
                break


def _cs_name_start(source, tokens, words, pos, ont):
    while pos < len(words) and (words[pos] in CS_PREFIXES or occupations_for(ont).term(words[pos])):
        pos += 1
        if pos < len(words) and "," in source[tokens[pos - 1].end() : tokens[pos].start()]:
            return len(words)
    return pos


def _same_given(a, b, ont):
    left, right = name_stems(a, "given", ont), name_stems(b, "given", ont)
    # Distinct known names can share a stem. Some inflections have only a stem.
    classes = {s for s in left if s.startswith("#")}
    other = {s for s in right if s.startswith("#")}
    return bool(classes & other if classes and other else left & right)


@cache
def _french_given_groups():
    return load_ontology(["fr"]).given_name_groups()


def _ambiguous_given(a, b, lang):
    """Keep ambiguous spellings local to reading checks, outside the shared name equivalences."""
    if a in b.split("-") or b in a.split("-"):
        return True
    if {a, b} in ({"marie", "marianna"}, {"franka", "franz"}):
        return True
    if lang == "fr":
        forms = {"magdeleine" if w == "magdelaine" else w for w in (a, b)}
        return any(forms.issubset(group) for group in _french_given_groups())
    return False


def _cs_surname(surname, linked, ont, *, require_case):
    if surname.endswith("eho") and linked.endswith("y"):
        return surname[:-3] == linked[:-1]
    # A shared stem alone (Nováková and Novák) cannot establish a conflict
    # or displace another profile. Look for a genitive ending as well.
    if require_case:
        if surname == linked or linked.endswith("y"):
            return False
        if linked.endswith("a"):
            return surname in (linked[:-1] + "e", linked[:-1] + "y")
        if not surname.endswith(("a", "e")) or surname.endswith(("ova", "ove")):
            return False
    return bool(name_stems(surname, "surname", ont) & name_stems(linked, "surname", ont))


def _repeats(words, lang, form, ont, *, exact_match):
    """Check a linked parent's spelling without creating a candidate from a partial name."""
    if lang == "fr" and len(words) == 1:
        return len(form) >= 2 and form[:1] == words
    if lang == "cs" and len(words) == len(form) == 2:
        if not _same_given(words[0], form[0], ont):
            return False
        return _cs_surname(words[1], form[1], ont, require_case=exact_match)
    return False


def _mention(source, tokens, words, pos, names, lengths, lang):
    def boundary(end):
        return (
            end == len(words) or words[end] == AND[lang]
            or "," in source[tokens[end - 1].end() : tokens[end].start()]
            or (lang == "fr" and words[end : end + 2] == ("ensuite", "de"))
        )

    if boundary(pos + 1):
        return words[pos : pos + 1], pos + 1, False
    marker = words[pos + 1]
    abbreviated = marker == "roz" and source.startswith(".", tokens[pos + 1].end())
    if (lang == "cs" and (marker in ("rozene", "rozena") or abbreviated)) or (lang == "fr" and marker == "nee"):
        if boundary(pos + 2):
            return words[pos : pos + 1], pos + 2, False
        return (words[pos], words[pos + 2]), pos + 3, boundary(pos + 3)
    for size in lengths:
        key = words[pos : pos + size]
        if len(key) == size and key in names:
            return key, pos + size, True
    return words[pos : pos + 2], pos + 2, boundary(pos + 2)


def _reading(mention, lang, known, ont, complete):
    """Assess an unmatched name against links only. Similarity never supplies an ID."""
    if not complete or len(mention) != 2:
        return "uncertain_reading"
    given, surname = mention
    shared = False
    for forms in known.values():
        for form in forms:
            if not form:
                continue
            same = given == form[0] or (lang == "cs" and _same_given(given, form[0], ont))
            if same and (
                len(form) != 2 or form[1].startswith(surname) or surname.startswith(form[1])
                or SequenceMatcher(None, surname, form[1]).ratio() >= 2 / 3
            ):
                return "uncertain_reading"
            shared_surname = len(form) >= 2 and (
                surname == form[-1] or (lang == "cs" and _cs_surname(surname, form[-1], ont, require_case=True))
            )
            if shared_surname and _ambiguous_given(given, form[0], lang):
                return "uncertain_reading"
            shared |= same or shared_surname
    return "different_parent" if shared else "unanchored"


def _french_variant(g, pid, known, linked, mentions, matches):
    """One parent repeats. Check a possible spelling of the other against their children."""
    if len(mentions) != 2 or len(known) != 2 or sorted(map(len, linked)) != [0, 1]:
        return False
    roles = ("father", "mother")
    if any(len(g.parents[pid, role]) != 1 for role in roles):
        return False
    index = 0 if not linked[0] else 1
    if len(mentions[index]) != 2:
        return False
    given, surname = mentions[index]
    (parent,) = known.keys() - linked[1 - index]
    if not any(
        len(form) == 2 and surname in form[1].split("-") and _ambiguous_given(given, form[0], "fr")
        for form in known[parent]
    ):
        return False
    matches[index] = {
        candidate for candidate in matches[index]
        if any(g.parents[candidate, role] != g.parents[pid, role] for role in roles)
    }
    return True


def _parents(g, pid, rid, source, tokens, words, pos, names, lengths, lang, ont, discovery):
    """Match only names starting at the complement of the cue or its conjunction."""
    known = {}
    if discovery:
        for parent in g.parents[pid, "father"] | g.parents[pid, "mother"]:
            known[parent] = [_tokens(form) for form in g.forms[parent]]
    matches = []
    linked = []
    readings = []
    spellings = []
    conjunction = AND[lang]
    end = pos
    while True:
        if lang == "fr" and matches and pos < len(words) and words[pos] == "de":
            pos += 1
        if lang == "fr" and pos < len(words):
            if words[pos].startswith(FR_ELISION):
                words = words[:pos] + (words[pos][2:],) + words[pos + 1 :]
            if FR_STATUS.fullmatch(words[pos]):
                pos += 1
        if lang == "cs" and matches:
            if (
                discovery and pos + 2 < len(words)
                and words[pos : pos + 2] in (("geho", "manzielky"), ("jeho", "manzelky"))
                and all(source[tokens[j - 1].end() : tokens[j].start()].isspace() for j in range(pos, pos + 3))
            ):
                pos += 2
            pos = _cs_name_start(source, tokens, words, pos, ont)
        if pos == len(words):
            if matches and len(known) >= 2:
                matches.append(set())
                linked.append(set())
                readings.append("uncertain_reading")
                end = pos
            break
        mention, end, bounded = _mention(source, tokens, words, pos, names, lengths, lang)
        spellings.append(mention)
        initial = any(len(w) < 2 for w in mention)
        hits = set() if initial else names.get(mention, set())
        covered = hits & known.keys() or {
            pid for pid, forms in known.items()
            if any(_repeats(mention, lang, f, ont, exact_match=bool(hits)) for f in forms)
        }
        linked.append(covered)
        matches.append(set() if covered else hits)
        if not bounded and lang == "cs" and end + 1 < len(words) and words[end] in ("z", "ze"):
            bounded = tokens[end + 1].group()[0].isupper()
        if not bounded and lang == "cs" and discovery and g.kinds[rid] == "marriage":
            bounded = (
                end + 3 < len(words) and words[end] == "s" and words[end + 2] in ("dczerau", "dcerou")
                and tokens[end + 1].group()[0].isupper() and tokens[end + 3].group()[0].isupper()
            )
        if known and not covered and not hits and bounded:
            given = tokens[pos].group()
            if lang == "fr" and given.lower().startswith(FR_ELISION):
                given = given[2:]
            complete = not initial and given[0].isupper() and tokens[end - 1].group()[0].isupper()
            readings.append(_reading(mention, lang, known, ont, complete))
        if (
            end >= len(words)
            or words[end] != conjunction
            or len(matches) == 2
            or "," in source[tokens[end - 1].end() : tokens[end].start()]
        ):
            break
        pos = end + 1
    # At most two names. Each needs a match and the pair needs two distinct links.
    if all(linked) and len(set().union(*linked)) >= len(matches):
        return [], end, None, spellings
    if lang == "fr" and _french_variant(g, pid, known, linked, spellings, matches):
        return matches, end, "uncertain_reading", spellings
    # Two complete names can contradict both links without identifying either profile.
    if "different_parent" in readings or sum(map(bool, linked)) + readings.count("unanchored") == 2:
        return matches, end, "different_parent", spellings
    reading = "uncertain_reading" if "uncertain_reading" in readings else None
    return matches, end, reading, spellings


def _act(g, rid, recorded, names, lengths, source, language, uncertain, field, ont, discovery):
    actors = defaultdict(list)
    mothers = set()
    events = sorted(g.by_record[rid])
    for eid in events:
        for pid, role in sorted(g.parts[eid]):
            if role in SPEAKERS | GUESTS:
                for form in g.forms[pid] | recorded[eid, pid]:
                    key = _tokens(form)
                    if len(key) >= 2:
                        actors[key].append((pid, role, eid))
                        if role == "mother":
                            mothers.add(key[0])
    sizes = sorted({len(k) for k in actors}, reverse=True)
    for tokens, words, i, pos, rule in _passages(source, language):
        lang = rule[:2]
        if lang == "cs":
            pos = _cs_name_start(source, tokens, words, pos, ont)
            if pos == len(words):
                continue
        key = next((words[i - n : i] for n in sizes if i >= n and words[i - n : i] in actors), None)
        matches = actors.get(key, [])
        if key:
            start = i - len(key)
            previous = words[start - 1] if start else None
            roles = {role for _, role, _ in matches}
            ambiguous = lang == "cs" and g.kinds[rid] in ("birth", "baptism") and (
                ("principal" in roles and (key[0] in mothers or previous == "matka"))
                or ("mother" in roles and previous in CS_BAPTIZED)
            )
            if words[max(0, start - 2) : start] == ("the", "late"):
                start -= 2
            elif start and words[start - 1] in ("feu", "feue", "defunt", "defunte"):
                start -= 1
            if ambiguous or any(words[max(0, start - len(cue)) : start] == cue for cue in SPOUSE_CUES):
                matches = []
        if matches and all(role in GUESTS for _, role, _ in matches):
            continue
        if uncertain or len({pid for pid, _, _ in matches}) != 1 or any(role in GUESTS for _, role, _ in matches):
            yield {
                "record_id": rid,
                "record_kind": g.kinds[rid],
                "type": "pointer",
                "field": field,
                "subject_id": None,
                "role": "parent",
                "candidates": [],
                "reason": "uncertain_reading" if uncertain else "unassigned",
            }
            continue
        pid, role, eid = matches[0]
        parents, end, reading, spellings = _parents(
            g, pid, rid, source, tokens, words, pos, names, lengths, lang, ont, discovery
        )
        if not parents:
            continue
        hits = set().union(*parents) - {pid}
        different = key != _tokens(fold_name(g.names[pid])) or any(
            _tokens(fold_name(g.names[p])) not in spellings for p in hits
        )
        row = g.observation(
            eid,
            rid,
            type="clause",
            subject_id=pid,
            participant_role=role,
            role="parent",
            candidates=sorted(hits),
            matches=[sorted(ps - {pid}) for ps in parents],
            field=field,
            rule=rule,
            spelling_difference=different,
            span=[tokens[i - len(key)].start(), tokens[end - 1].end()],
        )
        if discovery and g.parents[pid, "father"] and g.parents[pid, "mother"]:
            row["_reading"] = reading
        yield row


def clauses(con, g, records, *, discovery=False):
    ont = load_ontology(["cz"])
    names = defaultdict(set)
    for pid, forms in g.forms.items():
        for form in forms:
            key = _tokens(form)
            if len(key) >= 2:
                names[key].add(pid)
    lengths = sorted({len(k) for k in names}, reverse=True)
    recorded = _recorded(con, g)
    for rid in sorted(records):
        if g.kinds[rid] not in ACTS:
            continue
        if (
            not g.by_record[rid]
            and con.execute("SELECT 1 FROM event_evidence WHERE record_id=? LIMIT 1", (rid,)).fetchone()
        ):
            continue
        lang, orig, translation, confidence = con.execute(
            "SELECT orig_lang,orig_text,translation_text,reading_confidence FROM records WHERE id=?", (rid,)
        ).fetchone()
        lang = lang.lower().split("-")[0]
        lang = {"cz": "cs", "lat": "la"}.get(lang, lang)
        seen = set()
        for field, source, language in (("orig_text", orig, lang), ("translation_text", translation, "")):
            if not g.safe(source):
                continue
            for row in _act(
                g, rid, recorded, names, lengths, source, language, confidence not in ("", "clear"), field,
                ont, discovery,
            ):
                key = (row["subject_id"], tuple(row["candidates"]), row.get("_reading"))
                if key not in seen:
                    seen.add(key)
                    yield row
