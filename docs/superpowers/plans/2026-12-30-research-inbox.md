# Build the private inbox and branch task list

## Global constraints

Implement the [approved design](../specs/2026-12-30-research-inbox-design.md) in the private SQLite desk and its existing browser client. Follow its Lifecycle, Storage and Done when sections. Use fictional fixtures. Keep existing session, visibility and agent rules. For each task write the failing test, observe it fail, implement, run the focused tests and commit. Run Python desk tests with `uvx --from pytest pytest -q tests/test_desk*.py`.

## 1. Order and label storage

Depends on: none

Add engine/core/desk_orders.py and tests/test_desk_orders.py. Test order lifecycle, exact amounts, validation, label and thread changes, independent revisions, concurrent edits, undo and worktree persistence using the private queue database path.

## 2. Documented connections and branch grouping

Depends on: none

Add engine/core/desk_paths.py and tests/test_desk_paths.py. Test stable shortest cited paths, confidence, missing links and root, direct and collateral paths, marriage, overlapping group counts, filtering and paging against the desk analytics snapshot.

## 3. Desk reports and writes

Depends on: 1, 2

Integrate in engine/core/desk.py and engine/core/desk_inbox.py. Exercise corrected threads, filters, profile and question links, order and queue context, paging, revision checks and conflicts in tests/test_desk.py.

## 4. Private interface

Depends on: 3

Update engine/desk/desk.js, desk.css and labels.js. Add journeys in engine/web/scripts/desk.mjs for the reading pane, register, editable forms, independent priority and branch disclosures. Run `node --test engine/web/scripts/desk.mjs`.

## 5. Verify the approved workflows

Depends on: 4

Extend engine/web/scripts/desk.mjs for scale, navigation and language checks. Compare with the mock and save built.png beside it. Update the desk documentation. Run `uvx --from pytest --with pytest-xdist pytest -q -n 4` and the browser suite. In engine/web run `npm ci`, `PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install chromium`, `npm test` and `npm run test:privacy`.
