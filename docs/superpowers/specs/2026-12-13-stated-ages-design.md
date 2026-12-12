# Stated ages in age_text

## Problem

The profile's "What we're missing" box (#84) flags stated ages that disagree. It reads
`event_participants.age_text`, and in existing workspaces that field is almost always empty for
the people the check looks at. In the case that prompted #84, a groom was 23 at an 1803 marriage
and the same man was 80 at his death in 1848, so the ages imply birth years 12 years apart. The
box shows nothing, because neither event carries an age.

## Findings

- New extraction already carries ages. The event JSON has `age_text` per participant,
  `db.py` and `writer.py` load it, the `genealogy-core` and `archives-fr` skills ask for it, and
  since 2026-12-07 `record apply` warns `age_not_extracted` when the transcription states an age
  that no participant holds. The schema needs no change.
- Older data has none. `backfill.py` and `import_gedcom.py` write participants as
  `{person_id, role}`, and migrated events have no ages either.
- No command sets the age of a participant who is already on an event. `person add-participant`
  only adds one.
- The ages are in the record's `transcription.orig`, not in the event's `detail`. In one
  workspace's doc-cited marriage, death and burial events, 120 of 1954 principal, groom or bride
  rows have an age. The transcription states an age in 691 of the rest, and `detail` holds an age
  phrase in only 54. Of those, the rules below place 251 and list 309 for an agent.

## Decisions

- New command `engine person set-age <event_id> <person_id> <age_text>` sets or replaces one
  participant's `age_text`. `--clear` removes it. It refuses an unknown event, a person who is
  not a participant of that event, and a person who takes part twice in the event unless
  `--role` picks one. It runs the same reasoner check as the other `person` edits and takes
  `--allow-soft`. `engine batch` accepts it as `person set-age`.
- New command `engine backfill-ages [--apply] [--kind marriage|death|burial]`. It is a dry run by
  default and prints JSON with `filled` and `skipped` lists and `counts` per reason. Each
  `skipped` entry has the event, person, record and a reason code. `--apply` writes each changed
  event shard once, refuses the run on a new hard reasoner violation, and refreshes the reasoner
  once. Soft and info findings do not block it, since showing age conflicts is the point.
- The backfill reads ages from `transcription.orig` with the extraction-coverage age patterns
  (`_text_ages`, renamed to the public `text_ages`). Ages that sit next to each other with only spaces,
  punctuation or a joining word between them form one phrase: "81 ans 10 mois" and
  "20 a 3 měsíce" are one phrase each.
- The backfill fills a row only when every condition holds:
  1. The event is accepted and its kind is `marriage`, `death` or `burial`.
  2. The event cites exactly one record with confidence `doc`, and that record has a
     `transcription.orig`.
  3. No other accepted marriage, death or burial event cites that record with `doc`.
  4. Death or burial: the text holds exactly one age phrase, and it goes to the `principal`.
     Marriage: the text holds exactly two age phrases. The first goes to the `groom`, the second
     to the `bride`.
  5. In the text before the age (after the previous age, for the bride), the last given name of any
     participant of the act's events is the target's, the target's surname appears there, and no
     kinship word ("fils", "syn", "Witwe" ...) stands between that name and the age. A death or
     burial whose age has a register column label ("[Věk] 85", or "stáří 80 let" right after a "|" column break; not prose such as "âgé de 40 ans") skips this check, since
     that column holds the deceased's age. Added after review: without it, "Jean Dupont, fils de
     Pierre Dupont âgé de 60 ans, et Marie Roux âgée de 20 ans" gave the groom his father's age.
  6. The target participant has no `age_text` yet. The backfill never overwrites one.
  7. The phrase has a year part. An infant's age ("3 měsíce", "trois jours") is skipped with
     reason `infant_age`.
- The backfill writes the year part as digits ("23", "81"). The web check (`personGaps.ts`)
  reads only digits, and `consistency.age_birth_range` reads digits too. A phrase that also
  names months keeps only its years in `age_text`.
- Skip reasons are `no_doc_record`, `several_doc_records`, `shared_record`, `no_transcription`,
  `no_age`, `ages_ambiguous` (count of phrases does not fit the rule), `name_not_before_age`,
  `participants_unclear` (the event lacks its principal, groom or bride, or has two),
  `infant_age` and `has_age`. `skipped` lists only the cases an agent can settle by reading the act
  (`ages_ambiguous`, `name_not_before_age`, `infant_age`, `shared_record`, `several_doc_records`,
  `participants_unclear`). The other reasons
  appear in `counts` only. The skipped list is the agent's worklist. The `genealogy-core` skill gets one line
  that says to work through it with `person set-age` after reading the act.
- The backfill does not read `detail`. It holds an age in few rows and has no structure that says
  whose age it is.
- Out of scope: narrowing `est_birth_min..est_birth_max` from stated ages in the reasoner. That
  is a separate decision, to take once the ages are filled and the conflicts are visible.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| A participant's stated age (`age_text`) | `record apply`, `person add-participant`, `person set-age`, `backfill-ages --apply` | event JSON, `engine report person`, the profile's age row | `person set-age` | `person set-age --clear` | Lives on the participant row, so nothing else points at it. Workspace agents only; the web stays read-only. |

## Done when

- `uvx --from pytest pytest -q` passes, with new tests in `tests/test_set_age.py` and
  `tests/test_backfill_ages.py` that use made-up people and acts.
- `engine person set-age <ev> <pid> 23` on a test workspace sets `age_text` to `"23"` in the
  event shard. `--clear` removes the key. An unknown person exits non-zero and writes nothing.
- `engine backfill-ages` on a test workspace with a death act stating one age, a marriage act
  stating two, and a death act stating three prints the first two under `filled` and the third
  under `skipped` with `ages_ambiguous`. The shards stay unchanged.
- `engine backfill-ages --apply` on the same workspace writes `age_text` for the two filled rows.
  A second run counts them under `has_age` and writes nothing.
- A test person who is 23 at an 1803 marriage and 80 at an 1848 death, both acts transcribed
  without `age_text`, has both ages after `backfill-ages --apply`, and
  `consistency.age_birth_range` gives birth ranges 12 years apart.
- `engine/skills/genealogy-core/SKILL.md` names `backfill-ages` and `person set-age`.

## Build

Test first and commit after each task, as the repo's rules say.

1. **`person set-age`.** Files: `engine/core/edits.py` (`set_participant_age`),
   `engine/__main__.py`, `engine/core/batch.py`, `tests/test_set_age.py`. Depends on: none.
2. **`backfill-ages`.** Files: new `engine/core/backfill_ages.py`,
   `engine/core/extraction_coverage.py` (`text_ages` made public),
   `engine/__main__.py`, `tests/test_backfill_ages.py`. Depends on: 1.
3. **Skill and docs.** Files: `engine/skills/genealogy-core/SKILL.md`, and the README command
   list if it lists `person` commands. Depends on: 1, 2.
