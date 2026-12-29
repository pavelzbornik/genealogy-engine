"""Anchor a parent cue to an explicit participant spelling in the same act."""

import json
import re
from collections import defaultdict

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
WIDOW = {
    ("widow", "of"), ("widower", "of"), ("veuve", "de"), ("veuf", "de"),
    ("vedova", "di"), ("vedovo", "di"), ("vedova", "del", "fu"),
    ("witwe", "des"), ("witwer", "der"), ("witwe", "von"), ("witwe", "des", "verstorbenen"),
    ("vdova", "po"), ("vidua",),
}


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
    for segment in re.finditer(r"[^;.!?]+", source):
        tokens = list(WORD.finditer(source, segment.start(), segment.end()))
        words = tuple(fold_name(m.group()) for m in tokens)
        for i in range(len(words)):
            for length in (2, 1):
                cue = words[i : i + length]
                lang = RULES.get(cue)
                if not lang or (language and lang != language):
                    continue
                if cue == ("dite",) and language != "cs" and "í" not in tokens[i].group().lower():
                    continue
                if i + length < len(words):
                    yield tokens, words, i, i + length, lang + "_" + "_".join(cue)
                break


def _repeats(words, lang, late, form, ont):
    """Check a linked parent's spelling without creating a candidate from a partial name."""
    if lang == "fr" and late and len(words) == 1:
        return form[:1] == words
    if lang == "cs" and len(words) == len(form) == 2:
        return all(
            any(not key.startswith("#") for key in name_stems(a, kind, ont) & name_stems(b, kind, ont))
            for a, b, kind in zip(words, form, ("given", "surname"))
        )
    return False


def _parents(source, tokens, words, pos, names, lengths, lang, known, ont):
    """Match only names starting at the complement of the cue or its conjunction."""
    matches = []
    linked = []
    conjunction = AND[lang]
    end = pos
    while pos < len(words):
        if lang == "fr" and matches and words[pos] == "de":
            pos += 1
        late = lang == "fr" and words[pos : pos + 1] in (("feu",), ("feue",))
        if late:
            pos += 1
        if pos == len(words):
            break
        for size in lengths:
            key = words[pos : pos + size]
            if len(key) == size and key in names:
                hits = names[key]
                end = pos + size
                break
        else:
            hits = set()
            end = min(pos + 2, len(words))
            if end > pos + 1 and (
                words[pos + 1] == conjunction or "," in source[tokens[pos].end() : tokens[pos + 1].start()]
            ):
                end = pos + 1
        covered = hits & known.keys() if hits else {
            pid for pid, forms in known.items() if any(_repeats(words[pos:end], lang, late, f, ont) for f in forms)
        }
        linked.append(covered)
        matches.append(set() if covered else hits)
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
        return [], end
    return matches, end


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
        if lang == "cs" and occupations_for(ont).term(words[pos]):
            pos += 1
            if pos == len(words) or "," in source[tokens[pos - 1].end() : tokens[pos].start()]:
                continue
        key = next((words[i - n : i] for n in sizes if i >= n and words[i - n : i] in actors), None)
        matches = actors.get(key, [])
        if key:
            start = i - len(key)
            maternal = (
                lang == "cs" and g.kinds[rid] in ("birth", "baptism")
                and (key[0] in mothers or (start and words[start - 1] == "matka"))
                and any(role == "principal" for _, role, _ in matches)
            )
            if words[max(0, start - 2) : start] == ("the", "late"):
                start -= 2
            elif start and words[start - 1] in ("feu", "feue", "defunt", "defunte"):
                start -= 1
            if maternal or any(words[max(0, start - len(cue)) : start] == cue for cue in WIDOW):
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
        known = {}
        if discovery:
            for parent in g.parents[pid, "father"] | g.parents[pid, "mother"]:
                known[parent] = [_tokens(form) for form in g.forms[parent]]
        parents, end = _parents(source, tokens, words, pos, names, lengths, lang, known, ont)
        if not parents:
            continue
        hits = set().union(*parents) - {pid}
        spellings = {words[j : j + n] for j in range(pos, end) for n in lengths if j + n <= end}
        different = key != _tokens(fold_name(g.names[pid])) or any(
            _tokens(fold_name(g.names[p])) not in spellings for p in hits
        )
        yield g.observation(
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
                key = (row["subject_id"], tuple(row["candidates"]))
                if key not in seen:
                    seen.add(key)
                    yield row
