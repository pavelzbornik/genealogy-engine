# Book plates: mark the entry and print its text

A register page in the printed book shows neither which entry is meant nor what it says. Print readers can't click or zoom, so the plate should do both. This is the first step of the approved book-plate mock. The enlarged columns and the photo plates are not part of it.

The same spec covers a print fault on the website. It ships as its own PR, because `engine/web/` waits for another change.

## Intended UI

The user chose this first step on 2026-12-28 from the mock of the full version. The mock below shows only the first step, and approving this spec approves it. The blue notes explain the cases and are not printed.

![Book plates, first step](2026-12-28-book-plates/mock.png)

The built plates, A4 on the left and the phone edition on the right:

![Built plates](2026-12-28-book-plates/built.png)

Source: [mock.html](2026-12-28-book-plates/mock.html). Tier: low, because the plate keeps its place, type and caption.

Brief: a reader finds the entry on the scan at once and reads its text under it.

## The plate

- **Outline.** Each stored box of the record gets a thin outline in the book's red with a light edge, so it shows on dark and light scans. No fill covers the writing.
- **Strips.** A scan stored as one wide, low strip prints at full width. A one-row strip is about 18 mm high on A4. A box that covers 85% or more of the image gets no outline, because it would only frame the picture.
- **Sharpness.** In the print edition a wide strip is prepared at up to 2050 pixels instead of 1200, which is 300 pixels per inch at full width. Images are never enlarged beyond their own pixels.
- **Text.** Under the summary stands the stored translation with the label "Translation". Without a translation, the original transcription stands there with the label "Transcription". It is 9.5 pt serif. Line breaks and marks such as "(?)" stay as stored.
- **Long texts.** Nothing is cut. The scan, the title and the first lines stay together, and the rest may run on to the next page.
- **Editions.** The outline and text appear in the print, screen and phone editions, in galleries and beside stories.
- A record without boxes has no outline, and one without text has no text block. With neither, the plate is the same as today's.

## Privacy

Today's rules decide which records reach a book at all, and they stay. The text adds names that the book has not printed before, so it gets its own rule. The plate leaves the text out when:

- the record is a private family record;
- the record is linked to a living or restricted person, or to someone with a restricted event. Someone who is only its officiant does not count, because officials without dates count as living;
- the text contains the name of a living or restricted person, by the check that shared books already use.

The plate then looks like today's, with the outline. The build report counts the plates without text and names the record IDs, so the author can look. The final clearance check on the whole book stays as it is.

## The website's print fault

With "Background graphics" off, Chrome prints the marked entry (`.hl` in `global.css`) as a white box over the scan. In print, the mark keeps its red border and loses its fill and its white shadow.

## Not included

- Enlarged columns with the reading under each, and photo plates.
- Any new field. The plate reads the boxes, transcription and translation that records already have.

Nobody creates or edits anything here, so there is no lifecycle table.

## Done when

- A book of an invented family shows the outline and the text in all four cases of the mock, on A4 and in the phone edition.
- Tests cover translation, transcription only, no text, no boxes, several boxes, a box that fills the strip, a long text, and each privacy rule.
- A plate without boxes and text gives the same HTML as before.
- In the second PR, a PDF of a record page, printed with background graphics off, shows the handwriting inside the red border.
- `built.png` stands beside the mock, and `docs/book-export.md` describes the plate.
- `uvx --from pytest pytest -q` and the web tests pass.

The website fix waits until the living-people fix is on `main`. The book part does not depend on it.

## Build

Failing tests first, one commit per task.

1. **Plate data and privacy.** `engine/core/book_model.py`: boxes, text and its kind on `ArchivalPlate`, and the privacy rules. `tests/test_book_plates.py`. Depends on: none.
2. **Plate drawing.** `engine/core/export_book.py`: outline, text, image size, page breaks and report. `tests/test_book_plates.py`, `docs/book-export.md`, `built.png`. Depends on: 1.
3. **Website print fault,** its own PR. `engine/web/src/styles/global.css`. Depends on: the living-people fix on `main`.
