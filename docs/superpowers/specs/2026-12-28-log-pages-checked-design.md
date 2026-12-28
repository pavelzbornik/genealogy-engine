# Pages checked, in the search log

A coverage item says which source a search used and how far it got (`catalog`, `index` or `register`). It does not say which pages were read or whether the search form worked. A later session cannot tell a careful miss from a broken query.

## New optional fields of a coverage item

| Field | Type | Meaning |
|---|---|---|
| `pages` | text | Scans, images, pages or folios that were read, such as `images 12-48, 60` |
| `query` | text | The search as typed, with its filters |
| `control` | `{"query": text, "found": true or false}` | A search for an entry known to be in the index, and whether it came up |
| `results` | whole number | How many results the site reported |
| `result_limit` | whole number, 1 or more | The most results the site shows for one search |
| `rows_reviewed` | whole number | How many results were read |
| `gaps` | text | What is missing or unreadable, such as `images 30-31 torn` |

`results` is an addition to the request. Without it, 100 rows read at a limit of 100 could be the full list or a cut one.

## Rules

`log add`, `log fix` and the `log add` step of `batch` refuse the outcome `not_found` when any coverage item shows one of these:

1. `control.found` is false.
2. `results` is higher than `rows_reviewed`, or `rows_reviewed` is missing and `results` is above 0.
3. `results` is missing and `rows_reviewed` has reached `result_limit`.
4. `result_limit` is given with neither `results` nor `rows_reviewed`.

The message names the item and suggests `limited`, or a separate entry for that source. `rows_reviewed` can't exceed `results` or `result_limit`. Entries already stored are not checked again until someone corrects them.

`log add` also refuses unknown top-level fields, as `log fix` does. Without this, `pages` typed one level too high would be stored and never checked. A script that adds its own top-level keys to `log add` will get an error naming them. This belongs in the same PR.

## Where it shows

- `log coverage` adds the new fields to each line. `--json` and `log show` carry them as stored.
- The web log page gets one more line of text per entry, `Pages read:`, with the collection and its pages. It does not show the query, control or gaps, because they can name people. No mock is needed for one line.

  ![The log page with the new line, made-up data](2026-12-28-log-pages-checked/built.png)
- An entry about a person with a restricted profile is hidden today when its text names them. The same test will cover its coverage items, in Python and on the site.

The entry's own `scans` field stays. `report volume --scan` reads it, so an entry about one catalogued volume still sets `volume_id` and `scans`.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Coverage details | `log add`, `batch` | `log show`, `log coverage`, web log | `log fix` | `log fix`, `log cancel` | `coverage` is replaced as a whole list, as today |

## Done when

- Each rule above has a test that failed first, for `log add` and `log fix`.
- An entry stored without the new fields syncs, lists and can be corrected as before.
- `log coverage` prints the pages, and the web log page shows them in English, Czech and French.
- An entry whose coverage names a restricted person is absent from the site's log.
- `log add --help` and `docs/research-tracking.md` describe the fields, and the full test suite passes.

## Build

One task, one PR: `engine/core/history.py`, `writer.py`, `restricted.py`, `__main__.py`, the web log page with its index and translations, tests, docs.
