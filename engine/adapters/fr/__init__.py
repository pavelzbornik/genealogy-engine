"""French genealogy archive adapters (IIIF, tables decennales, FranceArchives, mairies, Geneanet GEDCOM diff)."""
from __future__ import annotations

from .iiif import (
    IiifCanvas,
    IiifManifest,
    build_image_url,
    download_canvases,
    fetch_manifest,
    manifest_to_volume_entry,
    parse_manifest,
)
from .tables_decennales import (
    census_years,
    match_td_entries,
    normalize_fr_surname,
    tables_decennales_windows,
)
from .francearchives import (
    conscription_class,
    departement_of,
    francearchives_search_url,
    memoire_des_hommes_url,
    military_class_year,
    parse_francearchives_results,
)
from .mairies import (
    generate_mairie_letter,
    legal_access_status,
)
from .geneanet_diff import (
    diff_geneanet_gedcom,
    format_diff_markdown,
    parse_gedcom_file,
)
from .geocoder import (
    geocode_french_places,
    lookup_commune_coords,
)
from . import geneabank_catalog, ligeo

__all__ = [
    "IiifCanvas",
    "IiifManifest",
    "build_image_url",
    "download_canvases",
    "fetch_manifest",
    "manifest_to_volume_entry",
    "parse_manifest",
    "census_years",
    "match_td_entries",
    "normalize_fr_surname",
    "tables_decennales_windows",
    "conscription_class",
    "departement_of",
    "francearchives_search_url",
    "memoire_des_hommes_url",
    "military_class_year",
    "parse_francearchives_results",
    "generate_mairie_letter",
    "legal_access_status",
    "diff_geneanet_gedcom",
    "format_diff_markdown",
    "parse_gedcom_file",
    "geocode_french_places",
    "lookup_commune_coords",
    "geneabank_catalog",
    "ligeo",
]
