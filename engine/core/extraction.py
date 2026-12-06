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


def address_mention(text: str, ont: Ontology) -> Optional[str]:
    """The first house, street or hamlet mention in `text` with up to 40 following characters, or None."""
    m = re.search("|".join(ont.address_patterns()), text or "", re.I)
    if not m:
        return None
    tail = re.match(r"[^.,;:()\n]{0,40}", text[m.end():]).group(0)
    return (m.group(0) + tail).strip()


def named_addresses(text: str, addresses: Iterable[Tuple[str, str, Iterable[str]]]) -> List[Tuple[str, str]]:
    """(address id, matched name) for each (id, label, aliases) whose label or an alias appears in `text`.

    Names match as whole words, ignoring case, accents and a leading article, so "le Villard" also finds
    "au Villard" but not "Villard-Bozon"."""
    folded = fold_ascii(text or "")
    found: List[Tuple[str, str]] = []
    for aid, label, aliases in addresses:
        for name in [label, *aliases]:
            core = re.sub(r"^(?:le|la|les|l')\s*", "", fold_ascii(name or "").strip())
            if len(core) < 3:
                continue
            words = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", core))
            if re.search(rf"(?<![a-z-]){words}(?![a-z]|-[a-z])", folded):
                found.append((aid, name))
                break
    return found
