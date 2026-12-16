# Surname meanings and local book excerpts

Relatives should be able to read a surname’s likely meaning, see how certain the explanation is and check the wording of the book without leaving the lineage page. A dictionary entry alone cannot establish where an ancestor lived, worked or worshipped.

## Intended UI

Impeccable shape, low tier. Extend the existing white card with its brown rule above the surname figures. Lead with the meaning in large serif type. Put the category beside the small label, then a short explanation, any warning, the citation and a native disclosure for the excerpt. Keep the family evidence note at the foot. The selector belongs only to the [interactive mock](2026-12-16-surname-meaning-cards/mock.html). These public examples use fictional data in place of the private examples approved in the design review.

![Meaning with the local excerpt open](2026-12-16-surname-meaning-cards/mock.png)
![Two readings on a phone](2026-12-16-surname-meaning-cards/mobile.png)

| Evidence | What relatives see |
| --- | --- |
| A cited, reviewed meaning | Meaning and category, explanation and sources. Only an explicit editorial decision can mark a meaning reviewed. |
| A possible explanation | A tentative heading and visible warning that the automatic transcription needs review. |
| Two different readings | Show a single entry when only diacritics differ. Where the wording differs, offer both short readings and explain the uncertainty. |
| A mention or index reference alone | Give the printed page and what the book actually says. Flag inconsistent page references. Never infer a definition from neighbouring names or a chapter heading. |
| No match | A brief note limited to this book. Keep other sourced explanations. |
| Dictionary unavailable | Keep the last successful result. With no saved result, distinguish unavailable from no match. |

Keep maps, totals and charts in their current order. Use the existing Czech, French and English translations for shared labels and add translations for new labels. Leave existing cards alone unless the workspace opts in. Keep external archive links out of the book citation. Retain the existing links in unrelated authored sources.

## Local data and editing

Use an explicit local import for one or more selected lineages. Read their configured lookup names through the existing surname helper. Search the local Kotík database with the existing accent and case folding. Preserve original spellings and prefer exact index spelling when choosing passages. Keep genuinely different interpretations separate. Do not mark an accent difference alone as uncertain.

Save only the selected evidence in the lineage entry in `data/surnames.json`. Include the matched spelling, work and edition, printed page, short verbatim excerpts and evidence status. Existing sync stores that entry in SQLite. Server rendering and static builds read the saved data without the dictionary, network or any browser request for the book. Render OCR as escaped text and highlight the matching name. Never publish raw HTML, full pages, filesystem paths or scan identifiers.

Keep the editorial meaning, category, explanation, review status and citations separate from imported evidence. Preserve existing origin text and figures on import, refresh and failure. When an editor has supplied a meaning, it takes precedence. An automatic refresh cannot silently attach changed evidence to a reviewed claim. Flag the change for review. Invalidate outdated matches when the lookup names change. A failed refresh must report the error and keep any saved match.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
| --- | --- | --- | --- | --- | --- |
| Book evidence | Local import with dry run | Surname show and lineage card | Refresh selected lineages | Clear evidence independently | Preserve other sources, editorial text and statistics. No website writes. |
| Editorial meaning | Extend surname origin | Surname show and lineage card | Replace wording, status, category and sources through the same command | Clear editorial content independently | Keep old command forms and batch support. Require citations for a reviewed meaning. |

## Done when

- Tests cover all six display states, spelling variants, competing matches, two transcriptions, page mismatches, escaping, repeat imports, dry runs, edits, removal and failed refreshes.
- A keyboard user can open and close excerpts inside the card. The site has no example selector. Layout checks at phone and desktop sizes match the approved mock.
- Static and server builds work without a dictionary installed. Existing cards, sources and figures still render. The public repository contains only synthetic examples.
- The engine gate, web tests and builds pass. After cross-family review and the normal engine rollout, import the Czech lineages privately and check the actual cards, preserving uncertainty wherever the evidence is limited. No public deployment.

## Build

Write failing tests first, then implement and commit each task. Keep all examples synthetic. Use the existing workspace lock and sync for edits.

1. Local evidence and editorial controls in `engine/core/surnames.py`, `engine/adapters/cz/kotik.py`, `engine/__main__.py`, `engine/core/batch.py` and README. In `tests/test_surnames.py`, test_book_refresh checks dry runs, excerpts, stale evidence, repeat imports, failure and removal. test_book_batch checks editing and clearing. Register lifecycle coverage in `tests/test_cli_lifecycle.py`. Run `uvx --from pytest pytest -q tests/test_surnames.py tests/test_cli_lifecycle.py tests/test_kotik*.py`.
   Depends on: none.
2. Card in `engine/web/src/lib/surname.ts`, `src/components/SurnameSection.astro` and `src/i18n/` under the web directory. Test evidence states and safe highlighting in `scripts/surname.test.mjs`. Run `npm test`, `npm run build:ssr` and `npm run build:static` in the web directory.
   Depends on: 1.
3. Exercise the six states in a synthetic workspace at desktop and phone widths, save the built image beside the mock, and run `uvx --from pytest pytest -q`. After review and rollout, use the installed CLI to import the private Czech lineages and verify the cards on the preview site.
   Depends on: 2.
