# Reader compatibility checks

Use the [versioning checklist](versioning.md#10-readiness-checklist) when
changing a format. The engine version and a file's format number can change
independently. The examples below use invented families. They check the
current readers against older inputs and the parts of current output an
older consumer needs.

## What each reader accepts

| Reader | Earlier and current inputs | Refusal or recovery |
| --- | --- | --- |
| [GEDCOM accounting](../tests/test_gedcom_fidelity.py) and [publication inspection](../tests/test_publication_contract.py) | Local accounting reads 5.5 and 5.5.1. Publication accepts 5.5.1 alone or in a ZIP. | Publication refuses 5.5, 7.0 and GEDZIP. Local accounting can report an unsupported version as an issue. That does not establish support for importing GEDCOM 7. |
| [Publication input](../tests/test_reader_compatibility.py) | Version 1 of `genealogy-publication-input` accepts an illustration path or an object specifying a file, section and paragraph. Both retain the media permissions. | An out-of-range paragraph, an unknown format or version 2 blocks the proof. See the [manifest checks](../tests/test_publication_input.py). |
| [Chart reports](../engine/core/publication.py) | The publisher reads a renderer's in-memory report. The [early couple report](../tests/fixtures/readers/couple.json) predates `kind` and requested depth. Version 1 can supply warning codes or let the publisher interpret older warning text. | Only a shared report with version 1 and an empty clearance list clears a poster. [Missing fields, private output, a failed check and version 2](../tests/test_publication.py) leave it out. There is no chart JSON file importer. |
| [Proof and approval](../tests/test_publication_flow.py) | The publisher reads its own version 1 settings, proof report and approval. [Earlier proofs](../tests/test_publication_posters.py) lack a poster style and default to cards. Current proofs can also include a name poster and list. | Open decisions and changed hashes prevent approval. A rebuild cancels it. These files are internal state. The code does not validate every version field on reload. |
| [Edition packages](../tests/test_publication_package.py) | The index (`family-edition`), print handoff and reader package are version 1 outputs. The book-only fixture checks the original fields. The real edition adds both posters, a list, a story and a portrait. | The packager rejects missing approval or a changed file. Tests read the manifests and verify hashes. The engine does not import completed editions or test an external print service. |
| [Upload discovery](../tests/test_publication_upload.py) | The connector reads `genealogy-upload` version 1. Additional fields are harmless. | A different version raises `contract_unsupported`. Checks use a local test host or a stub. |
| [Bundled skills](../tests/test_skills_sync.py) | A small schema 1 bundle and the [current manifest](../engine/skills/manifest.json) select common and adapter skills. A second sync adds guides and preserves local notes. | A selected skill without its source fails. The schema number describes the manifest. Sync does not reject another number by itself. [Command checks](../tests/test_skill_commands.py) parse the bundled examples. |
| [Merge history](../tests/test_merge_undo.py) | The list recognizes unversioned whole-file records and version 2 changes to individual entries. | Undo refuses old and unknown formats. [Compaction](../tests/test_merge_compact.py) needs matching history to convert an old record. |

## Derived files and the website

* [Sync](../tests/test_incremental_sync.py) reads canonical workspace files.
  A database with an old schema needs a rebuild. The tests cover [old date
  precision words](../tests/test_precision_words.py), [stale living
  flags](../tests/test_living_rough_births.py) and [visitor search
  entries](../tests/test_visitor_index.py). The [coverage cache](../tests/test_coverage_worklist.py)
  holds snapshot IDs. The reader rebuilds a mismatched cache from the source
  snapshots and writes version 2.
* The [website database tests](../engine/web/scripts/db.test.mjs) exercise
  older computed dates and records without newer organization fields.
  [Restriction tests](../engine/web/scripts/restricted.test.mjs) cover old
  search entries, earlier drawings and a damaged schema. These cases do
  not promise that arbitrary SQLite schemas work.
* The [Python](../tests/test_book_guard_merge.py) and [website](../engine/web/scripts/bookLibrary.test.mjs)
  readers require version 2 of the book catalog's privacy guard. Both
  [check current permissions](../tests/test_book_permissions.py) for
  questions and evidence. A damaged or version 1 guard hides the entire
  library. [Rebuild the library](book-export.md#website-downloads) to
  restore downloads. Old readers reject the new guard too.
* [Local data tests](../tests/test_open_data.py) and [optional database
  tests](../tests/test_optional_data_readers.py) use fictional Czech DuckDB
  tables and French Parquet files. They check all six Czech datasets,
  including donor privacy, and verify that Sirene respects publication
  status separately for the person and the establishment. INSEE deaths
  require the opposition CSV. Both DuckDB and the PyArrow fallback filter
  excluded acts. These extracts have no engine version number.

## Running the checks

Keep the [normal gate](../AGENTS.md#gate). It runs the test doubles without
installing renderer packages. To cover the optional cases too, install the
native libraries for WeasyPrint and ImageMagick 7 (`magick` on PATH).
Run this selection from the repository root. WeasyPrint 70.0 also exercises
the book layout optimizations tied to that version.
Run the image and PDF checks together. Importing WeasyPrint 70.0 tells
Pillow to accept truncated images. The [GEDCOM decoder tests](../tests/test_gedcom_images.py)
must still reject damaged PNGs in that process.

```sh
uvx --from pytest --with pytest-xdist --with weasyprint==70.0 --with pymupdf \
  --with pillow --with duckdb --with pyarrow pytest -q -rs -n 2 \
  tests/test_reader_compatibility.py tests/test_optional_data_readers.py \
  tests/test_*gedcom*.py tests/test_publication*.py tests/test_*chart*.py \
  tests/test_book_*.py tests/test_export_book.py tests/test_pdf_facts.py \
  tests/test_privacy_contracts.py \
  tests/test_layout.py tests/test_organic_sizes.py tests/test_lifelines_hourglass.py \
  tests/test_it_rubrica.py tests/test_batch.py tests/test_open_data.py
```

[Privacy checks](../tests/test_gedcom_privacy.py) inspect the extracted
text and destinations of the proof and shared PDFs. The package check
opens the approved PDF files and JPEG, compares the quoted book page count,
checks the manifest hashes and changes a portrait after approval to verify
refusal. Automated checks cannot judge who appears in a photograph or what
a story reveals. The [owner review](publishing.md) still applies.

A skip for WeasyPrint or PyMuPDF leaves rendering or PDF inspection
unverified. A Pillow or ImageMagick skip leaves a decoder or resizing path
unverified. A missing database module leaves its query or fallback
unverified. Check the skip summary even when pytest exits successfully.

The regular website suite skips four workspace checks without a database.
Use the [Vale fixture](../engine/web/scripts/fixtures/living_family.py) and
add a place item so the news reader sees both close and broad family news.
Run the privacy suite separately with its own families. Start at the
repository root with a supported Node version. The Playwright setting
keeps other browser versions in a shared cache during installation.

```sh
(
  set -e
  family=$(mktemp -d)
  trap 'rm -rf "$family"' EXIT
  python3 -m engine.web.scripts.fixtures.living_family "$family" en true
  printf '%s\n' '- New map of [Brookford](/place/pl_brookford/).' >> "$family/data/news.md"
  python3 -m engine.web.scripts.fixtures.living_family "$family" en true
  cd engine/web
  npm ci --no-audit
  PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install chromium
  GENEALOGY_ENGINE_DB="$family/work/engine.sqlite" npm test
  npm run test:privacy
)
```
