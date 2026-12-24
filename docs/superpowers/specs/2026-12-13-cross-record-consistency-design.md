# Cross-record consistency per person

## Problem

One person usually appears in several records: their own baptism and marriage, their children's
baptisms, a child's marriage, a parent's burial. Each record is read on its own, so a misreading
in one record never meets the readings of the others. A workspace found a woman whose birth
surname had been read as three different names from three scans (made-up example: "Brennerová",
"Bremmerová", "Bruckerová"). Comparing all her records showed one name, misread twice. Another
person kept a birthplace that only one record gave, while three records named another village.

The engine has no field that says how a record writes a person, only the person's canonical name
and the free text of the transcription. So no check can compare records with each other.

## Decisions (agreed with the maintainer, 2026-12-13)

- Store what each record says about each participant in a new optional `recorded` object on the
  event participant.
- Disagreement is normal in old registers. The check warns and lists. It never blocks a write.
- First version compares: given name and surname, birth surname, birth year implied by an age,
  parents' names (through the parents' own `recorded` names), and place of origin with house
  number.

## Data: `participant.recorded`

```json
{"person_id": "I12", "role": "mother", "age_text": "30",
 "recorded": {"given": "Agnes", "surname": "Bramwell", "birth_surname": "Brumwell",
              "origin": "Lower Ashby", "origin_place_id": "pl_lower_ashby", "house": "6"}}
```

- Every key is optional. Values are written as the scan has them, in the record's own spelling
  and case forms. Unclear letters use the transcription's bracket notation (`Br[u/a]mwell`).
- `age_text` stays where it is. The implied birth year comes from it and the event date.
- The SQLite projection gets a table `participant_recorded(event_id, person_id, role, key,
  value, source_file)` so checks and `person show` can query it.
- `record apply`, `person add-participant` and batch steps accept `recorded`. Unknown keys are a
  validation error.

## Comparison rules

Names (given, surname, birth surname) are compared after normalisation:

1. casefold, strip diacritics and the bracket notation (`Br[u/a]mwell` gives both readings);
2. the adapter folds known spelling pairs (cz: w→v, y→i, ü→i/u, ie→i, ph→f, th→t, doubled
   letters single) and strips grammatical endings (cz: -ová/-owá/-ové/-owy, -á/-ý, -in/-ina;
   Latin and German case endings of given names, e.g. -um, -i, -is, -en);
3. given names also go through the languages' `given_name_groups` (Joannes = Johann = Jan). A
   group that shares a form with a group of an earlier language joins its class, so French Jean
   and Latin Joannis join Czech Jan when both languages are enabled. A form two groups of one
   language share (Czech `jana`, of Jan and of Jana) links nothing. `fr.json` holds French given
   names with their Latin case forms and old spellings (Jehan, Estienne, Isabeau); a masculine and
   a feminine Latin form sit in separate groups (Franciscus with François, Franciscam with
   Françoise), so a Latin form never joins the other sex's French name. A word not listed in a
   group finds its class by its spelling, or by a name key that only one class has: Johannes and
   Johanna share `johan`, so an unlisted `Johannam` gets no class rather than the masculine one.

The adapter's `name_folding` works on one folded word at a time. `replace_patterns` (regexes) and
`replace` pairs fold spellings: in cz the old orthography (g for j, w for v, y for j before a
consonant, j for í away from vowels, rz for ř, au for ou, cz for č, -ij for -i) and German
spellings of Czech names (sch, tsch, tz); in fr cq for q (Jaques, Jacques) and, in given names
only, o for eau (Isabeau, Izabeo) and s for a z between vowels (Roze, Rose). Surnames keep eau: a
surname written with eau and its variant with eu (`Marteaume`, `Marteume`) meet only by similarity,
which the fold would break. A pattern may name the kinds of word it applies to, as `key_patterns`
do. Then the case endings per kind of word
(`surname_endings`, `given_endings`, `place_endings`): one is stripped when at least 3 letters
remain, so short names stay apart (`Malinová` stays apart from `Malá`).
`key_patterns` work on the finished key, for the kinds of word they name: in cz a mobile e drops
from names (`Vozel`/`Vozla`, `Pušek`/`Pušková`) and a final d sounds t (`Klod`/`Klodt`).
`alternative_words` (`recte`, `neb`, `vel`) split one form into two readings, as `A/B` outside
brackets does. In a given name, `A (B)` is two readings when every word of B is a known given
name (`Andreas (Ondřej)`); any other text in parentheses in a name is a note and drops out
(`Anna (Witwe)`, `Bramwell (Inwohner)`), since a note two forms share says nothing about the
name. A name written only in parentheses is read as it stands. A place keeps its parentheses,
which name a district. `filler_words` (`snad` "perhaps", `st.` "senior") are no part of a name.
`particles` (fr: de, du, des, la, le, les, d', l') that start a surname also give a reading joined
to the next word (`de la Haye` = `Delahaye`, `d'Orly` = `Dorly`).
A word broken by a hyphen before a small letter (`Bram-wellová`) is joined, unless both halves of a
given name are known given names (`marie-anne` in a lowercase transcription), and a word repeated in
one form (`Bramwell Bramwel`) counts once.

A word written with a trailing `.`, `:` or `…` is partial and matches any word it begins (`M.
Anna` = `Maria Anna`, `Jan Nepom:` = `Jan Nepomuk`, `Brun[…]` = `Brunner`); one with a leading
`…` matches any word it ends; it needs 3 letters (`…a` is no reading). A form with a partial word joins the one group it fits and never
links two groups. One that fits several (`A.` with Anna and Antonia) counts for none, so it cannot
make a majority. Given names compare their words in any order (`Maria Anna` = `Anna Maria`), and
a group whose names all fit inside the names of one other group joins it (`Anna` and `Johann`
join `Anna Maria` and `Johann Nep.`); a group that fits inside several stays apart. Neither a
partial form nor a joined group changes a conflict's digest.

The profile's given name is read without notes in parentheses and without a last word that is
one of the person's surnames (profile or recorded), since some workspaces store the full name
there. When the profile has no given name and its surname is a known given name that none of
the person's records gives as a surname, the given name is in the wrong field: it is not
compared as a surname and stands in as the given name. A filled profile given name keeps the surname,
so `Josef Martin` against a recorded `Martinec` is still flagged.

Two forms belong to one **group** when their normalised stems are equal, or their similarity
ratio is ≥ 0.8 for stems of 5 letters or more. A person's name is **inconsistent** when the
recorded forms make 3 or more groups, or 2 groups with one record each (no majority). The
canonical name and `name_variants` count as forms too, so a record that contradicts the profile
and every other record is caught.

Birth year: each age gives a year range (age in years: event year − age − 1 … event year − age;
months and weeks narrow it). Ranges are compared with the person's birth or baptism date and with
each other. A conflict is a gap of more than 2 years (5 when the person was over 60 at the event,
since old ages were often guessed).

Origin: compared by `origin_place_id` when both forms have one, otherwise by normalised
`origin` text. House numbers are compared only within the same place. Origin and house are
inconsistent under the same group rule as names, and only when a reading comes back: some
group has a record dated strictly between the first and last record of another group (A, B, A).
A person born in one village who later lives in another, or whose house was renumbered, has
readings that change once and stay; that is a life history, not records that disagree. A
window of N years was the other option, but it flags exactly the records around a move, which
is the noise this rule removes. A person's residence moving over time is not a
conflict: only `origin` (where they came from or were born) is compared, not the event address.

Parents' names need no extra field: a parent appearing in a child's record is a participant there
(`father`, `mother` or `mentioned`), so the name rule on the parent's own forms covers it.

## Where findings show up

- **Reasoner rule** `cross_record_conflict` with severity `info`, one finding per person and
  kind (`name`, `birth_surname`, `birth_year`, `origin`). The message lists each form with its
  record id. `info` never blocks `check_changes`.
- **At write time**: `record apply`, `record reading` and the batch print a warning when the
  written record adds a form that matches no other form of that person, naming the person, the
  new form, the other forms and their record ids (the same channel as the stale-copy warning).
- **Audit section** `consistency` (`audit --section consistency`) lists every inconsistent person,
  family members first by Kekulé number, so a workspace can hand the scans to readers.
- `person show` prints the recorded forms per record under the name.

The website shows none of these findings, or any other check finding. Rule ids and record ids mean
nothing to a family reader. A disputed fact still carries its badge.

## Accepting a finding

After the scans are checked, a reviewer can accept a disagreement that is real (a woman called
by her stepfather's name in one record). `person accept-conflict <person_id> <kind> --reason
"..."` writes an entry to `exceptions.json` for `cross_record_conflict` and that person and kind.
The reasoner already skips findings with an exception. The exception lapses when a later write
adds a new group, so new evidence is checked again.

## Backfill

Existing participants have no `recorded`. The engine gives the tools; the workspace runs the
model:

- `consistency export [--persons kekule|all] OUT.jsonl` writes one line per record: the record's
  transcription and its participants with person id, role and canonical name.
- A text model fills `recorded` per participant from the transcription (workspace choice of
  model; no scans needed, since the transcription is the text).
- `consistency import IN.jsonl [--dry-run]` writes `recorded` through the normal validated path.
  It refuses a value whose normalised form does not occur in that record's `orig` or
  `translation`, so a model cannot invent a form. It reports how many participants got values and
  how many were refused.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| `recorded` on a participant | `record apply`, `person add-participant`, `consistency import` | `person show`, audit `consistency` | `person set-recorded <event_id> <person_id> JSON` (replaces the object) | `person set-recorded ... '{}'` | Removing the participant removes it too |
| Accepted conflict | `person accept-conflict` | audit `consistency --accepted` | re-run with a new `--reason` | `person accept-conflict --remove` | lapses on a new group |

## Out of scope

- Parent identity conflicts (two records name different people as a person's father). The
  existing relationship rules cover those.
- Correcting anything automatically. The check points at records; people read the scans.
- Sex, occupation and residence history.

## Done when

1. `uvx --from pytest pytest -q` passes, with new tests for: normalisation (Czech endings,
   w/v, bracket readings, Latin given-name endings), grouping (3 groups flagged; 2 groups 1:1
   flagged; 3 records vs 1 not flagged), birth-year ranges and the 2/5-year tolerance, origin by
   place id and by text, the write-time warning, `accept-conflict` and its lapse, and
   `consistency import` refusing a form missing from the text.
2. A made-up fixture person with forms "Bramwellová", "Bramwelová", "Brunnerová" in three
   records appears in `audit --section consistency` with all three record ids.
3. `record apply` of a bundle that adds a third group prints the warning and still writes.
4. `person show` lists recorded forms per record.
5. The genealogy-core skill and the CLI help describe `recorded`, the audit section, accept and
   the backfill commands.
