"""Find what a record's text names but its structured events leave out: participants and addresses."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .calendars import fold_ascii
from .ontology import Ontology

# Acts where the text usually names the officiant, godparents or witnesses.
ACT_KINDS = ("birth", "baptism", "marriage", "banns", "death", "burial", "legitimation")


def mask_ancestor_sequence(text: str) -> str:
    """Mask proven child and parents numbers and a contextual number for the child's husband."""
    number = r"\(\s*č\.\s*(\d+)\s*\)"
    pattern = re.compile(number + r"\s*,\s*dítě\b[^.\n()]*" + number
                         + r"\s+a\s+[^.\n()]+" + number, re.I)
    chars = list(text or "")
    for match in pattern.finditer(text or ""):
        child, father, mother = (int(match.group(i)) for i in (1, 2, 3))
        if child < 1 or father != 2 * child or mother != father + 1:
            continue
        for i in (1, 2, 3):
            start = text.rfind("(", match.start(), match.start(i))
            end = text.find(")", match.end(i), match.end()) + 1
            chars[start:end] = " " * (end - start)
        if child % 2 == 0:
            continue
        spouse = re.compile(
            r"\([^()\n]*\brodiče\s+[^\W\d_]+\s+[^\W\d_]+\s*,\s*"
            r"(?P<number>č\.\s*(?P<value>\d+))\s*[–—-]\s*"
            r"budoucího\s+[^\W\d_]+\s+manžela\s*\)", re.I)
        for partner in spouse.finditer(text, match.end()):
            if int(partner.group("value")) == child - 1:
                start, end = partner.span("number")
                chars[start:end] = " " * (end - start)
    return "".join(chars)


def unextracted_roles(text: str, roles_present: Iterable[str], ont: Ontology) -> List[Tuple[str, str]]:
    """(role, matched word) for each role the text names that has no participant in `roles_present`."""
    folded = fold_ascii(text or "")
    if not folded.strip():
        return []
    present = set(roles_present)
    missing: List[Tuple[str, str]] = []
    for role, patterns in sorted(ont.role_cues().items()):
        if role in present:
            continue
        for pat in patterns:
            m = re.search(pat, folded)
            if m:
                missing.append((role, m.group(0)))
                break
    return missing


def address_mention(text: str, ont: Ontology, orig: str = "") -> Optional[str]:
    """The first house, street or hamlet mention with up to 40 following characters, or None.

    `text` (summary, translation) is matched against every adapter's patterns, `orig` only against those
    tuned for original register text. A match the adapters' `address_mention_skip` rules out (a certificate
    or scan number, a date like 10/IV) is passed over."""
    before, after = ont.address_mention_skip()
    before_re = re.compile(rf"(?:{'|'.join(before)})$", re.I) if before else None
    after_re = re.compile(rf"(?:{'|'.join(after)})", re.I) if after else None
    for source, pats in ((text, ont.address_patterns()), (orig, ont.address_patterns(orig=True))):
        for m in re.finditer("|".join(pats), source or "", re.I) if pats else ():
            if (before_re and before_re.search(source, 0, m.start())) or (after_re and after_re.match(source, m.end())):
                continue
            tail = re.match(r"[^.,;:()\n]{0,40}", source[m.end():]).group(0)
            return (m.group(0) + tail).strip()
    return None


# Prepositions that may stand between a house and the place named after it ("čp. 25 ve Velké Hlíně").
_PLACE_AFTER_WORDS = r"(?:(?:v|ve|na|z|ze|u|in|zu|au|de|du)\s+)?"


def place_name_patterns(places: Dict[str, Dict[str, Any]]) -> List[Tuple[str, "re.Pattern[str]"]]:
    """(place id, pattern) matching a place's name, aliases or historical names in folded text.

    Each word may end in a short case ending ("Velká Hlína" also matches "Velké Hlíny"); a place's
    `declension_re`, without accents, is added as it stands."""
    out: List[Tuple[str, "re.Pattern[str]"]] = []
    for pid, pl in places.items():
        if not isinstance(pl, dict):
            continue
        names = [pl.get("name"), *(pl.get("aliases") or [])]
        names += [h.get("name") if isinstance(h, dict) else h for h in pl.get("historical_names") or []]
        alts = []
        for full in names:
            # "Albrechtice nad Vltavou" is often written just "z Albrechtic".
            full = re.sub(r"\(.*?\)", "", fold_ascii(str(full or ""))).strip()
            short = re.sub(r"\s+(?:nad|pod|u|v|ve|na|pri|an der|am|bei|im|in|sur|les|lez)\s.*$", "", full)
            for name in sorted({full, short}, key=len, reverse=True):
                words = re.split(r"[\s-]+", name)
                if len("".join(words)) < 3:
                    continue
                alts.append(r"[\s-]+".join(re.escape(re.sub(r"[aeiouy]$", "", w) if len(w) > 3 else w)
                                           + r"(?:[aeiouy]|ou|em|ach|ich|ov[aeiu]?)?" for w in words))
        decl = pl.get("declension_re") or (pl.get("extra") or {}).get("declension_re")
        if decl:
            # Strip accents only: lowercasing would turn escapes such as \B or \W into their opposites.
            alts.append(unicodedata.normalize("NFKD", str(decl)).encode("ascii", "ignore").decode("ascii"))
        if alts:
            alts.sort(key=len, reverse=True)  # the regex takes the first alternative that matches
            try:
                out.append((str(pid), re.compile(rf"(?<![a-z])(?:{'|'.join(alts)})(?![a-z])", re.I)))
            except re.error:
                continue
    return out


def _place_next_to(folded: str, start: int, end: int, patterns) -> Optional[Set[str]]:
    """Places named right before folded[start:end], or right after it (after a preposition), or None."""
    before = folded[max(0, start - 60):start].rstrip()
    after = folded[end:end + 60]
    after = re.sub(rf"^\s+{_PLACE_AFTER_WORDS}", "", after) if re.match(r"\s", after) else None
    # On each side the longest name wins, so "Újezd nad Lesy" beats another place's short "Újezd".
    found = set()
    for side in ("before", "after"):
        best: Dict[str, int] = {}
        for pid, pat in patterns:
            if side == "before":
                size = max((len(before) - m.start() for m in pat.finditer(before) if m.end() == len(before)), default=0)
            else:
                m = pat.match(after) if after is not None else None
                size = m.end() if m else 0
            if size:
                best[pid] = size
        found |= {pid for pid, size in best.items() if size == max(best.values())}
    return found or None


def named_addresses(text: str, addresses: Iterable[Tuple[str, ...]], linked: Iterable[str] = (),
                    ont: Optional[Ontology] = None, places: Optional[List[Tuple[str, "re.Pattern[str]"]]] = None,
                    home: Iterable[str] = ()) -> List[Tuple[str, str]]:
    """(address id, matched name) for each (id, label, aliases[, place id]) not in `linked` whose label or an alias appears in `text`.

    Names match as whole words, ignoring case, accents and a leading article, so "le Villard" also finds
    "au Villard" but not "Villard-Bozon", and "čp. 1" is not found in "čp. 18". A match that lies wholly inside a longer match (another address,
    linked or not, or a longer alias) gives way to it, so "la Frette" is not found in "la haute Frette";
    names that only overlap both count. With `ont`, a match right after
    a person title or next to a word for a département (`address_name_skip` in the adapters) is skipped.

    With `places` (`place_name_patterns` of the place registry), a match counts for the address of the place the text names right next
    to it ("z Velké Hlíny čp. 25"), and when the text names no known place there, only for addresses of a
    place in `home` (the event places)."""
    folded = fold_ascii(text or "")
    before, after = ont.address_name_skip() if ont else ([], [])
    before_re = re.compile(rf"(?:{'|'.join(before)})$") if before else None
    after_re = re.compile(rf"(?:{'|'.join(after)})") if after else None
    patterns = places or []
    home_set = set(home)
    spans: Dict[str, List[Tuple[int, int, Optional[Set[str]]]]] = {}
    matches: List[Tuple[int, int, str, str]] = []
    for aid, label, aliases, *rest in addresses:
        for name in [label, *aliases]:
            core = re.sub(r"^(?:le|la|les|l')\s*", "", fold_ascii(name or "").strip())
            if len(core) < 3:
                continue
            if core not in spans:
                parts = re.split(r"[\s-]+", core)
                if not all(w in folded for w in parts):
                    spans[core] = []
                    continue
                words = r"[\s-]+".join(re.escape(w) for w in parts)
                spans[core] = [(m.start(), m.end(), _place_next_to(folded, m.start(), m.end(), patterns)
                                if places is not None else None)
                               for m in re.finditer(rf"(?<![a-z0-9-]){words}(?![a-z0-9]|-[a-z])", folded)]
            for start, end, named in spans[core]:
                # A name two places share ("Albrechtice") means the event's own place when it is one of them.
                scope = home_set if named is None else (named & home_set or named)
                if places is None or (rest[0] if rest else None) in scope:
                    matches.append((start, end, aid, name))
    linked_set = set(linked)
    linked_spans = [(s, e) for s, e, a, _ in matches if a in linked_set]
    skip = set(linked_set)
    found: List[Tuple[str, str]] = []
    for start, end, aid, name in matches:
        if aid in skip or any(s <= start and end <= e and e - s > end - start for s, e, _, _ in matches):
            continue
        if any(s <= start and end <= e for s, e in linked_spans):
            continue
        if (before_re and before_re.search(folded, 0, start)) or (after_re and after_re.match(folded, end)):
            continue
        found.append((aid, name))
        skip.add(aid)
    return found
