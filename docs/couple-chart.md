# Charts

The engine prints family charts as a 70 × 50 cm landscape poster, as one A4 landscape page or, for the couple chart, as two facing A4 pages for a book. Every chart follows the same privacy rules as the book and keeps its type at a legible size. This guide starts with the couple chart, the first kind, and then covers the kinds that share its plate.

| Kind | Question it answers | Command | Layouts |
| --- | --- | --- | --- |
| Couple chart | Who were both partners' ancestors, and which children belong to this marriage? | `export chart couple` | poster, spread, A3 to A0 |
| Extended couple | Who are the couple's parents, and who descends from their union? | `export chart couple --descendants N` | poster, page |
| Descendant tree | Who descends from this couple, family by family? | `export chart descendants` | poster, page |
| Lifelines | When did these people live, side by side? | `export chart lifelines` | poster, page |
| Hourglass | Who came before one person, and who came after them, marriage by marriage? | `export chart hourglass` | poster, page |
| Descendant fan | The same descendants as rings around the couple | `export chart descendant-fan` | poster, page |
| Ancestor fan | One person's ancestors as rings | `export chart fan` | poster, page |
| Bowtie and butterfly | Who are one person's paternal and maternal ancestors? | `export chart bowtie [--variant curved]` | poster, page |
| Family bowtie | Who are one person's ancestors, and who descends from one of their marriages? | `export chart family-bowtie` | poster, page |
| Pedigree | Who are one person's ancestors, read left to right? | `export chart pedigree` | poster, page |
| Branch tree | Who was born with one family name, and which branch does each person belong to? | `export chart branch-tree` | poster, page, A3 to A0 |

The [chart catalogue spec](superpowers/specs/2026-12-20-chart-catalogue-design.md) describes each kind, and the [catalogue](#catalogue) below has a proof of each.

## The couple chart

A couple chart puts one couple in the middle of the sheet. The left partner's ancestors spread to the left in generation columns, and the right partner's ancestors spread to the right. The children of that union are listed under the couple. The same composition prints as a 70 × 50 cm landscape poster or as two facing A4 pages for a book.

```sh
python -I -X utf8 -m engine --root ./tree export chart couple I12 -o couple-poster.pdf
python -I -X utf8 -m engine --root ./tree export chart couple I12 --with I13 --layout spread --generations 2 -o family-view.pdf
python -I -X utf8 -m engine --root ./tree export chart couple I12 --layout spread --shared -o couple-shared.pdf
```

A `.pdf` output renders through WeasyPrint, like the book. Any other extension writes the HTML only, which is useful as a quick preview. The command prints a JSON report. It lists the generations shown, the lines that continue beyond the sheet, the smallest type size, the print trim and bleed, and privacy counts. The report is for the author. The artwork itself never prints the counts. A kind, layout or option that does not apply returns a report with an `unsupported` reason and exit code 2.

## Choosing the couple

Pass one partner's person ID. Without `--with`, the chart uses the partner who shares the most children with them. Pass `--with` to chart an earlier or later marriage instead. Only children of both partners count as children of the union. Another union appears as one line under the partner, for example "also × Terezie Malá 1914 · 1 child".

When the couple are a father and mother in the workspace's ancestor numbering, the chart prints the book's numbers (K, Sosa or Ahnentafel). A reader can then find each person in the book's ancestor register. For any other couple, the chart numbers the positions from the couple's children: the left partner is 2, the right partner 3, and the parents of n are 2n and 2n+1. These numbers use a different prefix (č., n°, no.) and a footer note explains them.

## Depth and legibility

Every text is measured at final size with the theme's font widths before anything is placed. Book pages keep all text at 7 pt or larger, notes and legend included. The poster keeps every label at 10 pt or larger. Without `--generations`, the chart shows as many generations as fit at those sizes, up to six on the poster and four on a spread. For a dense tree the poster first switches to compact cards. These put the number and years on one line and leave out places. If that is not enough, it shows fewer generations. With an explicit `--generations`, a chart that does not fit is refused, and the message names the depth that does fit. The subtitle and the report state the generations actually drawn, so a family with one recorded generation reads "1 generation of ancestors" whatever depth was asked for. The couple poster also spaces itself by the tree's size. It tries three spacing profiles in turn and keeps the first one that fits with type at standard size or larger:

- **Airy**, for a sparse tree: 26 mm between generations, 44 mm between the partners, 25 mm between stacked parents and 8 mm card padding. Lines are looser and register numbers smaller than names. The other-union note, the union rule, the children's heading and the children's cards each get room of their own.
- **Roomy**: about halfway between airy and compact.
- **Compact**: the earlier spacing. A dense tree lands here, so it keeps its depth and its type floors.

The A4 spread always uses compact spacing. A small tree's type also grows: on an airy poster, the couple's names reach about 40 pt and their parents' about 34 pt, and the figure stays centred. When the figure still uses less than half the poster's height, the report suggests the A4 spread or the extended couple with descendants.

A person at the edge with recorded ancestors beyond it carries a "+N" mark, and the footer lists where lines continue. To follow one of them, chart that person's parents as a couple.

A person reached on several lines, such as a couple both partners descend from or a cousin marriage further back, is drawn once at the lowest number and marked ×2. The other places hold a dashed card that names that number, for example "= K 34".

Use two generations (`--generations 2`) for a family view at the start of a chapter. Use four for a reference spread. The poster is the detailed chart.

## Privacy

A chart follows the same rule as the book. A person is withheld if they are living or carry a privacy restriction, such as a GEDCOM `RESN`.

- The default private draft keeps a withheld person's position with a "Living person" or "Protected person" label and nothing else. It shows no name, dates, place or inferred year. A withheld partner keeps their place on the chart. The chart then uses the workspace name as its title and leaves out the marriage year and place.
- `--shared` is for a rendition that other people will see. It names and dates no withheld person. When a drawn person has at least one recorded parent, both parent slots appear. A parent who is unknown, living or restricted is the same empty slot, with no name, number, date or label. A restricted parent's own ancestors are left out. A living parent's ancestors stay, as the privacy rules require. A person with no recorded parent gets no slots. The arrangement of empty slots can therefore show that a parent relationship is recorded without saying whose. The maintainer accepted this exception. Continuation marks and the recorded depth leave out withheld branches. Other unions show the spouse's name without a child count. A couple with a withheld partner has no shared chart, and the command refuses it.

Before a shared file is written, the chart runs the engine's clearance check (`publication_privacy.clearance_problems`) on its HTML. If a withheld person's name or a proof-only label is found, the export raises `SharedEditionBlocked` and writes nothing. The report's `clearance` field is an empty list when the check passed.

An event the source restricted, such as a birth marked `RESN` in GEDCOM, reads as unknown in both audiences. The chart shows neither its year nor its place.

Withheld children are never drawn or counted on the artwork. The children's heading says "Children named on this chart", so readers don't take the list as complete. An unnamed-parent flag shows as a hatched "father not named" slot only under the fan chart's 100-year rule.

`--name-living` names living people on a private couple chart, in every style and with or without `--descendants`. It works as on the [branch tree](#branch-tree): protected people stay unnamed, the footer says that the sheet is for the family only, and the option cannot be combined with `--shared`. The report then has `living_named`, the number of living people named.

Review the chart before sharing it, as you would a book.

## Print files

| Layout | Trim | Bleed | Pages | Safe margin |
| --- | --- | --- | --- | --- |
| `poster` | 700 × 500 mm, landscape | 3 mm | 1 | 14 mm |
| `a3`, `a2`, `a1`, `a0` | 420 × 297, 594 × 420, 841 × 594 or 1189 × 841 mm, landscape | 3 mm | 1 | the poster's, scaled |
| `spread` | 210 × 297 mm per page | 3 mm | 2, a left and a right page | 13 mm outside, 14 mm each side of the fold |
| `page` | 297 × 210 mm, landscape | 3 mm | 1, or one per continuation sheet | 10 mm |

The A sizes of the couple chart are the poster drawn for other paper: the same composition, with type of at least 8 pt on A3, 9 on A2, 10 on A1 and 11 on A0. A larger sheet therefore holds more generations, up to seven on A1 and A0. The boxed extended couple has no A sizes. For a couple with descendants on A3 to A0, use an [organic variant](#organic-variants):

```sh
python -I -X utf8 -m engine --root ./tree export chart couple I12 --variant wings --descendants 3 --layout a0 --name-living -o wall.pdf
```

The paper colour fills the bleed. Lines may cross the fold of a spread, but text stays out of the 14 mm zone on each side of it. Fonts are embedded in the PDF. The chart uses the book themes (`--theme heirloom`, `nocturne`, `atlas` or a custom theme file). The language follows the workspace locale unless you pass `--locale cs`, `fr` or `en`.

## Descendant views

The extended couple and the descendant tree draw a family downwards. Both use the plate of the approved designs: a centred serif title with a sans subtitle and a gold rule, cards with the name centred in serif and the years below it, and a gold rule at the foot with a caption and the couple's surnames ("LAVERGNE / MOREL"). The bar on a card's left edge shows its branch. The first child's branch is terracotta, the second gold, and so on in turn. People who married into the family have a grey bar, and the couple at the root have a deeper paper tone and bold names. A dashed gold line with a "×" joins partners, and each union's children hang from a dot below the "×".

```sh
python -I -X utf8 -m engine --root ./tree export chart couple I12 --descendants 2 --layout page -o family-page.pdf
python -I -X utf8 -m engine --root ./tree export chart descendants I12 --layout poster -o descendants.pdf
python -I -X utf8 -m engine --root ./tree export chart descendants I12 --layout page --continue -o descendants-book.pdf
python -I -X utf8 -m engine --root ./tree export chart descendants I30 --variant person --shared -o one-person.pdf
```

### Who is drawn

Children sit under the exact union they belong to, at every generation. A child of both recorded parents sits under that pair. A child with one recorded parent sits under that parent with an unrecorded partner, which a private draft labels "other parent unrecorded". A person's partners stand beside them in the order of the marriages: one partner on the right, two partners on either side. With three or more, the first partner stands on the right as usual and the later ones stand further right. Each later partner is joined to the person by a dashed line above the row with its own "×", and that union's children hang from the partner's card. Siblings follow their printable birth year and then their name. A person whose dates are withheld, restricted or unknown comes after the dated siblings, by name. Two records of the same pair, such as a civil and a religious marriage, are one union, and the report lists the pair under `merged_unions`.

A person reached twice, for example a descendant who marries another descendant, is drawn once, at the place the drawing order reaches first. The chart's depth follows those places, so a person drawn deeper on one branch than on another sets the depth. When a sheet keeps fewer generations than the data has, the chart selects again at that depth, so every repeat card refers to a card on the sheet. The other place holds a repeat card such as "= 1.2.1". A cycle in the recorded parentage, where a person is their own ancestor, ends at the second visit with a repeat card, and the report lists it under `cycles` by person IDs.

### Numbers

Descendant views use d'Aboville numbers counted from the couple at the root: the couple is 1, their children are 1.1, 1.2 and so on, and the children of 1.2 are 1.2.1, 1.2.2. A person's children are numbered across all their unions in drawing order. Numbers count only the people the chart draws, so a shared rendition has no gaps. A card prints its number only when the reader needs it: on a repeated person, on a line that continues elsewhere and on a continuation sheet's root. The footer then says where the numbers start.

### The extended couple

`couple --descendants N` frames the couple with each partner's parents and draws the union's descendants below for `N` generations, 1 to 4. `--generations` sets the ancestor depth, one generation by default. The couple and their parents form the top band and the descendant tree fills the width below it. When the descendants do not fit at the minimum type size, the chart keeps fewer descendant generations. The person at the edge then carries a "+N" mark, the footer names those numbers and points to a descendant chart, and the report lists them under `continued`. The extended couple prints as a poster or one page, never as a spread.

### The descendant tree

`descendants` draws a top-down tree with one row per generation. Without `--with`, the root is the person and the partner with the most shared children. `--with` chooses another partner. `--variant person` starts from the person alone and draws every union. `--generations` limits the generations below the root. Each subtree gets the width it needs, so siblings with very different numbers of descendants never overlap. Each child of the root couple gets a branch label in small capitals ("BRANCHE DE RENÉ", "BRANCHE D’HÉLÈNE"). The branch closes in italic with the surnames of that child's children: one family ("Famille Lavergne") or two ("Familles Vidal et Garnier"). With more than two surnames the label is left out. In Czech, a feminine surname counts with its masculine form when both appear.

Without `--continue`, the sheet shows the generations that fit. The cut points carry a "+N" mark and are listed in the footer and in the report. An explicit `--generations` that does not fit is refused, and the message names the depth that does. With `--continue`, a subtree that does not fit is cut at a generation boundary. Its root on the first sheet says "continued on sheet 2", and sheet 2 of the same PDF draws that subtree with "continued from sheet 1" and the same numbers. Small subtrees from the same generation share a continuation sheet. The report's `sheets` list gives each sheet's root numbers and depth.

### Privacy in descendant views

A private draft keeps a withheld person's position with a "Living person" or "Protected person" label and does not draw their descendants. A shared rendition leaves no trace: a withheld person, their descendants and their unions are omitted, and nothing on the sheet counts them. A union with a withheld partner then looks like one with an unrecorded partner, with no partner card. A shared chart whose root person is withheld is refused. Restricted events read as unknown in both audiences, and sort order uses only dates the chart may print. Shared output passes the same clearance check as the couple chart before anything is written.

## Lifelines

`lifelines` draws one row per person, with a bar from the birth year to the death year on a shared decade axis. A dashed vertical line marks the couple's marriage ("Mariage · 1921"). By default the rows are the couple's parents, the couple in bold and the union's children, each group in tree order with a little space between groups. The left partner's side has terracotta bars, the right partner's side gold bars and the descendants a third, quieter colour. `--scope ancestors` adds the couple's ancestors generation by generation, oldest first, the left partner's line before the right partner's. `--scope descendants` adds the union's descendants family by family, in d'Aboville order. `--generations` sets how far either scope reaches, 2 by default, and needs `--scope`. The subtitle and the report give the generations drawn, so a family with fewer recorded generations says so.

```sh
python -I -X utf8 -m engine --root ./tree export chart lifelines I12 --layout page -o lifelines.pdf
python -I -X utf8 -m engine --root ./tree export chart lifelines I12 --scope ancestors --generations 3 --shared -o lifelines-shared.pdf
python -I -X utf8 -m engine --root ./tree export chart lifelines I12 --scope descendants --generations 6 --continue -o lifelines-all.pdf
```

Only dates the chart may print take part in the drawing. The axis runs from the earliest to the latest printable year, marriage included, rounded out to the decade. A missing or restricted birth or death reads as unknown, with no estimate. A person with only one printable year gets a dot at that year, and a person with none gets a name row with no bar. A withheld person's dates are never read. A private draft shows their row with a label and no bar, and a shared rendition leaves the row out. When a wider scope does not fit at the minimum type size, the chart keeps fewer generations and says so in the report. With `--continue`, the rows go onto further sheets with the same axis.

## Hourglass

`hourglass` puts one person in the middle, their ancestors above and their descendants below. `--generations` sets the ancestor generations and `--descendants` the descendant generations, both 2 by default. Ancestors go up in generation rows, with the father's line on the left in terracotta and the mother's on the right in gold, joined by connectors with a dot. Each of the person's marriages is a band in serif italic on the deeper paper tone ("1914 × Léonie Chabert"), and that marriage's children sit under it in boxes. The children are grouped by the exact union, as in the descendant views. Further down, each of a child's unions has its own connector bar, without a band. The last generation is drawn as first names without boxes, under their parents. The footer shows the surnames of the person's father and mother.

```sh
python -I -X utf8 -m engine --root ./tree export chart hourglass I12 --layout page -o hourglass.pdf
python -I -X utf8 -m engine --root ./tree export chart hourglass I12 --generations 3 --descendants 1 --shared -o hourglass-shared.pdf
```

Above the person, privacy follows the couple chart. A shared rendition draws a hidden or unknown parent as the same blank slot, leaves out the line above a restricted ancestor and keeps the line above a living one. As on the couple chart, slots appear only for a person with at least one recorded parent, the exception the maintainer accepted. Below the person, it follows the descendant views. A repeated ancestor carries the book's or the chart's number ("= Sosa 12"). When the generations do not fit at the minimum type size, the chart drops descendant generations first, then ancestor generations, and the report's warnings say so. In the last generation, drawn as first names, a person that a repeat elsewhere refers to carries their number after the name.

## Radial views

The descendant fan and the ancestor fan draw rings around a centre, one ring per generation. They use the same plate as the descendant views. Names are measured against each wedge at final size: a label runs level, along the ring or across it, whichever fits at the larger size, and it never runs over the wedge's edges. Type stays at 10 pt or larger on the poster and 7 pt on a page.

```sh
python -I -X utf8 -m engine --root ./tree export chart descendant-fan I12 --layout page -o branches.pdf
python -I -X utf8 -m engine --root ./tree export chart fan I12 --layout poster --shared -o ancestors.pdf
```

### The descendant fan

`descendant-fan` puts the couple's surnames in the centre ("Lavergne & Morel") and their descendants in rings around them, read outwards. The first child's branch starts at the top and the branches follow clockwise. Each branch keeps one colour in tints that lighten outward: the first child's branch takes the terracotta accent, the second gold, and later branches the theme's other branch colours. Partners are not drawn. Without `--with`, the couple is the person and the partner with the most shared children.

A person's angle follows the number of drawn descendants they lead to, and is never smaller than their label needs. Each generation is one ring with the same radii all the way round. Beyond a person with no drawn descendants, the further rings stay empty over their span. Children fill their parent's angle, grouped by union in marriage order and then by printable birth year and name. The wedges carry first names. A wedge too narrow for its name at the minimum size shows its d'Aboville number, and the key beside the fan resolves it ("1.17 Kid17"). A person drawn twice prints a dashed wedge with "= 1.2".

The key lists each generation with a roman numeral and its name ("III Les arrière-petits-enfants"), followed by the first names of the people drawn, or a count of them in words ("Huit arrière-petits-enfants") when the list is too long. The key never names or counts a withheld person. A page shows three descendant generations by default and the poster shows as many as fit. With an explicit `--generations` that does not fit, the command refuses.

### The ancestor fan

`fan` is the print version of the book's fan for one person. The person sits in the centre, the father's half of the circle is above and the mother's below, and each ring goes back one generation. Each wedge carries the person's number, name and years. The inner rings share the terracotta tint. From the great-grandparents outward, each of the eight lineages has its own colour, lighter in each further ring. When the person has a number in the workspace's ancestor numbering, the fan prints the book's numbers (K, Sosa or Ahnentafel). Otherwise it numbers from the person (1). The footer says which. The book's own fan in the PDF book is unchanged.

The fan shows five generations on the poster and four on a page by default, fewer when the type would go below the minimum. A wedge too narrow for the name shows the number, and a list beside the fan resolves it. A person reached on several lines is drawn once at the lowest number. The other wedges refer to it ("= Sosa 72"), and the positions above a reference stay open.

In a private draft every position is drawn. An unknown parent's position is a pale wedge with its number and a dash, and a withheld person's wedge shows a "Living person" or "Protected person" label. In a shared rendition every position without a printable person is the same blank wedge, with no number, name, date, label or colour. This covers unknown, living and restricted people alike. A restricted person's ancestors are left out, a living person's ancestors stay, and a fan whose centre person is withheld is refused.

## Winged and horizontal views

The bowtie, the family bowtie and the pedigree start from one person and follow their ancestors. They share the descendant views' plate and use the couple chart's rules for repeats, unknown parents and privacy. `--generations` counts ancestor generations above the person.

```sh
python -I -X utf8 -m engine --root ./tree export chart bowtie I12 --layout page -o bowtie.pdf
python -I -X utf8 -m engine --root ./tree export chart bowtie I12 --variant curved --shared -o butterfly.pdf
python -I -X utf8 -m engine --root ./tree export chart family-bowtie I12 --with I13 --descendants 2 -o family-bowtie.pdf
python -I -X utf8 -m engine --root ./tree export chart pedigree I12 --layout page -o pedigree.pdf
```

### Bowtie and butterfly

The person sits in a centre box with the father's line to the left and the mother's line to the right. The parents are boxed beside the centre, the father with a terracotta bar and the mother with a gold bar. Older generations are unboxed names with their years, and the surnames of the two lines stand above the wings in small capitals in the branch colours. `--variant rect`, the default, joins the generations with square brackets. `--variant curved` draws the butterfly, with curves that fan out from each person to their parents. Both variants put every name in the same place. The default depth is three ancestor generations, four with the person. A family with fewer recorded generations draws only those, and the caption and the report say how many. When they do not fit at the minimum type size, the chart shows fewer, unless `--generations` asked for them, in which case it is refused. Siblings are not drawn. A person without recorded parents is drawn alone in the centre box.

The bowtie traces one person's two parental lines. The couple chart traces both partners of a marriage, which is a different question, so the two stay separate kinds.

### Family bowtie

The family bowtie boxes the person's wings, two ancestor generations by default. The partner sits below the person, joined by a line marked with the year of the marriage ("× 1921"), and the couple's shared descendants hang below in the descendant tree's band for `--descendants N` generations, 2 by default, 1 to 4. Without `--with`, the partner is the one who shares the most publishable children with the person. Children of other unions are not drawn. The partner's own ancestors are not drawn either, and the footer says they are on the couple chart. When the descendants do not fit, the chart keeps fewer descendant generations and then fewer ancestor generations. The report gives `descendant_generations`.

### Organic variants

`--variant wings`, `time` and `tree` draw the bowtie, the family bowtie and the couple chart as dots on tapering coloured branches, in the look of the [branch tree](#branch-tree). They show the same people as the boxed variants, which stay the default (`rect` on the bowtie, `boxed` on the other two).

```sh
python -I -X utf8 -m engine --root ./tree export chart bowtie I12 --variant time -o butterfly.pdf
python -I -X utf8 -m engine --root ./tree export chart family-bowtie I12 --variant tree --descendants 3 -o family.pdf
python -I -X utf8 -m engine --root ./tree export chart couple I12 --variant wings --layout page --shared -o couple.pdf
```

| `--variant` | Distance from the centre | Shape |
| --- | --- | --- |
| `wings` | one step per generation | two wings |
| `time` | birth year, an arc every 50 years | two wings |
| `tree` | birth year, an arc every 50 years | the ancestors rise as a crown |

Four family lines have a colour each: the person's grandparents on the bowtie and the family bowtie, the partners' parents on the couple chart. Inside a line, the branch that hands down the surname, father to father, is dark and strong. The four great-grandparent branches have soft tones of the same colour, so that one can be followed outwards. The canopy uses the same tones. The surname and, when there are several, the number of known ancestors stand beside each line. A branch is thicker the more lines end in it. Descendants are green. A dashed branch is a probable link. An open dot is a person drawn elsewhere, with the number to look for, or an unknown parent.

On the family bowtie the partner stands below the person, as on the boxed one. On the couple chart the partners stand left and right of their marriage, each with their own ancestors, and the children hang between them. Without `--descendants` it draws the children. Other marriages are listed in the footer.

Everyone who may be named has a name, with the years where there is room. A sheet that cannot name everyone shows a generation less, first of ancestors and then of descendants, and the children go last. The search starts from seven generations of ancestors on the couple chart (five on A4), six on the bowtie and five on the family bowtie, and from three generations of descendants on the family bowtie. An explicit `--generations` that does not fit is refused. The footer says how many recorded relatives are not on the sheet. The variants print as a poster or one A4 page, and the couple chart also on A3 to A0 with the type floors of its boxed A sizes. The spread keeps the boxed drawing.

On the poster and the A sizes a small family is drawn up to twice as large, as long as everyone keeps a name and no generation is lost. The title, the footer and the margins stay as they are.

On an invented tree without a missing ancestor they reach these depths, ancestors and descendants. Long names and crowded years can cost a generation.

| Chart | `wings` | `time` | `tree` |
| --- | --- | --- | --- |
| Bowtie, poster | 6 | 6 | 5 |
| Bowtie, A4 | 5 | 5 | 4 |
| Family bowtie, poster | 5 and 3 | 5 and 3 | 5 and 3 |
| Family bowtie, A4 | 5 and 3 | 4 and 3 | 4 and 3 |
| Couple, poster | 4 and 3 | 4 and 3 | 4 and 3 |
| Couple, A4 | 4 and 3 | 4 and 3 | 3 and 3 |

A private draft draws a withheld person as a grey dot without a name. In a shared chart the branch ends there, the same as at an unknown parent. When a living person's own ancestors are drawn, the branch runs on without a dot. A person whose birth year is missing or protected stands at a year estimated from the people around them, and the estimate is never printed.

`CHART_KINDS[kind]["variant_summaries"]` has a sentence for each variant, for a program that offers the choice.

### Canopy

`--variant canopy` draws the couple chart for up to nine generations of ancestors. Names and years run along the branches, one step outwards per generation. The couple moves down as generations are added, so the ancestors get the room, and the descendants stand below in level rows, each with their partner where there is room. It prints as a poster, one A4 page or A3 to A0.

```sh
python -I -X utf8 -m engine --root ./tree export chart couple I12 --variant canopy --descendants 3 --layout a0 --preview -o preview.html
python -I -X utf8 -m engine --root ./tree export chart couple I12 --variant canopy --generations 9 --descendants 3 --layout a0 -o wall.pdf
```

`--preview` writes one web page that works offline. It has a button for each number of generations, from three to the deepest that fits the paper, with the number of people and the size of the names. Pick one and print it with `--generations`. The page follows the same privacy rules as the chart, `--shared` and `--name-living` included.

Without `--generations` the chart draws the deepest tree that fits, up to seven. The type floor is 7 pt on A4, 8 pt on A3 and 8.5 pt on the poster and the larger sheets. Everyone who may be named has a name. Where there is no room for the years they are left out, and the report counts them in `years_left_out`.

An ancestor couple that the sheet reaches on several lines has the same circled number at every place. It is drawn in full once, and a list in the corner names it with its generations. When both partners descend from such a couple, a panel shows how, person by person, for up to three couples. `--no-link-panel` leaves the panel out. A repetition further back than the last generation drawn is not mentioned. The report lists all of them in `repeated_ancestors`, and `link_panel` says whether the panel is on the sheet.

Two invented families reach these depths, ancestors and descendants, when as many ancestors as possible are asked for. One has no missing ancestor, the other about 660 in nine generations.

| Paper | No gaps | With gaps |
| --- | --- | --- |
| A0 | 7 and 3 | 9 and 2 (all it has) |
| A1 | 7 and 3 | 8 and none |
| Poster | 7 and 3 | 7 and none |
| A2 | 7 and none | 6 and 2 |
| A3 | 6 and none | 5 and 2 |
| A4 | 5 and 2 | 5 and 2 |

### Pedigree

The pedigree is the print counterpart of the book's four-generation plates. The person stands at the left and each generation takes the next column to the right. Every card shows the person's number (K, Sosa or Ahnentafel when the person has one in the workspace's ancestor numbering, chart numbers counted from the person otherwise), the name in bold serif, and the years and place in sans. The bar on the left edge takes the lineage's colour from the workspace's lineages, as in the book, or terracotta for the father's line and gold for the mother's. The pedigree keeps as many generations as fit at the minimum type size. It first tries full cards, then compact cards with the years beside the number and no place, and only then fewer generations. A person at the edge whose ancestors go further carries a "+N" mark, and the footer lists them. An explicit `--generations` that does not fit is refused, and the message names the depth that does.

#### How well each step is known

The line between a child and a parent shows the best evidence of that link, not of the person:

| Line | Meaning |
|---|---|
| solid green | found in a record |
| thin solid grey | known to the family: both people are living, or the link is family knowledge about the root person's parents or grandparents |
| solid grey | a line to a hidden or missing person, which claims nothing |
| dashed | probable |
| closely dotted | family memory, further back |
| dotted | from another tree |
| widely dotted | no source |

A dashed card means that no route of solid lines leads to this person. The footer counts these people. An ancestor whom a second, solid route reaches keeps a solid card. `report weak-links` lists the links to work on. It also lists family knowledge about the grandparents, which the chart counts as known.

An end mark shows where a line stops, with a reason from the research items and the search log: "Waiting for a reply", "Research in progress", "Known sources exhausted", "Last search 1838–1846: not found", "Searched, not solved yet", "On the research list", "No search recorded", or that the records name no parent. Nobody records whether an item or a search was about the parents, so read the reason as the state of the research on that person. Titles, next steps and log texts are never printed. A person with a restricted birth, or outside the root person's direct line, gets the mark without a reason. A shared chart has no end marks at all, because a reason at one end and none at the next would point to a hidden parent.

When space is short the words on the lines go first, then the reasons, then the legend. A generation never does. The report says what was left out, and gives `uncertain_ancestors` and `line_ends`.

### Privacy and repeats in ancestor views

A person reached on several lines is drawn once and the other places refer to their number ("= Sosa 72"). The full card then shows its number too. A cycle in the recorded parentage ends with a repeat card at the second visit, and the report lists it under `cycles`, from the earlier place upward. A private draft keeps a withheld ancestor's place with a label. A shared rendition draws a blank slot there, the same as for an unknown parent, with no name, number, date or colour. A restricted person's ancestors are left out, and a living person's ancestors stay. A shared chart of a withheld person is refused, and shared output passes the clearance check before anything is written.

## Branch tree

`branch-tree` draws everyone born with one lineage's surname as a dot, each person once. It takes a lineage slug from `project.json`, not a person ID.

```sh
python -I -X utf8 -m engine --root ./tree export chart branch-tree volek -o branches.pdf
python -I -X utf8 -m engine --root ./tree export chart branch-tree volek --layout page --shared -o branches-shared.pdf
python -I -X utf8 -m engine --root ./tree export chart branch-tree volek --layout a0 --name-living -o wall.pdf
```

The direct line is the dark trunk, earliest ancestor at the bottom. Distance from the root is the birth year. Side branches leave the trunk at their real ancestor, and up to six branches of 12 or more people get their own colour and label. A link recorded as probable is dashed. Families of 15 or more people with no proven link to the line stand beside the tree, at most six of them, and one line gives the number of people in smaller groups. The [branch rules](workspaces.md#family-branches) say who belongs where. The website section, this chart and the book page draw from the same rules, so their totals agree wherever they show the same people.

Dots carry names where there is room: the direct line first, then everyone with two or more children, then the others. A thin line joins a name to its dot when they stand apart. "Who is who" sheets of the same size follow the tree and list every parent with their children in the order they stand on it, so the PDF has more than one page. A program can have the list as an A4 file of its own instead: `render_branch_tree(..., list_path=...)`.

The footer counts people named on the tree sheet whose labels leave out a known year. It counts each person once, even if they also appear in the direct line column. Protected dates do not count. The report gives the same count in `years_left_out`.

The paper decides how much a name says. All sheets are landscape, and larger ones also fit more names. Of the other kinds, only the couple chart has `a3` to `a0`.

| `--layout` | A name says |
| --- | --- |
| `page` (A4), `a3`, `poster` (70 × 50 cm), `a2` | first name and birth year |
| `a1` | also the death year |
| `a0` | all given names, both years and the birthplace |

`--name-living` also names living people and prints a sentence about it on the sheet. Protected people stay unnamed. The option cannot be combined with `--shared`. The engine [judges a person without a birth year by their family and records](workspaces.md#living-person-policy-living_policy), and counts one without any such evidence as not living, so check the list before you give a sheet away.

The family website offers `a3` to `a0` ready to download, see [website downloads](book-export.md#website-downloads).

A private draft keeps a withheld person as an unnamed dot, or as "living person" or "protected person" in the direct line's list. A shared chart leaves out living and restricted people and all their descendants, in the drawing and in every count, and says so. In both, a person whose dates are protected stands at an estimated year worked out without their own date.

When a lineage cannot be drawn, the report has the sentence in `unsupported` and a stable code in `reason`:

| `reason` | Meaning |
| --- | --- |
| `unknown_lineage` | `project.json` has no lineage with that slug |
| `nothing_to_draw` | The lineage has neither a direct line nor a family of the name that is large enough |
| `does_not_fit` | The names do not fit the sheet at a legible size |

`drawable_lineages` lists every configured lineage with the counts its chart would show, for a program that offers the choice to someone. It lays out each sheet to find out whether it fits, so call it once and keep the result.

```python
from engine.core.branch_chart import drawable_lineages

drawable_lineages(con, audience="shared", layout="poster")
# [{"slug": "volek", "name": "Volek", "people": 62, "side_branches": 2, "unlinked_families": 1, "reason": None}]
```

## Catalogue

The earlier standalone chart tool had ten styles. Each one maps to an engine kind and its options, and all of them are built. Each proof is the shared rendition of the invented Lavergne–Morel family from the tests, on one A4 page (the couple chart as a spread).

| Earlier style | Engine kind and options | Layouts | Proof |
| --- | --- | --- | --- |
| Two-partner butterfly (the couple chart) | `couple` | poster, spread | [proof](superpowers/specs/2026-12-20-chart-catalogue/couple.png) |
| Two-partner butterfly with descendants | `couple --descendants N` | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/extended-couple.png) |
| Descendant tree | `descendants` (`--variant person` for one person's unions, `--continue` for more sheets) | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/descendants.png) |
| Descendant fan | `descendant-fan` | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/descendant-fan.png) |
| Ancestor fan | `fan` | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/fan.png) |
| Lifelines | `lifelines` (`--scope ancestors\|descendants`) | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/lifelines.png) |
| Hourglass | `hourglass` | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/hourglass.png) |
| Butterfly | `bowtie --variant curved` | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/butterfly.png) |
| Bowtie | `bowtie` (`--variant rect`, the default) | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/bowtie.png) |
| Family bowtie | `family-bowtie` (`--with`, `--descendants N`) | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/family-bowtie.png) |
| Organic bowtie, family bowtie and couple chart | `--variant wings`, `time` or `tree` | poster, page; couple also a3 to a0 | [proofs](superpowers/specs/2026-12-24-organic-butterfly/built.png) |
| Canopy | `couple --variant canopy` | poster, page, a3 to a0 | [proof](superpowers/specs/2026-12-25-couple-canopy/built.png) |
| Pedigree | `pedigree` | poster, page | [proof](superpowers/specs/2026-12-20-chart-catalogue/pedigree.png) |

## Report depths

Every kind's report has one shape (`report_version` 1). `print.trim_mm` is `[700, 500]` for the poster, `[297, 210]` for an A4 page and `[210, 297]` for each page of a spread, `print.bleed_mm` is 3 and `print.pages` counts the PDF's pages. A depth key gives the generations drawn; the `requested_` key next to it gives the depth asked for, or the kind's default. Fit decisions are plain sentences in `warnings`, never printed on the sheet.

| Kind | Generations drawn and asked for | Descendant generations drawn and asked for |
| --- | --- | --- |
| `couple` | `generations`, `requested_generations` (ancestors per side) | with `--descendants`: `descendant_generations`, `requested_descendant_generations` |
| `descendants` | `generations`, `requested_generations` (below the root) | |
| `descendant-fan` | `generations`, `requested_generations` (rings) | |
| `fan` | `generations`, `requested_generations` (rings) | |
| `lifelines` | `generations`, `requested_generations` (how far `--scope` reaches) | |
| `hourglass` | `generations`, `requested_generations` (ancestors) | `descendant_generations`, `requested_descendant_generations` |
| `bowtie` | `generations`, `requested_generations` (ancestors) | |
| `family-bowtie` | `generations`, `requested_generations` (ancestors) | `descendant_generations`, `requested_descendant_generations` |
| `pedigree` | `generations`, `requested_generations` (ancestors) | `uncertain_ancestors`, `line_ends` |
| `branch-tree` | `generations`, `requested_generations` (always every generation) | |

## From Python

```python
from engine.core.charts import render_chart, CHART_KINDS

report = render_chart(con, workspace_root, "family.pdf", kind="descendants", person="I12", partner=None,
                      layout="page", generations=None, descendants=None, variant=None, audience="private",
                      theme=None, locale=None, continue_sheets=False)
```

`render_chart(kind="couple")` without `descendants` is the couple chart, and `render_couple_chart` keeps its signature:

```python
from engine.core.couple_chart import render_couple_chart, SUPPORTED_LAYOUTS

report = render_couple_chart(con, workspace_root, "poster.pdf", partner_a="I12", partner_b=None,
                             layout="poster", generations=None, theme=None, locale=None, audience="private")
```

`report["report_version"]` is 1. It changes when a key changes meaning or is removed. `report["generations"]` is the number of ancestor generations drawn and `report["requested_generations"]` the depth that was asked for, or the layout's default. `render_chart` adds `kind`. The couple chart's `report["spacing"]` names the spacing profile used (`airy`, `roomy` or `compact`). `report["print"]` holds `trim_mm`, `bleed_mm`, `pages` and the PDF path. `report["privacy"]` holds the withheld, restricted, living and hidden unnamed-parent counts. A kind, layout or option the engine cannot draw returns a report whose `unsupported` field explains it instead of raising. Descendant views add `cycles` and `merged_unions`, the extended couple adds `descendant_generations`, and the descendant tree adds `sheets`. Both also give `requested_generations`, the depth asked for or selected by default, and the extended couple `requested_descendant_generations`. `generations` is always the depth drawn. A small tree's type grows past the sizes a full tree uses, and a poster the tree barely fills says so in the warnings. `warnings` holds every fit decision as a plain sentence (generations dropped to keep the type legible, a small tree on a poster, the people whose lines continue beyond the sheet, as listed in `continued`). None of these sentences is printed on the sheet. Lifelines add `scope` (`scope="ancestors"` or `"descendants"` in Python) and the hourglass adds `descendant_generations` and `descendant_numbering`. Both give `requested_generations`, and the hourglass also `requested_descendant_generations`. The ancestor fan adds `cycles`, with each listed cycle running from a person to their parent and onwards. Both fans give `requested_generations`. The bowtie and every organic chart add `variant`, and the family bowtie adds `descendant_generations`. Ancestor views report `cycles` and give `recorded_generations` as `{"ancestors": N}`. All three give `requested_generations`, and the family bowtie also `requested_descendant_generations`. `CHART_KINDS` lists each kind's layouts and options.
