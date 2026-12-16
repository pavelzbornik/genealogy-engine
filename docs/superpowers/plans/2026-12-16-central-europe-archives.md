# Central European archive implementation plan

## Global constraints

Implement the [approved design](../specs/2026-12-16-central-europe-archives-design.md) in this worktree. Each task starts with a failing test in tests/test_europe.py, passes `uvx --from pytest pytest -q tests/test_europe.py` and ends with a scoped commit. Keep the new modules in engine/adapters/common. Use fictional identities and public collection labels. Read the projection only on explicit tree operations.

## 1. Sources, coverage and shorthand

Depends on: none

Add europe.py, europe_cli.py and register through engine/__main__.py. test_coverage and test_explain check aliases, inclusive bounds, access changes, gaps, ambiguous citations and retained spelling.

## 2. Research routes

Depends on: 1

Extend europe.py and europe_cli.py. test_routes and test_heirs check dated court choice, manual steps, local identifiers, crossing borders and the French transcription comparison.

## 3. Residence, requests and military

Depends on: 1

Add europe_tree.py and extend europe_cli.py. test_queue, test_request and test_military exercise accepted events, prior searches, overlapping dates, evidence, an unsent draft and Ivrea class limits.

## 4. Offline evidence

Depends on: 3

Add europe_index.py and extend europe_cli.py with local input and household comparison. test_index, test_ocr and test_household check provenance, life bounds, conflicts, truncation, malformed lines, repeated surnames, ambiguity and moves.

## 5. Distribution and validation

Depends on: 2, 4

Update country skills and add docs for commands and data formats. Test installed wheel with `uv build --wheel`, check existing French and Italian commands and run both isolated workspace trials. Verify file hashes. Review the diff, run `uvx --from pytest pytest -q`, push, open the PR and follow AGENTS.md for merge and rollout.
