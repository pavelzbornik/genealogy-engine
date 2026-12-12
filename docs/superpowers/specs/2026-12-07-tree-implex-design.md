# Implex in the family-tree explorer

The explorer (`/family-tree`, Tree view) lays out ancestors and descendants as plain trees. A person reached through two lines of descent is drawn once per line, with everything above or below them. The names below are invented; the shape is that of a real family workspace. André Faure descends from Jean Morel (1790) through his father and his mother, and married Hélène Morel, who also descends from Jean. The Descendants view of Jean draws André twice and his three daughters three times, each with their children. In that workspace the root person has 74 ancestors with more than one Kekule number, and the Ancestors view repeats each of them with all their forebears.

This change draws each person once per view. Other paths end in a stub card that says where the person is drawn. When the two parents sit side by side, the person is drawn once under both of them.

## Prior art

- Heredis stops a branch at the second appearance of a person ("Répéter les branches en implexe" turns repetition back on), colours implex branches red in descendant charts and keeps an ancestor's lowest Sosa number.
- Legacy Family Tree has a "Don't repeat duplicate lines" chart option.
- Family Tree Maker draws duplicates with a dotted border and a cross-reference number.
- FamilySearch repeats everyone.
- Geneanet (`dag=on`) and Exploring Family Trees draw a graph with each person once.

## Intended UI

Tier: low. The change extends the existing explorer and keeps its cards, colours and controls.

![Mock](2026-12-07-tree-implex/mock.png)

The user chose option D of [the mock](2026-12-07-tree-implex/mock.html): named stubs (option A) plus merging when the parents are neighbours.

Shape brief: one card per person per view, stub cards that name where the person is drawn, implex colour `#a4452c` for stubs, badges and the highlight, and no new controls beyond one checkbox.

## Behaviour

### Which card is drawn in full

- **Descendants (and the lower half of Family mode).** A person reached through several parents is drawn in full under the parent on the shortest path from the view's root, and as a stub under the others. When both parents are on the same row, the father gets the full card, which is the lowest Sosa rule. When neither parent is male, the first one the layout reaches gets it. Taking the shortest path first keeps the generation limit from cutting the subtree short: André Faure's daughters are one generation closer to the view's root through Hélène Morel than through André, so their full cards, and the root person under Sophie, hang under Hélène.
- **Ancestors (and the upper half of Family mode).** An ancestor reached on several paths is drawn in full at the lowest Sosa number counted from the view's root (root 1, father 2n, mother 2n+1). Other occurrences are stubs and draw no parents above them.
- A stub draws no children (Descendants) or parents (Ancestors), so each subtree appears once.

### Stub card

- Same size as a full card. Dashed border in the implex colour, near-white fill, name and years as usual.
- The third line replaces the relationship. In Descendants it is `↗ sous <full-card parent name>` (en `↗ under …`, cs `↗ pod …`). In Ancestors it is `↗ Sosa <n>` (en `↗ no. <n>`, cs `↗ č. <n>`), with `n` the view-relative number of the full card.
- The link from the parent to a stub is dashed.
- Clicking a stub, or pressing Enter or Space on it, pans the stage to the full card and flashes its border for about 1.2 s. It does not re-root the tree. Double-click opens the person's page, as on a full card.

### Badge and highlight

- A full card where two lines join (Descendants: both parents drawn; Ancestors: reached on several paths) gets a small `×N` badge in the implex colour, where N is the number of paths from the view's root to the person.
- Hovering or focusing any card of an implex person outlines all of that person's cards in the implex colour.

### Merge of neighbouring branches

After the layout above, the explorer tries to merge each junction once, shallowest first:

- **Descendants.** Junction J has its full card under the father F and a stub under the mother M. F and M must be on the same row. Move J's drawn subtree sideways so that J is centred between F and M, remove the stub and draw M's link to J solid.
- **Ancestors.** Child C2 has only stub parents, and a child C1 on the same row has the same parents in full, so C1 and C2 are full siblings. Move the parents and their drawn ancestors sideways so that the couple is centred above C1 and C2, remove the stubs and draw C2's links to the parents solid. Half-siblings keep their stubs, so a couple is never split.
- The merge is allowed only if, on J's row and every row beyond it (below for Descendants, above for Ancestors), no card outside the moved subtree has its centre between the two parents' (or children's) centres, and the moved subtree overlaps no other card (gap `GX`). Otherwise the stub stays.

### Repeat option

A checkbox `répéter les implexes` (en `repeat implex`, cs `opakovat implexy`) next to `couleurs des branches`, off by default, brings back today's layout: every path drawn in full, no stubs, no merge, no badge. It is not stored in the URL, like the colours checkbox.

### What does not change

- `familyTreeGraph.ts` and the `family-tree.json` payload. The layout computes everything from `parents` and `children`.
- The Guide view, person pages, `MobileTree`, the lineage branch graph (`BranchGraph`) and the fan chart.

## Lifecycle

This change adds no way for users to create anything, so there is no lifecycle table.

## Done when

1. `cd engine/web && npm test` passes, and runs a new `scripts/familyTreeLayout.test.mjs` with these cases on a small fixture with a cousin marriage and an implex ancestor:
   - Descendants: every person has exactly one full card. The longer path ends in a stub whose label names the parent with the full card. On equal paths the father keeps the full card.
   - Merge: when the two parents are neighbours, the junction has one card centred between them and no stub. When a card with drawn children sits between them, the stub stays.
   - Ancestors: an implex ancestor above two full siblings merges into one card. Above half-siblings it has one full card at its lowest Sosa number, and the other occurrence is a stub labelled with that number with no parents drawn.
   - Repeat on: the card list equals today's layout for the same input.
   - No two cards overlap, in all three modes, for gens 1 to 6.
2. `scripts/familyTreeLayout.test.mjs` also checks, when `GENEALOGY_ENGINE_DB` points at a workspace database, every person in the family main component in all three modes at gens 1 to 6: no person has two full cards, and no two cards overlap.
3. On a private family workspace with this shape, the Descendants view of the common ancestor at 8 generations shows the junction (André) as one card centred under both parents, and his daughters in full under their mother with stubs under André. The check runs on the private site only. `built.png` shows the same rendering on the invented test family, so no real names leave the private workspace.
4. `uv run pytest` passes.

## Build

Test first, commit after each task.

1. **Layout** (`engine/web/src/lib/familyTreeLayout.ts`, `engine/web/scripts/familyTreeLayout.test.mjs`, `engine/web/package.json`). Add `layout(P, root, mode, gens, { repeat })` dedupe, stubs, view-relative Sosa, path counts, the merge pass and the stub and badge drawing in `svg()`. Cards gain `stub`, `via` (parent id or Sosa number) and `paths`. Make `npm test` run every `scripts/*.test.mjs`. Depends on: none.
2. **Explorer** (`engine/web/src/pages/family-tree.astro`, `engine/web/src/i18n/{fr,en,cs}.ts`). Add the checkbox, the hover and focus highlight, and the stub click, Enter and Space handling that pans and flashes. Put the labels in the i18n dictionaries. Depends on: 1.
3. **Real data and screenshot.** Add the workspace check from Done when 2, run it against a real workspace's `pracovni/engine.sqlite`, and save `built.png` from the SSR site. Depends on: 1, 2.
