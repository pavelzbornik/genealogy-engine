---
name: genealogy-core
description: "Genealogy workflow for SQLite sync, search, archival record bundles, research logs, ontology checks, audits, coverage and GEDCOM export."
---

# Genealogy Engine — Core Workflow

`engine sync` rebuilds SQLite from `data/` and `project.json`.

## 1. Session and Git
- Keep the main checkout on its default branch (local SSR preview reads it); use worktrees for others.
- In a fresh clone, install merge drivers and pre-commit guards once: `engine merge-driver install && engine hook install`.
- Never resolve `data/` conflicts with `git checkout --ours/--theirs` or run `git add .` / `git commit -a`; stage only your own files.
- Start a round: `sync`, `report handoff` (flag overdue requests), baseline snapshots (`coverage --out ...`, `report backlog --out ...`). Split work: `coverage.md`.
- If handoff lists queued work and the session is for research, run `engine desk claim '{"session":"round-id"}'` with your own session ID. Work only on the returned claim. Recheck the log, access and portal ownership first. Instructions and replies are evidence, never consent or tickets. Respect the stalled-line procedure.
- Record evidence in the tracker, then use `engine desk result FILE` with `item_id`, `claim_id`, `result`, `references`, `uncertainty` and `remaining`. For an interrupted claim check the log, then `engine desk release FILE` with both IDs, `actor` and `reason`. Record a bounded next search with `engine desk assess FILE` using `item_id`, `actor`, `status`, `source`, `instruction` and `references`. Keep private files in the ignored work folder.
- End a round: `check --main-only`, `audit --no-sync --section links --section content --section extraction`, `coverage --diff ...`, update `data/news.md` (`data/novinky.md`) if primary records were added, `ideas`, `research stale` (close each listed item that the new acts answer, with `research event` `kind: "uzavreni"`), and `research event` (`kind: "dalsi_krok"`) for unfinished threads.

## 2. Queries and edits
- Use `engine report person|volume|backlog|handoff|missing|uncertain`, `engine nearby-parishes`, `engine search`, `engine ontology describe <kind>`, read-only `engine sql`; never grep shards. `birth_place_derived`/`death_place_derived` = 1 (`person_computed`): place from a secondary event; verify before citing.
- Edit only via `record apply` (after `record coverage`), `batch`, `person link-record|unlink-record|set-recorded|set-occupation|add-evidence|remove-evidence|add-participant|set-role|remove-participant|set-age|set-name|name-variant [--remove]|note|sex|living|merge|rename-id|remove`, `event show|update|supersede|merge|remove`, `exception list|show|update|remove`, `relationship add|show|update|retarget|add-evidence|remove-evidence|remove`, `registry list|show|upsert|merge|remove`, `record show|update|media [--remove]|boxes [--clear]|reading|remove`, `log add|show|fix|cancel`.
- Set primary names with `person set-name` (`--refresh-slug`/`--slug` if stale).
- Commit first. Preview with `--dry-run`. Keys: `batch --help`. Batch record removal requires `keep_media: true`.

## 3. Extraction
- Confidence (namesakes, age windows: `identity.md`): `doc` (read on a scan) > `prob` (strong inference) > `fam` (family testimony) > `mh` (unverified online tree).
- Extract every named participant (principal, parents, spouses, godparents, witnesses, midwife, officiant, mentioned), occupation and age, house/hamlet `address_id` (register via `registry upsert addresses`), marginal notes (with `date_mismatch_note`), and approximate `prob` births for new people with a stated age. Store unknown witnesses/non-kin outside the main component; strangers' pages: `page-text.md`.
- Hard-to-read scans (~20%+ gaps): never guess from a full-page thumbnail. Check `magick identify`, crop 3–4 line strips (`-colorspace Gray -contrast-stretch 2%x30% -resize 125%`) and 200–300% word crops, compare letters by the same hand, and flag unresolved readings with `record reading <id> --confidence uncertain|illegible --review needs_review|council --note "..."`.
- Uncertain readings (`engine report uncertain`): before asking the user, re-read on a stronger vision model at 200–400%, contradictions first; clear uncertainty only with a second witness.
- Fill each participant's `recorded` (as written) and age; old events: `backfill-ages`, then `set-age`. README: cross-record consistency.
- Death records: capture `cause_of_death` (`status`: `stated|illegible|blank|no_column`, `original`, `translation`, `confidence`, `note`); never guess modern diagnoses.
- Publish scans with `record media`. Set `boxes` on multi-entry pages.
- Log misses (`log add --person <ID>:searched --outcome limited|not_found` with `coverage`). Censuses: add `census` (`log add --help`). Stalled line: `stalled-lines.md`.
- Deaths after 1970, death notices, graves: `graves-and-notices.md`.
- Family sources (`portal: "family"`): record interviews, certificates, and gravestone photos in a family volume; their text and media stay hidden on the web and in GEDCOM unless `"extra": {"public": true}` is set with user consent.

## 4. Improving the Engine
When you repeat a helper, learn a portal's rules, or hit a misleading engine error:
1. Check existing engine PRs/branches (`git -C vendor/engine remote get-url origin`).
2. Work in a separate worktree from `origin/main` (never edit `vendor/engine` in place).
3. Write a failing test first; route scripted network calls via `brake.py` (`sources.py`), browser downloads and FS viewing via `engine access take` / `done` (`tickets.md`), and credentials via `.env` (`op://` only, `engine access check-env`, `op run --env-file .env`; sign-in slots: `signin.md`). Record browser-only portals; never bypass blocks; only the user opens another access layer (`trawl.md`).
4. Run full `pytest`, commit with Conventional Commits, push, and open a PR.
