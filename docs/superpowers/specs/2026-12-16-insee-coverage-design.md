# Estimated coverage of French surname births

## Intended UI

[Mock](2026-12-16-insee-coverage/mock.html) · ![Screenshot](2026-12-16-insee-coverage/mock.png)

Low tier. Keep the existing national total, map, chart and origin card. Show a short estimate below the total and list births in the tree divided by published births, with a percentage, beside each listed département. State how many births lack a known department and explain the assumption for unknown countries. Omit this note if all departments are known. Use local number formats. A zero numerator is a valid result. Omit ratios for unavailable or suppressed totals. Leave Czech resident counts alone.

## Counting rules

Use the current synced tree each time a lineage page is built. Count each connected person once, using a nonblank maiden surname before the current surname. Compare with the card’s lookup spellings using the INSEE importer’s case and accent rules.

Follow the [INSEE surname file](https://www.insee.fr/fr/statistiques/3536630). Include metropolitan births from 1891 through 2000, excluding people born before 1946 who died before 1972. Include Guadeloupe, Martinique, Guyane, Réunion and Saint-Pierre-et-Miquelon from 1900 through 2000. Exclude known foreign births. For missing locations, assume metropolitan France for the national estimate and apply the same date exclusions. Count a birth by département only with a known French location. Never write an assumed location into the tree. Anonymous counts support an estimate only.

## Done when

Test surname variants, disconnected relatives, date boundaries, overseas codes, missing places and suppression with synthetic data. Check narrow and wide layouts, the unchanged Czech card and the private French totals after sync.

## Build

Use synthetic examples, write failing tests first and commit each task.

1. In engine/web/src/lib/inseeCoverage.ts and scripts/surname.test.mjs, test connected births against the counting rules and suppression. Run `node --test scripts/surname.test.mjs` from engine/web. Depends on: none.
2. Connect lineages.ts, surname.ts, SurnameSection.astro and the three dictionaries. Test French percentage formatting and unchanged resident figures. Update README.md. Depends on: 1.
3. Run `npm test`, `npm run build:ssr` and `npm run build:static` in engine/web. Compare the synthetic built.png to the mock. Run `uvx --from pytest pytest -q` at the root before push, review, squash merge and verify the private rollout. Depends on: 2.
