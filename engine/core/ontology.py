"""Declarative domain ontology loader and introspection API."""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Pattern, Set, Tuple

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_ONTOLOGY_PATH = os.path.join(ENGINE_DIR, "ontology", "core.json")
ADAPTERS_DIR = os.path.join(ENGINE_DIR, "adapters")
COVERAGE_DIR = os.path.join(ENGINE_DIR, "ontology", "coverage")
# Languages with register patterns for extraction coverage (engine/ontology/coverage/<lang>.json).
COVERAGE_LANGUAGES = ("fr", "cs", "la", "de", "it", "en")


class Ontology:
    """Loaded domain ontology combining core rules and enabled regional adapters."""

    def __init__(self, core: Dict[str, Any], adapters: Dict[str, Dict[str, Any]]) -> None:
        self.core = core
        self.adapters = adapters
        self.confidence_order: List[str] = list(core.get("confidence_order", ["doc", "prob", "fam", "mh", "unk"]))
        self.confidence_rank: Dict[str, int] = {c: i for i, c in enumerate(self.confidence_order)}
        self.event_kinds: Dict[str, Dict[str, Any]] = dict(core.get("event_kinds", {}))
        self.volume_kinds: List[str] = list(core.get("volume_kinds", []))
        self.record_kinds: List[str] = list(core.get("record_kinds", []))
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

    def address_mention_skip(self) -> Tuple[List[str], List[str]]:
        """Regexes, matched ignoring case, for what may come right before (ending at the match) or right after
        an address pattern match to show the number is a certificate, scan or date, not a house."""
        before: List[str] = []
        after: List[str] = []
        for ad in self.adapters.values():
            skip = ad.get("address_mention_skip") or {}
            before.extend(skip.get("before", []))
            after.extend(skip.get("after", []))
        return before, after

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

    def languages(self) -> List[str]:
        """Register languages of the enabled adapters (their `languages` key), in order, then the languages
        they add to those (`extra_languages`); all when none declares `languages`."""
        langs: List[str] = []
        for key in ("languages", "extra_languages"):
            for ad in self.adapters.values():
                for lang in ad.get(key) or []:
                    if lang in COVERAGE_LANGUAGES and lang not in langs:
                        langs.append(lang)
        if not any(ad.get("languages") for ad in self.adapters.values()):
            return list(COVERAGE_LANGUAGES)
        return langs

    def _coverage_files(self) -> List[Dict[str, Any]]:
        cached = getattr(self, "_coverage_cache", None)
        if cached is None:
            cached = []
            for lang in self.languages():
                with open(os.path.join(COVERAGE_DIR, f"{lang}.json"), encoding="utf-8") as f:
                    cached.append(json.load(f))
            self._coverage_cache = cached
        return cached

    def age_patterns(self) -> List[Tuple[Pattern[str], Dict[str, str]]]:
        """Compiled age regexes (groups `n` and optional `unit`, on folded text) with their language's unit words."""
        cached = getattr(self, "_age_patterns_cache", None)
        if cached is None:
            cached = [(re.compile(pat), data.get("units") or {})
                      for data in self._coverage_files() for pat in data.get("age_patterns") or []]
            self._age_patterns_cache = cached
        return cached

    def age_units(self) -> Dict[str, str]:
        """Unit words of every enabled language: folded word -> year, month, week, day, hour or minute."""
        units: Dict[str, str] = {}
        for data in self._coverage_files():
            units.update(data.get("units") or {})
        return units

    def occupations(self) -> List[Tuple[str, List[Tuple[str, str]]]]:
        """(stem, endings) per occupation term; each ending is (suffix, replacement) for that term's language."""
        return [(stem, [tuple(e) for e in data.get("endings") or []])
                for data in self._coverage_files() for stem in data.get("occupations") or []]

    def formula_words(self) -> Set[str]:
        """Folded capitalised words of register formulas that are not names (Lequel, Signatures, Baptizavi)."""
        return {w for data in self._coverage_files() for w in data.get("formula_words") or []}

    def place_before(self) -> List[str]:
        """Regexes for the words right before a place name ("domicilié à", "z", "in"), on folded text."""
        return [p for data in self._coverage_files() for p in data.get("place_before") or []]

    def surname_before(self) -> List[str]:
        """Regexes for the words right before a maiden surname ("rozená", "geb.", "née"), on folded text."""
        return [p for data in self._coverage_files() for p in data.get("surname_before") or []]

    def title_words(self) -> Set[str]:
        """Folded titles before a person's name ("Me", "Sieur", "Herr", "pan"): a lone surname after one is a person."""
        return {w for data in self._coverage_files() for w in data.get("title_words") or []}

    def given_name_groups(self) -> List[List[str]]:
        """Folded forms of one given name across languages ("vaclav wenzel wenceslaus"), one list per name."""
        return [g for groups in self.given_name_groups_by_language() for g in groups]

    def given_name_groups_by_language(self) -> List[List[List[str]]]:
        """`given_name_groups`, one list per enabled language, in the order of `languages()`."""
        return [[g.split() for g in data.get("given_name_groups") or []] for data in self._coverage_files()]

    def given_name_classes(self) -> List[List[str]]:
        """`given_name_groups` with each group that shares a form with a group of an earlier language merged into
        that group (French Jean and Latin Joannes into Czech Jan). A form two groups of one language share (Czech
        `jana`, of Jan and of Jana) links no group of a later language."""
        classes: List[List[str]] = []
        owner: Dict[str, Tuple[int, int]] = {}
        ambiguous: Set[str] = set()
        for lang, groups in enumerate(self.given_name_groups_by_language()):
            counts: Dict[str, int] = {}
            for group in groups:
                for word in set(group):
                    counts[word] = counts.get(word, 0) + 1
            ambiguous |= {w for w, n in counts.items() if n > 1}
            for group in groups:
                earlier = [owner[w][0] for w in group if w in owner and owner[w][1] < lang and w not in ambiguous]
                if earlier:
                    index = earlier[0]
                    classes[index].extend(w for w in group if w not in classes[index])
                else:
                    index = len(classes)
                    classes.append(list(group))
                for word in group:
                    owner.setdefault(word, (index, lang))
        return classes

    def role_cues(self) -> Dict[str, List[str]]:
        """Regexes per participant role (core, enabled adapters and their languages) for words that name one in
        record text."""
        cues: Dict[str, List[str]] = {}
        for source in [self.core] + list(self.adapters.values()) + self._coverage_files():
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
            "requires_place_or_year": ev.get("requires_place_or_year", False),
            "after_event": ev.get("after_event"),
            "sets_life_bound": ev.get("sets_life_bound"),
            "required_roles": ev.get("required_roles", []),
            "roles": role_details,
            "structured_fields": ev.get("structured_fields", []),
            "lifespan_constraints": self.constraints.get("lifespan", {}),
            "enabled_adapters": sorted(self.adapters.keys()),
        }


_GIVEN_NAME_SEX: Optional[Dict[str, Dict[str, Optional[str]]]] = None


def given_name_sex_by_language() -> Dict[str, Dict[str, Optional[str]]]:
    """Folded given name -> 'M', 'F' or None (either) per coverage language, from `given_name_sex`."""
    global _GIVEN_NAME_SEX
    if _GIVEN_NAME_SEX is None:
        result: Dict[str, Dict[str, Optional[str]]] = {}
        for lang in COVERAGE_LANGUAGES:
            with open(os.path.join(COVERAGE_DIR, f"{lang}.json"), encoding="utf-8") as f:
                data = json.load(f).get("given_name_sex") or {}
            names: Dict[str, Optional[str]] = {n: "M" for n in data.get("male") or []}
            names.update({n: "F" for n in data.get("female") or []})
            names.update({n: None for n in data.get("either") or []})
            result[lang] = names
        _GIVEN_NAME_SEX = result
    return _GIVEN_NAME_SEX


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
