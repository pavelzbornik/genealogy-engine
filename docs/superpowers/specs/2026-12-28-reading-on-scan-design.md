# Reading on the scan

Most visitors can't read old handwriting. The record page marks the entry with one red box and prints the transcription below, so nobody can tell which word is which. On a phone the page is too small to see.

With this change a visitor points at a line to read it, or switches the entry to typed text. A phone opens zoomed in on the entry, with buttons to go line by line.

This needs a new piece of data, a box on an image that carries text or a person. "Faces on photos" uses the same piece, so it is designed here for both.

## Intended UI

The user approved these mocks on 2026-12-28. The left half of the first two images is today's page.

![Desktop](2026-12-28-reading-on-scan/mock-desktop.png)

![Phone](2026-12-28-reading-on-scan/mock-phone.png)

![Typed view](2026-12-28-reading-on-scan/mock-typed.png)

Source: [mock.html](2026-12-28-reading-on-scan/mock.html). Tier: low, one new way to read on an existing page.

Brief: a visitor who can't read the hand finds out what each word says without losing sight of the page.

### As built

![Built, desktop](2026-12-28-reading-on-scan/built-desktop.png)

![Built, typed](2026-12-28-reading-on-scan/built-typed.png)

![Built, phone](2026-12-28-reading-on-scan/built-phone.png)

### What differs from the mocks

1. **The transcription stays when it holds more.** "The whole entry" replaces the original transcription only when the lines contain all of its words. Otherwise both stand there. A translation always stays.
2. **The explanation is written by the researcher.** A text such as "'Late' means her name before marriage" is a note on the line. A line without a note shows the reading and the person.
3. **"Extracted Events" and other sections stay.** The mock left them out.

## The data: marks

A record or a family photo gets an optional list `marks`. The order of the list is the reading order.

```json
"marks": [
  {"id": "m1", "box": [0.389, 0.484, 0.477, 0.522], "text": "late Thorne", "person_id": "p_mary",
   "note": "\"Late\" means her name before marriage."},
  {"id": "m2", "box": [0.849, 0.424, 0.903, 0.467], "text": "E. Lisle", "uncertain": true}
]
```

| Field | Meaning |
|---|---|
| `id` | given by the engine and never reused within the image |
| `box` | left, top, right, bottom as fractions of the image, like today's `boxes` |
| `text` | the reading, on a record |
| `person_id` | the person meant, optional on a record |
| `note` | a short explanation for visitors, optional |
| `uncertain` | true when the reading or the person is not certain |

- `boxes` keeps its meaning: it outlines the whole entry. A mark is one line or word inside it. Records without marks keep today's page.
- A mark on a record needs text. "Faces on photos" defines what a mark on a photo needs.
- The book's enlarged plates can read the same marks later. Notes from relatives would be a separate thing and are not planned for.

## Commands

```
engine mark list record <id>
engine mark add record <id> --box 0.389,0.484,0.477,0.522 --text "late Thorne" [--person <id>] [--note "..."] [--uncertain] [--after m3]
engine mark add record <id> --file marks.json
engine mark edit record <id> m1 [--box ...] [--text ...] [--person <id>|none] [--note "..."|none] [--uncertain|--certain] [--after m3|first]
engine mark remove record <id> m1 [--reason "..."]
engine mark preview record <id> -o work/marks.html
```

All writing commands take `--dry-run`, sync, and have a `batch` step. `mark preview` writes a local page with the numbered boxes on the scan, so whoever placed them can check them. Someone, or an agent, places the boxes by hand. Nothing reads the image.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Mark | `mark add`, `batch` | `mark list`, `mark preview`, record page | `mark edit`, also moves it in the order | `mark remove`, `batch` | Removing leaves the transcription alone and writes a log line, as removing `boxes` does. A person named by a mark can't be removed until the mark is changed. Merging people moves their marks. A new scan for a record with marks gives a warning, because the boxes may no longer fit. |

`audit` warns about a mark outside the image, a missing person, and a reading that the record's transcription doesn't contain.

## The page

- **Desktop:** each line has a dotted underline, dashed when uncertain. Pointing, clicking or focusing shows the reading, the note and a link to the person. Escape closes it.
- **Typed:** the typed text covers the handwriting of the entry. The switch is a pair of real buttons that say which one is on.
- **Phone:** the scan opens zoomed in on the first line. Previous and next go through the lines, and dragging moves the page.
- **Whole entry:** the lines as text, in order. Choosing one marks it on the scan. An uncertain one ends in "(?)".
- Without JavaScript the page shows the scan and the whole entry as text.
- Screen readers get the lines in order, with the reading, "uncertain" and the note.

## Privacy

Marks follow the record: a hidden record hides them, and a record that names a restricted person is hidden already. A mark's `person_id` counts as naming the person. For a living person the reading follows the transcription's rules, and the line shows the site's "Living person" label without a link or note. The GEDCOM export does not contain marks.

## Done when

- On an invented baptism with eleven lines, the desktop, phone and typed views match the mocks.
- Every command and `batch` step works on that record, and each refuses a bad box, an unknown person, an unknown mark and missing text.
- Tests cover a person merge and its undo, person removal, record removal, a new scan, a restricted person and a living person.
- A record without marks gives the same page as before.
- All of it works by keyboard alone, at 390 px width, and in Czech, French and English.
- `built-*.png` stand beside the mocks, and the docs describe the data and commands.
- `uvx --from pytest pytest -q` and the web tests pass.

The commands can be built at once. The page waits until the living-people fix is on `main`. The skill text goes to the owner of `engine/skills/`.

## Build

Failing tests first. Each task is its own PR, because `engine/web/` waits for another change.

1. **Marks on records.** `engine/core/marks.py`, the `mark` commands, batch steps, sync, audit and the scan warning. A mark's person is linked to the record, so the existing privacy rules see them. `tests/test_marks.py`, `tests/test_cli_lifecycle.py`, `docs/cli-records-and-events.md`. Depends on: none.
2. **The record page,** its own PR. The privacy filter, `record/[id].astro`, its script, styles and texts, and the built screenshots. Depends on: 1, and the living-people fix on `main`.
