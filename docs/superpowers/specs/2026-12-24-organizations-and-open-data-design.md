# Organisations entity and shared open data search

## Goal and phasing

Add organisations as a first-class registry entity in `genealogy-engine`, then build the shared Czech and French open data search on top of it. Each phase ships in its own small PR so data formats stay minimal, old records are untouched in Phase 1, and web pages can be changed or switched off without touching canonical data.

1. **Phase 1 (PR 1): Organisation entity, commands, checks, and GEDCOM export.** Adds `data/organizations.json`, event-level `organization_id` and `organization_role`, SQLite indexing, CLI CRUD and merge commands, reasoner and age checks, and GEDCOM `OCCU`/`EVEN` + `AGNC` export. No migration of existing historical records.
2. **Phase 2 (PR 2): Organisation web pages and search.** Adds the organisation page, links on person, record, and place pages, and FTS5/Pagefind search indexing, gated behind a site feature switch.
3. **Phase 3 (PR 3): Linking open data records by official number.** Connects per-person open data records carrying structured `ico` or `siren` values to deduplicated `data/organizations.json` entries without rewriting those records.
4. **Phase 4 (PR 4): Shared open data search (`engine open-data`).** Shared core and Czech/French adapters reading official datasets directly, emitting one record per person and source entry linked to organisations, with privacy and age validation built in.

## Intended UI

- **Impeccable tier:** low (extends the existing Read-mode archival surface in `engine/web/src/styles/global.css` with no new visual world).
- **Prior art:** Skipped Open UI donor search because the organisation page reuses the app's existing `house/[id].astro` and `place/[slug].astro` entity-page pattern (breadcrumb, title, metadata chips, chronology axis, people cards, seat map, source pills) and the person page extends `PersonProfile.astro`.
- **Shape brief:**
  - Audience and mode: family readers browsing the private site (Read mode) who want to know what a company, regiment, factory, or school was, which relatives belonged to it, and which original records prove each link.
  - Show nothing twice, especially on phone screens.
  - Organisation page structure: breadcrumbs under place, serif heading, metadata chips (kind, active years, seat place, verification badge, direct official register link), plain summary with the seat street address in one line underneath, earlier names, people cards sorted by year carrying role, years, confidence, and per-entry source pills (with the non-kinship research-clue note shown only when at least two people without a proven relationship share the organisation), a separate chronology only for organisation-level events that are not a person's card, Leaflet seat map when coordinates exist, and organisation-level sources.
  - Person page integration: clickable organisation badge inline on `occupation`, `military`, and `membership` events in the life timeline, plus a compact `Organisations` card strip above `Houses` only when the person is linked to two or more organisations.
  - Responsive layout: single-column stacking below 760 px with non-wrapping life years and full-width organisation cards on phone.

### Organisation page mock (desktop 1280 px and phone 390 px)

![Organisation page desktop mock](2026-12-24-organizations-and-open-data/mock-org-desktop.png)

![Organisation page phone mock](2026-12-24-organizations-and-open-data/mock-org-phone.png)

### Person page mock (desktop 1280 px and phone 390 px)

![Person page desktop mock](2026-12-24-organizations-and-open-data/mock-person-desktop.png)

![Person page phone mock](2026-12-24-organizations-and-open-data/mock-person-phone.png)

## Phase 1: Organisation entity, CLI, validation, and GEDCOM

### Canonical data format

Store organisations in `data/organizations.json` as a JSON object keyed by `org_<slug>` (matching `data/places.json` and `data/addresses.json`). Keep the entry minimal so later adjustments stay cheap:

```json
{
  "org_lindenfeld_mill": {
    "name": "Lindenfeld Mechanical Mill & Foundry",
    "kind": "factory",
    "seat_place_id": "pl_lindenfeld",
    "seat_address_id": "addr_lindenfeld_14",
    "from_year": 1874,
    "to_year": 1952,
    "former_names": [
      {"name": "Lindenfeld Steam Mill", "from_year": 1874, "to_year": 1908}
    ],
    "identifiers": {
      "cz_ico": "00123456"
    },
    "url": "https://or.justice.cz/ias/ui/rejstrik-$firma?ico=00123456",
    "summary": "Steam-powered flour mill and iron foundry on the Lindenfeld millrace.",
    "sources": ["rec_register_00123456"]
  }
}
```

- **Controlled kinds (`ontology/core.json` `organization_kinds`):** `company`, `trade`, `association`, `owners_association`, `cooperative`, `military_unit`, `factory`, `school`, `guild`, `parish`, `municipality`, `estate`, `political_party`, `other`. `municipality` and `parish` represent an office or employer (town hall, parish office), never a duplicate copy of a place.
- **Official register links:** When `url` is omitted, derive the official register URL from `identifiers`:
  - `cz_ico` -> `https://or.justice.cz/ias/ui/rejstrik-$firma?ico=<ico>&jenPlatne=VSECHNY` (skipped for `political_party`, which is not listed in `or.justice.cz`)
  - `fr_siren` -> `https://annuaire-entreprises.data.gouv.fr/entreprise/<siren>`
- **Record URLs on source pages:** Source pages render `rec.url` directly without falling back to `volume.url`, and suppress bare portal home-page URLs (scheme and host with empty or `/` path and no query or fragment) so a record with no direct URL shows no external link. French INSEE death-list links pointing to `data.gouv.fr/.../fichier-des-personnes-decedees` render with a dedicated national-list label.
- **Identifiers uniqueness:** Each `(scheme, code)` pair in `identifiers` is unique across `data/organizations.json`.
- **Forbidden fields and site-controlled living-person sensitivity:** Reject financial amounts, capital, revenue, insolvency or debt flags, and private residential addresses of sole traders at write time. Organisations whose name, kind, or description reveals `health`, `religion`, `union`, or `party` carry an optional `sensitive_category` tag (inferred automatically during sync and linking when omitted). Visibility for **living** people is governed globally by `living_policy.sensitive_organizations` in `project.json` (`{"health": "hide", "religion": "hide", "union": "hide", "party": "hide"}` by default): `"hide"` omits the whole role from person, source, organisation, place, and house pages, lists, search, news, and GEDCOM; `"show"` displays the organisation, role, source title, and direct register link (when one exists) in full. **Deceased** people are unaffected.

### Linking people to organisations

Link a person to an organisation through an event, never through `relationships`:

- Add optional `organization_id` (foreign key to `data/organizations.json`) and optional `organization_role` (short plain string, such as `"managing director"` or `"corporal"`) on events (`occupation`, `military`, `membership`, `education`, `other`).
- Add `membership` to `ontology/core.json` `event_kinds` (category `life`, required role `principal`, `sets_life_bound: "alive"`). `membership` proves a person alive at its **start date** only; an open-ended or undated register entry never proves that someone is still living.
- Event dates (`date` and optional `date_end` or `year_end`) carry the from-to period of the person's involvement. Evidence stays on the event. An organisation never implies family kinship.

### SQLite, validation, and reasoner checks

- Bump `SCHEMA_VERSION` and add tables `organizations`, `organization_identifiers`, and `organization_names`, plus `events.organization_id` and `events.organization_role`.
- Write-time and hook checks:
  - Reject unknown `organization_id`, unknown `seat_place_id`, unknown `seat_address_id`, invalid `kind`, `to_year < from_year` (both on the organisation and on `former_names`), non-string/empty `name`, duplicate `(scheme, code)` identifiers, and forbidden privacy keys.
- Reasoner checks:
  - Soft finding if an event's year falls outside the linked organisation's `[from_year, to_year]`.
  - Age check: **hard** finding if `birth_date >= event_date` (birth on or after the event); **soft** finding if a person is younger than 18 at a modern official role (`company`, `owners_association`, `cooperative`, or `trade` officer/director/trader/candidate/donor). Historical child/apprentice work in factories or workshops is never flagged hard.

### Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Organization | `engine organization add` (and `registry upsert organizations`) | `engine organization list`, `engine organization show <id>`, web page `/organization/<slug>/` | `engine organization edit <id>`, `engine organization merge <keep> <drop>` | `engine organization remove <id>` | Remove blocks while any event or record points to the id, listing referencing ids; `remove --force` and `merge` both support `--dry-run` listing every change before writing. Merge rewrites every reference atomically under `workspace_lock`, preserves both names (keeping the dropped name in `former_names` if distinct), unions `identifiers` and `sources`, and deletes the dropped id. Visitors on the web site cannot edit. |
| Event organisation link | `record apply`, `person add-event` (`--organization`, `--org-role`) | Person profile timeline and `Organisations` strip, organisation page, `engine report person` | `person edit-event` (`--organization`, `--org-role`) | `person edit-event --clear-organization` or event removal | Evidence stays on the event; clearing the link keeps the event and its sources intact. |

### GEDCOM mapping (5.5.1 and 7.0 compatible)

Update `engine/core/export_gedcom.py` without breaking existing living-person redaction:

- `occupation` event with `organization_id`: emit `1 OCCU <role or occupation>` with `2 AGNC <organization name>`, `2 DATE`, `2 PLAC`, `2 SOUR`, and `2 NOTE` carrying the official register identifier and URL when present.
- `military` event: emit `1 EVEN` with `2 TYPE Military service` and `2 AGNC <organization name>` (standard in both GEDCOM 5.5.1 and 7.0, avoiding custom `_MILT` tags).
- `membership` event: emit `1 EVEN` with `2 TYPE Membership`, `2 AGNC <organization name>`, and `2 NOTE <organization_role>`.
- Living and protected persons follow the existing `hidden(pid)` check and emit no `OCCU`, `EVEN`, or `AGNC` lines.
- **Byte-for-byte invariance:** Existing GEDCOM exports for workspaces without organisations must remain identical byte for byte, verified by an automated regression test.

## Phase 2: Web pages, links, search, and privacy

- **Routes:** `/organization/<slug>/` (localized `/organizace/<slug>/` in Czech, `/organisation/<slug>/` in French), plus optional index `/organizations/`.
- **Feature switch:** Controlled by `site.features.organizations` in `project.json` (defaults to `true` when `data/organizations.json` is non-empty, `false` when empty). Setting it to `false` hides all organisation pages and links without touching canonical data.
- **Cross-links:**
  - Person page (`PersonProfile.astro`): inline link on linked events; show the `Organisations` card strip above `Houses` only when the person has two or more linked organisations.
  - Record page (`record/[id].astro`): `Organisation` metadata row linking to the organisation page when linked events cite that organisation.
  - Place page (`place/[slug].astro`): `Organisations here` card grid below houses when organisations have `seat_place_id == place.id`.
  - Non-kinship research-clue banner on the organisation page appears only when at least two people without a proven relationship share that organisation.
- **Search:** Index organisations in FTS5 (`entity_type = "organization"`) on `name`, `former_names`, `identifiers`, and `summary`, and include them in static Pagefind builds.
- **Privacy:** Living people follow `living_policy` on organisation pages, place pages, books, search, and GEDCOM. In visitor/public mode or books, any event tied only to a hidden living person is omitted from organisation timelines, people grids, and visitor search snippets.

## Phase 3: Linking open data lanes by official number

Once the Czech and French open data threads finish their per-person source layout (carrying structured `ico` or `siren` fields), add `engine organization link-open-data` (dry-run by default, `--apply` to write):

- Reads structured `ico` / `siren` metadata from existing records/events.
- Creates or reuses `data/organizations.json` entries keyed by `(scheme, code)` with official register links and seat `place_id`.
- Attaches `organization_id` and `organization_role` to the corresponding events without rewriting or replacing the existing records.
- Surfaces shared-organisation research hints whenever two or more people in the tree link to the same organisation.

## Phase 4: Shared open data search (`engine open-data`, Part C)

### Shared core (`engine/core/open_data.py`)

- Reads surnames and places from the workspace tree.
- Classifies surnames as `small_local` vs `common` using configurable counts (default `--max-national 800`), surname-scoped radius (default `--common-radius-km 15` via the existing `PlaceIndexProvider` from PR #250), `--core-lineages` to skip bare fragments of compound lineages, and a big-city guard.
- Clusters person appearances across datasets with stated certainty, matches against all canonical tree persons (including merged and renamed profiles) in strict priority order (official number plus name, existing source ID plus name, exact birth or death date plus name, birth year plus canonical municipality plus name), isolates undated same-name same-municipality hits into a separate `maybe_existing` bucket excluded from `batch.json`, and outputs a human-readable report before any write.
- Acceptance note on same-name/same-number overlap: during Czech acceptance verification, the single remaining candidate sharing a name and an official number with an existing workspace record turned out to be a duplicate caused by an unspaced numbered-list prefix (`"4)<Given> <Surname>"`) on an older undated court-register entry in `justice.angazovane_osoby`, while newer dated entries for the same shareholder omitted the prefix. Stripping leading numeric list prefixes (`^\s*\d+\s*\)\s*`) in `_split_cz_name` merges that undated entry with the dated shareholder record and matches it by `official_number_and_name`; distinct people in the same organisation with different birth dates remain separate.
- Generates import batches following the per-person record layout:
  - **One record per person and source entry**, with a plain human title, a summary stating the organisation or act (name, role, activity, from-to), a direct URL opening that exact entry, and zero internal dataset names or codes visible on the site.
  - Links multi-person organisations into `data/organizations.json` by official number (`cz_ico` / `fr_siren`) and surfaces shared organisations as a research hint only.

### Country adapters

Keep `genealogy-engine` core stdlib-only (`pyproject.toml` `dependencies = []`); load `duckdb` or `pyarrow` optionally at runtime with a clear message when reading Parquet or DuckDB extracts. Copy zero code from `kokes/od` (MPL-2.0).

- **Czech (`engine/adapters/cz/open_data.py`):** reads official source files directly (and supports existing local DuckDB extracts read-only for acceptance) across `justice`, `ares` (`od_ares.duckdb`: `ares.fosoby` joined with `ares.firmy`), `volby`, `res`, `psp`, and `udhpsh`.
- **French (`engine/adapters/fr/open_data.py`, `engine/adapters/fr/cog.py`, `engine/adapters/fr/leonore.py`, and upgraded `engine/adapters/fr/insee.py`):**
  - Upgrade `insee.py` to read Parquet files, apply the mandatory INSEE opposition list CSV, and resolve historical commune codes via `FrCogProvider` (implementing `PlaceIndexProvider`).
  - Add Base Léonore reader; reuse existing `mdh.py` and `insee_noms.py`.
  - Keep Sirene (`statutDiffusion == 'O'` only) and RNE Élus optional and off by default (`--include-sirene`, `--include-elus`).

### Built-in privacy and sanity validator

Every candidate person and record passes a mandatory validator before report or batch emission:

- **Field allowlist only:** name, birth/death date or year, municipality, organisation reference/role/from-to, source reference and direct URL. Reject financial/insolvency data and home addresses; tag health, religion, trade union, and political party entries for `living_policy.sensitive_organizations`.
- **Living and certainty defaults:** mark living unless a death is recorded; cap confidence at `prob`; never create a family relationship from a shared surname or shared organisation.
- **Opt-out exclusion:** exclude anyone on the INSEE opposition list and any Sirene unit with `statutDiffusion != 'O'`.
- **Age and date checks:**
  - Reject any record where `birth_date >= record_date`.
  - Reject any adult-role record (candidate, sole trader, company officer/director, political donor) where the person is younger than 18 at the record date.
  - Block undated same-municipality merges that would make the merged person younger than 18 at any attached adult-role record.
  - Emit a visible warning on exact `YYYY-01-01` birth dates (possible placeholder/filler date).
- **Bulk-import guard:** refuse to write an import batch exceeding a configurable person threshold (default 25) without an explicit `--confirm-bulk` flag.

## Open choices and recommendations

1. **Sole traders (OSVČ / entrepreneur individuel).**
   - **Recommendation:** Do not create a `data/organizations.json` entry for a sole trader by default. Store the trade, municipality, dates, official number, and register link on the person's `occupation` event and its record. Create organisation entries for multi-person or institutional entities (`company`, `association`, `owners_association`, `cooperative`, `military_unit`, `factory`, `school`, `guild`, `parish`, `municipality`, `estate`), reserving `trade` for named historical workshops with employees or successors.
   - **Why:** Prevents hundreds of one-person pages, avoids exposing sole traders' home seats, and keeps shared-organisation hints meaningful.
2. **Top-level menu link for `/organizations/`.**
   - **Recommendation:** No top-level header link by default. Keep the existing header compact and link organisations from person, place, and record pages plus search; optionally expose `/organizations/` from the places and overview pages, with `site.features.organizations_menu` available to turn a menu link on later.
3. **Existing historical mentions (regiments, factories, schools).**
   - **Observed volume:** Across both current workspaces, keyword counts show roughly 190 records mentioning military units, 140 mentioning factories/mills, 190 mentioning schools, and over 1,000 mentioning parishes/municipalities/estates (many are passing parish or place mentions rather than distinct employers).
   - **Recommendation:** Zero migration in Phase 1. Keep Phase 1 to new entries only; later add a dry-run suggestion tool that clusters repeated exact historical names (such as a recurring regiment or local factory) for manual review, with no automatic guessing.
4. **Canonical key vs official number.**
   - **Recommendation:** Key `data/organizations.json` by readable slug (`org_<slug>`), and enforce uniqueness on typed `identifiers` (`cz_ico`, `fr_siren`). Historical organisations have no official number, while modern ones may carry several identifiers.

## Hard to change later

1. **Canonical file shape and event-anchored link:** Putting `organization_id` and `organization_role` on events (instead of a separate person-organisation table) determines every event shard, SQLite query, and web view across workspaces.
2. **Identifier keying and slug IDs:** Once events and records reference `org_<slug>` IDs, renaming IDs touches every referencing shard (though `organization merge` can rewrite them).
3. **GEDCOM mapping (`OCCU` / `EVEN` + `TYPE` + `AGNC`):** Changing GEDCOM tags later alters downstream diffs for external tree exports and fidelity checks.

## Done when

- **Phase 1:** `engine organization add|edit|merge|remove|list|show` work end to end under `workspace_lock`; validation rejects unknown ids, duplicate official numbers, `to_year < from_year`, forbidden privacy fields, and under-18 / post-record birth dates; GEDCOM export emits `OCCU`/`EVEN` + `AGNC` for deceased persons and omits them for living/protected persons; full `uvx --from pytest pytest -q` gate passes.
- **Phase 2:** Organisation page renders on desktop and phone matching the approved mocks, cross-links appear on person, record, and place pages, FTS5 search finds organisations by current/former name and official number, living-person privacy holds in public mode and books, and `site.features.organizations: false` cleanly hides the UI.
- **Phase 3:** `engine organization link-open-data` links structured `ico`/`siren` records in a test fixture and on scratch copies without rewriting those records or creating duplicates.
- **Phase 4:** `engine open-data` runs read-only against existing local Czech and French open data caches with no new large downloads, matches the approved per-person record layout, explains any differences, creates zero duplicates of existing `Iod_cz_*` and `od_*` persons, passes all privacy and age-validator tests, and passes the full engine test gate.
