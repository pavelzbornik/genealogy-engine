# Coverage worklist

- Run `coverage` once per question. It takes seconds in a large tree, so repeat `--place` in one call instead of looping: `coverage --markdown --step 3 --place A --place B`. For several questions, save `coverage --json > <file>` and query the file.
- In a new worktree, `coverage` reads the FamilySearch snapshots of the main checkout and names the folder on stderr. Do not copy or link them. Once the worktree has a snapshot of its own, only that one counts: pass `--snapshots "<main checkout>/<work folder>/fs_sync/snapshot-*.json"` for the others.
- "Step 2 is unknown" means no snapshot was found. Do not read it as step 2 being open or done.
- To give each archive one owner, use `coverage --by archive` (with `--step`, `--markdown` or `--json`). Each person appears once. Names match `access status` where the engine knows the portal. Groups marked "no archive catalogued" and "unknown" need a volume or parish in the registry first; do not assign them to an archive by guessing.
- JSON rows always have the same keys, null when empty. `coverage --help` lists them. Use the English ones (`step`, `steps`, `step_text`, `record_count`, `census_missing`, `birth_year`, `place`).
