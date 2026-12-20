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

## Importing a tree from another program

`import gedcom PATH` reads a GEDCOM 5.5 or 5.5.1 file, a folder holding one, or a ZIP of one. It replaces the workspace's people, relationships and events, so run it in a new workspace (`init`) unless that is what you want. Nothing is fetched from the network.

- Each `0 @S1@ SOUR` becomes a volume with `portal: "gedcom"` and `kind: "external_tree"`. It names a source the other researcher used, and proves nothing by itself.
- Each distinct source and `PAGE` becomes a record with `extraction_state: "cited"`: cited by the other researcher, not read in this workspace. Events cite it with the confidence `QUAY` gives (3 `doc`, 2 `prob`, 1 `fam`, otherwise `mh`). A citation on a person rather than an event links the person through `legacy_record_links`. Reading the entry and running `record apply` makes the record `complete`.
- Cited records stay private, like family volumes, until you review a volume and mark it public: `registry upsert volumes <volume_id> '{"extra":{"public":true}}'`. Until then the book's source register and the website leave them out: the website shows no title, date, text or source details for them, and `report record` shows them only to you. `registry show volumes` shows the source as imported.
- Shared notes (`1 NOTE @N1@`) are resolved into the person's notes.
- Photos are never copied in on their own. Name each one with `--approve-media` (its path inside the folder or ZIP). Approved photos are copied unchanged to `documents/` and stay off the website until you set `"private": false` on their `documents.json` entry. Links to files that are missing, outside the folder, remote or not JPEG, PNG or WebP are reported, never opened. A plain `.ged` opens nothing next to it: pass the folder or ZIP to include photos.
- People, events and families under a privacy `RESN` contribute no citations or photos.
- Importing again replaces only what an earlier import wrote (ids starting `ged_`).

The output's `fidelity` key, also saved to `data/gedcom-import.json`, counts what was read, mapped, skipped and flagged for sources, citations, notes, media and other tags, and lists every tag the importer does not keep. The publishing command reads the same report.

## French research from the CLI

Run `genealogy-engine fr coverage Goncelin --kind census` to check the Isère inventory or `genealogy-engine fr sources --holder municipal` to find local collections. For Savoie and Rhône, try `genealogy-engine fr coverage Hauteluce --dept 73` or `genealogy-engine fr succession --place Haute-Rivoire --dept 69 --surname Vallombre --from 1850 --to 1850`. The [catalogue notes](../engine/adapters/fr/coverage.md) describe which years and registration offices have local evidence. The directory distinguishes scanned images from name indexes.

The [French guide](../engine/skills/archives-fr/SKILL.md) shows how to follow succession, property, and emigration records, expand citation shorthand, and compare heirs. To search official death files locally, run `genealogy-engine fr insee import work/deces-2001.txt` with a downloaded INSEE file. Then run `genealogy-engine sync` and `genealogy-engine fr insee match --tree`. Results are private research leads. Neither comparison edits the tree.

For Czech, Italian, and Austrian offline archive catalogs and queues, see [Central European archives](central-europe-archives.md).
