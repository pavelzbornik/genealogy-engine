# Chart catalogue: descendants, fans, lifelines, hourglass and winged views

The [couple chart](2026-12-19-couple-chart-design.md) was the first chart moved from the earlier standalone chart tool into the engine. This spec covers the rest of that tool's catalogue: nine chart styles. Each is reimplemented from a description of its behaviour, with no code, fixtures or artwork copied. All people and places in this document and its tests are invented.

## The catalogue

| Earlier style | Question it answers | Engine kind | Layouts | Slice |
| --- | --- | --- | --- | --- |
| Two-partner butterfly | Who were both partners' ancestors, and which children belong to this marriage? | `couple` (exists, unchanged). The extended couple is a new choice: `couple --descendants N` | poster, spread; extended: poster, page | 1 |
| Descendant tree | Who descends from this couple, family by family? | `descendants` | poster, page | 1 |
| Descendant fan | The same descendants as rings around the couple | `descendant-fan` | poster, page | 2 |
| Ancestor fan | One person's ancestors as rings | `fan` | poster, page | 2 |
| Lifelines | When did these people live, side by side? | `lifelines` | poster, page | 3 |
| Hourglass | One person's ancestors above and descendants below | `hourglass` | poster, page | 3 |
| Butterfly | One person's paternal and maternal lines as two curved wings | `bowtie --variant curved` | poster, page | 4 |
| Bowtie | One person's paternal and maternal lines as two rectangular wings | `bowtie` (default variant `rect`) | poster, page | 4 |
| Family bowtie | One person's ancestry, plus a partner and their shared descendants | `family-bowtie` | poster, page | 4 |
| Pedigree | One person's ancestors as a horizontal tree | `pedigree` | poster, page | 4 |

A bowtie or butterfly traces the two parental lines of one person. The couple chart traces the ancestry of both partners of a marriage. They are different questions and stay separate kinds. The family bowtie follows only the focus person's ancestry, and adds the chosen partner and their shared descendants below.

The book's ancestor fan and four-generation plates remain in the book. The web fan poster remains on the website. `fan` and `pedigree` add print exports with trim, bleed and minimum type, which neither has today.

## One interface

```python
from engine.core.charts import render_chart, CHART_KINDS

report = render_chart(con, workspace_root, "out.pdf", kind="descendants", person="I12", partner=None,
                      layout="poster", generations=None, descendants=None, variant=None,
                      audience="private", theme=None, locale=None)
```

- `render_couple_chart` keeps its signature and becomes `render_chart(kind="couple")`.
- The report has the same `report_version: 1` keys as the couple chart, plus `kind`. A kind or layout the engine cannot draw returns `unsupported` with a plain reason, never an exception.
- The CLI is `export chart <kind> <person> [--with <person>] [--layout poster|spread|page] [--generations N] [--descendants N] [--variant rect|curved|person] [--scope ancestors|descendants] [--continue] [--shared] [--theme T] [--locale L] -o out.pdf`. Options a kind does not use are rejected with a message naming the kinds that use them. In Python, `--continue` is `continue_sheets=True`.
- `page` is one A4 landscape page, 297 × 210 mm, with 3 mm bleed: the proportions of the approved designs. The 70 × 50 cm landscape poster has almost the same proportions (1.40 against 1.41) and carries the same composition at a larger size. Only the existing couple chart keeps `spread`, so nothing round or continuous crosses a book's fold.

## Visual language

The approved designs set the look of every new kind. They follow the book's Heirloom theme and the couple chart, and any book theme can restyle them through the same tokens.

- **Plate.** Paper ground. A centred serif title with a quiet sans subtitle under it, then a fine gold rule. At the foot, another gold rule, a sans caption on the left and the couple's surnames on the right in small, tracked gold capitals ("LAVERGNE / MOREL").
- **Cards.** A light box with a hairline border. The name is centred in serif, with the years centred below it in quiet sans. Places appear only on the poster and only when they fit. A narrow bar on the card's left edge carries its branch colour. The terracotta accent marks the first line (the father's side, or the first child's branch) and gold marks the second. People who married into the family get a grey bar. The focus person or couple gets the deeper paper tone and a bold name.
- **Unions.** A short dashed gold line with a "×" joins partners. Descent leaves the union from a small dot, runs down to a horizontal bar and drops to each child. Lines take the branch colour.
- **Numbers.** The new kinds print a family number only on a repeated person: the full card and each reference ("= Sosa 34"). The existing couple chart keeps its numbers.
- **Labels.** Branch labels sit in small tracked capitals in the branch colour ("BRANCHE DE RENÉ", "LAVERGNE", "FAURE"). A descendant family's closing label is a serif italic naming the surnames of the branch child's children: one ("Famille Perrin") or two ("Familles Vidal et Garnier"), and none when there are more. French elides before a vowel or h ("BRANCHE D’HÉLÈNE").
- **Kind-specific forms.** The descendant fan colours each child's branch as tints that lighten outward. It prints first names in the rings and a generation key in roman numerals beside them, with no partners. Lifelines put a decade axis at the top, year labels at the ends of each bar and a dashed marriage marker. The butterfly and bowtie draw parents in boxes and older generations as unboxed centred names, with curved or bracket connectors. The hourglass draws each marriage as a labelled band ("1921 × Marie-Thérèse Morel") with that marriage's children under it, and the last generation as unboxed first names. The ancestor fan and pedigree reuse the book's fan and four-generation plate styles, at print size.

The designs show invented relatives for illustration. Every chart draws only what the data holds. When the data needs more room than a design shows, the privacy rules, accurate unions, minimum type size and print limits win over the design.

## Shared rules

These rules apply to every kind and extend the couple chart's.

- **Selection.** People come from the synced database. A descendant view groups children under the exact union they belong to, at every generation: the children of both recorded parents, ordered by visible birth year and then by name. A child with one recorded parent sits under that parent's union with an unrecorded partner. A union is identified by its two people. Two separate unions of the same pair are drawn as one, and the report says so.
- **Repeats and cycles.** A person reached twice is drawn once and referenced elsewhere, as on the couple chart. A cycle in the recorded parentage, meaning a person who is their own ancestor, stops the traversal at the second visit. The report lists the cycle by person ids and the chart draws a repeat card there. A cycle is never treated as a shared ancestor.
- **Numbers.** Ancestor views use the book's K, Sosa or Ahnentafel numbers when the focus person has them, and chart numbers otherwise, as on the couple chart. Descendant views use d'Aboville numbers counted from the chart's root couple (1, 1.1, 1.2, 1.1.1). The footer says where the numbers start.
- **Privacy.** A private draft keeps a withheld person's position with a "Living person" or "Protected person" label. In descendant views, a withheld person's own descendants are not traversed. A shared rendition leaves no trace. Restricted people and the branches above or below them are omitted. A living ancestor's slot is blank and their ancestors stay. Living descendants are omitted with their descendants, and nothing is counted. Restricted events read as unknown in both audiences. Shared output passes `clearance_problems` before anything is written.
- **Hidden dates stay hidden everywhere.** Sort order, ring order, bar positions, axis limits, the "years" subtitle and inferred ranges use only dates the chart may print. A person whose dates are withheld, restricted or unknown sorts after the dated people, by name, and draws no bar. An estimate is drawn only for a person whose dates are not restricted, dashed and marked "~".
- **Legibility.** Every text is measured with the theme's font widths. The minimums are 10 pt on the poster and 7 pt on book pages, notes and legend included. A chart that does not fit drops a generation, switches to compact cards or continues on another sheet. It never shrinks the type below the minimum. Radial text runs along the ring or radially, and a wedge too narrow for its minimum-size label draws the number only. The legend lists numbers without names when that happens.
- **Print.** The TrimBox is the trim, with 3 mm bleed around it on every page. Fonts are embedded. The report's `print` block matches the PDF on every page.

## Kinds

### Couple chart with descendants (`couple --descendants N`)

The extended couple is a new choice next to the existing poster and spread, which stay as they are. It follows the first approved design. Each partner's parents frame the couple, and the union's children sit below with their partners and children. `N` counts descendant generations below the union, from 1 to 4. The default ancestor depth with `--descendants` is one generation: each partner's parents. Children sit under their parents' union at every level. A child's partner stands beside the child. A child with several unions shows each union's children under that union, with the partners in the order of the marriages: two partners stand on either side of the child. With three or more, the later partners stand further right, each joined to the child by its own dashed line above the row, with the union's children under the partner. The lone grandchild sits under its parents. The couple and their parents form the top band. The descendant tree fills the width below it, with the bands sharing the height in proportion to the space each needs. If the descendants do not fit at the minimum size, the chart keeps fewer descendant generations, and the report and footer point to a `descendants` chart for the rest.

### Descendant tree (`descendants`)

A top-down tree from a couple (`person` with `--with`, or `person` and their partner with the most shared children), or from one person across all their unions (`--variant person`, also used when the person has no partner). `--generations` counts the generations below the root. One row per generation, a box per person, partners joined by a union line, and children hanging from that line. Widths follow each subtree, so uneven sibling widths never overlap. With `--continue`, a subtree that does not fit at the minimum size is cut at a generation boundary. Its root gets a "continued on sheet 2" mark, and sheet 2 in the same PDF draws that subtree with "continued from sheet 1" and the same d'Aboville numbers. Subtrees cut at the same generation share a continuation sheet while they fit side by side. Without `--continue`, the chart shows the generations that fit and lists the cut points.

### Descendant fan (`descendant-fan`) and ancestor fan (`fan`)

Rings around a centre. The descendant fan gives each person an angular span proportional to the descendants they lead to, with at least the span its label needs, and groups children by union inside the parent's span. The ancestor fan splits each person's span between father and mother, with the classic 360° layout. Unknown and unnamed parents use the fan chart's hatching on the web. Repeats draw a referencing wedge. The ancestor fan defaults to 5 generations on the poster and 4 on a page. The descendant fan defaults to 3 descendant generations on a page and as many as fit on the poster. Every generation of the descendant fan is one ring of the same radii all the way round, and beyond a person without drawn descendants the further rings stay empty over their span.

### Bowtie and butterfly (`bowtie`)

The focus person in the centre, the father's ancestors to the left and the mother's ancestors to the right. `rect` reuses the couple chart's columns with one centre card. `curved` draws each side as a half ring around the centre (the butterfly). Siblings of the focus person are left out unless `--descendants` is used on `family-bowtie`.

### Family bowtie (`family-bowtie`)

The bowtie for the focus person, with the chosen partner beside them and the couple's shared descendants below, as in the couple chart's descendant band. The partner's own ancestors are not drawn. That is the question the couple chart answers.

### Pedigree (`pedigree`)

The focus person at the left and ancestors to the right in generation columns, with the couple chart's cards, repeats and continuations. It is the print counterpart of the book's four-generation plates, with as many generations as fit.

### Lifelines (`lifelines`)

One row per person, with a bar from the visible birth year to the visible death year on a shared year axis. By default the rows are the couple's parents, the couple and the union's children. `--scope ancestors` or `--scope descendants` widens that by `--generations`. Rows follow the same order as the tree: for descendants, by d'Aboville number; for ancestors, by generation and then by number. The axis runs from the earliest to the latest printable year, rounded to the decade. Dates that are only estimated draw a dashed bar end. A person with no printable dates gets a name row without a bar.

### Hourglass (`hourglass`)

The focus person in the middle. Ancestors go up in generation rows, father's line left of the mother's. Descendants go down by union. Each half uses its own numbering, so ancestors carry K or Sosa numbers and descendants carry d'Aboville numbers counted from the focus person.

## Slices

Each slice is one PR. Slice 1 is stacked on the couple chart PR, and the others are stacked on slice 1. Slices 2, 3 and 4 add separate modules. Each touches the shared `charts.py` registry, the CLI choices and the guide in its own section, and conflicts there are resolved at rebase.

1. The `charts.py` registry and `render_chart`, the shared plate and card style, descendant selection by union, the extended couple (`couple --descendants N`) and the `descendants` kind with continuation sheets. Status: built in `charts.py`, `chart_plate.py`, `descendants.py` and `descendant_layout.py`. The guide's table covers the slice 1 kinds.
2. The radial layout and renderer: `descendant-fan` and the print export of the ancestor `fan`. Status: built in `radial.py`, `descendant_fan.py` and `ancestor_fan.py`, with wedges and rotated text added to the shared renderer. The ancestor fan selects its ancestors through slice 4's `couple_chart.walk_ancestors`.
3. The time axis and the hourglass: `lifelines` and `hourglass`. Status: built in `lifelines.py`, `hourglass.py` and `time_charts.py`, with `--scope` on the CLI. Lifelines default to the couple's parents, the couple and their children, and `--scope` widens that, as the approved design shows. `--continue` carries lifelines onto further sheets. The hourglass takes `--generations` up and `--descendants` down, 2 each by default.
4. Winged and horizontal kinds: `bowtie` with its `rect` and `curved` (butterfly) variants, `family-bowtie` and the print export of `pedigree`. Then the guide's catalogue table, with a proof of every kind from the Lavergne–Morel family. Status: built in `ancestry.py`, `wing_layout.py`, `pedigree_layout.py` and `wing_charts.py`, on the couple chart's ancestor walk (`couple_chart.walk_ancestors`). The guide has the catalogue table, with a proof image of every kind in `2026-12-20-chart-catalogue/`, rendered from the shared Lavergne–Morel renditions once all four slices were stacked.

Every slice compares each actual render with its approved design at the same size and lists material deviations in its PR.

## Test families

- The Lavergne–Morel and Řezníček families from `tests/couple_fixture.py`, given a fresh synthetic extension: married children and grandchildren on both sides, great-grandchildren with death dates so a shared fan has publishable rings, a remarriage in the second generation, a lone grandchild, siblings with very uneven numbers of descendants, a restricted grandchild, a living great-grandchild and a restricted birth event. The existing couple chart tests keep the unextended family.
- The 16-person proof (Adam, Bea, Lena, Nils, Cara, Pete and Quinn) for union switching: for Adam and Bea, the descendants are exactly Cara, Dan, Pete and Quinn, with Quinn under Cara and Pete. For Adam and Lena, only Max.
- A cycle: an invented person recorded as their own grandparent.
- A focus filter: charting Cara keeps both her parental lines even though Dan is not drawn.
- The synthetic 3,000-person tree for broad and deep cases: a descendant tree with continuation sheets, a lifelines chart at full depth and a fan at the minimum size.

## Done when

- `uvx --from pytest pytest -q` passes.
- Every kind in the catalogue table renders the French family to PDF in each of its layouts, in a private draft and a shared rendition. PyMuPDF measures the smallest type at 10 pt or more on posters and 7 pt or more on pages, finds no text outside the safe area and no overlapping text. pypdf finds a TrimBox 3 mm inside the BleedBox on every page.
- For Adam and Bea, `couple --descendants 2` and `descendants` draw exactly Cara, Dan, Pete and Quinn below the couple, with Quinn under Cara and Pete. For Adam and Lena, they draw only Max.
- No shared rendition contains a withheld person's name, a placeholder, a count of omitted people or a date the private draft would hide. A test moves a restricted person's birth year and checks that no shared PDF of any kind changes.
- The cycle fixture renders with the cycle reported and terminates.
- `docs/couple-chart.md` becomes a chart guide covering every kind, with the catalogue table and a proof image for each kind.
