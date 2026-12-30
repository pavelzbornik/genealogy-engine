# Family explorer implementation plan

Use superpowers:executing-plans for the [approved design](../specs/2026-12-30-desk-family-explorer-design.md). The researcher can explore the full database, narrow it by branch and place, then follow a family without losing the selection.

## Global constraints

Read the private SQLite snapshot once per refresh. Use the existing desk session and POST API. Keep names and coordinates off public endpoints and out of URLs and logs. Apply the counting, household and citation rules in the design. Keep all views read-only. For each task write the failing test first, observe the failure, implement, run the named checks and commit.

### 1. Index family and geographic facts

Depends on: none

- [ ] Create `engine/core/desk_tree.py` and `tests/test_desk_tree.py`. Build a Tree from SQLite, desk analytics and cited paths. In `test_selection` assert distinct counts across overlapping branches and surname variants. In `test_places` check same-event roles, unknowns, unmapped towns and witness-only appearances. In `test_families` check separate households, partners and people with no parents.
- [ ] Run `uvx --from pytest pytest -q tests/test_desk_tree.py`.

### 2. Bounded reports and local graph

Depends on: 1

- [ ] In `engine/core/desk.py` and `engine/core/desk_tree.py` expose the tree report with filters, page offsets, selected person and household. In `tests/test_desk_tree.py` check both index axes, marker clusters, removed selections, repeated ancestors, cycles, wide sibling groups, separate leads, cited paths and open questions.
- [ ] Run `uvx --from pytest pytest -q tests/test_desk*.py`.

### 3. Shared selection and browsing

Depends on: 2

- [ ] Extend `engine/web/scripts/desk.mjs` to exercise Family groups, Branches, Places, Index and person search with the same filters, empty results and reset. In `engine/core/desk_server.py` serve the explorer module. Wire `engine/desk/desk.js`, `tree.js`, `labels.js` and `desk.css` to the reports. Use local map geometry and a matching list.
- [ ] Run `node --test engine/web/scripts/desk.mjs` from the repository root.

### 4. Graph and private profile

Depends on: 3

- [ ] Extend the same browser test and desk files for earlier and later generations, paging, Fit, pan, zoom and selecting relatives. Verify visible details, records, leads, profile return and restored viewport. Exercise keyboard and phone layouts in English, Czech and French.
- [ ] Run `node --test engine/web/scripts/desk.mjs`. Compare the rendered result to the approved mock. Save `docs/superpowers/specs/2026-12-30-desk-family-explorer/built.png`.

### 5. Scale and release

Depends on: 4

- [ ] Update `docs/research-tracking.md`. Record timings and response sizes with 10,000 fictional profiles. Check private requests stay local and verify the design's acceptance list.
- [ ] Run `uvx --from pytest --with pytest-xdist pytest -q -n 4`. In `engine/web` run `npm ci`, `npx playwright install chromium`, `npm test` and `npm run test:privacy`.
- [ ] Review, push and open the separate PR. Apply the repository merge rule, take fresh backups before rollout and verify each authorized private service read-only.
