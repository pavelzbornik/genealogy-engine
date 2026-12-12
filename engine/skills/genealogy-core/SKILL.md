---
name: genealogy-core
description: "Core genealogy-engine workflow. Use for syncing SQLite, searching data, applying transcribed archival record bundles, logging attempts, running ontological checks/audits, coverage worklists, and GEDCOM export."
---

# Genealogy Engine — Core Workflow

Canonical data lives in sharded JSON/JSONL under `data/` and `project.json`; SQLite (`work/engine.sqlite`, legacy `pracovni/engine.sqlite`) is a derived cache rebuilt via `python -I -X utf8 -m engine sync`. Check flags with `engine <cmd> --help`.

## 1. Session Lifecycle & Git Hygiene
- Keep the main checkout on its default branch (local SSR preview reads it); use a worktree for other branches.
- In a fresh clone, install merge drivers and pre-commit guards once: `engine merge-driver install && engine hook install`.
- Never resolve `data/` conflicts with `git checkout --ours/--theirs` or run `git add .` / `git commit -a`; stage only your own files.
- Start a round: `engine sync`, `engine report handoff` (flag overdue requests), baseline snapshots (`engine coverage --out ...`, `engine report backlog --out ...`).
- End a round: `engine check --main-only`, `engine audit --no-sync --section links --section content --section extraction`, `engine coverage --diff ...`, update `data/news.md` (`data/novinky.md`) if primary records were added, `engine ideas`, and `research event` (`kind: "dalsi_krok"`) for unfinished threads.

## 2. Querying & Canonical Mutations
- Query via `engine report person|volume|backlog|handoff|missing|uncertain`, `engine search`, `engine ontology describe <kind>`, or read-only `engine sql` — never grep raw shards. Note `birth_place_derived`/`death_place_derived` = 1 in `person_computed` means a place came from a secondary event; verify in the source before citing.
- Never hand-edit `data/persons/`, `data/events/`, `data/records/`, or `data/relationships/`. Use `record apply` (after `record coverage`), `batch`, `person correct-event|add-evidence|remove-evidence|add-participant|set-age|set-name|name-variant|note|sex|merge|rename-id`, `registry upsert|remove`, `record media|boxes|reading|remove`, and `log add`.
- When a previously unknown surname or given name is found for an existing person, update their primary name with `person set-name` (plus `--refresh-slug`/`--slug` if stale) rather than only adding a `name-variant`.
- Run `record remove` / `registry remove` with `--dry-run` first and commit before removing.

## 3. Epistemic & Extraction Standards
- Confidence hierarchy: `doc` (read directly on a scan) > `prob` (strong inference) > `fam` (family testimony) > `mh` (unverified external tree).
- Extract every named participant (principal, parents, spouses, godparents, witnesses, midwife, officiant, mentioned), their occupation and age, house/hamlet `address_id` (register via `registry upsert addresses`), marginal notes (with `date_mismatch_note`), and approximate `prob` births for newly discovered people with a stated age. Store unknown witnesses/non-kin outside the main component so scans aren't re-read.
- Hard-to-read scans (~20%+ gaps): never guess from a full-page thumbnail. Check `magick identify`, crop 3–4 line strips (`-colorspace Gray -contrast-stretch 2%x30% -resize 125%`) and 200–300% word crops, compare letters written by the same hand, and flag unresolved readings with `record reading <id> --confidence uncertain|illegible --review needs_review|council --note "..."`.
- Uncertain readings (`engine report uncertain`): before asking the user, re-read the whole entry on a stronger vision model at 200–400%, re-read contradictions first, and clear uncertainty only with a second witness.
- Fill each participant's `recorded` (name, origin as written); README: cross-record consistency.
- Stated ages missing on older events: run `engine backfill-ages` (dry run), then `--apply`. Read each act it lists under `skipped` and place the age with `person set-age <event_id> <person_id> "<age>"`.
- Death records: capture `cause_of_death` (`status`: `stated|illegible|blank|no_column`, `original`, `translation`, `confidence`, `note`); never guess modern diagnoses.
- Publish every transcribed scan with `engine record media` (full scan + web crop) and highlight `boxes` on multi-entry pages.
- Log negative searches too (`log add --person <ID>:searched --outcome limited|not_found` with `coverage`).
- Family sources (`portal: "family"`): record interviews, certificates, and gravestone photos in a family volume; their text and media stay hidden on the web and in GEDCOM unless `"extra": {"public": true}` is set with user consent.

## 4. Improving the Engine
When you repeat a helper, learn an archive portal's rules, or hit a misleading engine error:
1. Check existing PRs/branches on the engine repo (`git -C vendor/engine remote get-url origin`).
2. Work in a separate worktree from `origin/main` (never edit `vendor/engine` in place).
3. Write a failing test first; route scripted network calls via `brake.py` (`sources.py`), browser downloads and FS viewing via `engine access take` / `access done` (`access status`), and credentials via `.env` (`op://` only, `engine access check-env`, `op run --env-file .env`). Record browser-only portals instead of bypassing blocks.
4. Run full `pytest`, commit with Conventional Commits, push, and open a PR.
