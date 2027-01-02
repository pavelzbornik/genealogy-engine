# Upgrading a workspace

Read `project.json` before choosing a command. Engine versions 0.1.0, 0.2.0
and 0.5.0 use workspace schema 1. Updating the engine alone requires no
folder changes.

| What the copy contains | What to run |
| --- | --- |
| A legacy rodokmen project with its original `tools/databaze.py` and data files | Convert into a new directory with `engine.migrate_v1`. |
| `"schema_version": 1` without a layout marker | Keep the Czech names and run `sync`, or use `migrate` to switch to English. |
| Schema 1 with `"layout": "english"` | Run `sync`. A repeat `migrate` reports `already_migrated`. |

These are the supported inputs. Stop if the version or layout is unfamiliar.
The [layout check](../engine/core/layout.py) treats a missing marker as Czech
even in a fresh clone with no media. It does not validate schema versions.

Early schema 1 workspaces have lists in `data/research/items.json`,
`sources.json` and `requests.json`. Each entry needs a unique, nonblank
string ID. The engine reads lists and ID-keyed objects. Editing a list
through the research commands saves that registry as an object. Folder
migration leaves the list shape alone.

## Prepare a copy

Stop the web server and every writer. Commit pending tracked changes and
back up the entire workspace, including ignored files, local media and Git
LFS content. Verify that you can restore the backup into a separate
directory. Work on that copy only. Use an independent repository if you
want Git recovery. A copied linked worktree can still point at the original
repository.

Run these examples from the engine checkout. The paths name sibling
directories. Clear any database override first so the commands cannot
select a database outside the copy.

```sh
unset GENEALOGY_ENGINE_DB
```

## Convert a pre-engine project

Use only a trusted copy. The [converter](../engine/migrate_v1.py) imports
the project's tools and executes its Python data files. Those tools can
refresh their own database. Choose a destination that does not exist,
outside the source. The converter replaces data in an existing target.

```sh
python -B -m engine.migrate_v1 --src ../legacy-copy --dst ../converted
```

Check the reported counts and reasoner findings. Compare the root person,
family links, citations and log entries against the source. An ID such as
`@I7@` becomes `I7` and stays in `legacy_ids` with its aliases. Check media
separately. The converter writes document metadata and leaves media files
behind. It sets `living_policy.show_on_web` to true and person privacy to
`default`. Review living flags, restrictions and publication settings before
sharing anything.

If conversion stops, keep the partial output aside. Restore the input from
backup, correct the cause on the copy and repeat with a fresh destination.

```sh
python -B -m engine.migrate_v1 --src ../legacy-copy --dst ../retry
```

The result uses schema 1 and Czech names. Back it up before the next step.

## Switch a schema 1 copy to English

Here `../copy` is a clean, independent Git checkout with its media restored.

```sh
git -C ../copy status --short
python -m engine --root ../copy sync
python -m engine --root ../copy migrate --dry-run
python -m engine --root ../copy migrate
git -C ../copy diff --cached
python -m engine --root ../copy sync
python -m engine --root ../copy sync --force
```

Stop at any error. Resolve conflicting destinations before continuing.
Keep both copies of parish data or previous `.before-migrate` files until
you have compared them. Check the [folder changes](workspaces.md#workspace-folder-names-and-migration),
the parish keys and the change from `snimku` to `scans`. Review
`mentions_left` for old names in prose. The migration keeps log and merge
history as written.

Compare IDs, private records, person and event restrictions, research
links and search history before and after each sync. Commit only after
the checks pass. Restart the server after switching layouts.

SQLite has its own schema version. A mismatch triggers a rebuild on
`sync`. Use `sync --force` to rebuild from the canonical files at any time.
It cannot recover lost JSON or media. If sync fails, follow the
[SQLite recovery guide](database-rebuild.md) before reopening the site.

## Recover after a failed folder move

The simplest recovery is to start over with another complete copy. For a
clean Git copy with no edits since migration started, restore the tracked
files and index before retrying. This discards changes under the copy.

```sh
git -C ../copy restore --source=HEAD --staged --worktree -- .
git -C ../copy status --short --ignored
```

If the migration moved `pracovni/` to `work/` and `pracovni/` is absent,
move it back.

```sh
mv ../copy/work ../copy/pracovni
```

Return untracked media to their original locations. For each untracked
original that this run moved aside, rename it back. Run each command
only if its destination is absent. Copying the file back leaves a
conflicting backup. Skipping the rename leaves the original out of the
migration without warning.

```sh
mv -n ../copy/data/fary.json.before-migrate ../copy/data/fary.json
mv -n ../copy/data/novinky.md.before-migrate ../copy/data/novinky.md
mv -n ../copy/data/pribeh.md.before-migrate ../copy/data/pribeh.md
mv -n ../copy/data/zajimavosti.md.before-migrate ../copy/data/zajimavosti.md
mv -n ../copy/data/pozvanky.json.before-migrate ../copy/data/pozvanky.json
```

If you restored `data/pozvanky.json` this way, delete the `data/invites.json`
that the failed run wrote.

Compare the result with your backup and fix the cause. Check that the dry
run lists each restored file before retrying.

## Repeat the checks

The [upgrade tests](../tests/test_workspace_upgrades.py) copy the
[fictional workspaces](../tests/fixtures/upgrades/) to temporary directories.
The legacy fixture supplies a small SQLite implementation of the old
tool interface. The tests interrupt migration before the changelog write,
restore the Git copy, retry and compare incremental sync with a clean rebuild.

```sh
uvx --from pytest pytest -q tests/test_workspace_upgrades.py tests/test_engine_migrate_v1.py tests/test_migrate.py tests/test_incremental_sync.py
```
