# Workspaces, merge drivers, and regional CLI tools

This guide covers concurrent Git research branches, workspace folder migration, and regional CLI commands.

## Merging concurrent research branches

Several research threads can push to the same workspace branch. `merge-driver install` adds merge attributes to the workspace's `.gitattributes` and registers three Git merge drivers in `.git/config`. `init` runs it for you, but every new clone needs it once because Git does not copy `.git/config`.

```bash
python -I -X utf8 -m engine --root ./my-family-tree merge-driver install
```

- `genealogy-json` merges `project.json` and `data/**/*.json` key by key, down into nested objects, and merges lists of objects by `id`.
- `genealogy-jsonl` merges `data/**/*.jsonl` logs by appending the other side's new rows. It refuses when a side rewrote or removed an existing row, or when both sides added the same `id` with different content.
- `genealogy-news` merges `data/news.md` and `data/novinky.md` entry by entry inside each `## <date>` section, so entries both sides added are all kept.

When both sides changed the same key, row, or entry differently, the driver prints the keys involved, leaves conflict markers in the file, and Git stops the merge or rebase. It never picks a side on its own.

## Workspace folder names and migration

A workspace made by `init` uses `work/`, `sources/`, `crops/`, `documents/`, and `data/news.md`, and `project.json` sets `"layout": "english"`.

A workspace made before that keeps `pracovni/`, `zdroje/`, `vyrezy/`, `dokumenty/`, `data/novinky.md`, and `data/fary.json`, and the engine and web keep using them. To move one to the English names, back it up, commit everything, then run:

```bash
python -I -X utf8 -m engine migrate --dry-run
python -I -X utf8 -m engine migrate
```

The old module and command names (`slusne.py stav`, `fary.py zapis` ...) keep working until every known workspace has moved over.

## French research from the CLI

Run `genealogy-engine fr coverage Goncelin --kind census` to check the Isère inventory or `genealogy-engine fr sources --holder municipal` to find local collections. For Savoie and Rhône, try `genealogy-engine fr coverage Hauteluce --dept 73` or `genealogy-engine fr succession --place Haute-Rivoire --dept 69 --surname Vallombre --from 1850 --to 1850`. The [catalogue notes](../engine/adapters/fr/coverage.md) describe which years and registration offices have local evidence. The directory distinguishes scanned images from name indexes.

The [French guide](../engine/skills/archives-fr/SKILL.md) shows how to follow succession, property, and emigration records, expand citation shorthand, and compare heirs. To search official death files locally, run `genealogy-engine fr insee import work/deces-2001.txt` with a downloaded INSEE file. Then run `genealogy-engine sync` and `genealogy-engine fr insee match --tree`. Results are private research leads. Neither comparison edits the tree.

For Czech, Italian, and Austrian offline archive catalogs and queues, see [Central European archives](central-europe-archives.md).
