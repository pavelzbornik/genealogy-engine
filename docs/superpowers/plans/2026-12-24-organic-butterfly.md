# Organic chart variants: plan

Spec: [organic variants](../specs/2026-12-24-organic-butterfly-design.md). Execution: native, one PR.

## Global constraints

- Each task writes its failing tests first, then the code, then commits.
- The existing variants and `branch-tree` stay byte-identical to `main` (spec, "Done when" 2). The reference files are rendered from `main` before the first change and compared after tasks 1, 3 and 4.
- Everyone in tests and proofs is invented. Python 3.9 syntax, no new dependency.
- Gate: `uvx --from pytest pytest -q`.

## Tasks

1. **Shared pieces.** `branch_names.place` takes `reach` and `retry` (defaults: today's behaviour). `branch_chart` gets `nearest_spot` and `visible_runs`, used by `_Sheet`.
   Files: `engine/core/branch_names.py`, `engine/core/branch_chart.py`, `tests/test_branch_names.py`. Depends on: none.
   Tests: with `retry`, a name that fits only after its neighbour shrank is placed; without it, the result is as before.
2. **Layout.** `organic_layout.py`: `Node`, year estimates, sectors and radii for `wings`, `time` and `tree`, curves, arcs. No names, no database.
   Files: `engine/core/organic_layout.py`, `tests/test_organic_layout.py`. Depends on: none.
   Tests: no two branches cross, a parent is always further out than the child, everything stays in the area, a year before the child's does not break the order, an estimate comes from the neighbours.
3. **Butterfly and family bowtie.** `organic_chart.py`: people to nodes, texts, the sheet, the search, the report; wired into `charts.py`.
   Files: `engine/core/organic_chart.py`, `engine/core/charts.py`, `engine/core/wing_charts.py`, `tests/test_organic_chart.py`. Depends on: 1, 2.
   Tests: spec "Done when" 1, 3, 4, 6, 7, 8, 9.
4. **Couple chart.** The marriage in the centre, children by default, other marriages in the footer, no spread.
   Files: `engine/core/organic_chart.py`, `engine/core/charts.py`, `tests/test_organic_chart.py`. Depends on: 3.
5. **Depths and time.** The tree without gaps reaches the spec's table and stays under 30 seconds.
   Files: `tests/organic_fixture.py`, `tests/test_organic_chart.py`. Depends on: 4.
6. **Docs.** `docs/couple-chart.md`, the CLI help and a proof of each variant.
   Files: `docs/couple-chart.md`, `engine/__main__.py`, `docs/superpowers/specs/2026-12-24-organic-butterfly/`. Depends on: 4.
