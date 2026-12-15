---
name: genealogy-core
description: "Core genealogy-engine workflow. Use for syncing SQLite, searching data, applying transcribed archival record bundles, logging attempts, running ontological checks/audits, coverage worklists, and GEDCOM export."
---

# Genealogy Engine — Core Workflow

Canonical data lives in sharded JSON/JSONL under `data/` and `project.json`; SQLite (`work/engine.sqlite`, legacy `pracovni/engine.sqlite`) is a derived cache rebuilt by `engine sync`. Check flags with `engine <cmd> --help`.

## 1. Session Lifecycle & Git Hygiene
- Keep the main checkout on its default branch (local SSR preview reads it); use a worktree for other branches.
- In a fresh clone, install merge drivers and pre-commit guards once: `engine merge-driver install && engine hook install`.
- Never resolve `data/` conflicts with `git checkout --ours/--theirs` or run `git add .` / `git commit -a`; stage only your own files.
- Start a round: `sync`, `report handoff` (flag overdue requests), baseline snapshots (`coverage --out ...`, `report backlog --out ...`).
- End a round: `check --main-only`, `audit --no-sync --section links --section content --section extraction`, `coverage --diff ...`, update `data/news.md` (`data/novinky.md`) if primary records were added, `ideas`, and `research event` (`kind: "dalsi_krok"`) for unfinished threads.

## 2. Querying & Canonical Mutations
- Query via `engine report person|volume|backlog|handoff|missing|uncertain`, `engine search`, `engine ontology describe <kind>`, read-only `engine sql`; never grep shards. `birth_place_derived`/`death_place_derived` = 1 (`person_computed`): place from a secondary event; verify before citing.
- Never hand-edit `data/{persons,events,records,relationships}/`. Use `record apply` (after `record coverage`), `batch`, `person correct-event|add-evidence|remove-evidence|add-participant|set-role|remove-participant|merge-events|set-age|set-name|name-variant [--remove]|note|sex|living|merge|rename-id`, `relationship retarget|remove`, `registry upsert|remove`, `record update|media|boxes|reading|remove`, `log add`.
- Inspect a record locally with `record show <id>` (includes private text). Preview a correction with `record update <id> work/patch.json --dry-run`, then repeat without `--dry-run`. Include only changed fields. A transcription change clears verification. For a full `record apply`, carry over the stored review, cause, crop and other metadata.
- New given name or surname: set the primary name with `person set-name` (`--refresh-slug`/`--slug` if stale), not only a `name-variant`.
- Run `record remove`/`registry remove` with `--dry-run` first; commit before removing.

## 3. Epistemic & Extraction Standards
- Confidence hierarchy: `doc` (read directly on a scan) > `prob` (strong inference) > `fam` (family testimony) > `mh` (unverified external tree).
- Extract every named participant (principal, parents, spouses, godparents, witnesses, midwife, officiant, mentioned), occupation and age, house/hamlet `address_id` (register via `registry upsert addresses`), marginal notes (with `date_mismatch_note`), and approximate `prob` births for new people with a stated age. Store unknown witnesses/non-kin outside the main component so scans aren't re-read.
- Hard-to-read scans (~20%+ gaps): never guess from a full-page thumbnail. Check `magick identify`, crop 3–4 line strips (`-colorspace Gray -contrast-stretch 2%x30% -resize 125%`) and 200–300% word crops, compare letters by the same hand, and flag unresolved readings with `record reading <id> --confidence uncertain|illegible --review needs_review|council --note "..."`.
- Uncertain readings (`engine report uncertain`): before asking the user, re-read the entry on a stronger vision model at 200–400%, re-read contradictions first, and clear uncertainty only with a second witness.
- Fill each participant's `recorded` (as written) and age; old events: `backfill-ages`, then `set-age`. README: cross-record consistency.
- Death records: capture `cause_of_death` (`status`: `stated|illegible|blank|no_column`, `original`, `translation`, `confidence`, `note`); never guess modern diagnoses.
- Publish every transcribed scan with `engine record media` (full scan + web crop) and highlight `boxes` on multi-entry pages.
- Log negative searches (`log add --person <ID>:searched --outcome limited|not_found` with `coverage`). For a census, add `census` (`log add --help`).
- Deaths after 1970, death notices, graves: `graves-and-notices.md`.
- Family sources (`portal: "family"`): record interviews, certificates, and gravestone photos in a family volume; their text and media stay hidden on the web and in GEDCOM unless `"extra": {"public": true}` is set with user consent.

## 4. Improving the Engine
When you repeat a helper, learn an archive portal's rules, or hit a misleading engine error:
1. Check existing PRs/branches on the engine repo (`git -C vendor/engine remote get-url origin`).
2. Work in a separate worktree from `origin/main` (never edit `vendor/engine` in place).
3. Write a failing test first; route scripted network calls via `brake.py` (`sources.py`), browser downloads and FS viewing via `engine access take` / `access done` (`access status`), and credentials via `.env` (`op://` only, `engine access check-env`, `op run --env-file .env`). Record browser-only portals; never bypass blocks (bot checks: `trawl.md`).
4. Run full `pytest`, commit with Conventional Commits, push, and open a PR.
