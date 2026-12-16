# Estimated coverage of French surname births

## Intended UI

[Mock](2026-12-16-insee-coverage/mock.html) · ![Screenshot](2026-12-16-insee-coverage/mock.png)

Low tier. Keep the existing national total, map, chart and origin card. Show a short estimate below the total and list births in the tree divided by published births, with a percentage, beside each listed département. Separate unknown birthplaces and omit that sentence when none are missing. Use local number formats. A zero numerator is a valid result. Omit ratios for unavailable or suppressed totals. Leave Czech resident counts alone.

## Counting rules

Use the current synced tree each time a lineage page is built. Count each connected person once, using a nonblank maiden surname before the current surname. Compare with the card’s lookup spellings using the INSEE importer’s case and accent rules.

Follow the [INSEE surname file](https://www.insee.fr/fr/statistiques/3536630). Include metropolitan births from 1891 through 2000, excluding people born before 1946 who died before 1972. Include Guadeloupe, Martinique, Guyane, Réunion and Saint-Pierre-et-Miquelon from 1900 through 2000. Exclude known foreign births and report missing birthplaces separately. Anonymous counts support an estimate only.

## Done when

Test surname variants, disconnected relatives, date boundaries, overseas codes, missing places and suppression with synthetic data. Check narrow and wide layouts, the unchanged Czech card and the private French totals after sync.
