---
name: genealogy-fs
description: "FamilySearch synchronization. Use when linking FamilySearch IDs, checking duplicate FS IDs, or preparing source uploads (never uploads living persons)."
---

# FamilySearch Synchronization

## Strict Privacy Rule
- **NEVER upload, create, or modify living persons on FamilySearch.**
- Living status is computed uniformly in `person_computed.is_living` (`project.json → living_policy`). `engine fs-local` automatically excludes living persons. A living relative known only from family testimony has no dates and counts as dead: mark them with `engine person living <id> true` (`auto` clears it).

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
4. During an active user-requested FamilySearch sync session (once signed in), create/update verified (`doc`) deceased persons, relationships, and sources directly without stopping to confirm each entry. Still confirm destructive edits (merges, deletions) or writes outside a requested sync.
5. Signing in: follow genealogy-core `signin.md` with the source `familysearch`. Agents sign in themselves only when the workspace `.env` sets the FamilySearch slots; otherwise the user signs in.
   - Verify the sign-in with `await fs.syncCti('/platform/users/current')` from the browser helper below, which sends the `Authorization: Bearer` header. Without Bearer, even a signed-in tab gets 401. Never check it with your own `fetch()` or by reading cookies.

## Browser Helper
- If the workspace provides `fs_prohlizec.js`, inject it once into an authenticated FamilySearch browser tab (`window.fs`) and use its guarded methods (`await fs.syncCti('/platform/...')`, `fs.syncSnapshotNaPozadi(config)`, `fs.syncApplyNaPozadi(plan)`, `fs.syncStav()`, plus `fs.zdroje`, `fs.film`, `fs.stahni`, `fs.snimek`).
- **Never** write ad-hoc `fetch()` loops or `document.cookie` session extraction: they bypass the helper's shared pacing, Web Worker timer, and automatic 403/429 stop brake.
- Take a ticket before anything reaches FamilySearch, a sign-in check included, and stop at its count. For tree API helpers: `python -I -X utf8 -m engine access take familysearch --use api --count N` (1 item = 1 person or plan item, at most 10 per ticket, requests at least 4 s apart). For film or record images, leave `--use` out (1 item = 1 image, 20 s apart). Release it with `engine access done <ticket> --used M`, giving the real number. Details: genealogy-core `tickets.md`.
- To collect browser-downloaded scans cleanly (including extensionless files), use `python -I -X utf8 -m engine downloads list` / `engine downloads ingest <dest>` instead of ad-hoc size-matching scripts.

## Reading register images
FamilySearch microfilm frames can stand in for an archive portal that is blocked or offline. They are for reading only and never lead to tree edits on FamilySearch. For French registers, the steps, pacing and citation rules are in archives-fr (`fr fsfilm`).
