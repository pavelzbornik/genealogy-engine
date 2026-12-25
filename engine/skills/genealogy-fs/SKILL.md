---
name: genealogy-fs
description: "FamilySearch synchronization. Use when linking FamilySearch IDs, checking duplicate FS IDs, or preparing source uploads (never uploads living persons)."
---

# FamilySearch Synchronization

## Strict Privacy Rule
- **NEVER upload, create, or modify living persons on FamilySearch.**
- Living status is computed uniformly in `person_computed.is_living` (`project.json → living_policy`). `engine fs-local` automatically excludes living persons. An undated person is judged by their relatives and records, and counts as dead when these say nothing: correct them with `engine person living <id> true` (`auto` clears it).

## Core Commands
1. Inspect canonical local view & check duplicate FS IDs:
   ```bash
   python -I -X utf8 -m engine fs-local
   python -I -X utf8 -m engine fs-local --duplicates-only
   ```
2. Record or clear verified FamilySearch IDs on deceased canonical persons (single, `PERSON_ID=FS_ID` pairs, or `--batch` JSON file / `-` for stdin; omit or pass empty/null value to clear):
   ```bash
   python -I -X utf8 -m engine person fs-id <person_id> <FS-ID>
   python -I -X utf8 -m engine person fs-id <id1>=<FS-ID1> <id2>=<FS-ID2>
   python -I -X utf8 -m engine person fs-id --batch fs_ids.json
   ```
3. Before writing to FamilySearch, ensure the underlying archival record is already transcribed and linked in canonical `data/records/` and `data/events/` with `confidence: "doc"`.
4. During an active user-requested FamilySearch sync session (once signed in), create/update verified (`doc`) deceased persons, relationships and sources without confirming each entry. Still confirm destructive edits (merges, deletions) and writes outside the requested sync.
5. Signing in: follow genealogy-core `signin.md` (source `familysearch`), which says when the user has to.
   - Verify the sign-in with `await fs.syncCti('/platform/users/current')` from the browser helper below (it sends the Bearer header; without it even a signed-in tab gets 401). It needs an `api` ticket and counts as one item. Never check with your own `fetch()` or cookies.

## Browser Helper
- If the workspace provides `fs_prohlizec.js`, inject it once into a signed-in FamilySearch tab (`window.fs`) and use its methods (`await fs.syncCti('/platform/...')`, `fs.syncSnapshotNaPozadi(config)`, `fs.syncApplyNaPozadi(plan)`, `fs.syncStav()`, and those named below).
- **Never** write ad-hoc `fetch()` loops or `document.cookie` session extraction: they bypass the helper's pacing, timer and 403/429 stop.
- Send nothing to FamilySearch, sign-in checks included, without a ticket: `engine access take familysearch --count N --json` with `--use api` (tree and sync calls, `fs.zdroje`) or `--use image` (`fs.film`, `fs.stahni`, `fs.snimek`).
- If the helper has `fs.listek`, pass it that JSON after injecting: `fs.listek({...})`. Until then it sends nothing. When done, run the command in `fs.syncStav().listek.done`. Before and after the tab loads a page, or without `fs.listek`, follow genealogy-core `tickets.md`.
- Collect downloaded scans (extensionless ones too) with `engine downloads list` / `engine downloads ingest <dest>`, not size-matching scripts.

## Reading register images
FamilySearch microfilm frames can stand in for a blocked or offline archive portal. They are for reading only and never lead to tree edits. French registers: archives-fr (`fr fsfilm`) has the steps, pacing and citation rules.
