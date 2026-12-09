---
name: genealogy-core
description: "Core genealogy-engine workflow. Use for syncing SQLite, searching data, applying transcribed archival record bundles, logging attempts, running ontological checks/audits, coverage worklists, and GEDCOM export."
---

# Genealogy Engine — Core Workflow

Every canonical fact lives in sharded JSON/JSONL files under `data/` and `project.json`. Local SQLite (`work/engine.sqlite`) is a fast, derived cache rebuilt incrementally via `sync`.

Workspace folders are `work/` (scratch files, the SQLite cache), `sources/` (full scans), `crops/` (web previews), `documents/` and `data/news.md`; `project.json` says `"layout": "english"`. A workspace created before these names has no such line and keeps `pracovni/`, `zdroje/`, `vyrezy/`, `dokumenty/` and `data/novinky.md` (and `data/fary.json` for Czech parishes); the engine uses those, so put scratch files in `pracovni/` there. To move such a workspace to the English names, back it up, commit everything, stop every engine process and the web server, then run `python -I -X utf8 -m engine migrate --dry-run` and `python -I -X utf8 -m engine migrate`, one workspace at a time; it stages everything for one `git commit`. If it stops partway, it lists the steps that ran and how to put the workspace back: `git restore --source=HEAD --staged --worktree -- .` in the workspace folder, `work/` back to `pracovni/` if it moved, and any untracked files back out of `sources/`, `crops/` or `documents/`; then fix the cause and run it again.

## 1. Start of Session
1. Check Git state (`git status`) and pull latest (`git pull`). Leave the workspace's main checkout on its default branch, because the local SSR preview reads from it. Work on any other branch in a separate worktree. In a fresh clone, register the merge drivers and the pre-commit guard once so pulls merge `data/` cleanly and commits reject invalid JSON, duplicate FS IDs, hard violations, and new soft regressions (while ignoring unstaged edits from concurrent threads):
   ```bash
   python -I -X utf8 -m engine merge-driver install
   python -I -X utf8 -m engine hook install
   ```
   When a driver stops with `CONFLICT`, both branches changed the same key, log row or news entry. Read the listed keys, fix the file by hand, then `git add` it. Never resolve a `data/` conflict with `git checkout --ours/--theirs`. Run `python -I -X utf8 -m engine check --staged` (or `hook check --all`) any time to run the guard manually.
2. Sync local SQLite cache:
   ```bash
   python -I -X utf8 -m engine sync
   ```
3. Read the handoff from the last session: open research threads with their next steps, requests without a reply after 30 days, the last log entries and content warnings. Remind the user about overdue requests.
   ```bash
   python -I -X utf8 -m engine report handoff
   ```
4. Capture baseline coverage and prioritized backlog snapshots for the round (the backlog combines reasoner/audit findings, overdue requests, disputed vital events, FamilySearch sync gaps for non-living persons, active threads, and missing media/transcriptions into `P0`..`P4`):
   ```bash
   python -I -X utf8 -m engine coverage --out work/cov_start.json
   python -I -X utf8 -m engine report backlog --out work/backlog_start.json
   ```
   Filter the backlog by tier or kind when picking a work package (`--tier P1`, `--kind fs_missing_direct_ancestor`, `--kind missing_transcription`), and compare progress at the end of the round with `python -I -X utf8 -m engine report backlog --diff work/backlog_start.json`.

## 2. Querying Data (Never Grep Raw Shards)
- Prioritized work backlog (`P0`..`P4`, including non-living FamilySearch sync gaps): `python -I -X utf8 -m engine report backlog [--tier P0..P4] [--kind <kind>] [--limit N] [--out <file>] [--diff <file>] [--json]`
- Person dossier: `python -I -X utf8 -m engine report person <id|slug|name>`
- Volume scan history: `python -I -X utf8 -m engine report volume <volume_id>`
- Full-text search (diacritic-insensitive FTS5): `python -I -X utf8 -m engine search "<query>" [--type person|record|private_record|log|story|research]` (`private_record` is the text of family records)
- Read-only SQL: `python -I -X utf8 -m engine sql "SELECT ..."`
- A person's birth and death place in `person_computed` may come from a second event of the same kind (a tree import, say) when the best-sourced event has no place. `birth_place_derived` / `death_place_derived` = 1 marks it; find the record that states the place before you cite it.
- Inspect event ontology rules before writing: `python -I -X utf8 -m engine ontology describe baptism`

## 3. Recording Transcribed Sources Atomically
Never edit `data/persons/`, `data/events/`, `data/records/`, or `data/relationships/` by hand.
- Apply a transcribed source bundle (validated by the 3-layer ontological reasoner before write):
  ```bash
  python -I -X utf8 -m engine record apply work/bundle.json
  ```
- Before `record apply`, run the coverage check on the bundle and work through what it lists:
  ```bash
  python -I -X utf8 -m engine record coverage work/bundle.json
  ```
  It prints the ages ("âgé de trente ans", "25 let", "annorum 60"), occupations and names in `transcription.orig` and `translation` that no participant of the bundle holds, each with its character offsets (`--json` for a list). Add each one to the participant it belongs to, or add the person it names. A name check finds a run of capitalised words that no single participant, place or address mostly matches, so spelling variants (Guilliaume and Guillaume) and the Latin or German form of a Czech given name (Wenceslaus for Václav) count as matched; a lone word is listed only when it is a given name the workspace knows or follows a title ("Me Sabrou", "Herr Gruber"). Some items are not facts about anyone in the record (a notary named only as "le notaire", a place the check took for a name). Leave those, and run the command again until only such items remain. It exits 1 while anything is listed and 0 when nothing is. `record coverage <record_id>` checks a stored record the same way.
- New ids (persons, records, events, relationships) must be plain ASCII: letters, digits, `_`, `-`, `.` and `:`. Write `ad38_francois_bourne_1772`, not `ad38_françois_bourne_1772`; `record apply` refuses the accented form and suggests the ASCII one. A new person without a `slug` gets one from the name and birth year (`francois-bourne-1772`, then `-2` for a namesake). A slug already in use is refused.
- Evidence confidence hierarchy: `doc` (read directly on scan) > `prob` (strong inference) > `fam` (family testimony) > `mh` (unverified external tree).
- **Maximum structured extraction on every primary scan** — never leave facts trapped only in prose `transcription`/`summary`:
  - **Every named participant** in `events[].participants[]`: principal, `father`, `mother`, `groom`, `bride`, `spouse`, **`witness`**, **`godparent`**, **`midwife`**, **`officiant`** (priest/mayor), and **`mentioned`** (declarant, named relative). Add unknown witnesses/declarants as standalone `new_persons` (outside the main component unless kinship is stated) so every name, occupation, and witness link is indexed.
  - **Occupations and ages** on EVERY participant where stated: populate `occupation` (exact historical term, e.g. `cultivateur`, `propriétaire`, `ménagère`, `gendarme`, `sedlák`, `domkář`) and `age_text` (e.g. `"35"`). For prominent or dated professions/posts, also add a structured `occupation` event (or keep `occupation` on the vital/census/residence event).
  - **Residences, houses, and hamlets:** always set `place_id` and `address_id` (registering named rural hamlets/lieux-dits via `registry upsert addresses` instead of leaving them unresolved!). Whenever a participant's domicile differs from the event place (or specifies a hamlet/house), record a structured `residence` event with `place_id`/`address_id`/`detail`.
  - **Marginal notes & secondary facts:** extract every marginal marriage, divorce, legitimation, or death note as its own structured event (`marriage`, `death`, `legitimation`) with `date_mismatch_note`.
  - **Inferred approximate birth years from stated ages:** when a newly discovered parent or relative has no birth event yet and the act gives their exact age (e.g. aged 28 in 1889), add an approximate `birth` event (`precision: "about"`, `year: 1861`, `confidence: "prob"`) citing that record so downstream search windows stay accurate.
  - **Time of day, literacy/signatures, and spelling variants:** record birth/declaration time and who signed vs could not sign in `events[].detail`, and capture surname/given-name spellings that differ from the tree via `python -I -X utf8 -m engine person name-variant <person_id> "<variant>" --record <record_id>`.
- **When a scan is hard to read** (frequent `[…]` gaps — roughly 1 in 5 words — or unreadable names/places, including a single image sent by the user), **do not stop at a half-transcription**; diagnose and address the cause first:
  1. **Resolution:** check pixel dimensions (`magick identify <file>`). Never read a full book page from one image (downscaling merges strokes). Read in crops, take browser screenshots only after zooming in on the entry, and recognize when the source itself has too few pixels (line height under ~25 px: portal thumbnail, phone photo of a screen) — download or re-photograph at full resolution instead of guessing.
  2. **Contrast & dense-script strips:** for faded ink, gray microfilm, or dense 18th-century brown-ink-on-gray-paper scripts (e.g. land books), read narrow **3–4 line strips** in grayscale with contrast stretch and slight upscaling:
     `magick <scan.jpg> -crop <w>x<h>+<x>+<y> +repage -colorspace Gray -contrast-stretch 2%x30% -resize 125% work/strip.jpg`
     and crop disputed words separately at 200–300% (`-filter Lanczos -resize 300%`).
  3. **Script & language:** identify the script (Kurrent, Latin, cursive) and language, and compare uncertain letters against known letters written by the same hand on the same page.
  4. **Context:** cross-check surrounding entries, local village lists, book indexes, or previous/next transfers of the same house/holding.
  5. **Report clearly when still blocked:** tell the user what you *did* read, *why* the rest failed (e.g. "line height is ~20 px, too small for Kurrent"), and *what specifically would help* (full-resolution scan, village name, target surname).
- **Publish the archival scan for every transcribed record** so the web UI renders the scan thumbnail and full-resolution viewer:
  ```bash
  python -I -X utf8 -m engine record media <scan.jpg> <record_id> [x0,y0,x1,y1] [--contrast]
  ```
  This saves `sources/<record_id>.jpg` (full resolution, Git LFS) and `crops/<record_id>.jpg` (web preview resized to max 1800 px, Git LFS). Always include the archive permalink `url` in the record bundle and highlight coordinates `boxes` (`[[x0, y0, x1, y1]]` in `0..1` fractions) via `python -I -X utf8 -m engine record boxes <record_id> work/boxes.json` when highlighting a specific entry on a multi-entry page.
- Log every research attempt (including negative results so nobody repeats the work):
  ```bash
  python -I -X utf8 -m engine log add work/attempt.json --person <ID>:searched --outcome limited
  ```
  Use `limited` when you could only check part of the source or could not access it. Use `not_found` when you searched the relevant pages or index.
  Optionally list what the attempt covered in `coverage`: `[{"repository": …, "collection": …, "ref": …, "years": "1792-1899", "checked": "catalog|index|register", "access": "script|browser|on_request|blocked", "url": …}]`. With coverage present, `not_found` needs an `index` or `register` item. `log coverage [--access on_request] [--person <ID>]` lists the coverage recorded so far.
- Register new volumes/places/addresses/documents:
  ```bash
  python -I -X utf8 -m engine registry upsert volumes|places|addresses|documents <id> work/entry.json
  ```
- Run several write steps as one batch instead of a shell script. List them in a JSON manifest; `batch` rehearses every step on a scratch copy of `data/` and writes only when all of them pass:
  ```bash
  python -I -X utf8 -m engine batch work/manifest.json [--dry-run]
  ```
  ```json
  {"steps": [
    {"op": "record apply", "bundle": "work/bundle.json"},
    {"op": "record media", "src": "work/scans/vue-25.jpg", "record_id": "<record_id>", "crop": "0.1,0.2,0.9,0.6"},
    {"op": "record boxes", "record_id": "<record_id>", "boxes": [[0.1, 0.2, 0.5, 0.4]]},
    {"op": "person name-variant", "person_id": "<ID>", "name": "<variant>", "record_id": "<record_id>"},
    {"op": "log add", "entry": {"text": "..."}, "persons": ["<ID>:searched"], "outcome": "found"},
    {"op": "research event", "entry": "work/event.json"}
  ]}
  ```
  The other ops are `person correct-event` (`person_id`, `event_id`, `changes`, optional `allow_soft`), `person add-evidence` (`person_id`, `event_id`, `entry`, optional `allow_soft`), `person remove-evidence` (`person_id`, `event_id`, `record_id`, optional `allow_soft`), `person add-participant` (`event_id`, `entry`, optional `allow_soft`), `person unlink-record` (`person_id`, `record_id`), `person note` (`person_id`, `text`, optional `append`), `person sex` (`person_id`, `sex`) and `registry upsert` (`kind`, `id`, `entry`). Paths are relative to the workspace root, and `bundle`, `entry` and `changes` take a path or an inline object. The report gives each step's status; when a step fails in the rehearsal, nothing is written. If a step still fails on the real run (another process changed the workspace in between), the steps before it stay written and the report names them; fix the cause and rerun only the remaining steps.
- Change one existing event without re-applying its record bundle (a bundle replaces the whole record, and `record apply` refuses one that would erase the stored title, summary or transcription):
  ```bash
  python -I -X utf8 -m engine person correct-event <person_id> <event_id> work/changes.json [--allow-soft]
  ```
  `changes.json` takes any of `date`, `place_id`, `status` (`accepted`, `disputed`, `superseded`), `conflict_note` and `detail`. `null` removes a note or the date, for example `{"status": "disputed", "conflict_note": "The 1819 death gives the mother as Marie Fabre."}`. Setting `"status": "accepted"` keeps an existing `conflict_note`; send `"conflict_note": null` with it to drop the note. To clear a record field such as `url` on purpose, set it to `null` in the bundle; leaving it out is refused. Event edits and merges refuse new hard and soft reasoner violations; pass `--allow-soft` (or add a confirmed exception in `data/exceptions.json`) only when a soft finding is genuine. To drop an outdated row from `data/legacy_record_links.json`, run `python -I -X utf8 -m engine person unlink-record <person_id> <record_id>`.
- Cite another record on an existing event, or drop a citation, without re-applying either record's bundle:
  ```bash
  python -I -X utf8 -m engine person add-evidence <person_id> <event_id> work/evidence.json
  python -I -X utf8 -m engine person remove-evidence <person_id> <event_id> <record_id>
  ```
  `evidence.json` is `{"record_id": "<record_id>", "confidence": "doc|prob|fam|mh", "note": "..."}`; `note` is optional. The record must exist, and the person must take part in the event. A record the event already cites is refused; add `"replace": true` to change that citation's confidence or note. `remove-evidence` refuses to drop an event's only citation: add the right record first, or set `"status": "superseded"` with `person correct-event`. Both commands sync, so `report person` lists the record at once.
- Add a godparent, witness or other participant to an existing event without rebuilding its bundle:
  ```bash
  python -I -X utf8 -m engine person add-participant <event_id> work/participant.json
  ```
  `participant.json` is `{"person_id": "<ID>", "role": "godparent", "occupation": "...", "age_text": "30"}`; `occupation` and `age_text` are optional. To add someone not yet in the tree, give `"new_person": {"id": "<new_id>", "full_name": "...", "sex": "M|F|U"}` instead of `person_id`. The role must be allowed on the event kind (`ontology describe <kind>`), and the rest of the event stays as it was. Re-applying a whole bundle instead replaces every event it lists by id: `record apply` then lists each stored event whose content changed in `replaced_events` and prints a warning. Read it, because a field the bundle left out (a residence `detail`, a date) is gone.
- Change a person's free-text notes, for example when a new act disproves a guess written there:
  ```bash
  python -I -X utf8 -m engine person note <person_id> "<text>"            # replace the notes
  python -I -X utf8 -m engine person note <person_id> "<text>" --append   # add a paragraph
  python -I -X utf8 -m engine person note <person_id> --clear
  ```
  The output gives the new and the previous text. Put facts from records in events, not in notes; notes hold context and open questions.
- Correct a person's recorded sex when a source was misread (a census column copied down, a first name read wrongly): `python -I -X utf8 -m engine person sex <person_id> M|F|U`. It refuses a value that contradicts the person's role as father or mother; fix that relationship first. `person merge` refuses two persons of different sex, so correct the wrong one before merging.
- Merge duplicate persons safely:
  ```bash
  python -I -X utf8 -m engine person merge <keep_id> <drop_id> --reason "..."
  ```
- Fix a person id that is wrong, for example one with accents from before the ASCII rule. Every event, relationship, research item, log entry and branch that names it moves to the new id, the old id stays in `legacy_ids`, and the slug stays the same:
  ```bash
  python -I -X utf8 -m engine person rename-id <old_id> <new_id> [--reason "..."] [--dry-run]
  ```
- Remove a record that was applied by mistake, or a volume registered by mistake. Run with `--dry-run` first:
  ```bash
  python -I -X utf8 -m engine record remove <record_id> [--cascade] [--keep-media] [--reason "..."] [--dry-run]
  python -I -X utf8 -m engine registry remove volumes <volume_id> [--reason "..."] [--dry-run]
  ```
  `record remove` refuses while events, relationships, person links, name variants, exceptions or branches (`extra.record_ids`) cite the record, and lists them. `--cascade` removes the events and relationships whose only evidence is the record, takes it out of the evidence of the others, drops its links and exceptions, drops exceptions on the events it removed, and takes it out of branch `extra.record_ids`. Persons stay; the output lists people left without events. The scans in `sources/` and `crops/` (`zdroje/` and `vyrezy/` in an older workspace) go too, unless you pass `--keep-media` or a scan is not committed to Git, which the command keeps and warns about. `registry remove volumes` refuses while the volume has records, events or place jurisdictions. Both append a `removal` entry to the research log. Git brings back only what was committed, so commit before removing and run `--dry-run` first.

### Family sources
What relatives tell you, copies of certificates they hold, gravestone photos and a relative's own tree are sources too. Record them as records, not as notes in a file:
- Register one family volume per informant or collection with `"portal": "family"`, `"archive": "Family"` and a title that names it, for example `"Paul Miller (family testimony)"`:
  ```bash
  python -I -X utf8 -m engine registry upsert volumes vol_family_paul work/volume.json
  ```
- Apply each interview, document copy, gravestone or tree as one record in that volume with `record apply`. Use kind `interview`, `family_document`, `gravestone` or `family_tree`, the date the family gave it, what was said or written in `transcription.orig`, and a one-line `summary`. Save photos and scans with `record media`, as for any record. The website and the GEDCOM export leave them out (see below).
- The record date is the day the family told you, so `record apply` doesn't compare it with the event dates, and it skips the parish jurisdiction check for family volumes.
- A family record may be applied with no events, for example a gravestone photo before you know who is buried there. It isn't linked to anyone yet and `report missing` lists it under `unlinked_records`. Link it later with `person add-evidence` on the event it supports, or by applying the same record again with its events.
- Cite it from events like any record. Use confidence `fam` for memories and relatives' trees, and `doc` for an official document copy you read yourself. When the event already exists from a parish record, cite the family record on it with `person add-evidence`.
- The website never shows the text, photos or scans of a family record (they often show living people). It shows the title, date and the facts it supports. The GEDCOM export leaves out its text and media too. Only when the user agrees to publish a volume, add `"extra": {"public": true}` to it. `report record` and `search` always show the text.

## 4. Verification & End of Session
1. Run ontological reasoner, link audit and content audit:
   ```bash
   python -I -X utf8 -m engine check --main-only
   python -I -X utf8 -m engine audit --no-sync --section links --section content --section extraction
   ```
   An `extraction_incomplete` warning means a record marked `extraction_state: complete` names a godparent, witness or officiant in its text (parrain, témoin, en présence de, curé, maire, kmotr, testes ...) and none of its events has a participant with that role. Add them with `person add-participant`, or set `extraction_state` to `partial` when they can't be read. `record apply` prints the same warning when it writes such an act.
   `age_not_extracted` and `occupation_not_extracted` mean the text of a complete act gives an age or an occupation that no participant's `age_text` or `occupation` (nor any event's `occupation` or `detail`) holds. Ages compare by value and unit, so "soixante-deux ans" and `"62"` match, and a heading that repeats the age raises nothing. Occupations compare by term, with feminine and plural endings ignored (`cultivatrice` is `cultivateur`). `record apply` prints the same warnings. When the age or occupation belongs to no one the record names, add an exception with the record id and the value the warning gives (`"62 year"`, `"notaire"`):
   ```json
   {"id": "exc_<record_id>_notaire", "rule_id": "occupation_not_extracted", "entity_ids": ["<record_id>", "notaire"],
    "record_id": "<record_id>", "reason": "The notary is not named.", "approved_at": "YYYY-MM-DD"}
   ```
   The same section checks addresses. `address_not_recorded` means the text names a hamlet, street, *bourg* or *lieu* (hameau de, domicilié au lieu de, au bourg de, rue, quartier, domaine ...) and none of the record's events has an `address_id` or an `address_unresolved` reason. `address_not_linked` means the text names a hamlet already in `data/addresses.json` for the event's place and no event links it. `record apply` refuses the first case and warns about the second. The check skips a name inside a longer registered name that also matches ("la Frette" in "la haute Frette"), and, in French text, a name right after a title or a jurisdiction (monsieur, sieur, maître, curé, maire, par moi, paroisse de, commune de, département de ...) or right before "département" or ", maire". When the name still means something else (a surname, the commune of the same name), add an exception to `data/exceptions.json` and run `sync`:
   ```json
   {"id": "exc_<record_id>_<address>", "rule_id": "address_not_linked", "entity_ids": ["<record_id>", "<address_id>"],
    "record_id": "<record_id>", "reason": "Mercier is the godfather's surname.", "approved_at": "YYYY-MM-DD"}
   ```
   A record bundle can carry the same object in its `exceptions` list. The audit and `record apply` then stay quiet about that record and address. The `references` section adds `address_without_coordinates` and `address_far_from_place` (more than 10 km from its commune), so a hamlet that would be missing from the maps or pinned in the wrong place shows up.
   To measure how well these checks work, check a record against its scan field by field and mark it: `python -I -X utf8 -m engine record verify <record_id>` (`--clear` removes the mark; re-applying the record's bundle clears it with a warning, and `--relocate-events` keeps it). Mark 20 to 30 records per register language, across act kinds and centuries. `python -I -X utf8 -m engine extraction eval` then reports, per check, the findings on those records (false positives, since their extraction is complete), the share of removed ages, occupations and people the check catches, and how many stored items the text check found no trace of. `--list` lists the marked records.
   A `deep_lineage_without_story` warning means a lineage has a documented ancestor five generations back from the root person (a great-great-great-grandparent) and no story yet: write it (`genealogy-web` skill, Lineage stories). A `sensitive_text` warning needs the user's consent before it stays on the site.
2. Diff coverage progress:
   ```bash
   python -I -X utf8 -m engine coverage --diff work/cov_start.json
   ```
3. Export GEDCOM 5.5.1 (living persons automatically redacted by default):
   ```bash
   python -I -X utf8 -m engine export gedcom -o work/tree.ged
   ```
4. If new primary records were verified, add a short dated discovery entry to `data/news.md` (`data/novinky.md` in a workspace not yet migrated) so family readers see what changed.
5. Run `python -I -X utf8 -m engine ideas`, check the new suggestions in their records, and write the confirmed ones into `data/curiosities.md` (`data/zajimavosti.md` in Czech workspaces) as described in the `genealogy-web` skill. Tell the user about the best finds as a story, not as a table.
6. Leave a handoff in the data, not in a notes file. For each thread you didn't finish, record its next step so the next session's `report handoff` shows it. Add the research item first if it doesn't exist (`research add`):
   ```bash
   python -I -X utf8 -m engine research event work/next.json   # {"kind": "dalsi_krok", "item_ids": ["<item>"], "next_step": "..."}
   ```
7. Stage only your own changed files explicitly (never `git add .`), commit, and push.

## 5. Improving the Engine During Research
When you work out something that other sessions will need, build it into the engine before you go back to the research. A note in chat or a script in `work/` is lost to the next session. These are the triggers:
- You write a helper you would run again, or that another workspace could run. Examples are a viewer download routine, an index query, or a shell script that chains `record media`, `record boxes` and `log add`. A script for one record is fine. Writing the same kind of script a second time is the trigger.
- You find out how an archive site behaves: whether it accepts scripts or needs the browser or a login, its rate limit, its image URL pattern, or a viewer limit such as a cap on downloaded files.
- An engine command misled you and you had to retry, for example because of an unclear error message or an input format the help text doesn't give.

Build it this way:
1. Look for work in progress first. Find the engine repository with `git -C vendor/engine remote get-url origin`, then list its open pull requests and branches (`gh pr list -R <owner>/<repo>`, `git ls-remote --heads origin`). If someone else is already building the same thing, use their branch or add your findings to their pull request. Don't start a second one.
2. Create a worktree of the engine repository from `origin/main`. Don't edit `vendor/engine` in place, and don't work in a throwaway clone.
3. Write a failing test, then the code. Send every network request through `engine/adapters/common/brake.py` and follow robots.txt. When a site refuses scripts (403, 429, a JavaScript or cookie check), record it as browser-only in the tool and the skill. Never work around the refusal. A browser tab bypasses the brake, so a tool or session that downloads there books each batch first (`brake.book_views`, or `cli.py brake book <site> <views>`): all sessions on the machine share one budget per portal, set in `BROWSER_LIMITS`.
4. In the same change, update the skill that describes the route: the matching `archives-*` guide, or this file for workflow changes.
5. Run the full test suite, commit with a Conventional Commits message, push, and open a pull request. Put its link in your reply.
6. Go back to the research. Use your branch for your own work until the pull request merges, and tell the other threads running on the same workspace that it exists.

After the pull request merges, update `vendor/engine` in each family workspace to the new `main`, run `python -I -X utf8 -m engine skills sync`, then commit and push the workspace.
