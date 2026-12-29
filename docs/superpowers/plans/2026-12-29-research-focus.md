# Research status and private profiles implementation plan

Use Superpowers executing-plans in this worktree. Follow the [approved design](../specs/2026-12-29-research-focus-design.md). The existing SQLite snapshot supplies private reports. The separate queue history stores decisions and priorities. The desk uses its existing JavaScript, CSS and localized labels.

## Global constraints

Follow the design's Lifecycle and Reliability and scale sections. For each task add a failing test, observe the failure, implement the behavior, rerun focused checks and commit. Use fictional data only. Keep the public site and the access policy unchanged.

## 1. Research status

Depends on: none

- [ ] In `tests/test_desk_research.py`, `tests/test_desk_analytics.py` and `tests/test_desk.py`, test mixed activity dates, scoped steps and overdue work, partial rules and invalid output.
- [ ] In `engine/core/desk_research.py`, `engine/core/desk_analytics.py` and `engine/core/desk.py`, index current progress and return matching totals and paged results. Preserve evidence provenance and distinguish unknown counts.

## 2. Person lookup and evidence

Depends on: 1

- [ ] Exercise scoped search, profile links, related people, evidence and unavailable family pages in `tests/test_desk.py` and `tests/test_desk_analytics.py`.
- [ ] Add profile queries in `engine/core/desk.py` and `engine/core/desk_analytics.py`. Use the same snapshot for names, evidence, issues, questions and sync coverage. Restrict outgoing links to the configured site.

## 3. Researcher decisions

Depends on: 1

- [ ] In `tests/test_desk.py` and `tests/test_desk_queue.py`, verify assessment replacement and withdrawal, priority-only edits, conflicting revisions and evidence changes. Verify adding, editing, reordering, undo and claim eligibility.
- [ ] Extend `engine/core/desk_queue.py` and `engine/core/desk.py` to save a decision and priority atomically. Reuse the private history and existing access checks. Keep queue addition explicit.

## 4. Browser workflow

Depends on: 1, 2, 3

- [ ] Extend `engine/web/scripts/desk.mjs` to exercise the approved paths with 10,000 people. Measure response sizes and timings. Test nested Back, filters, decision changes and separate queue actions.
- [ ] Implement the mock in `engine/desk/desk.js`, `engine/desk/desk.css` and `engine/desk/labels.js`. Check the first result on phones, keyboard focus, locale changes, missing data and expired sessions. Update desk documentation in `README.md`. Capture `docs/superpowers/specs/2026-12-29-research-focus/built.png`.

## Verification

Run `uvx --from pytest pytest -q tests/test_desk*.py`, `node --test engine/web/scripts/desk.mjs` and `uvx --from pytest --with pytest-xdist pytest -q -n 4`. Check the design's Done when list against the results. Review the final change and merge risk before opening the PR. Follow the repository's rollout rules and verify both private installations without changing research data.
