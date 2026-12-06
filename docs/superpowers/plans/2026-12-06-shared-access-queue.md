# Plan: shared access to external sources

Spec: `docs/superpowers/specs/2026-12-06-shared-access-queue-design.md`. Branch: `feat/shared-access-queue`.

## Global constraints

- Test first: for each behaviour, write the failing test, watch it fail, make it pass, then commit (Conventional Commits, `Co-Authored-By` trailer). Commit after each task.
- During a task, run only that task's test files. The gate runs on the final head: `uv run --no-project --with pytest python -m pytest -q`.
- English only in engine code, docs and new state keys. Czech names keep working: don't touch `_DEPRECATED`, `_CompatModule`, `_old_kwargs` or `_CLI_ALIASES`, except to read them.
- Tests use a temporary state folder (`GENEALOGY_BRAKE_STATE` → `tmp_path`) and an injected clock (`now=` arguments), never the machine's real brake folders and never `time.sleep`.
- Exact values from the spec: AD38 `batch_max 20, per_hour 30, batch_pause 600, item_gap 3, lease 900`. FamilySearch `view, 10, 60, 120, 20, 1800`. Waiting-ticket timeout 600 s. Poll every 5 s, `--wait` capped at 540 s. Exit codes: 0 go, 1 usage, 2 wait or unknown, 3 stopped.
- State keys: `queue`, `browser_items`, `last_batch_end`. Mirror `arko_views` / `arko_last_batch` for `ad38` only.

## Tasks

### 1. Sources registry, with brake's tables built from it
Files: `engine/adapters/common/sources.py` (new), `engine/adapters/common/brake.py`, `tests/test_sources_registry.py` (new). Depends on: none.
- Test `test_brake_tables_unchanged`: freeze today's `LIMITS`, `BANNED` (suffix → pattern string and message) and `BAN_TEXT` in the test file and compare.
- Test `test_source_for`: by name, host, subdomain and URL; unknown → `None`.
- Test `test_browser_policies`: the AD38 and FamilySearch values above.
- brake keeps `LIMITS`, `BANNED` and `BAN_TEXT` as module dicts built from `SOURCES` (same objects at import time, so code that mutates them still works).

### 2. Stops from old per-host files count for the group
Files: `brake.py`, `tests/test_brake_old_host_files.py` (new). Depends on: 1.
- Tests: a live stop in `archivesenligne1.archives-isere.fr.json` stops `wait_turn` for the `archives-isere.fr` group. A refusal there counts towards the next stop's length. `unblock` clears it. `www.example.org.json` doesn't affect `example.org`.

### 3. Ticket queue core
Files: `engine/adapters/common/access.py` (new), `tests/test_access_queue.py` (new). Depends on: 1, 2.
- Interfaces: `take`, `next_item`, `done`, `block`, `status`, with `Grant` / `Waiting` dataclasses as the spec defines them, plus a `now=` keyword on each for tests.
- Tests: go then wait; FIFO with three tickets; a poll with the same ticket doesn't queue twice; pause after `done`; hourly budget (30 for AD38); lease expiry; waiting-ticket timeout; stop in either folder exits 3 (`Stopped`); budget counted across folders; old-format `arko_views` counted and mirrored; `done(used=n)` returns unused items; `next_item` gap and limit; `count` outside `1..batch_max` raises `ValueError`.

### 4. `engine access` CLI
Files: `engine/__main__.py`, `tests/test_access_cli.py` (new). Depends on: 3.
- Subcommands `status`, `take`, `next`, `done`, `block`, `check-env` (the last one wired in task 6), with the outputs and exit codes in the spec table. `--owner` defaults to the workspace folder name.
- Tests run `main([...])` in-process with a tmp state folder and a patched clock.

### 5. `fr arko` on tickets
Files: `engine/adapters/fr/arko.py`, `engine/__main__.py`, `tests/test_fr_adapters.py`. Depends on: 3, 4.
- `fr arko js [--ticket T] [--portal-host-ok]`, `fr arko collect --ticket T`, `fr arko stop` → `access.block`. `reserve_batch` becomes a deprecated wrapper.
- Tests: `go` prints the script and the ticket; `wait` exits 2 with a position; a stop exits 3; `collect --ticket` releases the ticket; an unregistered host is refused without `--portal-host-ok`. Update today's arko tests that assume the old exit 2 on a stop.

### 6. Credentials and `.env`
Files: `engine/adapters/common/credentials.py` (new), `engine/__main__.py`, `engine/core/scaffold.py`, `tests/test_credentials.py` (new). Depends on: 1, 4.
- Tests: `check_env` flags a plain value by key name and never puts the value in its output; empty and `op://` values pass; `get` refuses an undeclared name, a missing value and an unresolved `op://` value without leaking it; `access check-env` exits 2; `init` writes `.env` into `.gitignore` and creates `.env.example`.

### 7. Docs and skills
Files: `engine/skills/archives-fr/SKILL.md`, `engine/skills/genealogy-core/SKILL.md`, the brake docstring, `README.md`. Depends on: 4, 5, 6.
- AD38 flow with `access take` / `fr arko js --ticket` / `collect --ticket` and 30 per hour. A FamilySearch viewing-lease section quoting the terms. Credentials via `op run --env-file .env`. Run `tests/test_skills_sync.py`.

## Waves

| Wave | Tasks |
|---|---|
| 1 | 1 |
| 2 | 2 |
| 3 | 3 |
| 4 | 4 |
| 5 | 5, 6 (both edit `__main__.py`) |
| 6 | 7 |

Seven tasks and no wave of 3 or more, so it runs in this session with `executing-plans`, committing after each task.

## After the build

- Cross-model review through the `cross-review` skill, with a security pass on the branch diff and the spec's Done when list in the package.
- PR through `file-pr`. The body says it supersedes #39 and that the fsfilm downloader must go before that branch merges.
- Follow-up T3 thread: rework `feat/fr-fsfilm-fallback` to the FamilySearch viewing lease (drop `downloader_js`, keep the frame lookup only if it's a single call per film).
