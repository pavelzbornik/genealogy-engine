# Surname section on lineage pages

A lineage page tells the story of one family line, but says nothing about the surname itself: what it means and where else in the country people carry it. Genealogy sites put this on a surname page with a distribution map. Public statistics allow the same on the family site, without scraping anyone:

- **France:** INSEE's *Fichier des noms* (2018 edition) counts births per surname by département of birth and by decade, 1891–2000. A surname appears in a département only if it has at least 30 births there over the whole period. The rest is pooled under `XX`. The national file has decade totals for every surname with at least 30 births in France.
- **Czechia:** the Ministry of the Interior's *Četnost jmen a příjmení* (last edition January 2017) counts residents per surname by delegated municipality (the 205 ORP districts plus the 22 Prague districts) and by year of birth. It has no threshold. Male and female forms are separate rows (`NOVÁK`, `NOVÁKOVÁ`). The ministry no longer publishes it; the files survive in archived copies.

This change adds a "The <name> surname" section to each lineage page: a cited origin paragraph, a choropleth map, the total and the top five regions, and a bar chart by decade. The data comes from a workspace file filled by a CLI import from the official files, so the site never fetches anything at build time.

## Decisions

- **One provider per country, chosen at import.** The import command names its provider (`fr-insee`, `cz-mvcr`). A lineage holds the figures of one provider. The workspace's adapters don't pick it automatically, because a French workspace can hold an Italian line that is still counted in France.
- **Figures live in the workspace, not the engine.** The engine ships no surname statistics. The import reads the user's local copies of the official files and writes only the lineage surnames' rows into `data/surnames.json`. The engine does ship the two map outlines, which are open data (see "Geometry").
- **Names to look up are explicit.** Each lineage entry has a `names` list, in the upper-case spelling the source uses. When it is empty, the import uses the lineage's `forms` in upper case. There is no automatic feminine form: Czech feminines drop vowels (`Rosůlek` → `ROSŮLKOVÁ`), so a rule would be wrong often enough to mislead. The import prints the count it found for each name, so a zero shows up at once.
- **Rare names get a note, not a fallback.** When no name of a lineage is in the source, the section shows the origin text and a one-line note: in France "fewer than 30 births 1891–2000, too few for INSEE to publish figures"; in Czechia "no residents with this name in the 2017 register". It never borrows a related, more common name.
- **The origin text is the user's, with sources.** `origin.text` (plain text, `*italic*` allowed) and `origin.sources` (a list of citations) are set through the CLI. The page labels them "Onomastic reading, not a family record." The engine writes no origin text.
- **No Geneanet link.** The section rests on the official figures and the cited origin text.
- **Static SVG, drawn at render time.** No JavaScript, no tiles. It works in SSR, in the SSG export and in print. Each region carries a `<title>` with its name and count.
- **Small Czech counts stay visible.** The lowest Czech class is "1–4". Exact counts appear only in the region tooltips and the top five. The site is private and already shows living people (`living_policy.show_on_web`). The figures are aggregates over everyone with the name, not people in the tree.
- **The printable book is unchanged.** It does not get the section. That is a separate decision.

## Data

### `data/surnames.json`

Keyed by lineage slug. A lineage with no entry shows no section.

```json
{
  "fontanel": {
    "names": ["FONTANEL"],
    "origin": {
      "text": "A diminutive of *fontaine*, “spring” …",
      "sources": ["A. Dauzat, *Dictionnaire étymologique des noms de famille* (1951)"]
    },
    "stats": {
      "provider": "fr-insee",
      "edition": "2018",
      "unit": "births",
      "period": [1891, 2000],
      "total": 742,
      "by_name": {"FONTANEL": 742},
      "regions": {"69": 170, "42": 131, "38": 76, "01": 52, "26": 41, "13": 38, "75": 34},
      "pooled": 200,
      "decades": {"1891": 41, "1901": 52, "1911": 38, "1921": 71, "1931": 60, "1941": 58, "1951": 90, "1961": 104, "1971": 66, "1981": 79, "1991": 83},
      "imported_at": "2026-12-15"
    }
  }
}
```

- `stats` is written only by `surname import`. `names` and `origin` are written only by their CLI commands. The write checks reject a hand edit of `stats` the same way they guard other engine-owned files.
- `fr-insee`: `regions` keys are département codes from the départemental file (`01`…`95`, `2A`, `2B`, `9A`…`9E`). `pooled` is the sum of the `XX` rows, plus all births of a name that has decade totals in the national file but no départemental row. `total` and `decades` come from the national file, summed over `names`. `unit` is `births`, `period` is `[1891, 2000]`.
- `cz-mvcr`: `regions` keys are RÚIAN ORP codes, with the 22 Prague districts (`3101`–`3122`) summed into Prague (RÚIAN ORP `19`). `pooled` is column `0` (no locality). `decades` comes from the birth-year file: birth years summed per decade (`1920` = 1920–1929), with the file's "before the first year" column folded into the first decade. `unit` is `residents`, `period` is `[2017, 2017]`.
- Rare: `total` is 0, with `regions` and `decades` empty.

### Sync

A new table, filled from `data/surnames.json` under a new kind `surnames`:

```sql
CREATE TABLE IF NOT EXISTS surnames (
    line_slug TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    source_file TEXT NOT NULL
);
```

### Web view

`getLineagePageData()` gains one field, `surname`, `null` when the lineage has no entry:

```ts
surname: {
  displayName: string;          // lineage name, or the first form when the name is a plural (cs locale)
  origin: { html: string; sources: string[] } | null;   // sources rendered as inline HTML, *x* → <em>
  stats: {
    provider: 'fr-insee' | 'cz-mvcr';
    unit: 'births' | 'residents';
    period: [number, number];
    total: number;
    byName: Array<{ name: string; count: number }>;
    regions: Array<{ code: string; name: string; count: number }>;   // sorted by count desc
    pooled: number;
    decades: Array<{ start: number; count: number }>;
  } | null;
} | null
```

Region names come from the geometry file.

## Geometry

Two files, generated once by a committed script and committed with it:

- `engine/web/src/data/geo/fr-departements.json`: 96 metropolitan départements from IGN Admin Express (via the simplified `france-geojson` build), Licence Ouverte 2.0. Overseas départements are left out of the map; their counts still count in the total and appear in the top five.
- `engine/web/src/data/geo/cz-orp.json`: 206 ORP polygons from ČÚZK RÚIAN (`ObecSRozsirenouPusobnosti` layer), CC BY 4.0.

Each file is `{viewBox, attribution, regions: {code: {name, d}}}` with paths projected (equirectangular, scaled by the cosine of the mid latitude), simplified and rounded to whole pixels. That keeps each file near 50 KB. The script, `engine/web/scripts/build-surname-geo.py`, takes the source GeoJSON as arguments and downloads nothing.

The `cz-mvcr` import also needs the MV-code→ORP mapping. It is generated by the same script from `cisloc.xls` (`povob` sheet) and the RÚIAN ORP names, joined on name, and committed as `engine/adapters/cz/mvcr_orp_map.json`. Names that don't match are listed in the script output and fixed by hand in a small override table in the script.

## CLI

A new `surname` group in `engine/__main__.py`; logic in `engine/core/surnames.py`, providers in `engine/adapters/fr/insee_noms.py` and `engine/adapters/cz/mvcr_names.py`.

| Command | Does |
|---|---|
| `surname show [<line>]` | Print one entry, or every lineage with its names, provider, total and whether it has an origin text. |
| `surname names <line> NAME [NAME …]` | Set the names to look up (stored upper-case). `--clear` resets to the lineage forms. |
| `surname origin <line> --text TEXT --source CITATION [--source …]` | Set the origin paragraph and its sources. `--clear` removes them. |
| `surname import fr-insee --dep <noms2008dep.txt> --nat <noms2008nat.txt> [--line <slug> …]` | Fill `stats` for every lineage (or the listed ones). Prints one line per lineage: names, count per name, total. |
| `surname import cz-mvcr --obec <četnost-příjmení-obec.xls> --dnar <četnost-příjmení-dnar.xls> [--line …]` | Same for Czech. Needs `xlrd`, imported only by this provider. Without it, the command exits with `run with: uv run --with xlrd …`. |
| `surname clear-stats <line>` | Remove `stats` and keep `names` and `origin`. |
| `surname remove <line>` | Remove the whole entry. |

`--dry-run` on every write prints the change without writing it. Each write runs the same write checks and history entry as `registry upsert`. The INSEE text files are Latin-1 with CRLF; the reader handles both.

## UI

Mock approved, see "Intended UI".

`engine/web/src/components/SurnameSection.astro`, placed in `pages/lineage/[slug].astro` after the "Name forms" block and before "How far we have got". It renders when `l.surname` is not null:

- `h2` "The <name> surname" (`id="surname"`), in the page's `line-block` style.
- When `origin` is set: a white card with the lineage section's accent rule on the left, a small "Origin of the name" label, the paragraph in the serif body size, then the sources under a hairline ("Source" or "Sources", one per line). A bare URL in a source becomes a short link named after its site (`example.org ↗`). A small muted note closes the card: "Onomastic reading, not a family record."
- When `stats.total > 0`: a bordered paper panel with two columns (one below 720 px):
  - Left: an `h3` ("Where <name>s were born" / "Where <name>s lived in 2017"), the map, and the legend. Classes use the lineage colour mixed into the paper colour. `fr-insee`: 150+, 100–149, 50–99, 30–49, "fewer than 30". `cz-mvcr`: 25+, 10–24, 5–9, 1–4, "none".
  - Right: the total in serif ("742 births in France, 1891–2000" / "332 people in Czechia"). For Czech, a muted line with the count per name form. Then "Most often in:" and the top five regions with tabular numbers, and an `h3` "Births per decade" / "Living bearers by decade of birth" over a bar chart in the lineage colour, with value labels and every other decade labelled.
  - Full width at the bottom, small muted: what the map counts, what is pooled and left off the map, and the source with a link to the official page. The map credit (IGN or ČÚZK) goes on the same line.
- When `stats.total == 0`: a bordered note with the rare text for the provider.
- When `stats` is null and only the origin is set: just the heading and the origin.

### Strings

New `lineages.surname*` keys in `types.ts`, `en.ts`, `cs.ts` and `fr.ts`: heading, origin label, map titles per provider, total lines per provider, "Most often in", chart titles per provider, legend labels, the source lines per provider, and the rare notes per provider.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Surname entry | `surname names`, `surname origin` or `surname import` | lineage page; `surname show` | the same commands again | `surname remove` | Nothing points at an entry, so removing it needs no check. A lineage removed from `project.json` leaves an orphan entry, which `audit` reports as `surname_unknown_lineage`. |
| Origin text | `surname origin` | lineage page; `surname show` | `surname origin` again | `surname origin --clear` | Replaced as a whole. Git keeps the committed earlier versions. |
| Imported figures | `surname import` | lineage page; `surname show` | re-import | `surname clear-stats` | Never edited by hand: the figures must match the official file. |

## Docs

- `engine/skills/genealogy-web/SKILL.md`: a short "Surname section" part: where the source files are, the import commands, how to write an origin text (sources required; no text copied from Geneanet or other sites).
- `engine/skills/archives-fr/SKILL.md` and `engine/skills/archives-cz/SKILL.md`: one line each, naming the provider and the official download page.
- `README.md`: the new command group in the CLI list.

## Intended UI

Tier: low (extends the lineage page, keeps its look). The mock uses an invented family and made-up figures.

![Mock, desktop](2026-12-15-lineage-surname/mock.png)

Phone width: [mobile.png](2026-12-15-lineage-surname/mobile.png). Source: [mock.html](2026-12-15-lineage-surname/mock.html).

Shape brief:

- Readers of a lineage page who want to know what the surname means and where it is found. Read mode; only hover tooltips.
- After "Name forms", before "How far we have got".
- Cited origin text, a choropleth in the lineage colour, total and top five, a decade chart, and a source line that says what is pooled.
- States: full figures; rare name; figures without origin; origin without figures; no entry → no section.
- Static SVG, no JS.

## Done when

- `uvx --from pytest pytest -q` passes, with new tests in `tests/test_surnames.py` covering: both imports against small invented fixture files (département + national, obec + dnar), `XX` and column `0` pooling, Prague districts summed into ORP `19`, rare names, `names` defaulting to forms, every CLI command including `--dry-run` and `--clear`, sync into the `surnames` table, and the audit check.
- `node --test engine/web/scripts/*.test.mjs` passes, with a test that renders the classes and decades from a fixture entry.
- On a fixture workspace, `/lineage/<slug>` shows the section in each of the five states listed under "Shape brief", and `built.png` matches the mock apart from the deviations listed in the PR.
- The SSG build of the fixture workspace contains the section with no client-side script added.
- `engine/web/src/data/geo/*.json` are each under 60 KB and carry their `attribution`.
- `engine/__main__.py surname --help` lists the seven commands.
