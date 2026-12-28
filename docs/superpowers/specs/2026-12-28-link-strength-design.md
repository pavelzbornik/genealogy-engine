# Link strength and line ends on the ancestor charts

The pedigree poster draws no lines between people, and the pedigree on a person's page colours each ancestor by their own best evidence. A well documented stranger attached by a probable link therefore looks like an archive record, and so does everyone above them. Neither chart says why a line stops.

After this change the line between child and parent shows how well that step is known. Everyone behind an uncertain step gets a dashed card. Each line end gives a short reason.

It covers the pedigree poster (`export chart pedigree`) and the pedigree on a person's page, desktop and phone. All people in the mocks and tests are invented.

## Intended UI

The user approved these mocks on 2026-12-28. The left half of each image is today's chart.

![Poster](2026-12-28-link-strength/mock-poster.png)

The built poster, with the same people. One step rests on another tree here, to show a dotted line.

![Built poster](2026-12-28-link-strength/built-poster.png)

![Person page, desktop](2026-12-28-link-strength/mock-web-desktop.png)

![Person page, phone](2026-12-28-link-strength/mock-web-phone.png)

The built page, with the same family:

![Built page, desktop](2026-12-28-link-strength/built-web-desktop.png)

![Built page, phone](2026-12-28-link-strength/built-web-phone.png)

Sources: [mock-poster.html](2026-12-28-link-strength/mock-poster.html), [mock-web.html](2026-12-28-link-strength/mock-web.html). Tier: low, because it extends two existing charts and keeps their colours and type.

Brief: a relative should see at a glance which step is weak and what depends on it. Line pattern and words carry the meaning, and colour only repeats it.

### What differs from the mocks

1. **Dotted lines.** The mocks show solid and dashed only. The table below adds dotted.
2. **Reasons use only what is stored.** "Registers begin in 1786" is stored nowhere. The log does not say whether a search was for a baptism, so the text says "Last search 1838-1846: not found". "Not searched yet" becomes "No search recorded", because old searches may be missing from the log.
3. **The summary above the web chart is shorter.** Names stay in their basic form, so the sentence works in Czech and French: "8 of 18 known ancestors stand behind an uncertain step. Weakest step: Josiah Fenn, parents (probable). 8 people are behind it, 2 of them further back than this chart."
4. **No "What we checked" link.** That page is not approved.
5. **Reasons in the poster's last column stand inside the card,** because there is no room beside it. The mock puts one above a pair of cards.

## Lines and cards

| Best evidence of the link | Line | Label on the line |
|---|---|---|
| `doc` | solid green | none |
| `prob` | dashed ochre | probable |
| `fam` | dotted | family memory |
| `mh` | dotted | from another tree ("other tree" on the poster's line) |
| none, or only `unk` | dotted | no source |
| `fam` or none between two living people | thin solid grey | none |
| `fam` between the root person, their parents and their grandparents | thin solid grey | none |

- The last row was added on 2026-12-28, after the approval. In two real trees nearly every ancestor stood behind such a link, so dashing it would have hidden the steps that are really weak. The user chose to count it as known. A link there with no source at all stays uncertain unless both people are living.
- When father and mother have the same strength, one label stands on their shared line. Otherwise each branch has its own line and label.
- A card is dashed, with an italic name on the web, when no route of solid lines leads to that person from the person the chart starts at. An ancestor with a second, documented route therefore keeps a solid card, as in `report weak-links`. The report still lists family knowledge about the grandparents as weak, so a chart can show fewer uncertain people than the report.
- The line above an uncertain person still shows its own strength. A documented step behind a probable one is solid and leads to a dashed card.
- The legend lists only what the chart contains. The coloured underline and its legend go away. The poster's left bar keeps the lineage colours on solid cards. A dashed card has no bar, as in the mock.
- On the phone, each pair of parents has a heading with the strength as a word, as in the mock. If the two differ, each card carries its own word.

## Line ends

A line end is what `report line-ends` says it is: a deceased person on the direct line without an accepted father or mother. The chart draws a short end mark and "Line stops here". If only one parent is missing, the web says "Father not found" or "Mother not found". The poster keeps its card "father unknown" or "mother unknown" in that place, with the reason inside. The first reason that applies is shown:

1. every missing parent is marked with `person unnamed-parent`, and the mark may be shown: "The records name no father" (or mother, or parents);
2. an open research item waits for a reply: "Waiting for a reply";
3. an open item is in progress: "Research in progress";
4. an item was closed because the sources are exhausted: "Known sources exhausted";
5. the latest search linked to the person by ID was not found: "Last search 1838-1846: not found", or without years when the log has none;
6. there is another search linked by ID: "Searched, not solved yet";
7. an item is on the list to check: "On the research list";
8. the log has no search at all, by ID or name: "No search recorded".

Otherwise the end mark stands without a reason. The data does not say whether an item or search was about the parents, and the docs will say so. Item titles, next steps and log text never appear.

People outside the root person's direct line have no line-end report. A poster that starts from such a person shows line strength and dashed cards, and end marks without reasons. A person at the edge of a chart whose ancestors go further is not a line end and keeps the "+N" mark.

## Privacy

- **Hidden parent.** A person with a hidden parent has an accepted parent, so they are not a line end. The site shows its neutral placeholder there, and no end mark or reason.
- **Placeholders.** Restricted and living people come from the site's own mechanism, including the "Living person" label that is being built now. A placeholder has no link, end mark or reason, is never dashed and is not counted. The line to it is grey and makes no claim. Uncertainty still carries through to the people behind it.
- **Shared posters** have no end marks and no reasons anywhere, because a reason at one end and none at another would point to a hidden parent. No line leads to a blank slot with nobody behind it. A route through a restricted person does not count when the chart decides who stands behind an uncertain step, because a solid card would hint at that route.
- **Unnamed parents** follow the fan chart's rule: shown for births at least 100 years ago, or with `--public`. Otherwise the end has a mark without a reason.
- **Hidden searches and unpublished items.** The site gives no reason that rests on a search it hides or on a research item that is hidden or has no approved public title. It does not say "No search recorded" because of a hidden search either. The poster is private, so it uses all items.
- **Restricted birth.** The reason is left out, because the years of a search would give the birth year away.

## How it is built

- `engine/core/reports.py` stays the only place that decides strength, sound steps and line ends. The code behind `report weak-links` gets an optional start person, so a poster can start from anyone. The reports' output does not change.
- `sync` stores the results in two tables of the derived database: one row per parent link with its strength, and one row per line end with a reason code and years. Workspace files do not change. The site reads these tables and translates the codes.
- The site's privacy filter gets rules for both tables. A test fails if a hidden person's ID or reason comes through.
- The poster keeps its minimum type sizes. Marking never costs a generation or more than a quarter of the type size. What does not fit is left out in this order: the words on the lines, the reasons, the legend. The patterns, the dashed cards and the end marks always stay, and the command says what is missing.
- All texts exist in Czech, French and English. Screen readers get each step's strength and each reason as text.

Nobody creates or edits anything here, so there is no lifecycle table.

## Not included

- The fan charts, the couple chart, the hourglass, the book's plates and the status badges on lists and profiles. They keep showing a person's own best evidence.
- A field for a hand-written reason. If the generated reasons are too thin, it can follow as its own change.

## Done when

- On an invented family with one probable link, the poster and the web chart show that link dashed with its label, every card behind it dashed, and all other cards solid.
- The strengths equal those of `report weak-links` for the same family. The counts do too, apart from family knowledge about the root person's parents and grandparents. The line ends equal those of `report line-ends`.
- Tests cover every row of the line table, every reason, parents of different strength, a repeated ancestor with one sound route, family knowledge in the first two generations and behind them, and a chart that starts from someone outside the direct line.
- A restricted parent, a living parent and a restricted birth leave no name, ID, reason or search years in the page or in a shared poster.
- The person page reads correctly in black and white, by keyboard and at 390 px width, in all three languages.
- `built-*.png` stand beside the mocks, and `docs/couple-chart.md` and `docs/research-tracking.md` describe the lines and reasons.
- `uvx --from pytest pytest -q` and the web tests pass.

## Build

Two PRs, because `engine/web/` waits for the living-people fix.

1. **Strength, reasons and the poster.** `engine/core/reports.py`, `ancestry.py`, `pedigree_layout.py`, `couple_render.py`, `wing_charts.py`, `tests/test_link_strength.py`, `docs/couple-chart.md`. Depends on: #336 and #335.
2. **The person page.** The two derived tables, `sync`, the privacy filter, the page and its texts. Depends on: 1, and the living-people fix on `main`.
