"""What a country adapter offers, in one typed shape. `countries.py` lists the adapters.

Hosts, pacing, bans, consent and sign-in are not described here: `sources.py` holds them and `brake.py` applies them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, ContextManager, Dict, FrozenSet, Mapping, Optional, Sequence, Tuple

if TYPE_CHECKING:
    from ...core.place_index import PlaceIndexProvider

OPEN_DATA = "open_data"
PLACE_INDEX = "place_index"
SURNAME_STATISTICS = "surname_statistics"
CAPABILITIES = (OPEN_DATA, PLACE_INDEX, SURNAME_STATISTICS)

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
class OpenDataQuery:
    """Search options. A country ignores the ones it has no use for."""

    datasets: Optional[Sequence[str]] = None        # None searches the country's default datasets
    include_sirene: bool = False
    include_elus: bool = False
    place_index: Optional[PlaceIndexProvider] = None   # only a built index
    place_index_path: Optional[str] = None


def _no_counts(data_dir: str, surnames: Sequence[str]) -> Dict[str, int]:
    return {}


@dataclass(frozen=True)
class OpenData:
    """Published registers the user downloaded, searched on disk."""

    folder: str                                     # the default folder's name in ~/data
    status: Callable[[str], Dict[str, Any]]         # what the data folder holds
    # Opens the place index for one search, given the path the user named: the provider (None when not built) and the
    # path to pass to its lookups. A session opened here ends with the search and belongs to the thread that runs it.
    place_index: Callable[[Optional[str]], ContextManager[Tuple[Optional[PlaceIndexProvider], Optional[str]]]]
    search: Callable[[str, Sequence[str], OpenDataQuery], Dict[str, Any]]
    national_counts: Callable[[str, Sequence[str]], Dict[str, int]] = _no_counts   # people per surname


@dataclass(frozen=True)
class CountryAdapter:
    """One country. Each loader imports its module only when asked."""

    code: str    # as in project.json -> adapters
    name: str
    load_place_index: Optional[Callable[[], PlaceIndexProvider]] = None
    load_surname_statistics: Optional[Callable[[], SurnameStatistics]] = None
    load_open_data: Optional[Callable[[], OpenData]] = None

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

    def open_data(self) -> OpenData:
        if self.load_open_data is None:
            raise UnsupportedCapability(self.code, self.name, OPEN_DATA)
        return self.load_open_data()

    def surname_statistics(self) -> SurnameStatistics:
        if self.load_surname_statistics is None:
            raise UnsupportedCapability(self.code, self.name, SURNAME_STATISTICS)
        return self.load_surname_statistics()


def check_capability(capability: str) -> str:
    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r}. Known: {', '.join(CAPABILITIES)}")
    return capability
