"""Who shared publications withhold.

A privacy restriction from the source and the living rule are separate facts. Either one withholds a person.
"""
from __future__ import annotations

import html
import json
import re
from typing import Any, Collection, FrozenSet, Iterable, List, Mapping, Sequence

PRIVACY_API_VERSION = 1


def is_restricted(person: Mapping[str, Any]) -> bool:
    """True when the person's `privacy` is anything but "default", so an unknown value never publishes anyone."""
    return (person.get("privacy") or "default") != "default" or _event_kinds(person) is None


def _event_kinds(person):
    """None means the mark is unreadable. Withhold the whole person in that case."""
    kinds = person.get("restricted_events")
    extra = person.get("extra_json")
    if kinds is None and extra and "restricted_events" in extra:
        try:
            kinds = json.loads(extra).get("restricted_events")
        except (ValueError, AttributeError):
            return None
    if kinds is None:
        return []
    return kinds if isinstance(kinds, list) and all(isinstance(k, str) and k.strip() for k in kinds) else None


def restricted_events(person: Mapping[str, Any]) -> FrozenSet[str]:
    """Kinds of events the source restricted for this person (e.g. "birth"), from the canonical field or the
    `extra_json` column that sync stores it in. The marker carries no date, place or text."""
    return frozenset(_event_kinds(person) or ())


def is_withheld(person: Mapping[str, Any]) -> bool:
    """True when the person is living (`is_living`) or restricted."""
    return bool(person.get("is_living")) or is_restricted(person)


class SharedEditionBlocked(Exception):
    """A shared rendition failed clearance. `problems` name ids and rules, never the withheld values."""

    def __init__(self, problems: Sequence[str]):
        self.problems = list(problems)
        super().__init__("Shared edition blocked: " + "; ".join(self.problems))


def _plain(markup: str) -> str:
    text = re.sub(r"<(style|script)\b.*?</\1>", " ", markup, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))


def clearance_problems(markup: str, withheld: Iterable[Mapping[str, Any]], published_names: Collection[str],
                       labels: Iterable[str]) -> List[str]:
    """Clues to withheld people in generated shared output; an empty list means clearance passed.

    `withheld` are mappings with `id` and `full_name`. A name that a published person shares is no clue.
    Names are compared ignoring case and spacing.
    `labels` are proof-only wordings; each is looked for in the text and in the markup.
    This covers what a renderer generates. It cannot establish that free text, a scan or an image is safe.
    """
    def norm(value: Any) -> str:
        return " ".join(str(value or "").split()).casefold()

    text = norm(_plain(markup))
    published = {norm(n) for n in published_names}
    published_words = {w for n in published for w in n.split()}
    problems: List[str] = []
    for person in withheld:
        pid = str(person.get("id") or "")
        name = norm(person.get("full_name"))
        # The plain look first: a tree can hold thousands of living people, and a pattern for each is slow.
        if pid and f'p-{pid}"' in markup and re.search(r'(?:id="|#)p-%s"' % re.escape(pid), markup):
            problems.append(f"{pid}: anchor present in the shared file")
        # A one-word name (a surname-only record, say) counts unless a published name contains that word.
        if name and name in text and name not in published and (" " in name or name not in published_words) \
                and re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), text):
            problems.append(f"{pid}: name appears in the shared file")
    for label in labels:
        if label and (label in text or label in markup):
            problems.append(f"proof-only label present: {label!r}")
    return problems
