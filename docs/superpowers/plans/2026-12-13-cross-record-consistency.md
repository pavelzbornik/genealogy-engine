# Cross-record consistency: plan

Spec: `docs/superpowers/specs/2026-12-13-cross-record-consistency-design.md`.

## Global constraints

- Test first for each task: write the failing test in `tests/test_consistency.py` (or the named
  file), watch it fail, make it pass, commit (Conventional Commits).
- Gate: `uvx --from pytest pytest -q`. Tests use made-up people and places only.
- Findings use severity `info` and never block `check_changes`, `record apply` or the batch.
- Thresholds from the spec: similarity ratio ≥ 0.8 for stems of 5+ letters; flag at 3 groups, or
  2 groups of one record each; birth-year gap > 2 years, > 5 when the age is over 60.

## Interfaces

- `participant["recorded"]`: object with optional keys `given`, `surname`, `birth_surname`,
  `origin`, `origin_place_id`, `house` (strings). Any other key is a hard validation error
  `invalid_recorded`.
- SQLite: column `event_participants.recorded_json TEXT` (schema version bump). This replaces the
  spec's separate table: one JSON column keeps the loader and the bundle check in step and is
  read only from Python.
- `engine/core/consistency.py`: `name_groups(forms, kind, ont) -> list[list[form]]`,
  `person_conflicts(con, ont) -> list[Conflict]` where `Conflict` has `rule_id`, `person_id`,
  `forms` (value, record_id, year) and `digest`.
- Rule ids (info): `cross_record_name`, `cross_record_birth_surname`, `cross_record_birth_year`,
  `cross_record_origin`. The finding's entity ids are `[person_id, "forms:<digest>"]`, so an
  exception written for one set of groups stops matching when a new group appears (the spec's
  lapse rule) with no new exception schema.

## Tasks

1. **Data model.** Accept and validate `recorded` in `validate_record_bundle`, `person
   add-participant`; load it into `recorded_json` in `db.py` and the bundle's temp DB in
   `writer.py`; add `person set-recorded <event_id> <person_id> JSON` (`{}` clears).
   Files: `engine/core/writer.py`, `engine/core/edits.py`, `engine/core/db.py`,
   `engine/__main__.py`, `tests/test_consistency.py`. Depends on: none.
2. **Comparison module.** Normalisation (casefold, diacritics, bracket readings, adapter folding
   and endings), grouping, given-name equivalents, age to birth-year range, origin compare.
   Folding data lives in the adapter ontology (`cz/ontology.json` key `name_folding`).
   Files: `engine/core/consistency.py`, `engine/adapters/cz/ontology.json`,
   `engine/core/ontology.py`. Depends on: none.
3. **Reasoner rules.** Four info rules in `core.json`; reasoner calls `person_conflicts`;
   exceptions apply to info findings too. Files: `engine/core/reasoner.py`,
   `engine/ontology/core.json`. Depends on: 1, 2.
4. **Write-time warning** in `apply_record_bundle` for persons of the bundle whose new form
   starts a group of its own. Files: `engine/core/writer.py`. Depends on: 3.
5. **Audit and show.** `audit --section consistency` (Kekulé first, `--accepted` lists the
   accepted ones); `person show` prints recorded forms per record. Files: `engine/core/audit.py`,
   `engine/__main__.py`. Depends on: 3.
6. **Accept.** `person accept-conflict <person_id> <kind> --reason` and `--remove`, writing
   `exceptions.json` with the current digest. Files: `engine/core/edits.py`, `engine/__main__.py`.
   Depends on: 3.
7. **Backfill.** `consistency export OUT.jsonl [--persons kekule|all]` and `consistency import
   IN.jsonl [--dry-run]`, refusing values whose normalised form is not in the record's
   `orig`/`translation`. Files: `engine/core/consistency.py`, `engine/__main__.py`.
   Depends on: 1, 2.
8. **Docs.** genealogy-core skill and CLI help. Files: `engine/skills/**`, `engine/__main__.py`.
   Depends on: 4–7.

Execution: native, in order 1, 2, 3, 4, 5, 6, 7, 8 (tasks share `__main__.py` and `writer.py`).
