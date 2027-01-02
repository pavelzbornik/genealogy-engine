# Records, events, and canonical data CLI

This guide covers editing records, events, participants, relationships, registries, and exceptions, plus cross-record consistency, batch rehearsal, and vital-date projection.

Run commands as `python -I -X utf8 -m engine --root ./my-family-tree <command>` or with the installed `genealogy-engine` entry point.

## Records

Use `index` for an index entry. The person page groups `family_tree`, `family_document`, `family_testimony`, `interview`, `gravestone` and `correspondence` under "Family sources". It also puts records from family volumes and the `family` portal there.

Inspect records, apply transcribed source bundles, preview updates, manage media, and verify extraction coverage:

```bash
# Inspect a record and preview a correction
python -I -X utf8 -m engine --root ./my-family-tree record show rec_1
python -I -X utf8 -m engine --root ./my-family-tree record update rec_1 '{"summary":"Baptism on March 2"}' --dry-run

# List and ingest browser-downloaded archive scans
python -I -X utf8 -m engine --root ./my-family-tree downloads list --json
python -I -X utf8 -m engine --root ./my-family-tree downloads ingest work/scans --count 3 --prefix scan

# Remove a record applied by mistake (refuses while events cite it unless --cascade), or an empty volume
python -I -X utf8 -m engine --root ./my-family-tree record remove <record_id> --cascade --dry-run
python -I -X utf8 -m engine --root ./my-family-tree registry remove volumes <volume_id>

# List ages, occupations, and names in a bundle's or record's text that no participant holds (exit 1 when any)
python -I -X utf8 -m engine --root ./my-family-tree record coverage work/bundle.json

# Mark a record checked by hand against its scan, then measure the coverage checks on marked records
python -I -X utf8 -m engine --root ./my-family-tree record verify <record_id>
python -I -X utf8 -m engine --root ./my-family-tree extraction eval
```

`record show` prints the stored JSON, including private family text. Keep its output local.

Pass `record update` an inline JSON object or a file such as `work/patch.json`. Remove `--dry-run` to save the listed changes. You can edit `title`, `summary`, `url`, `scan`, `kind`, `date` (a date string), `transcription`, and `extraction_state`. Use `null` to clear an optional field. The record ID and volume stay fixed. A volume change lists the files and events that would need to move.

A transcription string edits only `orig`. An object such as `{"transcription":{"translation":null,"orig_lang":"fr"}}` removes the translation and sets the language. Omitted fields stay as they were. A changed transcription clears `extraction_verified`. Check the scan again before running `record verify`.

`extraction_state` takes `complete` or `partial`. `complete` prints the warnings `record apply` gives about people, ages and occupations left in the text. `partial` clears `extraction_verified`. The engine sets `cited` and `legacy_backfill` on records nobody has extracted here. `record update` can't set or replace those states. Read the source and use `record apply` instead.

Use `record apply` for a full extraction. It refuses a bundle that omits stored metadata, including review notes, causes of death, and crop details. Copy those fields from `record show` or clear them explicitly. Re-extraction clears verification. Relocating events with an unchanged record keeps it.

When the record has `kind: "index"`, new event and relationship citations of that record default to `prob` (GEDCOM `QUAY 2`). This applies whether you omit `evidence` or leave `confidence` out of the citation. An explicit confidence wins. Reapplying the record without a confidence keeps the one already stored. For other record kinds, omitting `evidence` still gives a new citation `doc` (`QUAY 3`).

### Dates as text

`record apply`, `record update`, `person correct-event` and `event update` read a date text such as `1716`, `4. 1716`, `May 1716`, `5 May 1716` or `1716-05-05`. A word in front keeps the uncertainty:

| Meaning | English | Czech | French | German |
| --- | --- | --- | --- | --- |
| about | about, around, circa, ca., perhaps | asi, kolem, okolo, možná | vers, environ, peut-être | um, etwa, gegen, vielleicht |
| before | before, until | před, do | avant, jusqu'en | vor, bis |
| after | after, since | po, od | après, depuis | nach, seit |
| between | between ... and | mezi ... a | entre ... et | zwischen ... und |

Accents and full stops don't matter. These commands refuse a text with a word they don't know and name the word. Imports keep such a date with its original text and the precision `approx`. `date <text>` shows how a text is read. An object such as `{"year": 1716, "precision": "approx", "orig_text": "..."}` keeps any original wording in `record apply` and `person correct-event`.

`precision` is one of `exact`, `month`, `year`, `approx`, `before`, `after`, `range` and `unknown`. Older bundles also stored `about` and `circa`. The engine reads both as `approx` and stores `approx` when it writes the date again. Any other word is refused. `check` counts stored old words as `old_precision_word` and words outside the list as `unknown_precision`.

Put the date in `date`. When a bundle has `year`, `month`, `day`, `year_end`, `precision`, `iso` or `date_iso` next to an empty `date`, `record apply` moves them into it, or refuses them when they make no clear date or contradict `date`. `check` reports stored events and records of this kind as `date_outside_date_field`. Setting their `date` removes the misplaced fields.

### Register pages kept as text

A record of kind `page_text` holds one whole register page as text when its entries are about strangers. It needs `scan`, `summary` and a transcription, and refuses events, persons and relationships. House numbers in its text need no address. The site shows it as "Page text" with its volume, and `report volume --scan` lists it as already read. [`page-text.md`](../engine/skills/genealogy-core/page-text.md) has an example.

`backfill-page-text` converts pages that were stored as `index` records. Give it the words that begin their summaries. It prints what it would convert, what it skips and why, and how many other `index` records stay. Records that mention an index, hold one line of text, or match `--review REGEX` are listed for a check by hand and not converted. Convert one of those with `record update <id> '{"kind":"page_text"}'`. Add `--apply` to write.

```bash
genealogy-engine backfill-page-text --summary-prefix "Chance find"
genealogy-engine backfill-page-text --summary-prefix "Chance find" --apply
```

### Record media and highlight boxes

`record show rec_1 --media` and `record media rec_1` list the scan and preview in both folder layouts. Removal leaves the record intact and stops if any matching file is a symlink, untracked, or different from its committed copy. Clear highlights separately to remove the boxes, crop status, and crop note. Run again without `--dry-run` to apply a preview.

```bash
genealogy-engine record boxes rec_1 --clear --reason "Wrong entry" --dry-run
genealogy-engine record media rec_1 --remove --reason "Wrong page" --dry-run
```

### Marks: the reading of each line

`boxes` outline the whole entry. A mark is one line or word inside it, with its reading and, if known, the person it means. Place marks by hand, in reading order. The engine does not read the image.

```bash
genealogy-engine mark add record rec_1 --box 0.389,0.484,0.477,0.522 --text "late Thorne" --person p_mary --note "Late means her name before marriage."
genealogy-engine mark add record rec_1 --file work/marks.json
genealogy-engine mark list record rec_1
genealogy-engine mark preview record rec_1 -o work/marks.html
genealogy-engine mark edit record rec_1 m2 --text "E. Lisle" --uncertain --after m4
genealogy-engine mark edit record rec_1 m1 --person none
genealogy-engine mark remove record rec_1 m3 --reason "Read twice"
```

- `--box` is left, top, right and bottom as fractions of the scan, like `boxes`. The file holds a JSON list of marks, or `{"marks": [...]}`, with the fields `box`, `text`, `person_id`, `note` and `uncertain`.
- A new mark goes to the end. `--after m4` puts it after another mark and `--after first` before all.
- `mark preview` writes a local page with the numbered boxes on the scan. Open it to check where they are.
- The engine gives the IDs and never uses one again on the same record. Removing a mark leaves the transcription alone and adds a line to the research log.
- `--dry-run` works with `add`, `edit` and `remove`. In a batch the steps are `mark add`, `mark edit` and `mark remove`, with `kind`, `id` and `mark_id`.
- A person named on a mark counts as named by the record, so restricting the person hides the record. `person merge` moves the marks, and `person remove` stops while a mark names the person.
- `record media` warns when the record already has marks, because their boxes may not fit the new scan.
- The record page lets visitors point at a marked line to read it, or switch the entry to typed text. A phone opens zoomed in on the first line. "The whole entry" lists the readings and replaces the original transcription when they hold all of its words. A record without marks keeps its page as it was.
- For a living person the page shows the reading and the "Living person" label, without the note, years or a link.
- `audit` reports a mark that is damaged, names an unknown person, or holds words that the record's transcription lacks.

### Faces on a family photo

The same commands mark faces on a photo from `documents.json`. Mark them by hand. The engine recognises nobody.

```bash
genealogy-engine mark add photo d1 --box 0.12,0.2,0.2,0.41 --person p_ada
genealogy-engine mark add photo d1 --box 0.4,0.18,0.47,0.38 --name "Miss Orris, teacher" --deceased
genealogy-engine mark add photo d1 --box 0.7,0.2,0.78,0.4 --unknown --note "In the doorway"
genealogy-engine mark edit photo d1 m3 --person p_tom --uncertain
genealogy-engine mark preview photo d1 -o work/faces.html
```

- A face has exactly one of `person_id`, `name` (someone who is not in the tree) and `unknown`. In `mark edit` a new answer replaces the old one. The other fields are `box`, `note`, `uncertain` and, with a name, `deceased`.
- Faces are numbered from left to right, so `--after` is refused.
- Marking someone from the tree also adds them to the photo's `person_ids`. The photo then stands on their profile, and hiding them hides the photo. Removing the mark keeps that link, and the command says so.
- A photo with at least one marked face and a picture in `crops/` gets its own page, and the profiles of the people on it link there. It lists who is who, how they are related, and a button to write to the site's contact address about an uncertain or unknown face. The large-print sheet cuts the photo around the person's face when that mark is certain.
- Someone living is only a number and the label "Living person" there. With `living_policy.show_on_web` off, a photo with someone living has no page at all, like today's photos.
- The website shows a `name` only with `--deceased`. The command warns when it is missing, and when the caption names a marked person who is living. `audit` reports such captions, damaged faces and unknown people.

### Extraction warnings and event relocation

- `record apply` and `audit --section extraction` warn with `age_not_extracted` or `occupation_not_extracted` when a complete act's text gives an age or an occupation that no participant holds. An exception with the record ID and the value the warning names dismisses one.
- `extraction_incomplete` works the same way for a role the text names but no event has. When the text gives nobody to name ("in the presence of several who could not sign"), add an exception with `rule_id` `extraction_incomplete` and `entity_ids` holding the record ID and the role, such as `["rec_1", "witness"]`. Its other missing roles are still reported.
- Registers often give the birth and baptism days together (`Februarii 6. / 7.`, `20/21. Julii`, or a record date `6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)`). The first day is the birth and the second is the baptism. `backfill` dates a baptism event with the second day, and `audit --section extraction` reports `baptism_dated_birth_day` for an accepted baptism that still carries the first, with the probable baptism date. The check only reads; correct the event with `person correct-event`.
- An event that cites no record (every `evidence.record_id` is null), such as one migrated from an older biography, can hold a copy of a record's reading in `detail` or `conflict_note`. A corrected reading never reaches it. When `record apply` (alone or in `batch`) changes a record's summary, original text, or translation, it warns about each such event of the record's people whose text has a word the old reading had and the new one lacks, or an uncertain reading `(?)`. `record reading` warns about the same events that have `(?)`. Each warning names the `person correct-event` and `person add-evidence` commands that fix the event. `audit --section extraction` reports `unlinked_event_uncertain_reading` for an event with `(?)` that cites no record when the same person has a record from the same year with `reading_review=reviewed`.
- `record apply` adds to what is already stored. A relationship with the same ID keeps its evidence, and the bundle's record is added to it. An entry of the same record is corrected instead. Notes are joined. A differing `proof` stays as stored, with a warning. A bundle that names other people or another `kind`, `role` or `status` is refused; use `relationship update` or `relationship retarget` first. The result lists each relationship under `relationships`, with what was added.
- An event with the same ID keeps every field the bundle leaves out, and `null` clears one. It keeps the evidence and participants of other records too, and evidence without a record. A bundle can't change the `kind` of such an event. Only when the bundle's record is the event's single source does a participant missing from the bundle go. `replaced_events` lists what changed and what was kept, and `kept_participants` names the participants the bundle left out, with a warning that gives the command to remove a misread one. To take evidence away on purpose, use `relationship remove-evidence` or `person remove-evidence`.
- `record apply` writes a new event to the file of its record's volume. A stored event stays in the file of its first record's volume, also when a record of another volume adds to it. The command removes the event's copy from `data/events/unlinked/` and leaves any copy of the same event ID in another volume's file. `check` fails when one event ID is stored in two files; `check --fix-event-copies` keeps the copy in the file its record's volume picks and removes the others. To move an event there and remove those copies, run `record apply --relocate-events bundle.json`. Submit the stored record unchanged and each event once. Each event must cite that record, keep its kind, and carry the evidence and participants of every stored copy. Its other fields come from the bundle: `replaced_events` lists each overwritten or removed copy whose content differed, with its file, so you can check what was dropped. Edits to records, people, relationships, and exceptions go in a separate bundle.

## Events and participants

A marriage, baptism or burial needs a place or at least a year. If you know only the year, give the event a date such as `"1820"` and leave out `place_id`. To clear the place later, use `event update ev_1 '{"place_id":null}'`. These rules also apply in a batch. Banns, residence, census and property still need a place.

`check` counts accepted marriages, baptisms and burials without a place in one line. `check --json` lists the event IDs under `missing_place_ids`. For each such event that cites its own parish or civil register entry, look for `register_missing_place` under `info` and check the act for the place. The finding does not block a write.

```bash
# Inspect and edit events
genealogy-engine event show ev_birth_1850 --json
genealogy-engine event update ev_1 '{"kind":"birth","date":"1870-02-11","place_id":"pl_1","address_id":"addr_1","address_unresolved":null}' --dry-run
genealogy-engine event update ev_1 '{"occupation":"spinner","status":"disputed","conflict_note":"Check page number","detail":null}'
genealogy-engine event merge ev_1 ev_2 --reason "Two reports of the same birth" --dry-run
genealogy-engine event supersede ev_birth_1850 --reason "The register gives a different date" --dry-run
genealogy-engine event remove ev_duplicate --reason "Entered the baptism twice" --dry-run

# Manage people and participant fields
genealogy-engine person show <query> --json
genealogy-engine person fs-id <person_id> <FS-ID>
genealogy-engine person fs-id <id1>=<FS-ID1> <id2>=<FS-ID2>
genealogy-engine person fs-id --batch fs_ids.json
genealogy-engine person set-occupation ev_1 I1 weaver --role mother
genealogy-engine person set-occupation ev_1 I1 --role mother --clear
genealogy-engine person remove P42 --reason "Entered an unused person by mistake" --dry-run
```

- `person show <query> --json` looks up a person by ID, slug, FamilySearch ID, Kekulé number, or name.
- `event show <id>` prints the full JSON for an accepted, disputed, or superseded event, including its participants and evidence.
- `event update` accepts a JSON file or an inline object. Omitted fields stay as they are. Use `null` to clear a date, place where optional, address, unresolved address explanation, occupation, detail, or conflict note. A new kind must fit the current roles, and the address must belong to the selected place.
- `person correct-event`, `person add-evidence`, and `person add-participant` take their JSON argument as a file path or inline, for example `person correct-event I1 ev_1 '{"detail": "..."}'`. `person correct-event` and `person merge-events` still work alongside `event update` and `event merge`.

### Roles, superseding, and removal

Fix a participant attached with the wrong role with `person set-role <event_id> <person_id> <role> [--reason "..."]`. Age, occupation, and `recorded` stay, and `--from-role` picks one participation when the person takes part twice. Remove a person who does not belong to an event with `person remove-participant <event_id> <person_id> --reason "..."`; the person stays, and `--role` picks one participation.

Both commands check the role against the event kind and its cardinality (free the groom's place with `set-role` or `remove-participant` before giving it to someone else), run the reasoner check, and write a `participant_correction` row to the research log with the event's records and the reason. They warn when the event is left without a required role (a marriage with no bride) or the removed person takes part in no other event, and they drop any `accept-conflict` exception of the event's people whose reading groups the change altered, so that conflict is shown again. An event's last participant cannot be removed; use `event supersede` to keep the claim in its history.

Supersede a claim when a better reading replaces it. Remove an event entered by mistake only if nothing refers to it. Its people, source records, and scans stay in place. Use `person remove` only for an unreferenced person. After `person remove-participant`, the correction log still refers to that person and blocks removal. For a confirmed duplicate, use `person merge <keep_id> <drop_id> --dry-run` to preview the merge.

Commit the workspace first. Check the IDs and files in the preview, then omit `--dry-run` to apply the change and log the reason. Removal lists blocking references, including project roots, relationships, participants on superseded events, research entries, and exceptions. Resolve them before retrying. Keep the entry if removing it would mean rewriting history.

### Finding duplicate people

`audit --section duplicates` lists pairs that may be one person, and `report backlog` ranks those with a direct ancestor first. A pair with the same given name and surname, ignoring accents, needs a birth or death year at most 3 years apart, or the same full date.

Two known fathers, or two known mothers, must have at least one given name in common, unless both people have the same exact date of birth or death. Adoptive parents are not compared.

A pair is also listed as "spelled differently" when the names match by the adapters' spelling rules: `Jacob` and `Jakub`, `Wrabetz` and `Vrabec`, `Maria Anna` and `Anna Maria`, or a surname that matches the other person's maiden surname. These pairs must agree on more. Two known sexes must be the same. No other known year may be more than 3 years apart, unless an exact date is the same. A date that is only a bound or a range (`BEF 1900`) counts neither for nor against a pair.

Each pair is a lead to check in the records. The engine never merges people by itself.

### Merging duplicate events

When two records describe one event, such as two newspaper reports of one wedding, fold the second event into the first with `person merge-events <keep_event_id> <drop_event_id> --reason "..." [--dry-run]`.

The kept event gains the other's citations, its participants, and any field it lacks, and a participant on both events keeps the first value of each field. The second event is deleted, and exceptions that named it name the kept event. The command refuses events that differ in kind, date (a qualified date such as `BEF 1900` differs from `AFT 1900`; an empty date takes the other's), place, address, or status, a second holder of a single role (merge the people first), and a participant whose age differs (fix it with `person set-age` first). Other differing values, such as a spelling in `recorded`, keep the first event's value and come back as warnings.

The command refuses conflicting birth outcomes. When outcomes agree, both citations survive and the kept event's record supports the claim. If that record is private, readers may lose the label. Use `event update` to cite the public record if it supports the same conclusion.

The command runs the reasoner check and writes an `event_merge` row to the research log that holds the deleted event as it was. The row is written before any event file changes; if a later write fails, both events are put back, and the row stays in the log with a copy of the deleted event, even when putting it back fails. `--dry-run` runs the reasoner check too.

### Undoing a merge or rename

`person merge`, `person rename-id` and `registry merge places|addresses` return a `merge_id` and save a record in `data/merges/<merge_id>.json`. It holds only the entries that changed, each with its old and new value. `merge list [<id>]` shows the recorded merges with their state, for all entries or for one person, place or address.

`merge undo <merge_id> [--reason "..."] [--dry-run] [--allow-soft]` puts the old entries back and leaves everything else as it is now, so a citation added to another event stays. It stops, names the entry and writes nothing when:

- an entry the merge changed was changed again since. Undo later merges of the same people first.
- a log line or list row without its own ID had identical copies after the merge, and their number changed since.
- a renamed ID is used by something added after the rename.
- the undo would leave a reference without its target, an event at another place than its address, a new error in the family graph, or two persons with one page name. Such faults may come back only if they were there before the merge.
- the undo causes a new reasoner finding. `--allow-soft` allows soft ones.

Facts added to the kept person's events and relationships after the merge stay with the kept person. Check whether some belong to the restored one.

The record then holds the time, the user and the reason of the undo, and a second undo is refused. For places and addresses the research log gets a line too, without the reason. Records written before this format hold whole files under `before` and can't be undone. Never copy those files back, because that wipes every later change in them. Merge records contain names, also of living people; no page, search index or export reads them.

### Checking old merge records

Get the owner's approval before a dry run on real data. Run `merge compact` in a temporary copy with full Git history. The default dry run reports how many records passed the checks, how many it skipped, the stage where each skip occurred and the change in bytes. Check those figures with the owner before running `merge compact --apply`. The latter replaces only records that passed, one at a time. Running it again leaves converted records alone. It never rewrites Git history.

The converter finds the commit that added each record. It replays the merge on the saved files in a temporary directory and checks that undoing the replay restores the saved JSON, including list order. It then checks the entries the replay changed against the commit. After undoing those changes in memory on the committed files, it counts entries that still differ from the saved files. The converter skips the record if any such entry mentions either merged ID. Other differences stay outside the undo record.

The report gives `unexplained_entries` for each record. The total counts only records that passed. To inspect the differences before applying the conversion, compare `git show <commit>:<file>` for each affected file with its copy under `before` in the old record. Use the commit from the dry run. The check cannot tell what caused those differences.

The converter retains the original actor, time and reason. `merge list` marks converted records with `"converted": true`. The old snapshots cannot establish which earlier consistency problems the merge resolved, so undo gets no exemptions. Check the current data with `merge undo <merge_id> --dry-run` before undoing a converted merge.

### Stated ages and age backfill

Set, change, or clear one participant's stated age with `person set-age <event_id> <person_id> "23"` (`--clear` removes it, `--role` picks one participation when the person takes part twice).

Events written before ages were extracted get them from `backfill-ages [--apply] [--kind marriage|death|burial]`, a dry run by default. It reads `transcription.orig` of the one `doc` record an accepted marriage, death, or burial cites, and fills the `principal` of a death or burial when the act states exactly one age, or the `groom` and `bride` of a marriage when it states exactly two, in that order.

Before each age, the last given name of the act's participants must be that person's, with their surname in the text and no kinship word (`fils`, `syn`, `Witwe` ...) between the name and the age, so a parent's or witness's age is never placed on them. On a marriage, a groom named after a son word (`fils`, `syn`, `Sohn`, `filium` ...), a bride named after a daughter word (`fille`, `dcera`, `Tochter`, `filiam` ...), or both named after either, is skipped as `named_as_parent`: the act is then their child's marriage, cited as evidence for theirs, and the ages are the child's and the child's spouse's. A bride whose groom shares his father's name and states his parents after his age is skipped too. A death register's labelled age column (`[Věk] 85`, or `stáří 80 let` right after a `|` column break) needs no name.

It writes the years as digits, never overwrites an age, and skips a record that another such event also cites. The output lists what it filled, each with the phrase it read, and, under `skipped`, the cases an agent should place by hand after reading the act (`ages_ambiguous`, `name_not_before_age`, `named_as_parent`, `infant_age`, `shared_record`, `several_doc_records`, `participants_unclear`). `counts` holds every reason, including `has_age`, `no_age`, `no_transcription`, and `no_doc_record`.

### SIDE cards

A SIDE card is a migrated note on relatives outside the direct line. The person it hangs on holds the original (`side_notes`), and each linked relative shows a copy (`side_text`). `person side-note` corrects a passage or the title in the original and all its copies at once, and logs the old wording, the new wording and the reason. The site does not show that log line, because it may quote a hidden card. Give the ID of any person who shows the card.

```bash
genealogy-engine person side-note P1 --old "Thomas Millar (?)" --new "Thomas Walker (?)" --reason "Reread the marriage record" --dry-run
```

The passage must occur exactly once in the card. When several of the person's cards hold it, choose one with `--card "<card name>"`. A copy that no longer holds the passage keeps its text and is listed under `warnings`. Omit `--dry-run` to write.

To correct the title, give the present one with `--card` and the new one with `--rename`. Add `--old` and `--new` to correct the text in the same edit.

```bash
genealogy-engine person side-note P1 --card "The Millar family" --rename "The Walker family" --reason "Reread the marriage record" --dry-run
```

Use this command instead of editing the title by hand, because a copy finds its original by the holder and the title. The command refuses a title that another card of the same holder already has. When the person shows cards of that title from several holders, their own card is renamed; for a copy, give the ID of its holder. A research item that lists the card in `extra.side_cards` keeps the card off the site. It gets the new title beside the old one and is listed under `research_items`. In a `batch` manifest the step takes the same fields: `card`, `rename`, `old`, `new` and `reason`.

### A person whose name is missing

If an act identifies someone whose name it omits, give that person an ID. For example, link a child to an unidentified father and the father to his own parents. Cite each relationship. If an act only leaves a parent blank, see [Unnamed parents](#unnamed-parents).

In `record apply`, put one object per person in `new_persons`. In `person add-participant`, pass one such object as `new_person`. A new person without any name parts needs a status.

```json
[
  {"id":"p_father","name_status":{"kind":"unknown"}},
  {"id":"p_daughter","surname":"Reed","name_status":{"kind":"unknown"}},
  {"id":"p_son","surname":"Reed","name_status":{"kind":"never_named","record_id":"rec_son"}}
]
```

Use `unknown` when you lack a given name. Use `never_named` only when a record explicitly says nobody gave the person a name. The citation must link to the person, including through the incoming bundle. Leave the given name empty. Keep a surname only when the evidence gives it. Put descriptions in the transcription.

Record a birth outcome independently of the name. A birth, baptism, death or burial with one principal can carry `birth_outcome`. Cite one of that event's records. For twins, enter two people and two events, even when both cite the same register entry.

| What the act says | What to enter |
| --- | --- |
| Daughter Reed died aged two hours | Use `unknown`, enter the death with `live_birth` and put `"age_text":"two hours"` on its principal. |
| Stillborn son Reed, given no name | Cite the act for both `never_named` and `stillborn`. |
| Mary Reed was stillborn | Keep Mary Reed's name. Enter `stillborn` on the event the act records. |
| Child Reed buried in 1878 | Use `unknown` and record the burial. Leave the outcome absent. |

A stillbirth supported by accepted, consistent evidence establishes that the child died. It adds no death event or date. A living override still wins. Same-day dates alone establish neither outcome. Conflicting outcomes or evidence of later life go to the audit. Readers see only facts supported by visible evidence.

Use `mentioned` when another person's record only refers to the child. Any other role on someone else's accepted event, including a child or spouse in a census, conflicts with a stillbirth. The child's own birth, baptism, death, burial and post-death events can be consistent with stillbirth. Participation as the principal of another kind of event triggers review, as does a positive age at death or burial. A death conflicts with a stillbirth when the earliest possible death date falls after the latest possible birth date, for example a May birth and an August death in the same year. Overlapping dates, approximate dates and a later burial alone do not establish later life. Until the conflict is resolved, the stillbirth cannot lift living-person privacy protections.

```bash
genealogy-engine person set-name p_father --given Thomas --surname Reed
genealogy-engine person set-name p_daughter --given "" --surname Reed --name-status unknown
genealogy-engine person set-name p_son --given "" --name-status never_named --record rec_son
genealogy-engine person show p_son --json
genealogy-engine person set-name p_son --given James --name-status clear
genealogy-engine event update ev_son '{"birth_outcome":{"kind":"stillborn","record_id":"rec_son"}}'
genealogy-engine event show ev_son
genealogy-engine event update ev_son '{"birth_outcome":null}'
```

Adding a given name clears `unknown`. Correcting `never_named` requires `--name-status clear` in the same edit. Clearing the status requires at least one name part. The edit reports the previous values and keeps the URL by default. It leaves the old description out of the variants.

In a batch, give `person set-name` the keys `person_id`, `name_status` (a string) and, for `never_named`, `record_id`. Include the name parts you are changing. For `event update`, put the outcome object inside `entry`. Both this command and `record apply` preserve an omitted outcome and clear it on explicit `null`.

Clear or reconcile a claim before moving its principal, removing its last citation or merging incompatible claims. Preview `record remove` with `--dry-run` to see dependent claims. With `--cascade`, the affected people revert to `unknown` and surviving events lose the unsupported outcome.

Run `audit --section content` to find possible descriptions, empty names, missing citations and conflicting claims. Add `--main-only` to limit the report to the main tree. Check the listed roles and sources before making a correction. The audit never renames or merges people.

### Unnamed parents

Mark a parent the records never name, such as the father of an illegitimate child who was never legitimized, or both parents of a foundling, with `person unnamed-parent <person_id> father|mother --record <record_id> [--note "..."] [--public]`.

The record is the one that leaves the parent out, normally the baptism. Running the command again replaces the mark, and `--clear` removes it. It refuses while an accepted relationship already gives that parent. The fan chart then hatches the parent's slot and the whole wedge behind it, so the line reads as ended rather than unresearched. It does so only for a child born at least 100 years ago, or when `--public` records the family's consent. When a later record links a parent anyway, the chart shows that parent and `audit --section graph` reports `unnamed_parent_conflict` until the mark is cleared. `record remove` refuses while a mark cites the record, and `--cascade` clears the mark.

## Relationships

Use `relationship add` to link people who already exist. Give a JSON object or a path to a JSON file. For `parent_child`, put the parent first and use `father`, `mother`, `adoptive_father`, or `adoptive_mother`. For `couple`, use `marriage` or `unmarried`. Cite at least one existing record with confidence `doc`, `prob`, `fam`, or `mh`.

```bash
genealogy-engine relationship add '{"id":"rel_pair","kind":"couple","role":"marriage","from_person_id":"P1","to_person_id":"P2","evidence":[{"record_id":"rec_vows","confidence":"doc"}]}'
genealogy-engine relationship show rel_pair
genealogy-engine relationship update rel_pair '{"status":"disputed","notes":null}' --reason "Two couples share these names" --dry-run
genealogy-engine relationship add-evidence rel_pair '{"record_id":"rec_census","confidence":"prob","note":"Same house"}'
genealogy-engine relationship add-evidence rel_pair '{"record_id":"rec_census","replace":true,"confidence":"doc"}' --reason "Checked the original" --dry-run
genealogy-engine relationship remove-evidence rel_pair rec_census --reason "Wrong household" --dry-run
```

All relationship writes support `--dry-run`. Check the IDs and files before applying a correction. `show` prints the full JSON even for disputed or superseded claims. `update` accepts `kind`, `role`, `status` (`accepted`, `disputed`, or `superseded`), `notes`, and `proof`. Omitted fields stay, including nested proof fields. Use JSON `null` to clear `notes`, `proof`, or a citation note. With `"replace":true`, only the named record's citation changes. Add the right source before removing the last one. Updates, replacements, and removals require a reason in the research log.

Use `relationship retarget <rel_id> --from <person_id> --reason "..."` to change the parent, or `--to` to change the child. For couples these select the first and second partner. The ID, kind, and role stay. Adding `--evidence <record_id> --confidence doc` replaces **all** citations and saves the previous ones in the log. Otherwise the command warns that the old evidence stays. `relationship remove <rel_id> --reason "..."` refuses referenced links and logs the deleted relationship for manual recovery. Both people stay. Graph edits run the reasoner and reopen accepted conflicts when their readings change.

## Registries and exceptions

### Registry edits

```bash
# Inspect entries and preview registry changes. Omit --dry-run to apply.
python -I -X utf8 -m engine --root ./my-family-tree registry list places
python -I -X utf8 -m engine --root ./my-family-tree registry show addresses addr_4
python -I -X utf8 -m engine --root ./my-family-tree registry upsert addresses addr_4 '{"cadastral":{"section":"A"}}' --unset note --dry-run
python -I -X utf8 -m engine --root ./my-family-tree registry merge addresses addr_4 addr_dup --reason "Same house" --dry-run
python -I -X utf8 -m engine --root ./my-family-tree registry remove documents doc_2 --reason "Duplicate" --dry-run
```

- Use `registry list <kind>` and `registry show <kind> <id>` for volumes, places, addresses, and documents. Register linked entries first, including volumes named in jurisdictions and people named in documents.
- Preview `registry upsert <kind> <id> patch.json --dry-run`. Objects merge recursively, arrays replace the old array, and JSON `null` stays null. To delete fields, use `registry upsert <kind> <id> '{}' --unset extra.note --unset url`. Both document layouts keep their original shape.
- `registry upsert` checks every reference on a new entry. On an edit it looks up only IDs new to that entry for that type of reference. You can keep an outdated volume ID when you reorder a list or add a jurisdiction. If you remove the ID and add it back in a later edit, it must exist.
- `check` counts references to volumes missing from `data/volumes.json` in one line, across all registries. `check --json` lists them under `unknown_volume_refs`, each with its `registry`, entry `id` and `volume_ids`. They don't change the exit status.
- `registry prefix-volumes --dry-run` looks for outdated volume IDs that lack the prefix the volumes have now. Where exactly one volume is called `<prefix>_<ID>`, with the prefix ending at the first underscore, `changed` shows the new ID and that volume's title. `left` lists the other IDs, which stay as they are. Check `prefixes` first, which counts the changes per prefix: a number can match a volume of another archive when its own volume was never registered. `--prefix NAME` limits the matches to one prefix. Then run the command without `--dry-run`.
- Compare `resolved_findings` and `new_findings` in the preview. `jurisdiction_mismatch` compares the volumes a record cites with the volumes of its place, so corrected IDs can settle false findings. A record that still cites the old ID matched before and now gets a finding. `new_findings` also lists info findings such as `register_missing_place`, which start to show when a jurisdiction lists the right volume. The command refuses to write while it adds soft findings. Correct those records, or pass `--allow-soft`.
- Use `registry remove <kind> <id> --reason "Duplicate" --dry-run` to find references. Resolve them before removing the entry. Historical removal logs keep their old volume IDs.

### Exceptions

Use `exception list` and `exception show exc_1` to inspect approvals. Correct the reason or citation with `exception update exc_1 '{"reason":"Checked the original","record_id":"rec_1"}'`. A null `record_id` clears the citation. The rule and entity IDs identify the approved finding and stay fixed. Preview removal with `exception remove exc_1 --reason "Reading corrected" --dry-run`. If the rule check would reopen a soft finding, review it and add `--allow-soft` to accept that outcome. Manage cross-record approvals through `person accept-conflict`.

## Cross-record consistency

Each participant can carry `recorded`: what that record itself writes about the person, as opposed to the canonical name. Keys are `given`, `surname`, `birth_surname`, `origin`, `origin_place_id`, and `house`; brackets keep uncertain letters (`Br[u/a]mwell`). Give it in `record apply` bundles and `person add-participant`, or change it with `person set-recorded <event_id> <person_id> JSON` (`{}` removes it).

The engine compares one person's forms across their records. It folds case, diacritics, bracket readings, the adapters' `name_folding` (spelling patterns and pairs such as old orthography and German spellings, case endings of surnames, given names, and places while at least 3 letters remain, a mobile e, alternatives such as `A recte B`, filler words such as `snad`, and surname particles written joined or apart such as `de la Haye` and `Delahaye`), and given-name equivalents across languages (French, Latin, Czech, and German forms, with old French spellings such as Jehan), and groups forms that match or nearly match.

A word ending in `.`, `:`, or `…` (`Joh.`, `Nepom:`, `Brun[…]`) matches any word it begins, and such a form joins the one group it fits; one that fits several groups counts for none. Given names match in any word order, and a shorter name joins the one longer reading that holds all its words (`Anna` in `Anna Maria`). A profile given name is read without notes in parentheses and without a last word that is one of the person's surnames, and a profile with no given name whose surname is a given name no record gives as a surname is read as having it in the wrong field.

A majority reading with one outlier is normal. Three groups, or two groups of one record each, is listed as an `info` finding:

- `cross_record_name`
- `cross_record_birth_surname` (a woman's surname that matches her husband's counts as her married name. A widow's "vdova po" description and a general surname for a bride, spouse, heir or other mention in a property, succession or unclassified event do not establish a birth surname. Use `birth_surname` when the record gives it.)
- `cross_record_birth_year` (from the stated age, with months, weeks, days, hours, and minutes as parts of a year and `32 10/12` or `24½` as fractions; 2 years of tolerance, 5 over age 60)
- `cross_record_origin` (place or house number, only when an earlier reading returns after a different one in another year)

The origin comparison skips residence events and witness addresses without an `origin_place_id`. It can match a hamlet and commune written together to the commune alone, in either order. House numbers stay with the locality as written.

`audit --section consistency` lists these findings, direct ancestors first, and `record apply` warns when the new record starts a group of its own. These findings never block a write.

Check the scans and fix a misreading with `person set-recorded`. When the scans do differ, `person accept-conflict <person_id> name|birth_surname|birth_year|origin --reason "..."` writes an exception for the current groups. A later record with a new reading lapses it. Use `--remove` to drop it. `audit --section consistency --accepted` lists the accepted ones with their reasons.

For `name`, add `--part given` or `--part surname` to accept or remove just that part. New approvals record the part so the command can replace a lapsed approval after a new reading. It can identify an older approval by its fingerprint while that reading is current. Without `--part`, the command still handles both. If the two parts have identical fingerprints, the engine refuses a separate decision.

Records applied before `recorded` existed get it through a backfill: `consistency export OUT.jsonl [--persons kekule|all]` writes each record's transcription with the participants of the events it is the primary source of (an event's lowest cited record ID, the one its forms are compared under), a text model fills `recorded` per participant, and `consistency import IN.jsonl [--dry-run]` writes it back. Import refuses a value whose words are not whole words of the record's original text or translation (house numbers by their digits, `origin_place_id` by the place's name), a participant listed under another record, and a value that differs from an earlier line's, and reports what it wrote and refused.

## Rehearsing batches

See `genealogy-engine batch --help` for operations and keys. Save a manifest like this one as `work/steps.json` in the workspace:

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

`genealogy-engine batch work/steps.json --dry-run` rehearses steps in order on a copy. Each sees earlier writes. Omit `--dry-run` to apply after a successful rehearsal. Changes between passes can cause partial writes; check the report before retrying. A killed batch leaves its copy of the workspace in the temp folder; the next `batch` deletes such copies once they are 10 minutes old and their process is gone. Use stable IDs for dependencies. Get generated event IDs from the applied result before using `research fix` in a later manifest. Its `entry` can contain `{"cancel":true}` to preserve the original event and cancel it.

Use CLI command names and workspace-relative paths. Surname steps take one `line` and lists for `names` or `sources`. Imports take a nonempty `lines` list or default to all lineages. Keep both files unchanged across passes. Use objects or JSON paths for `bundle`, `entry`, `changes`, `patch`, `recorded`, and `assignments`. Use a list of dotted paths for registry `unset`. To clear notes, stated age, or occupation, set `text`, `age_text`, or `occupation` to `null`. Use an empty object to clear `recorded`. For `person fs-id`, put all assignments in one map, such as `{"I1":"ABCD-123","I2":null}`. Use `person link-record` and `unlink-record` for legacy links. For event citations, use `person add-evidence` with `"replace":true` in the entry to correct one citation. `relationship add-evidence` accepts the same flag with a reason on the step. Use `person merge` only for duplicates; preview the retained ID and references before applying.

| Run separately | Why |
| --- | --- |
| `record media --remove` and `record remove` without `--keep-media` | Rehearsal has no Git index or original scans to verify. Set `"keep_media":true` for batch record removal. Cascade still requires `"cascade":true`. |
| `invites add` and `invites renew` | Each invocation issues a different one-time key. Keep it out of batch reports. Rename and revoke work in a batch and take effect on the next site build and deploy. |
| `merge undo` | The rehearsal copy leaves out the merge records. Preview with `merge undo <merge_id> --dry-run` instead. |
| Queries, reports, and nested batches | Read commands have no write to rehearse. Put dependent steps in one manifest so the whole sequence passes before any write. |
| Setup, Git operations, GEDCOM imports, backfills, and maintenance | These manage whole workspaces, indexes, or generated files, or allow partial results. The copy contains only project settings, canonical data, and the SQLite cache. |
| Archive and download tools, access tickets, and deployment | They use external files, credentials, or live services that the copy cannot isolate. |

## Vital dates and GEDCOM projection

GEDCOM keeps the individual and family links. A visible person with no known name has no `NAME` line. A known surname can stand alone as `1 NAME /Reed/`. Privacy masks still apply. Import gives a nameless individual `unknown`. The standard exchange loses the engine's naming status, birth outcome and their specific citation links. Keep the canonical JSON to preserve these distinctions.

The SQLite `birth_date`, `death_date`, and corresponding place fields come from birth and death events. When the chosen birth or death event has no place, the place comes from another accepted event of the same kind whose date agrees (same full date, years at most one apart, or no date to compare). When those events name different places, the place stays empty. A derived place sets `birth_place_derived` or `death_place_derived` to 1.

The `birth_year` and `death_year` fields prefer a year recorded for the vital event and can fall back to a baptism or burial year for chronology. Both GEDCOM exports keep baptisms (`CHR`) and burials (`BURI`) as separate events when privacy settings permit. Run `sync` to refresh an existing SQLite database after upgrading the engine.
