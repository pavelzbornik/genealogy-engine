# People whose names the records do not give

A register identifies Thomas Reed's father as the son of a particular couple but gives no name for him. The family tree needs a path from Thomas to his grandparents. Give the father one ordinary person ID. Cite each parent link and record its confidence. When a later act names him, change his name in place. His children, parents, citations and profile links stay connected.

The same approach gives each child a place in the family, even when the only evidence is a burial entry. Whether a child received a name and whether the child was born alive are separate questions. All examples here are fictional.

## When to create a person

| What the evidence establishes | What to store |
|---|---|
| Nobody has researched a parent yet | Leave the slot open. |
| A source omits a parent and there is no person to link | Keep the existing [unnamed parent mark](2026-12-14-unnamed-parent-fan-design.md) on the child, with its citation and visibility rules. |
| A particular unnamed person connects relatives or took part in an event | Give that person an ID. Use the existing relationship and participant roles. |
| A record identifies two unnamed twins | Create two IDs and separate events with one principal each. Both events can cite the same record. |

Reuse an ID only when the evidence identifies the same person. Two missing fathers in the same parish do not establish a shared father. A matching label, surname, date or pair of parents cannot establish that two children are one person. Never create a partner or marriage to fill an empty slot. The existing conflict warning still applies when a linked parent and an unnamed parent mark occupy the same role.

## What goes in the record

Keep the canonical JSON and existing IDs. Sync already carries extra person and event fields into SQLite. Keep the two optional fields below in their respective `extra_json` objects. Rebuilding the database and syncing an edit must produce the same result.

### Name

Only enter the name parts the evidence supports. Do not copy a parent's surname by default. Keep register wording, including descriptions and abbreviations, in the transcription. Never put a generated label in `given_name`, `surname`, `full_name`, a variant or a recorded spelling.

```json
[
  {"id": "p_father", "sex": "M", "name_status": {"kind": "unknown"}},
  {"id": "p_daughter", "sex": "F", "surname": "Reed", "name_status": {"kind": "unknown"}},
  {"id": "p_son", "sex": "M", "surname": "Reed", "name_status": {"kind": "never_named", "record_id": "r_son"}}
]
```

- `unknown` means the given name is unknown. It also covers a person with no known name at all. The links or events carry the evidence for that person's existence. Absence of a given name alone says nothing about whether anyone bestowed one.
- `never_named` requires a record that explicitly says the person received no given name. The researcher makes this judgment. The engine verifies that the citation exists and concerns this person. A blank column, a missing baptism, a stillbirth or a short life cannot supply this fact.
- With either status, the given name must be empty. The full name can contain only the known surname. When a given name is known, use the existing name fields without a status. Leave ordinary partial names, uncertain spellings and legacy entries without a status unchanged.

### Birth and death

An event can carry `birth_outcome` for its principal. The value identifies the supporting record among that event's citations. Accept it on a birth, baptism, death or burial with one principal. A register may describe a stillbirth without recording a baptism or giving a birth date. Enter only the events it supports.

```json
{
  "id": "e_daughter_death",
  "kind": "death",
  "date": "1871-05-12",
  "participants": [{"person_id": "p_daughter", "role": "principal", "age_text": "two hours"}],
  "evidence": [{"record_id": "r_death", "confidence": "doc"}],
  "birth_outcome": {"kind": "live_birth", "record_id": "r_death"}
}
```

| Source wording | Name status | Birth outcome and events |
|---|---|---|
| "Daughter Reed died aged two hours" | `unknown` | `live_birth` on the death. Keep the stated age and its unit. |
| "Stillborn son Reed, given no name" | `never_named` with citation | `stillborn` on the event supported by that record. |
| "Mary Reed was stillborn" | No status | `stillborn`. Keep Mary as the given name. |
| "Child Reed buried in 1878" | `unknown` | Burial only. Leave the outcome absent. |

An absent outcome means undetermined. Never infer one from equal birth and death dates, a name, a register type or a phrase that leaves live birth uncertain. Do not create a death event to show a stillbirth. An accepted, uncontradicted stillbirth establishes that the principal is deceased. It supplies no separate death date and changes no parent's life dates. Preserve explicit living overrides and [publication restrictions](../../privacy-contracts.md).

Combine consistent accepted outcomes for the same principal. Disputed or superseded events do not establish an outcome. If accepted outcomes disagree, or a stillbirth conflicts with evidence of later life, flag the conflict and withhold the conclusion. Never use a conflict or a hidden outcome to relax privacy. An early death uses the existing death event and the principal's stated age. No age cutoff decides either name status or birth outcome.

## Corrections and review

Use the [existing editing commands](../../cli-records-and-events.md) and their shared batch operations. Accept the person fields in `record apply` under `new_persons` and in `person add-participant` under `new_person`. Both require an explicit status for new people with no name parts. Validate against the resulting bundle so a citation can refer to the incoming record. Reject invalid combinations before writing.

Extend `person set-name` with `--name-status unknown|never_named|clear` and `--record` for the required citation. Allow a single edit to clear a descriptive name, retain the surname and set the status. Never save the removed description as a variant. Adding a given name clears `unknown`. Replacing `never_named` with a name requires an explicit correction with `--name-status clear` in the same edit. Preserve the original source and report the previous values. Clearing a status alone cannot leave a person with no name parts.

Accept `birth_outcome` in `record apply` and `event update`. An omitted key preserves the existing value on re-extraction. An explicit `null` clears it. Refuse an edit that would move the claim to another principal or orphan its citation. Require the researcher to clear or correct the claim first. Record removal previews must list dependent claims. With `--cascade`, downgrade a dependent `never_named` to `unknown` and clear any dependent outcome on a surviving event.

A merge keeps known names over `unknown` and preserves compatible citations. Refuse conflicts such as a named person merged with a `never_named` person or two events with opposite outcomes. Require explicit reconciliation if a merge would discard the supporting citation. Keep existing aliases and redirects.

### Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Linked person | Record bundle or new participant | `person show`, family links and profile | `person set-name`, existing person edits and merge | `person remove` with reason and preview | References block removal. Keep an ID when a name becomes known. |
| Name status | Person creation or `person set-name` | `person show --json` and eligible reader labels | Replace the status or its citation | Clear on correction or identification | Visitors cannot edit. The record text stays intact. |
| Birth outcome | Record bundle or `event update` | `event show`, `person show --json` and eligible event details | Replace the value or citation | Set it to `null` | Existing event supersession preserves a previous reading. |

### Read-only audit

Extend `audit --section content` to list possible placeholder names even when a person has no variants. Check empty names, punctuation alone, conventional unknown markers, whole role or child descriptions, Latin forms such as `Anonymus` and `Anonyma`, and stillbirth descriptions in English, Czech and French. Match bounded phrases in name fields. A surname followed by an uncertainty mark, a real initial or a surname that contains a matching word is insufficient.

Show the person ID, reason, linked roles and available record or event IDs for review. Respect `--main-only`. Report malformed statuses, missing citations and conflicting outcomes separately. A valid unknown or never-named person needs no placeholder warning. Keep the existing fuller-variant check useful when a real name surfaces. The audit never rewrites data, merges people or infers whether a child lived. No workspace migration runs on upgrade.

## Intended UI

Approved low-tier Impeccable mock, Read mode. Family members should be able to follow a link, distinguish a known surname from an editorial description and tell what the source says about a child's life. Keep the current profile, family cards and timeline. The [HTML mock](2026-12-30-unnamed-people/mock.html) shows excerpts from two profiles. [Phone layout](2026-12-30-unnamed-people/mock-phone.png).

![A linked father whose name is unknown, the Reed children and a daughter's profile](2026-12-30-unnamed-people/mock.png)

- Use the usual heading or link for the recorded name. Beside it, set "Given name unknown" or "Never named" in smaller italic sans serif on a muted background. With no name parts, the status itself is the heading or underlined link. Use "Name unknown" for a wholly unknown name.
- Set the date on the next line with the outcome in italic serif, as in "1873 · Stillborn". Show "Died aged two hours" only with a supported age at death. A burial alone can say "Buried in 1878". Leave unsupported details out. Keep the normal styling for named people without these details.
- When a claim is missing, invalid or contested, show only the remaining supported facts. Keep review messages in the researcher's audit. The mock changes no forms or loading states.
- Give repeated links distinct accessible names using eligible status and date information. If siblings remain indistinguishable, use a local list position for navigation without claiming birth order. Allow labels to wrap on phones. Localize the wording in English, Czech and French.
- Apply visibility rules before choosing a label. Hidden people keep their existing treatment. Withhold an outcome, age or naming claim if its only source is hidden. Fall back to the neutral unknown wording when necessary. Never expose a private citation, note or internal ID as a substitute name.

## Other readers

Use the same distinctions in trees, charts, books, search results and exports. Keep eligible links and distinct people in the graph. Use a short localized description where space is tight. Keep short descriptions intact when a chart normally takes the first word of a name. The existing unnamed-parent wedge remains reserved for an absent parent.

Search and surname indexes may use the known surname. Exclude generated descriptions from name matching, duplicate suggestions, slug generation and name statistics. Keep ID lookup for researchers. An existing profile URL remains valid after identification.

In GEDCOM, keep each eligible individual and family reference. Export only known name parts and omit `NAME` for a completely nameless visible person. Keep current privacy masks. Import an individual with no name as `unknown` without using the cross-reference as a name. Preserve supported events and citations. Document the loss of engine-specific status and outcome metadata where standard export cannot carry it. Never fabricate a name or event to transport it.

## Done when

1. A fictional child reaches both grandparents through a nameless parent. Naming that parent keeps every ID, URL, relationship and citation. An omitted parent with only a mark creates no person.
2. The four source examples above and a pair of unnamed twins survive sync and a clean rebuild. Same-day dates alone yield no outcome. Only the principal of a supported stillbirth is treated as deceased on that evidence.
3. Creation, correction, clear, merge, citation removal and cascade tests cover each lifecycle row. Invalid CLI and batch writes leave the workspace unchanged. Conflicting evidence produces a review finding without a public conclusion.
4. The audit finds invented legacy examples with no variants, skips genuine names and uncertain spellings, and leaves canonical files unchanged on repeated runs.
5. Desktop and phone captures match the approved visual separation. Keyboard and screen reader checks distinguish repeated surnames. All three locales, private sources, living people, charts, books, name search and GEDCOM have regression tests.
6. CLI help, batch contracts and researcher guidance explain these cases. The full Python gate and both website gates in the [repository instructions](../../../AGENTS.md) pass, including the privacy tests.
