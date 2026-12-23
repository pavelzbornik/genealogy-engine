# Family branches derived from the tree

The lineage page's branch section reads `data/branches.json`, where counts, years and trees are typed in or frozen. New research does not reach them. In a real workspace the cards came to miss people who had been connected since, counted some twice, showed in-laws' families beside large blood branches, and left whole documented branches without a card. Lineages with no entries show no branches at all, however large they are.

The engine will derive every lineage's branches from the relationships at each database build and draw them as one tree of people. The website, a new printed chart and the book use the same derivation and the same layout.

All families in this spec, the mock and the tests are invented.

## Intended UI

![Website section, printed chart and book page](2026-12-23-derived-branches/mock.png)

Phone: [mock-phone.png](2026-12-23-derived-branches/mock-phone.png). Live: [mock.html](2026-12-23-derived-branches/mock.html).

Built, with an invented family: [built.png](2026-12-23-derived-branches/built.png). The book page is shown without its page numbers.

Tier: low. The section keeps its place and the site's look. The owner approved the tree on the website. The chart and book pages reuse it and are approved with this spec.

**Prior art:** TimeNets (Kim, Card, Heer 2010), GeneaQuilts (Bezerianos et al. 2010) and OneZoom (Rosindell, Harmon 2012). We take: time as a fixed axis and a tree whose outline shows where a family grew. We leave: zooming. We add: the direct line as the trunk and unlinked families beside it. Rejected mocks: cards with bars, a river of people alive per year, lifelines.

### Website section

- Every person with the lineage's surname is one dot, and every such person appears exactly once. The heading text gives the total.
- The direct line is a straight dark trunk with the focus person at the top. Distance from the root is the birth year, with rings every 50 years.
- Side branches leave the trunk at their real ancestor. Line width grows with the number of descendants. A branch joined by a probable link starts dashed.
- Branches of 12 or more people get their own colour and a button with name and count, up to six of them. The rest share one colour and one "Smaller branches" button.
- A click or tap on a button, or on a branch in the drawing, dims the others and shows one sentence with a link to the branch page. A second click clears it. Hovering with a mouse previews the same. For "Smaller branches" the sentence links each branch.
- "Other families" draws each unlinked family of 15 or more people as its own tree, at most six. "Smaller groups and single people" shows everyone else as clusters of dots.
- A family joined to the lineage by marriage has no place in this section. It is linked from the page of the branch it married into.
- Phones get their own narrower drawing, not a scaled one. Nothing scrolls sideways at 360 px.
- The tree replaces the "from your line" tab. The timeline tab stays and uses the derived counts.
- Buttons work from the keyboard and carry `aria-pressed`. The drawing has a text alternative with the totals, and dots are not focus stops. Without JavaScript all sentences and links are visible. Reduced motion removes the fade.
- On the wide drawing the direct line and everyone with two or more children carry their name all the time, where there is room. Other names appear on hover. The phone drawing has no names, because they would be too small to read.
- Texts exist in Czech, English and French.

The section appears for every lineage with at least one person in the tree, also when it has only a direct line. Without side branches there are no buttons and no "tap a branch" hint, and the sentence about the direct line stays visible. The sentence about dashed links appears only when the drawing has a dashed line, and the timeline tab only when something on it has a date.

A book keeps a threshold: the lineage gets the page when it has at least two side branches, or one side branch or unlinked family of 15 or more people. Smaller lineages keep the river drawing.

### Printed chart

`export chart branch-tree <lineage>` with `--layout poster|page|a3|a2|a1|a0`, `--shared`, `--name-living`, `--theme` and `--locale` as for the other kinds. It prints the title, the tree with a label at each coloured branch, the direct line by name, the unlinked families and the total of the rest. It follows the plate, trim and type floors of the [chart catalogue](2026-12-20-chart-catalogue-design.md): at least 7 pt on the page, 10 pt on the poster. The positional argument is a lineage slug. Options the kind does not use are rejected as usual.

**Names.** A dot carries its name where there is room: the direct line first, then everyone with two or more children, then the others. A name is never nearer to somebody else's dot without a thin line to its own. After the tree comes "Who is who", as many sheets of the same size as it needs. It lists every parent with their children in the order they stand on the tree, including the families without a proven link and the people in smaller groups.

**Detail by paper size.** The size of the sheet decides how much a name says. When the full text has no room, the dot gets a shorter one.

| Layout | Sheet | Fullest text at a dot |
|---|---|---|
| `page`, `a3` | A4, A3 | first name, birth year |
| `poster`, `a2` | 70 × 50 cm, A2 | first name, birth year |
| `a1` | A1 | first name, birth and death year |
| `a0` | A0 | all given names, birth and death year, birthplace |

Larger sheets also have room for more names and print them larger. All sheets are landscape. The A sizes belong to this kind only.

**Living people.** By default a living person is a dot without a name. `--name-living` prints their names and dates and puts a sentence about it on the sheet. Protected people stay unnamed. It cannot be combined with `--shared`.

### Book

A "Family branches" page opens the family part of lineage and surname books: the tree, a table of the coloured branches with years, counts and page references, and the unlinked families. It takes the place of the river section for that lineage. A family book shows the page for its primary lineage and keeps the river for the others. The tree carries names as the page chart does, and a "Who is who" list follows it. Branch books are unchanged. A lineage below the book's threshold keeps today's river.

## Derivation

One Python module runs after the relationships are imported.

1. **Surname.** The spellings come from the rule the book already uses (`surname_forms`): `surnames.json`, the lineage's `forms`, then the root person's surname. That rule moves to a shared place. Married names do not count.
2. **Direct line.** The focus person's ancestors who bear the surname, from the lineage's anchor up to the earliest one.
3. **Parent links.** Accepted parent and child relationships between bearers. A person has one place: when both parents bear the name, the link on the direct line wins, then a parent who descends from that line, then the father's, then the lower person ID. A cycle stops at the second visit and is reported.
4. **Side branch.** A child of a direct ancestor who is not on the line, with all descendants who bear the name. A single person without descendants stays in the drawing as a twig and does not count as a branch.
5. **Unlinked family.** Any other connected group of at least two bearers, rooted at its earliest ancestor. When a group has several earliest ancestors, the one with the most descendants is drawn and the others join the smaller groups.
6. **Certainty.** A link is probable when its relationship's confidence is `prob`. A branch is probable when the link to the trunk, or any trunk link below that point, is probable.
7. **Years.** A missing birth year is estimated for placement only: from the parent plus 30, else the oldest child minus 30, else the group's median. An estimate is never printed as a fact. The tooltip says "about".

Results go into two computed tables, one row per branch and one per member. A site running on an older database without them falls back to today's section.

### Hand-written entries

`data/branches.json` keeps what only a person can write: name, slug, description, stories, colour, the open question about a missing link. An entry is matched to a derived branch by `founder_ids`: its founder must be a member of the branch, and the entry whose founder is nearest the branch's root wins. A founder deeper inside a branch keeps a page of its own as a part of that branch and gets no second place in the drawing.

- Stored counts, years, trees and link status are ignored when a match exists. Files keep them, and nothing deletes them.
- A derived branch without an entry gets a name from its founder, birth year and place, and a stable slug built from the founder's ID.
- An entry without founders keeps its page and stored data, stays out of the drawing, and is reported by the check.
- Existing branch URLs do not change.

The branch page draws the derived tree. The limit of eight generations goes away, and the page shows the same count as the button.

`report branches [lineage]` lists each branch with its size, link and entry. It names entries without founders, entries whose stored status contradicts the tree, two entries for one branch, branches of 12 or more people without an entry, and relationships the derivation skipped because of their type or status. `audit` prints the number of such problems as a warning, never an error.

## Layout

Positions are computed in Python once per rendition, so web, chart and book cannot drift apart: a wide and a narrow drawing for the website at build time, and one per sheet for print. The layout is deterministic. No dot or line leaves the drawing, and dots of different people never share a position.

## Privacy

- **Website.** Shows a person's name and year under the same rules as the lineage page today. A person that page would not name is a dot without a tooltip.
- **Private chart.** A withheld person is a dot. With `--name-living` only protected people are withheld, and the report counts the living people it names. In the direct line the row reads "living person" or "protected person".
- **Shared chart and both book editions.** Withheld people are left out of the drawing and of every count, and a line says living people are not included. Descendants of a withheld person are left out too. Output passes `clearance_problems` before it is written.

No person's exact place in the drawing reveals a date the rendition may not print: withheld people and people with restricted dates sit at their estimated year, computed without their own date.

## Out of scope

Correcting relationships or entries in a workspace, lineage pages for surnames that have none, and zooming.

## Done when

1. For an invented lineage, the members of trunk, branches, unlinked families and the rest add up to the number of surname bearers, with nobody twice.
2. Adding a child to a side branch and rebuilding changes the section, the branch page, the chart and the book without touching `branches.json`.
3. A lineage with no entries in `branches.json` shows its side branches, and their pages open.
4. A branch 12 generations deep is complete on its page, and the page and button show the same number.
5. An entry marked `unlinked` whose founder descends from the direct line is drawn on the trunk and named by `report branches`.
6. A branch over a `prob` link is dashed on the website, chart and book.
7. The section matches the mock at 1040 and 390 px, has no sideways scroll at 360 px, works with the keyboard, and shows all links without JavaScript.
8. `export chart branch-tree` writes a poster and a page as PDF at the stated type floors. An unknown lineage returns `unsupported` with exit code 2.
9. The shared chart and the book contain no name, date, dot or count of a withheld person.
10. A lineage book and a surname book contain the "Family branches" page with correct page references.
11. A database without the new tables still renders the old section.
12. `docs/couple-chart.md`, `docs/book-export.md` and the workspace guide describe the new kind, page and matching rule, and the full test suite passes.
13. The poster names the whole direct line and most people with two or more children, no name covers a dot or another name, and "Who is who" lists every person the sheet may name.
14. On the same lineage the A0 sheet names at least as many people as the A4 page and says more about them: death years and birthplaces appear on A0 and not on A4.
15. Living people are named only with `--name-living`, protected people never, and `--name-living --shared` is refused.
16. The wide website drawing shows the names of the line and of the people from whom it branches without a mouse.
