# Unnamed parent on the fan chart

A baptism of an illegitimate child often names only the mother. If the child was never legitimized, no later record names the father either, and research cannot fill that slot. The fan chart (`engine/web/src/lib/fanChart.ts`) draws it the same flat grey (`EMPTY`) as a slot nobody has researched yet, so readers and agents keep seeing it as a gap to fill. Foundlings are the same case for both parents.

The engine has no structured way to say a parent is not named. Today the fact sits only in free-text person notes.

This change adds an explicit per-person flag for an unnamed father or mother, a CLI command to set and clear it, an audit warning when the flag contradicts a parent relationship, and a hatched "line ends here" state on the fan chart, on the web page and on the poster.

## Decisions

- The flag is explicit. The engine never infers it from a record that lists a mother and no father, because an incomplete extraction looks the same.
- It covers either parent, so a foundling can have both flags.
- A parent relationship wins. When the person has an accepted `parent_child` relationship with the flagged role, the chart shows that parent and `audit` warns that the flag is stale.

## Data

The child's person JSON (`data/persons/*.json`) gets an optional `unnamed_parents` object, keyed by role:

```json
"unnamed_parents": {
  "father": {"record_id": "rec_bapt_1902", "note": "Baptism names the mother only; no legitimation found."}
}
```

- Keys are `father` and `mother`.
- `record_id` is required and must exist. It is the record that leaves the parent out, normally the baptism.
- `note` is optional free text.
- `public` is optional, default false. It records the family's consent to show a flag on a child born within the last 100 years (see "Privacy").

`sync` already copies unknown person keys into `persons.extra_json`, so the web reads the flag from `extra_json.unnamed_parents` with no schema change.

## CLI

```
engine person unnamed-parent <person_id> father|mother --record <record_id> [--note "..."] [--public]
engine person unnamed-parent <person_id> father|mother --clear
```

- Setting it again replaces `record_id`, `note` and `public`.
- It refuses when the person already has an accepted `parent_child` relationship with that role, and names the relationship.
- It refuses an unknown person or record.
- It writes under `workspace_lock` and syncs like `person sex`. The output is JSON with the new value and the previous one.
- `person show` prints the flag, because it is part of the person object.
- `record remove` refuses while a mark cites the record. With `--cascade` it clears the mark, because the mark rests on that record alone, and lists the person under `cleared_unnamed_parents`.

## Audit

`audit --section graph` reports `unnamed_parent_conflict` (warning) when a person has both the flag and an accepted relationship for the same role, for example after a later legitimation record was applied. The message names the `--clear` command.

## Fan chart

Mock B, approved. See "Intended UI".

- A slot whose child has the flag for that slot's role (father for `2k`, mother for `2k+1`) is filled with a diagonal hatch pattern (`#EFE9DF` ground, `#A89B86` lines). It gets a dark round-capped end bar (`#8A8278`) along its outer edge and an italic label in `#6E6153`. The label is "otec neuveden" / "matka neuvedena" in Czech, "father not named" / "mother not named" in English, and "père non nommé" / "mère non nommée" in French.
- A second, smaller line names the record by its event kind label and year ("křest 1902", "baptism 1902") when the slot is large enough for two lines, under the same fit rule as names and years today.
- The whole wedge outward from that slot to the outermost ring that holds slots gets a fainter hatch (`#F8F5EF` ground, `#D3C9B9` lines), with no text, so the line reads as closed when the chart is zoomed out.
- Slots inside generations 1 to 4 use the same curved text paths as names. Generation 5 and above use the rotated two-line layout.
- On the web, the slot gets a link to the child's page and the hover popover. The popover shows the label, "mother: <name>" (or "father: <name>"), and the record line. It shows "Person page →", pointing at the child, and hides "Fan from this person".
- Re-rooting (`?from=`) keeps the flag, because it belongs to the child, wherever the child lands.
- The poster legend gets a fourth swatch, "not named in the register, line ends", after "unknown".
- Counts (`knownCount`, `docCount`, the poster subtitle) do not change. An unnamed parent is not a known ancestor.

### Privacy

The genealogy-web skill treats illegitimacy within the last 100 years as sensitive. The chart shows the flag only when the child was born at least 100 years before the build year, or when the flag has `public: true`. A child with no birth year counts as old enough only when their Kekulé number on the full chart puts them in generation 4 or above (great-great-grandparents of the root person). Nobody that far back is likely to be born within the last 100 years. A newer flagged slot renders as a plain `EMPTY` slot, as it does today.

### Deviations from the mock

The mock's second line read "nemanželské dítě" (illegitimate child). The build names the record instead ("křest 1902"). It is the fact the flag rests on, it reads the same for a foundling, and it puts no label on the child.

## Intended UI

Tier: low. The change extends the existing fan chart and keeps its palette and type.

![mock](2026-12-14-unnamed-parent-fan/mock.png)

Variant B (right) is approved. The mock is [mock.html](2026-12-14-unnamed-parent-fan/mock.html), with made-up people in the Czech locale.

Shape brief:

- Job: a reader or a research agent scans the fan for open slots. A slot that can never be filled must not look like an open one.
- Outcome: the unnamed parent reads as a deliberate dead end at a glance, from the full-chart zoom level down to the slot itself.
- Direction: hatch plus end bar inside the existing palette. No new colour hue and no icon font.
- Boundaries: only fanChart.ts, the fan page popover, the poster legend and i18n strings change. The person profile and family pages are out of scope.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Unnamed-parent flag | `person unnamed-parent ... --record` | fan chart, `person show` | re-run the command with a new `--record`, `--note` or `--public` | `--clear` | Nothing points at the flag. A father relationship added later does not clear it automatically. `audit` warns instead, so an agent sees the conflict and clears the flag by hand. |

## Done when

- `uvx --from pytest pytest -q` passes, with new tests for set, replace, clear, refusal on an existing relationship, refusal on an unknown record, and the `unnamed_parent_conflict` audit finding.
- `cd engine/web && npm test` passes, with a fan test on a made-up database. It checks that a flagged father slot renders with `url(#unnamed-hatch)` and the label, that the faint wedge ends at the outermost ring that holds slots, that an unflagged missing slot is still `#ECE8E0`, that a relationship-backed father hides the flag, and that a child born less than 100 years ago shows no hatch.
- The poster SVG contains the fourth legend entry in cs, en and fr.
- `built.png` of the fan page on a made-up workspace shows the hatched wedge as in mock B.
- README documents `person unnamed-parent`.

## Build

Global constraints: write the failing test first for each item, then make it pass, and commit per task (Conventional Commits). Use made-up people only.

1. **Flag, CLI and audit.** Add `set_unnamed_parent(root, person_id, role, record_id=None, note=None, clear=False, db_path=None)` to `engine/core/edits.py`, the `person unnamed-parent` subcommand to `engine/__main__.py`, and `unnamed_parent_conflict` to the graph section of `engine/core/audit.py`. Tests go in `tests/test_unnamed_parent.py`. Document the command in README. Depends on: none.
2. **Fan chart.** Change `engine/web/src/lib/fanChart.ts` (query `extra_json.unnamed_parents` and the parent relationship roles, render the hatched slot, the faint wedge, the labels and the poster legend), `engine/web/src/pages/fan.astro` (popover with the child link and the hidden re-root), and the `fan` strings in `engine/web/src/i18n/{cs,en,fr,types}.ts`. Tests go in `engine/web/scripts/fanChart.test.mjs`. Depends on: 1 (field shape only).
3. **Built screenshot.** Render the fan on a made-up workspace and save `built.png` next to `mock.png`. Depends on: 2.
