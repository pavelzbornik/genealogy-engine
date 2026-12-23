# Derived family branches: implementation plan

Spec: `docs/superpowers/specs/2026-12-23-derived-branches-design.md` at 059ee02, approved on 23 December 2026.

## Global constraints

- Core code is Python 3.9 compatible and stdlib only. All people and places in code, tests and docs are invented.
- Test first: write the failing test, watch it fail, make it pass, run the touched test files, commit. One commit per task or smaller.
- Gate before the push: `uvx --from pytest pytest -q`; web: `node --test scripts/*.test.mjs` and `scripts/gate.mjs` in `engine/web`.
- Exact values of the drawing (time scale, spans, colours, sizes) come from the approved `mock.html`.
- The spec names two computed tables. A third, `branch_drawings`, stores the positions for the website, because the spec wants them computed once in Python.
- Execution: native, in this session, in order.

## Decisions the spec leaves open

- A row in `derived_branches` exists for every side branch of two or more people, every unlinked family of 15 or more, any unlinked family an entry names, and every entry whose founder sits deeper in a branch (`kind` `side`, `unlinked`, `part`). Everyone else on no branch is a member with `part` `twig` (a childless child of the line) or `rest`.
- The line follows the father when he bears the name, else the mother when she does. Adoptive links place a person but never extend the line.
- An entry whose founder is on the direct line, or bears another name, or is missing keeps its page and stored data. In-law entries are linked from the branch they married into. All others are linked in one plain sentence below the section, so no existing page loses its way in.
- On the website living people keep their year, because the page prints it. People and dates the source restricted sit at an estimate.
- The view box grows to hold every dot, so nothing is clipped however a family is shaped.

## Tasks

### 1. Derivation

`engine/core/branches.py`, `engine/core/book_model.py` (uses the shared surname rule), `tests/test_branches.py`. Depends on: none.

Interface: `load_inputs(con) -> Inputs`; `derive(inputs, exclude=(), hide_year=()) -> Dict[str, LineageBranches]`; `LineageBranches` has `line`, `members` (`id, parent, part, branch, prob, year, estimated`), `branches`, `shown`, `problems`; `surname_forms(line, surnames, root)`, `is_bearer(person, forms)`.

Tests: everyone placed exactly once and the parts add up; both parents bear the name (line link, then father, then lower ID); a cycle ends and is reported; married names do not count; a probable trunk link makes the branches above it probable and leaves those below certain; estimated years follow parent, child, median; a lone child is a twig; a group with two earliest ancestors; excluded people take their descendants along; the 12-generation branch is complete.

### 2. Entries, tables and checks

`engine/core/branches.py`, `engine/core/db.py`, `engine/core/reports.py`, `engine/core/audit.py`, `engine/core/edits.py`, `engine/__main__.py`, tests `test_branches.py`, `test_branch_tables.py`. Depends on: 1.

Tables: `derived_branches`, `derived_branch_members`. They are rebuilt in the sync transaction when a graph, project, branches or surnames file changes.

Tests: nearest founder wins; a deeper founder becomes a `part`; stored counts are ignored; automatic name and stable slug; a slug never collides with an entry; a new child changes the tables without a change in `branches.json`; editing only `branches.json` or `surnames.json` rebuilds them; each problem type is listed by `report branches`; `audit` gives one warning with the count and no error; a derived slug is a valid branch for audit and edits.

### 3. Layout

`engine/core/branch_layout.py`, `engine/core/db.py` (`branch_drawings`), `tests/test_branch_layout.py`. Depends on: 2.

Interface: `layout_tree(lineage, width, height, dot, r0) -> Drawing`, `layout_family(...)`, `layout_clusters(...)`; `Drawing` has `box`, `rings`, `curves`, `dots`, each with its group key.

Tests: same input gives the same bytes; every dot and curve is inside the box, also for a long chain and a 600-person branch; no two people share a position; later birth means larger radius along the trunk; at most six coloured groups, the rest `small`; a restricted birth year does not change any position when the year changes.

### 4. Website section

`engine/web/src/components/BranchTree.astro`, `BranchSection.astro`, `src/lib/lineages.ts`, `src/lib/branchTree.ts`, `scripts/branchTree.test.mjs`. Depends on: 3.

Tests: view model totals; links for each small branch; no section below the threshold; old database returns no tree and the old section renders; texts in three languages.

### 5. Branch pages and lists

`src/lib/lineages.ts`, `src/lib/views.ts`, `src/pages/lineage/[slug]/[branch].astro`, `src/pages/lineages.astro`, `scripts/smoke-ssr.mjs`, tests as in 4. Depends on: 4.

Tests: a page exists for each derived row; 12 generations are drawn and the page count equals the button's; entries keep their URL; an automatic slug redirects once an entry names the branch; in-law entries are linked from their branch.

### 6. Printed chart

`engine/core/branch_chart.py`, `engine/core/charts.py`, `engine/__main__.py`, `tests/test_branch_chart.py`. Depends on: 3.

Tests: poster and page keep the type floors and the safe area; probable links are dashed; unknown lineage gives `unsupported` and exit code 2; unused options are rejected; the shared chart has no withheld name, date, dot or count and says so.

### 7. Book page

`engine/core/book_model.py`, `engine/core/export_book.py`, `tests/test_book_branches.py`. Depends on: 3.

Tests: lineage and surname books contain the page with targets that exist; the family book shows it for the primary lineage and the river for others; branch books and lineages below the threshold are unchanged; withheld people are not counted in either edition.

### 8. Names, paper sizes and living people

Files: `engine/core/branch_names.py`, `engine/core/branch_chart.py`, `engine/core/branches.py`, `engine/core/branch_layout.py`, `engine/core/book_branches.py`, `engine/core/charts.py`, `engine/__main__.py`, `engine/web/src/lib/branchTree.ts`, `engine/web/src/components/BranchTree.astro`, `tests/test_branch_names.py`.

Depends on: 4, 6, 7.

Tests: names stand apart from dots, curves and each other on every layout and never outside the sheet; the list has everyone; A0 prints death years and birthplaces, A4 does not; living people are named only on request and never on a shared sheet; other kinds refuse the option and the A sizes; the website draws stored names and still renders data without them.

### 9. Docs and the outcome check

`docs/couple-chart.md`, `docs/book-export.md`, `docs/surnames.md`, `docs/workspaces.md`, spec folder `built.png`. Depends on: 4 to 8.

Every `Done when` item is run and quoted; the built section is compared with the mock at 1040, 390 and 360 px.
