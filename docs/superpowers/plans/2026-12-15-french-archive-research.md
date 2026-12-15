# French research implementation plan

## Global constraints

Follow the approved French archive research design, including its lifecycle and acceptance checks. Use the existing workspace layout helper for both work and legacy pracovni. Keep tree queries read only. For each task run its new tests with `uvx --from pytest pytest -q tests/test_fr_research.py`, observe failure, implement and commit after the focused tests pass. All tasks share that file and the CLI.

## 1. Catalogue and coverage

Depends on: none

Add engine/adapters/fr/catalogue.py, the Isère inventory and research_cli.py. Register in engine/__main__.py and package via pyproject.toml. test_coverage checks municipal exceptions and unknown years. test_sources checks filters and test_explain preserves original text.

## 2. Research routes and heir comparison

Depends on: 1

Extend research_cli.py with routes.py and the directory. test_routes checks place and year limits and cited steps. test_heirs compares direct relatives read from the projection and checks conflicts, ties and new leads.

## 3. INSEE local index

Depends on: 1

Implement insee.py and extend research_cli.py. test_index checks input validation, overlapping files, status, replacement and removal. test_match checks birth evidence, ties and known deaths.

## 4. Distribution and acceptance

Depends on: 2, 3

Update README.md and engine/skills/archives-fr/SKILL.md. test_cli checks installed usage and errors. Build and install a wheel in a temporary environment and run outside the checkout. Run `uvx --from pytest pytest -q` and review the committed diff.
