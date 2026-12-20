# Guided publishing: implementation plan

Spec: `docs/superpowers/specs/2026-12-19-guided-publishing-design.md` at 594e69d (approved for implementation of the fictional prototype on 20 December 2026).

## Global constraints

- Python 3.9 compatible, stdlib only in the core. WeasyPrint and Pillow stay optional. No network access at validation time.
- Test first: write the failing test, watch it fail, make it pass, commit. Each task names its tests.
- Synthetic data only (`tests/fixtures/publication/`). No private names, paths or services anywhere.
- Gate before every push: `uvx --from pytest pytest -q`.
- Use other branches through their interfaces only: `open_package`, `account` and `check_image` (fidelity branch, not yet implemented), `persons.privacy` (#176), `render_couple_chart(..., audience="shared")` (#177). Code imports them when they exist and reports `*_unavailable` reasons otherwise. It never reimplements them.
- No owner-only print package. Book items are never `shared_clear` until the book renderer states a shared rendering.

## Slices

Each slice is one PR and runs in this thread with executing-plans (7 or fewer tasks each). The slices depend on one another, so they run in order, not as parallel children.

### Slice 1: input checks, headless proof and layout facts (PR A)

| # | Task | Files | Depends on |
|---|---|---|---|
| 1 | Synthetic fixtures: an 8-person GEDCOM, a chapter, two small JPEGs, `publication.json`; a builder for ZIP and fault variants | `tests/fixtures/publication/ashwell/*`, `tests/publication_fixture.py` | none |
| 2 | `publication.json` v1 validation and file assignment against an inventory | `engine/core/publication_input.py`, `tests/test_publication_input.py` | 1 |
| 3 | Stdlib PDF page counter | `engine/core/pdf_facts.py`, `tests/test_pdf_facts.py` | none |
| 4 | `cover` option on `build_book_html` and `export_book` (`include`, `omit`, `only`) | `engine/core/export_book.py`, `tests/test_export_book.py` | none |
| 5 | `inspect_input` for a plain GEDCOM and a native workspace; ZIP and folder inputs go to `open_package` when present, else `package_reader_unavailable` | `engine/core/publication.py`, `tests/test_publication.py` | 2 |
| 6 | `build_proof`: temporary workspace, import or copy, chapters, interior and cover PDFs, layout facts, privacy summary, decisions, file hashes, `report.json` | `engine/core/publication.py`, `tests/test_publication.py` | 3, 4, 5 |
| 7 | CLI `publish <input> <out> --no-browser` and `docs/publishing.md` | `engine/__main__.py`, `docs/publishing.md`, `README.md` | 6 |

Interfaces other slices and threads depend on (from the spec, sent to the print thread):

```python
inspect_input(path, *, profile="publication") -> dict
build_proof(path, out_dir, settings=None) -> dict      # also writes out_dir/proof/report.json
approve(out_dir, expected_hashes) -> dict             # slice 2
package(out_dir, dest_dir, *, parts=("print", "reader")) -> dict   # slice 2
cleanup(out_dir)
```

### Slice 2: local proof page, approval and packages (PR B)

Covers the local proof page (127.0.0.1, token, current decision, Free PDF, Approve edition), `answer`, `approve`, `publish approve` in a terminal, and `package` writing the print handoff and reader package with the shared-clear gate. Branch `feat/publish-approve-package` from main at 12ddbab (#181).

| # | Task | Files | Depends on |
|---|---|---|---|
| 8 | Shared book rendition when `export_book` accepts `rendition`: separate `proof/shared/` and `work/shared/`, `clearance == "passed"` (version 1) clears the book, `SharedEditionBlocked` becomes a blocking decision, `needs_owner_review` becomes owner confirmations. Fail closed without the parameter. | `engine/core/publication.py`, `tests/test_publication.py` | none |
| 9 | `answer(out_dir, decision_id, choice)`: records owner choices in `publish.json` and rebuilds. Restricted people can only be confirmed hidden. | `engine/core/publication.py`, tests | 8 |
| 10 | `approve(out_dir, expected_hashes)` and `publish approve` in a terminal: refuses open decisions, `input_unchecked`, mismatched hashes and missing terminals; writes `approval.json` bound to the shared files' hashes; assigns `publication_id` and `edition_version`. | `engine/core/publication.py`, `engine/__main__.py`, tests | 9 |
| 11 | `package(out_dir, dest, parts)`: edition index, `genealogy-print-handoff` v1 and `genealogy-reader-package` v1 (tree.json, contents.json with story slugs, stories with the three-key front matter, metadata-stripped media, optional book.pdf). Only `shared_clear` items, never proof files, HTML or thumbnails. Refuses `trim_box_mismatch` items for print and owner-only renditions. | `engine/core/publication_package.py`, tests | 10 |
| 12 | Local proof page: stdlib HTTP server on 127.0.0.1 with a run token, page images, the current decision, Free PDF and Approve edition, 403 without the token and 409 with open decisions. | `engine/core/publication_server.py`, `engine/__main__.py`, tests | 9, 10 |
| 13 | Docs and a generated reader and print example for the other threads. | `docs/publishing.md`, `tests/fixtures/` | 11 |

Waiting on the import layer's PR B (`feat/gedcom-source-mapping`, stacked on #176):

- Pass the owner's permitted pictures as `approved_media` and `extra_media` (with `person` xrefs) to `import_gedcom_to_workspace`, which then copies them into `documents/` with `approved_for_book: true`.
- Render `approved_for_book` documents in the proof. The book does not render documents today, and the import thread leaves that to this work. Until then the report keeps saying pictures are accepted but not printed.
- Report `awaiting_review` citations, and let the owner mark a volume public, so the source register fills.
- Use `inventory.restricted_individuals` to tell withheld people from unknown ones.

Agreed inputs for slice 2:

- Book sharing uses #176's shared book privacy API, version 1: `export_book(..., rendition="shared")` returns `privacy.clearance` (`passed` or `not_checked`) and raises `SharedEditionBlocked(.problems)` when clearance fails. The book is `shared_clear` only on `clearance: "passed"`. Blocked problems become a blocking decision. `needs_owner_review` (stories, images) becomes owner confirmations that approval requires. Packages take only the cleared shared files, never the proof.
- A chart item whose PDF trim box disagrees with its report (`trim_box_mismatch`) is refused for the print handoff.
- Reader stories have front matter with exactly `title`, `people` (inline list) and `book_pages` (inline list). `contents.json` chapters carry `story: <slug>`.
- Manifest paths go through the import layer's `resolve_path(package, value, base="root")` once it is pushed.
- The shared book export writes to its own folders (`proof/shared/` for the PDFs, `work/shared/` for the HTML and thumbnails). Packages take only the shared PDFs, never HTML or thumbnails, which can contain local paths.

### Slice 3: local connector and skill (PR C)

Covers `choose_input`, `describe_input`, `select_and_send` with the trusted selection screen, the upload against a local test host, and `engine/skills/genealogy-publish/SKILL.md`.

## Integration still needed

- Fidelity branch code (`open_package`, `account`, `check_image`) for ZIP and folder inputs, the inventory and image decoding.
- #176 for `persons.privacy`, and #177 for the poster and spread.
- A shared rendering mode for the book from the privacy owner, before any book can be shared.
