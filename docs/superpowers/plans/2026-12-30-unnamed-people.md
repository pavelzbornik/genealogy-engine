# People whose names the records do not give

> For agentic workers, use superpowers:executing-plans for this plan.

**Goal** Keep a path through an unidentified relative, and distinguish missing names from evidence about how a child was born.

**Architecture** The existing JSON persons and events own the claims. Validate their citations on write, project them through SQLite, and resolve conflicts and visibility before formatting labels. The audit reads legacy names without editing them.

**Tech stack** Python, SQLite, Astro, Node and Playwright.

**Spec** [People whose names the records do not give](../specs/2026-12-30-unnamed-people-design.md)

## Global constraints

Follow the spec's lifecycle, intended UI and completion checks. Keep the existing IDs and both optional fields in `extra_json`. No automatic migration. Use fictional examples. For each task watch the named regression tests fail before changing behavior. Run the focused tests again, check the diff and commit each passing task. Use `uvx --from pytest pytest -q` for focused Python tests and `node --test` for web tests.

### 1. Capture and correct claims

Depends on: none

- [ ] In `engine/core/unnamed.py`, `writer.py`, `edits.py`, `batch.py`, `reports.py` and `engine/__main__.py`, implement the spec's JSON and CLI contract. Check citations against the resulting links. Retain the old URL and keep labels out of variants.
- [ ] Run `tests/test_unnamed_people.py` with `test_identity` for a connected father named later, `test_children` for distinct twins, stated age, evidence and clear, and `test_invalid_claims` for atomic refusals. Check `tests/test_person_set_name.py` and `tests/test_cli_contract_edits.py`.

### 2. Protect the evidence during graph edits

Depends on: 1

- [ ] In `engine/core/edits.py`, `writer.py`, `merge.py` and `unnamed.py`, guard principal, evidence and kind changes. Preserve compatible claims, preview cascade effects and reject incompatible merges.
- [ ] In `tests/test_unnamed_people.py`, `test_claim_removal` checks refusal, preview and cascade. `test_merge_claims` checks names, conflicts and citations. Run with `tests/test_event_merge.py` and `tests/test_bundle_keeps_evidence.py`.

### 3. Resolve evidence and audit existing data

Depends on: 2

- [ ] In `engine/core/unnamed.py`, `audit.py`, `reports.py` and `engine/database/derived.py`, group accepted claims by principal. Preserve restrictive visibility, overrides and dates. Flag conflicts and bounded legacy descriptions with review context.
- [ ] In `tests/test_unnamed_people.py`, `test_outcomes` checks rebuild parity, contradictory evidence and privacy. `test_audit_names` checks repeatable read-only warnings, main component and genuine names. Run with `tests/test_engine_audit.py`.

### 4. Keep names and descriptions separate outside the website

Depends on: 3

- [ ] Adapt `engine/core/import_gedcom.py`, `export_gedcom.py`, `book_model.py`, `couple_chart.py`, `branch_names.py` and other chart readers to the eligible claims. Keep nameless individuals and family references. Do not index generated strings.
- [ ] Run `tests/test_unnamed_readers.py` with `test_gedcom` for missing NAME and known surnames, `test_labels` for translations, charts, books and hidden records, plus `tests/test_engine_gedcom.py`.

### 5. Show the approved labels

Depends on: 3, 4

- [ ] In `engine/web/src/lib/database/`, `lib/personLabels.ts`, tree and search readers, `components/PersonProfile.astro`, `styles/global.css` and `i18n/`, separate eligible labels, dates and outcomes. Apply privacy before display. Distinguish repeated link names.
- [ ] Run `engine/web/scripts/unnamedPeople.test.mjs` for localized labels, twins and hidden evidence, and check a rendered fictional family against the approved desktop and phone examples. Save the built captures beside the mock.

### 6. Document and verify

Depends on: 1, 2, 3, 4, 5

- [ ] Update `docs/cli-records-and-events.md`, `docs/cli-reference.md` and `engine/skills/genealogy-core/identity.md` for commands, batch, audit and export limits. Check every spec example and life cycle against tests.
- [ ] Run `uvx --from pytest --with pytest-xdist pytest -q -n 4`. Under `engine/web`, run `npm ci`, `PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install chromium`, `npm test` and `npm run test:privacy`. Verify the committed head and review against all six completion checks.
