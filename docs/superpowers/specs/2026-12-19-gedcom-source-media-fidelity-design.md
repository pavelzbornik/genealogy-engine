# GEDCOM source, citation and media fidelity

A GEDCOM export from another program carries more than people and events. It names the sources the researcher used, cites them on each fact with a page and a quality grade, and points to photos. Today `import_gedcom_to_workspace` keeps none of it. This spec makes the importer bring that material in where the engine can hold it faithfully, keep apart what a researcher *cited* from what this workspace *read*, and account for everything it could not use.

Story Markdown is a separate fix (headings without blank lines), already done in its own PR. It is not part of this spec.

## What goes wrong today

`tests/fixtures/gedcom/fidelity-551.ged` is an invented GEDCOM 5.5.1 file with four people, three `SOUR` records, a repository, nine citations, one shared `NOTE`, seven `OBJE` references and one custom tag. Imported on main (12b30d9):

| In the file | After import |
|---|---|
| 3 sources (`0 @S1@ SOUR`), 1 repository | 0 volumes |
| 9 citations: on events, on a family event, on a person, one without a source record, one to a missing `@S9@` | 0 records; every event cites `record_id: null` with the file name |
| 2 local images, 1 missing file, 1 path outside the folder, 1 URL, 1 PDF | 0 documents, no report |
| `1 NOTE @N1@` | the person's notes read `@N1@` |
| `1 _MILT Wexmoor yeomanry` | dropped without a word |

The same gaps account for the larger experiment, where 45 sources, 138 citations and 2 images turned into nothing.

## Mapping

Each GEDCOM structure maps onto a model the engine already has. Nothing new enters the canonical format apart from the values named here.

### Sources become volumes

A `0 @Sx@ SOUR` record becomes one volume, `ged_<file-slug>_<xref>`:

| GEDCOM | Volume field |
|---|---|
| `TITL` | `title` |
| `REPO` → `NAME` | `archive` |
| `REPO` → `CALN`, `AUTH`, `PUBL`, `NOTE` | `extra.call_number`, `extra.author`, `extra.publication`, `extra.note` |
| (always) | `portal: "gedcom"`, `kind: "other"`, `extra.cited_by: {"file": "<basename>", "xref": "@S1@"}` |

A source nobody cites still becomes a volume: the researcher listed it, and the book can say so. A volume is a *referenced* source. It proves nothing by itself.

`portal: "gedcom"` is a new portal value. Sync treats it like any non-family portal, so the citation records are public (`records.private = 0`) and the book can print them. Family volumes (`portal: "family"`) stay as they are.

### Citations become cited records

Each distinct (source, `PAGE`) pair becomes one record in that source's volume, so the same entry cited on a baptism and on the father's birth is one record cited twice.

| GEDCOM | Record field |
|---|---|
| `PAGE` | `title` (the volume title when there is no `PAGE`) |
| `DATA` → `TEXT` | `transcription.orig` |
| `DATA` → `DATE` | `date` |
| kind of the cited event, when every citation of the record is on events of one kind | `kind`, else `other` |
| (always) | `extraction_state: "cited"`, `read_by: "GEDCOM import"` |

`extraction_state: "cited"` is new. It means another researcher cited the entry and nobody has read it in this workspace. Audits that check transcriptions skip it, as they skip `partial`. A researcher who later reads the scan applies the record again with `record apply` and the state becomes `complete`.

The event cites the record with `confidence` from `QUAY`, using the mapping the engine's own GEDCOM export already writes: 3 `doc`, 2 `prob`, 1 `fam`, 0 or absent `mh`. Its `note` keeps the GEDCOM file name, as today. An event without any citation keeps today's `record_id: null` evidence.

| Citation | Handling |
|---|---|
| On an event or family event | as above |
| On a person (`1 SOUR` under `INDI`) | record created; person linked to it in `legacy_record_links` with `origin: "gedcom"`, so their record list and the book include it |
| Text-only (`2 SOUR Recollection of …`, no xref) | one volume per file, `ged_<file-slug>_notes`, titled "Citations without a source record"; record title is the text |
| To a missing source (`@S9@`) | no record; flagged `unresolved_xref` |
| On an event or person under a privacy restriction | no record, no evidence; counted `restricted` (see Privacy) |

### Shared notes are resolved

`1 NOTE @N1@` reads the text of `0 @N1@ NOTE` with its `CONT`/`CONC`. A pointer to a missing note is flagged `unresolved_xref` and adds nothing to the notes.

### Media are candidates until the author approves them

The website lists every entry in `documents.json`, so an imported photo must not land there on its own. The importer reads every `OBJE` (inline and `0 @Mx@ OBJE` records) and sorts each file:

| File | Outcome |
|---|---|
| Relative path inside the GEDCOM's folder, an existing regular file (not a symlink), `.jpg`, `.jpeg`, `.png` or `.webp`, at most 25 MB | candidate |
| Absolute path, `..` that leaves the folder, symlink | flagged `unsafe_path`, never opened |
| URL | flagged `remote_not_fetched`; nothing is downloaded |
| Missing file | flagged `missing_file` |
| Other format (`.pdf`, `.tif`, …) | flagged `unsupported_format` |

Candidates are listed in the import report with their xref, relative path, `TITL` and the people they belong to. Only files the author names in `approved_media` (a list of paths relative to the GEDCOM's folder, `--approve-media PATH` on the CLI, repeatable) become documents:

- the file is copied unchanged to the workspace's documents folder as `documents/<doc_id><ext>`; the original is never modified;
- `documents.json` gets `{"caption", "person_ids", "source": {"file", "path", "xref", "title"}}`. The caption is the author's caption when given (`approved_media` entries may be `{"path", "caption"}`), else `TITL`, else empty;
- an approved path that is not a candidate is refused and flagged with its reason; it is never copied.

The book prints approved documents as plates in the chapter of the people they show, with caption and attribution ("from the GEDCOM <file>"). The publishing thread owns how the plates and the report look. This spec supplies the data.

### Everything else is counted

Every level-1 tag under `INDI` and `FAM` that the importer does not map is counted by tag and flagged `unsupported_tag` (for example `_MILT`, `EDUC`, `ADOP`). Nothing is guessed from it.

## Import report

`import_gedcom_to_workspace` returns a new key, `fidelity`, and writes the same object to `data/gedcom-import.json` so it survives the run. Sync does not read that file.

```json
{
  "schema": 1,
  "categories": {
    "sources":      {"read": 3, "mapped": 3, "skipped": 0, "flagged": 0},
    "citations":    {"read": 9, "mapped": 7, "skipped": 0, "flagged": 1},
    "media":        {"read": 7, "mapped": 1, "skipped": 1, "flagged": 4},
    "notes":        {"read": 1, "mapped": 1, "skipped": 0, "flagged": 0},
    "unknown_tags": {"read": 1, "mapped": 0, "skipped": 0, "flagged": 1}
  },
  "issues": [{"category": "media", "reason": "missing_file", "refs": ["@I2@"], "count": 1}],
  "media_candidates": [{"ref": "@M1@", "path": "media/mill.jpg", "title": "...", "person_ids": ["I1"], "approved": false}]
}
```

`read = mapped + skipped + flagged` in every category. `skipped` is material left out on purpose (a candidate photo nobody approved, a restricted citation); `flagged` is material the importer could not use. Reason codes: `unresolved_xref`, `unsafe_path`, `remote_not_fetched`, `missing_file`, `unsupported_format`, `not_approved`, `restricted`, `unsupported_tag`. Issues name GEDCOM xrefs, tags and codes only, never a title, text or path, so the report cannot leak a protected citation. `media_candidates` lists only material that is not restricted.

`engine.core.gedcom_fidelity.account(path)` returns the same object without importing, so the publishing command can show it before anything is written.

## Privacy

The privacy thread's branch (`fix/gedcom-publication-privacy`) maps individual `RESN` to `privacy: restricted` and leaves out events under an event-level `RESN`. This work follows it and adds nothing to its rules:

- a citation or `OBJE` on a restricted person, or on an event the privacy branch leaves out, is not imported and counts `restricted`;
- a record cited by both a restricted and an unrestricted person's facts is kept, linked only to the unrestricted facts;
- an approved path that belongs only to a restricted person is refused with `restricted`.

This work lands after that branch merges, so it can call its helpers instead of copying them: the parsed `resn` sets on individuals, families and events with `_restricts()` from `import_gedcom.py` (the same predicate at the same point where that branch skips an event), and `is_restricted()` / `is_withheld()` from `publication_privacy.py` for people.

## Re-import and the native workspace

With `replace_existing=True` (the default), re-import removes the volumes, records and documents an earlier GEDCOM import wrote (ids starting `ged_`, document files under `documents/ged_*`) before writing new ones. It leaves every other volume, record and document alone. With `replace_existing=False` it adds to them and refuses an id that already exists.

Native workspaces never call the importer, so `record apply`, family volumes, the book and the website behave as before. The engine's own GEDCOM export already writes `SOUR`, `PAGE`, `QUAY` and `OBJE`, so an engine export imported again keeps its citations (tested).

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Imported volume | GEDCOM import | `registry show volumes` | `registry upsert volumes` | `registry remove volumes`, or re-import | removal refuses while records use it (existing rule) |
| Cited record | GEDCOM import | `record show` | `record update`; `record apply` after reading it, which makes it `complete` | `record remove`, or re-import | existing commands, unchanged |
| Approved document | `--approve-media` at import | `registry show documents`, book plate | `registry upsert documents` (caption) | re-import without the path, or `registry remove documents` | `registry remove` leaves the copied file; re-import removes both |
| Import report | GEDCOM import | `data/gedcom-import.json` | no: it records one run | re-import overwrites it | |

No separate approve or withdraw command: a publishing workspace is rebuilt from the GEDCOM, so the allow-list is the control.

## Out of scope

- How the report and plates look (the local publishing thread).
- `RESN` rules themselves (the privacy thread).
- GEDCOM 7.0 and vendor dialects (`_PHOTO`, `_PRIM`, `SOUR` inside `NOTE`). The 5.5.1 structures here come first; others are counted as unsupported tags until a fixture for them exists.
- Downloading remote media, converting formats, reading text out of scans.
- Story Markdown (separate PR).

## Done when

- `uvx --from pytest pytest -q tests/test_gedcom_fidelity.py` passes. On `fidelity-551.ged` it checks: 4 volumes (3 sources + the text-only one) with the fields above; 7 cited records, one of them cited by two events; QUAY mapped to `doc`/`prob`/`fam`/`mh`; the person-level citation in `legacy_record_links`; `@S9@` flagged; Tobias's note holds the ledger text, not `@N1@`; `_MILT` flagged; the counts table above exactly; `read = mapped + skipped + flagged` everywhere.
- The same test with `approved_media=["media/mill.jpg"]` writes one document with its source attribution and copies the file byte for byte; `media/tobias.png` stays a candidate (`not_approved`); `../outside.jpg`, the URL and the PDF are flagged and never opened; the original folder is unchanged (hash check).
- A restricted person in the fixture (added once the privacy branch merges) contributes no record, no evidence and no candidate, and the report names only their xref.
- Re-import with a shorter allow-list removes the dropped document and its file and leaves a hand-made volume and record in place.
- A book exported from the imported fixture lists the cited records in its source register, prints the approved photo with its caption and attribution, and does not print `media/tobias.png`. Checked by test on the HTML and by eye on a real PDF from the fixture.
- An engine GEDCOM export of the test workspace, imported again, keeps its citations.
- `uvx --from pytest pytest -q` passes; `uvx -p 3.9` runs the new tests; no new dependency.

## Build

Write the failing test first, then the code. Commit after each task. New logic lives in `engine/core/gedcom_fidelity.py`; `import_gedcom.py` gets small hooks only, because the privacy branch edits the same function.

1. **Sources and citations.** Parsing, volumes, cited records, evidence, shared notes, unknown tags, report, re-import cleanup, `extraction_state: "cited"` in the audits. One PR.
2. **Media.** Candidates, path safety, approval, documents, report. Book plates for approved documents, agreed with the publishing thread first. One PR.
