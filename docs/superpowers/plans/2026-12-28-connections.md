# Connections implementation plan

**Goal** Give agents nine ways to investigate a lead without modifying family data.

**Architecture** Build one eligible SQLite snapshot and a family index. Select and page the evidence through one Python API. The CLI and opt-in report hints share its eligibility rules.

**Tech stack** Python 3.9+, SQLite, argparse and pytest. Use the existing projection and standard library.

**Spec** [Connections for research agents](../specs/2026-12-28-connections-design.md)

## Global constraints

Follow the spec's privacy rules before traversal. Implement each task here in dependency order. For each task add the named tests first, run the focused command and observe the failure, implement, rerun and commit. Run the full gate with `uvx --from pytest --with pytest-xdist pytest -q -n 4`. Check the spec's Done when section before review.

## 1. Eligible evidence and families

Depends on: none

- [x] In `tests/test_connection_index.py` test exclusions, accepted family paths, cycles, date and role preservation, citation filtering and deduplication. Use fictional fixtures shared by the following tasks.
- [x] Add `engine/core/connection_index.py` with snapshot loading and path lookup. Run `uvx --from pytest pytest -q tests/test_connection_index.py`.

## 2. Discovery and comparison

Depends on: 1

- [x] In `tests/test_connections.py` test the Ada case, both directions, detached branches, recurring names, independent events, folded witnesses, paging and large groups.
- [x] Implement person, between, branch and scan in `engine/core/connections.py` and `engine/core/connection_leads.py`. Run `uvx --from pytest pytest -q tests/test_connections.py`.

## 3. Records, participants and context

Depends on: 2

- [x] In `tests/test_connection_context.py` test scoped records, witness roles, inclusive intervals, visits, similarly named places and organization roles.
- [x] Add these five queries to `engine/core/connections.py`. Run `uvx --from pytest pytest -q tests/test_connection_context.py`.

## 4. CLI and report navigation

Depends on: 3

- [x] In `tests/test_connections_cli.py` test all modes in both formats against Python, invalid inputs, sync, report flags and default behavior.
- [x] Wire `engine/__main__.py`, `engine/core/connections_cli.py` and `engine/core/backlog.py`. Run `uvx --from pytest pytest -q tests/test_connections_cli.py tests/test_engine_reports.py tests/test_backlog.py`.

## 5. Agent workflow

Depends on: 4

- [x] In `tests/test_connections_workspace.py` verify corrections through a real workspace in all three adapter configurations. Check the installed agent guidance.
- [x] Update `engine/skills/genealogy-core/stalled-lines.md` and `docs/research-tracking.md`. Run `uvx --from pytest pytest -q tests/test_connections_workspace.py tests/test_docs_lint.py`.
