# Extraction coverage checks

An agent reads a register scan, writes `transcription.orig`, and turns the act into events and participants in a record bundle. When it leaves a fact in the text and out of the bundle, nothing notices except one check: `unextracted_roles` (`engine/core/extraction.py`) warns when the text has a cue word for a godparent, witness or officiant and the bundle has no participant with that role.

Vital records are formulaic. A French civil death names the declarants with "âgé de N ans" and an occupation, a baptism names "parrain" and "marraine", a Czech register has a `[Kmotři]` column. This change adds deterministic checks that compare what the text says against what the bundle holds, and a way to measure how often those checks are right. It adds no runtime dependency.

## What the checks look for

Each check builds two inventories for a record and reports what the text has and the bundle lacks.

| Check | Text inventory | Bundle inventory | Output |
|---|---|---|---|
| Ages | Age phrases in `orig` and `translation`, parsed to `(number, unit)`: "âgé de soixante-deux ans" and "62 ans" are both `(62, year)` | `age_text` of every participant, parsed the same way | `age_not_extracted` warning per value with no match |
| Occupations | Terms from the language's occupation list in `orig` and `translation` | `occupation` of every participant, `detail` of `occupation` events | `occupation_not_extracted` warning per term with no match |
| Roles | The existing `role_cues`, plus new cues for midwives and for Latin and German | Roles of the bundle's participants | the existing `extraction_incomplete` warning |
| Names | Runs of capitalised words in `orig` that are not formula words | Given names, surnames, full names and `name_variants` of the participants, place names, address labels and aliases | report only, see "Names" |

Ages compare by value as a set. A marginal heading that repeats the principal's age ("Pierre, âgé de 62 ans") then matches the same participant and raises nothing. This was the cause of all five false positives a count-based prototype raised on a French workspace. The cost is that two people of the same age count once.

An `age_text` such as `"81 ans 10 mois"` or `"20 a 3 měsíce"` gives every pair it holds, `(81, year)` and `(10, month)`, `(20, year)` and `(3, month)`, so a register that writes the months on their own still matches. Units are year, month, week and day, so an infant "âgé de trois jours" never matches a participant aged three years.

A vulgar fraction folds to a space, so "1½ Jahr" is `(1, year)` and "102 ½ let" is `(102, year)`; without that, "½" folds to the digits "12". A number right after a slash is the denominator of a fraction ("32 a 10/12 roku") and is skipped. The Czech unit "den" does not count when a number follows it, because German entries write dates as "fol. 12 den 3. Mai". A Czech duration followed by "po", "před", "dříve" or "později" ("devět měsíců po jejich svatbě") is a time span in a note, not an age.

Occupation terms match after accent folding, with the language's feminine and plural endings stripped (`cultivateur`, `cultivatrice`, `cultivateurs` are one term). A term must keep four letters after stripping, because shorter stems of one language are common words of another (Latin "miles" would match French "mil"). Words that name a role ("curé", "maire", "farář", "bába", "levatrice") are left out of the occupation lists: the role check covers them. A capitalised occupation word that follows another capitalised word is part of a name ("Pierre Marchand", "Rey-Maréchal") and is skipped. So is one that follows an abbreviated given name ("Jos. Kolář, koop."), checked against the forms in `given_name_groups`. An occupation word is also skipped after a maiden-name word ("rozená Kolář", "geb. Schneider", "née Boulanger"), when it is capitalised and follows a place word ("ze Sluh", the village Sluhy), and inside a column label, a bracket of up to four words that starts a line or a table cell ("[Úředníci]").

The checks read `orig` and `translation` together for ages and occupations. They read only `orig` for names, because the translation repeats the same people in modern spelling.

## Languages

Version 1 covers French, Czech, Latin, German and Italian, and a follow-up added English. Each language is a file under `engine/ontology/coverage/<lang>.json`:

- `age_patterns`: regexes on accent-folded lowercase text with named groups `n` (the number, digits or words) and `unit`, plus a `units` map from the matched unit word to `year`, `month`, `week` or `day`.
- `occupations`: folded occupation stems, with `endings` (the suffixes to strip before comparing).
- `formula_words`: capitalised words that are not names in that language's registers (`Lequel`, `Nous`, `Signatures`, `Pardevant`, `Die`, `Susceptores`, `Svědkové`).
- `place_before`: regexes for the words right before a place name ("domicilié à", "z", "w", "von").
- `surname_before`: regexes for the words right before a maiden surname ("rozená", "roz.", "geb.", "née").
- `title_words`: folded titles before a person's name ("Me", "Sieur", "Herr", "pan", "Dominus").
- `given_name_groups` (optional): the folded forms of one given name across languages, one string per name ("vaclav wenzel wenzl wenceslaus waczlaw"). `cs.json` holds the Czech, German and Latin forms, `fr.json` the French forms with their Latin case forms and old spellings.
- `given_name_sex` (optional): folded given names that read as `male` or `female` in this language, or as `either` when the language gives the name to both (French Camille and Dominique get no guess), for the reasoner's `parent_name_sex_mismatch` check. The check uses the project's locale and then the register languages of its adapters, and the first of them that lists a name decides (Jean is male in `fr.json`, female in `en.json`). A name only another language lists gets no guess.
- `role_cues`: added to the adapter role cues.

Number words live in `engine/core/numbers.py`, which parses ages written out in each of the first five languages, up to 120: "quatre-vingt-un", "soixante et dix", "septante", "dvacet pět", "fünfundvierzig", "sexaginta", "venticinque". English age patterns take digits only.

An adapter declares the languages its registers use in a new `languages` key of its `ontology.json`: `fr` gets `["fr", "la"]`, `cz` gets `["cs", "de", "la"]`, `it` gets `["it", "la"]`. `global` gets `"extra_languages": ["en"]`, which adds English to the languages the other adapters declare. The checks run every language of every enabled adapter on every record, because Czech registers mix Czech, Latin and German in one entry and 2,880 records in a Czech workspace have no `orig_lang`.

`global` has no adapter code. It is the skill group for FamilySearch and the scaffold's default for an English workspace, and both measured workspaces list it. Its `engine/adapters/global/ontology.json` holds only `extra_languages`, so any workspace with US or British records gets English without a `project.json` change. A workspace whose adapters declare no `languages`, such as one listing only `global` or only `at`, still gets every language, English included. Its English text is then also checked against the other languages' occupation stems: the Italian "pastore" stems to "pastor", so an English "Pastor" counts as an occupation there.

Every English age needs an age word: "Age 26 years 5 months 16 days", "aged 3 ys. 10 ms. 14 ds.", "at the age of 64", "84 years old". Certificates write durations in the same units ("married 25 years", "Length of residence: At place of death 20 yrs. 3 mos.", "arteriosclerosis (duration) 3 yrs. 2 mos."), so a run of units without an age word does not count. That misses unlabelled ages such as "[7] 51 y 1 m 22 d". The legal ages on licences ("over the age of 21 years", "not under 21 years of age", "21 years of age or over") are not ages. A one-letter unit counts only when another number follows it ("age 84 y 0 m 11 d"). After a lone one, the age is not read at all: "Age 24 M" may be 24 years and married or 24 months, and "Age 11 d" may be 11 days or divorced. The occupation list leaves out "clerk", which names the county clerk on licences, and the English surnames Miller, Cooper, Mason, Turner, Smith and Cook. Formula words cover form labels ("Informant", "Undertaker", "Standard Certificate"), months, church, cemetery and newspaper words. They apply to the text of every language a workspace checks, so they leave out words that are names elsewhere: "Holy" (the Czech surname Holý), "Jan", "Vital", and the surnames White, Ward, Park, Grove, Judge and Justice.

## Names

On a French workspace, a first prototype flagged uncovered names in 346 of 437 complete acts. Most were spelling variants of people already in the bundle (Guilliaume and Guillaume, Jaques and Jacques, a surname written with a single or a doubled consonant), Latin case forms (Catharinae, Philippi), sentence-initial formula words and unregistered places.

The name check therefore compares tokens by a folded key: lowercase, no accents, `y` read as `i`, `w` as `v`, `ph` as `f`, `th` as `t`, Latin case endings and final vowels, `s` and `x` stripped while three letters remain (so "Rosie" and "Rosi" are both `ros`), then doubled letters made single. Two keys also match at an edit distance of one when the shorter has three letters or more and the longer four.

A capitalised run is covered when one participant, place or address holds more than half of its words that are not formula words, number words, occupations or abbreviations. One person must hold them: "Pierre Roux" is not covered by a participant Jean Roux, while "Guilliaume Morel Rolier" is covered by Guillaume Morel-Rollier. Runs right after a place word ("domicilié à", "commune de", "z", "in") and runs that start with a saint's title (Saint, St, San, Svatý, Sancti) or follow one ("u sv. Vavřince") are places. A run with one such word left is reported only when that word is a given name somewhere in the workspace or follows a title word ("Me Sabrou, notaire", "pan Beneš"), because lone capitalised words were mostly départements, headings and formula words. This holds whether the word stands alone or next to formula words ("Ort Neudorf", "Mense Aprilis"). A lone word followed by a period or a colon ("Lev:", "Mat.") must be a given name exactly, since a short key matches too many names. Roman numerals ("III") are not names. A number word next to another name word is a name ("Pavel Otto"); elsewhere it is a written-out date ("Le Vingt Cinq").

Two name words also match when they are forms of one given name in `given_name_groups`: "Wenceslaus" and "Václav", "Catharina" and "Kateřina", "Georgius" and "Jiří". A group is found by the word's folded form, or by its name key when only one group has that key: "Johann" and "Johanna" share the key `johan`, so a participant Jan must not cover a godmother Johanna, and the Latin case forms of those two groups are listed in full. Czech registers write a person's given name in Latin or German while the bundle holds the Czech form. A group that shares a form with a group of an earlier language counts as that group (French Georges and Czech Jiří both list Georgius), so loading a second language keeps the case-form keys usable.

With these rules the name check flags 115 of the 466 complete acts in that French workspace. The findings read in the sample were mostly real: mothers and fathers of the couple not extracted, notaries named in a contract clause. The rest were unregistered places and Latin given-name forms.

A follow-up measured the checks on a copy of a Czech workspace (adapters cz, at, global), 2,593 complete acts in mixed Czech, Latin and German. Its bundles leave out most godparents, grandparents, officiants and witnesses, so most findings are real gaps. Before the tuning above, 20 sampled age and occupation findings were all real, and targeted reading found about 90 false ones among 4,893 (maiden surnames, German dates after a folio number, fractions). Names were flagged in 2,441 acts, and 15 of 20 sampled were real. After it, age and occupation warnings fell from 1,233 and 3,660 to 1,201 and 3,617, with 19 of 20 sampled real. Names fell from 13,366 findings to 10,601, in 2,349 acts, with 17 of 20 sampled real. The share of acts stays high because the gaps are real. On the French workspace the same rules flag names in 111 of 469 complete acts. Only French, Czech, Latin and German were measured on real records; the Italian `title_words` and `surname_before` entries are untested on real data. With English added, the 69 English acts in the Czech workspace (US death and birth certificates, licences, census entries, obituaries) went from 448 name findings to 226, and 17 of 20 sampled were real. The false ones were nicknames (Fred for Frederick) and a married surname. Over the whole workspace, names fell from 10,601 findings to 10,286, in 2,331 acts, partly because "May" and "July" in German entries are months. Age warnings rose from 1,201 to 1,231 and occupation warnings from 3,617 to 3,661: the English text names the ages and occupations of parents and the deceased that these bundles leave out, and 20 of 20 sampled were real. Seven records gained an `extraction_incomplete` witness warning, all marriage and naturalization records that name witnesses. The French workspace did not change.

Names stay out of `record apply` and the audit for now. They show only in `record coverage` (below), which the genealogy-core skill makes the agent's second pass. They become a warning in a later change once `extraction eval` shows they are precise enough.

## Where the checks run

`record apply` prints `age_not_extracted` and `occupation_not_extracted` next to the existing `extraction_incomplete`, under the same condition: the record has `extraction_state: complete` and at least one event of an act kind (`ACT_KINDS`). They are warnings. The bundle is still written.

`audit --section extraction` reports the same two rules for every complete record outside family volumes, as it already does for `extraction_incomplete`. Old records will raise many of these on the Czech workspace, where 14,027 principals carry 4 occupations. That is the backlog the audit is there to show.

A false positive is dismissed with an exception in the bundle's `exceptions` list, the way `address_not_linked` works: `{"rule_id": "age_not_extracted", "entity_ids": ["<record_id>", "62 year"], "reason": "..."}` or `{"rule_id": "occupation_not_extracted", "entity_ids": ["<record_id>", "cultivateur"], "reason": "..."}`. `record apply` and the audit skip a dismissed pair.

## `engine record coverage <bundle.json | record_id> [--json]`

Runs all four checks on an unapplied bundle or a stored record and prints what the text has that the bundle lacks, grouped by check, each with the matched text and its character offsets in `orig` or `translation`. It writes nothing. `--json` prints the same as a list of `{check, text, field, start, end, value}` objects. A bundle that names new persons in `new_persons` counts their names as bundle names.

Exit code 0 means nothing is missing, 1 means findings, 2 means bad input (an unknown record, a file that is not a bundle).

## Measuring the checks

The engine repository is public, so real family records stay in the workspaces. A user marks a record they checked by hand against its scan, field by field, as verified:

- `engine record verify <record_id>` sets `extraction_verified: "<YYYY-MM-DD>"` on the record in its shard and appends a log entry. It refuses a record whose `extraction_state` is not `complete`.
- `engine record verify <record_id> --clear` removes the field and logs that.
- `engine extraction eval [--list] [--json]` runs on every verified record:
  1. It runs all four checks on the record as stored. Every finding is a false positive, because the extraction is known to be complete. It reports the count and rate per check.
  2. It then removes one item at a time from the record's bundle inventory and reruns the matching check: each participant's age, each participant's occupation, and each participant as a whole (for the name check). The share of removals that the check reports is that check's recall. Every stored item counts, so an age written in a phrasing the patterns miss lowers recall. `not_found_in_text` counts the items the text check found no trace of, a missed phrasing or a value taken from another source.
  3. `--list` prints the verified record ids with their dates and kinds instead.

  Removals happen in memory, never in the files. With no verified records, eval exits 2 with `No verified records. Mark some with record verify <id>.`

Engine tests use made-up acts in each language, written to the same formulas as real registers, under `tests/fixtures/coverage/`.

## Skill and docs

`engine/skills/genealogy-core/SKILL.md` gets:

- a step between drafting a bundle and `record apply`: run `record coverage work/bundle.json`, add what it lists or note why an item is not a fact about a participant, and run it again until only explained items remain;
- the two new warnings and how to dismiss them, next to the `extraction_incomplete` paragraph;
- `record verify` and `extraction eval`, with the advice to verify 20 to 30 records per language across act kinds and centuries.

The README's command list gets `record coverage`, `record verify` and `extraction eval`.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Verified mark | `record verify <id>` | `extraction eval --list`, the record shard | no, re-running `record verify` sets today's date | `record verify <id> --clear` | Dropped with the record by `record remove`, since it is a field of the record. Refused on records that are not `complete`. Re-applying the record's bundle clears it with a warning, because the new extraction is not the one checked; `record apply --relocate-events` keeps it, since the record stays unchanged. |
| Dismissal of a coverage warning | bundle `exceptions` | `data/exceptions.json` | re-apply the bundle | as for `address_not_linked` exceptions today | Uses the existing exception handling. `record remove --cascade` already removes exceptions that cite the record. |

## Out of scope

- Name findings as `record apply` or audit warnings (later, once eval shows their precision).
- Source grounding: a `source_text` field on each participant that quotes the text it came from.
- Per-act-kind field templates handed to the agent before extraction.
- Statistical NER models (spaCy, GLiNER2), which would add torch-sized dependencies.
- Counting roles ("four witnesses named, two extracted"). The name report covers the same gap.
- Lines the agent skipped when reading the scan. Every check here trusts `orig`.

## Done when

- `python -m pytest tests -q` passes, including new tests for each language's age and occupation fixtures, the name key, `record coverage` exit codes, `record verify` and `--clear`, eval on a fixture workspace, exceptions dismissing both new rules, and the warnings in `record apply` and `audit --section extraction`.
- `numbers.py` parses "quatre-vingt-un", "soixante et dix", "septante", "dvacet pět", "fünfundvierzig", "sexaginta" and "venticinque" to 81, 70, 70, 25, 45, 60 and 25.
- On a copy of a French workspace, `audit --section extraction` runs and prints counts for `age_not_extracted` and `occupation_not_extracted`. Of 20 findings sampled across both rules (all of them when there are fewer), at least 80% are real gaps when read against the record text. The PR quotes the counts and the sample.
- On the same copy, `record coverage` on the complete acts (437 when this spec was written) flags names in fewer than 120 records (the prototype flagged 346). The PR quotes the number and ten sampled findings.
- `extraction eval` on a fixture workspace with three verified records prints false positives and recall per check.
- `engine/skills/genealogy-core/SKILL.md` and `README.md` describe `record coverage`, `record verify`, `extraction eval` and the two new warnings.
- No new entry in `pyproject.toml` `dependencies`.
