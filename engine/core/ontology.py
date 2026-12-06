"""Declarative domain ontology loader and introspection API."""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_ONTOLOGY_PATH = os.path.join(ENGINE_DIR, "ontology", "core.json")
ADAPTERS_DIR = os.path.join(ENGINE_DIR, "adapters")


class Ontology:
    """Loaded domain ontology combining core rules and enabled regional adapters."""

    def __init__(self, core: Dict[str, Any], adapters: Dict[str, Dict[str, Any]]) -> None:
        self.core = core
        self.adapters = adapters
        self.confidence_order: List[str] = list(core.get("confidence_order", ["doc", "prob", "fam", "mh", "unk"]))
        self.confidence_rank: Dict[str, int] = {c: i for i, c in enumerate(self.confidence_order)}
        self.event_kinds: Dict[str, Dict[str, Any]] = dict(core.get("event_kinds", {}))
        self.participant_roles: Dict[str, Dict[str, Any]] = dict(core.get("participant_roles", {}))
        self.relationship_kinds: Dict[str, Dict[str, Any]] = dict(core.get("relationship_kinds", {}))
        self.constraints: Dict[str, Any] = dict(core.get("constraints", {}))
        self.rules: Dict[str, Dict[str, Any]] = dict(core.get("rules", {}))

    def rule_severity(self, rule_id: str) -> str:
        return self.rules.get(rule_id, {}).get("severity", "soft")

    def confidence_better(self, a: str, b: str) -> bool:
        return self.confidence_rank.get(a, 99) < self.confidence_rank.get(b, 99)

    def address_patterns(self, orig: bool = False) -> List[str]:
        """Patterns for house, street and hamlet mentions. With `orig`, only those of adapters whose patterns
        were checked against original register text (`address_patterns_in_orig`)."""
        pats: List[str] = []
        for ad in self.adapters.values():
            if not orig or ad.get("address_patterns_in_orig"):
                pats.extend(ad.get("address_patterns", []))
        if not pats and not orig:
            pats = [r"čp\.", r"Nr\.", r"n°\s*\d", r"No\s*\d"]
        return pats

    def address_name_skip(self) -> Tuple[List[str], List[str]]:
        """Regexes, on accent-folded lowercase text, for what may come right before (ending at the name) or
        right after a registered address name to show it names a person or a département instead."""
        before: List[str] = []
        after: List[str] = []
        for ad in self.adapters.values():
            skip = ad.get("address_name_skip") or {}
            before.extend(skip.get("before", []))
            after.extend(skip.get("after", []))
        return before, after

    def role_cues(self) -> Dict[str, List[str]]:
        """Regexes per participant role (core plus enabled adapters) for words that name one in record text."""
        cues: Dict[str, List[str]] = {}
        for source in [self.core] + list(self.adapters.values()):
            for role, pats in (source.get("role_cues") or {}).items():
                cues.setdefault(role, []).extend(pats)
        return cues

    def describe_event(self, kind: str) -> Dict[str, Any]:
        """Return machine- and agent-readable specification for an event kind."""
        if kind not in self.event_kinds:
            raise KeyError(f"Unknown event kind '{kind}'. Valid kinds: {', '.join(sorted(self.event_kinds))}")
        ev = self.event_kinds[kind]
        role_details = {}
        for role in ev.get("allowed_roles", []):
            spec = dict(self.participant_roles.get(role, {}))
            if role in ev.get("role_cardinality", {}):
                spec["cardinality"] = ev["role_cardinality"][role]
            spec["required"] = role in ev.get("required_roles", [])
            role_details[role] = spec
        return {
            "kind": kind,
            "category": ev.get("category"),
            "requires_place": ev.get("requires_place", False),
            "after_event": ev.get("after_event"),
            "sets_life_bound": ev.get("sets_life_bound"),
            "required_roles": ev.get("required_roles", []),
            "roles": role_details,
            "lifespan_constraints": self.constraints.get("lifespan", {}),
            "enabled_adapters": sorted(self.adapters.keys()),
        }


def load_ontology(enabled_adapters: Optional[Iterable[str]] = None) -> Ontology:
    """Load core ontology plus regional overlays for enabled adapters (e.g. ['cz', 'fr'])."""
    with open(CORE_ONTOLOGY_PATH, encoding="utf-8") as f:
        core = json.load(f)
    adapters: Dict[str, Dict[str, Any]] = {}
    for name in (enabled_adapters or ("cz", "fr")):
        path = os.path.join(ADAPTERS_DIR, name, "ontology.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                adapters[name] = json.load(f)
    return Ontology(core, adapters)
