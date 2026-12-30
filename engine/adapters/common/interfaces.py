"""What a country adapter offers, in one typed shape. `countries.py` lists the adapters.

Hosts, pacing, bans, consent and sign-in are not described here: `sources.py` holds them and `brake.py` applies them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Dict, FrozenSet, Mapping, Optional, Sequence, Tuple

if TYPE_CHECKING:
    from ...core.place_index import PlaceIndexProvider

PLACE_INDEX = "place_index"
SURNAME_STATISTICS = "surname_statistics"
CAPABILITIES = (PLACE_INDEX, SURNAME_STATISTICS)

# {line: names} -> {line: figures}, in one call, so that each source file is read once
SurnameFigures = Callable[[Mapping[Any, Sequence[str]]], Dict[Any, Dict[str, Any]]]


class UnsupportedCapability(ValueError):
    """The country has an adapter, but not for this."""

    def __init__(self, country: str, name: str, capability: str) -> None:
        super().__init__(f"The {name} adapter ({country}) has no {capability}.")
        self.country = country
        self.capability = capability


@dataclass(frozen=True)
class SurnameStatistics:
    """Published counts of people per surname, read from files the user downloaded."""

    provider: str                       # the name stored with the figures
    files: Tuple[str, ...]              # what each path passed to `load` is, in order
    load: Callable[..., SurnameFigures]


@dataclass(frozen=True)
class CountryAdapter:
    """One country. Each loader imports its module only when asked."""

    code: str    # as in project.json -> adapters
    name: str
    load_place_index: Optional[Callable[[], PlaceIndexProvider]] = None
    load_surname_statistics: Optional[Callable[[], SurnameStatistics]] = None

    @property
    def capabilities(self) -> FrozenSet[str]:
        return frozenset(c for c in CAPABILITIES if getattr(self, "load_" + c) is not None)

    def supports(self, capability: str) -> bool:
        return check_capability(capability) in self.capabilities

    def place_index(self) -> PlaceIndexProvider:
        """A new provider for the country's offline list of places."""
        if self.load_place_index is None:
            raise UnsupportedCapability(self.code, self.name, PLACE_INDEX)
        return self.load_place_index()

    def surname_statistics(self) -> SurnameStatistics:
        if self.load_surname_statistics is None:
            raise UnsupportedCapability(self.code, self.name, SURNAME_STATISTICS)
        return self.load_surname_statistics()


def check_capability(capability: str) -> str:
    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r}. Known: {', '.join(CAPABILITIES)}")
    return capability
