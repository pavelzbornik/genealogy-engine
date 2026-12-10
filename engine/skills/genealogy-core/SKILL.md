---
name: genealogy-core
description: "Core genealogy-engine workflow. Use for syncing SQLite, searching data, applying transcribed archival record bundles, logging attempts, running ontological checks/audits, coverage worklists, and GEDCOM export."
---

# Genealogy Engine — Core Workflow

Canonical data lives in sharded JSON/JSONL under `data/` and `project.json`; SQLite (`work/engine.sqlite`, or `pracovni/engine.sqlite` before `engine migrate`) is a derived cache rebuilt via `python -I -X utf8 -m engine sync`. Inspect any command's exact schema and flags via `python -I -X utf8 -m engine <cmd> --help`.

## 1. Session Lifecycle & Git Hygiene
- Leave the workspace's main checkout on its default branch (local SSR preview reads from it); work on other branches in a worktree.
- In a fresh clone, install merge drivers and pre-commit guards once: `engine merge-driver install && engine hook install`.
- Never resolve a `data/` merge conflict with `git checkout --ours/--theirs` and never run `git add .` / `git commit -a`. Stage only your own changed files.
- Start a round with `engine sync`, `engine report handoff` (remind the user of overdue requests), and baseline snapshots (`engine coverage --out ...`, `engine report backlog --out ...`).
- End a round with `engine check --main-only`, `engine audit --no-sync --section links --section content --section extraction`, `engine coverage --diff ...`, a `data/news.md` (`data/novinky.md`) update when primary records were added, `engine ideas`, and `research event` (`kind: "dalsi_krok"`) for unfinished threads.

## 2. Querying & Canonical Mutations
- Query via `engine report person|volume|backlog|handoff|missing|uncertain`, `engine search`, `engine ontology describe <kind>`, or read-only `engine sql` — never grep raw shards. Note `birth_place_derived`/`death_place_derived` = 1 in `person_computed` means a place came from a secondary event; verify in the source before citing.
- Never hand-edit `data/persons/`, `data/events/`, `data/records/`, or `data/relationships/`. Use `record apply` (after `record coverage`), `batch`, `person correct-event|add-evidence|remove-evidence|add-participant|name-variant|note|sex|merge|rename-id`, `registry upsert|remove`, `record media|boxes|reading|remove`, and `log add`.
- Run `record remove` / `registry remove` with `--dry-run` first and commit before removing.

## 3. Epistemic & Extraction Standards
- Confidence hierarchy: `doc` (read directly on a scan) > `prob` (strong inference) > `fam` (family testimony) > `mh` (unverified external tree).
- Extract every named participant (principal, parents, spouses, godparents, witnesses, midwife, officiant, mentioned), their occupation and age, house/hamlet `address_id` (register via `registry upsert addresses`), marginal notes (with `date_mismatch_note`), and approximate `prob` births for newly discovered people with a stated age. Store unknown witnesses/non-kin as standalone persons outside the main component so nobody re-reads the scan.
- Hard-to-read scans (~20%+ gaps): never guess from a full-page thumbnail. Check `magick identify`, crop 3–4 line strips (`-colorspace Gray -contrast-stretch 2%x30% -resize 125%`) and 200–300% word crops, compare letters written by the same hand, and flag unresolved readings with `record reading <id> --confidence uncertain|illegible --review needs_review|council --note "..."`.
- Uncertain readings (`engine report uncertain`): before asking the user, re-read on a stronger vision model at 200–400% full-res — read the whole entry, compare disputed glyphs to the same scribe, verify expected readings strictly, re-read contradictions first, and clear uncertainty only with a second witness.
- Death records: capture `cause_of_death` (`status`: `stated|illegible|blank|no_column`, `original`, `translation`, `confidence`, `note`); never guess modern diagnoses.
- Publish every transcribed scan with `engine record media` (full scan + web crop) and highlight `boxes` on multi-entry pages.
- Log negative searches too (`log add --person <ID>:searched --outcome limited|not_found` with `coverage`).
- Family sources (`portal: "family"`): record interviews, certificates, and gravestone photos in a family volume; their text and media stay hidden on the web and in GEDCOM unless `"extra": {"public": true}` is set with user consent.

## 4. Improving the Engine
When you repeat a helper, learn an archive portal's rules, or hit a misleading engine error:
1. Check existing PRs/branches on the engine repo (`git -C vendor/engine remote get-url origin`).
2. Work in a separate worktree from `origin/main` (never edit `vendor/engine` in place).
3. Write a failing test first; route scripted network calls through `brake.py` (configured in `sources.py`), browser downloads and FamilySearch viewing through `engine access take` / `access done` (`access status` shows who holds what), and credentials through `.env` (`op://` references only, checked with `engine access check-env`, run under `op run --env-file .env`). Record browser-only portals instead of bypassing blocks.
4. Run full `pytest`, commit with Conventional Commits, push, and open a PR.
