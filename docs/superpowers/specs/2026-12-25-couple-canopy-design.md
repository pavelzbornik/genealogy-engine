# Canopy: a couple chart for many generations

The couple chart names five generations of ancestors on an A0 sheet and then runs out of room, because its names stand level beside the dots. `canopy` is a fourth organic variant of `couple`. Names run along the branches, the couple moves down as generations are added, and the sheet holds nine generations. A preview file shows the same couple at every depth, so the person who prints it can choose.

All people in this spec, the mock and the tests are invented.

## Intended UI

![Nine generations](2026-12-25-couple-canopy/mock.png)

Built, with another invented family: [built.png](2026-12-25-couple-canopy/built.png).

[Seven generations](2026-12-25-couple-canopy/mock-7.png), [five generations](2026-12-25-couple-canopy/mock-5.png), and the clickable [preview mock](2026-12-25-couple-canopy/mock.html).

Tier: low. The variant keeps the dots, colours, fonts and paper of the organic charts. The owner saw several rounds of drawings, rejected the ones that put shared ancestors in the centre, and approved this layout.

**Brief**

- The family is the subject. Repeated ancestors are a detail that a reader can look up.
- Ancestors get the room, descendants stay readable in rows.
- Every person who may be named has a name. Years give way first.

**Prior art:** skipped. The organic variants set the look, and the [explorer's implex spec](2026-12-07-tree-implex-design.md) reviews how other programs show repeated ancestors.

## Drawing

### The couple and the ancestors

- The couple stands slightly below the middle at four generations and about 70% down at nine. The position depends only on the number of generations drawn and on whether there are descendants.
- Ancestors fill the space above, the left partner's on the left, the right partner's on the right, the father before the mother. One step outwards is one generation.
- Each line gets room by the number of its ends, measured along the outer edge of the sheet and not by angle. The two partners' shares differ less than their numbers of ancestors do, so a small side does not shrink to a strip.
- Names and years run along the branch and are never upside down. The type grows when there are few people.
- Text gives way in this order: the years move to the name's line, the name breaks into given name and surname, the years go, the type shrinks to the floor, further given names go. If a name still has no place, the depth does not fit. The whole sheet uses up to 30% smaller type when that saves enough years.
- A year is printed only when it is recorded. The canopy never prints "~" with an earliest possible year.
- Each family keeps its colour. The line that hands down the surname is dark, and the four great-grandparent branches have soft tones of that colour. The place alone decides the tone, so it says nothing about a withheld person.
- Probable links are dashed, unknown parents are open dots, and withheld people follow the rules of the other organic variants.

### The descendants

One straight row per generation with level names, centred under the couple. A descendant with children has the name beside the dot, with the partner where there is room. The others have it below the dot, with the partner underneath. When the row is too full for that, their partners are left out before any name gets smaller.

### Repeated ancestors

- An ancestor couple is marked only when the sheet reaches it on two or more lines. At the last generation drawn, nothing points beyond the sheet.
- Both partners' shared ancestors and repeats inside one family are marked alike: a small circled number at every place. The couple is drawn in full once, at the place with the lowest number, as today. The other lines end there.
- Two parents share a number only when they stand together at every place. Someone who married twice has a number of their own.
- A list in the bottom left corner names each number and the generations at which it stands. When the corner is too low for all of them, the list says how many more there are and the report has them all.
- When the partners share ancestors on the sheet, a panel in the bottom right corner shows how each partner descends from them, person by person. It holds up to three couples, the nearest first. A couple that a partner reaches only through another shared couple comes after the others. `--no-link-panel` leaves it out. When it has no room, the chart leaves it out and says so in `warnings`.
- Nothing about repeated ancestors stands in the centre, and their lines are not drawn stronger.

## Options

```sh
python -I -X utf8 -m engine --root ./tree export chart couple I12 --variant canopy --generations 9 --descendants 3 --layout a0 -o wall.pdf
python -I -X utf8 -m engine --root ./tree export chart couple I12 --variant canopy --descendants 3 --layout a0 --preview -o preview.html
```

- `--variant canopy` belongs to `couple` only. Its layouts are `poster`, `page` and `a3` to `a0`.
- Without `--generations` it draws the deepest tree that fits, up to seven. An explicit number may go up to nine, and one that does not fit is refused, as today.
- The type floor is the paper's, but at most 8.5 pt. The names lie closer together than on the other charts, and the sheet is read from near.
- `--preview` writes one HTML file that works offline, with a button for each number of generations from three to the deepest that fits, up to nine. It opens at `--generations`, or at the depth the chart would choose. The page has zoom, and a switch for the link panel when there is one. Each depth states the number of people, the repeated ancestors and the size of the names. The file follows the same privacy rules as the chart, `--shared` and `--name-living` included. A `.pdf` path with `--preview` is refused.

The report gains `repeated_ancestors` (number, people, generations per partner), `years_left_out`, `link_panel` (true, false or null when there is nothing to show), and `previews` with `--preview`.

## Privacy

- A withheld person has no name, number or place in the list and the panel. On a shared chart a line with a withheld person in it does not appear in the panel, and the panel names the couple only when both partners have a line left.
- On a shared chart a repeat of a withheld person looks like any other end of a line.

## Code

- `canopy_layout.py`, new: places people and curves. It knows no names and reads no database.
- `canopy_chart.py`, new: names, list, panel, notes, the search for the depth, the report and the preview.
- The people come from `organic_chart._Selection`, with two small methods for the notes that the canopy words differently. Its other output does not change.
- Sheets are ordinary `couple_layout.Page` objects, written by `couple_render`.

## Lifecycle

The change adds no records that a user owns. The preview is a file, like every chart.

## Out of scope

The bowtie and the family bowtie in this style, the website, more than nine generations, and the "~" years on the other charts.

## Done when

1. `export chart couple --variant canopy` writes a PDF in all six layouts, with no type below the paper's floor and at most 8.5 pt as that floor.
2. On an invented family with about 600 ancestors in nine generations, A0 shows all nine, and everyone who may be named has a name.
3. No two texts overlap, no text covers a dot, no two branches cross, and nothing leaves the safe area, at every depth from three to nine.
4. The couple stands lower with each added generation, and each generation of descendants is on one level.
5. A couple shared at generation 7 has no mark, list entry or panel at six generations and has all three at seven.
6. A shared chart contains no name, date or number of a withheld person, the list and the panel included. A living name appears only with `--name-living`.
7. No "~" stands on a canopy sheet.
8. The preview has one entry per depth that fits, needs no network, and its people counts equal those of the charts.
9. An unknown or misplaced option returns `unsupported` with a plain reason. All other variants are byte-identical to `main`.
10. The nine-generation A0 chart is laid out in under 30 seconds and the preview in under 90.
11. `docs/couple-chart.md` describes the variant and the preview with a proof, and the full test suite passes.

## Build

Each task writes its failing tests first and ends with a commit. Everyone in tests and proofs is invented. Python 3.9 syntax, no new dependency. Gate: `uvx --from pytest pytest -q`.

1. **Layout.** `engine/core/canopy_layout.py`, `tests/test_canopy_layout.py`. Done when 3 (branches) and 4. Depends on: none.
2. **Chart.** `engine/core/canopy_chart.py`, `engine/core/organic_chart.py`, `engine/core/charts.py`, `engine/__main__.py`, `tests/canopy_fixture.py`, `tests/test_canopy_chart.py`. Done when 1, 2, 3, 5, 6, 7, 9 and 10. Depends on: 1.
3. **Preview and docs.** `engine/core/canopy_chart.py`, `docs/couple-chart.md`, `built.png`. Done when 8, 10 and 11. Depends on: 2.
