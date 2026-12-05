# Removing records and volumes

Users create records with `engine record apply` and volumes with `engine registry upsert volumes`, but the engine has no way to remove either. The family-sources spec (`2026-12-05-family-sources-and-handoff-design.md`, Lifecycle) left this as a follow-up. This change adds `engine record remove <id>` and `engine registry remove volumes <id>`.

Git is the undo for both, but only for what was committed: `git restore` or `git revert` brings back a record whose shard was committed. A record applied and removed in the same session is gone, so run `--dry-run` first.

## What points at a record

| Referrer | Where it lives | Default | With `--cascade` |
|---|---|---|---|
| Event evidence | `evidence[].record_id` in `data/events/**` | blocks | An event whose only evidence is this record is removed. Otherwise the evidence entry is removed and the event stays. |
| Relationship evidence | `evidence[].record_id` in `data/relationships/*` | blocks | Same rule as events. |
| Person link | `data/legacy_record_links.json` | blocks | Rows for this record are removed. |
| Name variant | `name_variants[].record_id` in `data/persons/*` | blocks | `record_id` is dropped from the variant. The name stays. |
| Exception | `record_id` in `data/exceptions.json` | blocks | Exceptions with this `record_id` are removed. |
| Exception on a removed event | `entity_ids` in `data/exceptions.json` naming an event that `--cascade` removes | blocks | The exception is removed, since its event is gone. Exceptions on detached events stay. |
| Branch | `extra.record_ids` in `data/branches.json` | blocks | The id is removed from `extra.record_ids`. The branch stays, and removing its last id leaves `record_ids: []`, so the branch page falls back to the records of its members. |
| Research log | `record_ids` in `data/log/*.jsonl` | never blocks | Old entries stay as they are (the log is append-only). |
| Stories and person notes | links to `/<record_prefix>/<id>` | never blocks | Listed as warnings. `audit --section links` reports them too. |
| Scans | `zdroje/<id>.jpg`, `vyrezy/<id>.jpg` | deleted if committed | deleted if committed |

`person_records` is derived in SQLite from evidence and links, so it follows the canonical files on the next sync and needs no handling of its own.

## `engine record remove <id> [--cascade] [--keep-media] [--reason TEXT] [--dry-run]`

1. Find the record in `data/records/*.json`. An unknown id exits 2 with `Unknown record: <id>`.
2. Collect the referrers in the table. If any blocking referrer exists and `--cascade` is not set, exit 2 and print each one by kind and id, for example `event ev_123 cites it (its only evidence)`, followed by `Rerun with --cascade to remove or detach them (add --dry-run to see the plan first).` Nothing is written.
3. Build the changed files in memory and run `check_changes` (the reasoner dry run that `person correct-event` uses). A new hard violation stops the removal and writes nothing.
4. Write the changes under `workspace_lock`: the record leaves its volume shard, and the cascade edits land in their shards. A shard left empty (`{}`) is deleted rather than kept as an empty file. Shards stay sorted JSON, so the Git diff shows only the removed keys.
5. Delete `zdroje/<id>.jpg` and `vyrezy/<id>.jpg` unless `--keep-media` is set. Media are named by record id, so a leftover scan would attach itself to a later record that reuses the id. A scan is deleted only when Git tracks it and its committed copy matches (`git ls-files --error-unmatch`, `git diff --quiet HEAD`). Any other scan, including every scan in a workspace that is not a Git repository, stays and gets a warning, because nothing could restore it. The log entry is appended before the scans are deleted, and a scan that fails to delete becomes a warning.
6. Append one entry to the research log (`data/log/<YYYY-MM>.jsonl`): `kind: "removal"`, `record_ids: [<id>]`, `volume_id`, and `text: "Removed record <id>."` followed by `--reason` when given. The record's title and text never go into the log, because a family record's text is private.
7. Sync (with the reasoner, as `correct-event` does) and print JSON: `id`, `volume_id`, `removed_events`, `detached_events`, `removed_relationships`, `detached_relationships`, `removed_links`, `cleared_name_variants`, `removed_exceptions` (exceptions citing the record, then exceptions on removed events), `detached_branches`, `deleted_media`, `log_id`, `orphaned_persons` (people left with no events and no relationships; they are listed, never deleted) and `warnings`.

`--dry-run` runs steps 1 to 3, prints the same JSON with `"dry_run": true` and writes nothing, the way `person merge --dry-run` works.

## `engine registry remove volumes <id> [--reason TEXT] [--dry-run]`

1. An unknown id exits 2 with `Unknown volume: <id>`.
2. The removal blocks, exiting 2 and naming what is left, when:
   - the volume still has records (the count and the first ten ids, with `Remove them first with record remove.`),
   - an event has this `volume_id`,
   - a place jurisdiction lists the volume in `volume_ids`.

   Log entries that name the volume are history and don't block. There is no `--cascade` for volumes, so a whole register is never removed by one command.
3. Remove the key from `data/volumes.json`, delete `data/records/<volume>.json` if it is still there and empty, append a log entry (`kind: "removal"`, `volume_id`, `text: "Removed volume <id>."` plus the reason), sync, and print JSON with `id` and `log_id`.

`registry remove` accepts only `volumes` for now. Places, addresses and documents keep their current gap (see Out of scope).

## SQLite, private texts and search

Sync already reloads a changed file by deleting every row whose `source_file` is that file, including `private_record_texts` and `search_fts`, and handles a deleted file the same way. A removed record therefore leaves `records`, `private_record_texts`, `search_fts`, `event_evidence` and `person_records` on the next sync without new sync code. Tests check this for a record in a private family volume.

## Git-friendly files

- Removal rewrites JSON shards with the existing `write_json_atomic` (sorted keys, LF). The `genealogy-json` merge driver merges a removed key against an unchanged side, and reports a conflict when the other side changed the removed record.
- `data/log/*.jsonl` only gets an appended row, which the `genealogy-jsonl` driver accepts.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Record | `record apply` | `report record` | `record apply` again, `record boxes`, `record media` | `record remove` (this change) | Blocks while events, relationships, links, name variants, exceptions or branches point at it; `--cascade` removes or detaches them. Persons are never deleted. Undo is Git, for what was committed. |
| Volume | `registry upsert volumes` | `report volume` | `registry upsert volumes` again | `registry remove volumes` (this change) | Blocks while it has records, events or place jurisdictions. No cascade. |
| Event | `record apply` | `report person` | `person correct-event` | only through `record remove --cascade` | A standalone `event remove` is out of scope. |
| Person | `record apply` (`new_persons`) | `report person` | `person ...` commands | `person merge` only | Not changed here. `record remove` lists people it leaves without events. |

## Skills and docs

- `genealogy-core`: a short "Removing a record or volume" entry next to `record apply` and `registry upsert`, covering block versus `--cascade`, `--dry-run` first, and that scans go too.
- README: one line each for the two commands.
- The family-sources spec's Lifecycle table points to this spec.

## Out of scope

- `batch` ops for removal.
- Removing places, addresses, documents, persons or single events.
- Web changes: record pages come from SQLite, so a removed record's page disappears on the next build.

## Done when

- `record remove` on a record that nothing cites removes it from its shard, deletes both scans, appends a `removal` log entry and, after sync, leaves no row for it in `records`, `private_record_texts` or `search_fts` (test, including a private family record whose text was in `private_record_texts`).
- `record remove` on a cited record exits 2, names every referrer kind from the table, and leaves all files byte-identical (test).
- `record remove --cascade` removes a sole-evidence event, detaches a record from a multi-evidence event, removes its legacy link and exception, clears the name variant's `record_id`, and reports a person left without events in `orphaned_persons` (test).
- `--dry-run` prints the plan and changes no file; `--keep-media` keeps both scans; a scan that is not committed stays, with a warning (tests).
- Removing the last record of a volume deletes the empty shard file (test).
- `registry remove volumes` blocks on a volume with a record, an event or a jurisdiction and names them; on an empty volume it removes the entry and appends a log entry (tests).
- Old log entries are byte-identical after any removal (test).
- `uvx --from pytest pytest -q` passes. No web code changes, so `npm test` is not needed.

## Build

Write the failing test first, then the code. Commit after each task with a Conventional Commits message. English only.

1. **Record remove.** `remove_record(root, record_id, cascade=False, keep_media=False, reason=None, dry_run=False, db_path=None)` in `engine/core/edits.py`, and `record remove` in `engine/__main__.py`. Tests in `tests/test_remove.py`.
2. **Volume remove.** `remove_volume(root, volume_id, reason=None, dry_run=False, db_path=None)` in `engine/core/edits.py`, and `registry remove volumes`. Tests in `tests/test_remove.py`.
3. **Docs.** `genealogy-core` skill, README, and the family-sources spec's Lifecycle row.
