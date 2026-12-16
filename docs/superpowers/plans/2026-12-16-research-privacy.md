# Visitor research privacy implementation plan

Use superpowers:executing-plans for each numbered PR. Start each from the previous verified rollout.

**Goal** — Publish only explicitly approved research, show current status and preserve private CLI access.

**Architecture** — Decide eligibility before projecting visitor fields. Share the CLI calculation of effective status with SQLite sync. Keep search for visitors separate from the author's unrestricted index.

**Tech stack** — Python, SQLite, Astro, Node, Pagefind and pytest.

**Spec** — [Research privacy and current status](../specs/2026-12-15-research-privacy-design.md)

## Global constraints

Apply the approved spec, including its mock and acceptance checks. Use fictional workspaces and unique search terms. For each task, run a failing regression test before changing behavior. Commit verified changes by concern. Run `uvx --from pytest pytest -q` at the root and `npm test` in `engine/web` before pushing each PR. Record focused and full results and verify the affected rendered states. Follow AGENTS.md for review, merge and rollout. No external publication of static sites.

## 1. Profile visibility

Depends on: none

- [ ] In `engine/web/scripts/db.test.mjs` or a dedicated `researchPrivacy.test.mjs` add a fictional profile fixture and test private, public, absent, malformed and whitespace-only visibility fields. Check direct ancestors, relatives and lineage profile data. Assert private markers are absent from serialized results and unrelated notes survive.
- [ ] In `engine/core/db.py` enforce literal boolean publication and valid title types before SQLite coercion. Exercise stale database rebuild and private CLI access in `tests/test_engine_research.py`. In `engine/web/src/lib/db.ts` use a shared eligibility check and suppress hidden side cards before assigning notes to sections. Check profile rendering in `engine/web/src/components/PersonProfile.astro`. No visible section when every question is hidden.

## 2. Public wording

Depends on: 1

- [ ] Extend the web privacy tests with distinct public and internal titles, next steps, event text, reasons and source contacts. Inspect both profile data and the serialized research page. Missing public wording must never select a working field.
- [ ] Share an explicit visitor field selection across `engine/web/src/lib/db.ts`, `engine/web/src/lib/views.ts`, `engine/web/src/components/PersonProfile.astro` and `engine/web/src/pages/research.astro`. Preserve eligible links and localized status, hide internal card IDs and reject raw notes. Update `README.md` and affected guides. Verify the approved examples with and without a public next step.

## 3. Effective status

Depends on: 2

- [ ] In `tests/test_engine_research.py` and the web privacy suite compare full and incremental sync with CLI status for request, reply, archive, reopen, same-day ordering, corrected and cancelled events, deletion and legacy rows. Assert canonical bytes are unchanged.
- [ ] Share the event calculation from `engine/core/research.py` with `engine/core/db.py` and refresh derived values when any dependency changes. Read effective states in `engine/web/src/lib/db.ts` and `engine/web/src/lib/views.ts`. Check the closed badge and reopened state without exposing internal reasons.

## 4. Search, static output and counts

Depends on: 3

- [ ] In the web privacy suite check unrestricted and typed visitor queries, matches, snippets, ranking, limits and open counts against public controls and private decoys. Verify the CLI still finds private terms. Include a second build after withdrawing publication.
- [ ] Audit `engine/core/db.py`, `engine/web/src/lib/db.ts`, `engine/web/src/lib/views.ts`, the search and index Astro pages, and `engine/web/scripts/build-static.mjs` and `pagefind.mjs`. Ensure visitor matching uses only publishable research text before ranking and limiting. Keep other entity types working. Check generated HTML and Pagefind for stale entries. Document rebuild steps in `README.md`.

## 5. End-to-end privacy regression tests

Depends on: 4

- [ ] Add a self-contained fictional workspace fixture and integration checks under `engine/web/scripts/`. Run SSR and static builds against it. Check all profile routes, research, homepage, embedded data, search and actual Pagefind results for private markers and public controls. Republish as private, rebuild and verify removal. Confirm author access and unrelated content.
- [ ] Document repeatable commands and dependencies in `README.md` and wire the regression checks into the web test workflow in `engine/web/package.json` as needed. Capture the implemented examples in `docs/superpowers/specs/2026-12-15-research-privacy/built.png` and verify all spec checks before final review.
