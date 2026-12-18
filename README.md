# genealogy-engine

Canonical Git-friendly genealogy data engine with:
- **Sharded JSON/JSONL canonical data model** (`persons`, `relationships`, `events`, `records`, `volumes`, `places`, `addresses`, `research`, `log`) safe for concurrent edits and Git history.
- **Incremental SQLite + FTS5 projection** (`work/engine.sqlite`) with zero external Python runtime dependencies (Python 3.9–3.14).
  Person summaries use accepted events for life milestones. Disputed events keep their status and date in the profile's event details.
  A profile lists the person's own events (principal, groom, bride, household member) apart from other people's records that name them as a parent, spouse, witness or godparent, or in a mention. When several sources record the same own event (same kind and status, an exact date on the same day, no conflicting place or address), the profile shows it once with each source's wording and link under it. The profile's life line and map use the same own events. The family and lineage maps also count events the person attended alive as a witness or godparent. A son's marriage that names his late father never places the father there.
- **Declarative 3-layer ontological reasoner** (`engine/ontology/core.json` + regional adapter rules) with CSP lifespan interval propagation, biological/role validation, and `exceptions.json`.
- **Dual-mode Astro web (`engine/web/`)** backed by built-in `node:sqlite` (`Node >= 22.12`):
  - **SSR mode (`npm run build:ssr`)** for instant local preview (< 1 s sync after edits).
  - **Static SSG mode (`npm run build:static`)** with Pagefind search and a Netlify Edge gate for personal invite links (`invites add|list|rename|renew|revoke`).
  - **`deploy netlify`** publishes the static build with `NETLIFY_AUTH_TOKEN` and `NETLIFY_SITE_ID` from the workspace `.env` (run under `op run --env-file .env -- ...` when `.env` holds `op://` references), so each family site on one machine deploys to its own Netlify account.
  - Multi-locale i18n (`cs`, `fr`, `en`) + French Republican calendar (1792–1805).
  - **`engine access`** (`status`, `take`, `next`, `done`, `block`, `check-env`) coordinates browser-based sources through one shared FIFO ticket queue (`sources.py` / `access.py`) and checks that workspace `.env` files hold only `op://` references.
- **Pluggable regional adapters (`engine/adapters/{cz,fr,it}/`)**:
  - Czech archives ontology & tools.
  - French adapters: IIIF Presentation 2.0/3.0 downloader (*Archives départementales*), ticket-queued browser downloads from Arkothèque viewers (AD38 Isère), FamilySearch microfilm frame lookup and filing under a view-only lease (`fr fsfilm`), *tables décennales* & 5-year census windows, Centre Généalogique du Dauphiné index search (`fr cgd`), *FranceArchives* links, conscription classes for France and Italy with the series to search (`fr classe`), offline search of the *Mémoire des hommes* name databases after a one-time CSV download (`fr mdh`), *mairie* civil registry letter generator (*Code du patrimoine* art. L213-2), and safe offline Geneanet GEDCOM diff (zero scraping).
  - Italian adapters: series and year coverage from the *Portale Archivi Nazionali* catalog (`it holdings`), Antenati IIIF manifests copied from the browser (`it iiif`), cached search of PDF finding aids (`it inventory`), the pages of a scanned Ivrea rubrica (ruoli matricolari name index) for one letter, rendered as PNG (`it rubrica`), and birth windows with Italian and Latin given-name search forms (`it window`).

## Quick start

```bash
# Scaffold a new family content repository (fr / cs / en) — automatically installs matching agent skills
python -I -X utf8 -m engine init ./my-family-tree --id famille-dupont --name "Famille Dupont" --locale fr --root-name "Jean Dupont" --root-sex M --root-birth-year 1890

# Sync or refresh portable agent skills (.agents/skills/ + .claude/skills/) according to project.json -> adapters
python -I -X utf8 -m engine --root ./my-family-tree skills sync

# Sync canonical files to local SQLite
python -I -X utf8 -m engine --root ./my-family-tree sync

# Run ontological reasoner & link audit
python -I -X utf8 -m engine --root ./my-family-tree check --main-only
python -I -X utf8 -m engine --root ./my-family-tree audit --section links --section content

# What the next session needs: open research threads, overdue requests, requests ready to send, recent log, content warnings
python -I -X utf8 -m engine --root ./my-family-tree report handoff

# Plan a request to an archive or office (channel, and the requests whose reply it waits for), then turn its draft into email links
python -I -X utf8 -m engine --root ./my-family-tree research request set <request_id> work/request.json
python -I -X utf8 -m engine --root ./my-family-tree research mailto work/requests/<draft>.md --request <request_id>

# Suggest highlights (fun facts) from the direct line, to check in the records and write up for the website
python -I -X utf8 -m engine --root ./my-family-tree ideas

# Inspect a record and preview a correction
python -I -X utf8 -m engine --root ./my-family-tree record show rec_1
python -I -X utf8 -m engine --root ./my-family-tree record update rec_1 '{"summary":"Baptism on March 2"}' --dry-run

# Inspect entries and preview registry changes. Omit --dry-run to apply.
python -I -X utf8 -m engine --root ./my-family-tree registry list places
python -I -X utf8 -m engine --root ./my-family-tree registry show addresses addr_4
python -I -X utf8 -m engine --root ./my-family-tree registry upsert addresses addr_4 '{"cadastral":{"section":"A"}}' --unset note --dry-run
python -I -X utf8 -m engine --root ./my-family-tree registry merge addresses addr_4 addr_dup --reason "Same house" --dry-run
python -I -X utf8 -m engine --root ./my-family-tree registry remove documents doc_2 --reason "Duplicate" --dry-run

# Remove a record applied by mistake (refuses while events cite it unless --cascade), or an empty volume
python -I -X utf8 -m engine --root ./my-family-tree record remove <record_id> --cascade --dry-run
python -I -X utf8 -m engine --root ./my-family-tree registry remove volumes <volume_id>

# List ages, occupations and names in a bundle's or record's text that no participant holds (exit 1 when any)
python -I -X utf8 -m engine --root ./my-family-tree record coverage work/bundle.json

# Mark a record checked by hand against its scan, then measure the coverage checks on marked records
python -I -X utf8 -m engine --root ./my-family-tree record verify <record_id>
python -I -X utf8 -m engine --root ./my-family-tree extraction eval

# Look up a person by ID, slug, FamilySearch ID, Kekulé number, or name
python -I -X utf8 -m engine --root ./my-family-tree person show <query> --json

# Set or clear FamilySearch IDs (single person, PERSON_ID=FS_ID pairs, or --batch JSON)
python -I -X utf8 -m engine --root ./my-family-tree person fs-id <person_id> <FS-ID>
python -I -X utf8 -m engine --root ./my-family-tree person fs-id <id1>=<FS-ID1> <id2>=<FS-ID2>
python -I -X utf8 -m engine --root ./my-family-tree person fs-id --batch fs_ids.json

# List and ingest browser-downloaded archive scans
python -I -X utf8 -m engine --root ./my-family-tree downloads list --json
python -I -X utf8 -m engine --root ./my-family-tree downloads ingest work/scans --count 3 --prefix scan

# Search a local copy of Kotík's 1897 surname dictionary
python -I -X utf8 -m engine surname index-kotik /path/to/ocr
python -I -X utf8 -m engine surname lookup Rybníček

# Surname section of the lineage pages: names to look up, cited origin text, official counts
python -I -X utf8 -m engine --root ./my-family-tree surname show
python -I -X utf8 -m engine --root ./my-family-tree surname origin fontanel --text "A diminutive of *fontaine* …" --source "A. Dauzat, *Dictionnaire étymologique des noms de famille* (1951)"
python -I -X utf8 -m engine --root ./my-family-tree surname import fr-insee --dep noms2008dep.txt --nat noms2008nat.txt --dry-run

# Export GEDCOM 5.5.1 (with living-person redaction)
python -I -X utf8 -m engine --root ./my-family-tree export gedcom -o tree.ged
```

`record show` prints the stored JSON, including private family text. Keep its output local. Pass `record update` an inline JSON object or a file such as `work/patch.json`. Remove `--dry-run` to save the listed changes. You can edit `title`, `summary`, `url`, `scan`, `kind`, `date` (a date string) and `transcription`. Use `null` to clear an optional field. The record ID and volume stay fixed. A volume change lists the files and events that would need to move.

A transcription string edits only `orig`. An object such as `{"transcription":{"translation":null,"orig_lang":"fr"}}` removes the translation and sets the language. Omitted fields stay as they were. A changed transcription clears `extraction_verified`. Check the scan again before running `record verify`.

Use `record apply` for a full extraction. It refuses a bundle that omits stored metadata, including review notes, causes of death and crop details. Copy those fields from `record show` or clear them explicitly. Re-extraction clears verification. Relocating events with an unchanged record keeps it.

`record apply` and `audit --section extraction` warn with `age_not_extracted` or `occupation_not_extracted` when a complete act's text gives an age or an occupation that no participant holds. An exception with the record id and the value the warning names dismisses one.

Registers often give the birth and baptism days together (`Februarii 6. / 7.`, `20/21. Julii`, or a record date `6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)`). The first day is the birth and the second the baptism. `backfill` dates a baptism event with the second day, and `audit --section extraction` reports `baptism_dated_birth_day` for an accepted baptism that still carries the first, with the probable baptism date. The check only reads; correct the event with `person correct-event`.

Use `event show ev_1` to inspect participants and evidence, including disputed or superseded claims.
`event update` accepts a JSON file or an inline object. Omitted fields stay as they are.
Use null to clear a date, place where optional, address, unresolved address explanation, occupation, detail or conflict note.
A new kind must fit the current roles. The address must belong to the selected place.
`person correct-event` and `person merge-events` still work.

```sh
engine event update ev_1 '{"kind":"birth","date":"1870-02-11","place_id":"pl_1","address_id":"addr_1","address_unresolved":null}' --dry-run
engine event update ev_1 '{"occupation":"spinner","status":"disputed","conflict_note":"Check page number","detail":null}'
engine event merge ev_1 ev_2 --reason "Two reports of the same birth" --dry-run
engine person set-occupation ev_1 I1 weaver --role mother
engine person set-occupation ev_1 I1 --role mother --clear
```

`record show rec_1 --media` and `record media rec_1` list the scan and preview in both folder layouts.
Removal leaves the record intact and stops if any matching file is a symlink, untracked or different from its committed copy.
Clear highlights separately to remove the boxes, crop status and crop note. Run again without `--dry-run` to apply a preview.

```sh
engine record boxes rec_1 --clear --reason "Wrong entry" --dry-run
engine record media rec_1 --remove --reason "Wrong page" --dry-run
```

Use `exception list` and `exception show exc_1` to inspect approvals.
Correct the reason or citation with `exception update exc_1 '{"reason":"Checked the original","record_id":"rec_1"}'`.
A null `record_id` clears the citation. The rule and entity IDs identify the approved finding and stay fixed.
Preview removal with `exception remove exc_1 --reason "Reading corrected" --dry-run`.
If the rule check would reopen a soft finding, review it and add `--allow-soft` to accept that outcome.
Manage cross-record approvals through `person accept-conflict`.

Fix a participant attached with the wrong role with `person set-role <event_id> <person_id> <role> [--reason "..."]`. Age, occupation and `recorded` stay, and `--from-role` picks one participation when the person takes part twice. Remove a person who does not belong to an event with `person remove-participant <event_id> <person_id> --reason "..."`; the person stays, and `--role` picks one participation. Both check the role against the event kind and its cardinality (free the groom's place with `set-role` or `remove-participant` before you give it to someone else), run the reasoner check like the other edits, and write a `participant_correction` row to the research log with the event's records and the reason. They warn when the event is left without a required role (a marriage with no bride) or the removed person takes part in no other event, and they drop any `accept-conflict` exception of the event's people whose reading groups the change altered, so that conflict is shown again. An event's last participant cannot be removed; use `event supersede` to keep the claim in its history.

Use `event show <id>` to read the full JSON for an accepted, disputed or superseded event, including its participants and evidence. Supersede a claim when a better reading replaces it. Remove an event entered by mistake only if nothing refers to it. Its people, source records and scans stay in place. Use `person remove` only for an unreferenced person. After `person remove-participant`, the correction log still refers to that person and blocks removal. For a confirmed duplicate, use `person merge <keep_id> <drop_id> --dry-run` to preview the merge.

```sh
engine event show ev_birth_1850 --json
engine event supersede ev_birth_1850 --reason "The register gives a different date" --dry-run
engine event remove ev_duplicate --reason "Entered the baptism twice" --dry-run
engine person remove P42 --reason "Entered an unused person by mistake" --dry-run
```

Commit the workspace first. Check the IDs and files in the preview, then omit `--dry-run` to apply the change and log the reason. Removal lists blocking references, including project roots, relationships, participants on superseded events, research entries and exceptions. Resolve them before retrying. Keep the entry if removing it would mean rewriting history.

When two records describe one event, such as two newspaper reports of one wedding, fold the second event into the first with `person merge-events <keep_event_id> <drop_event_id> --reason "..." [--dry-run]`. The kept event gains the other's citations, its participants and any field it lacks, and a participant on both events keeps the first value of each field. The second event is deleted, and exceptions that named it name the kept event. The command refuses events that differ in kind, date (a qualified date such as `BEF 1900` differs from `AFT 1900`; an empty date takes the other's), place, address or status, a second holder of a single role (merge the people first), and a participant whose age differs (fix it with `person set-age` first). Other differing values, such as a spelling in `recorded`, keep the first event's value and come back as warnings. It runs the reasoner check and writes an `event_merge` row to the research log that holds the deleted event as it was. The row is written before any event file changes; if a later write fails, both events are put back, and the row stays in the log with a copy of the deleted event, even when putting it back fails. `--dry-run` runs the reasoner check too.

Use `relationship add` to link people who already exist. Give a JSON object or a path to a JSON file. For `parent_child`, put the parent first and use `father`, `mother`, `adoptive_father` or `adoptive_mother`. For `couple`, use `marriage` or `unmarried`. Cite at least one existing record with confidence `doc`, `prob`, `fam` or `mh`.

```sh
engine relationship add '{"id":"rel_pair","kind":"couple","role":"marriage","from_person_id":"P1","to_person_id":"P2","evidence":[{"record_id":"rec_vows","confidence":"doc"}]}'
engine relationship show rel_pair
engine relationship update rel_pair '{"status":"disputed","notes":null}' --reason "Two couples share these names" --dry-run
engine relationship add-evidence rel_pair '{"record_id":"rec_census","confidence":"prob","note":"Same house"}'
engine relationship add-evidence rel_pair '{"record_id":"rec_census","replace":true,"confidence":"doc"}' --reason "Checked the original" --dry-run
engine relationship remove-evidence rel_pair rec_census --reason "Wrong household" --dry-run
```

All relationship writes support `--dry-run`. Check the IDs and files before applying a correction. `show` prints the full JSON even for disputed or superseded claims. `update` accepts kind, role, status (`accepted`, `disputed` or `superseded`), notes and proof. Omitted fields stay, including nested proof fields. Use JSON null to clear notes, proof or a citation note. With `"replace":true`, only the named record's citation changes. Add the right source before removing the last one. Updates, replacements and removals require a reason in the research log.

Use `relationship retarget <rel_id> --from <person_id> --reason "..."` to change the parent, or `--to` to change the child. For couples these select the first and second partner. The ID, kind and role stay. Adding `--evidence <record_id> --confidence doc` replaces **all** citations and saves the previous ones in the log. Otherwise the command warns that the old evidence stays. `relationship remove <rel_id> --reason "..."` refuses referenced links and logs the deleted relationship for manual recovery. Both people stay. Graph edits run the reasoner and reopen accepted conflicts when their readings change.

Mark a parent the records never name, such as the father of an illegitimate child who was never legitimized, or both parents of a foundling, with `person unnamed-parent <person_id> father|mother --record <record_id> [--note "..."] [--public]`. The record is the one that leaves the parent out, normally the baptism. Running the command again replaces the mark, and `--clear` removes it. It refuses while an accepted relationship already gives that parent. The fan chart then hatches the parent's slot and the whole wedge behind it, so the line reads as ended rather than unresearched. It does so only for a child born at least 100 years ago, or when `--public` records the family's consent. When a later record links a parent anyway, the chart shows that parent and `audit --section graph` reports `unnamed_parent_conflict` until the mark is cleared. `record remove` refuses while a mark cites the record, and `--cascade` clears the mark.

**French surname coverage.** After a French INSEE import, each lineage page compares the published births with connected people in the synced tree. It uses the birth surname and the spellings in the imported counts. Sync after editing the tree and rebuild static sites to refresh the estimate. Reimport after changing lookup spellings. The national estimate applies metropolitan French date rules to births with an unknown country and to French births with no known department. The card states how many it includes this way. Only known French departments receive regional counts. Known foreign births stay excluded. The [INSEE scope](https://www.insee.fr/fr/statistiques/3536630) excludes metropolitan births before 1946 when the person died before 1972. The four overseas departments and Saint-Pierre-et-Miquelon start in 1900. Anonymous totals cannot identify individuals. A suppressed spelling prevents a comparison. When several spellings share a pooled count, the site shows only the national ratio because a departmental total may be incomplete.

**Italian surname lookup.** Run `python -I -X utf8 -m engine surname lookup Fontello --source it` to check saved Italian pages. The command works offline and leaves the tree unchanged. Use `--directory PATH` or put UTF-8 HTML files in `genealogy-engine/it-surnames` under `XDG_DATA_HOME`, then `LOCALAPPDATA`, otherwise `~/.local/share`. An explicit `--directory` must exist. Either file is optional.

- Save the appropriate letter page from [Ganino](https://ganino.com/cognomi_italiani) as `cognomi_italiani_f.html` for F. The lookup compares whole headwords, ignoring case and normalizing curly apostrophes. Accents and spelling differences matter. A short excerpt may discuss several spellings. Read the source before assigning a meaning.
- Save the Italian-language surname page from [Antenati Italiani](https://www.antenati-italiani.org/it/cognomi) as `antenati-italiani-fontello.html` for Fontello. Use the lowercase name with spaces and straight apostrophes preserved. Keep the canonical link in the HTML. The table counts contributed events by municipality and period. Multiple events may concern one person. A shared surname alone establishes no family connection.
- The [Mappa dei Cognomi](https://www.mappadeicognomi.it/info.php) link opens a map based on 1990s telephone directories. Check it manually. Its municipal coverage cannot be compared to birth counts.

`not_loaded` means the file is absent. `no_exact_match` means the saved dictionary page contained no matching headword. `link_only` means the command generated a URL without visiting it. Cite checked results with `surname origin --source` and retain any existing national birth statistics.

**Czech surname lookup.** Build once from local OCR of Antonín Kotík, *Naše příjmení* (Prague, 1897).
In one directory, save the DjVu XML file `naepijmenstudie00kotgoog_djvu.xml` as `book.xml` and the
Czech National Library's Kramerius `TEXT_OCR` pages from volume `uuid:21318cf0-28b5-11dd-93aa-000d606f5dc6`
as UTF-8 files named by printed page (`48.txt`, etc.). The XML repeats early pages and skips 48 through 89.
Those 42 text files are required. Include the rest of pages 1 through 290 to match both transcriptions.
The importer checks the XML digest because the scan numbering applies only to this copy.

`surname index-kotik DIRECTORY` rebuilds `~/.local/share/genealogy-engine/kotik-1897/book.sqlite`.
The data directory follows `XDG_DATA_HOME` or `LOCALAPPDATA` when set. Both commands accept `--book PATH` for a separate database. Delete the generated file to remove the index.
No family records change. `surname lookup NAME` works offline and ignores case and diacritics.
Results retain each spelling, printed page, chapter, original index line and any matching excerpt.
A `gloss_candidate` is a possible explanation copied from OCR. A `passage` locates the name in context.
An `index_only` entry has a page reference without a confirmed passage. When no indexed passage matches,
`text_only` lists capitalized words in the book that could be the name. An empty list means no match. The build count `unparsed_index_lines` includes headers and other nonempty lines without a usable reference.
To save short excerpts for a lineage, run `surname import kotik --line rybnicek --dry-run`, then repeat without `--dry-run`. Repeat `--line` for several lineages. This uses the local index and the same optional `--book PATH`. The site reads saved evidence offline. Each Kotík citation links to the printed page in the Czech National Library. Only following the link opens the library. For other citations, use `[article title](https://example.org/article)` in `--source`. If the book cannot be read, the command reports failure and keeps the previous result. A first failed import records that the book was unavailable. Changing lookup names clears saved evidence. Use `surname clear-book rybnicek` to remove it independently.

Use `surname origin rybnicek --meaning "By a pond" --category "Residence" --text "A possible reference to a small pond." --source "Illustrative dictionary" --status possible` to supply a reading. Only set `--status reviewed` after checking the source. A changed excerpt flags a reviewed reading for another look. Wording edits keep an omitted heading, category and status. Replacing the heading defaults to possible. Set an explicit status to acknowledge the new evidence, or use `--clear` to remove the editorial reading alone. Batch steps use `lines` for the book import, `line` for single edits and `sources` for citations.

Review the wording before writing a family origin. The book can give several explanations for one spelling.

Set, change or clear one participant's stated age with `person set-age <event_id> <person_id> "23"` (`--clear` removes it, `--role` picks one participation when the person takes part twice). Events written before ages were extracted get them from `backfill-ages [--apply] [--kind marriage|death|burial]`, a dry run by default. It reads `transcription.orig` of the one `doc` record an accepted marriage, death or burial cites, and fills the `principal` of a death or burial when the act states exactly one age, or the `groom` and `bride` of a marriage when it states exactly two, in that order. Before each age, the last given name of the act's participants must be that person's, with their surname in the text and no kinship word (`fils`, `syn`, `Witwe` ...) between the name and the age, so a parent's or witness's age is never placed on them. On a marriage, a groom named after a son word (`fils`, `syn`, `Sohn`, `filium` ...), a bride named after a daughter word (`fille`, `dcera`, `Tochter`, `filiam` ...), or both named after either, is skipped as `named_as_parent`: the act is then their child's marriage, cited as evidence for theirs, and the ages are the child's and the child's spouse's. A bride whose groom shares his father's name and states his parents after his age is skipped too. A death register's labelled age column (`[Věk] 85`, or `stáří 80 let` right after a `|` column break) needs no name. It writes the years as digits, never overwrites an age, and skips a record that another such event also cites. The output lists what it filled, each with the phrase it read, and, under `skipped`, the cases an agent should place by hand after reading the act (`ages_ambiguous`, `name_not_before_age`, `named_as_parent`, `infant_age`, `shared_record`, `several_doc_records`, `participants_unclear`); `counts` holds every reason, including `has_age`, `no_age`, `no_transcription` and `no_doc_record`.

An event that cites no record (every `evidence.record_id` is null), such as one migrated from an older biography, can hold a copy of a record's reading in `detail` or `conflict_note`. A corrected reading never reaches it. When `record apply` (alone or in `batch`) changes a record's summary, original text or translation, it warns about each such event of the record's people whose text has a word the old reading had and the new one lacks, or an uncertain reading `(?)`. `record reading` warns about the same events that have `(?)`. Each warning names the `person correct-event` and `person add-evidence` commands that fix the event. `audit --section extraction` reports `unlinked_event_uncertain_reading` for an event with `(?)` that cites no record when the same person has a record from the same year with `reading_review=reviewed`.

### Rehearse a batch

See `engine batch --help` for operations and keys.
Save a manifest like this one as `work/steps.json` in the workspace.

```json
{"steps": [
  {"op": "research source set", "id": "hall", "entry": {"name": "Town Hall"}},
  {"op": "research add", "entry": {"id": "Q1", "title": "Check the register"}},
  {"op": "research request set", "id": "R1", "entry": {"source_id": "hall", "item_ids": ["Q1"]}},
  {"op": "case new", "case_id": "C1", "subject": "Two couples named Reed"},
  {"op": "case candidate", "case_id": "C1", "candidate_id": "east"},
  {"op": "case task", "case_id": "C1", "candidate_id": "east", "layer": 1, "description": "Check witnesses"}
]}
```

`engine batch work/steps.json --dry-run` rehearses steps in order on a copy.
Each sees earlier writes. Omit `--dry-run` to apply after a successful rehearsal.
Changes between passes can cause partial writes. Check the report before retrying.
Use stable IDs for dependencies. Get generated event IDs from the applied result before using
`research fix` in a later manifest. Its `entry` can contain `{"cancel":true}` to preserve the original event and cancel it.

Use CLI command names and workspace-relative paths.
Surname steps take one `line` and lists for `names` or `sources`. Imports take a nonempty `lines` list
or default to all lineages. Keep both files unchanged across passes.
Use objects or JSON paths for `bundle`, `entry`, `changes`, `patch`, `recorded` and `assignments`.
Use a list of dotted paths for registry `unset`. To clear notes, stated age or occupation, set
`text`, `age_text` or `occupation` to null. Use an empty object to clear `recorded`.
For `person fs-id`, put all assignments in one map, such as `{"I1":"ABCD-123","I2":null}`.
Use `person link-record` and `unlink-record` for legacy links. For event citations, use
`person add-evidence` with `"replace":true` in the entry to correct one citation.
`relationship add-evidence` accepts the same flag with a reason on the step.
Use `person merge` only for duplicates. Preview the retained ID and references before applying.

| Run separately | Why |
|---|---|
| `record media --remove` and `record remove` without `--keep-media` | Rehearsal has no Git index or original scans to verify. Set `"keep_media":true` for batch record removal. Cascade still requires `"cascade":true`. |
| `invites add` and `invites renew` | Each invocation issues a different one-time key. Keep it out of batch reports. Rename and revoke work in a batch and take effect on the next site build and deploy. |
| Queries, reports and nested batches | Read commands have no write to rehearse. Put dependent steps in one manifest so the whole sequence passes before any write. |
| Setup, Git operations, GEDCOM imports, backfills and maintenance | These manage whole workspaces, indexes or generated files, or allow partial results. The copy contains only project settings, canonical data and the SQLite cache. |
| Archive and download tools, access tickets and deployment | They use external files, credentials or live services that the copy cannot isolate. |

### Correct a search

Use the ID from `log add` or `report log`. If you checked only part of the index, change the outcome to `limited` so coverage lists the census year as missing again.

```sh
engine log show log_17
engine log fix log_17 '{"outcome":"limited"}' --reason "Index ends at page 8" --dry-run
engine log fix log_17 work/correction.json --reason "Index ends at page 8"
engine log cancel log_19 --reason "Duplicate entry" --dry-run
```

Pass the same JSON inline or in a file. Omitted fields stay, including fields inside `census`. Arrays such as `persons` and `coverage` replace the whole list. Use JSON null to clear an optional field. The complete entry must pass validation. If a legacy reference is invalid, correct it in the same patch. Check the preview and omit `--dry-run` to append the change to this month's log.

`log show` returns the original entry, its correction history and the current entry. After cancellation the current entry is null and the ID stays reserved. Reports, search and coverage use only current entries. Audit entries and FamilySearch sync markers are read-only. Use `log add --same-attempt <id>` to group related searches for counting. Each entry keeps its own ID and outcome.

### Registry edits

- Use `registry list <kind>` and `registry show <kind> <id>` for volumes, places, addresses and documents. Register linked entries first, including volumes named in jurisdictions and people named in documents.
- Preview `registry upsert <kind> <id> patch.json --dry-run`. Objects merge recursively, arrays replace the old array and JSON null stays null. To delete fields, use `registry upsert <kind> <id> '{}' --unset extra.note --unset url`. Both document layouts keep their original shape.
- Use `registry remove <kind> <id> --reason "Duplicate" --dry-run` to find references. Resolve them before removing the entry. Historical removal logs keep their old volume IDs.

### Cross-record consistency

Each participant can carry `recorded`: what that record itself writes about the person, as opposed to the canonical name. Keys are `given`, `surname`, `birth_surname`, `origin`, `origin_place_id` and `house`; brackets keep uncertain letters (`Br[u/a]mwell`). Give it in `record apply` bundles and `person add-participant`, or change it with `person set-recorded <event_id> <person_id> JSON` (`{}` removes it).

The engine compares one person's forms across their records. It folds case, diacritics, bracket readings, the adapters' `name_folding` (spelling patterns and pairs such as old orthography and German spellings, case endings of surnames, given names and places while at least 3 letters remain, a mobile e, alternatives such as `A recte B`, filler words such as `snad`, and surname particles written joined or apart such as `de la Haye` and `Delahaye`) and given-name equivalents across languages (French, Latin, Czech and German forms, with old French spellings such as Jehan), and groups forms that match or nearly match. A word ending in `.`, `:` or `…` (`Joh.`, `Nepom:`, `Brun[…]`) matches any word it begins, and such a form joins the one group it fits; one that fits several groups counts for none. Given names match in any word order, and a shorter name joins the one longer reading that holds all its words (`Anna` in `Anna Maria`). A profile given name is read without notes in parentheses and without a last word that is one of the person's surnames, and a profile with no given name whose surname is a given name no record gives as a surname is read as having it in the wrong field. A majority reading with one outlier is normal. Three groups, or two groups of one record each, is listed as an `info` finding: `cross_record_name`, `cross_record_birth_surname` (a woman's surname that matches her husband's counts as her married name), `cross_record_birth_year` (from the stated age, with months, weeks, days, hours and minutes as parts of a year and `32 10/12` or `24½` as fractions; 2 years of tolerance, 5 over age 60) or `cross_record_origin` (place or house number). Origins and house numbers change over a life, so they are listed only when a reading comes back after another had replaced it (A, B, A by year). `audit --section consistency` lists them, direct ancestors first, and `record apply` warns when the new record starts a group of its own. These findings never block a write.

Check the scans. Fix a misreading with `person set-recorded`. When the scans do differ (a stepfather's surname, a second marriage), `person accept-conflict <person_id> name|birth_surname|birth_year|origin --reason "..."` writes an exception for the current groups; a later record with a new reading lapses it, and `--remove` drops it. `audit --section consistency --accepted` lists the accepted ones with their reasons.

Records applied before `recorded` existed get it through a backfill: `consistency export OUT.jsonl [--persons kekule|all]` writes each record's transcription with the participants of the events it is the primary source of (an event's lowest cited record id, the one its forms are compared under), a text model fills `recorded` per participant, and `consistency import IN.jsonl [--dry-run]` writes it back. Import refuses a value whose words are not whole words of the record's original text or translation (house numbers by their digits, `origin_place_id` by the place's name), a participant listed under another record, and a value that differs from an earlier line's, and reports what it wrote and refused.

`person correct-event`, `person add-evidence` and `person add-participant` take their JSON argument as a file path or inline: `person correct-event I1 ev_1 '{"detail": "..."}'`.

`record apply` writes each event to the file of its record's volume, removes its copy from `data/events/unlinked/`, and leaves any copy of the same event id in another volume's file. `check` fails when one event id is stored in two files; `check --fix-event-copies` keeps the copy in the file its record's volume picks and removes the others. To move an event there and remove those copies, run `record apply --relocate-events bundle.json`. Submit the stored record unchanged and each event once. Each event must cite that record, keep its kind, and carry the evidence and participants of every stored copy. Its other fields come from the bundle: `replaced_events` lists each overwritten or removed copy whose content differed, with its file, so you can check what was dropped. Edits to records, people, relationships and exceptions go in a separate bundle.

The SQLite `birth_date`, `death_date`, and corresponding place fields come from birth and death events. When the chosen birth or death event has no place, the place comes from another accepted event of the same kind whose date agrees (same full date, years at most one apart, or no date to compare). When those events name different places, the place stays empty. A derived place sets `birth_place_derived` or `death_place_derived` to 1. The `birth_year` and `death_year` fields prefer a year recorded for the vital event and can fall back to a baptism or burial year for chronology. Both GEDCOM exports keep baptisms (`CHR`) and burials (`BURI`) as separate events when privacy settings permit. Run `sync` to refresh an existing SQLite database after upgrading the engine.

## Cases for couples with the same names

Use `case list` to find a case and `case show` to see its notes, anchors, candidates, attached records and tasks, including completed outcomes. Run these examples from the engine checkout.

```bash
python -m engine --root ./my-family-tree case new mill --subject "Two couples at the mill"
python -m engine --root ./my-family-tree case update mill '{"notes":"Compare witnesses"}'
python -m engine --root ./my-family-tree case candidate mill west --label "West bank"
python -m engine --root ./my-family-tree case record mill west r1 --house 7
python -m engine --root ./my-family-tree case update-record mill west r1 '{"houses":["17"]}'
python -m engine --root ./my-family-tree case task mill west --layer 1 --desc "Find marriage"
python -m engine --root ./my-family-tree case update-task mill t1 '{"description":"Check marriage index"}'
python -m engine --root ./my-family-tree case done mill t1 --outcome "Index missing"
python -m engine --root ./my-family-tree case reopen-task mill t1
python -m engine --root ./my-family-tree case show mill
python -m engine --root ./my-family-tree case detach mill west r1 --dry-run
```

Updates take a JSON object or file. Omitted fields stay unchanged. Edit a case's `subject` and `notes`, an attachment's `summary`, `houses` and `people` (objects with `name` and optional `role`), or a task's `description`, `layer` (1 to 3), `candidate_id` and `outcome`. Use null to clear notes, attachment details or an outcome. Reopening a task keeps its outcome.

Attach a record ID once per target (`anchor` or a candidate ID). For older duplicates, add `--occurrence 2` to `update-record` or `detach` for the second matching ID on that target in the current `show` order. Check the order again after detaching. Neither command changes the source record.

Run `case candidate mill west --status excluded --reason "Different parents"` to retain evidence and skip that candidate's tasks. Use `--status open` to resume or `confirmed` for a match. `case archive mill` pauses the whole queue. After `case reopen mill`, `case status mill` shows the earliest unfinished layer for open candidates.

Preview updates, archive, reopen, detach and removals with `--dry-run`. `case remove-task mill t1` deletes its outcome too. Task IDs stay fixed and new tasks get fresh IDs. `case remove-candidate mill west` requires no attached records or tasks, even completed ones. `case remove mill` deletes the case including its notes only when no anchors, candidates or tasks remain.

## Research items and sources

Use the same workspace as in the quick start. Save `{"id":"Q1","title":"Find the mill register","extra":{"sources":[{"id":"S1"}]}}` in `work/item.json`. These commands create the archive and question, then preview a correction.

```bash
python -I -X utf8 -m engine --root ./my-family-tree research source set S1 '{"name":"Milltown Archive"}'
python -I -X utf8 -m engine --root ./my-family-tree research add work/item.json
python -I -X utf8 -m engine --root ./my-family-tree research item show Q1
python -I -X utf8 -m engine --root ./my-family-tree research item update Q1 '{"title":"Find the 1890 mill register"}' --dry-run
python -I -X utf8 -m engine --root ./my-family-tree research source remove S1 --dry-run
```

Both `research item` and `research source` support `list`, `show ID` and `remove ID`. The last preview names Q1 as a blocker. Only unused entries can be removed. Requests, item links and every event version count, including corrections and cancellations.

Give `item update ID` or `source set ID` a JSON file or an inline object. Omitted fields stay, lists replace the whole list and null clears optional fields. Items require a title. You can edit `public`, `public_title`, `person_ids`, `next_step`, `reason`, `extra.public_remaining` and `extra.sources` (each with an ID and optional status and next step). Sources require a name and can include `kind`, `url`, `contacts` and `internal`. Check public wording before publishing. Profiles and the research page show a question only with `public: true` and a nonblank `public_title`. They show a next step only from nonblank `extra.public_remaining`. The working title and next step stay in the tracker. Source edits recheck public text against contact names.

Visitor search uses the public title and public next step. CLI search keeps the working text. Server, CLI and static Pagefind searches accept ł, ø and ß or their equivalents l, o and ss. Static search requires every query word to match a full word or the beginning of a longer word on the same page. For example, Soren finds Søren and Sorenson and excludes pages that only contain “so”. Titles and snippets retain the original spelling. Only published questions that are still open count toward the homepage total.

After upgrading or withdrawing a question, run `genealogy-engine sync` in the workspace to refresh both search indexes. For a static site, run `npm ci` in `engine/web` if dependencies are missing, then run `npm run build:static` there. Check the rebuilt pages and Pagefind results before replacing the entire published bundle. Copying only changed pages can leave old search fragments online. A local rebuild leaves the hosted copy unchanged.

Use `research item archive Q1` to defer a question and `research item reopen Q1` to resume it. These append `uzavreni` with reason `odlozeno` and `znovuotevreni` respectively. Requests stay intact. Item inspection shows current status and steps derived from events. Use `research fix` to correct an event that overrides stored metadata. All writes under `item` and `source` accept `--dry-run`.

### Test visitor research privacy

Run these checks from the repository root with Python 3.9 or later (`python3`), Node.js 22.18 or later with native TypeScript support and npm. The browser test needs Playwright's Chromium headless shell. On Linux, add `--with-deps` to the install command if the system libraries are missing.

```sh
cd engine/web
npm ci
npx playwright install chromium --only-shell
npm test
npm run test:privacy
```

`npm test` runs the fast web tests. The separate privacy test creates a fictional family in a temporary directory, starts the local SSR server and builds the static site twice. It queries Pagefind in Chromium before and after withdrawing both questions, checks that the independent note survives and confirms the CLI can still find the working titles. It needs no family workspace and publishes nothing.

## Merging concurrent research branches

Several research threads can push to the same workspace branch. `merge-driver install` adds merge attributes to the workspace's `.gitattributes` and registers three Git merge drivers in `.git/config`. `init` runs it for you, but every new clone needs it once because Git does not copy `.git/config`.

```bash
python -I -X utf8 -m engine --root ./my-family-tree merge-driver install
```

- `genealogy-json` merges `project.json` and `data/**/*.json` key by key, down into nested objects, and merges lists of objects by `id`.
- `genealogy-jsonl` merges `data/**/*.jsonl` logs by appending the other side's new rows. It refuses when a side rewrote or removed an existing row, or when both sides added the same `id` with different content.
- `genealogy-news` merges `data/news.md` and `data/novinky.md` entry by entry inside each `## <date>` section, so entries both sides added are all kept.

## Workspace folder names

A workspace made by `init` uses `work/`, `sources/`, `crops/`, `documents/` and `data/news.md`, and `project.json` says `"layout": "english"`. A workspace made before that keeps `pracovni/`, `zdroje/`, `vyrezy/`, `dokumenty/`, `data/novinky.md` and `data/fary.json`, and the engine and the web keep using them. To move one to the English names, back it up, commit everything, then run `python -I -X utf8 -m engine migrate --dry-run` and `python -I -X utf8 -m engine migrate`. The old module and command names (`slusne.py stav`, `fary.py zapis` ...) keep working until every known workspace has moved over.

When both sides changed the same key, row or entry differently, the driver prints the keys involved, leaves conflict markers in the file, and Git stops the merge or rebase. It never picks a side on its own.

## French research from the CLI

Run `genealogy-engine fr coverage Goncelin --kind census` to check the Isère inventory or `genealogy-engine fr sources --holder municipal` to find local collections. For Savoie and Rhône, try `genealogy-engine fr coverage Hauteluce --dept 73` or `genealogy-engine fr succession --place Haute-Rivoire --dept 69 --surname Vallombre --from 1850 --to 1850`. The [catalogue notes](engine/adapters/fr/coverage.md) describe which years and registration offices have local evidence. The directory distinguishes scanned images from name indexes.

The [French guide](engine/skills/archives-fr/SKILL.md) shows how to follow succession, property and emigration records, expand citation shorthand and compare heirs. To search official death files locally, run `genealogy-engine fr insee import work/deces-2001.txt` with a downloaded INSEE file. Then run `genealogy-engine sync` and `genealogy-engine fr insee match --tree`. Results are private research leads. Neither comparison edits the tree.

## Archive research skills

Each country guide links to archive websites and explains how to locate a register, verify an index entry, and cite the source in a family workspace.

- `cz` for regional parish registers and the Prague City Archives. [Czech guide](engine/skills/archives-cz/SKILL.md)
- `at` for Austrian parish books on Matricula, civil registration, and military archives. [Austrian guide](engine/skills/archives-at/SKILL.md)
- `de` for civil registers, Archion, and Matricula. [German guide](engine/skills/archives-de/SKILL.md)
- `it` for Antenati, municipal and parish records, conscription lists, and the Trentino birth index. [Italian guide](engine/skills/archives-it/SKILL.md)
- `fr` for departmental archives, civil registration, and ten-year indexes. [French guide](engine/skills/archives-fr/SKILL.md)

Add the country codes your family needs to the existing `adapters` list in the family workspace's `project.json`. From the engine checkout, run:

```bash
python -m engine --root ./my-family-tree skills sync
```

The full guides appear under `.agents/skills/` with pointers under `.claude/skills/`. Austria and Germany use these guides with the shared engine workflow. Archive-specific automated tools are available for the sources listed under the Czech, French and Italian adapters above.

Run `skills sync` again after every engine update and commit the result with the new engine version. When the workspace has the pre-commit hook (`engine hook install`), a commit that bumps the engine or stages skills while they differ from the engine's is rejected; other commits get a warning.

## Acknowledgments

`genealogy-engine` started from and builds on [rodokmen-skill](https://github.com/sarsonj/rodokmen-skill) by [Jindřich Šaršon](https://github.com/sarsonj), released under the MIT License.

Parts of this repository were adapted or ported from `rodokmen-skill`, including:

- Czech and Austrian archive tools, polite-access guards, and image caching in `engine/adapters/common/` and `engine/adapters/cz/`.
- Research helpers for direct-line highlights (`engine/core/ideas.py`) and homonymous-couple disambiguation (`engine/core/cases.py`).
- Family web views, including the metro-map lineage timeline (`engine/web/src/lib/metroTimeline.ts`) and tree insights (`engine/web/src/lib/insights.ts`).

You can check for new upstream archive tools and reference updates with `python -I -X utf8 -m engine upstream` (tracked in `.upstream_archive_ref`).
