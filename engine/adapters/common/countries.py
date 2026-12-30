"""The country adapters and what each one offers. Add a country or a capability here (docs/adapter-interfaces.md)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Tuple

from .interfaces import CountryAdapter, SurnameStatistics, check_capability

if TYPE_CHECKING:
    from ...core.place_index import PlaceIndexProvider


def _cz_place_index() -> PlaceIndexProvider:
    from ..cz.ruian import CzRuianProvider
    return CzRuianProvider()


def _cz_surname_statistics() -> SurnameStatistics:
    from ..cz.mvcr_names import provider
    return SurnameStatistics("cz-mvcr", ("obec", "dnar"), provider)


def _fr_place_index() -> PlaceIndexProvider:
    from ..fr.cog import FrCogProvider
    return FrCogProvider()


def _fr_surname_statistics() -> SurnameStatistics:
    from ..fr.insee_noms import provider
    return SurnameStatistics("fr-insee", ("dep", "nat"), provider)


_ADAPTERS = {adapter.code: adapter for adapter in (
    CountryAdapter("cz", "Czechia", _cz_place_index, _cz_surname_statistics),
    CountryAdapter("fr", "France", _fr_place_index, _fr_surname_statistics),
    CountryAdapter("it", "Italy"),
)}


def country_adapters(capability: Optional[str] = None) -> Tuple[CountryAdapter, ...]:
    """Every country adapter, or those with `capability`."""
    if capability is None:
        return tuple(_ADAPTERS.values())
    check_capability(capability)
    return tuple(a for a in _ADAPTERS.values() if a.supports(capability))


def country_adapter(code: str) -> CountryAdapter:
    found = _ADAPTERS.get(code.strip().lower())
    if found is None:
        raise ValueError(f"No adapter for country {code!r}. Available: {', '.join(_ADAPTERS)}")
    return found
