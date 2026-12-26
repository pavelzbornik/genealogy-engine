# Manage genealogy data through the CLI

A researcher can correct a single fact without rebuilding its source bundle, inspect what depends on an entry and undo a mistake without losing unrelated evidence. Keep existing command names and file layouts readable. Each PR ships independently, in the order below.

## Write rules

Use the existing domain writers so interactive commands and batch steps share validation. A generic JSON editor would bypass graph checks. A full bundle remains useful for extraction but is too broad for routine corrections.

Read current canonical data under the workspace lock before changing it. Validate the proposed result before writing. Preserve omitted fields, reject unknown patch keys and use explicit null to remove optional fields on new patch commands. Keep existing registry null semantics and add an explicit unset option. Report changes by field and ID without copying private text into logs. Reject ambiguous IDs and invalid references. Use the existing sync and reasoner paths after writes.

Support JSON inspection by ID, including disputed and superseded claims. For destructive changes, provide a dry run that names affected IDs, files and blockers. Refuse referenced deletions by default. Keep existing explicit cascade options. Record reasons for destructive graph changes. No command in this series automatically cleans up existing workspaces.

## Lifecycle

Commands in a row share the group named in the first column unless qualified. Local workspace editors use these commands. The website gains no write access.

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Record | record apply | record show, report record | record update | record remove | Keep citation checks and explicit cascade |
| Registry entry | registry upsert | registry list, show | upsert, unset | registry remove | Block references for all four kinds. Merge duplicate places and addresses |
| Person | record apply, person add-participant | person show | existing person setters and merge | person remove | Block roots and referenced people |
| Event | record apply | event show | event update, supersede, merge | event remove | Preserve the source and reject dangling references |
| Relationship | relationship add, record apply | relationship show | update, retarget | relationship remove | Validate endpoints and graph |
| Relationship citation | relationship add-evidence | relationship show | replace one citation | relationship remove-evidence | Keep the last source |
| Surname names | surname names | surname show | surname names | surname names --clear, surname remove | Clearing restores lineage defaults |
| Surname origin | surname origin | surname show | surname origin | surname origin --clear, surname remove | Cite at least one source |
| Surname evidence | surname import kotik | surname show | repeat the import | surname clear-book, surname remove | Excerpts stay separate from editorial text |
| Surname figures | surname import fr-insee or cz-mvcr | surname show | repeat the import | surname clear-stats, surname remove | Only importers write figures |
| Merge | person merge, person rename-id, registry merge | merge list | merge undo | merge undo | The record stays, marked as undone |
| Search entry | log add | log show, report log | log fix | log cancel | Preserve all original lines and correction history |
| Participant | person add-participant | event show | role, age, recorded name and occupation setters | person remove-participant | Disambiguate multiple roles |
| Event citation | person add-evidence | event show | replace one citation | person remove-evidence | Keep the last source |
| Highlight | record boxes | record show | record boxes | record boxes --clear | Clear dependent crop annotations |
| Scan and preview | record media | record show | record media | record media --remove | Protect uncommitted originals and unrelated files |
| Exception | record apply, person accept-conflict | exception list, show | exception update | exception remove | Recheck affected rules and keep specialized conflict checks |
| Research item | research add | research item list, show | research item update | remove unused, archive and reopen used | Preserve requests and history |
| Research source | research source set | research source list, show | research source set | research source remove | Block references including historical events |
| Case | case new | case list, show, status | case update, archive, reopen | case remove | Only remove empty cases |
| Candidate | case candidate | case show | case candidate | remove unused, exclude used | Block attached records and tasks |
| Attachment | case record | case show | update attachment | detach | Keep the original record |
| Task | case task | case show, status | edit, done, reopen | remove | Preserve other task IDs |

## Delivery and acceptance by PR

1. **Record updates.** Add lifecycle tests with the first fix. Protect omitted review, cause, crop and other stored metadata during reapplication. Reject accidental loss before writing. Keep the existing explicit verification invalidation for re-extraction. Support a validated patch for core metadata and transcription, with dry run. Keep identity fixed. A volume change must move affected shards safely or refuse with named blockers. Test that changing only the summary preserves both reading fields and all linked data.
2. **Registry.** Inspect and list volumes, places, addresses and documents. Validate links, preview changes and support explicit field removal. Preserve unrelated nested metadata. Handle both document storage shapes. Test reference blockers, successful removal and address merges that retarget references without silently discarding conflicts.
3. **People and events.** Add independent removal, event inspection and supersession. Check canonical references including project settings, graph, research and exceptions. Test removal of an orphan and a mistaken event, refusals for linked entries and retention of the source record.
4. **Relationships.** Add standalone creation and inspection, field edits and individual citation operations. Test confidence changes, last-source protection, graph validation and preservation of a second citation.
5. **Search history.** Append corrections and cancellations by stable ID. Keep same-attempt grouping separate. Derive current entries consistently for SQLite, coverage, reports and search after incremental and full sync. Test that correcting a negative census search to limited restores the missing year and cancellation removes its contribution.
6. **Event details and media.** Support event kind, address, occupation and existing editable fields through the event group. Keep person commands compatible. Test participant occupation changes, clearing boxes, safe media removal and general exception management. Exercise failed and ambiguous edits without partial writes.
7. **Research.** Manage item metadata and sources, retain existing event and request semantics, and correct event examples in help. Test public text checks, archive and reopen, and blockers for used sources and items.
8. **Cases.** Show all notes, records, candidates, tasks and outcomes. Reject duplicate attachments per target and allow precise correction of existing duplicates. Test archive and reopen, detachment, task edits and stable IDs after deletion and creation.
9. **CLI contract.** Check the parser against the lifecycle table and require an explicit reason for unsupported actions on new creation paths. Add missing batch operations where rehearsal can reproduce writes safely. Document exclusions, improve help and test parity, including a rejected batch that leaves canonical files unchanged.

## Done when

- Each PR passes its numbered checks and the repository gate. Tests use fictional workspaces and verify persisted results, refusal paths and dry runs.
- Every lifecycle action above has CLI coverage. Existing invocations still work and the affected user guides describe the new commands.
- Each PR receives cross-family review on its final head. Complete the repository merge and rollout checks before starting the next PR. Stop for maintainer review on high merge risk or a rollback warning.
