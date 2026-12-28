# Private researcher workspace implementation plan

**Goal** Give the researcher a whole-database dashboard, local FamilySearch status and a shared queue for the next session.

**Architecture** A loopback Python app serves its own static assets and bounded JSON reports from a private snapshot of the workspace SQLite projection. Store operational state separately. The family website has no dependency on the app.

**Stack** Python 3.9+, sqlite3, browser JavaScript and CSS. Follow the [approved design](../specs/2026-12-28-researcher-workspace-design.md) and its mock.

## Global constraints

Read the spec, including its Done when section. Write failing tests first, implement and commit each concern once focused tests pass. Use fictional data only. No external runtime dependencies, credentials, private paths, live services or changes to family workspaces. Use English for code and docs. Localize UI labels in English, Czech and French. The controller runs `uvx --from pytest pytest -q` on integration, with targeted tests during development.

| Wave | Tasks | Check |
|---|---|---|
| 1 | 1, 2, 3 in isolated worktrees, 4 in the controller checkout | Focused module tests and review, then integrated gate |
| 2 | 5 | Browser tests, privacy, measurements and final review |

### 1. SQLite analytics

Depends on: none

- [ ] Create `engine/core/desk_analytics.py` and `tests/test_desk_analytics.py`. Use `Analytics(con, root)` on an existing sqlite3.Row snapshot. Methods `members(scope)` returns a set of person IDs, `groups(scope, by)` returns a list of dicts with key, label and ids (set), `summary(ids)` returns counts and `page(ids, kind, value, offset, limit)` returns {total,rows}. Scope is a dict keyed by connection, lineage and branch with opaque string values from groups. Empty means everyone. Implement field counts, membership, ontology and other checks, repeated ancestors and line ends from the design. Run the full reasoner read-only once at snapshot construction.
- [ ] Test distinct groups, intersection, gaps, full vs partial checks and pagination. Measure construction, grouping, filtering, page time and bytes with at least 10,000 fictional profiles. Run `uvx --from pytest pytest -q tests/test_desk_analytics.py`.

### 2. Queue and assessment history

Depends on: none

- [ ] Create `engine/core/desk_queue.py` and `tests/test_desk_queue.py`. Provide `DeskQueue(root)`, `state()`, `assessments()` (dict by item ID), `change(action, payload)`. Share a private working file across linked worktrees. Provide revisions and transactional operations for the lifecycle in the spec. Assessment fields include item_id, status (ai, manual, waiting, exhausted or unknown), source, instruction, reason, references, actor, date, reopen, fingerprint. The caller supplies the current fingerprint and validates access. Never execute instructions.
- [ ] Test conflicts, two concurrent claimants, shared worktrees, undo, release and history with `uvx --from pytest pytest -q tests/test_desk_queue.py`.

### 3. Research and correspondence

Depends on: none

- [ ] Create `engine/core/desk_research.py` and `tests/test_desk_research.py`. Provide `Research(con, root, assessments)` accepting a sqlite3.Row snapshot, root string and assessment dict as above. Expose `items` keyed by question ID with id, title, status (ai, manual, waiting, unknown, exhausted, answered, closed), person_ids, fingerprint, instruction, source, actor and date. Provide `detail(item_id)` and `page(ids, kind, filters, offset, limit)` returning {total,rows} for questions, letters, activity, researchers and cases. ids is a set of person IDs or None for whole project. Apply conservative rules and show source evidence, logs, linked correspondence, exclusions and full question history.
- [ ] Test stale assessments, shared letters, unassigned items, missing evidence, corrections, closure and reopen with `uvx --from pytest pytest -q tests/test_desk_research.py`.

### 4. Local server and FamilySearch reports

Depends on: none

- [ ] Create `engine/core/desk_server.py`, `engine/core/desk_fs.py`, `tests/test_desk_server.py` and `tests/test_desk_fs.py`. Serve only fixed assets and JSON actions via authenticated loopback sessions. Test origin, host, session isolation and cache policy against a fake app. Summarize local FamilySearch evidence by selected person IDs and page eligible profiles. Test missing and invalid snapshots, duplicate IDs and living exclusions. Run `uvx --from pytest pytest -q tests/test_desk_server.py tests/test_desk_fs.py`.

### 5. Integrate and verify the workspace

Depends on: 1, 2, 3, 4

- [ ] Connect the snapshot reports, access checks, handoff and CLI through `engine/core/desk.py`, `engine/__main__.py`, `engine/core/reports.py` and `engine/skills/genealogy-core/SKILL.md`. Add localized assets in `engine/desk/` and package in `pyproject.toml`. Document launch, storage and recovery in `docs/research-tracking.md`. Test with `uvx --from pytest pytest -q tests/test_desk*.py` and `node --test engine/web/scripts/desk.mjs`.
- [ ] Exercise the acceptance checks against the approved mock, capture built.png, measure at scale, run the full gate and review. Verify family-site isolation and working tree cleanliness before push.
