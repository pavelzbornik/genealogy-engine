# genealogy-engine

Write code, docs, tests, commit messages and PRs in English. This repository is public. Keep names, paths, hosts, URLs and data from private family workspaces out of everything you commit or post here, PR bodies and review replies included. Tests use made-up people and places.

## Gate

See [where to change an engine command](docs/architecture.md) and [which tests to run while editing](docs/testing.md).

Run `uvx --from pytest --with pytest-xdist pytest -q -n 4` before you push. There is no CI. `-n 4` runs the tests in four processes, so keep every test independent of the others: its own temporary folder, a free port, no shared files. The gate keeps those folders in `/dev/shm` when it has 4 GB free. If it runs out of space, set `TMPDIR=~/.cache/<dir>` and add `--basetemp ~/.cache/<dir>/bt -p no:cacheprovider`.

A change that touches only `README.md`, `AGENTS.md`, `CLAUDE.md`, `PRODUCT.md` or files under `docs/` needs only the tests that read them: `uvx --from pytest pytest -q tests/test_docs_lint.py tests/test_cli_lifecycle.py tests/test_engine_extract.py`. Check its links and images too. Files under `engine/skills/` ship with the engine and need the full gate.

For changes to the website or its inputs, including the SQLite schema, sync and visibility rules, also run `npm test` and `npm run test:privacy` in `engine/web`. Run both if the impact is unclear. Use Node 22.23.4 or newer and install dependencies with `npm ci`. Install Chromium with `PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install chromium` to keep Playwright from removing other projects' browsers. The tests use `python3` to sync invented families. Report missing prerequisites or skipped privacy tests as unverified. The full Python gate still applies.

## Merging a PR

Every PR gets a cross-family review through the `cross-review` skill, with a merge-risk verdict on its final head. The agent merges by squash, titled "<title> (#N)", once the review loop ends approved, the branch is rebased on `main` and the gate passes. What happens next depends on the verdict:

- Low or medium, with no ⚠️ on rollback cost: merge, then run `git pull --ff-only` in a local checkout on `main`, without asking. That pull fires the maintainer's local post-merge hook, which rolls the new `main` out to the workspaces that use the engine, as the maintainer's private agent notes describe. Before you report the merge as done, find the log for the merge commit in `~/.cache/genealogy-engine/rollout/` and check that it ends with `ALL DONE`. If the pull fails, no new log appears, or the log shows `SKIPPED` or `FAILED`, report that to the maintainer.
- High, or ⚠️ on rollback cost: do not merge. Report the verdict to the maintainer.

Leave the other open PRs alone after a merge. Each PR is rebased and gated once, right before its own merge. If `main` moves while that gate runs, rebase again. Repeat the full gate only when the rebase had conflicts or the new commits on `main` touch files the PR also changes, or code it calls. Otherwise run the test files that cover the PR's change and merge.
