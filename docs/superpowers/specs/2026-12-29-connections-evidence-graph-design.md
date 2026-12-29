# An evidence graph for Connections

An agent investigating a missing parent needs to know what the family already has, whose parents an act names and which record could settle a disagreement. Extend [Connections](2026-12-28-connections-design.md) with three read-only queries. Keep the nine existing queries and report output compatible.

## A case to get right

Ada Fern's baptism names her father Bram Pool. In the clause about Bram, the clerk calls him the son of Leon Pool and Iris Reed. Bram has no parents in the tree. His daughter's baptism should surface when the agent asks about Bram. It must never suggest Leon as Ada's father.

Two profiles called Leon Pool could fit the clause. One died in childhood. The other has a plausible age and a dated residence in the same village. Show both candidates and the conflict. Suggest checking Bram's marriage for his parents' names. Leave the choice to the researcher. All examples are fictional.

## Agent workflow

```sh
engine connections gaps --json
engine connections gaps --person bram --json
engine connections gaps --record fern_42 --json
engine connections explain ada bram --json
engine connections compare bram --candidate leon_a --candidate leon_b --role father --json
```

Use the existing CLI dispatcher and `engine.core.connections.query(con, mode, ids, **options)`. The Python equivalents take `[]` for gaps, two IDs for explain and one subject ID for compare. Pass the CLI options in snake case, including `candidate=["leon_a", "leon_b"]`. All IDs are exact. Reject mixed scopes, duplicate or unavailable candidates, unsupported options and invalid pages before printing a report. Retain the Connections diagnostics and exit codes.

Reuse the JSON envelope, English text output, sync behavior and caller-owned read transaction. Use the existing page defaults of 20 groups, maximum 100. Show five observations per group and allow `--evidence KEY` to page through the rest. Recheck each key against the current filtered request, including the candidate set and role. Include the query, stable ordering, counts, reasons, source locations and suggested commands as argument lists. Empty searches succeed. A CLI example belongs in each command's help.

## What the graph represents

Build a typed graph in memory from the synchronized SQLite projection. Extend the existing [index](../../../engine/core/connection_index.py) so all three queries share eligibility, identity and citations. Keep it local to the query. A second database would require separate synchronization, restrictions and correction handling. A phrase search alone could miss the path from Ada's baptism through Bram to Bram's missing parents.

| Entity or edge | Meaning |
| --- | --- |
| Person, event, record, place, address, organization | Use the eligible canonical ID and type. Never join two people by name. |
| Participation | A person served a specific role in one event. Carry the event date and its precision. |
| Citation | A record supports an event or relationship. Carry its own ID, kind and confidence. The recorded event can differ from the act that mentions it. |
| Accepted relationship | Keep the relationship ID, direction, role, status and eligible citations. An uncited step stays uncited. |
| Mention | A source field, original character range and language rule identify a passage. Keep it separate from a person, even if a spelling matches. |
| Hypothesis | A subject, proposed role or identity and candidate with supporting and conflicting observations. It exists only for this query. |

Index observations by person, event and record. Index eligible names by normalized full form and explicit variants with eligible provenance. Limit comparisons to the relevant names, participants and user-supplied candidates. Never enumerate all pairs of people or all simple paths. Recompute from the current snapshot after a correction. No new stored research objects, migrations, tree edits, archive calls, model calls or background jobs.

## Find missing evidence

`gaps` searches the eligible workspace. Limit it to one person or one record with the mutually exclusive filters. A person search includes records where the person is a parent, bride, groom or spouse as well as their own vital events. A record search stays inside the act. Return separate findings for each subject and unresolved parent role. When the wording leaves the role open, use `parent` and preserve that uncertainty.

1. Check accepted births and baptisms with a single principal and an explicit father or mother. Compare each role with accepted parent links. A matching link clears the gap. A different accepted parent, an explicit unnamed-parent mark or conflicting evidence calls for review. Keep adoption separate. Identify a birth inferred from a later marriage or death by showing both the event kind and the citing record kind.
2. Check eligible transcriptions and translations in birth, baptism, marriage, death and burial acts for parent clauses about adults. Include the parents of a child in a baptism. Match the named adult within the same clause, using the participant's recorded forms and eligible variants. A marriage can have separate clauses for both spouses. Keep ambiguous speakers and namesakes unresolved. A phrase about a witness cannot supply the principal's parents.
3. Start with Czech, French, Italian, German, Latin and English cues. Test forms such as `syn`, `dcera`, `fils de`, `fille du`, `figlio di`, `figlia di`, `Sohn des`, `Tochter der`, `filius`, `filia`, `son of` and `daughter of`. Use the source language where known. French `dite` marks an alias. Folding Czech `dítě` cannot turn that alias into a parent claim. Preserve original offsets through accent folding and line breaks. Return only a record pointer for an uncertain reading.
4. Suggest candidate IDs only when the name in the clause maps to eligible people. Keep competing matches and flag spelling differences. If a parent is absent from the tree, the source pointer remains useful. Never expose a newly extracted name in output. Keep an unresolved mention attached to its record if the adult is ambiguous. Never label the nearest person a parent on proximity alone.
5. Use an eligible person's notes only as pointers. Recognize an exact eligible record ID, an explicit house number with one matching address at a known place, or an explicitly labeled death date. Suggest an address query or a death record check. An ambiguous house number, unrelated date or restricted event produces no hint. A record-only search excludes person notes. Never use a note as proof or reproduce it.

Each finding distinguishes an explicit participant, a clause, or a pointer. Give the event and record IDs, role, source field and span when applicable, confidence, reasons and next queries. Count a transcription and its translation as one act. Group repeated citations by record and flag known copies when provenance identifies them. Do not equate distinct record IDs with independent confirmation.

Put checks of a named adult with a missing parent and clear structured gaps ahead of unassigned mentions. Within a tier prefer an already linked other parent or a proposed couple with other documented children. Separate conflicts and uncertain identities from straightforward omissions. Keep isolated families discoverable. Use the number of people a link could connect only to break ties, then stable IDs. Explain the ranking without a probability.

## Explain a path

`explain A B` shows the shortest accepted family path and the best supported accepted path when they differ. Reuse the current shortest path. For the second path maximize the weakest step, then minimize hops and break ties by person and relationship IDs. Use the engine's confidence order and put uncited links last. Show the weakest steps, the source of each step and records shared by several steps. A repeated citation cannot make the path stronger.

For disconnected people, follow at most two cited social events through a witness or godparent as in `between`, including direct appearances. Keep the observed roles, family steps and distinct records. Shared addresses, occupations or places may supply context only. Avoid walking every neighboring family. If neither route exists, report an empty result. Never label a social path as proven kinship.

## Compare hypotheses

`compare PERSON --candidate A --candidate B` compares identities by default. Allow two to ten distinct candidates. With `--role father` or `--role mother`, compare proposed parents of PERSON instead. Keep supplied alternatives visible even when one conflicts with the evidence.

Use eligible names and variants, known parents, qualified birth and death intervals, locality, dated household observations and recorded occupations. Compare occupations locally and output only agreement or disagreement. Distinguish a missing fact from a contradiction. Respect the engine's date tolerances. Show an incompatible lifespan or explicitly rejected relationship as a conflict. Only use decisions with exact endpoint IDs in the synchronized projection. Never infer residence from visiting an address. Never confuse two villages with the same house number. A same-name sibling remains an alternative until evidence distinguishes them.

Return each candidate's support, conflicts, unknowns, evidence and most useful next check. Favor a check that distinguishes the alternatives, such as a burial before a namesake's marriage or a marriage naming both parents. Prefer a local cited act, then a targeted record type, place and time window when supported. Check eligible search history for earlier attempts and gaps. Do not describe a partial search as exhausted. Suppress explicitly rejected links in discovery. Respect existing exclusions when they identify both endpoints unambiguously. Never map a saved case label to a person by guessing.

## Privacy and corrections

Apply [Connections restrictions](../../../engine/core/restricted.py) before extracting, comparing, traversing or counting. Exclude living people regardless of website settings, missing computed rows, unreadable restrictions and ineligible evidence. Reject a text field containing a hidden identity using the engine's existing spelling checks. Skip restricted events, private records, blanked content and unsafe notes. Exclude hidden endpoints from hints, counts and path selection. Return only eligible structured fields and pointers. No raw excerpts, contact details, titles, scans or free-form notes in text, JSON or errors.

Read the previous acts through existing private reports. Use the existing research and case commands for decisions. No automatic changes follow a suggestion. The first release reads existing explicit decisions and does not add another decision store.

## Done when

1. All three commands have help, examples and text and JSON tests. Python results match JSON on a read-only connection. Scope, pagination, stale keys, errors, empty results and `--no-sync` work as in Connections. The nine earlier modes and default reports pass their existing tests.
2. A child's baptism reveals the father's parents in a clause about the father. Separate spouse clauses, an unrelated witness, a French alias, a missing profile, an ambiguous namesake and all six languages have fictional fixtures. Source ranges use zero-based, end-exclusive Unicode character offsets in the original field, including line breaks. An eligible note containing a house with a known place or a labeled death date suggests a check without adding a family link.
3. Tests cover a missing participant link, conflicting and rejected parents, an unnamed parent, adoption, a later source describing a birth, duplicate citations and translations. Event confidence alone never establishes parentage.
4. Cycles terminate. The best supported path can be longer than the shortest path. An uncited shortcut, a shared citation, two unrelated families with one common witness and a visitor at a house give the stated explanations.
5. Two same-name candidates can share parents and remain unresolved. A dated burial distinguishes them. A contradicted candidate stays visible in explicit comparison. The suggested check respects existing coverage and points to a source or a bounded search.
6. Privacy tests cover both web settings, hidden people in text and structured roles, variants, private and shared sources, restricted years and unavailable keys. A correction followed by sync removes the obsolete finding. No command changes canonical data.
7. Replay fictional discovery and false-lead cases with the decisive act withheld, then add it and check what changes. Measure the number of records examined on a large synthetic family. Candidate selection and traversal must avoid an all-pairs search. The full repository gate passes.
