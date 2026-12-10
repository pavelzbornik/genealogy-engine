# Plan: shared access to external sources

Spec: `docs/superpowers/specs/2026-12-06-shared-access-queue-design.md` (refreshed 2026-12-10 after PRs #39–#66 merged onto `main`). Branch: `feat/shared-access-queue`.

## Global constraints

- Test first: for each behaviour, write the failing test, watch it fail, make it pass, then commit (Conventional Commits). Commit after each task.
- During a task, run only that task's test files. The gate runs on the final head: `uv run --no-project --with pytest python -m pytest -q` (1,486 baseline tests on `main`).
- English only in engine code, docs and new state keys. Czech names keep working: don't touch `_DEPRECATED`, `_CompatModule`, `_old_kwargs` or `_CLI_ALIASES`, except to read them.
- Tests use a temporary state folder (`GENEALOGY_BRAKE_STATE` → `tmp_path`) and an injected clock (`now=` arguments), never the machine's real brake folders and never `time.sleep`.
- Exact values from the spec: AD38 `download, batch_max 20, per_hour 30, batch_pause 600, item_gap 3, lease 900`. FamilySearch `view, batch_max 10, per_hour 60, batch_pause 120, item_gap 20, lease 1800`. Waiting-ticket timeout 600 s. Poll every 5 s, `--wait` capped at 540 s. Exit codes: 0 go, 1 usage, 2 wait or unknown, 3 stopped.
- State keys: `queue`, `browser_items`, `last_batch_end`. Read and mirror `browser_views` / `browser_last_batch`, plus `arko_views` / `arko_last_batch` for `ad38` and `fsfilm_frames` for `familysearch`, and honor `browser_busy_until` / `fsfilm_next_batch` from legacy callers.
- Old per-host stop files are already implemented on `main` (PR #39), so no separate task is needed for them.

## Tasks

### 1. Sources registry, with brake's tables built from it
Files: `engine/adapters/common/sources.py` (new), `engine/adapters/common/brake.py`, `tests/test_sources_registry.py` (new), `tests/test_brake_browser_book.py`. Depends on: none.
- Test `test_brake_tables_unchanged`: freeze `main`'s `LIMITS`, `BROWSER_LIMITS` (with `familysearch.org` tightened to `(60, 120)`), `BANNED` (suffix → pattern string and message) and `BAN_TEXT` in the test file and compare.
- Test `test_source_for`: by name, host, subdomain and URL; unknown → `None`.
- Test `test_browser_policies`: the AD38 and FamilySearch values above.
- `brake` keeps `LIMITS`, `BROWSER_LIMITS`, `BANNED` and `BAN_TEXT` as module dicts built from `SOURCES` (same objects at import time, so code that mutates them still works). Update any `test_brake_browser_book.py` expectations for FamilySearch's `(60, 120)` policy.

### 2. Ticket queue core
Files: `engine/adapters/common/access.py` (new), `tests/test_access_queue.py` (new). Depends on: 1.
- Interfaces: `take`, `next_item`, `done`, `block`, `status`, with `Grant` / `Waiting` dataclasses as the spec defines them, plus a `now=` keyword on each for tests.
- Tests: go then wait; FIFO with three tickets; a poll with the same ticket doesn't queue twice; pause after `done`; hourly budget (30 for AD38, 60 for FamilySearch); lease expiry; waiting-ticket timeout; stop in either folder (including old per-host files) raises `brake.Stopped` (exit 3); budget counted across folders; legacy `browser_views` / `arko_views` / `fsfilm_frames` / `browser_busy_until` / `fsfilm_next_batch` counted and mirrored; `done(used=n)` returns unused items; `next_item` gap and limit; `count` outside `1..batch_max` raises `ValueError`.

### 3. `engine access` CLI
Files: `engine/__main__.py`, `tests/test_access_cli.py` (new). Depends on: 2.
- Subcommands `status`, `take`, `next`, `done`, `block`, `check-env` (the last one wired in task 6), with the outputs and exit codes in the spec table. `--owner` defaults to the workspace folder name.
- Tests run `main([...])` in-process with a tmp state folder and a patched clock.

### 4. `fr arko` on tickets
Files: `engine/adapters/fr/arko.py`, `engine/__main__.py`, `tests/test_fr_adapters.py`. Depends on: 2, 3.
- `fr arko js [--ticket T]`, `fr arko collect --ticket T`, `fr arko stop` → `access.block`. `reserve_batch` becomes a deprecated wrapper over `access.take`. Unlisted Arkothèque portals remain refused (matching `main`).
- Tests: `go` prints the script and the ticket; `wait` exits 2 with a position; a stop exits 3; `collect --ticket` releases the ticket; an unlisted portal is refused.

### 5. Rework `fr fsfilm` to the FamilySearch view-only lease
Files: `engine/adapters/fr/fsfilm.py`, `engine/__main__.py`, `tests/test_fr_fsfilm.py`. Depends on: 2, 3.
- Remove `downloader_js`, `status_js`, `reserve_batch`, and the `fr fsfilm js` / `fr fsfilm status-js` CLI subcommands.
- Keep `film_list_js` (`fr fsfilm list-js`, exiting 3 when FamilySearch is stopped), `image_url` / `ark_id` / `normalize_dgs`, `collect_frames` (`fr fsfilm collect [--ticket T]`, releasing the ticket on completion), and `fr fsfilm stop` → `access.block`.
- Update `tests/test_fr_fsfilm.py`: remove bulk-downloader tests; add tests for `list-js` stop exit 3, `collect --ticket` releasing a FamilySearch viewing ticket, and `stop` calling `access.block`.

### 6. Credentials and `.env`
Files: `engine/adapters/common/credentials.py` (new), `engine/__main__.py`, `engine/core/scaffold.py`, `tests/test_credentials.py` (new). Depends on: 1, 3.
- Tests: `check_env` flags a plain value by key name and never puts the value in its output; empty and `op://` values pass; `get` refuses an undeclared name, a missing value and an unresolved `op://` value without leaking it; `access check-env` exits 2; `init` writes `.env` into `.gitignore` and creates `.env.example`.

### 7. Docs and skills
Files: `engine/skills/archives-fr/SKILL.md`, `engine/skills/genealogy-core/SKILL.md`, `engine/adapters/common/brake.py` docstring, `README.md`. Depends on: 4, 5, 6.
- AD38 flow with `access take` / `fr arko js --ticket` / `collect --ticket` and 30 per hour.
- FamilySearch section in `archives-fr/SKILL.md` updated to the viewing lease (`access take familysearch`, `access next`, `access done` / `fr fsfilm collect --ticket`) quoting the terms of use, with `fr fsfilm js` removed.
- Brief update to trimmed `genealogy-core/SKILL.md` for `access` and `.env` via `op run`.
- Run `tests/test_skills_sync.py`.

## Waves

| Wave | Tasks |
|---|---|
| 1 | 1 |
| 2 | 2 |
| 3 | 3 |
| 4 | 4, 5, 6 (all edit `__main__.py`, run sequentially in-session) |
| 5 | 7 |

Seven tasks, running sequentially in this session and committing after each task.

## After the build

- Full gate: `uv run --no-project --with pytest python -m pytest -q`.
- Cross-model review through the `cross-review` skill, with a security pass on the branch diff and the spec's Done when list in the package.
- PR through `file-pr` (don't merge without user approval).
