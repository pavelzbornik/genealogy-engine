---
name: genealogy-fs
description: "FamilySearch synchronization. Use when linking FamilySearch IDs, checking duplicate FS IDs, or preparing source uploads (never uploads living persons)."
---

# FamilySearch Synchronization

## Strict Privacy Rule
- **NEVER upload, create, or modify living persons on FamilySearch.**
- Living status is computed uniformly in `person_computed.is_living` (`project.json → living_policy`). `engine fs-local` automatically excludes living persons.

## Core Commands
1. Inspect canonical local view & check duplicate FS IDs:
   ```bash
   python -I -X utf8 -m engine fs-local
   python -I -X utf8 -m engine fs-local --duplicates-only
   ```
2. Record or clear a verified FamilySearch ID on a deceased canonical person:
   ```bash
   python -I -X utf8 -m engine person fs-id <person_id> <FS-ID>
   ```
3. Before writing to FamilySearch, ensure the underlying archival record is already transcribed and linked in canonical `data/records/` and `data/events/` with `confidence: "doc"`.
4. Always confirm external write operations with the user when outside an approved sync batch.

## Reading register images
FamilySearch microfilm frames can stand in for an archive portal that is blocked or offline. They are for reading only and never lead to tree edits on FamilySearch. For French registers, the steps, pacing and citation rules are in archives-fr (`fr fsfilm`).
