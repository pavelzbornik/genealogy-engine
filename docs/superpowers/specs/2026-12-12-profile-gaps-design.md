# Profile gaps box

## Problem

A person profile lists research only when someone has written a research item for that person.
An ancestor with no such item gets a page that says nothing about what is still missing, even
when the engine knows it. In the case that prompted this, a distant ancestor had no birth or
baptism record and no parents in the tree, and the ages in his marriage and death records
disagreed by more than ten years. `engine/core/coverage.py` computes some of
these gaps for the CLI worklist, but the web never shows them.

## Decisions

- The profile shows a "What we're missing" box for every main-family person who is not living.
  It covers both `/osoba/` and `/pribuzny/` pages.
- The web data layer derives the gaps from data `getPersonProfile` already loads. The schema
  stays as it is and the engine build is unchanged.
- The gap logic is a pure function in a new module, `engine/web/src/lib/personGaps.ts`, so tests
  can call it without a database.
- The age check reads `event_participants.age_text`. Most rows leave that field empty today, so
  the check finds little until extraction fills it. Filling `age_text` is out of scope.

## Gap rules

Only events with status `accepted` count. A record counts as documented when the event has at
least one evidence row.

| Gap | Shown when | Detail line |
|---|---|---|
| `birth` | No documented birth or baptism with the person as `principal` | The search window `est_birth_min`–`est_birth_max` when both are set, otherwise no window |
| `parents` | The person has no accepted father, no accepted mother, or neither | Which parent is missing ("Father and mother", "Father", "Mother") |
| `marriage` | The person has a partner or a child, and no documented marriage with role `groom`, `bride` or `principal` | Partner and child counts, and the oldest child's birth year when known |
| `death` | No documented death or burial with role `principal`, the person is not living, and the birth year (or `est_birth_max`) is more than 100 years before the current year | The last year of an accepted event the person took part in alive (an own role or godparent, witness, midwife, officiant); a father, spouse or mention may be the late one |
| `age` | Accepted events with role `principal`, `groom` or `bride` have a parseable `age_text`, and either the birth years they imply differ by more than 5, or one implied year falls outside the birth window | Each event's date, stated age and implied birth year |

`age_text` parsing takes the first whole number as years. Text that names months, weeks or days
(`Monat`, `Woch`, `Tag`, `měs`, `týd`, `dn`, `mois`, `jour`, `semaine`) does not parse, because
it records an infant's age. The implied birth year is the event year minus the age. A stated age
also fits the year before, when the birthday had not come yet, so an implied year counts as
outside the window only when neither year falls inside it.

The existing "Inferred birth search window" note moves into the `birth` row. When the person has
a birth gap, the note no longer shows separately. A person without a birth gap does not have an
unknown birth year, so the note had nothing to say for them anyway.

## Intended UI

Tier: low. The box extends the existing profile and keeps its tokens (`--paper`, `--line`,
`--accent`, `--radius`) and its `.chip` styles.

![Mock](2026-12-12-profile-gaps/mock.png)

The mock uses made-up English content. The user approved the same layout with a real Czech
profile.

Shape brief. The box sits under the header chips and above the events heading. It has an `h2`
"What we're missing" (cs "Co nám chybí", fr "Ce qui nous manque") and one row per gap. Each row
has a chip on the left, a bold title and a muted detail line. Missing records get the grey
`st-unk` chip "missing" (cs "chybí", fr "manquant"). The age conflict gets the amber `st-soft`
chip "doesn't match" (cs "nesedí", fr "incohérent"). The box ends with a link "Everything we're
looking for →" to the locale's research route (`/research/`, `/hledame/`, `/recherches/`).
A person with no gaps gets no box and no empty state. Living people never get the box.
Rows appear in the order birth, parents, marriage, death, age.

## Lifecycle

The box shows derived, read-only data. Users create nothing through it, so no lifecycle table
applies. A gap disappears when the record it asks for enters the data.

## Done when

1. `cd engine/web && npm test` passes, and the output includes the new `personGaps` tests for
   each rule, including the infant-age case that does not parse and a living person who gets
   no gaps.
2. A profile test against a fixture database shows a `gaps` array on `getPersonProfile`
   output with `birth` and `parents` for a person who lacks both, and an empty array for a
   documented person with both parents.
3. `npm run build:ssr` succeeds, and in the SSR smoke run a profile with gaps renders an element
   `section.gaps` containing the research route link, while a living person's profile has no
   `section.gaps`.
4. The cs, en and fr dictionaries all have the new keys, and `types.ts` declares them, so the
   type check passes.
5. Rendered against a real workspace database, the ancestor from the problem statement shows
   the box with the `birth` and `parents` rows. The screenshot shows private family data, so it
   goes to the maintainer and stays out of this public repo.

## Build

The cycle for every step is write the failing test, watch it fail, make it pass, commit.

1. `personGaps.ts`. Export `personGaps(input): Gap[]` and the `Gap` type
   (`{ kind: 'birth' | 'parents' | 'marriage' | 'death' | 'age'; data: Record<string, unknown> }`).
   The function returns data only, no strings, so the component localizes them. Tests go in
   `scripts/db.test.mjs`.
2. `db.ts`. Call `personGaps` in `getPersonProfile` with the events, evidence, parents, partners,
   children and computed fields it already has, and return `gaps`. Main-component and living
   checks happen here. Add the fixture profile test from Done when item 2.
3. UI. Add the dictionary keys to `types.ts`, `cs.ts`, `en.ts` and `fr.ts`. Render the box in
   `PersonProfile.astro` with its CSS, drop the separate window note when a birth gap is shown,
   and extend `scripts/smoke-ssr.mjs` for Done when item 3.
