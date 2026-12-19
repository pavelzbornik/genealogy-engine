# GEDCOM import fidelity: sources, citations, media and packages

Status: draft for review. Not approved. Nothing here is built.

The engine already imports GEDCOM 5.5 and 5.5.1 people, families and events (`engine/core/import_gedcom.py`). A file from another program carries more: the sources the researcher used, a citation with page and quality on each fact, shared notes and photos, and it often arrives as a ZIP with its media. Today the importer keeps none of that and does not say so. This spec extends the existing importer so that it:

- reads a plain GEDCOM, a folder or an ordinary ZIP the same way, whoever calls it;
- brings in sources, citations, notes and media where the engine can hold them faithfully;
- keeps what a researcher *cited* apart from what this workspace has *read*;
- accounts for every line of the file, so nothing unsupported is lost without a report entry;
- preserves privacy restrictions and publishes nothing on its own.

Story Markdown headings were a separate fix, merged in #175.

## What goes wrong today

`tests/fixtures/gedcom/fidelity-551.ged` is an invented GEDCOM 5.5.1 file: four people, four `SOUR` records (one defined after the citation that uses it, one never cited), a repository, nine citations, a shared `NOTE`, seven media files referenced by `OBJE` (on people, on a family and through an `OBJE` record), a submitter, a header note and a custom tag. Imported on main (e1db30b):

| In the file | After import |
|---|---|
| 4 sources, 1 repository | 0 volumes |
| 9 citations: on events, on a family event, on a person, one with no source record, one to a missing `@S9@` | 0 records; every event cites `record_id: null` with the file name |
| 7 media files: local images, a missing file, a path outside the folder, a URL, a PDF | 0 documents, no report |
| `1 NOTE @N1@` | the person's notes read `@N1@` |
| `_MILT`, `SUBM`, header `NOTE` | dropped without a word |

The same gaps explain a larger fictional export in which 45 sources, 138 citations and two images became nothing.

## Inputs

One entry point takes a path to a `.ged` file, a folder or a `.zip`, and the same code runs for every caller: a local command, an agent working locally, or a service that has received an upload and saved it to local disk. The importer never fetches a URL, never asks for credentials and never writes outside the target workspace and a temporary folder its caller provides. The caller decides how long inputs are kept and deletes the temporary folder.

### Ordinary ZIP packages

`open_package(path, tmp_dir, gedcom=None)` extracts a ZIP into `tmp_dir` and returns the GEDCOM path and the package root that media paths resolve against. It refuses the whole package, naming the entry, when an entry:

- has an absolute name, a drive letter, a `..` component, or a name that differs only in case from another entry;
- is a symlink, a device file or encrypted;
- is itself an archive (no nested ZIPs);
- would push the package past 2,000 entries, 500 MB uncompressed, 25 MB for one media file, or a compression ratio above 100.

A package must hold exactly one `.ged` at any depth, or the caller names one. Other files (stories, a manifest, media no `OBJE` references) are listed in the report under `package` and left for the caller. A folder input gets the same checks without extraction.

### Ownership with the publishing workflow

Agreed with the local publishing workflow on 19 December 2026, subject to approval of both specs.

| Part | Owner |
|---|---|
| Opening a package, path safety, GEDCOM parsing, the import report | this importer |
| A publication manifest such as `publication.json` (`genealogy-publication-input`): its schema, chapters, focus, audience, captions, rights (`permitted`, `review_required`, `withheld`) and consent | the local publishing workflow |
| Copying author stories into the workspace (`data/story.md`, `data/stories/*.md`) | the local publishing workflow |

The importer never reads a manifest. The publishing workflow resolves it and passes plain arguments (see Media).

## Mapping

Everything maps onto models the engine already has. The only new values are a portal and an extraction state.

### Sources become referenced volumes

A `0 @Sx@ SOUR` record becomes one volume, `ged_<file-slug>_<xref>`, wherever it appears in the file. References resolve in a second pass, so a source defined after its first citation works.

| GEDCOM | Volume field |
|---|---|
| `TITL` | `title` |
| `REPO` → `NAME` | `archive` |
| `REPO` → `CALN`, `AUTH`, `PUBL`, `NOTE` | `extra.call_number`, `extra.author`, `extra.publication`, `extra.note` |
| (always) | `portal: "gedcom"`, `kind: "other"`, `extra.cited_by: {"file": "<basename>", "xref": "@S1@"}` |

A source nobody cites still becomes a volume, because the researcher listed it. A volume is a referenced source and proves nothing by itself.

### Citations become cited records

Each distinct (source, `PAGE`) pair becomes one record in that source's volume. The same register entry cited on a baptism and on the father's birth is one record cited twice.

| GEDCOM | Record field |
|---|---|
| `PAGE` | `title` (the volume title when there is no `PAGE`) |
| `DATA` → `TEXT` | `transcription.orig` |
| `DATA` → `DATE` | `date` |
| kind of the cited events, when they all share one kind | `kind`, else `other` |
| (always) | `extraction_state: "cited"`, `read_by: "GEDCOM import"` |

`extraction_state: "cited"` means another researcher cited the entry and nobody has read it in this workspace. Audits that check transcriptions skip it, as they skip `partial`. Reading the scan and running `record apply` makes it `complete`.

The event cites the record with `confidence` taken from `QUAY`, using the mapping the engine's own GEDCOM export already writes: 3 `doc`, 2 `prob`, 1 `fam`, 0 or absent `mh`. Its `note` keeps the file name. An event without a citation keeps today's `record_id: null` evidence.

| Citation | Handling |
|---|---|
| On an event or family event | as above |
| On a person (`1 SOUR` under `INDI`) | record created; the person is linked to it in `legacy_record_links` with `origin: "gedcom"` |
| Text only (`2 SOUR Recollection of …`, no xref) | in one volume per file, `ged_<file-slug>_notes`, titled "Citations without a source record"; the record title is the text |
| To a missing source (`@S9@`) | no record; reported `unresolved_xref` |
| On a restricted person, or an event or family left out for privacy | nothing imported; counted `restricted` |

### Visibility of imported citations (open decision)

Not decided. Each option changes what readers see:

| Option | Book source register | Website record pages |
|---|---|---|
| A. Private until reviewed (proposal) | not listed until the author marks the volume public | hidden, like family volumes |
| B. Book only | listed | hidden |
| C. Public | listed | shown |

The proposal is A. It reuses the family-volume rule (`records.private = 1` unless the volume sets `extra.public: true`) and lets the author review another researcher's references before anyone reads them. Under A, a book from a fresh import has an empty source register until the author reviews, and the import report must say so. Option A changes nothing for existing portals.

### Shared notes are resolved

`1 NOTE @N1@` reads the text of `0 @N1@ NOTE` with its `CONT`/`CONC`. A pointer to a missing note is reported `unresolved_xref` and adds nothing.

### Media stay candidates until the author approves them

The website lists every entry in `documents.json`, so an imported image must never land there on its own. The importer reads every `OBJE` on a person, on a family and as a `0 @Mx@ OBJE` record, counts each file once however many pointers name it, and sorts it:

| File | Outcome |
|---|---|
| Relative path inside the package root, a regular file, `.jpg`, `.jpeg`, `.png` or `.webp`, at most 25 MB, content matching its type | candidate |
| Absolute path, `..` leaving the root, symlink | `unsafe_path`, never opened |
| URL | `remote_not_fetched`; nothing is downloaded |
| Missing file | `missing_file` |
| Other format (`.pdf`, `.tif`, …) or content not matching its type | `unsupported_format` |

The caller approves files with `approved_media`, a list of `{"path", "caption", "kind", "rights"}` with paths relative to the package root (`--approve-media PATH` on the command line, repeatable). `extra_media` takes author files that no `OBJE` names, such as an illustration, with the same fields and the same checks. Only an explicit approval counts. `rights: "review_required"` or `"withheld"`, or a missing approval, leaves the file a candidate, counted `not_approved`.

An approved file is copied unchanged to `documents/ged_<id><ext>`. The original is never modified. `documents.json` gets the caption (the given one, else `TITL`, else empty), the people it shows (a family's media belongs to both partners), and `source: {"file", "path", "xref", "title", "supplied_by": "gedcom" | "author"}`. An approval for a path that is not a candidate is refused with its reason, and the file is never copied.

Whether approved media appear on the website as well as in the book is part of the open visibility decision above. Approving a file for a book draft should not by itself publish it anywhere else.

### Nothing unsupported is lost silently

Every line of the file is either consumed by the mapping above or reported under its tag path, for example `INDI._MILT`, `INDI.BIRT.AGE` or `HEAD.SUBM`, with a count and the xrefs of the records it sits in. Nothing is guessed from a reported line. The report also records the declared `GEDC.VERS` and `CHAR`. A file that declares a version other than 5.5 or 5.5.1, or a character set the importer does not decode (such as `ANSEL`), is still imported as today, with a `version_unsupported` or `charset_unsupported` entry, so the author knows the result needs checking.

## Import report

`account(input)` returns the report without writing anything, so a caller can show it before import. `import_gedcom_to_workspace` returns the same object under `fidelity` and writes it to `data/gedcom-import.json`. Sync does not read that file.

```json
{
  "schema": 1,
  "input": {"kind": "zip", "gedcom": "tree.ged", "version": "5.5.1", "charset": "UTF-8"},
  "lines": {"total": 126, "consumed": 118, "reported": 8},
  "categories": {
    "sources":   {"read": 4, "mapped": 4, "skipped": 0, "flagged": 0},
    "citations": {"read": 9, "mapped": 8, "skipped": 0, "flagged": 1},
    "media":     {"read": 7, "mapped": 0, "skipped": 3, "flagged": 4},
    "notes":     {"read": 1, "mapped": 1, "skipped": 0, "flagged": 0},
    "other":     {"read": 4, "mapped": 0, "skipped": 0, "flagged": 4}
  },
  "issues": [{"category": "media", "reason": "missing_file", "refs": ["@I2@"], "count": 1}],
  "unsupported": [{"path": "INDI._MILT", "count": 1, "refs": ["@I2@"]}],
  "media_candidates": [{"ref": "@M1@", "path": "media/mill.jpg", "title": "…", "person_ids": ["I1"], "approved": false}],
  "package": {"other_files": ["stories/wedding.md"]}
}
```

The numbers above are illustrative. The Done when list fixes the expected ones. Rules:

- in every category `read = mapped + skipped + flagged`, and `lines.total = lines.consumed + lines.reported`;
- `skipped` is material left out on purpose (an unapproved candidate, a restricted citation), `flagged` is material the importer could not use;
- reason codes: `unresolved_xref`, `unsafe_path`, `remote_not_fetched`, `missing_file`, `unsupported_format`, `not_approved`, `restricted`, `unsupported_tag`, `version_unsupported`, `charset_unsupported`;
- `issues` and `unsupported` name xrefs, tag paths, reason codes and package entry names only, never a title, text or person name, so the report cannot leak a protected citation;
- restricted material appears only as a count, never as a candidate or under its xref.

The same report serves the local publishing workflow and any hosted caller. How it is shown to the author is that workflow's decision.

## Privacy

The privacy work (`fix/gedcom-publication-privacy`) maps individual `RESN` to `privacy: "restricted"` and leaves out events under an event- or family-level `RESN`. This spec adds no rule of its own. It applies the same checks at the same points:

- the parsed `resn` sets with `_restricts()` from `import_gedcom.py` for events and families, and `is_restricted()` / `is_withheld()` from `publication_privacy.py` for people;
- a citation or `OBJE` on a restricted person, or on an event or family left out, is not imported and counts `restricted`;
- a record cited by both restricted and unrestricted facts keeps only the unrestricted links;
- `approved_media` or `extra_media` naming a file that belongs only to restricted people is refused with `restricted`.

This work starts after the privacy work merges.

## Re-import and existing workspaces

With `replace_existing=True` (the default), re-import first removes the volumes, records, documents and document files an earlier GEDCOM import wrote (ids starting `ged_`). It leaves every other volume, record and document alone. With `replace_existing=False` it adds to them and refuses an id that already exists.

Native workspaces never call the importer, so `record apply`, family volumes, the book and the website behave as before. The engine's own GEDCOM export already writes `SOUR`, `PAGE`, `QUAY` and `OBJE`, so an engine export imported again keeps its citations.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Imported volume | import | `registry show volumes` | `registry upsert volumes` (including `extra.public` under option A) | `registry remove volumes`, or re-import | removal refuses while records use it (existing rule) |
| Cited record | import | `record show` | `record update`; `record apply` after reading it makes it `complete` | `record remove`, or re-import | existing commands |
| Approved document | `approved_media` / `extra_media` at import | `registry show documents` | `registry upsert documents` (caption) | re-import without it, or `registry remove documents` | `registry remove` leaves the copied file; re-import removes both |
| Import report | import or `account` | `data/gedcom-import.json` | no: it records one run | re-import overwrites it | |
| Package temp folder | `open_package` | n/a | n/a | the caller deletes it | the importer keeps no copy |

There is no separate approve or withdraw command. A publishing workspace is rebuilt from its input, so the approval list is the control.

## Out of scope

- How the report, the source register and photo plates look (the local publishing workflow).
- `RESN` rules themselves (the privacy work).
- Parsing GEDCOM 7.0, GEDZIP and vendor extensions (`_PHOTO`, `_PRIM`, …) beyond reporting them as unsupported.
- Downloading remote media, converting formats, reading text from scans.
- Receiving uploads, accounts, retention policy and any hosted service. A host calls the same entry point on a local copy.

## Done when

To be confirmed at approval:

- On `fidelity-551.ged`, `account()` and import report exactly: sources 4/4/0/0; citations 9/8/0/1 (`@S9@` as `unresolved_xref`); notes 1/1/0/0; media 7/0/3/4 with `media/missing-portrait.jpg` as `missing_file`, `../outside.jpg` as `unsafe_path`, the URL as `remote_not_fetched`, the PDF as `unsupported_format`, and the three local images as `not_approved` candidates; `INDI._MILT`, `HEAD.SUBM`, `HEAD.NOTE` and the `SUBM` record under `unsupported` (other 4/0/0/4); `lines.total` equal to the file's 126 lines.
- Import writes 5 volumes (4 sources plus the text-only one), 7 cited records (one cited by two events), evidence confidences `doc`, `prob`, `fam` and `mh` where the QUAY values say so, the person-level citation in `legacy_record_links`, and Tobias's notes holding the ledger text, not `@N1@`.
- With `approved_media=[{"path": "media/mill.jpg"}]`, one document is written with its source attribution and the file is copied byte for byte. The family image belongs to both partners when approved. `../outside.jpg`, the URL and the PDF are never opened. The input folder is unchanged (hash check).
- The same package as a ZIP gives the same report. ZIPs with a `../` entry, a symlink entry, a nested archive, two `.ged` files or an oversize entry are refused, naming the entry, and nothing is written.
- A restricted person and a restricted family event in the fixture contribute no record, evidence or candidate, and appear in the report only as counts.
- Re-import with a shorter approval list removes the dropped document and its file and leaves a hand-made volume and record in place.
- A book exported from the imported fixture shows the cited records and the approved photo in the way the chosen visibility option says, and never shows an unapproved image. Checked on HTML in a test and by eye on a real PDF.
- An engine GEDCOM export of the test workspace, imported again, keeps its citations.
- `uvx --from pytest pytest -q` passes, the new tests pass on Python 3.9, and no dependency is added.

## Build (after approval)

Write the failing test first, then the code, and commit after each task. New logic goes in `engine/core/gedcom_fidelity.py` and `engine/core/gedcom_package.py`. `import_gedcom.py` gets small hooks only.

1. Line accounting and report (`account`), shared notes, unsupported paths.
2. Sources and citations: volumes, cited records, evidence, `extraction_state: "cited"` in the audits, the chosen visibility option, re-import cleanup.
3. Packages: `open_package` and its refusals.
4. Media: candidates, path and content checks, approvals, documents, privacy refusals.
