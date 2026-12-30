# Recovering a SQLite projection

The workspace JSON, JSONL and Markdown files are authoritative. A failed
`sync` leaves the previous complete projection available to private SQLite
readers. On a first sync there is no previous projection. If the inputs
or schema changed, the website refuses database reads until a sync succeeds.
This includes the checks that decide which media and books to offer.

Fix the input or storage error, stop concurrent edits and run
`python -m engine --root ../copy sync` against the intended workspace.
Check the database path in the result. A pending sync triggers a rebuild
even if you reverted the edit. Use `sync --force` if an editor preserved
both the size and timestamp of an edited file. Check the affected profiles,
search results and media before serving the site again.

Leave the database, WAL and shared memory files together. Never remove the
sidecars or swap the database under open connections. If SQLite cannot read
the file, stop its users and build a fresh projection from a verified copy
of the workspace. A rebuild cannot restore lost canonical files.

## When scratch validation reports a busy database

Record validation, edit checks, hooks and batch rehearsals use SQLite backup
to include committed WAL changes in a temporary database. If the command
prints `Database busy or locked during scratch backup`, wait for the other
writer or recovery to finish and retry the command. Keep the checks enabled.
Allow enough free space on the temporary filesystem for a full copy plus
any files the command stages there.

On a scratch timeout, `exception update`, `exception remove` and edits
under `surname` print the busy message on stderr and exit 2. Commands
that reach the top-level timeout handler, including `hook check` and
`check --staged`, add retry advice on stderr and exit 1.

The five-second retry deadline applies to busy and locked backup results.
A large copy can take longer. See the [measurements and recovery checks](snapshot-performance.md)
for the cost of each copy and the limits of the tests.

## Reader and writer behavior

[Sync](../engine/core/db.py) checks for a clean manifest in a read
transaction. A writer takes SQLite's writer lock with `BEGIN IMMEDIATE`
before deciding which files to load. It waits up to 30 seconds for that
lock. Some callers already hold the workspace file lock, so sync does
not try to acquire it again.

The database reserves SQLite's signed `user_version` for the generation
number. Zero works for older databases. Sync commits the bitwise complement
of the generation, a negative number, before loading changed inputs or
replacing a stale schema. It then takes the writer lock again and rechecks
the manifest. A concurrent sync can finish recovery in between.

The schema, manifest, derived data, search indexes, findings and positive
generation commit together. A rollback keeps the negative number if the
previous data could expose a withdrawn permission. An unchanged forced
rebuild checks file hashes and keeps the previous generation online.
Sync checks the file list, sizes and timestamps again before committing.
An observed change aborts the projection and blocks new website reads.

The [website](../engine/web/src/lib/db.ts) checks the generation inside
each read transaction. A [filtered copy](../engine/web/src/lib/restricted.ts)
comes from a second SQLite snapshot. The website checks that copy's own
generation before using it. A committed generation change invalidates the
cache even if file timestamps and sizes match.

## When the website pauses

Even a news edit or a timestamp change can pause website reads. Sync
marks the database pending before it can tell whether an edit withdraws
permission. If a JSON file is malformed, the pause lasts until you repair
or revert the file **and run sync successfully**. Correcting the file alone
does not reopen the site. If another edit interrupts a sync, the command
prints `Canonical files changed during sync. Run sync again.` and exits
with status 2. Wait for the edit to finish and retry.

On the fictional Vale family (11 people, 44 files), the median time
between SQLite's two `COMMIT` trace events was 3.33 ms for a news append
and 0.84 ms for a timestamp change. An unchanged forced rebuild took
21.58 ms and kept reads open. These are ten runs per operation on Linux
with one read transaction held open. The intervals estimate the pause
inside SQLite. Website response times and larger workspaces can differ.

## Limits

* Protection starts when the pending generation commits. A file edit alone,
  an earlier lock timeout or a disk error before that commit cannot revoke
  access. Pause public access before sensitive edits. Keep it paused if
  sync fails. Ordinary incremental detection relies on size and timestamp.
* An existing read transaction can finish on its old snapshot. Separate
  page queries can span a commit. Rebuild and restart older servers to
  install the reader checks. Previously served files, cached responses and
  static builds require separate withdrawal.
* WAL needs a local filesystem with SQLite locking and shared memory.
  Long reads can delay checkpoints and increase disk use. Rebuilding does
  not erase historical bytes in free pages or the WAL. Keep all these
  files private.
* The tests exercise open file handles on Linux. The writer uses SQLite
  operations throughout, so it requires no permission to delete or rename
  an open Windows file. Native Windows behavior remains unverified.

## Repeat the checks

Run these from the repository root with the [gate prerequisites](../AGENTS.md#gate).

```sh
uvx --from pytest pytest -q tests/test_database_rebuild.py tests/test_incremental_sync.py tests/test_workspace_upgrades.py
(cd engine/web && node --test scripts/databaseRebuild.test.mjs)
```

The tests use invented families. On the old implementation a reader paused
during recomputation saw zero people instead of four. Injecting a failure
at that point left zero people after sync returned. The Node tests also
exercise a writer crash and a cached profile after a restriction.
