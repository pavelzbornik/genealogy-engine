"""SQLite schema and manifest compatibility. Sync owns the transaction."""
from __future__ import annotations

import sqlite3
from typing import Dict, Optional, Tuple

# Rebuild clean manifests whose visitor search may retain the corrections of SIDE cards.
SCHEMA_VERSION = "1.3.45"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS _meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS _file_manifest (
    path TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL,
    sha1 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS persons (
    id TEXT PRIMARY KEY,
    slug TEXT,
    given_name TEXT NOT NULL DEFAULT '',
    surname TEXT NOT NULL DEFAULT '',
    maiden_surname TEXT,
    full_name TEXT NOT NULL DEFAULT '',
    sex TEXT NOT NULL DEFAULT 'U',
    living_override INTEGER,
    familysearch_id TEXT,
    external_ids_json TEXT NOT NULL DEFAULT '{}',
    external_ids TEXT GENERATED ALWAYS AS (external_ids_json) VIRTUAL,
    name_variants_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    privacy TEXT NOT NULL DEFAULT 'default',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);
-- The site asks on every connection whether anyone is marked (engine/web/src/lib/restricted.ts).
CREATE INDEX IF NOT EXISTS idx_persons_restricted ON persons(id) WHERE privacy <> 'default' AND privacy <> '';
CREATE INDEX IF NOT EXISTS idx_persons_restricted_events ON persons(id) WHERE instr(extra_json, 'restricted_events') > 0;

CREATE TABLE IF NOT EXISTS person_legacy_ids (
    legacy_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    source_file TEXT NOT NULL,
    PRIMARY KEY (legacy_id, person_id)
);
CREATE INDEX IF NOT EXISTS idx_legacy_person ON person_legacy_ids(person_id);

CREATE TABLE IF NOT EXISTS relationships (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    from_person_id TEXT NOT NULL,
    to_person_id TEXT NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'accepted',
    proof_json TEXT,
    notes TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rel_from ON relationships(from_person_id);
CREATE INDEX IF NOT EXISTS idx_rel_to ON relationships(to_person_id);
CREATE INDEX IF NOT EXISTS idx_rel_kind ON relationships(kind, status);

CREATE TABLE IF NOT EXISTS relationship_evidence (
    relationship_id TEXT NOT NULL,
    record_id TEXT,
    confidence TEXT NOT NULL DEFAULT 'unk',
    note TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_relev_rel ON relationship_evidence(relationship_id);
CREATE INDEX IF NOT EXISTS idx_relev_rec ON relationship_evidence(record_id);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'accepted',
    date_iso TEXT,
    year INTEGER,
    year_end INTEGER,
    month INTEGER,
    day INTEGER,
    precision TEXT NOT NULL DEFAULT 'unknown',
    orig_calendar TEXT NOT NULL DEFAULT 'gregorian',
    orig_date TEXT NOT NULL DEFAULT '',
    place_id TEXT,
    address_id TEXT,
    address_unresolved TEXT NOT NULL DEFAULT '',
    organization_id TEXT,
    organization_role TEXT,
    occupation TEXT,
    detail TEXT NOT NULL DEFAULT '',
    conflict_note TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ev_kind ON events(kind, status);
CREATE INDEX IF NOT EXISTS idx_ev_place ON events(place_id);
CREATE INDEX IF NOT EXISTS idx_ev_addr ON events(address_id);
CREATE INDEX IF NOT EXISTS idx_ev_org ON events(organization_id);
CREATE INDEX IF NOT EXISTS idx_ev_year ON events(year);

CREATE TABLE IF NOT EXISTS event_participants (
    event_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    role TEXT NOT NULL,
    occupation TEXT,
    age_text TEXT,
    recorded_json TEXT,
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evp_person ON event_participants(person_id);
CREATE INDEX IF NOT EXISTS idx_evp_event ON event_participants(event_id);

CREATE TABLE IF NOT EXISTS event_evidence (
    event_id TEXT NOT NULL,
    record_id TEXT,
    confidence TEXT NOT NULL DEFAULT 'unk',
    note TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evev_event ON event_evidence(event_id);
CREATE INDEX IF NOT EXISTS idx_evev_rec ON event_evidence(record_id);

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    volume_id TEXT NOT NULL DEFAULT '',
    scan TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'other',
    date_iso TEXT,
    year INTEGER,
    date_text TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    orig_lang TEXT NOT NULL DEFAULT '',
    orig_text TEXT NOT NULL DEFAULT '',
    translation_text TEXT NOT NULL DEFAULT '',
    boxes_json TEXT NOT NULL DEFAULT '[]',
    -- Filled from private_record_marks for public records only.
    marks_json TEXT NOT NULL DEFAULT '[]',
    crop_status TEXT NOT NULL DEFAULT '',
    extraction_state TEXT NOT NULL DEFAULT 'complete',
    reading_confidence TEXT NOT NULL DEFAULT '',
    reading_review TEXT NOT NULL DEFAULT '',
    reading_note TEXT NOT NULL DEFAULT '',
    read_by TEXT NOT NULL DEFAULT '',
    cause_of_death_json TEXT NOT NULL DEFAULT '',
    diffs_json TEXT NOT NULL DEFAULT '[]',
    extra_json TEXT NOT NULL DEFAULT '{}',
    -- 1 for a record in a private volume, marked private on the record, or with no volume: the web shows no text or media for it.
    -- Set by sync; the default fails closed until then.
    private INTEGER NOT NULL DEFAULT 1,
    -- 1 when the canonical record JSON itself sets `"private": true`.
    record_private INTEGER NOT NULL DEFAULT 0,
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rec_vol ON records(volume_id);
CREATE INDEX IF NOT EXISTS idx_rec_state ON records(extraction_state);

-- Text of records in private family volumes (portal "family"): reports and engine search read it, the web never does.
-- For a cited reference from an imported tree that nobody has reviewed (portal "gedcom"), the title and date go here
-- too; NULL means they stayed in `records`.
CREATE TABLE IF NOT EXISTS private_record_texts (
    record_id TEXT PRIMARY KEY,
    summary TEXT NOT NULL DEFAULT '',
    orig_text TEXT NOT NULL DEFAULT '',
    translation_text TEXT NOT NULL DEFAULT '',
    title TEXT,
    date_iso TEXT,
    year INTEGER,
    date_text TEXT,
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

-- The marks of every record that has any, as stored. The web never reads this table.
CREATE TABLE IF NOT EXISTS private_record_marks (
    record_id TEXT PRIMARY KEY,
    marks_json TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS volumes (
    id TEXT PRIMARY KEY,
    archive TEXT NOT NULL DEFAULT '',
    portal TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    iiif_manifest TEXT,
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS places (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT '',
    admin_code TEXT,
    parent_place_id TEXT,
    lat REAL,
    lon REAL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    historical_names_json TEXT NOT NULL DEFAULT '[]',
    maps_json TEXT NOT NULL DEFAULT '[]',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS place_jurisdictions (
    place_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    from_year INTEGER,
    to_year INTEGER,
    volume_ids_json TEXT NOT NULL DEFAULT '[]',
    seat_place_id TEXT,
    denomination TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pj_place ON place_jurisdictions(place_id);

CREATE TABLE IF NOT EXISTS addresses (
    id TEXT PRIMARY KEY,
    place_id TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'house_number',
    label TEXT NOT NULL DEFAULT '',
    house_number TEXT,
    lat REAL,
    lon REAL,
    precision TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    history_json TEXT NOT NULL DEFAULT '[]',
    images_json TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_addr_place ON addresses(place_id);

CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',
    seat_place_id TEXT,
    seat_address_id TEXT,
    from_year INTEGER,
    to_year INTEGER,
    url TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    former_names_json TEXT NOT NULL DEFAULT '[]',
    identifiers_json TEXT NOT NULL DEFAULT '{}',
    sources_json TEXT NOT NULL DEFAULT '[]',
    sensitive_category TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_place ON organizations(seat_place_id);
CREATE INDEX IF NOT EXISTS idx_org_kind ON organizations(kind);

CREATE TABLE IF NOT EXISTS organization_identifiers (
    organization_id TEXT NOT NULL,
    scheme TEXT NOT NULL,
    code TEXT NOT NULL,
    source_file TEXT NOT NULL,
    PRIMARY KEY (organization_id, scheme, code)
);
CREATE INDEX IF NOT EXISTS idx_orgid_org ON organization_identifiers(organization_id);
CREATE INDEX IF NOT EXISTS idx_orgid_scheme_code ON organization_identifiers(scheme, code);

CREATE TABLE IF NOT EXISTS organization_names (
    organization_id TEXT NOT NULL,
    name TEXT NOT NULL,
    from_year INTEGER,
    to_year INTEGER,
    is_current INTEGER NOT NULL DEFAULT 0,
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orgname_org ON organization_names(organization_id);

CREATE TABLE IF NOT EXISTS branches (
    id TEXT PRIMARY KEY,
    line_slug TEXT NOT NULL,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    founder_ids_json TEXT NOT NULL DEFAULT '[]',
    relation_type TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

-- Computed by branches.recompute from the relationships; `branches` above only names them.
CREATE TABLE IF NOT EXISTS derived_branches (
    line_slug TEXT NOT NULL,
    position INTEGER NOT NULL,
    slug TEXT NOT NULL,
    kind TEXT NOT NULL,                 -- side, unlinked, part
    root_person_id TEXT NOT NULL,
    attach_person_id TEXT,              -- the person on the direct line a side branch leaves
    people INTEGER NOT NULL,
    probable INTEGER NOT NULL DEFAULT 0,
    year_from INTEGER,
    year_to INTEGER,
    name TEXT NOT NULL DEFAULT '',
    auto_name INTEGER NOT NULL DEFAULT 1,
    entry_id TEXT,
    parent_slug TEXT NOT NULL DEFAULT '',
    auto_slug TEXT NOT NULL DEFAULT '',
    married_in_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (line_slug, position)
);

CREATE TABLE IF NOT EXISTS derived_branch_members (
    line_slug TEXT NOT NULL,
    person_id TEXT NOT NULL,
    parent_id TEXT,
    part TEXT NOT NULL,                 -- line, side, twig, unlinked, rest
    branch_slug TEXT NOT NULL DEFAULT '',
    probable INTEGER NOT NULL DEFAULT 0,
    year INTEGER NOT NULL,              -- where the person stands in the drawing
    estimated INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (line_slug, person_id)
);

-- Positions for the website, computed by branch_layout so that web, chart and book draw the same tree.
CREATE TABLE IF NOT EXISTS branch_drawings (
    line_slug TEXT PRIMARY KEY,
    data_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS surnames (
    line_slug TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exceptions (
    id TEXT PRIMARY KEY,
    rule_id TEXT NOT NULL,
    entity_ids_json TEXT NOT NULL DEFAULT '[]',
    record_id TEXT,
    reason TEXT NOT NULL DEFAULT '',
    approved_at TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    internal_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_items (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    public_title TEXT,
    source_status_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT '',
    reason TEXT,
    next_step TEXT,
    public_flag INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_item_persons (
    item_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_requests (
    id TEXT PRIMARY KEY,
    source_id TEXT,
    status TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_events (
    id TEXT PRIMARY KEY,
    event_date TEXT,
    recorded_at TEXT,
    kind TEXT NOT NULL DEFAULT '',
    source_id TEXT,
    request_id TEXT,
    text TEXT NOT NULL DEFAULT '',
    public_text TEXT,
    item_ids_json TEXT NOT NULL DEFAULT '[]',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_log (
    id TEXT PRIMARY KEY,
    log_date TEXT NOT NULL DEFAULT '',
    volume_id TEXT,
    scans TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    person_ids_json TEXT NOT NULL DEFAULT '[]',
    record_ids_json TEXT NOT NULL DEFAULT '[]',
    text TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT '',
    same_attempt TEXT,
    persons_json TEXT NOT NULL DEFAULT '[]',
    matches_complete INTEGER NOT NULL DEFAULT 0,
    census_json TEXT NOT NULL DEFAULT '{}',
    coverage_json TEXT NOT NULL DEFAULT '[]',
    kind TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_slog_vol ON search_log(volume_id);
CREATE TABLE IF NOT EXISTS search_log_persons (
    log_id TEXT NOT NULL, person_id TEXT NOT NULL, role TEXT NOT NULL, how TEXT NOT NULL,
    source_file TEXT NOT NULL, PRIMARY KEY (log_id, person_id, role, how)
);
CREATE INDEX IF NOT EXISTS idx_slog_person ON search_log_persons(person_id, log_id);
CREATE INDEX IF NOT EXISTS idx_slog_attempt ON search_log(same_attempt);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    caption TEXT NOT NULL DEFAULT '',
    -- Those the photo lists and those marked on it.
    person_ids_json TEXT NOT NULL DEFAULT '[]',
    marks_json TEXT NOT NULL DEFAULT '[]',
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_persons (
    document_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    source_file TEXT NOT NULL,
    PRIMARY KEY (document_id, person_id)
);
CREATE INDEX IF NOT EXISTS idx_docp_person ON document_persons(person_id);

CREATE TABLE IF NOT EXISTS legacy_record_links (
    person_id TEXT NOT NULL,
    record_id TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL,
    PRIMARY KEY (person_id, record_id, origin)
);
CREATE INDEX IF NOT EXISTS idx_lrl_person ON legacy_record_links(person_id);
CREATE INDEX IF NOT EXISTS idx_lrl_rec ON legacy_record_links(record_id);

CREATE TABLE IF NOT EXISTS stories (
    path TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL
);

-- Materialized derived tables
CREATE TABLE IF NOT EXISTS person_computed (
    person_id TEXT PRIMARY KEY,
    in_main_component INTEGER NOT NULL DEFAULT 0,
    is_direct_ancestor INTEGER NOT NULL DEFAULT 0,
    primary_kekule INTEGER,
    all_kekules_json TEXT NOT NULL DEFAULT '[]',
    blood_relation TEXT NOT NULL DEFAULT '',
    is_blood INTEGER NOT NULL DEFAULT 0,
    is_living INTEGER NOT NULL DEFAULT 0,
    derived_status TEXT NOT NULL DEFAULT 'unk',
    birth_year INTEGER,
    birth_date TEXT,
    birth_place_id TEXT,
    death_year INTEGER,
    death_date TEXT,
    death_place_id TEXT,
    est_birth_min INTEGER,
    est_birth_max INTEGER,
    est_death_min INTEGER,
    est_death_max INTEGER,
    has_conflict INTEGER NOT NULL DEFAULT 0,
    profile_url TEXT,
    -- 1 when the place comes from another accepted event of the same kind, not from the chosen one
    birth_place_derived INTEGER NOT NULL DEFAULT 0,
    death_place_derived INTEGER NOT NULL DEFAULT 0,
    -- how certain the year is, for display only (`year_text`)
    birth_precision TEXT,
    birth_year_end INTEGER,
    death_precision TEXT,
    death_year_end INTEGER,
    reader_facts_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_reader_facts ON person_computed(person_id) WHERE reader_facts_json <> '{}';

CREATE TABLE IF NOT EXISTS person_records (
    person_id TEXT NOT NULL,
    record_id TEXT NOT NULL,
    via TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    confidence TEXT NOT NULL DEFAULT 'unk',
    PRIMARY KEY (person_id, record_id, via, role)
);
CREATE INDEX IF NOT EXISTS idx_pr_rec ON person_records(record_id);

-- The direct line for the site's pedigree, from core/ancestry_query.py. `step` is how well a parent link is known (doc, known,
-- prob, fam, mh, none). `line_ends` says which parents are missing and, as a code, why the line stops ('' for no reason).
CREATE TABLE IF NOT EXISTS parent_steps (
    child_id TEXT NOT NULL,
    parent_id TEXT NOT NULL,
    step TEXT NOT NULL DEFAULT 'none',
    PRIMARY KEY (child_id, parent_id)
);
CREATE TABLE IF NOT EXISTS line_ends (
    person_id TEXT PRIMARY KEY,
    missing TEXT NOT NULL DEFAULT '',
    code TEXT NOT NULL DEFAULT '',
    years TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS address_events (
    address_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    year INTEGER,
    kind TEXT NOT NULL,
    PRIMARY KEY (address_id, event_id)
);

CREATE TABLE IF NOT EXISTS reasoner_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    entity_ids_json TEXT NOT NULL DEFAULT '[]',
    message TEXT NOT NULL,
    explanation_chain_json TEXT NOT NULL DEFAULT '[]',
    exception_id TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    entity_type UNINDEXED,
    entity_id UNINDEXED,
    source_file UNINDEXED,
    title UNINDEXED,
    body,
    original UNINDEXED,
    title_terms,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE VIRTUAL TABLE IF NOT EXISTS visitor_fts USING fts5(
    entity_type UNINDEXED,
    entity_id UNINDEXED,
    title UNINDEXED,
    body,
    original UNINDEXED,
    title_terms,
    tokenize='unicode61 remove_diacritics 2'
);
"""


def init_schema(con: sqlite3.Connection) -> None:
    # executescript commits any open transaction before running the script.
    statement = ""
    for line in SCHEMA_SQL.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            con.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete SQLite schema statement")
    con.execute(
        "INSERT OR REPLACE INTO _meta(key, value) VALUES ('schema_version', ?)",
        (SCHEMA_VERSION,),
    )


def rebuild_schema(con: sqlite3.Connection) -> None:
    # DROP of a virtual table also drops its shadow tables. Read the catalog
    # before changing it, and let SQLite manage its own internal tables.
    objects = con.execute("""
        SELECT type, name FROM sqlite_master
        WHERE type IN ('view', 'trigger', 'table') AND name NOT GLOB 'sqlite_*'
        ORDER BY type='table', sql LIKE 'CREATE VIRTUAL TABLE%' DESC
    """).fetchall()
    for kind, name in objects:
        quoted = name.replace('"', '""')
        con.execute(f'DROP {kind} IF EXISTS main."{quoted}"')
    init_schema(con)


def read_manifest(con: sqlite3.Connection) -> Optional[Dict[str, Tuple[str, int, int, str]]]:
    try:
        row = con.execute("SELECT value FROM _meta WHERE key='schema_version'").fetchone()
        if row is None or row[0] != SCHEMA_VERSION:
            return None
        rows = con.execute("SELECT path, kind, mtime_ns, size, sha1 FROM _file_manifest")
    except sqlite3.OperationalError:
        return None
    return {path: (kind, mtime, size, sha) for path, kind, mtime, size, sha in rows}
