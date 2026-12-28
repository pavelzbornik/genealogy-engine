# Connections for research agents

When a line stalls, an agent needs to know which other family to check and which act to read next. Connections follows people through cited events in the local workspace. The agent can start with a person, a record or a wider search, then follow one lead at a time. Every result explains what the records establish and what remains open.

This is a CLI and Python feature. It adds no dashboard, graph editor, external service, graph database or new stored research objects. It never merges people, writes relationships, creates tasks, contacts anyone or searches the web. All examples are fictional.

## A search from start to finish

Ada Fern's baptism names Cora Pool as godmother. Cora appears only once in that role. A search for recurring godparents can miss her. An accepted mother-child link connects Cora to Bram Pool. Iris Lark was godmother at both baptisms.

```sh
engine connections person ada --json
engine connections between ada bram --json
engine report record fern_42 --json
engine report record brook_17 --json
engine connections witness iris --json
```

The agent can copy this suggested note after checking the acts.

> Cora Pool was godmother at Ada Fern's baptism in Fernford on 2 June 1880 (fern_42). Bram Pool's baptism in Brookmere on 4 April 1883 names Cora as his mother (brook_17). Iris Lark was godmother at both baptisms. Check whether Ada's parents and Cora were related.

The note goes to standard output. The agent decides whether to use the existing research workflow to save it. A relationship supported only by an accepted tree link must say so. Never attribute it to an act unless that act supports it.

## Command contract

Use one command group, `engine connections`. The examples use the workspace shorthand for `genealogy-engine`. Accept exact canonical IDs. Resolve names with the existing search and person reports first. Branches need both slugs because a branch slug is local to a lineage.

| Invocation | Scope and result |
| --- | --- |
| `person PERSON` | Start with the person's eligible connected family. Return one lead per other family, including the actual participants and their connection to the starting person. |
| `record RECORD` | Start only with participants in accepted events citing this act. Group by participant and show their roles here and where they recur in other cited events. Include a witness's own family when known. Do not silently expand every participant's entire family. |
| `witness PERSON` | Show this exact person's appearances as witness or godparent, grouped by the families of the subjects. Include frequent witnesses. A person who never served in either role gives an empty result. |
| `between PERSON_A PERSON_B` | Compare the two connected families directly, including frequent witnesses. Show the evidence even if the pair fell below a discovery page limit. If both people are in one family, return `already_connected` and a shortest accepted family path. |
| `branch LINEAGE BRANCH` | Start only with eligible members of the named branch, including its named subdivisions. A subdivision starts at its own founder. Find leads outside the members' connected families. Flag a target containing an eligible member of the lineage's direct line. |
| `house ADDRESS` | Show a chronology of cited events at this exact address, grouped by family. Identify explicit residence and census roles separately from other appearances at that address. |
| `place PLACE` | Show the families and cited events at this exact place, with address IDs where known. Do not include surrounding places, parishes or similarly named villages. |
| `organization ORGANIZATION` | Show cited events linked to the organization, grouped by family. Preserve the subject's event role and the recorded organization role separately. |
| `scan` | Find leads between disconnected families across the workspace, including pairs outside the root's tree. Return each unordered pair once with two representative person IDs for `between`. |

All modes support `--json`, `--no-sync`, `--limit N` and `--offset N`. Text defaults to English. Both formats show 20 groups by default, with a maximum page size of 100. Offset starts at zero. Each page states the exact total after filtering, the returned count and the next offset or null. The default CLI sync refreshes the projection as other reports do. `--no-sync` reads the existing projection. Neither path writes canonical data.

### Following a lead

- In `person`, `branch` and `scan`, count distinct eligible subject families for each witness or godparent across the workspace. Initially set aside people who appear with more than three families. This default controls the amount to read. It says nothing about the strength of the evidence. Return the first five relevant names under `frequent` with their IDs, family counts and the total number set aside. `--frequent-only` pages that list. Repeat `--expand PERSON` to include specific people in discovery. An explicit `witness`, `record` or `between` query always includes frequent participants.
- `house`, `place` and `organization` accept inclusive `--from-year` and `--to-year` bounds, together or separately. Match overlapping event intervals using the engine's date precision and preserve the original qualification. Without bounds, put undated events last. With bounds, omit undated events and report how many eligible events lacked dates. Never infer continuous occupancy between events.
- For a large group, return its first five distinct cited appearances with the total and an opaque group key. Repeat the same query with `--evidence GROUP` to page through that group's appearances using the same limit and offset. A group key addresses an eligible group in the current query, never a permission to see an otherwise excluded row. Revalidate it against the current scope. After changes, rerun discovery before continuing a multi-page search.
- No matching evidence is a successful empty result. Distinguish no leads from all leads being folded under frequent witnesses. Unknown or unavailable anchors share the same generic error. Invalid combinations, out-of-range arguments, reversed years and unavailable anchors exit 2 with a diagnostic on stderr and no partial report. Do not suggest hidden names or echo private inputs.

## What counts as a connection

**Family membership.** Build undirected groups from accepted `parent_child` and `couple` links between eligible people. Preserve direction, role and relationship ID when explaining a step, including adoptive links. Visit each person once even in a cycle. An isolated person forms a group of one. Use the lexicographically smallest eligible person ID as a reproducible representative within the snapshot. A family can span many surnames. It need not coincide with a named branch or a household.

**Direct appearance.** A member of one family appears as a witness or godparent in an accepted, cited event of a person in another family. Find this in both directions. The witness's own group needs at least one family link to count as a second family. A lone witness can still connect two subject families.

**Shared appearance.** The same witness or godparent ID occurs with subjects from two groups in distinct events supported by distinct records. Require both distinctions. One act cited twice or two citations for one event cannot establish recurrence. Subject roles follow the engine's event rules, including a principal, bride or groom and spouses in couple events. A person merely mentioned, an officiant or a fellow witness is not a subject. Keep the actual role on each occurrence.

**Local context.** The three location and organization queries list observations. An exact shared address, place or organization can suggest a further search. It never creates a family link, joins two groups or increases the witness count. A child's baptism at an address cannot establish where the godparent lived. Assign an organization role only to the event's subject when unambiguous. Never infer membership from a witness role, the organization's seat, a similar name or an occupation string. Preserve dated observations even when different families used the same house decades apart.

**Identity and evidence.** Join on IDs only. Never merge by spelling, normalized name or surname. Deduplicate identical appearances by subject, participant, role, event and record. Keep distinct citations and their confidence values. Copies of an act may survive under separate IDs, so the count of citations never represents independent corroboration. Missing citations, rejected, disputed and superseded events cannot produce a lead. Keep the existing recurring-name audit for unresolved names and transcription-only clues.

**Order.** Rank family leads by distinct connecting people, descending. Break ties by the pair of representative IDs. Mark equal counts as ties. The ordering is a reading order, never a kinship probability. Sort participant and context groups by first eligible dated appearance, then ID. Sort appearances by date, event, record, subject, participant and role, with unknown dates last. Sort frequent witnesses by ascending family count then ID. When there are several shortest paths, visit neighbours in person ID order, then relationship ID order.

## Privacy before traversal

Use the existing [restriction rules](../../../engine/core/restricted.py) with an explicit exclusion set for living people regardless of `show_on_web`. Exclude missing computed rows and unreadable restrictions. Remove excluded people before building groups, paths, branch membership, counts, rankings and notes. A hidden parent must never join two visible groups. Resolve branches using eligible people and accepted links, honoring restricted event years. A branch whose founder is unavailable cannot be queried through a stored slug to bypass the filter.

Omit restricted events, records marked private, records in private volumes, blanked records, records tied to excluded participants and restricted organizations. Apply the same exclusions to relationship citations. Keep accepted family structure between eligible people, but mark a step without eligible citations as uncited. Never reproduce free text, scans, contact details, private titles or hidden identifiers as part of the output. Use only eligible structured fields to compose notes. A generic message must cover excluded, missing and out-of-scope detail keys alike.

The engine can misclassify undated people. These reports remain private working material. They confer no permission to publish, fetch archive pages or contact a relative. The existing `report record` command has its own private working scope. Connections never embeds its raw output.

## Python and agent interfaces

Expose `engine.core.connections.query(con, mode, ids, **options)` as the Python entry point. The caller supplies a synchronized SQLite connection with the engine's row factory. The function reads one consistent snapshot, takes positional IDs in CLI order and accepts the option names above in snake case. It returns JSON-compatible data, raises `ValueError` on invalid queries and never prints, syncs, commits or closes the caller's connection. CLI parsing and text rendering stay outside it. Use the standard library and existing SQLite projection.

Use one result shape for all modes.

- `schema_version` is 1. `mode` names the command. `scope` identifies the requested IDs and active filters. `status` is `ok`, `empty`, `frequent_only` or `already_connected`. Determine status before pagination. Use `frequent_only` when discovery found only folded leads.
- `page` gives the offset, limit, total, returned count and next offset for the requested list. `frequent` contains the separate witness summary. `warnings` includes missing dates and any incomplete evidence preview.
- Each entry in `groups` carries a key, kind, representative IDs, evidence count, appearances, suggested note and follow-up queries. Family leads also identify connecting people, the roles on each side, accepted relationship steps and their citations. Keep previews bounded to the people and steps needed for the displayed evidence. Say when a note covers only a selection.
- An appearance carries the subject and participant IDs, role, event ID and kind, qualified date, eligible location and organization IDs, record ID and evidence confidence. Use null for unknown optional values. Follow-up queries are argument lists, for example `["connections", "between", "ada", "bram", "--json"]`. Never execute text from a source.

Build an index of eligible appearances by participant and family. For `scan`, accumulate unordered family pairs from each participant's distinct groups after folding frequent participants. Include direct appearances as well as shared ones. Never compare every person to every other person. Keep the records for each side together under the connecting person. With 100 appearances on each side, one lead holds 200 appearances. Avoid constructing the 10,000 combinations. Expand a frequent witness in pages without retaining every pair's evidence in memory.

### Existing reports and skills

- Add an opt-in `--connections` to `report person`, `report record` and `report branches`. Append structured next queries for eligible exact matches, using the lineage and branch slugs for each eligible branch. Do not run broad searches implicitly. Existing output stays unchanged without the flag.
- With the same option, `report handoff` offers a bounded `connections scan` query and `report backlog` offers targeted person queries for eligible, explicitly identified people. Do not infer IDs from prose, create backlog items, alter priority totals or add tasks to the queue. The flag adds navigation only. Existing reports retain their own privacy policies.
- Update the [stalled-line guidance](../../../engine/skills/genealogy-core/stalled-lines.md) and [research guide](../../research-tracking.md). Teach agents to run `person` on a stalled line, `record` on a promising act, `witness` on a recurring participant and `between` before proposing a relationship. Use the three context queries to test dates and locations. Use `branch` or `scan` to begin without a known candidate. Check the original records and existing search log before recording any conclusion.
- Leave `case overlap` intact. It compares names and houses already attached to a saved identity case. Connections finds leads from the workspace before that case exists.

## Validation and limits

The feasibility experiment used 40 fictional searches. The intended family ranked alone in first place eight times. A limit of three families per witness gave 64 suggestions containing 24 intended families. Allowing five gave 96 suggestions containing 32. Showing everyone gave 360 suggestions containing all 40 because each village shared a sponsor. The cases justify selective expansion and explicit uncertainty. They cannot estimate accuracy on real families. Branch, context, workspace-wide and report integrations need their own tests.

## Done when

1. All nine commands have help, examples and tests for text, JSON, direct Python parity, missing anchors, empty results, bounded pages and deterministic ordering. Invalid input fails without leaking identifiers. The CLI respects `--no-sync`. The Python API works on a read-only connection.
2. The Ada example finds both Cora and Iris from either family, names both records and preserves their different roles. Starting at the act stays anchored there. A same-name stranger, duplicate citation, repeated act, unsupported event or disputed family link cannot supply the missing connection.
3. Comparing two members of one family gives a finite path even with cycles. Two lineages can reuse a branch slug. Subdivisions, detached branches, isolated people and a scan of two families outside the root tree all give the specified results.
4. A frequent witness can be expanded alone. Direct comparison still finds that witness. Scan returns each pair once. Grouped and explicit evidence agree on the synthetic cases. The 100-by-100 case returns 200 appearances through paging without constructing the cross product.
5. Tests distinguish two houses with the same number, two places with the same name, separate organizations, a visitor and a resident, non-overlapping dates, partial ranges and undated records. No contextual coincidence implies kinship.
6. Privacy tests cover living and restricted people in all roles, missing computed rows, private and shared records, restricted event kinds, sensitive organizations and both web visibility settings. Hidden data cannot change a visible path through an excluded person or appear in results, counts, hints, notes or errors.
7. A correction followed by sync removes an obsolete lead in Czech, French and Italian fixtures. The report integrations leave default outputs and stored data unchanged. The agent guidance and examples work in a fresh workspace. The full repository gate passes.
