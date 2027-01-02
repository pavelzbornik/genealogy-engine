"""Canonical Book IR (Intermediate Representation) builder over engine.sqlite.

Single source of truth: reads persons, person_computed, relationships, events,
records, volumes, places, addresses, branches, surnames, stories, documents,
research_items, and workspace crop media with strict living-person privacy.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from typing import TYPE_CHECKING, Any, Collection, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import unquote

from . import branches
from .restricted import restricted_evidence
from .publication_privacy import (WithheldNames, clearance_problems, is_restricted, is_withheld, living_record_rules,
                                  officiant_links, restricted_events)
from .book_coverage import Coverage, coverage, snapshot_husbands, snapshot_people
from .book_metadata import PUBLICATION, edition_text, validate_stories
from .book_geography import Geography, geography
from .book_reading import Reading, select_reading
from .calendars import fold_ascii
from .layout import find_media
from .story_markdown import atx_heading, story_blocks
from .year_text import life_years as life_text, year_text, year_word

if TYPE_CHECKING:
    from .book_branches import BranchPage

DEFAULT_SKIP_SECTIONS = {"dnes", "today", "aujourd'hui", "aujourdhui"}

LOCALE_STRINGS: Dict[str, Dict[str, str]] = {
    "cs": {
        "selection_note": "Uvedeni jsou jen lidé vytištění v tomto vydání, ostatní v něm nejsou.",
        "side_story": "Na okraj vyprávění",
        "people_unit": "os.",
        "quote": "„{}“",
        "places_map": "Místa v příběhu",
        "endpoints": "Spojnice označuje místa narození a úmrtí. Průběh cesty není znám.",
        "residents": "Nositelé podle desetiletí narození",
        "births": "Narození podle desetiletí",
        "possible": "Možný výklad",
        "born": "*",
        "married": "×",
        "died": "†",
        "living_person": "Žijící osoba",
        "restricted_person": "Chráněná osoba",
        "restricted_descendants": "Další chránění potomci ({n}) — osobní údaje neuvádíme.",
        "restricted_note": "Vynechány jsou i údaje osob, jejichž záznamy nesou omezení zveřejnění.",
        "living_privacy": "soukromí",
        "living_descendants": "Další žijící potomci ({n}) — osobní údaje žijících osob neuvádíme.",
        "book_kicker": "Rodová kronika",
        "toc_title": "Obsah knihy",
        "act_opening": "Úvod a orientace",
        "act_chronicle": "Část I · Kronika a příběhy",
        "act_archive": "Část II · Rodopis, prameny a rejstřík",
        "privacy_note": "Osobní údaje žijících osob jsou z důvodu ochrany soukromí vynechány.",
        "fan_title": "Vějíř předků",
        "fan_sub": "Od středu k okraji čtěte pět generací. Číslo K odkazuje na osobu ve vývodu.",
        "horizon_title": "Horizont generací",
        "horizon_sub": "Počty zmapovaných přímých předků v každé generaci (tmavá = archivně doloženo).",
        "master_plate_title": "Hlavní list vývodu (Generace 1–4)",
        "chapter_plate_title": "Rodokmen kapitoly (4 generace)",
        "deep_plates_title": "Navazující listy hlubších generací",
        "deep_tails_title": "Souhrn drobných hlubších větví",
        "river_title": "Časová řeka hlavních větví",
        "surname_kicker": "O jméně a čase",
        "map_kicker": "Geografické těžiště",
        "carriers": "nositelů",
        "plates_heading": "Archivní desky",
        "plate_label": "Deska",
        "plate_translation": "Překlad",
        "plate_transcription": "Přepis",
        "story_parent": "Rodič",
        "story_children": "Potomci",
        "open_original": "otevřít originál",
        "ancestor_prefix": "K",
        "archive": "Archiv",
        "unknown_name": "Jméno neznámé",
        "outlines": "Hranice",
        "continued": "pokračování",
        "register_privacy": "Žijící osoby nejsou ve vývodu uvedeny.",
        "paternal_side": "Otcova strana",
        "maternal_side": "Matčina strana",
        "register_ancestors": "Vývod z předků (Kekulé)",
        "lineage_register": "Předci a jejich nejbližší",
        "relatives": "P označuje další manžele, manželky a děti předků.",
        "parents": "Rodiče",
        "register_descendants": "Rozrod (d’Aboville)",
        "unlinked_heading": "Další zmapované rodiny a zmínky téhož příjmení",
        "questions_heading": "Otevřené badatelské otázky",
        "sources_heading": "Chronologický rejstřík archivních pramenů",
        "index_persons": "Rejstřík osob",
        "index_places": "Rejstřík obcí",
        "chapter_word": "Kapitola",
        "chapter_short": "Kap.",
        "plate_short": "List",
        "generation": "Generace",
        "doc_status": "doloženo",
        "prob_status": "pravděpodobné",
        "fam_status": "rodinná paměť",
        "unverified_status": "neověřeno",
        "col_no": "Č.",
        "col_date": "Datum",
        "col_record": "Zápis",
        "col_archive": "Archiv / kniha",
        "addenda_title": "Rodinné doplňky a poznámky",
    },
    "fr": {
        "selection_note": "Seules les personnes imprimées dans cette édition sont listées ; les autres n’y figurent pas.",
        "side_story": "En marge du récit",
        "people_unit": "pers.",
        "quote": "«\u00a0{}\u00a0»",
        "places_map": "Les lieux du récit",
        "endpoints": "La ligne relie la naissance au décès. Le trajet reste inconnu.",
        "residents": "Résidents par décennie de naissance",
        "births": "Naissances par décennie",
        "possible": "Hypothèse",
        "born": "°",
        "married": "×",
        "died": "+",
        "living_person": "Personne vivante",
        "restricted_person": "Personne protégée",
        "restricted_descendants": "Autres descendants protégés ({n}) — données personnelles omises.",
        "restricted_note": "Les données des personnes dont la fiche porte une restriction de diffusion sont aussi omises.",
        "living_privacy": "privé",
        "living_descendants": "Autres descendants vivants ({n}) — données personnelles omises.",
        "book_kicker": "Chronique familiale",
        "toc_title": "Table des matières",
        "act_opening": "Introduction et repères",
        "act_chronicle": "Partie I · Chronique et récits",
        "act_archive": "Partie II · Généalogie, sources et index",
        "privacy_note": "Les données personnelles des personnes vivantes sont omises par respect de la vie privée.",
        "fan_title": "Éventail des ancêtres",
        "fan_sub": "Cinq générations du centre vers le bord. Les numéros Sosa renvoient au registre.",
        "horizon_title": "Horizon des générations",
        "horizon_sub": "Nombre d'ancêtres directs recensés par génération (foncé = documenté par les archives).",
        "master_plate_title": "Tableau principal d'ascendance (Générations 1–4)",
        "chapter_plate_title": "Tableau d'ascendance du chapitre (4 générations)",
        "deep_plates_title": "Tableaux de suite des générations anciennes",
        "deep_tails_title": "Synthèse des petites branches anciennes",
        "river_title": "Chronologie des branches principales",
        "surname_kicker": "Origine du patronyme",
        "map_kicker": "Répartition géographique",
        "carriers": "porteurs / naissances",
        "plates_heading": "Planches d'archives",
        "plate_label": "Planche",
        "plate_translation": "Traduction",
        "plate_transcription": "Transcription",
        "story_parent": "Parent",
        "story_children": "Enfants",
        "open_original": "ouvrir l'original",
        "ancestor_prefix": "Sosa",
        "archive": "Archives",
        "unknown_name": "Nom inconnu",
        "outlines": "Limites administratives",
        "continued": "suite",
        "register_privacy": "Les personnes vivantes ne figurent pas dans cette table.",
        "paternal_side": "Côté paternel",
        "maternal_side": "Côté maternel",
        "register_ancestors": "Table d'ascendance (Sosa-Stradonitz)",
        "lineage_register": "Ascendance et proches",
        "relatives": "P désigne les proches sans numéro Sosa (conjoints et enfants).",
        "parents": "Parents",
        "register_descendants": "Descendance (d'Aboville)",
        "unlinked_heading": "Autres familles et mentions du même patronyme",
        "questions_heading": "Pistes et questions ouvertes",
        "sources_heading": "Registre chronologique des sources",
        "index_persons": "Index des personnes",
        "index_places": "Index des lieux",
        "chapter_word": "Chapitre",
        "chapter_short": "Ch.",
        "plate_short": "Tab.",
        "generation": "Génération",
        "doc_status": "documenté",
        "prob_status": "probable",
        "fam_status": "mémoire familiale",
        "unverified_status": "à vérifier",
        "col_no": "N°",
        "col_date": "Date",
        "col_record": "Acte",
        "col_archive": "Archives / registre",
        "addenda_title": "Notes familiales et ajouts",
    },
    "en": {
        "selection_note": "Only people printed in this edition are listed; others are not included.",
        "side_story": "Side story",
        "people_unit": "people",
        "quote": "“{}”",
        "places_map": "Places in this story",
        "endpoints": "The line connects birth and death places. The route is unknown.",
        "residents": "Residents by birth decade",
        "births": "Births by decade",
        "possible": "Possible meaning",
        "born": "b.",
        "married": "m.",
        "died": "d.",
        "living_person": "Living person",
        "restricted_person": "Protected person",
        "restricted_descendants": "Additional protected descendants ({n}) — personal details omitted.",
        "restricted_note": "Details of people whose records carry a privacy restriction are also omitted.",
        "living_privacy": "private",
        "living_descendants": "Additional living descendants ({n}) — personal details omitted.",
        "book_kicker": "Family Chronicle",
        "toc_title": "Contents",
        "act_opening": "Opening & Orientation",
        "act_chronicle": "Part I · Chronicle & Stories",
        "act_archive": "Part II · Genealogy, Sources & Index",
        "privacy_note": "Personal details of living individuals are omitted for privacy.",
        "fan_title": "Ancestor fan",
        "fan_sub": "Read five generations from the centre out. Ahnentafel numbers link to the ancestor register.",
        "horizon_title": "Generational Horizon",
        "horizon_sub": "Known direct ancestors per generation (dark = archivelly documented).",
        "master_plate_title": "Master Pedigree Plate (Generations 1–4)",
        "chapter_plate_title": "Chapter Pedigree Plate (4 Generations)",
        "deep_plates_title": "Continuation Pedigree Plates",
        "deep_tails_title": "Deep Lineage Tails Summary",
        "river_title": "Branch Timeline River",
        "surname_kicker": "Surname & Time",
        "map_kicker": "Geographic Distribution",
        "carriers": "bearers",
        "plates_heading": "Archival Plates",
        "plate_label": "Plate",
        "plate_translation": "Translation",
        "plate_transcription": "Transcription",
        "story_parent": "Parent",
        "story_children": "Children",
        "open_original": "open original",
        "ancestor_prefix": "Ahnentafel",
        "archive": "Archive",
        "unknown_name": "Name unknown",
        "outlines": "Outlines",
        "continued": "continued",
        "register_privacy": "Living people are omitted from this register.",
        "paternal_side": "Paternal side",
        "maternal_side": "Maternal side",
        "register_ancestors": "Ancestor register (Ahnentafel)",
        "lineage_register": "Ancestors and close relatives",
        "relatives": "P marks partners and children without an ancestor number.",
        "parents": "Parents",
        "register_descendants": "Descendant Register (d'Aboville)",
        "unlinked_heading": "Additional Families & Unlinked Mentions",
        "questions_heading": "Open Research Questions",
        "sources_heading": "Chronological Source Register",
        "index_persons": "Index of Persons",
        "index_places": "Index of Places",
        "chapter_word": "Chapter",
        "chapter_short": "Ch.",
        "plate_short": "Pl.",
        "generation": "Generation",
        "doc_status": "documented",
        "prob_status": "probable",
        "fam_status": "family memory",
        "unverified_status": "unverified",
        "col_no": "No.",
        "col_date": "Date",
        "col_record": "Record",
        "col_archive": "Archive / volume",
        "addenda_title": "Family Addenda & Notes",
    },
}


def strings_for(locale: str) -> Dict[str, str]:
    loc = (locale or "cs").lower().split("-")[0]
    return {**LOCALE_STRINGS.get(loc, LOCALE_STRINGS["en"]), "locale": loc}


def _fold(s: Any) -> str:
    return fold_ascii(str(s or "")).lower().strip()


def _person_date(p: Dict[str, Any], kind: str, locale: str) -> str:
    """The birth or death date of a person, with the word for a rough one: "asi 1786", "avant 03/1847"."""
    precision, year = p.get(f"{kind}_precision"), p[f"{kind}_year"]
    if precision == "range":
        return year_text(year, precision, p.get(f"{kind}_year_end"), locale)
    word = year_word(precision, locale)
    date = _fmt_date(p[f"{kind}_date"], year, locale)
    return f"{word}\u00a0{date}" if word and date else date


def _fmt_date(date_iso: Optional[str], year: Optional[int], locale: str) -> str:
    if date_iso:
        parts = date_iso.split("-")
        if re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", date_iso) and locale in {"cs", "fr"}:
            month = str(int(parts[1])) if locale == "cs" else parts[1]
            return f"{month}/{parts[0]}"
        if len(parts) == 3:
            try:
                y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
                if locale == "cs":
                    return f"{d}.\u00a0{m}.\u00a0{y}"
                if locale == "fr":
                    months = [
                        "", "janv.", "févr.", "mars", "avr.", "mai", "juin",
                        "juil.", "août", "sept.", "oct.", "nov.", "déc.",
                    ]
                    return f"{d}\u00a0{months[m]}\u00a0{y}" if 1 <= m <= 12 else date_iso
                months_en = [
                    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
                ]
                return f"{d}\u00a0{months_en[m]}\u00a0{y}" if 1 <= m <= 12 else date_iso
            except ValueError:
                return date_iso
        return date_iso
    return str(year) if year else ""


def _darken_hex(hex_c: str, factor: float = 0.78) -> str:
    h = (hex_c or "#B08D57").lstrip("#")
    if len(h) != 6:
        return "#9E3B2B"
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"#{int(r * factor):02x}{int(g * factor):02x}{int(b * factor):02x}"
    except ValueError:
        return "#9E3B2B"


def _print_name(value):
    """Clean import placeholders without changing the underlying person."""
    text = (value or "").strip()
    if re.fullmatch(r"[? ….-]*|[xX]", text):
        return ""
    text = re.sub(r"^[xX?] +", "", text)
    return " ".join(word.title() if (word.isupper() or word.islower()) and len(word) > 2
                    and word.lower() not in {"st.", "ml.", "jr.", "sr.", "van", "von", "des", "dit", "der", "del", "della"}
                    and not re.fullmatch(r"[IVXLCDM]+\.?", word) else word
                    for word in text.split())


def _reader_name(row, locale):
    from .unnamed import reader_label

    return reader_label(_print_name(row["full_name"]), row.get("reader_facts_json"), locale)


def _accent_count(name):
    return sum(bool(unicodedata.combining(ch)) for ch in unicodedata.normalize("NFD", name))


def _index_name(person):
    surname = (person["surname"] or "").strip()
    given = _print_name(person["given_name"])
    full = _print_name(person["full_name"])
    if not full and not given and not _print_name(surname):
        return ""
    suffix = ""
    if surname.lower() in {"st.", "ml.", "jr.", "sr."} or re.fullmatch(r"\([^()]+\)|\[\?\]", surname):
        # Imports can put a trailing alias or uncertainty marker in the surname field.
        if " " not in given or re.match(r"^(?:otec|matka|père de|mère de|father of|mother of) ", given, re.I):
            return full or given
        suffix = " " + surname
        given, _, surname = given.rpartition(" ")
    surname = "" if surname == "—" else _print_name(surname)
    if not surname:
        return full or given
    # Compare without accents, but keep the spelling from the displayed name.
    base = re.sub(r"\s+(?:\([^()]*\)|\[\?\])$", "", surname)
    core = re.sub(r"\s+(?:\([^()]*\)|\[\?\])$", "", given)
    words = len(base.split())
    tail = core.rsplit(" ", words)
    candidate = " ".join(tail[-words:])
    if _fold(candidate) == _fold(base):
        if _accent_count(base) >= _accent_count(candidate):
            candidate = base
        surname = candidate + surname[len(base):]
        suffix = given[len(core):] + suffix
        given = " ".join(tail[:-words])
    return surname + (f", {given}" if given else "") + suffix


def _portal_label(url: str, locale: str) -> str:
    if not url:
        return ""
    u = url.lower()
    for needle, label in (
        ("ceskearchivy.cz", "SOA Třeboň"),
        ("portafontium.eu", "Porta fontium"),
        ("ebadatelna.soapraha.cz", "SOA Praha"),
        ("actapublica.eu", "Acta Publica"),
        ("digi.archives.cz", "ZA Opava"),
        ("familysearch.org", "FamilySearch"),
        ("kramerius", "Kramerius"),
        ("matricula-online.eu", "Matricula"),
        ("anno.onb.ac.at", "ANNO"),
        ("archives.isere.fr", "AD Isère"),
        ("archives.rhone.fr", "AD Rhône"),
        ("archives.savoie.fr", "AD Savoie"),
        ("filae.com", "Filae"),
        ("geneanet.org", "Geneanet"),
        ("archive.org", "Archive.org"),
    ):
        if needle in u:
            return label
    return strings_for(locale)["archive"]


@dataclass
class PedigreeSlot:
    kekule: int
    person_id: Optional[str]
    name: str
    years: str
    place: str
    color: str
    is_living: bool = False
    is_empty: bool = False
    link_label: str = ""
    link_href: str = ""


@dataclass
class PedigreePlate:
    plate_id: str
    plate_no: int
    title: str
    subtitle: str
    root_kekule: int
    breadcrumb: str
    columns: List[List[PedigreeSlot]]  # Always 4 columns: 1, 2, 4, 8 slots


@dataclass
class DeepTailItem:
    root_kekule: int
    root_name: str
    root_years: str
    ancestors: List[Tuple[int, str, str, str]]  # (kekule, name, years, place)


@dataclass
class FanWedge:
    gen: int
    index: int
    kekule: int
    color: str
    occupied: bool
    name: str = ""
    years: str = ""
    anchor: str = ""


@dataclass
class HorizonRow:
    gen: int
    known: int
    possible: int
    documented: int
    other: int
    earliest_year: str
    milestone: str


@dataclass
class RiverBranch:
    title: str
    subtitle: str
    start_year: int
    end_year: int
    count_label: str
    href: str
    is_direct: bool = False


@dataclass
class SurnameProfile:
    display_name: str
    variants: List[str]
    meaning: str
    category: str
    origin_text: str
    origin_sources: List[str]
    provider: str
    total: int
    by_name: List[Tuple[str, int]]
    regions: Dict[str, int]
    top_regions: List[Tuple[str, int]]
    decades: List[Tuple[str, int]]
    geo_file: Optional[str]
    edition: str = ""
    attribution: str = ""
    possible: bool = False
    unit: str = ""
    period: Tuple[int, ...] = ()
    coverage: Optional[Coverage] = None
    line_slug: str = ""


@dataclass
class ArchivalPlate:
    plate_no: int
    record_id: str
    source_no: int
    title: str
    date_str: str
    volume: str
    summary: str
    url: str
    portal: str
    crop_path: str
    boxes: List[List[float]] = field(default_factory=list)
    text: str = ""
    text_kind: str = ""  # "translation" or "transcription", empty without text


@dataclass
class StoryBlock:
    title: str
    lead: str
    pull_quote: str
    paragraphs: List[Tuple[str, str]]  # (kind: 'h2'|'p', raw_md_text)
    maps: Geography = field(default_factory=Geography)
    path: str = ""
    side_key: str = ""
    story_id: str = ""
    role: str = ""
    lineage: str = ""
    branch: str = ""
    order: int = 1000
    map_headings: Dict[str, str] = field(default_factory=dict)


@dataclass
class BookChapter:
    chapter_id: str
    ordinal: int
    title: str
    subtitle: str
    years_span: str
    places_summary: str
    color: str
    opener_crop: Optional[str]
    opener_caption: str
    stories: List[StoryBlock]
    surname_profile: Optional[SurnameProfile]
    pedigree_plate: Optional[PedigreePlate]
    archival_plates: List[ArchivalPlate]
    person_ids: List[str]
    geo: Geography = field(default_factory=Geography)
    branch_id: str = ""


@dataclass
class BioEntry:
    anchor_id: str
    number: str
    gen: int
    name: str
    vital_line: str
    details: str
    status: str
    is_direct: bool
    source_refs: List[Tuple[int, str]]  # (source_no, url)
    living_children_count: int = 0
    restricted_children_count: int = 0
    implex_note: str = ""
    kekule: int = 0
    parent_links: List[Tuple[str, str]] = field(default_factory=list)
    partners: List[str] = field(default_factory=list)
    tree_details: Optional[str] = None
    tree_years: str = ""
    # Eligible parents may provide context without a biography in a surname book.
    tree_parents: Dict[str, str] = field(default_factory=dict)


@dataclass
class RegisterGroup:
    group_id: str
    title: str
    subtitle: str
    kind: str  # 'ancestors' | 'lineage' | 'descendants' | 'unlinked'
    entries: List[BioEntry]
    families: Dict[int, Tuple[str, str]] = field(default_factory=dict)
    side_names: Dict[int, str] = field(default_factory=dict)


@dataclass
class ResearchQuestion:
    q_no: int
    title: str
    detail: str


@dataclass
class SourceEntry:
    source_no: int
    record_id: str
    date_str: str
    year: Optional[int]
    title: str
    volume: str
    archive: str
    url: str
    portal: str


@dataclass
class BookModel:
    scope: str
    target: Optional[str]
    locale: str
    title: str
    subtitle: str
    years_span: str
    epigraph_text: str
    epigraph_source: str
    cover_crop: Optional[str]
    cover_crop_caption: str
    total_persons_in_scope: int
    max_generation: int
    lineages_legend: List[Tuple[str, str, int, str, str]]  # (name, color, max_gen, earliest_yr, href)
    fan_wedges: List[FanWedge]
    horizon_rows: List[HorizonRow]
    river_branches: List[RiverBranch]
    river_min_year: int
    river_max_year: int
    branch_page: Optional[BranchPage]      # takes the river's place when the lineage has branches to show
    opening_surname: Optional[SurnameProfile]
    master_plate: Optional[PedigreePlate]
    chapters: List[BookChapter]
    register_groups: List[RegisterGroup]
    pedigree_plates: List[PedigreePlate]  # All 4-gen plates (master + chapter + deep)
    deep_plates: List[PedigreePlate]
    deep_tails: List[DeepTailItem]
    research_questions: List[ResearchQuestion]
    sources: List[SourceEntry]
    source_no_by_record: Dict[str, int]
    person_anchor_by_slug: Dict[str, str]
    person_index: List[Tuple[str, str, str]]  # (sort_name, display_label, anchor_id)
    place_index: List[Tuple[str, List[str]]]  # (place_name, [anchor_ids])
    glossary: Dict[str, str] = field(default_factory=dict)
    opening_geo: Geography = field(default_factory=Geography)
    privacy_warnings: List[str] = field(default_factory=list)
    restricted_count: int = 0
    rendition: str = "proof"
    left_out_ancestors: int = 0
    restricted_event_count: int = 0  # event kinds the source restricted, summed over people in scope
    # For the shared rendition's clearance check: who must leave no trace, and names published people carry.
    withheld_people: List[Dict[str, str]] = field(default_factory=list)
    published_names: Set[str] = field(default_factory=set)
    living_records: List[Dict[str, Any]] = field(default_factory=list)  # what this book did with records of living people
    # For the clearance check: every record of the tree that must not be printed in full, and the links no page may have.
    guarded_records: List[Dict[str, Any]] = field(default_factory=list)
    withheld_urls: Set[str] = field(default_factory=set)
    plates_without_text: List[str] = field(default_factory=list)  # their text names, or concerns, a withheld person
    registered_children: Dict[str, List[str]] = field(default_factory=dict)
    reading: Reading = field(default_factory=Reading)


def _load_project_config(con: sqlite3.Connection) -> Dict[str, Any]:
    row = con.execute("SELECT value FROM _meta WHERE key = 'project_json'").fetchone()
    if row and row[0]:
        try:
            return json.loads(row[0])
        except ValueError:
            pass
    raise ValueError("Missing or invalid project metadata. Run sync before exporting a book.")


_SECOND_PERSON_REWRITES: Dict[str, List[Tuple[str, str]]] = {
    "cs": [
        (r"\bTvůj předek\b", "Přímý předek"),
        (r"\btvůj předek\b", "přímý předek"),
        (r"\bTvého předka\b", "Přímého předka"),
        (r"\btvého předka\b", "přímého předka"),
        (r"\bTvůj rod\b", "Rod"),
        (r"\btvůj rod\b", "rod"),
        (r"\bTvého rodu\b", "Rodu"),
        (r"\btvého rodu\b", "rodu"),
        (r"\bTví předci\b", "Předci"),
        (r"\btví předci\b", "předci"),
    ],
    "fr": [
        (r"\bTon ancêtre\b", "L'ancêtre direct"),
        (r"\bton ancêtre\b", "l'ancêtre direct"),
        (r"\bTa famille\b", "La famille"),
        (r"\bta famille\b", "la famille"),
    ],
    "en": [
        (r"\bYour ancestor\b", "Direct ancestor"),
        (r"\byour ancestor\b", "direct ancestor"),
        (r"\bYour family\b", "The family"),
        (r"\byour family\b", "the family"),
    ],
}


def _generalize_prose(text: str, locale: str, custom_replacements: Sequence[Tuple[str, str]] = ()) -> str:
    """Neutralize 2nd-person website wording into general 3rd-person book prose."""
    out = text
    for pat, repl in _SECOND_PERSON_REWRITES.get(locale, ()):
        out = re.sub(pat, repl, out)
    for old, new in custom_replacements:
        if old:
            out = out.replace(old, new)
    return out


STORY_ROUTE = re.compile(r"/(?:recits|stories|pribehy)/([^/\s)]+/[^/\s)]+)/?")
PERSON_ROUTE = re.compile(r"/(?:osoba|pribuzny|person|relative|personne|parent)/([^/\s)]+)/?")
RECORD_ROUTE = re.compile(r"/(?:zdroj|record|acte)/([^/\s)]+)/?")


def linked_ids(paragraph: str, route: re.Pattern) -> List[str]:
    return [match[1] for url in re.findall(r"\]\(([^)]+)\)", paragraph)
            if (match := route.fullmatch(url.strip()))]


def _maps_without(raw: Optional[str], records: Collection[str]) -> str:
    """A place's maps without those that are the scan of one of these records."""
    maps = json.loads(raw or "[]") or []
    return json.dumps([m for m in maps if m.get("img") not in records]) if records else raw or "[]"


def cited_records(paragraph: str) -> List[str]:
    """Record IDs in reading order, using the same local links as the book."""
    return linked_ids(paragraph, RECORD_ROUTE)


def _entry_boxes(raw: Optional[str]) -> List[List[float]]:
    """The boxes that mark a record's entry on its scan, as fractions of the picture. Damaged ones are left out."""
    try:
        boxes = json.loads(raw or "[]")
    except ValueError:
        return []
    return [box for box in (boxes if isinstance(boxes, list) else ())
            if isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) for v in box)
            and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1]


@lru_cache(maxsize=8)
def _by_opening(names):
    """{the first three letters: the casefolded names that start with them}. Shorter names stand under ''."""
    result = defaultdict(list)
    for name in {name.casefold() for name in names if name}:
        result[name[:3] if len(name) >= 3 else ""].append(name)
    return dict(result)


def _private_text(text, names, slugs):
    """`names` is best a frozenset: it is prepared once for the whole book."""
    if any(part in slugs for part in re.findall(r"/([^/\s?#)]+)", text)):
        return True
    folded, openings = text.casefold(), _by_opening(frozenset(names))
    found = {folded[i:i + 3] for i in range(len(folded) - 2)} & openings.keys()
    return any(name in folded for opening in (*found, "") for name in openings.get(opening, ()))


def _parse_story_markdown(
    raw: str,
    living_only_names: Set[str],
    living_slugs: Set[str],
    locale: str = "cs",
    proband_given_names: Set[str] = frozenset(),
    custom_replacements: Sequence[Tuple[str, str]] = (),
    edition: str = "general",
    overrides: Optional[Dict[str, Any]] = None,
    shared_replacements: Optional[Dict[str, str]] = None,
) -> Tuple[StoryBlock, List[str]]:
    title = ""
    lead = ""
    book_lead = ""
    personal_lead = ""
    overrides = overrides or {}
    body = raw or ""
    skip_sections = set(DEFAULT_SKIP_SECTIONS)
    if body.startswith("---"):
        parts = body.split("---", 2)
        if len(parts) == 3:
            fm, body = parts[1], parts[2]
            for line in fm.splitlines():
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                k = k.strip().lower()
                v = v.strip().strip('"').strip("'")
                if k == "title":
                    title = v
                elif k == "lead":
                    lead = v
                elif k == "personal_lead":
                    personal_lead = v
                elif k == "book_lead":
                    book_lead = v
                elif k == "book_skip_sections":
                    for item in v.split(","):
                        if item.strip():
                            skip_sections.add(_fold(item))

    general = edition == "general" and not overrides.get("neutral")
    stems = [re.sub(r"e([lrn])$", r"\1", name, flags=re.I) for name in proband_given_names if len(name) >= 3]

    def edit(text):
        for old, new in (shared_replacements or {}).items():
            if old:
                text = text.replace(old, new)
        value = _generalize_prose(text, locale, custom_replacements) if general else text
        # Legacy Czech stories sometimes introduce a named grandparent by
        # their relationship to the reader. Keep the person's own name.
        if general and locale == "cs":
            for stem in stems:
                value = re.sub(
                    rf"\b(?:(?i:druhý|druzí) )?{re.escape(stem)}(?:ův|ovi|ovu|ova) "
                    r"(?:(?:pra)?(?:děda|babička|babičku|prarodiče)) (?=\[?[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])",
                    "", value,
                )
        return "" if _private_text(value, living_only_names, living_slugs) else value

    book_lead = overrides.get("general_lead", book_lead)
    chosen_lead = edit((book_lead or lead) if edition == "general" else overrides.get("personal_lead", personal_lead or lead))
    # Compatibility for older reader-specific introductions.
    if general and not book_lead and chosen_lead and proband_given_names:
        lead_f = _fold(chosen_lead)
        for pg in proband_given_names:
            stem = re.sub(r"e([lrn])$", r"\1", _fold(pg))
            if len(stem) >= 3 and re.search(rf"\bpo\s+{re.escape(stem)}\w*", lead_f):
                chosen_lead = ""
                break

    blocks = story_blocks(body)
    paragraphs: List[Tuple[str, str]] = []
    pull_quote = ""
    skipping = False
    warnings: List[str] = []

    for blk in blocks:
        blk = blk.strip()
        if not blk:
            continue
        atx = atx_heading(blk) if "\n" not in blk else None
        if atx and atx[0] == 1 and not paragraphs and (not title or _fold(atx[1]) == _fold(title)):
            title = title or atx[1]  # the document title, printed as the story heading
            continue
        if atx:
            heading = atx[1]
            if _fold(heading) in skip_sections:
                skipping = True
                continue
            skipping = False
            heading = edit(overrides.get(edition + "_headings", {}).get(heading, heading))
            if general and locale == "cs" and any(
                _fold(heading).startswith("cesta k " + re.sub(r"e([lrn])$", r"\1", _fold(n)))
                for n in proband_given_names if len(n) >= 3
            ):
                heading = "Další generace"
            if heading:
                paragraphs.append(("h2", heading))
            continue
        if skipping:
            continue
        joined = " ".join(line.strip() for line in blk.splitlines() if line.strip())
        if not joined:
            continue
        # Privacy guardrail: omit paragraphs that link to a living slug or name a living-only person
        if _private_text(joined, living_only_names, living_slugs):
            warnings.append("Living person matched in story. Paragraph omitted.")
            continue
        joined = edit(joined)
        if not joined:
            continue
        if not pull_quote and 60 <= len(joined) <= 165 and not re.match(r"(?:#|[-*+]\s|\d+[.)]\s)", joined):
            plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", joined)
            plain = re.sub(r"\*+", "", plain)
            # Avoid picking research/debugging notes as editorial pull quotes
            if not any(w in plain.lower() for w in ("myheritage", "přehozenými", "chyb", "oprav", "databáz")):
                pull_quote = plain
        paragraphs.append(("p", joined))

    while paragraphs and paragraphs[-1][0] == "h2":
        paragraphs.pop()
    return StoryBlock(title=edit(title), lead=chosen_lead, pull_quote=pull_quote, paragraphs=paragraphs), warnings


def _geo_path_for_provider(provider: str) -> Optional[str]:
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "src", "data", "geo")
    if provider == "cz-mvcr":
        p = os.path.join(base, "cz-orp.json")
        return p if os.path.isfile(p) else None
    if provider == "fr-insee":
        p = os.path.join(base, "fr-departements.json")
        return p if os.path.isfile(p) else None
    return None


def _build_surname_profile(
    line_slug: str,
    display_name: str,
    surnames_map: Dict[str, Dict[str, Any]],
) -> Optional[SurnameProfile]:
    raw = surnames_map.get(line_slug)
    if not raw:
        return None
    origin = raw.get("origin") or {}
    stats = raw.get("stats") or {}
    provider = stats.get("provider") or "cz-mvcr"
    geo_file = _geo_path_for_provider(provider)
    regions_raw = stats.get("regions") or {}
    regions: Dict[str, int] = {}
    for code, cnt in regions_raw.items():
        try:
            regions[str(code)] = int(cnt)
        except (TypeError, ValueError):
            pass

    reg_names: Dict[str, str] = {}
    if geo_file:
        with open(geo_file, "r", encoding="utf-8") as gf:
            gdata = json.load(gf)
        for code, info in (gdata.get("regions") or {}).items():
            reg_names[str(code)] = info.get("name") or str(code)

    top_regions = sorted(
        ((reg_names.get(c, c), n) for c, n in regions.items() if n > 0),
        key=lambda x: (-x[1], x[0]),
    )[:5]

    by_name_raw = stats.get("by_name") or {}
    by_name = sorted(((str(k), int(v)) for k, v in by_name_raw.items()), key=lambda x: -x[1])
    decades_raw = stats.get("decades") or {}
    decades = [(str(k), int(v)) for k, v in sorted(decades_raw.items()) if str(k).isdigit()]

    return SurnameProfile(
        display_name=display_name,
        variants=list(raw.get("variants") or []),
        meaning=str(origin.get("meaning") or ""),
        category=str(origin.get("category") or ""),
        origin_text=str(origin.get("text") or ""),
        origin_sources=[str(s) for s in (origin.get("sources") or [])],
        provider=provider,
        line_slug=line_slug,
        unit=stats.get("unit", ""),
        period=tuple(int(y) for y in (stats.get("period") or []) if str(y).isdigit()),
        total=int(stats.get("total") or 0),
        by_name=by_name,
        regions=regions,
        top_regions=top_regions,
        decades=decades,
        geo_file=geo_file,
        edition=str(stats.get("edition") or ""),
        attribution=gdata.get("attribution", "") if geo_file else "",
        possible=origin.get("status") == "possible",
    )


def coverage_cohort(people: Iterable[Dict[str, Any]], shared: bool) -> List[Dict[str, Any]]:
    """People a surname statistic may count. A shared book counts only people it prints, so its counts reveal no
    one it withholds, living people included. The proof keeps the full calculation."""
    return [p for p in people if not (shared and p.get("withheld"))]


def order_lineage(entries, numbers, parents, spouses, person_sort_key, prefix):
    """Keep ancestors at their local pedigree numbers, close relatives beside their family."""
    anchors = {pid: slots[0] for pid, slots in numbers.items()}
    keys = {}
    for entry in entries:
        pid = entry.anchor_id[2:]
        if pid in numbers:
            entry.kekule = anchors[pid]
            entry.number = f"{prefix} {entry.kekule}"
            aliases = ", ".join(f"{prefix} {n}" for n in numbers[pid][1:])
            if aliases:
                entry.implex_note = f"(= {aliases})"
            family = entry.kekule
        else:
            # Siblings share the slot immediately below their parents.
            families = [anchors[p] // 2 for p in parents[pid] if p in anchors]
            partners = [anchors[p] for p in spouses[pid] if p in anchors]
            family = min(families or partners)
        entry.gen = family.bit_length()
        # Show the anchor first, then any published children, then the parents.
        keys[pid] = (max(1, family), not family, not entry.kekule, person_sort_key(pid), pid)
    entries.sort(key=lambda e: keys[e.anchor_id[2:]])
    relatives = (entry for entry in entries if not entry.kekule)
    for i, entry in enumerate(relatives, 1):
        entry.number = f"P{i}"


def public_questions(con, visible: Set[str], *, include_closed: bool = False) -> Iterable[Tuple[str, str, str]]:
    """Authorized wording for the book. A question needs permission for every person it mentions.

    A finished book may keep an unchanged question that has since closed.
    """
    hidden = {qid for qid, pid in con.execute("SELECT item_id, person_id FROM research_item_persons")
              if pid not in visible}
    for qid, status, title, extra in con.execute(
            "SELECT id, status, public_title, extra_json FROM research_items WHERE public_flag = 1 ORDER BY id"):
        if not include_closed and status in ("uzavreno", "closed", "done"):
            continue
        if qid in hidden or not isinstance(title, str) or not title.strip():
            continue
        try:
            detail = json.loads(extra or "{}").get("public_remaining")
        except (ValueError, AttributeError, TypeError):
            continue
        yield qid, title, detail if isinstance(detail, str) else ""


def build_book_model(
    con: sqlite3.Connection,
    workspace_root: Any,
    scope: str = "family",
    target: Optional[str] = None,
    edition: str = "general",
    editorial: Optional[Dict[str, Any]] = None,
    rendition: str = "proof",
) -> BookModel:
    """Build the complete canonical BookModel from engine.sqlite and workspace media.

    `rendition="proof"` is the author's private review, which labels and counts what was withheld. `"shared"` is
    for other readers: withheld people and the ancestors of restricted people leave no slot, count or note.
    """
    if edition not in ("general", "personal"):
        raise ValueError("Invalid book edition")
    if rendition not in ("proof", "shared"):
        raise ValueError("Invalid book rendition")
    con.row_factory = sqlite3.Row
    root_str = os.fspath(workspace_root)
    cfg = _load_project_config(con)
    locale = str(cfg.get("locale") or "cs").lower().split("-")[0]
    t = strings_for(locale)
    prefix = t["ancestor_prefix"]
    lineages: List[Dict[str, Any]] = [l for l in (cfg.get("lineages") or []) if isinstance(l, dict) and l.get("slug")]

    # 1. Load persons + computed fields
    persons: Dict[str, Dict[str, Any]] = {}
    by_k: Dict[int, Dict[str, Any]] = {}
    by_gen: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    living_names: Set[str] = set()
    deceased_names: Set[str] = set()
    living_slugs: Set[str] = set()

    for r in con.execute("""
        SELECT p.id, p.slug, p.given_name, p.surname, p.maiden_surname, p.full_name, p.sex, p.living_override, p.privacy,
               p.extra_json,
               pc.reader_facts_json, pc.in_main_component, pc.is_direct_ancestor, pc.primary_kekule, pc.all_kekules_json,
               coalesce(pc.is_living, 1) AS is_living, pc.derived_status,
               bp.country AS birth_country, bp.admin_code AS birth_admin,
               pc.birth_place_id, pc.death_place_id, pc.birth_year, pc.birth_date, bp.name AS birth_place,
               pc.birth_precision, pc.birth_year_end, pc.death_precision, pc.death_year_end,
               pc.death_year, pc.death_date, dp.name AS death_place,
               pc.est_birth_min, pc.est_birth_max
        FROM persons p
        LEFT JOIN person_computed pc ON p.id = pc.person_id
        LEFT JOIN places bp ON pc.birth_place_id = bp.id
        LEFT JOIN places dp ON pc.death_place_id = dp.id
    """):
        d = dict(r)
        persons[d["id"]] = d
        d["restricted"] = is_restricted(d)
        d["withheld"] = is_withheld(d)
        # A restricted event is unknown here, so nothing derived from it (an estimate, an era) can stand in for it.
        kinds = d["restricted_kinds"] = restricted_events(d)
        if kinds & {"birth", "baptism"}:
            d.update(birth_precision=None, birth_year_end=None, birth_year=None, birth_date=None, birth_place=None, birth_place_id=None, birth_country=None,
                     birth_admin=None, est_birth_min=None, est_birth_max=None)
        if kinds & {"death", "burial"}:
            d.update(death_precision=None, death_year_end=None, death_year=None, death_date=None, death_place=None, death_place_id=None)
        if d["withheld"]:
            if d["full_name"] and " " in str(d["full_name"]).strip():
                living_names.add(str(d["full_name"]).strip())
            living_slugs.add(str(d["id"]))
            if d["slug"]:
                living_slugs.add(str(d["slug"]).strip())
        else:
            if d["full_name"]:
                deceased_names.add(str(d["full_name"]).strip())
        if not d["withheld"]:
            d["recorded_name"] = _print_name(d["full_name"])
            d["full_name"] = _reader_name(d, locale)
        k_primary = d["primary_kekule"]
        if k_primary is not None:
            all_ks = [int(k_primary)]
            try:
                for ak in json.loads(d["all_kekules_json"] or "[]"):
                    aki = int(ak)
                    if aki not in all_ks:
                        all_ks.append(aki)
            except (ValueError, TypeError):
                pass
            d["_all_kekules"] = all_ks
            for k in all_ks:
                if k not in by_k:
                    by_k[k] = d
            g = int(math.floor(math.log2(int(k_primary)))) + 1
            by_gen[g].append(d)
        else:
            d["_all_kekules"] = []

    # Ancestors above a restricted person: a known grandparent above an empty slot shows that it hides someone.
    above_restricted: Set[str] = set()
    stack = [2 * k + i for k, p in by_k.items() if p["restricted"] for i in (0, 1)]
    while stack:
        k = stack.pop()
        if k in by_k:
            above_restricted.add(by_k[k]["id"])
            stack += [2 * k, 2 * k + 1]
    left_out_ancestors = sum(1 for pid in above_restricted if not persons[pid]["withheld"])
    slots_before = dict(by_k)
    shared = rendition == "shared"
    if shared:
        for pid in above_restricted:
            persons[pid]["withheld"] = True
            persons[pid]["left_out"] = True
        by_k = {k: p for k, p in by_k.items() if not p["withheld"]}
        for g in list(by_gen):
            by_gen[g] = [p for p in by_gen[g] if not p["withheld"]]
            if not by_gen[g]:
                del by_gen[g]  # an empty generation would still show how deep the hidden ancestry goes

    # 2. Load occupations, addresses, marriages, relationships
    hidden_records, hidden_events = restricted_evidence(con)
    occ_by_p: Dict[str, List[str]] = defaultdict(list)
    addr_by_p: Dict[str, List[str]] = defaultdict(list)
    for r in con.execute("""
        SELECT ep.person_id, e.id AS event_id, e.occupation, pl.name AS place, a.house_number
        FROM event_participants ep
        JOIN events e ON e.id = ep.event_id
        LEFT JOIN places pl ON e.place_id = pl.id
        LEFT JOIN addresses a ON e.address_id = a.id
        WHERE e.status = 'accepted'
        ORDER BY e.year
    """):
        if r["event_id"] in hidden_events:
            continue
        pid = r["person_id"]
        if r["occupation"] and r["occupation"] not in occ_by_p[pid]:
            occ_by_p[pid].append(r["occupation"])
        if r["place"] and r["house_number"]:
            loc = f"{r['place']} {r['house_number']}"
            if loc not in addr_by_p[pid]:
                addr_by_p[pid].append(loc)

    children_of: Dict[str, List[str]] = defaultdict(list)
    parents_of: Dict[str, List[str]] = defaultdict(list)
    spouses_of: Dict[str, List[str]] = defaultdict(list)
    for r in con.execute(
        "SELECT kind, from_person_id, to_person_id FROM relationships WHERE status = 'accepted'"
    ):
        if r["kind"] == "parent_child":
            if r["to_person_id"] not in children_of[r["from_person_id"]]:
                children_of[r["from_person_id"]].append(r["to_person_id"])
            if r["from_person_id"] not in parents_of[r["to_person_id"]]:
                parents_of[r["to_person_id"]].append(r["from_person_id"])
        elif r["kind"] in ("spouse", "couple"):
            if r["to_person_id"] not in spouses_of[r["from_person_id"]]:
                spouses_of[r["from_person_id"]].append(r["to_person_id"])
            if r["from_person_id"] not in spouses_of[r["to_person_id"]]:
                spouses_of[r["to_person_id"]].append(r["from_person_id"])

    # 3. Load branches, surnames, stories, public records, research_items
    branches_list: List[Dict[str, Any]] = [
        dict(r) for r in con.execute("SELECT * FROM branches ORDER BY line_slug, id")
    ]
    surnames_map: Dict[str, Dict[str, Any]] = {}
    for r in con.execute("SELECT line_slug, data_json FROM surnames"):
        try:
            surnames_map[r["line_slug"]] = json.loads(r["data_json"] or "{}")
        except ValueError:
            pass

    stories_rows: List[Dict[str, Any]] = [
        dict(r) for r in con.execute("SELECT path, title, body FROM stories ORDER BY path")
    ]

    living_only_names = frozenset(living_names - deceased_names)
    root_pid = str(cfg.get("root_person_id") or "")
    proband_given_names: Set[str] = set()
    if root_pid in persons and persons[root_pid]["withheld"] and persons[root_pid]["given_name"]:
        proband_given_names.update(str(persons[root_pid]["given_name"]).split())
    book_cfg = dict(cfg.get("book") or {})
    book_cfg.update(editorial or {})

    # A line takes its name from its anchor, so a restricted anchor's line keeps its printed name only when a
    # published ancestor carries that exact name. Other forms and people outside the ancestry never vouch for it.
    published_surnames = {_fold(p[key]).removesuffix(" (?)") for p in persons.values()
                          if not p["withheld"] and p["primary_kekule"] is not None
                          for key in ("surname", "maiden_surname") if p[key]}

    def names_restricted_person(line):
        anchor = persons.get(line.get("anchor_person_id")) or slots_before.get(line.get("legacy_k") or line.get("root_kekule"))
        if anchor and shared and anchor["withheld"]:
            return True
        return bool(anchor and anchor["restricted"] and _fold(line.get("name")) not in published_surnames)

    configured_lineages = lineages
    hidden_slugs = {line["slug"] for line in configured_lineages if names_restricted_person(line)}
    lineages = [line for line in configured_lineages if line["slug"] not in hidden_slugs]
    if not lineages and any(r["path"] in ("data/story.md", "data/pribeh.md") for r in stories_rows):
        lineages = [{"slug": "family", "name": cfg.get("name") or t["book_kicker"], "root_kekule": 1}]
    # Stories are checked against every configured line, so a hidden line's stories are left out, not rejected.
    validated_branches = {b["id"]: b["line_slug"] for b in branches_list}
    catalogue = validate_stories(stories_rows, {l["slug"]: l for l in configured_lineages + lineages},
                                 validated_branches, places={
                                     r[0] for r in con.execute("SELECT id FROM places")})
    paths = {m["id"]: path for path, m in catalogue.items() if m.get("id")}
    # A hidden line's branches go with it; they carry its name and stories.
    branches_list = [b for b in branches_list if b["line_slug"] not in hidden_slugs]
    hidden_branches = {b_id for b_id, line in validated_branches.items() if line in hidden_slugs}

    def tied_to_hidden_line(path, meta):
        """Front matter, a branch or the file path (the legacy association) ties a story to a hidden line."""
        if meta.get("lineage"):
            return meta["lineage"] in hidden_slugs
        if meta.get("branch") in hidden_branches:
            return True
        if any(f"/{slug}/" in f"/{path}" or path.endswith(f"/{slug}.md") for slug in hidden_slugs):
            return True
        # A side story goes with its parent; validation allows only one level.
        parent = paths.get(meta.get("parent_story", ""))
        return bool(parent and parent != path and tied_to_hidden_line(parent, catalogue[parent]))
    origins = {}
    for line in lineages:
        origin = dict(line.get("origin") or {})
        if "description" in origin:
            origin["intro"] = origin["description"]
        if "story" in origin:
            origin["story"] = paths[origin["story"]]
        origins[line["slug"]] = origin
    origins.update(book_cfg.get("origins", {}))
    record_rules = living_record_rules(con)
    kept_records: Dict[str, Tuple[str, Tuple[str, ...]]] = {}  # printed by the owner's choice: treatment without it, people
    for rid, options in book_cfg.get("records", {}).items():
        rule = record_rules.get(rid)
        if (rid not in hidden_records and rule and options.get("publication") in ("both", edition)
                and not (shared and rule.treatment == "left_out")):
            del record_rules[rid]
            kept_records[rid] = (rule.treatment, rule.living)
    withheld_scans = hidden_records | record_rules.keys()
    places = {row["id"]: dict(row, maps_json=_maps_without(row["maps_json"], withheld_scans))
              for row in con.execute("SELECT id,name,lat,lon,maps_json FROM places")}
    seen_maps: Set[str] = set()
    opening_geo = Geography()
    custom_repls = [
        (str(k), str(v))
        for k, v in (book_cfg.get("replacements") or {}).items()
    ]

    def safe_text(text: str) -> str:
        value = _generalize_prose(text, locale, custom_repls) if edition == "general" else text
        return "" if _private_text(value, living_only_names, living_slugs) else value

    omitted_records = hidden_records | set(book_cfg.get("omit_records", []))
    for rid, options in book_cfg.get("records", {}).items():
        publication = options.get("publication", "both")
        if publication not in PUBLICATION:
            raise ValueError(f"{rid}: invalid publication")
        if publication not in ("both", edition):
            omitted_records.add(rid)
    guarded_records = []
    withheld_urls: Set[str] = set()
    for r in con.execute("SELECT id, title, url, summary, date_iso FROM records"):
        if r["id"] in withheld_scans:
            url = (r["url"] or "").strip()
            left_out = r["id"] in hidden_records or record_rules[r["id"]].treatment == "left_out"
            exact = len(r["date_iso"] or "") == 10
            guarded_records.append({"id": r["id"], "left_out": left_out, "url": url, "title": r["title"], "summary": r["summary"],
                                    "dates": (r["date_iso"], _fmt_date(r["date_iso"], None, locale)) if exact else ()})
            if url:
                withheld_urls.add(url)
    # A record the owner kept keeps its link too, unless the page also has a withheld entry.
    for r in con.execute("SELECT id, url FROM records"):
        if r["id"] in kept_records and not any(g["left_out"] and g["url"] == (r["url"] or "").strip() for g in guarded_records):
            withheld_urls.discard((r["url"] or "").strip())
    for record in guarded_records:
        if record["url"] not in withheld_urls:
            record["url"] = ""
    reduced_people = {pid for rule in record_rules.values() if rule.treatment == "reduced" for pid in rule.living}
    names_of_the_living = WithheldNames(
        [persons[pid] for pid in sorted(reduced_people & persons.keys()) if str(persons[pid]["full_name"] or "").strip() not in deceased_names],
        deceased_names, czech=locale == "cs")
    ruled_people: Dict[str, Set[str]] = defaultdict(set)  # the dead people through whom a ruled record would be printed
    dropped_links: Set[str] = set()
    records_by_id: Dict[str, Dict[str, Any]] = {}
    records_by_person: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for r in con.execute("""
        SELECT rec.id, rec.title, rec.url, rec.volume_id, rec.year, rec.date_iso,
               rec.kind, rec.summary, rec.boxes_json, rec.orig_text, rec.translation_text, v.title AS vol_title, v.archive AS vol_archive,
               pr.person_id, pr.role
        FROM records rec
        LEFT JOIN volumes v ON rec.volume_id = v.id
        JOIN person_records pr ON pr.record_id = rec.id
        JOIN persons p ON p.id = pr.person_id
        JOIN person_computed pc ON pc.person_id = p.id
        WHERE rec.private = 0 AND pc.is_living = 0
        ORDER BY rec.year, rec.id
    """):
        rid = r["id"]
        if rid in omitted_records:
            continue
        rule = record_rules.get(rid)
        if rule or rid in kept_records:
            ruled_people[rid].add(r["person_id"])
        if rule and rule.treatment == "left_out":
            continue
        if rid not in records_by_id:
            crop_path = None
            for ext in () if rule else (".jpg", ".jpeg", ".png", ".webp"):
                found = find_media(root_str, "crops", f"{rid}{ext}")
                if found:
                    crop_path = found
                    break
            url = (r["url"] or "").strip()
            if url in withheld_urls:
                url = ""
                if not rule:
                    dropped_links.add(rid)
            title = r["title"] or rid
            if title == rid or re.fullmatch(r"[\w-]+(?:_[\w-]+)+", title):
                title = title.replace("_", " ").strip()
                title = title[:1].upper() + title[1:]
            dated = re.match(r"^(\d{4})(?:-|$)", r["date_iso"] or "")
            # Without a dead subject, the date can be the birthday of someone living who is not in the tree.
            undated = rule and not rule.dated
            if rule and (names_of_the_living.find(title) or undated and re.search(r"\d", title)):
                title = ""
            records_by_id[rid] = {
                "id": rid,
                "title": safe_text(title),
                "url": url if url.startswith("http") else "",
                "vol_title": "" if undated else unquote(r["vol_title"] or ""),
                "vol_archive": "" if undated else unquote(r["vol_archive"] or ""),
                "year": None if undated else int(dated[1]) if dated else r["year"],
                "date_iso": "" if undated else r["date_iso"] or "",
                "kind": r["kind"] or "other",
                "summary": "" if rule else safe_text(r["summary"] or ""),
                "crop_path": crop_path,
                "boxes": [] if rule else _entry_boxes(r["boxes_json"]),
                "orig_text": "" if rule else (r["orig_text"] or "").strip(),
                "translation_text": "" if rule else (r["translation_text"] or "").strip(),
            }
        if rid not in [x[0] for x in records_by_person[r["person_id"]]]:
            records_by_person[r["person_id"]].append((rid, r["role"] or ""))

    # Two records can have the same text, and the one that may be printed is no leak.
    for key in ("title", "summary"):
        printable = {record[key] for record in records_by_id.values()}
        for record in guarded_records:
            if record[key] in printable:
                record[key] = ""

    research_by_person: Dict[str, List[str]] = defaultdict(list)
    for qid, pid in con.execute("SELECT item_id, person_id FROM research_item_persons"):
        research_by_person[pid].append(qid)
    visible = {pid for pid, person in persons.items() if not person["withheld"]}
    research_items_by_id = {qid: {"title": title.strip(), "detail": detail}
                            for qid, title, detail in public_questions(con, visible)}

    # Helpers for Kekule & colors
    def configured_anchor(line):
        person = persons.get(line.get("anchor_person_id"))
        return int((person and person["primary_kekule"]) or line.get("legacy_k")
                   or line.get("root_kekule") or 0)

    def anchor_number(line):
        return configured_anchor(line) or (8 + lineages.index(line))

    def lineage_for_k(k: int) -> Optional[Dict[str, Any]]:
        if k < 1 or not lineages:
            return None
        tmp = k
        while tmp:
            for line in lineages:
                if anchor_number(line) == tmp:
                    return line
            tmp //= 2
        return None

    def color_for_k(k: int) -> str:
        lin = lineage_for_k(k)
        return _darken_hex(lin.get("color", "#B08D57"), 0.78) if lin else "#9E3B2B"

    def person_sort_key(pid: str) -> Tuple[int, str]:
        p = persons[pid]
        y = p["birth_year"] or p["est_birth_min"] or p["death_year"] or 9999
        return (int(y), str(p["full_name"] or ""))

    def person_years(p: Dict[str, Any]) -> str:
        if p["withheld"]:
            return t["living_privacy"]
        # A constraint's lower bound is not an approximate year of birth.
        birth, death = ((p[f"{k}_year"], p[f"{k}_precision"], p[f"{k}_year_end"]) for k in ("birth", "death"))
        return life_text(birth, death, locale, t["born"], t["died"])

    def public_name(p: Dict[str, Any]) -> str:
        if p["withheld"]:
            return t["living_person"] if p["is_living"] else t["restricted_person"]
        return str(p["full_name"] or "")

    def person_place(p: Dict[str, Any]) -> str:
        if p["withheld"]:
            return ""
        return str(p["birth_place"] or p["death_place"] or "")

    def collect_descendants(root_ids: Sequence[str], max_depth: int = 14) -> List[str]:
        out: List[str] = []
        seen: Set[str] = set()

        def dfs(pid: str, depth: int) -> None:
            if pid in seen or depth > max_depth or pid not in persons:
                return
            seen.add(pid)
            out.append(pid)
            for cid in sorted(children_of.get(pid, []), key=person_sort_key):
                dfs(cid, depth + 1)

        for rid in root_ids:
            dfs(rid, 0)
        return out

    def max_subtree_depth(k: int) -> int:
        if k not in by_k:
            return 0
        best = int(math.floor(math.log2(k))) + 1
        stack = [(k, best)]
        while stack:
            ck, cg = stack.pop()
            if cg > best:
                best = cg
            if 2 * ck in by_k:
                stack.append((2 * ck, cg + 1))
            if 2 * ck + 1 in by_k:
                stack.append((2 * ck + 1, cg + 1))
        return best

    def subtree_ancestor_count(k: int) -> int:
        cnt = 0
        stack = [2 * k, 2 * k + 1]
        while stack:
            ck = stack.pop()
            if ck in by_k:
                cnt += 1
                stack.append(2 * ck)
                stack.append(2 * ck + 1)
        return cnt

    def site_line(line):
        # Same order and fallback as web/src/lib/lineages.ts.
        explicit = line.get("surname_line")
        if explicit:
            lookup = {p["slug"] or pid: pid for pid, p in persons.items()}
            return [lookup[key] for key in explicit if key in lookup]
        k = anchor_number(line)
        chain = []
        up = k
        while up in by_k:
            chain.insert(0, by_k[up]["id"])
            up *= 2
        while k > 1 and k // 2 in by_k:
            k //= 2
            chain.append(by_k[k]["id"])
        return chain

    def surname_forms(line):
        row = by_k.get(anchor_number(line))
        root = branches.Person(row["id"], "", row["surname"] or "", row["maiden_surname"] or "") if row else None
        return branches.surname_forms(line, surnames_map.get(line["slug"], {}), root)

    def bearer(p, forms):
        return any(_fold(p[key]).removesuffix(" (?)") in forms for key in ("surname", "maiden_surname"))

    neutral_branches = edition == "general" and (scope or "family").strip().lower() in ("lineage", "surname", "branch")

    def branch_heading(value):
        title = safe_text(value)
        if neutral_branches:
            location, _, relation = title.rpartition(" · ")
            # Older print labels include the site's relationship to the central person.
            if location and relation.casefold() in {
                "přímá linie", "pravděpodobná vazba", "doložená boční větev",
                "vazba nedoložena", "vazba zatím nedoložena",
                "direct line", "probable link", "probable connection", "proven side branch",
                "link not yet proven", "lignée directe", "lien probable",
                "branche collatérale prouvée", "lien non encore prouvé", "lien non établi",
            }:
                return location
        return title

    primary_slug = book_cfg.get("primary_lineage") or (lineages[0]["slug"] if lineages else "")
    main_paths = {"data/pribeh.md", "data/story.md"}
    branch_titles = book_cfg.get("branch_titles", {})
    branch_titles = {**{b["id"]: json.loads(b["extra_json"] or "{}").get("book_title", "")
                        for b in branches_list}, **branch_titles}
    for branch in branches_list:
        branch["name"] = branch_heading(branch_titles.get(branch["id"], "")) or branch_heading(branch["name"])

    # Scope resolution
    scope_norm = (scope or "family").strip().lower()
    if scope_norm not in ("family", "lineage", "surname", "branch"):
        raise ValueError(f"Unsupported book scope: {scope!r}")

    scoped_person_ids: Set[str] = set()
    lineage_numbers = defaultdict(list)
    active_lineage: Optional[Dict[str, Any]] = None
    active_branch: Optional[Dict[str, Any]] = None

    if scope_norm == "family":
        scoped_person_ids = {pid for pid, p in persons.items() if p["primary_kekule"] is not None}
        book_title = str(cfg.get("name") or t["book_kicker"])
        book_subtitle = t["book_kicker"]
    elif scope_norm == "lineage":
        if not target:
            raise ValueError("--target is required for lineage scope")
        for l in lineages:
            if _fold(l.get("slug")) == _fold(target) or _fold(l.get("name")) == _fold(target):
                active_lineage = l
                break
        if not active_lineage:
            raise ValueError(f"Lineage not found: {target!r}")
        slug = active_lineage["slug"]
        # Rebase the website's pedigree at this line's anchor. Each slot still
        # matters when one person occurs in two branches of the pedigree.
        anchor_k = configured_anchor(active_lineage)
        if anchor_k in slots_before:
            for k, person in sorted(by_k.items()):
                distance = k.bit_length() - anchor_k.bit_length()
                if distance >= 0 and k >> distance == anchor_k:
                    local = (1 << distance) + k - (anchor_k << distance)
                    lineage_numbers[person["id"]].append(local)
            for pid in lineage_numbers:
                scoped_person_ids.add(pid)
                if not persons[pid]["withheld"]:
                    scoped_person_ids.update(children_of[pid])
                    scoped_person_ids.update(spouses_of[pid])
        else:
            # Some imported catalogues only name a surname and have no pedigree.
            forms = surname_forms(active_lineage)
            if not forms:
                raise ValueError("No surname spellings or surname line for this lineage")
            scoped_person_ids.update(pid for pid, p in persons.items() if bearer(p, forms))
        book_title = str(active_lineage["name"])
        book_subtitle = f"{cfg.get('name', '')} · {t['book_kicker']}".strip(" ·")
    elif scope_norm == "surname":
        if not target:
            raise ValueError("--target is required for surname scope")
        target_surname_folded = _fold(target)
        active_lineage = next((line for line in lineages if target_surname_folded in
                               (surname_forms(line) | {_fold(line["name"]), _fold(line["slug"])})), None)
        forms = {target_surname_folded}
        if active_lineage:
            forms.update(surname_forms(active_lineage))
        scoped_person_ids.update(pid for pid, p in persons.items() if bearer(p, forms))
        # A catalogue slug selects the book. A literal surname is itself a title.
        book_title = str(target)
        if active_lineage and book_title.casefold() == active_lineage["slug"].casefold():
            book_title = active_lineage.get("name") or book_title
        book_subtitle = f"{cfg.get('name', '')} · {t['book_kicker']}".strip(" ·")
    else:  # branch
        if not target:
            raise ValueError("--target is required for branch scope")
        for b in branches_list:
            if _fold(b["id"]) == _fold(target) or _fold(b["slug"]) == _fold(target) or _fold(b["name"]) == _fold(target):
                active_branch = b
                break
        if not active_branch:
            raise ValueError(f"Branch not found: {target!r}")
        for l in lineages:
            if l.get("slug") == active_branch["line_slug"]:
                active_lineage = l
                break
        try:
            fids = json.loads(active_branch["founder_ids_json"] or "[]")
        except ValueError:
            fids = []
        scoped_person_ids.update(collect_descendants(fids))
        book_title = str(active_branch["name"])
        book_subtitle = (safe_text(str(active_branch.get("description") or ""))
                         or (active_lineage["name"] if active_lineage else t["book_kicker"]))

    # Non-living persons in scope
    non_living_in_scope = sorted(pid for pid in scoped_person_ids if pid in persons and not persons[pid]["withheld"])

    # Helper to curate archival plates for a set of person IDs
    plate_counter = [0]
    used_plate_recs: Set[str] = set()

    def pick_plates(pids: Iterable[str], stories: List[StoryBlock], limit: int = 3) -> List[ArchivalPlate]:
        cand_ids: List[str] = []
        for pid in pids:
            for rid, _role in records_by_person.get(pid, []):
                if rid in records_by_id and records_by_id[rid]["crop_path"] and rid not in used_plate_recs:
                    if rid not in cand_ids:
                        cand_ids.append(rid)
        cand_ids.sort(key=lambda rid: (records_by_id[rid]["year"] or 9999, rid))
        # Keep the chapter collection and add spaced illustrations from explicit
        # citations only. Never expand the chapter's eligible set of records.
        chosen = cand_ids[:limit]
        eligible = set(cand_ids)
        since_scan = 450
        for story in stories:
            for kind, paragraph in story.paragraphs:
                if kind != "p":
                    continue
                since_scan += len(paragraph.split())
                for rid in cited_records(paragraph):
                    if rid in chosen:
                        since_scan = 0
                        break
                    if since_scan >= 450 and rid in eligible:
                        chosen.append(rid)
                        since_scan = 0
                        break
        out_plates: List[ArchivalPlate] = []
        for rid in chosen:
            used_plate_recs.add(rid)
            r = records_by_id[rid]
            plate_counter[0] += 1
            out_plates.append(
                ArchivalPlate(
                    plate_no=plate_counter[0],
                    record_id=rid,
                    source_no=0,  # Assigned once all included stories are known.
                    title=r["title"],
                    date_str=_fmt_date(r["date_iso"], r["year"], locale),
                    volume=r["vol_title"] or r["vol_archive"],
                    summary=r["summary"],
                    url=r["url"],
                    portal=_portal_label(r["url"], locale),
                    crop_path=str(r["crop_path"]),
                    boxes=r["boxes"],
                    text=r["translation_text"] or r["orig_text"],
                    text_kind="translation" if r["translation_text"] else "transcription" if r["orig_text"] else "",
                )
            )
        return out_plates

    # 4-Generation Atlas Pedigree Plate builder (1 -> 2 -> 4 -> 8)
    all_plates: List[PedigreePlate] = []
    plate_no_counter = [0]

    def build_4gen_plate(
        root_k: int,
        title: str,
        subtitle: str,
        breadcrumb: str,
        outer_links: Optional[Dict[int, Tuple[str, str]]] = None,
    ) -> PedigreePlate:
        plate_no_counter[0] += 1
        pno = plate_no_counter[0]
        columns: List[List[PedigreeSlot]] = []
        for depth in range(4):
            n = 2 ** depth
            start_k = root_k * n
            col_slots: List[PedigreeSlot] = []
            for i in range(n):
                k = start_k + i
                p = by_k.get(k)
                col = color_for_k(k)
                if p:
                    nm = public_name(p)
                    lbl, href = ("", "")
                    if depth == 3 and outer_links and k in outer_links:
                        lbl, href = outer_links[k]
                    col_slots.append(
                        PedigreeSlot(
                            kekule=k,
                            person_id=None if p["withheld"] else p["id"],
                            name=nm,
                            years=person_years(p),
                            place=person_place(p),
                            color=col,
                            is_living=bool(p["withheld"]),
                            is_empty=False,
                            link_label=lbl,
                            link_href=href,
                        )
                    )
                else:
                    col_slots.append(
                        PedigreeSlot(
                            kekule=k,
                            person_id=None,
                            name="—",
                            years="",
                            place="",
                            color=col,
                            is_empty=True,
                        )
                    )
            columns.append(col_slots)
        pl = PedigreePlate(
            plate_id=f"plate-{pno}",
            plate_no=pno,
            title=title,
            subtitle=subtitle,
            root_kekule=root_k,
            breadcrumb=breadcrumb,
            columns=columns,
        )
        all_plates.append(pl)
        return pl

    # Helper to build migration stops from a person list
    def build_migration_stops(pids: Iterable[str]) -> List[Tuple[str, str]]:
        place_years: Dict[str, List[int]] = defaultdict(list)
        for pid in pids:
            p = persons.get(pid)
            if not p or p["withheld"]:
                continue
            pl = p["birth_place"] or p["death_place"]
            yr = p["birth_year"] if p["birth_place"] else p["death_year"]
            if pl and yr:
                place_years[pl].append(int(yr))
        ordered = sorted(place_years.items(), key=lambda kv: min(kv[1]))[:4]
        return [(pl, f"{min(ys)}–{max(ys)}" if min(ys) != max(ys) else str(min(ys))) for pl, ys in ordered]

    # Parse stories and map to lineages/branches
    privacy_warnings: List[str] = []
    restricted_count = sum(1 for pid in scoped_person_ids if pid in persons and persons[pid]["restricted"])
    if restricted_count:
        privacy_warnings.append(f"Withheld {restricted_count} " + ("person whose record carries" if restricted_count == 1
                                else "people whose records carry") + " a privacy restriction.")
    if hidden_slugs:
        lines_left = len(hidden_slugs)
        privacy_warnings.append(f"Left out {lines_left} " + ("lineage whose anchor is" if lines_left == 1
                                else "lineages whose anchors are") + " withheld or named after a restricted person, "
                                "with their stories.")
    if left_out_ancestors:
        privacy_warnings.append(f"{'Left out' if shared else 'A shared rendition leaves out'} {left_out_ancestors} "
                                + ("ancestor" if left_out_ancestors == 1 else "ancestors") + " of restricted people.")
    story_maps = dict(book_cfg.get("maps", {}))
    for path, meta in catalogue.items():
        if meta.get("map_headings"):
            story_maps.setdefault(path, dict(meta["map_headings"]))
        if meta.get("places"):
            story_maps.setdefault(path, [v.strip() for v in meta["places"].split(",")])
    reserved = {pid for ids in story_maps.values() for pid in ids}
    reserved.update(o["place_id"] for o in origins.values() if o.get("place_id"))

    def area(pids, origin):
        return geography(places, [persons[pid] for pid in pids if pid in persons],
                         root_str, origin, seen_maps, safe_text, reserved, locale=locale)

    parsed_stories: List[Tuple[str, StoryBlock]] = []
    for sr in stories_rows:
        meta = catalogue[sr["path"]]
        if (meta.get("publication", "both") not in ("both", edition) or sr["path"] in book_cfg.get("omit_stories", [])
                or tied_to_hidden_line(sr["path"], meta)):
            continue
        sb, warns = _parse_story_markdown(
            edition_text(sr["body"], edition, cfg.get("url_policy") or {}),
            living_only_names,
            living_slugs,
            locale=locale,
            proband_given_names=proband_given_names,
            custom_replacements=custom_repls,
            shared_replacements=book_cfg.get("shared_replacements"),
            edition=edition,
            overrides={**book_cfg.get("stories", {}).get(sr["path"], {}),
                       "neutral": meta.get("voice") == "neutral"},
        )
        sb.path = sr["path"]
        sb.story_id = meta.get("id", "")
        sb.lineage = meta.get("lineage", "")
        sb.role = meta.get("type", "")
        sb.branch = meta.get("branch", "")
        sb.order = int(meta.get("order", 1000))
        if meta.get("book_title"):
            sb.title = safe_text(meta["book_title"])
        if sb.role == "side_story":
            sb.side_key = meta.get("story_key") or sb.story_id or sb.path
        if sb.lineage and sb.role == "family_history" and origins.get(sb.lineage, {}).get("direct_title"):
            sb.title = branch_heading(origins[sb.lineage]["direct_title"])
        if not sb.lineage and sb.path in main_paths and origins.get(primary_slug, {}).get("direct_title"):
            sb.title = branch_heading(origins[primary_slug]["direct_title"])
        elif sb.path in book_cfg.get("story_titles", {}):
            sb.title = safe_text(book_cfg["story_titles"][sb.path])
        privacy_warnings.extend(warns)
        if not sb.title:
            sb.title = safe_text(sr["title"] or os.path.splitext(os.path.basename(sr["path"]))[0])
        if sb.paragraphs or sb.lead:
            parsed_stories.append((sr["path"], sb))

    # A linked companion article can predate the main history it illustrates.
    # Branch stories and explicitly selected origins keep their own placement.
    for line in lineages:
        slug = line["slug"]
        linked = set()
        for path, story in parsed_stories:
            if path.endswith(f"/{slug}.md") or (slug == primary_slug and path in main_paths):
                linked.update(linked_ids(story.lead, STORY_ROUTE))
                for _, paragraph in story.paragraphs:
                    linked.update(linked_ids(paragraph, STORY_ROUTE))
        branch_slugs = [b["slug"] for b in branches_list if b["line_slug"] == slug]
        for path, story in parsed_stories:
            if story.role or f"/{slug}/" not in path or path == origins.get(slug, {}).get("story"):
                continue
            key = os.path.splitext("/".join(path.rsplit("/", 2)[-2:]))[0]
            if key in linked and not any(b in _fold(os.path.basename(path)) for b in branch_slugs):
                story.side_key = key

    def _story_earliest_year(sb: StoryBlock) -> int:
        blob = " ".join([sb.title, sb.lead] + [txt for _, txt in sb.paragraphs[:3]])
        yrs = [int(y) for y in re.findall(r"\b(1[4-9]\d{2}|20\d{2})\b", blob)]
        return min(yrs) if yrs else 9999

    def belongs(path, story, slug):
        if story.lineage:
            return story.lineage == slug
        return f"/{slug}/" in f"/{path}" or path.endswith(f"/{slug}.md")

    def story_order(story, line, origin):
        return (bool(story.side_key), story.path != origin.get("story"),
                story.story_id != line.get("main_story"), story.order, _story_earliest_year(story))

    # Build Act I visual data & Act II Chapters + Act III Registers
    fan_wedges: List[FanWedge] = []
    horizon_rows: List[HorizonRow] = []
    lineages_legend: List[Tuple[str, str, int, str, str]] = []
    river_branches: List[RiverBranch] = []
    master_plate: Optional[PedigreePlate] = None
    opening_surname: Optional[SurnameProfile] = None
    chapters: List[BookChapter] = []
    register_groups: List[RegisterGroup] = []
    deep_plates: List[PedigreePlate] = []
    deep_tails: List[DeepTailItem] = []
    person_anchor_by_slug: Dict[str, str] = {}

    def person_source_refs(pid: str, max_n: int = 4) -> List[Tuple[int, str]]:
        out: List[Tuple[int, str]] = []
        for rid, _role in records_by_person.get(pid, []):
            sno = source_no_by_record.get(rid)
            if sno:
                out.append((sno, records_by_id[rid]["url"]))
                if len(out) >= max_n:
                    break
        return out

    descendant_parents = {}

    def biography(pid: str, depth: int) -> BioEntry:
        p = persons[pid]
        anchor = f"p-{pid}"
        person_anchor_by_slug[p["slug"] or pid] = anchor
        b_str = f"{t['born']}\u00a0{_person_date(p, 'birth', locale)} {p['birth_place'] or ''}".strip()
        d_str = f"{t['died']}\u00a0{_person_date(p, 'death', locale)} {p['death_place'] or ''}".strip()
        vital_parts = []
        if p["birth_date"] or p["birth_year"] or p["birth_place"]:
            vital_parts.append(b_str)
        if p["death_date"] or p["death_year"] or p["death_place"]:
            vital_parts.append(d_str)
        sps = [persons[s]["full_name"] for s in spouses_of.get(pid, []) if s in persons and not persons[s]["withheld"] and (scope_norm not in ("lineage", "surname") or s in scoped_person_ids)]
        det_parts = []
        if sps:
            det_parts.append(f"{t['married']}\u00a0" + ", ".join(sps))
        if occ_by_p.get(pid):
            det_parts.append(", ".join(occ_by_p[pid][:2]))
        if addr_by_p.get(pid):
            det_parts.append(", ".join(addr_by_p[pid][:2]))

        kids = [c for c in children_of[pid] if c in scoped_person_ids]
        living_kids = sum(1 for c in kids if persons[c]["is_living"])
        restricted_kids = sum(1 for c in kids if persons[c]["withheld"] and not persons[c]["is_living"])

        return BioEntry(
            anchor_id=anchor,
            number="",
            gen=depth + 1,
            name=str(p["full_name"] or ""),
            vital_line=" · ".join(vital_parts),
            details=" · ".join(det_parts),
            tree_details=" · ".join(det_parts[1:] if sps else det_parts),
            status=str(p["derived_status"] or "unk"),
            is_direct=not neutral_branches and bool(p["is_direct_ancestor"]),
            source_refs=[],
            living_children_count=0 if shared else living_kids,
            restricted_children_count=0 if shared else restricted_kids,
        )

    def build_descendant_entries(root_pid: str, visited: Set[str]) -> List[BioEntry]:
        entries: List[BioEntry] = []
        stack = [(root_pid, "", 0)]
        while stack:
            pid, parent, depth = stack.pop()
            if pid in visited or pid not in scoped_person_ids or persons[pid]["withheld"]:
                continue
            visited.add(pid)
            entry = biography(pid, depth)
            descendant_parents[entry.anchor_id] = parent
            entries.append(entry)
            kids = [c for c in children_of[pid] if c in scoped_person_ids]
            for cid in sorted(kids, key=person_sort_key, reverse=True):
                stack.append((cid, entry.anchor_id, depth + 1))
        return entries

    max_generation = max(by_gen.keys()) if by_gen else 1

    if scope_norm == "family":
        # Match the website wheel, limited to five legible rings on paper.
        for g_idx in range(5):
            n = 2 ** g_idx
            for i in range(n):
                k = n + i
                person = by_k.get(k)
                public = person and not person["withheld"]
                fan_wedges.append(
                    FanWedge(
                        gen=g_idx + 1,
                        index=i,
                        kekule=k,
                        color=color_for_k(k) if k in by_k else "#EAE5DC",
                        occupied=bool(person),
                        name=(person["full_name"] or "—") if public else (t["living_privacy"] if person else "—"),
                        years=person_years(person) if public else "",
                        anchor=f'p-{person["id"]}' if public else "",
                    )
                )
        for g in range(1, max_generation + 1):
            grp = by_gen.get(g, [])
            known = len(grp)
            doc = sum(1 for x in grp if x["derived_status"] == "doc")
            non_liv = [x for x in grp if not x["withheld"]]
            ys = [x["birth_year"] or x["est_birth_min"] for x in non_liv if (x["birth_year"] or x["est_birth_min"])]
            era = f"~{min(ys)}" if ys else (t["living_privacy"] if g <= 2 and not shared else "—")
            ms = ""
            if g >= 8 and non_liv:
                for x in sorted(non_liv, key=lambda r: r["birth_year"] or 9999):
                    pl = x["birth_place"] or x["death_place"] or ""
                    if pl:
                        year = x["birth_year"] or x["est_birth_min"]
                        ms = f"{pl} ({year})" if year else pl
                        break
            horizon_rows.append(
                HorizonRow(
                    gen=g, known=known, possible=2 ** (g - 1),
                    documented=doc, other=known - doc,
                    earliest_year=era, milestone=ms,
                )
            )

        # Master 4-gen plate linking K 8..15 to Chapters 01..08
        outer_chap_links: Dict[int, Tuple[str, str]] = {}
        for idx, l in enumerate(lineages[:8]):
            k4 = anchor_number(l)
            cid = f"chap-{idx + 1}"
            outer_chap_links[k4] = (f"→ {t['chapter_short']} {idx + 1:02d}", f"#{cid}")
            dmax = max_subtree_depth(k4)
            # Earliest year in lineage
            ey = 9999
            st = [k4]
            while st:
                ck = st.pop()
                p = by_k.get(ck)
                if not p:
                    continue
                y = None if p["withheld"] else p["birth_year"] or p["est_birth_min"] or p["death_year"]
                if y and int(y) < ey:
                    ey = int(y)
                if 2 * ck in by_k:
                    st.append(2 * ck)
                if 2 * ck + 1 in by_k:
                    st.append(2 * ck + 1)
            lineages_legend.append(
                (str(l["name"]), _darken_hex(l.get("color", "#B08D57"), 0.8), dmax, str(ey) if ey < 9999 else "—", f"#{cid}")
            )

        master_plate = build_4gen_plate(
            1, t["master_plate_title"], f"{prefix} 1–15", "", outer_links=outer_chap_links
        )

        # Act II: One chapter per configured lineage (plus main story in Ch 1 or intro)
        main_story_used = False
        deep_queue: List[Tuple[int, str]] = []
        for idx, l in enumerate(lineages):
            slug = str(l["slug"])
            k4 = anchor_number(l)
            # Collect all ancestor IDs under k4
            lin_pids: List[str] = []
            st = [k4]
            while st:
                ck = st.pop()
                if ck in by_k:
                    lin_pids.append(by_k[ck]["id"])
                    st.append(2 * ck)
                    st.append(2 * ck + 1)
            lin_stories = [
                sb for path, sb in parsed_stories
                if belongs(path, sb, slug)
            ]
            if slug == primary_slug and not main_story_used:
                main_s = [sb for path, sb in parsed_stories if path in main_paths and not sb.lineage]
                if main_s:
                    lin_stories = lin_stories + main_s
                    main_story_used = True
            origin = origins.get(slug, {})
            lin_stories.sort(key=lambda sb: story_order(sb, l, origin))
            mig = build_migration_stops(lin_pids)
            sn_prof = _build_surname_profile(slug, str(l["name"]), surnames_map)
            ch_plates = pick_plates(lin_pids, lin_stories)

            # Chapter 4-gen plate rooted at k4 (G4..G7)
            ch_outer: Dict[int, Tuple[str, str]] = {}
            for off in range(8):
                ck = k4 * 8 + off
                if ck in by_k and ((2 * ck in by_k) or (2 * ck + 1 in by_k)):
                    deep_queue.append((ck, f"{t['chapter_short']} {idx + 1:02d}"))
            ch_ped = build_4gen_plate(
                k4,
                f"{l['name']} (G{k4.bit_length()}–G{k4.bit_length()+3})",
                f"{prefix} {k4}–{k4 * 8 + 7}",
                f"← {t['plate_short']} 1",
                outer_links=ch_outer,
            ) if k4 in by_k else None

            lin_ys = [
                persons[pid]["birth_year"] or persons[pid]["est_birth_min"] or persons[pid]["death_year"]
                for pid in lin_pids if pid in persons and not persons[pid]["withheld"]
            ]
            lin_ys = [int(y) for y in lin_ys if y]
            yspan = f"{min(lin_ys)}–{max(lin_ys)}" if lin_ys else ""
            top_pls = ", ".join(pl for pl, _ in mig[:3])

            chapters.append(
                BookChapter(
                    chapter_id=f"chap-{idx + 1}",
                    ordinal=idx + 1,
                    title=str(l["name"]),
                    subtitle=top_pls or str(l.get("side") or ""),
                    years_span=yspan,
                    places_summary=top_pls,
                    color=_darken_hex(l.get("color", "#B08D57"), 0.8),
                    opener_crop=ch_plates[0].crop_path if ch_plates else None,
                    opener_caption=(
                        ch_plates[0].title
                        if (ch_plates and ch_plates[0].date_str and ch_plates[0].date_str in ch_plates[0].title)
                        else (f"{ch_plates[0].title} ({ch_plates[0].date_str})" if ch_plates else "")
                    ),
                    stories=lin_stories,
                    surname_profile=sn_prof,
                    pedigree_plate=ch_ped,
                    archival_plates=ch_plates,
                    person_ids=lin_pids,
                    geo=area(lin_pids, origin),
                )
            )

        # Smart-pruned deep continuation plates (G7+) for Act III
        seen_deep: Set[int] = set()
        for dk, from_lbl in deep_queue:
            if dk in seen_deep:
                continue
            seen_deep.add(dk)
            cnt = subtree_ancestor_count(dk)
            p_root = by_k[dk]
            if cnt >= 4:
                dp = build_4gen_plate(
                    dk,
                    f"{public_name(p_root)} ({prefix} {dk})",
                    f"{prefix} {dk}–{dk * 8 + 7}",
                    f"← {from_lbl}",
                )
                deep_plates.append(dp)
            else:
                ancs: List[Tuple[int, str, str, str]] = []
                stk = [2 * dk, 2 * dk + 1]
                while stk:
                    ck = stk.pop(0)
                    if ck in by_k:
                        ap = by_k[ck]
                        if not ap["withheld"]:
                            ancs.append((ck, str(ap["full_name"] or ""), person_years(ap), person_place(ap)))
                        stk.extend([2 * ck, 2 * ck + 1])
                if ancs:
                    deep_tails.append(
                        DeepTailItem(
                            root_kekule=dk,
                            root_name=public_name(p_root),
                            root_years=person_years(p_root),
                            ancestors=sorted(ancs, key=lambda x: x[0]),
                        )
                    )

        # Act III: Kekule biographical register grouped by generation
        ancestor_entries: List[BioEntry] = []
        for g in range(1, max_generation + 1):
            for p in sorted(by_gen.get(g, []), key=lambda x: int(x["primary_kekule"])):
                if p["withheld"]:
                    continue
                pid = p["id"]
                anchor = f"p-{pid}"
                person_anchor_by_slug[p["slug"] or pid] = anchor
                ks = p.get("_all_kekules") or [int(p["primary_kekule"])]
                aliases = ", ".join(f"{prefix} {k}" for k in ks[1:])
                implex = f"(= {aliases})" if aliases else ""
                b_str = f"{t['born']}\u00a0{_person_date(p, 'birth', locale)} {p['birth_place'] or ''}".strip()
                d_str = f"{t['died']}\u00a0{_person_date(p, 'death', locale)} {p['death_place'] or ''}".strip()
                b_str = b_str.replace("\u00a0 ", "\u00a0")
                d_str = d_str.replace("\u00a0 ", "\u00a0")
                vparts = []
                if p["birth_date"] or p["birth_year"] or p["birth_place"]:
                    vparts.append(b_str)
                if p["death_date"] or p["death_year"] or p["death_place"]:
                    vparts.append(d_str)
                det = " · ".join(occ_by_p.get(pid, [])[:2] + addr_by_p.get(pid, [])[:2])
                ancestor_entries.append(
                    BioEntry(
                        anchor_id=anchor,
                        number=f"{prefix} {p['primary_kekule']}",
                        kekule=int(p["primary_kekule"]),
                        gen=g,
                        name=str(p["full_name"] or ""),
                        vital_line=" · ".join(vparts),
                        details=det,
                        status=str(p["derived_status"] or "unk"),
                        is_direct=True,
                        source_refs=[],
                        implex_note=implex,
                    )
                )
        if ancestor_entries:
            families = {}
            side_names = {}
            for line in lineages:
                k = anchor_number(line)
                if k < 2:
                    continue
                label = safe_text(line.get("name") or "")
                families[k] = (label, line.get("color") or "")
                # Only a straight paternal chain within each half names that side.
                head = k >> (k.bit_length() - 2)
                if k == head << (k.bit_length() - 2):
                    forms = line.get("forms") or []
                    side_names.setdefault(head - 2, safe_text(forms[0]) if forms else label)
            register_groups.append(
                RegisterGroup(
                    group_id="reg-vyvod",   # an address in books already shared (issue #17)
                    title=t["register_ancestors"],
                    subtitle=f"G1–G{max_generation}",
                    kind="ancestors",
                    entries=ancestor_entries,
                    families=families,
                    side_names=side_names,
                )
            )

    else:
        # Lineage / Surname / Branch scopes -> Spine & Tributaries River + Branch Chapters + d'Aboville descendant register
        if active_lineage:
            opening_surname = _build_surname_profile(
                str(active_lineage["slug"]), str(active_lineage["name"]), surnames_map
            )

        origin = origins.get(str(active_lineage["slug"]), {}) if active_lineage and scope_norm != "branch" else {}
        opening_geo = area(non_living_in_scope, origin)
        visited_descendants: Set[str] = set()
        if scope_norm == "branch" and active_branch:
            target_branches = [active_branch]
        elif active_lineage:
            raw_branches = [b for b in branches_list if b["line_slug"] == active_lineage["slug"] and b["relation_type"] != "by_marriage"]

            def _branch_sort_key(b: Dict[str, Any]) -> Tuple[int, int, str]:
                slug_f = _fold(b.get("slug") or "")
                rel_t = (b.get("relation_type") or "").lower()
                # Catch-all unlinked branches always last
                if slug_f in ("dalsi", "other", "unlinked", "ostatni"):
                    tier = 4
                elif rel_t in ("direct", "root"):
                    tier = 0
                elif rel_t in ("prob", "probable", "bocni", "collateral", "side"):
                    tier = 1
                else:
                    tier = 2
                try:
                    fids = json.loads(b.get("founder_ids_json") or "[]")
                except ValueError:
                    fids = []
                ys = []
                for pid in collect_descendants(fids):
                    p = persons.get(pid)
                    if p and not p["withheld"] and (p["birth_year"] or p["death_year"]):
                        ys.append(int(p["birth_year"] or p["death_year"]))
                earliest = min(ys) if ys else 9999
                return (tier, earliest, slug_f)

            target_branches = sorted(raw_branches, key=_branch_sort_key)
        else:
            target_branches = []

        def life_years(pids):
            return [int(persons[pid][field]) for pid in pids
                    for field in ("birth_year", "death_year") if persons[pid][field]]

        # Direct line / main story chapter first if present for lineage scope
        ch_ord = 0
        direct_pids = []
        if scope_norm in ("lineage", "surname") and active_lineage:
            slug = str(active_lineage["slug"])
            main_stories = [
                sb for path, sb in parsed_stories
                if (sb.lineage == slug and not sb.branch) or
                (not sb.lineage and ((slug == primary_slug and path in main_paths)
                                     or path.endswith(f"/{slug}.md") or sb.side_key.startswith(slug + "/")))
            ]
            main_stories.sort(key=lambda sb: story_order(sb, active_lineage, origin))
            direct_pids = [pid for pid in site_line(active_lineage)
                           if pid in scoped_person_ids and not persons[pid]["withheld"]]
            direct_title = branch_heading(origin.get("direct_title") or book_title)
            if main_stories or direct_pids:
                ch_ord += 1
                ch_plates = pick_plates(direct_pids or non_living_in_scope, main_stories)
                mig_d = build_migration_stops(direct_pids or non_living_in_scope)
                dys = life_years(direct_pids or non_living_in_scope)
                chapters.append(
                    BookChapter(
                        chapter_id=f"chap-{ch_ord}",
                        ordinal=ch_ord,
                        title=direct_title,
                        subtitle=", ".join(pl for pl, _ in mig_d[:3]),
                        years_span=f"{min(dys)}–{max(dys)}" if dys else "",
                        places_summary=", ".join(pl for pl, _ in mig_d[:3]),
                        color=_darken_hex(active_lineage.get("color", "#9E3B2B"), 0.8),
                        opener_crop=ch_plates[0].crop_path if ch_plates else None,
                        opener_caption=(
                        ch_plates[0].title
                        if (ch_plates and ch_plates[0].date_str and ch_plates[0].date_str in ch_plates[0].title)
                        else (f"{ch_plates[0].title} ({ch_plates[0].date_str})" if ch_plates else "")
                    ),
                        stories=main_stories,
                        surname_profile=None,
                        pedigree_plate=None,
                        archival_plates=ch_plates,
                        person_ids=direct_pids,
                    )
                )
                if dys:
                    river_branches.append(
                        RiverBranch(
                            title=direct_title,
                            subtitle=", ".join(pl for pl, _ in mig_d[:3]),
                            start_year=min(dys),
                            end_year=max(dys),
                            count_label=f"{len(direct_pids)} {t['people_unit']}",
                            href=f"#chap-{ch_ord}",
                            is_direct=not neutral_branches,
                        )
                    )

        # One chapter + descendant group per branch
        for b in target_branches:
            try:
                fids = json.loads(b["founder_ids_json"] or "[]")
            except ValueError:
                fids = []
            fids = [pid for pid in fids if pid in scoped_person_ids]
            bpids = [pid for pid in collect_descendants(fids)
                     if pid in scoped_person_ids and not persons[pid]["withheld"]]
            if not bpids:
                continue
            ch_ord += 1
            bslug = str(b["slug"])
            bstories = [
                sb for path, sb in parsed_stories
                if sb.branch == b["id"] or (not sb.lineage and f"/{b['line_slug']}/" in path
                                            and bslug in _fold(path.split("/")[-1]))
            ]
            bstories.sort(key=lambda sb: story_order(sb, active_lineage or {}, origin))
            ch_plates = pick_plates(bpids, bstories)
            mig_b = build_migration_stops(bpids)
            bys = life_years(bpids)
            chapters.append(
                BookChapter(
                    chapter_id=f"chap-{ch_ord}",
                    ordinal=ch_ord,
                    title=str(b["name"]),
                    subtitle=safe_text(str(b.get("description") or "")) or ", ".join(pl for pl, _ in mig_b[:3]),
                    years_span=f"{min(bys)}–{max(bys)}" if bys else "",
                    places_summary=", ".join(pl for pl, _ in mig_b[:3]),
                    color=_darken_hex(active_lineage.get("color", "#B08D57"), 0.8) if active_lineage else "#9E3B2B",
                    opener_crop=ch_plates[0].crop_path if ch_plates else None,
                    opener_caption=(
                        ch_plates[0].title
                        if (ch_plates and ch_plates[0].date_str and ch_plates[0].date_str in ch_plates[0].title)
                        else (f"{ch_plates[0].title} ({ch_plates[0].date_str})" if ch_plates else "")
                    ),
                    stories=bstories,
                    surname_profile=None,
                    pedigree_plate=None,
                    archival_plates=ch_plates,
                    person_ids=bpids,
                    geo=area(bpids, {}),
                    branch_id=b["id"],
                )
            )
            if bys:
                river_branches.append(
                    RiverBranch(
                        title=str(b["name"]),
                        subtitle=", ".join(pl for pl, _ in mig_b[:3]),
                        start_year=min(bys),
                        end_year=max(bys),
                        count_label=f"{len(bpids)} {t['people_unit']}",
                        href=f"#chap-{ch_ord}",
                        is_direct=not neutral_branches and b.get("relation_type") == "direct",
                    )
                )
            if lineage_numbers:
                continue  # The single generation register includes branch members.
            b_entries: List[BioEntry] = []
            for fid in fids:
                b_entries.extend(build_descendant_entries(fid, visited_descendants))
            if b_entries:
                register_groups.append(
                    RegisterGroup(
                        group_id=f"reg-{b['id']}",
                        title=f"{t['register_descendants']} · {b['name']}",
                        subtitle=f"{len(b_entries)} {t['people_unit']}",
                        kind="descendants",
                        entries=b_entries,
                    )
                )

        if lineage_numbers:
            entries = []
            for pid in non_living_in_scope:
                entry = biography(pid, 0)
                entries.append(entry)
                entry.is_direct = not neutral_branches and pid in direct_pids
            order_lineage(entries, lineage_numbers, parents_of, spouses_of, person_sort_key, prefix)
            if entries:
                register_groups.append(RegisterGroup(
                    group_id="reg-lineage", title=t["lineage_register"],
                    subtitle=f"{len(entries)} {t['people_unit']}", kind="lineage", entries=entries,
                ))
        else:
            remaining = set(non_living_in_scope) - visited_descendants
            # A matching surname alone does not establish a connection. Trace
            # only visible parent-child links, never through withheld relatives.
            connected = set()
            pending = list(direct_pids)
            visible = set(non_living_in_scope)
            while pending:
                pid = pending.pop()
                if pid not in visible or pid in connected:
                    continue
                connected.add(pid)
                pending.extend(parents_of[pid])
                pending.extend(children_of[pid])

            def add_trees(members, unlinked):
                roots = [pid for pid in members if members.isdisjoint(parents_of[pid])]
                entries = []
                for pid in sorted(roots, key=person_sort_key):
                    entries.extend(build_descendant_entries(pid, visited_descendants))
                if entries:
                    register_groups.append(RegisterGroup(
                        group_id="reg-unlinked" if unlinked else "reg-descendants",
                        title=t["unlinked_heading"] if unlinked else t["register_descendants"],
                        subtitle=f"{len(entries)} {t['people_unit']}",
                        kind="unlinked" if unlinked else "descendants", entries=entries,
                    ))

            add_trees(remaining & connected, False)
            add_trees(remaining - connected, bool(connected or target_branches))
            # Highlight the direct line in place. Removing parents before this
            # pass would renumber their children as independent founders.
            for index, group in enumerate(register_groups, 1):
                letters = ""
                while index:
                    index, digit = divmod(index - 1, 26)
                    letters = chr(65 + digit) + letters
                group.title = f"{letters} · {group.title}"
                printed = {}
                counts = defaultdict(int)
                for entry in group.entries:
                    parent = printed.get(descendant_parents[entry.anchor_id])
                    stem = parent.number + "." if parent else letters
                    counts[stem] += 1
                    entry.number = f"{stem}{counts[stem]}"
                    entry.gen = parent.gen + 1 if parent else 1
                    printed[entry.anchor_id] = entry

        printed = {e.anchor_id[2:]: e for g in register_groups for e in g.entries}
        for pid, entry in printed.items():
            parents = (p for p in parents_of[pid] if p in printed)
            for parent in sorted(parents, key=lambda p: (printed[p].kekule, printed[p].number)):
                other = printed[parent]
                if not lineage_numbers and entry.number.rpartition(".")[0] == other.number:
                    continue
                entry.parent_links.append((other.anchor_id, f"{other.name} ({other.number})"))

        # Move the documented origin branch without changing register numbering.
        first_branch = origin.get("branch")
        if first_branch:
            for chapter in chapters:
                if chapter.branch_id == first_branch:
                    chapters.remove(chapter)
                    chapters.insert(0, chapter)
                    break
            for number, chapter in enumerate(chapters, 1):
                chapter.ordinal = number
            order = {"#" + chapter.chapter_id: chapter.ordinal for chapter in chapters}
            river_branches.sort(key=lambda branch: order[branch.href])

    for chapter in chapters:
        for story in chapter.stories:
            if story.path in story_maps and not story.maps.plates:
                selected = story_maps[story.path]
                story.map_headings = selected if isinstance(selected, dict) else {}
                story.maps = geography(places, [], root_str, {"places": list(selected)}, seen_maps, safe_text)

    # Chronological public source register for scoped persons
    scoped_rec_ids: Set[str] = set()
    for pid in non_living_in_scope:
        for rid, _role in records_by_person.get(pid, []):
            scoped_rec_ids.add(rid)
    for chapter in chapters:
        for story in chapter.stories:
            for text in [story.lead, *(body for _, body in story.paragraphs)]:
                scoped_rec_ids.update(cited_records(text))
    sorted_recs = sorted(
        (records_by_id[rid] for rid in scoped_rec_ids if rid in records_by_id),
        key=lambda r: (r["year"] or 9999, r["date_iso"] or "", r["title"], r["id"]),
    )
    def in_this_book(rid: str) -> bool:
        return rid in scoped_rec_ids or not ruled_people[rid].isdisjoint(non_living_in_scope)

    living_records = [
        {"id": rid, "treatment": rule.treatment, "reason": "subject" if rule.treatment == "left_out" else "mentioned",
         "people": list(rule.living)} for rid, rule in record_rules.items() if ruled_people.get(rid) and in_this_book(rid)]
    living_records += [{"id": rid, "treatment": "kept", "reason": "owner_choice", "overrides": kept_records[rid][0], "people": list(people)}
                       for rid, (_, people) in kept_records.items() if ruled_people.get(rid) and in_this_book(rid)]
    living_records += [{"id": rid, "treatment": "link_dropped", "reason": "same_page", "people": []}
                       for rid in dropped_links - kept_records.keys() if rid in scoped_rec_ids]
    living_records.sort(key=lambda r: r["id"])
    sources: List[SourceEntry] = []
    source_no_by_record: Dict[str, int] = {}
    for idx, r in enumerate(sorted_recs, 1):
        source_no_by_record[r["id"]] = idx
        sources.append(
            SourceEntry(
                source_no=idx,
                record_id=r["id"],
                date_str=_fmt_date(r["date_iso"], r["year"], locale) or "—",
                year=r["year"],
                title=r["title"],
                volume=r["vol_title"],
                archive=r["vol_archive"],
                url=r["url"],
                portal=_portal_label(r["url"], locale),
            )
        )

    # Years span (prefer documented years over rough estimates)
    doc_years_all = [
        int(persons[pid]["birth_year"] or persons[pid]["death_year"])
        for pid in non_living_in_scope
        if persons[pid]["birth_year"] or persons[pid]["death_year"]
    ]
    rec_years_all = [int(r["year"]) for r in sorted_recs if r.get("year")]
    years_pool = doc_years_all + rec_years_all
    if not years_pool:
        years_pool = [int(persons[pid]["est_birth_min"]) for pid in non_living_in_scope if persons[pid]["est_birth_min"]]
    min_yr = min(years_pool) if years_pool else 0
    max_yr = max(years_pool) if years_pool else 0
    years_span = f"{min_yr}–{max_yr}" if (min_yr and max_yr) else ""
    river_min_year = min((rb.start_year for rb in river_branches), default=min_yr or 1650)
    river_max_year = max((rb.end_year for rb in river_branches), default=max_yr or 1980)

    for chapter in chapters:
        for plate in chapter.archival_plates:
            plate.source_no = source_no_by_record.get(plate.record_id, 0)
    for group in register_groups:
        for entry in group.entries:
            entry.source_refs = person_source_refs(entry.anchor_id[2:])

    # Open research questions linked to scoped persons (or all public items in family scope)
    linked_questions = {qid for pid in non_living_in_scope for qid in research_by_person.get(pid, [])}
    q_ids = [qid for qid in research_items_by_id if scope_norm == "family" or qid in linked_questions]
    research_questions = []
    public_topics = {}
    for qid in q_ids:
        item = research_items_by_id[qid]
        title = safe_text(item["title"])
        if title:
            public_topics[qid] = title
            research_questions.append(ResearchQuestion(len(research_questions) + 1, title, safe_text(item["detail"])))

    # Epigraph (only from explicit project.json book.epigraph, never random story text)
    epigraph_text = safe_text(str(book_cfg.get("epigraph") or "").strip())
    epigraph_source = safe_text(str(book_cfg.get("epigraph_source") or "").strip())

    cover_crop: Optional[str] = None
    cover_crop_caption = ""
    for ch in chapters:
        if ch.opener_crop:
            cover_crop = ch.opener_crop
            cover_crop_caption = ch.opener_caption
            break
    if not cover_crop:
        for r in sorted_recs:
            if r["crop_path"]:
                cover_crop = str(r["crop_path"])
                cover_crop_caption = f"{r['title']} ({_fmt_date(r['date_iso'], r['year'], locale)})"
                break

    # Person & Place Back-Matter Index (non-living only, clean surname handling)
    p_index_raw: List[Tuple[str, str, str]] = []
    place_anchors: Dict[str, List[str]] = defaultdict(list)
    seen_idx_pids: Set[str] = set()
    for grp in register_groups:
        for entry in grp.entries:
            pid = entry.anchor_id[2:] if entry.anchor_id.startswith("p-") else ""
            if pid in seen_idx_pids or pid not in persons or persons[pid]["withheld"]:
                continue
            seen_idx_pids.add(pid)
            p = persons[pid]
            label = _index_name(dict(p, full_name=p["recorded_name"]))
            if label:
                yr = f" ({year_text(p['birth_year'], p['birth_precision'], p['birth_year_end'], locale)})" if p["birth_year"] else ""
                p_index_raw.append((_fold(label).lstrip("([? "), label + yr, entry.anchor_id))
            for pl in (p["birth_place"], p["death_place"]):
                if pl and entry.anchor_id not in place_anchors[pl]:
                    place_anchors[pl].append(entry.anchor_id)

    profiles = [sp for sp in [opening_surname, *(ch.surname_profile for ch in chapters)] if sp]
    counted = coverage_cohort(persons.values(), shared)
    connected = [p for p in counted if p["in_main_component"]]
    if any(sp.provider == "cz-mvcr" for sp in profiles):
        years = int((cfg.get("living_policy") or {}).get("presumed_dead_after_years", 100))
        husbands = snapshot_husbands(con)
        survivors, residents = snapshot_people(con, counted, years)
    for profile in profiles:
        if profile.provider == "cz-mvcr":
            line = next((l for l in lineages if l["slug"] == profile.line_slug), None)
            exclude = (line or {}).get("mvcr_exclude") or {}
            omitted = set(exclude.get("people", []))
            slugs = {slug for b in branches_list if b["id"] in exclude.get("branches", [])
                     for slug in json.loads(b["extra_json"]).get("member_slugs", [])}
            cohort = [p for p in survivors if p["id"] not in omitted and p["slug"] not in slugs]
            married = {wife: name for wife, (pid, slug, name) in husbands.items()
                       if pid not in omitted and slug not in slugs
                       and not (shared and pid in persons and persons[pid]["withheld"])}
            profile.coverage = coverage(profile, cohort, residents, surname_forms(line) if line else (), married)
        else:
            profile.coverage = coverage(profile, connected, set())

    person_index = sorted(p_index_raw, key=lambda x: (x[0].removeprefix("dit "), x[1]))
    place_index = sorted(place_anchors.items(), key=lambda x: _fold(x[0]))

    # Story diagrams can only refer to people already present in this edition.
    registered = {entry.anchor_id for group in register_groups for entry in group.entries}
    for group in register_groups:
        for entry in group.entries:
            pid = entry.anchor_id[2:]
            entry.partners = [f"p-{p}" for p in spouses_of[pid] if f"p-{p}" in registered]
            entry.tree_years = person_years(persons[pid])
            if group.kind in ("descendants", "unlinked"):
                for parent in parents_of[pid]:
                    p = persons.get(parent)
                    if p and not p["withheld"] and p["full_name"] != t["unknown_name"]:
                        entry.tree_parents[f"p-{parent}"] = " ".join(
                            filter(None, (p["full_name"], person_years(p))))
            if scope_norm == "branch":
                # Keep the original spouse text only for people outside the diagram.
                outside = [persons[p]["full_name"] for p in spouses_of[pid]
                           if f"p-{p}" not in registered and p in persons and not persons[p]["withheld"]]
                if outside:
                    marriage = t["married"] + "\u00a0" + ", ".join(outside)
                    entry.tree_details = " · ".join(filter(None, (marriage, entry.tree_details)))
    registered_children = {
        f"p-{parent}": [f"p-{child}" for child in children if f"p-{child}" in registered]
        for parent, children in children_of.items() if f"p-{parent}" in registered
    }
    site = cfg.get("site") or {}
    glossary = site.get("glossary") if isinstance(site, dict) else None
    public_terms = {}
    if isinstance(glossary, dict):
        for label, definition in glossary.items():
            if not isinstance(definition, str) or not definition.strip() or not label.strip():
                continue
            if _private_text(label + " " + definition, living_only_names, living_slugs):
                privacy_warnings.append("Omitted a glossary entry referencing a living person.")
                continue
            public_terms[label.strip()] = definition.strip()

    family_page = None
    page_slug = primary_slug if scope_norm == "family" else str((active_lineage or {}).get("slug") or "")
    if scope_norm != "branch" and page_slug and page_slug not in hidden_slugs:
        from .book_branches import branch_page      # imports the charts, which import this module

        printed_people = {e.anchor_id for g in register_groups for e in g.entries}
        chapter_of = {c.branch_id: c.chapter_id for c in chapters if c.branch_id}
        entry_names = {b["id"]: str(b["name"]) for b in branches_list}

        def branch_href(branch):
            if branch.entry in chapter_of:
                return f"#{chapter_of[branch.entry]}"
            return f"#p-{branch.root}" if f"p-{branch.root}" in printed_people else ""

        def line_href(line):
            return next((f"#{c.chapter_id}" for c in chapters if not c.branch_id and set(line) & set(c.person_ids)), "")

        family_page = branch_page(
            branches.load_inputs(con), page_slug, {pid for pid, p in persons.items() if p["withheld"]}, edition == "general",
            branch_href, line_href, lambda b: entry_names.get(b.entry) or safe_text(b.name), locale,
            frozenset(a[2:] for a in printed_people))
        if family_page:
            river_branches = []

    model = BookModel(
        glossary=public_terms,
        scope=scope_norm,
        target=target,
        locale=locale,
        title=book_title,
        subtitle=book_subtitle,
        years_span=years_span,
        epigraph_text=epigraph_text,
        epigraph_source=epigraph_source,
        cover_crop=cover_crop,
        cover_crop_caption=cover_crop_caption,
        total_persons_in_scope=len(non_living_in_scope),
        max_generation=max_generation,
        lineages_legend=lineages_legend,
        fan_wedges=fan_wedges,
        horizon_rows=horizon_rows,
        river_branches=river_branches,
        river_min_year=river_min_year,
        river_max_year=river_max_year,
        branch_page=family_page,
        opening_surname=opening_surname,
        opening_geo=opening_geo,
        master_plate=master_plate,
        chapters=chapters,
        register_groups=register_groups,
        pedigree_plates=all_plates,
        deep_plates=deep_plates,
        deep_tails=deep_tails,
        research_questions=research_questions,
        sources=sources,
        source_no_by_record=source_no_by_record,
        person_anchor_by_slug=person_anchor_by_slug,
        registered_children=registered_children,
        living_records=living_records,
        guarded_records=guarded_records,
        withheld_urls=withheld_urls,
        person_index=person_index,
        place_index=place_index,
        privacy_warnings=privacy_warnings,
        restricted_count=restricted_count,
        rendition=rendition,
        left_out_ancestors=left_out_ancestors,
        withheld_people=[{"id": p["id"], "full_name": str(p["full_name"] or "")}
                         for p in persons.values() if p["withheld"]],
        published_names={p["recorded_name"] for pid, p in persons.items()
                         if not p["withheld"] and p["recorded_name"]
                         and (pid in scoped_person_ids or family_page and pid in family_page.people)},
        restricted_event_count=sum(len(persons[pid]["restricted_kinds"]) for pid in scoped_person_ids if pid in persons),
    )
    # A scan's text can name people the book never prints: a godfather, a later note about a child. An official without
    # dates counts as living and is on most registers, so their link alone doesn't take the text; their full name does.
    officiants = officiant_links(con)
    concerns_withheld = {r["record_id"] for r in con.execute("SELECT record_id, person_id FROM person_records")
                         if (r["record_id"], r["person_id"]) not in officiants
                         and (p := persons.get(r["person_id"])) and (p["withheld"] or p["restricted_kinds"])}
    for plate in (p for chapter in model.chapters for p in chapter.archival_plates if p.text):
        if (plate.record_id in concerns_withheld or _private_text(plate.text, living_only_names, living_slugs)
                or clearance_problems(escape(plate.text), model.withheld_people, model.published_names, ())):
            plate.text = plate.text_kind = ""
            model.plates_without_text.append(plate.record_id)
    named = {anchor[2:]: persons[anchor[2:]] for _, _, anchor in person_index}
    # The source catalogue can include a record with another, withheld participant.
    # Check every participant before illustrating a new page with its actual scan. An official is no obstacle.
    participants = defaultdict(set)
    subjects = defaultdict(set)
    for rid, pid, role in con.execute("SELECT record_id, person_id, role FROM person_records"):
        participants[rid].add(pid)
        if role in ("principal", "groom", "bride", "child", "resident", "deceased"):
            subjects[rid].add(pid)
    crops = {r["id"]: (r["crop_path"], participants[r["id"]], subjects[r["id"]]) for r in sorted_recs
             if r["crop_path"] and all(pid in persons and not persons[pid]["withheld"]
                                       and not persons[pid]["restricted_kinds"] or (r["id"], pid) in officiants
                                       for pid in participants[r["id"]])}
    topics = [(pid, public_topics[q]) for pid in named for q in research_by_person[pid] if q in public_topics]
    model.reading = select_reading(model, named, book_cfg, safe_text, _fmt_date, crops, topics)
    return model
