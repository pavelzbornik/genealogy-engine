# Family navigation and evidence implementation plan

Use superpowers:executing-plans for the [approved design](../specs/2026-12-30-desk-family-navigation-design.md). The researcher can choose a lineage, follow the evidence for a person and compare previous searches without opening each entry.

## Global constraints

Read the private SQLite snapshot through the existing desk session. Keep family visibility, task distances and manual decisions unchanged. For each task write and run a failing test, implement the behavior, run the focused checks and commit. Run Python checks with `uvx --from pytest pytest -q tests/test_desk*.py` and browser checks with `node --test engine/web/scripts/desk.mjs`.

### 1. Family navigation and root paths

Depends on: none

- [ ] In `tests/test_desk_tree.py` test lineage selection, ordering, aliases, overlapping groups, missing anchors and partially cited paths. Extend `engine/core/desk_tree.py`, `desk_paths.py` and `desk.py` to return a paged hierarchy with distinct counts that feeds all four tree views.

### 2. Event status and coverage

Depends on: 1

- [ ] Add `engine/core/desk_evidence.py` and `tests/test_desk_evidence.py`. Test principal and witness roles, direct and indirect sources, unknown applicability, conflicts and repeated events. Connect event summaries to the tree, person, tasks and quality reports in `engine/core/desk.py`. Verify one count per person and event type in branch coverage.

### 3. Source and search detail

Depends on: 2

- [ ] Use `engine/core/desk_evidence.py`, `desk.py`, `desk_research.py` and `desk_server.py` for distinct source pages, marks, on-demand media and person-specific history. In `tests/test_desk_evidence.py` and `tests/test_desk_server.py` verify role merging, negative coverage, separate mentions, localized inputs and authorized access to linked media only.

### 4. Family picker, graph and event controls

Depends on: 1, 2, 3

- [ ] Extend `engine/web/scripts/desk.mjs` to select a branch from the family list and check event states, coverage and graph selection. Update `engine/desk/tree.js`, `desk.js`, `desk.css` and `labels.js`. Reuse the same evidence controls across reports and locales.

### 5. Private profile

Depends on: 4

- [ ] In the same browser test and desk files, test the life timeline, relatives, source viewer, source highlighting, questions and history table. Check gestures, keyboard access, warning links and restored context. Keep diagnostics and original notes available on demand.

### 6. Verification and handoff

Depends on: 5

- [ ] Check the full journey with at least 10,000 fictional profiles in the browser test. Measure time and bytes and save the built screen beside the mock. Update `docs/research-tracking.md`.
- [ ] Run `uvx --from pytest --with pytest-xdist pytest -q -n 4`. In `engine/web` run `npm ci`, `PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install chromium`, `npm test` and `npm run test:privacy`.
- [ ] Verify the design checklist, review, push and open the PR. Follow the repository's merge and rollout rules.
