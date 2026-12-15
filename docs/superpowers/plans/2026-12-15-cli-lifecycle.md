# CLI lifecycle implementation plan

Use superpowers:executing-plans for each slice. Each numbered task ships in its own PR.

**Goal** — Let researchers inspect, correct and remove their entries through the CLI while preserving linked evidence.

**Architecture** — Route argparse commands and batch operations through shared domain writers. Keep JSON and JSONL authoritative and refresh SQLite from them. Use the existing workspace lock and reasoner.

**Tech stack** — Python, argparse, SQLite and pytest.

**Spec** — [CLI lifecycle](../specs/2026-12-15-cli-lifecycle-design.md)

## Global constraints

Apply the spec's write rules, lifecycle table and numbered acceptance checks. Each task includes its command registrations in `engine/__main__.py`, examples in `README.md` and affected guides under `engine/skills/`. Use invented data. Start with a failing test and run `uvx --from pytest pytest -q tests/<module>.py` against each named test file before and after the change. Commit each verified behavior. Run `uvx --from pytest pytest -q` on the final head. Follow AGENTS.md for review, merge and rollout. Start each subsequent branch from the deployed main commit.

## Sequential PRs

### 1. Preserve record metadata

Depends on: none

- [ ] In `tests/test_record_apply_checks.py`, add `test_reapply_protects_review_metadata` and cover omitted cause, crop and custom metadata. In `engine/core/writer.py`, reject destructive omissions before persistence. Preserve the verification rules for re-extraction and relocation.
- [ ] In `tests/test_record_lifecycle.py`, add `test_record_show_update_roundtrip` and `test_record_patch_refusals`. Implement record show and update in `engine/core/edits.py` using writer validation. Compare summary-only changes with the original canonical record, graph and synchronized view. Exercise nullable fields, transcription, unknown keys, ambiguous IDs, unsafe volume moves, invalid edits and dry runs.

### 2. Manage registry entries

Depends on: 1

- [ ] In `tests/test_registry_lifecycle.py` exercise `test_registry_roundtrip` for all kinds, both document shapes, nested patches, unset, bad references and blocked deletion. Extend `engine/core/edits.py` and reuse checks from `engine/core/place_merge.py`.
- [ ] Add `test_address_merge_retargets_events` including conflicts and preview. Verify only the chosen duplicate disappears and the event remains linked after sync.

### 3. Remove mistaken people and events

Depends on: 2

- [ ] In `tests/test_remove.py` add `test_person_remove_blocks_references` and `test_event_remove_preserves_source`. Extend `engine/core/edits.py` and `engine/core/reports.py` for reference scans, removal, event inspection and supersession. Test orphan cleanup, root protection and inspection after supersession.

### 4. Manage relationships and evidence

Depends on: 3

- [ ] Extend `tests/test_relationship_edit.py` with `test_relationship_roundtrip` and `test_relationship_citation_isolation`. Use `engine/core/edits.py` and `engine/core/writer.py` for standalone creation, show, updates and targeted citation changes. Reject invalid graph changes and last-source removal before writes.

### 5. Correct search history

Depends on: 4

- [ ] Add `test_log_fix_restores_missing_census` to `tests/test_coverage_census.py`. In `engine/core/writer.py`, `engine/core/db.py`, `engine/core/history.py`, `engine/core/reports.py` and `engine/core/coverage.py` support log show, fix and cancel. Check original bytes, same-attempt grouping, cancellation and equal results across incremental and full sync.

### 6. Correct event details, media and exceptions

Depends on: 5

- [ ] Add `test_event_patch_preserves_participants` and `test_participant_occupation_by_role` to `tests/test_event_lifecycle.py`. Extend `engine/core/edits.py` for the event command group, aliases and address, kind and occupation validation.
- [ ] Add `test_clear_boxes_and_remove_media` and `test_exception_roundtrip` to `tests/test_record_lifecycle.py`. Reuse record removal safeguards and `engine/adapters/common/crop.py` paths. Check uncommitted file protection, crop annotation clearing, exception inspection, rule rechecks and failed updates.

### 7. Maintain research items and sources

Depends on: 6

- [ ] Add `test_research_item_archive_reopen` and `test_source_history_blocks_removal` in `tests/test_engine_research.py`. Extend `engine/core/research.py` with item and source commands. Test public text constraints, unused removal and event help examples against accepted kinds.

### 8. Manage cases and their contents

Depends on: 7

- [ ] In `tests/test_cases.py` add `test_case_lifecycle`, `test_detach_legacy_duplicate` and `test_task_ids_after_removal`. Extend `engine/core/cases.py` to inspect and edit cases and candidates, archive and reopen cases, correct attachments and manage tasks. Check blocked removals, stable identifiers and current layer after reopening.

### 9. Enforce lifecycle and batch coverage

Depends on: 8

- [ ] Add `test_creation_paths_have_lifecycle` to `tests/test_cli_lifecycle.py`. Compare actual parser routes with the spec, including existing invites, research requests and corrections. Fail on unclassified creation commands and missing operations. Check help descriptions.
- [ ] Extend `engine/core/batch.py` and `tests/test_batch.py` with `test_batch_cli_parity` and `test_rejected_lifecycle_batch_preserves_workspace`. Exercise shared validation, staged dependencies and failed rehearsal. Document each excluded operation and why it cannot be rehearsed safely.
