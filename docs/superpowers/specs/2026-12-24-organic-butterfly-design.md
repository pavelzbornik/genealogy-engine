# Organic variants of the butterfly, the family bowtie and the couple chart

The branch tree draws people as dots on tapering coloured branches. This spec brings that look to three charts, `bowtie`, `family-bowtie` and `couple`, in three variants. Whoever prints the chart chooses one. Today's variants stay as they are.

All families in this spec, the mock and the tests are invented.

## Intended UI

![The nine charts, three A4 pages and the special cases](2026-12-24-organic-butterfly/mock.png)

Live: [mock.html](2026-12-24-organic-butterfly/mock.html). Each drawing is also a file of its own in that folder.

Built, with the same family: [built.png](2026-12-24-organic-butterfly/built.png).

Tier: low. The variants extend the printed look of the branch tree, so there was no concept round. The owner saw three directions, asked for all of them with a choice, and added the couple chart.

**Brief**

- Someone prints one person's family for a wall or an album and wants it to look like a tree, not a form.
- Colour shows four family lines, and thickness shows how much of each line is known.
- Every person who may be named has a name. A sheet that cannot do that shows fewer generations.
- The plate, type floors, fonts and paper colour are those of the chart catalogue.

**Prior art:** skipped. The branch tree already set the look and has its own review of prior art.

## Choosing a variant

| `--variant` | Distance from the centre | Shape |
|---|---|---|
| `wings` | one step per generation | two wings |
| `time` | birth year, an arc every 50 years | two wings |
| `tree` | birth year, an arc every 50 years | the ancestors rise as a crown |

`bowtie` keeps `rect` as its default and `curved` next to it. `family-bowtie` and `couple` get the option for the first time, with today's drawing as the default under the name `boxed`. `CHART_KINDS` lists the variants with one sentence each, so an app can offer the choice.

These are variants and not new kinds because they answer the same question with the same people. The output of `rect`, `curved` and `boxed` stays byte-identical.

The organic couple chart prints as a poster or one A4 page, with or without `--descendants`. It refuses the two-page `spread`, because branches and names would run into the fold.

## Drawing

- **Branch width** follows the number of lines that end in the branch, by the branch tree's rule. The widest branches lead to the most known ancestors.
- **Colour.** Four lines have a colour each. On the butterfly and the family bowtie they are the person's grandparents, and the person and the parents are the dark trunk. On the couple chart they are the partners' parents, and the couple is the trunk. Descendants share one green, and their heading counts only the people drawn.
- **Room.** Each line gets an angle that grows with its number of ends. The father always comes before the mother. The sectors never overlap, so branches do not cross.
- **Names.** Ancestors carry full name and years, because each has a different surname. Descendants carry their partners too where there is room, and shrink to first name and birth year where there is not. The surname that starts each coloured line stands beside it in serif with the number of known ancestors.
- **The couple on the family bowtie.** The person stands in the centre and the partner directly below, joined by a dark line marked with the year of the marriage. The descendants leave from the partner downwards, in birth order from left to right. The two wings end above that fan.
- **The couple chart.** The marriage is the centre. The partners stand left and right of it, and the gap between them grows with their names. Each partner has one wing, or one half of the crown on `tree`. The children leave downwards from the middle of the line between them. Without `--descendants` the chart shows the children, as today. A couple without drawable children uses the whole height for the ancestors. Another marriage of a partner is named in the footer, by today's rule for what it may say.
- **Beyond the sheet.** When recorded ancestors or descendants do not fit, the footer says how many people follow. The report lists them under `continued`, as today.

### Special cases

| Case | Private draft | Shared chart |
|---|---|---|
| Probable link | dashed branch | the same |
| Person drawn elsewhere | open dot in the line's colour, "see" with the number, and the number at the first place | the same |
| Unknown parent | grey open dot, "father unknown" | the branch ends |
| Unnamed parent | grey open dot with today's label | today's rule for shared charts |
| Living or protected ancestor | grey dot | the branch ends, or runs on without a dot when ancestors above a living person are drawn |
| Living or protected descendant | grey dot, nobody below | left out with everyone below |
| Unknown birth year | estimated position | the same |

A person whose birth is restricted stands at an estimated year worked out without their own date. The estimate for an ancestor is the child's year minus 30, and for a descendant the parent's year plus 28. No estimate is printed. A line about living people stands on every shared chart with descendants, so it does not tell whether there are any.

## How many generations

The chart tries a few widths of the wings and distances between dot and name, and takes the first layout in which everyone who may be named has a name. Names that found no place get a second try after the others have shrunk to fit. When a name is still missing in every layout, the chart drops one generation at a time, first of ancestors and then of descendants, so that the two stay in balance. The children go last. An explicit `--generations` that does not fit is refused, as today.

Measured with the prototype on an invented tree without any missing ancestor, at 10 pt on the poster and 7 pt on A4:

| Chart | Today, at most | `wings` | `time` | `tree` |
|---|---|---|---|---|
| `bowtie`, poster | 5 | 6 | 6 | 5 |
| `bowtie`, A4 | 4 | 5 | 5 | 4 |
| `family-bowtie`, poster | 5 up, 1 down | 5 up, 3 down | 5 up, 3 down | 5 up, 3 down |
| `family-bowtie`, A4 | 3 up, 1 down | 5 up, 3 down | 4 up, 3 down | 4 up, 3 down |
| `couple`, poster | 4 up, 2 down | 4 up, 3 down | 4 up, 3 down | 4 up, 3 down |
| `couple`, A4 | 2 up, 1 down | 4 up, 3 down | 4 up, 3 down | 3 up, 3 down |

The couple chart counts generations above each partner, so four hold as many people as five on the butterfly. On the poster the organic couple chart gains descendants but no ancestors. Today's two-page spread also holds four, which the organic chart fits on one A4 page. Without children `wings` and `time` reach five.

At six generations the `tree` butterfly names 118 of 126 ancestors, so it prints five. Seven generations do not fit the poster in any variant. A tree with long names can hold fewer.

Without `--generations` the organic variants start from six ancestor generations on `bowtie` and five on the other two. Without `--descendants` the family bowtie starts from three and the couple chart shows the children.

## Code

- `organic_layout.py`, new: people to dots and curves for the three shapes. It knows no names and reads no database.
- `organic_chart.py`, new: the sheet, names, labels, arcs and the search for a layout that fits.
- The couple chart is the butterfly with a marriage in the centre in place of a person, so it needs no layout of its own.
- `ancestry.py`, `couple_chart.py` and `descendants.py` select the people as today. Privacy, repeats, cycles and numbers come from there.
- `branch_names.place` takes the reach of a name as an argument, with today's value as the default. The code that places a branch label and the code that cuts arcs at texts move out of `branch_chart._Sheet` into functions both charts call. The branch tree's output stays byte-identical.

The family-name poster work also touches `branch_chart.py`. That thread hears about the move before it starts, and whoever merges second rebases.

## Other charts

| Chart | Suits it? | Why |
|---|---|---|
| Descendants | yes | The green fan alone, over the whole sheet, with a colour per child. |
| Hourglass | partly | `tree` on the family bowtie is close to it. The hourglass also separates several marriages, which one fan does not show. |
| Descendant fan, ancestor fan | no | They are round already and use the whole ring for text. |
| Pedigree | no | It is for looking things up. Numbers and places need the cards. |
| Lifelines | no | Its bars show whole lives, and a dot shows only a birth. |

None of these is part of this work.

## Out of scope

Paper sizes other than the poster and A4, the book spread, the website, books, and the other charts above.

## Done when

1. `export chart bowtie`, `family-bowtie` and `couple` write a PDF for each of `wings`, `time` and `tree`, as poster and page, with no type below 10 pt and 7 pt.
2. The HTML of `rect`, `curved`, the default `family-bowtie`, the default `couple` in all its layouts and `branch-tree` is byte-identical to `main` for the test families, private and shared.
3. Every person who may be named and has a dot has a name, on the invented family of the mock and on a tree without gaps.
4. No two branches cross, no name, the partners' included, covers a dot, a branch or another name, and nothing leaves the safe area.
5. On the full invented tree the depths reach at least those in the table above.
6. A shared chart contains no name, date, number or dot of a withheld person. An unknown and a protected parent give the same drawing.
7. Changing a restricted birth date does not move any dot.
8. A probable link is dashed, a repeated ancestor refers to a number that is on the sheet, and a cycle ends and is reported.
9. An unknown variant, and an organic couple chart with `--layout spread`, return `unsupported` and name what is valid. An explicit depth that does not fit is refused.
10. A chart of a full tree is laid out in under 30 seconds.
11. `docs/couple-chart.md` describes the variants with a proof of each, and the full test suite passes.
