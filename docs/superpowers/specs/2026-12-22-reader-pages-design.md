# Printed family books for relatives

## Intended UI

Low tier. Keep the existing A4 book typography, with green for the older generation and rust for the line to the child. Show the relationship in words and with connecting lines. Use the same names in the diagram, text and linked register. Give long names room to wrap.

![Family sheet with fictional names](2026-12-22-reader-pages/mock.png)

## Reading order

Use the approved A4 page designs across family, lineage, surname and branch books. Both general and personal editions use the same print rules. Keep the existing tree register, numbering, notes, citations and privacy decisions. The mobile reader and research database keep their complete lists. The public examples use fictional data. The original visual proofs stay with their owners.

The family cover uses a gold fan on deep green and the published line names. Keep the archival cover available, including for descendant books without a root. A regional overview labels places on the map. A historical plate can enlarge a marked detail and retain its attribution. Use published places and available local images. Keep the existing network opt-in, offline fallback and scale. Never infer house ownership or a route.

One compact family sheet introduces a documented household with labelled generations, a line between each parent and child, short biographical text and supporting material where available. Use accepted relationships and eligible people only. Mark uncertain information. Skip a sheet if the evidence is too thin.

Close with up to three readable questions related to the people in the book and room to write. Support curated wording and images through the existing book settings. Omit unsupported claims, exact ages without dates and private details. Keep the complete list available on request. The index groups names by letter, respects Czech and Slovak letter order and aligns page numbers. Apply print typography to prose only.

## Editorial checks

Report possible internal research language separately from the reader pages. Check contents and index numbers against final destinations, including after place references collapse. Report missing checks explicitly when the PDF backend cannot inspect them. Never put private notes into warnings.

## Done when

- Print fixtures show the cover, map detail, biography, closing, and grouped index with appropriate fallbacks.
- Both editions keep each eligible person's destination and all existing sources. Withheld people stay out.
- Tests exercise privacy, navigation, ordering, limited questions, offline rendering and awkward inputs.
- The book cache refreshes. The full engine gate and comparison of rendered PDFs pass.

## Build

Use test-first changes and commit by concern. Run `uvx --from pytest pytest -q tests/test_export_book.py` after each task and `uvx --from pytest pytest -q` before pushing.

In tests/test_export_book.py, test_family_sheet checks links and withheld people, test_print_closing checks the question limit and the complete list, test_print_design checks the cover, map detail and index order, and test_proof_checks checks printed destinations and safe warnings.

1. Reading pages in book_model, export_book and a print helper. Verify links, accuracy, selection and privacy. Depends on: none.
2. Cover, maps and typography in the print renderer and geography helper. Verify A4, duplex, sparse content and long labels. Depends on: 1.
3. Proof checks, library revision, export guide and real print validation. Verify final destinations and all editions. Depends on: 2.
