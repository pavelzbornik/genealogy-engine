---
name: genealogy-core
description: "Core genealogy-engine workflow. Use for syncing SQLite, searching data, applying transcribed archival record bundles, logging attempts, running ontological checks/audits, coverage worklists, and GEDCOM export."
---

# Genealogy Engine — Core Workflow

Every canonical fact lives in sharded JSON/JSONL files under `data/` and `project.json`. Local SQLite (`pracovni/engine.sqlite`) is a fast, derived cache rebuilt incrementally via `sync`.

## 1. Start of Session
1. Check Git state (`git status`) and pull latest (`git pull`).
2. Sync local SQLite cache:
   ```bash
   python -I -X utf8 -m engine sync
   ```
3. Check open research requests and recent search log:
   ```bash
   python -I -X utf8 -m engine research status
   python -I -X utf8 -m engine report log --last 3
   ```
4. Capture baseline coverage snapshot for the round:
   ```bash
   python -I -X utf8 -m engine coverage --out pracovni/cov_start.json
   ```

## 2. Querying Data (Never Grep Raw Shards)
- Person dossier: `python -I -X utf8 -m engine report person <id|slug|name>`
- Volume scan history: `python -I -X utf8 -m engine report volume <volume_id>`
- Full-text search (diacritic-insensitive FTS5): `python -I -X utf8 -m engine search "<query>" [--type person|record|log|story|research]`
- Read-only SQL: `python -I -X utf8 -m engine sql "SELECT ..."`
- Inspect event ontology rules before writing: `python -I -X utf8 -m engine ontology describe baptism`

## 3. Recording Transcribed Sources Atomically
Never edit `data/persons/`, `data/events/`, `data/records/`, or `data/relationships/` by hand.
- Apply a transcribed source bundle (validated by the 3-layer ontological reasoner before write):
  ```bash
  python -I -X utf8 -m engine record apply pracovni/bundle.json
  ```
- Evidence confidence hierarchy: `doc` (read directly on scan) > `prob` (strong inference) > `fam` (family testimony) > `mh` (unverified external tree).
- **Maximum structured extraction on every primary scan** — never leave facts trapped only in prose `transcription`/`summary`:
  - **Every named participant** in `events[].participants[]`: principal, `father`, `mother`, `groom`, `bride`, `spouse`, **`witness`**, **`godparent`**, **`midwife`**, **`officiant`** (priest/mayor), and **`mentioned`** (declarant, named relative). Add unknown witnesses/declarants as standalone `new_persons` (outside the main component unless kinship is stated) so every name, occupation, and witness link is indexed.
  - **Occupations and ages** on EVERY participant where stated: populate `occupation` (exact historical term, e.g. `cultivateur`, `propriétaire`, `ménagère`, `gendarme`, `sedlák`, `domkář`) and `age_text` (e.g. `"35"`). For prominent or dated professions/posts, also add a structured `occupation` event (or keep `occupation` on the vital/census/residence event).
  - **Residences, houses, and hamlets:** always set `place_id` and `address_id` (registering named rural hamlets/lieux-dits via `registry upsert addresses` instead of leaving them unresolved!). Whenever a participant's domicile differs from the event place (or specifies a hamlet/house), record a structured `residence` event with `place_id`/`address_id`/`detail`.
  - **Marginal notes & secondary facts:** extract every marginal marriage, divorce, legitimation, or death note as its own structured event (`marriage`, `death`, `legitimation`) with `date_mismatch_note`.
  - **Inferred approximate birth years from stated ages:** when a newly discovered parent or relative has no birth event yet and the act gives their exact age (e.g. aged 28 in 1889), add an approximate `birth` event (`precision: "about"`, `year: 1861`, `confidence: "prob"`) citing that record so downstream search windows stay accurate.
  - **Time of day, literacy/signatures, and spelling variants:** record birth/declaration time and who signed vs could not sign in `events[].detail`, and capture surname/given-name spellings that differ from the tree via `python -I -X utf8 -m engine person name-variant <person_id> "<variant>" --record <record_id>`.
- **Publish the archival scan for every transcribed record** so the web UI renders the scan thumbnail and full-resolution viewer:
  ```bash
  python -I -X utf8 -m engine record media <scan.jpg> <record_id> [x0,y0,x1,y1] [--contrast]
  ```
  This saves `zdroje/<record_id>.jpg` (full resolution, Git LFS) and `vyrezy/<record_id>.jpg` (web preview resized to max 1800 px, Git LFS). Always include the archive permalink `url` in the record bundle and highlight coordinates `boxes` (`[[x0, y0, x1, y1]]` in `0..1` fractions) via `python -I -X utf8 -m engine record boxes <record_id> pracovni/boxes.json` when highlighting a specific entry on a multi-entry page.
- Log every research attempt (including negative results so nobody repeats the work):
  ```bash
  python -I -X utf8 -m engine log add pracovni/attempt.json --person <ID>:searched --outcome limited
  ```
  Use `limited` when you could only check part of the source or could not access it. Use `not_found` when you searched the relevant pages or index.
  Optionally list what the attempt covered in `coverage`: `[{"repository": …, "collection": …, "ref": …, "years": "1792-1899", "checked": "catalog|index|register", "access": "script|browser|on_request|blocked", "url": …}]`. With coverage present, `not_found` needs an `index` or `register` item. `log coverage [--access on_request] [--person <ID>]` lists the coverage recorded so far.
- Register new volumes/places/addresses/documents:
  ```bash
  python -I -X utf8 -m engine registry upsert volumes|places|addresses|documents <id> pracovni/entry.json
  ```
- Merge duplicate persons safely:
  ```bash
  python -I -X utf8 -m engine person merge <keep_id> <drop_id> --reason "..."
  ```

## 4. Verification & End of Session
1. Run ontological reasoner and link audit:
   ```bash
   python -I -X utf8 -m engine check --main-only
   python -I -X utf8 -m engine audit --no-sync --section links
   ```
2. Diff coverage progress:
   ```bash
   python -I -X utf8 -m engine coverage --diff pracovni/cov_start.json
   ```
3. Export GEDCOM 5.5.1 (living persons automatically redacted by default):
   ```bash
   python -I -X utf8 -m engine export gedcom -o pracovni/tree.ged
   ```
4. If new primary records were verified, add a short dated discovery entry to `data/news.md` (or `data/novinky.md` for Czech projects) so family readers see what changed.
5. Stage only your own changed files explicitly (never `git add .`), commit, and push.
