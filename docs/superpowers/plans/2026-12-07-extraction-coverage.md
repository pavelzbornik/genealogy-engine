# Extraction coverage checks: plan

Spec: `docs/superpowers/specs/2026-12-07-extraction-coverage-design.md`.

## Global constraints

- Test first for every task: write the failing test, watch it fail, make it pass, commit (Conventional Commits).
- No new runtime dependency (spec, Done when). Python 3.9 syntax (`typing.List`, no `match`).
- Engine code and docs in English only. Fixture acts are made up; no real family names or places from the workspaces.
- Tests: `python -m pytest tests -q`. Targeted runs during a task, the full suite at the end.
- Exact values from the spec: languages `fr`, `cs`, `la`, `de`, `it`; adapter `languages`: `fr` → `["fr", "la"]`, `cz` → `["cs", "de", "la"]`, `it` → `["it", "la"]`; rule ids `age_not_extracted`, `occupation_not_extracted`; age units `year`, `month`, `week`, `day`; exception entity ids `[record_id, "<n> <unit>"]` and `[record_id, "<term>"]`; record field `extraction_verified: "YYYY-MM-DD"`.

## Interfaces

- `engine/core/numbers.py`: `parse_number(text) -> Optional[int]` takes digits or number words in any of the five languages (folded or not), 0 to 120. `parse_age(text, units) -> Optional[Tuple[int, str]]` returns the first `(number, unit)` in an `age_text`.
- `Ontology.languages() -> List[str]`, `Ontology.age_patterns() -> List[Tuple[Pattern, Dict[str, str]]]`, `Ontology.occupations() -> List[Tuple[str, List[str]]]` (stem, endings), `Ontology.formula_words() -> Set[str]` (folded). `role_cues()` also merges the cues of each enabled language.
- `engine/core/extraction_coverage.py`:
  - `Finding(check, text, field, start, end, value)` dataclass, `check` in `age`, `occupation`, `name`.
  - `Participant(names: List[str], age_text: str, occupation: str, role: str)`.
  - `coverage_findings(orig, translation, participants, ont, checks=("age", "occupation", "name"), occupation_details=(), extra_names=()) -> List[Finding]`.
  - `participants_from_bundle(bundle, persons) -> Tuple[List[Participant], List[str]]` (participants, occupation event details), with `persons` an id → person dict lookup that also covers `new_persons`.
  - `participants_from_db(con, record_id) -> Tuple[List[Participant], List[str]]`.

## Tasks

### 1. Number words and ages
Files: `engine/core/numbers.py`, `tests/test_numbers.py`. Depends on: none.
Tests cover the spec's seven examples plus digits, "vingt et un", "soixante-dix-neuf", "quatre-vingt-dix", "dreiundzwanzig", "viginti quinque", "trentatré", "padesát", and `parse_age("81 ans 10 mois")`, `parse_age("20 a 3 měsíce")`, `parse_age("3 jours")`.

### 2. Language files and ontology accessors
Files: `engine/ontology/coverage/{fr,cs,la,de,it}.json`, `engine/core/ontology.py`, `engine/adapters/{cz,fr,it}/ontology.json`, `pyproject.toml` package-data, `tests/test_coverage_lang.py`. Depends on: none.
Each file has `age_patterns`, `units`, `occupations`, `endings`, `formula_words`, `role_cues` (midwife cues in all five; Latin and German godparent and witness cues). Tests: each language's patterns find the age in a made-up act; `languages()` merges adapters; `role_cues()` includes Latin `patrin`.

### 3. Coverage inventories and findings
Files: `engine/core/extraction_coverage.py`, `tests/test_extraction_coverage.py`, `tests/fixtures/coverage/*.json`. Depends on: 1, 2.
Fixtures are made-up acts (French civil birth and death, French parish baptism, Czech tabular baptism, Latin baptism, German death, Italian birth) with a full bundle each. Tests: a full bundle gives no findings; dropping an age, an occupation or a participant gives the matching finding; a repeated heading age gives none; the name key matches Guilliaume/Guillaume, Bonet/Bonnet, Catharinae/Catharina; officiant covers "curé".

### 4. Warnings in record apply and the audit, with exceptions
Files: `engine/core/writer.py`, `engine/core/audit.py`, `tests/test_coverage_warnings.py`. Depends on: 3.
Same gate as `extraction_warnings`. Exceptions from `data/exceptions.json` and the bundle dismiss a `(rule_id, record_id, value)` pair.

### 5. `record coverage`
Files: `engine/__main__.py`, `engine/core/extraction_coverage.py`, `tests/test_coverage_cli.py`. Depends on: 3.
Exit codes 0, 1, 2 as in the spec; `--json`.

### 6. `record verify` and `extraction eval`
Files: `engine/core/coverage_eval.py`, `engine/core/edits.py`, `engine/__main__.py`, `tests/test_coverage_eval.py`. Depends on: 3.
Verify writes the field and a log row (`kind: "verification"`), `--clear` removes it, refuses non-complete records. Eval reads verified ids from the record shards and the rest from SQLite.

### 7. Docs and the real-data check
Files: `engine/skills/genealogy-core/SKILL.md`, `README.md`. Depends on: 4, 5, 6.
Run the spec's famille-bataillon checks on a copy in `/tmp` and keep the numbers for the PR.

Execution: in this session, task by task (7 tasks, the waves are too narrow for parallel worktrees).
