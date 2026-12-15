# Surname section: plan

Spec: [2026-12-15-lineage-surname-design.md](../specs/2026-12-15-lineage-surname-design.md).
Execution: native (`superpowers:executing-plans`), 6 tasks, one commit or more per task.

## Global constraints

- Test first for each behaviour, watch it fail, then make it pass. Commit when the focused tests pass.
  Gate: `uvx --from pytest pytest -q` and `cd engine/web && node --test scripts/*.test.mjs`.
- Public repo: fixtures and tests use an invented family (`Fontanel`, `Rybníček`) and made-up places and figures.
- Writes follow `upsert_registry` in `engine/core/edits.py`: `workspace_lock`, `check_changes(..., allow_soft=True)`,
  `--dry-run` returns the plan, otherwise `write_json_atomic` then `_sync_result`.
- `data/surnames.json` shape, provider rules and the rare state: spec "Data". The `stats` keys are exactly
  `provider, edition, unit, period, total, by_name, regions, pooled, decades, imported_at`.
- The engine keeps `dependencies = []`. `xlrd` is imported lazily inside the cz provider only.
- UI classes and colours: spec "UI". fr thresholds 150/100/50/30, cz 25/10/5/1; mix weights fr 1.0/0.75/0.5/0.3,
  cz 1.0/0.7/0.45/0.25, into paper `#fbf8f2`; empty fill `#efe9de`; one column below 720 px. No client script.

## Tasks

### 1. Geometry and the MV→ORP map

Depends on: none.
Files: `engine/web/scripts/build-surname-geo.py`, `engine/web/src/data/geo/fr-departements.json`,
`engine/web/src/data/geo/cz-orp.json`, `engine/adapters/cz/mvcr_orp_map.json`, `tests/test_surname_geo.py`.

- The script takes source GeoJSON paths (and `cisloc.xls` for the map) and downloads nothing. Output shape
  `{viewBox, attribution, regions: {code: {name, d}}}`; cz keys are RÚIAN ORP codes.
- `mvcr_orp_map.json`: `{mv_code: orp_code}`, Prague districts 3101–3122 → `19`, joined on name with an override table.
- Tests: projection of a tiny invented polygon gives the expected path; both committed files load, carry
  `attribution`, are under 60 KB, fr has 96 regions, cz has 206 and contains `19`.

### 2. Core model, CLI and sync

Depends on: none.
Files: `engine/core/surnames.py`, `engine/__main__.py`, `engine/core/storage.py`, `engine/core/db.py`,
`engine/core/write_checks.py`, `engine/core/audit.py`, `tests/test_surnames.py`.

Interfaces used by tasks 3–5:

```python
def load_surnames(root) -> dict
def set_names(root, line, names, *, clear=False, dry_run=False, db_path=None) -> dict
def set_origin(root, line, text=None, sources=(), *, clear=False, dry_run=False, db_path=None) -> dict
def write_stats(root, stats_by_line: dict, *, dry_run=False, db_path=None) -> dict   # used by imports
def clear_stats(root, line, *, dry_run=False, db_path=None) -> dict
def remove_entry(root, line, *, dry_run=False, db_path=None) -> dict
def lookup_names(root, line) -> list[str]   # entry names, else upper-cased lineage forms, else lineage name
```

- Unknown lineage slug: `ValueError`. Names stored upper-case.
- `CanonicalStore.surnames_path()`, listed in `iter_canonical_files` as kind `surnames`; `_kind_for_rel` maps it.
- Sync table per spec "Sync"; `_delete_for_file` lists it.
- Guard: `check_changes` rejects a change to `data/surnames.json` whose `stats` differ from disk unless the
  caller is `write_stats`/`clear_stats` (a keyword the guard checks), so hand edits through other paths fail.
- Audit finding `surname_unknown_lineage` for entries whose slug is not in `project.json` lineages.
- CLI: `surname show|names|origin|import|clear-stats|remove` plus `import` sub-providers; `--help` lists seven
  commands (`show, names, origin, import fr-insee, import cz-mvcr, clear-stats, remove`).
- Tests: each command, `--dry-run`, `--clear`, names default to forms, sync row, audit finding.

### 3. fr-insee provider

Depends on: 2.
Files: `engine/adapters/fr/insee_noms.py`, `engine/__main__.py`, `tests/test_surnames.py`.

- `compute_fr(dep_path, nat_path, names) -> stats`. Reads Latin-1, CRLF or LF, tab-separated.
- `XX` rows go to `pooled`; a name in the national file without départemental rows adds all its births to
  `pooled`. `total`/`decades` from the national file. Absent everywhere: rare (`total` 0).
- Tests on invented fixture text files.

### 4. cz-mvcr provider

Depends on: 2, 1 (needs `mvcr_orp_map.json`).
Files: `engine/adapters/cz/mvcr_names.py`, `engine/__main__.py`, `tests/test_surnames.py`.

- `compute_cz(obec_path, dnar_path, names, orp_map) -> stats`. Scans every sheet. Column `0` → `pooled`,
  `3000` and regional sums ignored, Prague districts into `19`. Decades from dnar, first ("before") column
  folded into the first decade.
- Readers take a row iterator so tests feed invented rows without xlrd; the xls reader is a thin wrapper.
- Missing xlrd: exit message `run with: uv run --with xlrd …`.

### 5. Web section

Depends on: 1, 2.
Files: `engine/web/src/lib/surname.ts`, `engine/web/src/lib/lineages.ts`, `engine/web/src/lib/db.ts` (if needed),
`engine/web/src/components/SurnameSection.astro`, `engine/web/src/pages/lineage/[slug].astro`,
`engine/web/src/i18n/{types,en,cs,fr}.ts`, `engine/web/scripts/surname.test.mjs`.

- `surname.ts`: pure helpers `surnameView(entry, lineCfg, geo)`, `classFor(provider, count)`, `mixColor(hex, w)`.
- The node test covers classes, colours and decade ordering from a fixture entry.
- Render the five states on a fixture workspace; save `built.png` beside `mock.png`.

### 6. Docs

Depends on: 2, 3, 4.
Files: `engine/skills/genealogy-web/SKILL.md`, `engine/skills/archives-fr/SKILL.md`,
`engine/skills/archives-cz/SKILL.md`, `README.md`.
