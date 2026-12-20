# Couple charts

A couple chart puts one couple in the middle of the sheet. The left partner's ancestors spread to the left in generation columns, and the right partner's ancestors spread to the right. The children of that union are listed under the couple. The same composition prints as a 70 × 50 cm landscape poster or as two facing A4 pages for a book.

```sh
python -I -X utf8 -m engine --root ./tree export chart couple I12 -o couple-poster.pdf
python -I -X utf8 -m engine --root ./tree export chart couple I12 --with I13 --layout spread --generations 2 -o family-view.pdf
python -I -X utf8 -m engine --root ./tree export chart couple I12 --layout spread --shared -o couple-shared.pdf
```

A `.pdf` output renders through WeasyPrint, like the book. Any other extension writes the HTML only, which is useful as a quick preview. The command prints a JSON report. It lists the generations shown, the lines that continue beyond the sheet, the smallest type size, the print trim and bleed, and privacy counts. The report is for the author. The artwork itself never prints the counts.

## Choosing the couple

Pass one partner's person ID. Without `--with`, the chart uses the partner who shares the most children with them. Pass `--with` to chart an earlier or later marriage instead. Only children of both partners count as children of the union. Another union appears as one line under the partner, for example "also × Terezie Malá 1914 · 1 child".

When the couple are a father and mother in the workspace's ancestor numbering, the chart prints the book's numbers (K, Sosa or Ahnentafel). A reader can then find each person in the book's ancestor register. For any other couple, the chart numbers the positions from the couple's children: the left partner is 2, the right partner 3, and the parents of n are 2n and 2n+1. These numbers use a different prefix (č., n°, no.) and a footer note explains them.

## Depth and legibility

Every text is measured at final size with the theme's font widths before anything is placed. Book pages keep all text at 7 pt or larger, notes and legend included. The poster keeps every label at 10 pt or larger. Without `--generations`, the chart shows as many generations as fit at those sizes, up to six on the poster and four on a spread. For a dense tree the poster first switches to compact cards. These put the number and years on one line and leave out places. If that is not enough, it shows fewer generations. With an explicit `--generations`, a chart that does not fit is refused, and the message names the depth that does fit. The subtitle and the report state the generations actually drawn, so a family with one recorded generation reads "1 generation of ancestors" whatever depth was asked for. A small tree grows: on the poster the couple's names reach about 49 pt and their parents' 42 pt, and the figure stays centred. Two or three rows of people still leave part of a 70 × 50 cm sheet empty, and the report then suggests the A4 spread or the extended couple with descendants.

A person at the edge with recorded ancestors beyond it carries a "+N" mark, and the footer lists where lines continue. To follow one of them, chart that person's parents as a couple.

A person reached on several lines, such as a couple both partners descend from or a cousin marriage further back, is drawn once at the lowest number and marked ×2. The other places hold a dashed card that names that number, for example "= K 34".

Use two generations (`--generations 2`) for a family view at the start of a chapter. Use four for a reference spread. The poster is the detailed chart.

## Privacy

A chart follows the same rule as the book. A person is withheld if they are living or carry a privacy restriction, such as a GEDCOM `RESN`.

- The default private draft keeps a withheld person's position with a "Living person" or "Protected person" label and nothing else. It shows no name, dates, place or inferred year. A withheld partner keeps their place on the chart. The chart then uses the workspace name as its title and leaves out the marriage year and place.
- `--shared` is for a rendition that other people will see. It names and dates no withheld person. When a drawn person has at least one recorded parent, both parent slots appear. A parent who is unknown, living or restricted is the same empty slot, with no name, number, date or label. A restricted parent's own ancestors are left out. A living parent's ancestors stay, as the privacy rules require. A person with no recorded parent gets no slots. The arrangement of empty slots can therefore show that a parent relationship is recorded without saying whose. The maintainer accepted this exception. Continuation marks and the recorded depth leave out withheld branches. Other unions show the spouse's name without a child count. A couple with a withheld partner has no shared chart, and the command refuses it.

Before a shared file is written, the chart runs the engine's clearance check (`publication_privacy.clearance_problems`) on its HTML. If a withheld person's name or a proof-only label is found, the export raises `SharedEditionBlocked` and writes nothing. The report's `clearance` field is an empty list when the check passed.

An event the source restricted, such as a birth marked `RESN` in GEDCOM, reads as unknown in both audiences. The chart shows neither its year nor its place, and no estimated year stands in for it.

Withheld children are never drawn or counted on the artwork. The children's heading says "Children named on this chart", so readers don't take the list as complete. An unnamed-parent flag shows as a hatched "father not named" slot only under the fan chart's 100-year rule.

Review the chart before sharing it, as you would a book.

## Print files

| Layout | Trim | Bleed | Pages | Safe margin |
| --- | --- | --- | --- | --- |
| `poster` | 700 × 500 mm, landscape | 3 mm | 1 | 14 mm |
| `spread` | 210 × 297 mm per page | 3 mm | 2, a left and a right page | 13 mm outside, 14 mm each side of the fold |

The paper colour fills the bleed. Lines may cross the fold of a spread, but text stays out of the 14 mm zone on each side of it. Fonts are embedded in the PDF. The chart uses the book themes (`--theme heirloom`, `nocturne`, `atlas` or a custom theme file). The language follows the workspace locale unless you pass `--locale cs`, `fr` or `en`.

## From Python

```python
from engine.core.couple_chart import render_couple_chart, SUPPORTED_LAYOUTS

report = render_couple_chart(con, workspace_root, "poster.pdf", partner_a="I12", partner_b=None,
                             layout="poster", generations=None, theme=None, locale=None, audience="private")
```

`report["report_version"]` is 1. `report["generations"]` is the number of ancestor generations drawn and `report["requested_generations"]` the depth that was asked for, or the layout's default. It changes when a key changes meaning or is removed. `report["print"]` holds `trim_mm`, `bleed_mm`, `pages` and the PDF path. `report["privacy"]` holds the withheld, restricted, living and hidden unnamed-parent counts. A layout name outside `SUPPORTED_LAYOUTS` returns a report whose `unsupported` field explains it instead of raising.
