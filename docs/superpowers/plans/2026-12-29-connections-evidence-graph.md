# Connections evidence graph implementation plan

**Goal** Give agents three read-only queries for missing parents, paths and competing identities. Follow the [approved design](../specs/2026-12-29-connections-evidence-graph-design.md).

**Architecture** Extend the filtered SQLite index for each request. Use Python standard library collections for traversal, clause matching and comparison. Keep the existing snapshot, pagination and diagnostics. No stored objects or UI change.

Use executing-plans in order. For each task write the named pytest cases first, run the focused command to see the failure, implement the behavior, rerun until green and commit the files together. Run focused commands with `uvx --from pytest pytest -q` followed by the listed paths.

## 1. Explain paths and page observations

Depends on: none

- [ ] In `tests/test_connection_graph.py`, check shortest and strongest routes through a cycle, repeated citations, direct and shared witnesses, disconnected people and evidence pages.
- [ ] Extend `engine/core/connection_index.py` and `engine/core/connections.py`. Add `engine/core/connection_graph.py` for indexed participants, citations, bounded breadth-first searches and social routes.
- [ ] Run `tests/test_connection_graph.py tests/test_connections.py`.

## 2. Find missing links and note pointers

Depends on: 1

- [ ] In `tests/test_connection_gaps.py`, test accepted, rejected, adoptive and unnamed parents, duplicate acts, scope and safe pointers.
- [ ] Add `engine/core/connection_gaps.py`. Extend the graph and query dispatch to group, classify and rank findings.
- [ ] Run `tests/test_connection_gaps.py tests/test_connection_graph.py`.

## 3. Identify parent clauses

Depends on: 2

- [ ] In `tests/test_connection_clauses.py`, check six languages, original offsets, speakers, variants, ambiguous names, translations and exclusions.
- [ ] Add `engine/core/connection_clauses.py` and integrate with the graph and gaps. Resolve names only inside the eligible act.
- [ ] Run `tests/test_connection_clauses.py tests/test_connection_gaps.py`.

## 4. Compare alternatives

Depends on: 3

- [ ] In `tests/test_connection_compare.py`, withhold a burial, add it and check lifespan, household, occupation, rejection, coverage and scope.
- [ ] Add `engine/core/connection_compare.py` and extend graph and dispatch for exact candidates, cited observations and a next check.
- [ ] Run `tests/test_connection_compare.py tests/test_connection_graph.py`.

## 5. Expose all three queries

Depends on: 4

- [ ] Extend `tests/test_connections_cli.py` and `tests/test_cli_lifecycle.py` for help, parity, errors, text and JSON.
- [ ] Update `engine/core/connections_cli.py` to parse options and render evidence.
- [ ] Run `tests/test_connections_cli.py tests/test_cli_lifecycle.py`.

## 6. Verify corrections, privacy and scale

Depends on: 5

- [ ] Exercise correction and sync in `tests/test_connections_workspace.py` and count inspected records on a synthetic family in `tests/test_connection_clauses.py`.
- [ ] Document commands, interpretation and limitations in `docs/research-tracking.md`.
- [ ] Run `tests/test_connection*.py`, then `uvx --from pytest --with pytest-xdist pytest -q -n 4`. Check the design outcomes, cross-family review and privacy review before opening the PR.
