"""Find what a record's text names but its structured events leave out: participants and addresses."""
from __future__ import annotations

import re
from typing import Iterable, List, Optional, Tuple

from .calendars import fold_ascii
from .ontology import Ontology

# Acts where the text usually names the officiant, godparents or witnesses.
ACT_KINDS = ("birth", "baptism", "marriage", "banns", "death", "burial", "legitimation")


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


def named_addresses(text: str, addresses: Iterable[Tuple[str, str, Iterable[str]]], linked: Iterable[str] = (),
                    ont: Optional[Ontology] = None) -> List[Tuple[str, str]]:
    """(address id, matched name) for each (id, label, aliases) not in `linked` whose label or an alias appears in `text`.

    Names match as whole words, ignoring case, accents and a leading article, so "le Villard" also finds
    "au Villard" but not "Villard-Bozon". A match that lies wholly inside a longer match (another address,
    linked or not, or a longer alias) gives way to it, so "la Frette" is not found in "la haute Frette";
    names that only overlap both count. With `ont`, a match right after
    a person title or next to a word for a département (`address_name_skip` in the adapters) is skipped."""
    folded = fold_ascii(text or "")
    before, after = ont.address_name_skip() if ont else ([], [])
    before_re = re.compile(rf"(?:{'|'.join(before)})$") if before else None
    after_re = re.compile(rf"(?:{'|'.join(after)})") if after else None
    matches: List[Tuple[int, int, str, str]] = []
    for aid, label, aliases in addresses:
        for name in [label, *aliases]:
            core = re.sub(r"^(?:le|la|les|l')\s*", "", fold_ascii(name or "").strip())
            if len(core) < 3:
                continue
            words = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", core))
            for m in re.finditer(rf"(?<![a-z-]){words}(?![a-z]|-[a-z])", folded):
                matches.append((m.start(), m.end(), aid, name))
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
