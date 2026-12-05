"""Find participants a record's text names but its structured events leave out (godparents, witnesses, officiants)."""
from __future__ import annotations

import re
from typing import Iterable, List, Tuple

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
