"""The country adapters and what each one offers. Add a country or a capability here (docs/adapter-interfaces.md)."""
from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any, Dict, Iterator, Optional, Sequence, Tuple

from .interfaces import CountryAdapter, OpenData, OpenDataQuery, SurnameStatistics, check_capability

if TYPE_CHECKING:
    from ...core.place_index import PlaceIndexProvider


def _cz_place_index() -> PlaceIndexProvider:
    from ..cz.ruian import CzRuianProvider
    return CzRuianProvider()


def _cz_surname_statistics() -> SurnameStatistics:
    from ..cz.mvcr_names import provider
    return SurnameStatistics("cz-mvcr", ("obec", "dnar"), provider)


def _cz_open_data() -> OpenData:
    from ...core.place_index import get_place_index_provider
    from ..cz import open_data as cz

    @contextlib.contextmanager
    def place_index(path: Optional[str]) -> Iterator[Tuple[Optional[PlaceIndexProvider], Optional[str]]]:
        provider = get_place_index_provider("cz")   # `path` names a French index
        yield (provider if provider and provider.is_built() else None), None

    def search(data_dir: str, surnames: Sequence[str], query: OpenDataQuery) -> Dict[str, Any]:
        return cz.search_cz_open_data(data_dir, surnames, datasets=query.datasets or cz.DEFAULT_CZ_DATASETS,
                                      place_provider=query.place_index, place_index_path=query.place_index_path)

    return OpenData("czech-open-data", cz.cz_cache_status, place_index, search)


def _fr_place_index() -> PlaceIndexProvider:
    from ..fr.cog import FrCogProvider
    return FrCogProvider()


def _fr_surname_statistics() -> SurnameStatistics:
    from ..fr.insee_noms import provider
    return SurnameStatistics("fr-insee", ("dep", "nat"), provider)


def _fr_open_data() -> OpenData:
    from ...core.place_index import get_place_index_provider
    from ..fr import open_data as fr
    from ..fr.cog import FrCogProvider

    @contextlib.contextmanager
    def place_index(path: Optional[str]) -> Iterator[Tuple[Optional[PlaceIndexProvider], Optional[str]]]:
        registered = get_place_index_provider("fr")
        provider = FrCogProvider() if path or (registered and registered.is_built()) else None
        if provider is None or not provider.is_built(path):
            yield None, path
            return
        with provider.session(path):
            yield provider, path

    def search(data_dir: str, surnames: Sequence[str], query: OpenDataQuery) -> Dict[str, Any]:
        return fr.search_fr_open_data(data_dir, surnames, include_sirene=query.include_sirene,
                                      include_elus=query.include_elus, cog_provider=query.place_index,
                                      cog_index_path=query.place_index_path)

    return OpenData("french-open-data", fr.fr_cache_status, place_index, search, fr.load_fr_surname_counts)


_ADAPTERS = {adapter.code: adapter for adapter in (
    CountryAdapter("cz", "Czechia", _cz_place_index, _cz_surname_statistics, _cz_open_data),
    CountryAdapter("fr", "France", _fr_place_index, _fr_surname_statistics, _fr_open_data),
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


def surname_statistics(provider: str) -> SurnameStatistics:
    """The statistics stored under `provider`, such as `fr-insee`."""
    found = {s.provider: s for s in (a.surname_statistics() for a in country_adapters("surname_statistics"))}
    if provider not in found:
        raise ValueError(f"No surname statistics from {provider!r}. Available: {', '.join(found)}")
    return found[provider]
