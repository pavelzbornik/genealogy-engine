# GEDCOM import fidelity: input profiles, packages, sources, citations and media

Status: approved on 20 December 2026 at 16d0b97 for the fictional prototype. Version 1 defaults are under "Decisions for version 1".

The engine already imports GEDCOM 5.5 and 5.5.1 people, families and events (`engine/core/import_gedcom.py`). A file from another program carries more: the sources the researcher used, a citation with page and quality on each fact, shared notes and photos, and it often arrives as a ZIP with its media. Today the importer keeps none of that and does not say so. This spec extends the existing importer and adds a package reader so that:

- a strict **publication profile** decides, before anything is rendered, whether a file or ZIP is a valid book input, and says exactly why not;
- the broader **local profile** keeps today's tolerant import for people working in their own workspace;
- sources, citations, notes and media come in where the engine can hold them faithfully, with what a researcher *cited* kept apart from what this workspace has *read*;
- every line and every package entry is accounted for, so nothing is dropped or accepted without a report entry;
- the publishing layer gets an inventory of files and resolved references, and makes the final decisions on the manifest and on files nobody claims;
- privacy restrictions hold, nothing is fetched from the network, and nothing is published on its own.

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

The importer also decodes any file that is not UTF-8 as Latin-1, so an ANSEL or UTF-16 file imports as garbled names without a warning, and it accepts a file without a header or trailer.

## Input profiles

Both profiles use the same parser, the same package reader and the same report. They differ only in what they refuse.

| | Publication profile (version 1) | Local profile |
|---|---|---|
| Who uses it | any caller preparing a shareable or printable book: the local publishing command, an agent, or a service that saved an upload to local disk | `engine import-gedcom` in a researcher's own workspace |
| Accepted inputs | a standalone `.ged`; a tree-and-media ZIP; a publication ZIP (see below) | the same, plus a folder |
| GEDCOM version | 5.5.1 | 5.5 and 5.5.1; other versions imported with a warning, as today |
| Encodings | see Decoding | the same, with today's Latin-1 fallback kept but reported |
| Structure errors (no header, no trailer, no usable person, broken levels) | refused | reported; imported where today's parser can |
| Entries nobody references | listed as `unassigned`; the publishing layer refuses them before rendering | listed, left alone |

The three publication inputs:

| Input | Contents | What the book can include |
|---|---|---|
| Standalone GEDCOM | one GEDCOM 5.5.1 file | facts and charts; every media link is reported as an omission |
| Tree-and-media ZIP | exactly one GEDCOM, plus only supported images that the GEDCOM references; a ZIP holding only the GEDCOM also qualifies | the same, plus linked photos the author approves |
| Publication ZIP | one GEDCOM and a root `publication.json`, with stories and extra illustrations declared there | the same, plus authored chapters, placement, captions and permissions |

A tree-and-media ZIP needs no manifest, so exports from genealogy programs that bundle a tree with its linked images work as they are.

## Package checks

Two entry points in the import layer, plus `check_image` (see Image checks), which the publishing layer also calls:

- `open_package(path, tmp_dir, gedcom=None) -> Package` identifies the input, applies the size and archive rules, extracts a ZIP into `tmp_dir`, and finds the GEDCOM (or the one the caller names). It writes nothing outside `tmp_dir`.
- `account(package, profile="publication") -> report` is read-only. It runs the decoding, structure, path and image checks, builds the inventory and returns the report described below. It never writes to a workspace. The publication profile is the default; the local command passes `profile="local"`.

The import layer defines no wrapper of its own. The publishing layer's `inspect_input(path)` (in `engine/core/publication.py`) calls `open_package` and then `account`, so there is one function of that name.

A caller runs the checks before asking the author to confirm a selection, and must run them again on the copy it renders from. None of them opens a network connection, resolves a URL or asks for credentials.

### What a file is

Under the publication profile the selected input, a plain `.ged` or a ZIP, may be at most 50 MB as given. The extension is only a hint. The reader decides by content: a ZIP by its local file header, a GEDCOM by a first record `0 HEAD` after an optional byte order mark. A `.gdz` file or a GEDCOM declaring `GEDC.VERS 7.x` gets `version_unsupported` with the message "GEDCOM 7 and GEDZIP are not supported yet. Export GEDCOM 5.5.1 from your genealogy program." Anything else gets `not_a_tree`, with the message "We need your family tree. Choose the .ged file exported by your genealogy program."

### Archive rules

A ZIP is refused, naming the entry and the rule, when:

- the entries exceed 2,000, 500 MB expanded, 25 MB for one image, or a 100:1 expansion ratio (the 50 MB input limit above applies first);
- an entry is encrypted, a symlink, a device or other special file, or an archive itself;
- an entry name is absolute, has a drive letter, contains `..`, a NUL or a backslash, or collides with another entry after Unicode NFC normalisation and case folding;
- the ZIP holds no GEDCOM (`not_a_tree`) or more than one (`multiple_trees`, listing the candidates so the author can pick one; the reader never guesses or combines trees).

Only regular files and directory entries are eligible. The package root is the ZIP root. Extraction writes only inside `tmp_dir`, and the caller deletes `tmp_dir` after the run, a refusal, a cancellation or expiry. The reader keeps no copy.

### Decoding

| Declared `CHAR` and bytes | Result |
|---|---|
| `UTF-8`, with or without BOM, valid UTF-8 | read |
| `ASCII`, bytes all below 0x80 | read |
| `UNICODE` with a UTF-16 BOM | read |
| `ANSEL`, or bytes that do not decode as declared | publication: refused with `charset_unsupported` ("Export the tree again with UTF-8 encoding"); local: today's Latin-1 fallback, reported |
| `CHAR` missing | read as UTF-8 if the bytes are valid UTF-8, with `charset_missing` reported as an omission note; otherwise refused with `charset_unsupported` under the publication profile, Latin-1 fallback under the local profile |

### Tree structure

The publication profile refuses a GEDCOM, with the line number, when it has no `HEAD` with `GEDC.VERS` (a missing `CHAR` follows the decoding table above and is not a structure error), no `TRLR`, a level that jumps by more than one, a line that does not parse, a duplicate xref, or no usable person (an `INDI` with a name or a vital event). These are `structure_invalid`. A pointer to a record that does not exist is not a structure error: it is reported as `unresolved_xref` and the material it carried is omitted, so one dangling link does not block a book.

### Media paths

A GEDCOM `FILE` path resolves relative to the folder holding the GEDCOM. A manifest path resolves relative to the package root. The publishing layer calls the reader's resolver for manifest paths, so both use one set of rules:

| `FILE` value | Result |
|---|---|
| relative, resolves to exactly one entry inside the package | resolved |
| relative with backslash separators | read as `/` separators, then as above, reported `path_normalised` |
| URL (`http:`, `https:`, `ftp:`, `file:`, `data:` …) | `remote_not_fetched`; zero requests |
| absolute path, drive letter, or `..` leaving the package | `unsafe_path`, never opened |
| relative, no matching entry | `missing_file` |
| matches more than one entry after normalisation | `ambiguous_path` |

A standalone GEDCOM has no package, so every `FILE` is reported with its outcome and nothing is opened.

### Image checks

`check_image(path, profile)` is one function, and the publishing layer calls the same function for supplementary illustrations. An image passes only when it is a regular file of at most 25 MB whose content is JPEG, PNG or WebP and matches its extension.

- **Publication profile.** Every image that could reach the book, whether GEDCOM-linked or supplementary, must decode in full: all pixel data read without error, and dimensions within 12,000 pixels a side and 50 megapixels. A header alone does not count. Decoding uses Pillow when it can be imported. The engine declares no dependencies today, and Pillow stays optional: WeasyPrint, the optional PDF renderer, depends on it, so an environment that can print PDFs usually has it. When no decoder is installed, each image fails with `image_decoder_unavailable` and the correction "Install Pillow to include these photos, or retry with the tree alone". A package with no images, or a standalone GEDCOM, is checked and imported as normal.
- **Local profile.** The header and dimensions are read without a decoder, as a quick check. A full decode runs when a decoder is installed.

A failed check is `unsupported_format` (wrong or unreadable content) or `image_decoder_unavailable`. The decoder runs on the copy in `tmp_dir`, with the library's decompression-bomb limit set to the pixel cap above.

### Inventory handed to the publishing layer

The reader returns an inventory. The publishing layer uses it to validate the manifest and to reject files nobody claims; the reader does neither, and it never parses `publication.json`.

```json
{
  "profile": "publication",
  "input": {"kind": "zip", "gedcom": "tree.ged", "version": "5.5.1", "charset": "UTF-8"},
  "selection_digest": "sha256:…",
  "entries": [
    {"path": "tree.ged", "role": "gedcom", "bytes": 5210},
    {"path": "media/mill.jpg", "role": "gedcom_media", "format": "jpeg", "width": 640, "height": 480, "refs": ["@M1@"]},
    {"path": "publication.json", "role": "manifest_candidate"},
    {"path": "stories/wedding.md", "role": "unassigned"}
  ],
  "media_links": [
    {"ref": "@M1@", "owners": ["@I1@"], "file": "media/mill.jpg", "outcome": "resolved"},
    {"ref": "@I2@", "owners": ["@I2@"], "outcome": "missing_file"}
  ]
}
```

- `role` is `gedcom`, `gedcom_media` (an image the GEDCOM references, with every pointer that names it, deduplicated), `withheld` (an image only restricted people link to: never offered, never named elsewhere), `manifest_candidate` (only `publication.json` at the root), `directory`, or `unassigned` (everything else). A file referenced by both the GEDCOM and the manifest is `gedcom_media`; the publishing layer adds the manifest's claim.
- `individuals` lists every INDI xref; `restricted_individuals` lists the restricted ones among them, so the publishing layer can say a manifest names a withheld person rather than an unknown one. Both stay in the full view on the author's device; the redacted view keeps only the restricted number.
- `media_links` lists every GEDCOM media link with its outcome. These are **missing GEDCOM links**: omissions the author is told about, which never block a book. A **broken manifest declaration** (a declared chapter, family or illustration that does not resolve) is the publishing layer's error and stops the build before rendering. The two never share a reason code.
- `selection_digest` is the SHA-256 of the exact bytes of the input as selected: the `.ged` file or the ZIP file, before extraction, not a value rebuilt from entries. The author's confirmation binds to it, and the copy that is rendered must have the same digest. Any change to the selection, including a tree-only retry, gives a new digest and needs a fresh confirmation and transfer. The digest is computed and compared on the author's device and by the receiving side; it never goes through an agent's model.
- Inventory paths are package entry names. They are for the author's own screen.

### Two views of every report

The full view names files, xrefs and tag paths, for the author on their own device. The redacted view keeps only counts and reason codes, with no digest, file names, xrefs, titles, captions or person names. A caller that passes a summary through an agent's model, a log or any remote channel uses the redacted view. For example: "12 photo links found. No photos included. 0 requests made."

## Mapping

Everything maps onto models the engine already has. The only new values are a portal and an extraction state.

### Sources become referenced volumes

A `0 @Sx@ SOUR` record becomes one volume, `ged_<file-slug>_<xref>`, wherever it appears in the file. References resolve in a second pass, so a source defined after its first citation works.

| GEDCOM | Volume field |
|---|---|
| `TITL` | `title` |
| `REPO` → `NAME` | `archive` |
| `REPO` → `CALN`, `AUTH`, `PUBL`, `NOTE` | `extra.call_number`, `extra.author`, `extra.publication`, `extra.note` |
| (always) | `portal: "gedcom"`, `kind: "external_tree"` (no jurisdiction or scan is expected, as for other trees), `extra.cited_by: {"file": "<basename>", "xref": "@S1@"}` |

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

### Visibility of imported citations: private until reviewed

Version 1 uses option A of the three that were considered:

| Option | Book source register | Website record pages |
|---|---|---|
| A. Private until reviewed (chosen) | not listed until the author marks the volume public | hidden, like family volumes |
| B. Book only | listed | hidden |
| C. Public | listed | shown |

Sync applies the family-volume rule to `portal: "gedcom"` as well: their records get `records.private = 1` unless the volume sets `extra.public: true`. Because a citation's page or text is the record's title, sync also moves an unreviewed record's title and date into `private_record_texts` and blanks the volume's title, archive and notes in the shared tables, so the website shows none of them. A record whose volume entry is missing keeps its title and date back the same way, since nothing shows it was reviewed. `report record` merges them back for the author, in the short list for a broad query too. The author reviews another researcher's references and marks a volume public with `registry upsert volumes <id> '{"extra":{"public":true}}'`. Until then a book from a fresh import has an empty source register, and the import report says how many cited records wait for review. Existing portals are unchanged.

### Shared notes are resolved

`1 NOTE @N1@` reads the text of `0 @N1@ NOTE` with its `CONT`/`CONC`. A pointer to a missing note is reported `unresolved_xref` and adds nothing.

### Media stay out until the author approves them

The website lists every entry in `documents.json`, so an imported image must never land there on its own. GEDCOM carries no reproduction rights, so every GEDCOM-linked image starts as `review_required`.

The publishing layer resolves the manifest and the author's confirmation, then passes `approved_media`, a list of `{"path", "caption", "kind", "rights"}` with package-root paths (`--approve-media PATH` on the local command line, repeatable). `extra_media` takes author files that no `OBJE` names, such as an illustration, with the same fields and the same checks. Only `rights: "permitted"` together with the author's confirmation counts. `review_required`, `withheld` or missing rights leave the file out, counted `not_approved`. A declaration never overrides a restriction.

An approved file is copied unchanged to `documents/ged_<id><ext>`. The original is never modified. `documents.json` gets the caption (the given one, else `TITL`, else empty), the people it shows (a family's media belongs to both partners), `source: {"file", "path", "xref", "title", "supplied_by": "gedcom" | "author"}`, `approved_for_book: true` and `private: true`. Sync leaves private documents out of the website's tables until the author sets `"private": false`. An approval for a path that is not a candidate is refused with its reason, and the file is never copied.

Whether approved media appear on the website as well as in the book is part of the open visibility decision. Approving a file for a book draft does not by itself publish it anywhere else.

### Nothing unsupported is lost silently

Every line of the GEDCOM is either consumed by the mapping above or reported under its tag path, for example `INDI._MILT`, `INDI.BIRT.AGE` or `HEAD.SUBM`, with a count and the xrefs of the records it sits in. Nothing is guessed from a reported line. Reported lines never block a publication input; the author sees them as omissions.

## Import report

`account(package, profile="publication")` returns the inventory and the report without writing to a workspace. `import_gedcom_to_workspace` returns the same object under `fidelity` and writes it to `data/gedcom-import.json`. Sync does not read that file.

```json
{
  "schema": 1,
  "profile": "publication",
  "input": {"kind": "zip", "gedcom": "tree.ged", "version": "5.5.1", "charset": "UTF-8"},
  "verdict": "accepted",
  "lines": {"total": 126, "consumed": 118, "reported": 8},
  "categories": {
    "sources":   {"read": 4, "mapped": 4, "skipped": 0, "flagged": 0},
    "citations": {"read": 9, "mapped": 8, "skipped": 0, "flagged": 1},
    "media":     {"read": 7, "mapped": 0, "skipped": 3, "flagged": 4},
    "notes":     {"read": 1, "mapped": 1, "skipped": 0, "flagged": 0},
    "other":     {"read": 4, "mapped": 0, "skipped": 0, "flagged": 4}
  },
  "refusals": [],
  "issues": [{"category": "media", "reason": "missing_file", "refs": ["@I2@"], "count": 1}],
  "unsupported": [{"path": "INDI._MILT", "count": 1, "refs": ["@I2@"]}]
}
```

The numbers above are illustrative. Rules:

- `verdict` is `accepted` or `refused`. A refusal lists each failing check in `refusals` with its reason code, entry or line, and a correction for the author. The reader stops at the first fatal archive or structure error and does not read further.
- Under the publication profile, an image **present in the package** that fails `check_image` (`unsupported_format` or `image_decoder_unavailable`) refuses the package, whether the GEDCOM links it or the manifest declares it. The correction offers a fixed package or an explicit retry with the tree alone, which is a new selection. This differs from a GEDCOM link to a file that is **absent** (`missing_file`, `remote_not_fetched`, `unsafe_path`): that is an omission reported to the author and never blocks the book.
- In every category `read = mapped + skipped + flagged`, and `lines.total = lines.consumed + lines.reported`.
- `skipped` is material left out on purpose (an unapproved image, a restricted citation), and `flagged` is material the importer could not use.
- Reason codes: `not_a_tree`, `multiple_trees`, `input_unsupported` (a folder under the publication profile), `archive_limit`, `archive_entry_unsafe`, `archive_damaged`, `structure_invalid`, `version_unsupported`, `charset_unsupported`, `charset_missing`, `unresolved_xref`, `unsafe_path`, `remote_not_fetched`, `missing_file`, `ambiguous_path`, `unsupported_format`, `image_decoder_unavailable`, `not_approved`, `approval_refused`, `restricted`, `no_target`, `awaiting_review`, `unsupported_tag`, `unassigned`. A media link whose backslashes or letter case had to be normalised carries `normalised: true` instead of a separate code.
- Issue categories are the five counted ones plus `tree` (decoding, structure, version and dangling family links) and `package` (unassigned entries).
- Until the importer maps a structure, `account` reports it under `unsupported_tag`, so `mapped` stays honest at every commit. The sources, citations, notes and media mapping moves those counts to `mapped` in the same change.
- Restricted material appears only as a count, never as a candidate or under its xref, in either view.

## Exporter compatibility

The publication profile must accept, without a manifest:

- the engine's own bundle export (`export gedcom --bundle`): one GEDCOM 5.5.1 at the ZIP root, UTF-8, images under `media/` named by relative `FILE` paths;
- a generic program export in the same shape: one tree, a media folder, relative paths, some with backslash separators.

Each gets a synthetic fixture built at test time. Other programs and dialects are tested one at a time, with their own fixture, before they are added to a published compatibility list. Until then, their unknown tags are reported, never guessed.

## Privacy

The privacy work (`fix/gedcom-publication-privacy`) maps individual `RESN` to `privacy: "restricted"` and leaves out events under an event- or family-level `RESN`. It treats any value other than `locked` as a restriction, so a value it cannot interpret keeps the material out. This spec adds no rule of its own. It applies the same checks at the same points:

- the parsed `resn` sets with `_restricts()` from `import_gedcom.py` for events and families, and `is_restricted()` / `is_withheld()` from `publication_privacy.py` for people;
- a citation or `OBJE` on a restricted person, or on an event or family left out, is not imported, is never offered as a candidate, and counts `restricted`;
- a record cited by both restricted and unrestricted facts keeps only the unrestricted links;
- `approved_media` or `extra_media` naming a file that belongs only to restricted people is refused with `restricted`, whatever its declared rights.

This work starts after the privacy work merges.

## Ownership with the publishing workflow

Agreed with the local publishing workflow on 19 December 2026, subject to approval of both specs.

| Part | Owner |
|---|---|
| Content sniffing, archive rules, decoding, tree structure and version checks, path resolution, image checks (`check_image`, with a full decode under the publication profile), the inventory, the selection digest, GEDCOM parsing, the import report and its redacted view | this importer |
| `publication.json` (`genealogy-publication-input` v1): schema, version, `tree`, `audience`, focus, chapters, illustrations, captions, rights, consent, and the errors for broken declarations | the publishing workflow, using the importer's resolver for paths |
| Final rejection of `unassigned` entries before rendering, and the offer to continue with the tree alone | the publishing workflow |
| Copying author stories into the workspace (`data/story.md`, `data/stories/*.md`) | the publishing workflow |
| Confirmation of the exact selection and destination before any transfer, and deleting temporary inputs | the caller |

## Re-import and existing workspaces

With `replace_existing=True` (the default), re-import first removes the volumes, records, documents and document files an earlier GEDCOM import wrote (ids starting `ged_`). It leaves every other volume, record and document alone. With `replace_existing=False` it adds to them and refuses an id that already exists.

Native workspaces never call the importer, so `record apply`, family volumes, the book and the website behave as before. The engine's own GEDCOM export already writes `SOUR`, `PAGE`, `QUAY` and `OBJE`, so an engine export imported again keeps its citations.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Imported volume | import | `registry show volumes` | `registry upsert volumes` (including `extra.public` under option A) | `registry remove volumes`, or re-import | removal refuses while records use it (existing rule) |
| Cited record | import | `record show` | `record update`; `record apply` after reading it makes it `complete` | `record remove`, or re-import | existing commands |
| Approved document | `approved_media` / `extra_media` at import | `registry show documents` | `registry upsert documents` (caption) | re-import without it, or `registry remove documents` | `registry remove` leaves the copied file; re-import removes both |
| Import report | import or `account` | `data/gedcom-import.json` | no: it records one run | re-import overwrites it | `--merge` keeps the earlier reports under `earlier` |
| Temporary package folder | `open_package` | n/a | n/a | the caller deletes it | the reader keeps no copy |

There is no separate approve or withdraw command. A publishing workspace is rebuilt from its input, so the approval list is the control.

## Behaviour cases

Each case becomes one test with synthetic data built in the test. Paths and names are invented.

**Standalone tree with photo links**
Given a GEDCOM 5.5.1 file with 12 `OBJE` links to `https://` URLs and no local images
When it is inspected under the publication profile
Then the verdict is `accepted`, media reads 12/0/0/12 with `remote_not_fetched`, the redacted summary says "12 photo links found. No photos included.", and a test socket guard records zero connection attempts.

**No tree in the ZIP**
Given a ZIP of `.docx` files and loose `.jpg` files
Then the verdict is `refused` with `not_a_tree` and the message asking for the `.ged` file, and nothing is extracted beyond the checked headers.

**Tree with unassigned extras**
Given a ZIP with one tree, a `.docx` and 40 images no `OBJE` references, and no manifest
Then the verdict is `accepted` for the tree, the `.docx` and the 40 images are `unassigned` in the inventory, and the report states that the publishing layer must refuse the package or continue with the tree alone. The importer imports none of them.

**Two trees**
Given a ZIP with two `.ged` files
Then the verdict is `refused` with `multiple_trees`, both names are listed, and no tree is parsed.

**Tree-and-media ZIP from an exporter**
Given the engine's own bundle export of a test workspace with two linked images
Then the verdict is `accepted` without a manifest, both images are `gedcom_media` with `review_required`, and the tree imports with its citations.

**Backslash paths**
Given an `OBJE` with `FILE media\portrait.jpg` and the entry `media/portrait.jpg`
Then the link resolves, with `path_normalised` in the report.

**Missing link against a broken declaration**
Given a GEDCOM `OBJE` naming `media/gone.jpg`, which is not in the ZIP
Then it is a `missing_file` omission and the verdict stays `accepted`.
Given a manifest illustration naming `media/gone.jpg`
Then the importer's resolver returns `missing_file` for that path, and the publishing layer (not the importer) stops the build with its own declaration error.

**Unsafe archive entries**
Given ZIPs with a `../evil.txt` entry, an absolute entry, a symlink entry, an encrypted entry, a nested ZIP, two entries differing only in case, or an entry over 25 MB
Then each is refused with `archive_entry_unsafe` or `archive_limit` naming that entry, and no file is written outside `tmp_dir`.

**Expansion bomb**
Given a ZIP whose declared sizes pass but whose stream expands past 100:1
Then extraction stops at the limit with `archive_limit`, and the partial file is removed.

**Wrong content behind the extension**
Given `photo.jpg` containing PNG bytes, and `tree.ged` containing a ZIP
Then the image is `unsupported_format` and the tree is read as the ZIP it is.

**Image that does not decode**
Given a JPEG with a valid header and truncated pixel data, linked from the GEDCOM, and the same file declared as a supplementary illustration
Then under the publication profile both fail `unsupported_format` through the same `check_image` call, and the package is `refused` with a correction offering a fixed package or a tree-only retry. Nothing is imported until one of them is chosen.
When the author retries with the tree alone
Then it is a new selection with a new digest, it is `accepted`, and the link to the image is reported as an omission.

**No decoder installed**
Given the decoder import blocked in the test
When a tree-and-media ZIP with two linked images is inspected under the publication profile
Then the package is `refused` with `image_decoder_unavailable` for both images and the install-or-tree-only correction, and a standalone GEDCOM inspected the same way is `accepted`.

**Version and encoding**
Given a GEDCOM declaring `VERS 7.0`, a `.gdz` file, an `ANSEL` file, a UTF-8 file with a BOM, and a valid UTF-8 file with no `CHAR`
Then the first two get `version_unsupported` with the re-export message, the third gets `charset_unsupported` under the publication profile and a reported Latin-1 fallback under the local profile, the fourth reads normally, and the fifth reads with a `charset_missing` note.

**Broken structure**
Given a GEDCOM without `TRLR`, one with a level jump from 1 to 3, one with a duplicate xref, and one with only a header
Then each is refused with `structure_invalid` and the line number under the publication profile. The local profile imports the first three as today and reports the problems.

**Dangling pointer**
Given a citation to `@S9@` that does not exist
Then the citation is `unresolved_xref`, the event is imported without it, and the verdict stays `accepted`.

**Sources and citations**
Given `fidelity-551.ged`
Then import writes 5 volumes (4 sources plus the text-only one) and 7 cited records, one cited by two events, with QUAY mapped to `doc`, `prob`, `fam` and `mh`, the person-level citation in `legacy_record_links`, Tobias's notes holding the ledger text, and `INDI._MILT`, `HEAD.SUBM`, `HEAD.NOTE` and the `SUBM` record under `unsupported`, with `lines.total` equal to 126.

**Approval**
Given `fidelity-551.ged` in a folder with its images, and `approved_media=[{"path": "media/mill.jpg", "rights": "permitted"}]`
Then one document is written with its source attribution, the file is copied byte for byte, `media/tobias.png` stays out as `not_approved`, and the input folder hashes the same before and after.
Given the same approval with `rights: "review_required"`, or no rights
Then nothing is copied and the file counts `not_approved`.

**Restriction wins**
Given a restricted person with a cited birth and a linked image, and an approval for that image with `rights: "permitted"`
Then no record, evidence, candidate or document comes from that person, the approval is refused with `restricted`, and both report views show only counts.

**Changed selection**
Given an inspected package and its digest
Then the digest equals `sha256` of the package file's bytes.
When one image is added or one byte of the tree changes
Then the digest changes. The redacted view of either report contains no digest.

**Size limit on a plain tree**
Given a standalone `.ged` of 51 MB
Then under the publication profile it is `refused` with `archive_limit` before parsing, and under the local profile it is read.

**Same input, any caller**
Given the same ZIP inspected by the local command and by a caller that received it as an upload
Then both reports, inventories and digests are identical.

**Re-import**
Given an imported workspace with a hand-made volume and record
When the same GEDCOM is imported again with a shorter approval list
Then the dropped document and its file are removed, and the hand-made volume and record are untouched.

**Round trip**
Given a test workspace with records and crops
When it is exported with the engine's GEDCOM bundle export and imported again
Then its citations come back as cited records.

## Decisions for version 1

Approved on 20 December 2026 for the fictional prototype, with the conservative defaults:

1. Visibility: option A. Imported citations and approved media stay private until the author reviews them.
2. `UNICODE` (UTF-16 with a byte order mark) is read. It decodes without guessing.
3. Archive tool metadata (`__MACOSX/`, `.DS_Store`, `Thumbs.db`) gets no special case. It is `unassigned` like any other unexpected entry, so the publishing layer refuses the package with a correction.
4. The package root is the ZIP root. A ZIP whose entries all sit in one top folder is not unwrapped, and `publication.json` counts only at the root.
5. Absolute `FILE` paths (`C:\Users\…\photo.jpg`) are `unsafe_path`. Nothing is matched by file name.
6. Full-decode caps: 12,000 pixels a side and 50 megapixels.

## Out of scope

- How the report, the source register and photo plates look (the publishing workflow).
- The manifest's schema and its validation (the publishing workflow).
- `RESN` rules themselves (the privacy work).
- Parsing GEDCOM 7.0, GEDZIP and vendor extensions (`_PHOTO`, `_PRIM`, …) beyond reporting them as unsupported.
- Downloading remote media, converting formats, reading text from scans.
- Receiving uploads, accounts, retention, page counts and prices. The engine reports layout facts such as page counts; any price belongs to whoever quotes a print job.

## Done when

To be confirmed at approval:

- Every behaviour case above passes as a test with synthetic data.
- On `fidelity-551.ged`, `account()` reports exactly sources 4/4/0/0, citations 9/8/0/1, notes 1/1/0/0, media 7/0/3/4 and other 4/0/0/4.
- A socket guard in the test suite records zero network attempts across all import tests.
- `uvx --from pytest pytest -q` passes, the new tests pass on Python 3.9, and no dependency is added.

## Build (after approval)

Write the failing test first, then the code, and commit after each task. New logic goes in `engine/core/gedcom_package.py` and `engine/core/gedcom_fidelity.py`. `import_gedcom.py` gets small hooks only.

1. Package reader: `open_package` and `account`; content sniffing, size and archive rules, decoding, structure and version checks, path resolver, `check_image` with the optional full decode, inventory, digest of the input bytes, redacted view.
2. Line accounting and report, shared notes, unsupported paths.
3. Sources and citations: volumes, cited records, evidence, `extraction_state: "cited"` in the audits, the chosen visibility option, re-import cleanup.
4. Media: candidates, approvals, documents, privacy refusals.
