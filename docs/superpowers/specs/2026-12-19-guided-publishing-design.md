# Guided local publishing

Status: draft for review, 19 December 2026.

## Goal

Someone who has only a GEDCOM file, or a native engine workspace, can make a book they trust without moving their research into the engine. One command builds a private preview in a fresh folder. A report shows what the book contains and what it leaves out, and the command refuses to package anything for sharing until the owner approves those exact files. An optional agent skill runs the same command. Everything runs locally and free, with no sign-in, hosted service or particular agent.

# Part 1: what the historian does

This part describes the experience only. Part 2 says how it is built. The example throughout is the shared one for the Family publishing group: the chapter "The wedding in Montfleury" in *Lavergne & Morel*, from the couple chart's invented French fixture.

1. **Start from what they have.** The historian runs one command, or asks an agent to run it, and picks a GEDCOM file or their engine workspace. They can add their own story and the photos they may reproduce. The engine works on copies, so their research files stay untouched.
2. **One local preview, opened where it matters.** A page opens on their own computer at the spread that needs checking, here the wedding chapter, at full size. They can leaf through the whole book and see the matching poster. The pages on screen are the same pages a printer would receive.
3. **A question appears only when one remains.** It sits beside the page it affects and says what each answer does. Example: "This photo has no permission recorded. It stays out unless you confirm you may reproduce it." Restricted and living people stay protected whatever the historian clicks, and the preview never offers to show them. Counts, the full report and technical identifiers sit behind a details toggle.
4. **Keep the free PDF.** They can download the full-quality PDF at any point and stop there, or take it to any printer. That needs no approval, account or service.
5. **Approve this exact edition, if they want to share or print through someone else.** Approving fixes these exact files. It uploads nothing. Changing anything later produces a new edition that needs a new approval.
6. **Two separate, optional choices after approval.** "Share with family" prepares a read-only reader package. "Order prints" prepares a print package containing the artwork and the measurements a quote needs. Each choice first shows what leaves the computer and what stays. Nothing is sent by the engine. A hosting or print service, if the historian uses one, takes the package from there.

The opening view passes a simple test: the historian can tell which family and edition this is, see that nobody else can see it yet, and find the next step.

Intended UI: a shared mock built from genuine engine pages of the Montfleury chapter is being prepared with the chart and reader threads. It replaces the two earlier mocks, which were rejected.

# Part 2: how it is built

## What exists today

On `main` at 12b30d9, a GEDCOM reaches a book in three manual steps: `init`, `import gedcom`, `export book`. With an invented 12-person fixture, this produced an 18-page A4 PDF in 5 seconds. Gaps for a newcomer:

- `import gedcom` overwrites the persons and relationships of whatever workspace it runs in. Nothing stops someone from running it inside their own research.
- The output tells the author nothing about what was dropped. The fixture's source, citation and photo were silently lost (`"sources": 0`), and a person with `RESN privacy` appeared by name with an estimated birth year in the fan legend.
- There is no way to choose generations, a couple or a language without editing `project.json`, and no approval step before files are shared.

Three threads in the same group own neighbouring parts. This work uses their interfaces and does not edit their internals:

| Area | Owner | What this work consumes |
| --- | --- | --- |
| Restricted and living people | privacy branch `fix/gedcom-publication-privacy` | `persons.privacy`, `import...()["privacy_warnings"]`, `counts.restricted`, `export_book()["restricted"]` |
| Sources, citations, media, author Markdown | fidelity branch `feat/gedcom-source-media-fidelity` | `data/story.md` convention, `import...()["fidelity"]`, a media allow-list argument |
| Couple poster and spread | poster branch | `render_couple_chart(con, root, out, partner_a, partner_b, layout="poster"|"spread", theme, locale)`, reading `report["print"]` (`trim_mm`, `bleed_mm` 3, `pages`, `pdf`) and `report["privacy"]` (counts only) |

Until a branch lands, the report says what that branch will add (for example "citations: read 1, not reported by this importer version") instead of guessing.

## The publishing folder

`publish new` creates one folder that holds everything for one edition. The owner's input files are copied in, never modified, and never written back.

```
thornbury-book/
  publish.json        settings and decisions the owner edits
  input/              copies of the GEDCOM, story.md and permitted photos
  work/               disposable engine workspace and SQLite (rebuilt each time)
  preview/            book.pdf, book.html, pages/*.jpg, report.html, report.json
  approval.json       written by `publish approve`
  editions/<id>/      written by `publish package`: print/ and reader/
```

Native workspaces are read in place for canonical data. The command copies `project.json` and `data/` into `work/` and links the media folders read-only, so `sync` and pruning never touch the original workspace. For a native workspace the report lists an "input revision" (the workspace's git HEAD when present, otherwise a hash of `data/`).

`publish.json` (all fields optional except `input`):

```json
{
  "format": "genealogy-publish-settings", "version": 1,
  "input": {"gedcom": "input/thornbury.ged"},
  "title": "The Thornburys of Millbrook",
  "root": "I1",
  "couple": null,
  "scope": "family", "target": null,
  "generations": 5,
  "language": "en",
  "edition": "general",
  "theme": "heirloom",
  "story": "input/story.md",
  "photos": [{"file": "input/photos/elsie-1950.jpg", "caption": "Elsie at the mill, 1950", "permitted": true}],
  "decisions": {"I7": "withhold"}
}
```

- `root` or `couple` (two ids). For a couple, the book is anchored on a child they share, so both partners' ancestor lines appear as Ahnentafel 2 and 3. A living child shows as "private". If the couple has no shared child in the data, the command stops and asks for one partner as root.
- `scope` and `target` pass through to the existing exporter (`family`, `lineage`, `surname`, `branch`).
- `generations` prunes ancestors beyond that depth, and anyone unconnected to the root, in `work/` only.
- `language` (`en`, `cs`, `fr`) sets the locale of the disposable workspace.
- `story` is copied to `data/story.md`, the existing main-story path.
- A photo is used only if it is listed with `"permitted": true`. GEDCOM media without that entry is reported as withheld. Until the fidelity branch adds media, permitted photos are listed in the report as "accepted, not yet printed by this engine version".

## Commands

```
python -m engine publish new <gedcom|workspace|folder> <publishing-folder> [--root ID | --couple ID ID] [--generations N] [--language L] [--edition general|personal] [--story FILE]
python -m engine publish build <publishing-folder>
python -m engine publish approve <publishing-folder> [--confirm CODE]
python -m engine publish package <publishing-folder> [--print] [--reader]
python -m engine publish            # guided mode: asks for each choice in the terminal
```

- `new` copies the inputs, writes `publish.json`, then runs `build`. Without `--root`, it lists the ten people with the most ancestors and asks which one, or picks the importer's choice when stdin is not a terminal.
- `build` rebuilds `work/` from `input/` and `publish.json`, exports the book, renders page previews when a PDF rasterizer is available (PyMuPDF through `uvx`, otherwise skipped and reported), and writes the report. It deletes any earlier `approval.json`, because the files changed.
- `approve` prints the report summary and the approval code: the first 8 hex digits of the content hash of the preview files. It refuses while the report has unresolved decisions. In a terminal it asks the owner to type the code. Outside a terminal it needs `--confirm CODE`, which a person copies from `report.html`. An agent cannot approve without that code, and the skill tells it never to invent one.
- `package` checks that the preview files still match `approval.json` byte for byte, then writes `editions/<id>/print/` and, with `--reader`, `editions/<id>/reader/`. It never uploads anything.
- Guided mode asks for the input path (offering a desktop file dialog through `tkinter` when one is available, otherwise a typed path), then the root, generations, language and edition, and then runs `new`.

Exit codes: 0 done, 1 input or settings error, 2 blocked (unresolved decisions, missing approval, or files changed since approval).

## The report

`preview/report.json` is the record. `report.html` shows the same data next to the page previews. The terminal prints a short version. The report is private: it names withheld people so the owner can check them, and it never goes into a package.

Sections, in this order:

1. **Edition.** Title, settings, input file name and SHA-256, engine version, build time, pages, trim size, and the approval code.
2. **Needs your decision** (blocks approval). Each item says why and which `publish.json` line resolves it:
   - a person with a privacy restriction whose descendants are shown (`decisions.<id>`: `withhold` keeps the current placeholder, and `include` is refused for restricted people)
   - a person with no dates whose living status the engine cannot decide (`decisions.<id>`: `deceased` or `withhold`)
   - a photo referenced by the GEDCOM or present in the folder without a `permitted` entry
   - a name of a withheld person found in the story text
   - every exporter privacy warning
3. **Included.** Counts of people in the register, generations, chapters, events, places, sources printed, stories, and photos printed.
4. **Withheld.** Living people, restricted people, photos without permission, and stories marked private, each with names or file names.
5. **Inferred.** People shown with estimated, not recorded, birth or death years, and the couple anchor if one was used.
6. **Read but not printed.** Per GEDCOM category (sources, citations, media, notes, unknown tags): read, printed, skipped, flagged. Counts come from the fidelity branch's `fidelity` key when it is present, otherwise from a raw tag count with the column "not reported by this importer version".
7. **Print notes.** Trim size, bleed (0 mm today, while printers expect 3 mm), colour, and fonts embedded.

## Shareable packages

Both packages are versioned, provider-neutral directories. No vendor name appears in a format string, a path or the engine code. Neither package contains raw research, source files, the GEDCOM, logs, scans that were not printed, scripts or the report.

The edition id is `<YYYYMMDD>-<first 12 hex digits of content_sha256>`. `content_sha256` is the SHA-256 of the sorted lines `"<sha256>  <path>\n"` for the approved files. The same inputs and settings with the same engine version give the same PDF bytes where WeasyPrint allows. `build` records `input_sha256` and the full settings so anyone can rebuild an edition and compare.

**Print handoff**, `editions/<id>/print/manifest.json`. It carries quote metadata and artwork only, with no names:

```json
{"format": "genealogy-print-handoff", "version": 1,
 "edition": {"id", "title", "edition_label", "created_at", "approved_at", "engine_version", "content_sha256"},
 "items": [{"id": "book", "product": "book",
   "quote": {"trim_mm": [210, 297], "bleed_mm": 0, "pages": 18, "color": "4/4", "paper_hint": "uncoated 100 gsm", "binding_hint": "perfect"},
   "artwork": [{"path": "book-interior.pdf", "sha256", "bytes", "role": "interior"}]}]}
```

`approved_at` is never null in a written package. A poster becomes a second item when the poster branch lands. The print thread has accepted this shape.

**Reader package**, `editions/<id>/reader/`. It is for optional hosting. A host renders its own reader from this data:

```
manifest.json         {"format": "genealogy-reader-package", "version": 1, "edition": {...}, "files": [{path, sha256, bytes, role}]}
tree.json             role tree: {people, root, selection_note}. Each person: id, display_name, years_label, sex,
                      parent_ids [father_or_null, mother_or_null], partner_ids (ordered), child_ids,
                      optional first_page, ahnentafel, story [slugs], portrait, role "root"
contents.json         role contents: chapters with first page and featured people
stories/<slug>.md     role story: approved stories, CommonMark with front matter, no raw HTML
media/<sha256>.jpg|webp  role portrait or cover: owner-permitted images, long edge at most 1600 px
book.pdf, poster.pdf  role book or poster: only when the owner lets readers download them, byte-identical to the print artwork
index.html            role selfhost, optional: a static page for self-hosting that hosts skip
```

Restricted and living people are left out of every reader file. Where a parent is left out, `parent_ids` holds `null`, and the host says "not included in this edition" without guessing. Allowed extensions are json, md, pdf, jpg and webp, plus the optional selfhost page. A host must reject files the manifest does not list.

**Edition index**, `editions/<id>/manifest.json`: `{"format": "family-edition", "version": 1, "edition": {...}, "parts": {"reader": {"manifest", "sha256"} | null, "print": {"manifest", "sha256"} | null}}`. The shared `edition` block holds `publication_id` (stable across editions of one publication), `edition_version`, `title`, `edition_label`, `language`, `created_at`, `approved_at` and `engine_version`. Each part validates from its own manifest, so a host never needs the print part and a printer never needs the reader part. The private reader thread has agreed this shape and keeps a hand-made example of it as a test fixture.

## The skill

`engine/skills/genealogy-publish/SKILL.md`, in the `common` group, so `skills sync` installs it in native workspaces. Someone without a workspace copies that one folder into their agent's skills directory. The skill:

- runs `python -m engine publish new|build|package` and nothing else that writes
- shows the owner the report's "Needs your decision" items and edits `publish.json` only with the owner's answer
- never runs `approve --confirm` with a code it did not get from the owner, and never uploads, emails or sends files
- keeps GEDCOM contents, the report and PDFs out of its messages, quoting counts and file paths instead

The no-agent route is the guided mode plus a short section in `docs/publishing.md`.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Publishing folder | `publish new` or guided mode | `preview/report.html` | `publish.json`, then `publish build` | delete the folder | Holds only copies, so deleting it never touches the original research |
| Preview | `publish build` | `preview/` | rebuild after editing settings | the next build replaces it | A build deletes the approval |
| Approval | `publish approve` | `approval.json`, report header | no: approve again after a rebuild | `publish build`, or delete `approval.json` | Only a person with the code can approve |
| Edition package | `publish package` | `editions/<id>/` manifests | no: a change makes a new edition id | delete `editions/<id>/` | Copies already shared or printed cannot be recalled, and the docs say so |

## Out of scope

Uploading, quoting, checkout, hosting, invitations and payment. New research, scraping or registry access. Bleed and crop marks in the book PDF (tracked as a gap in the report and the manifest). Changes to the privacy rules, importer fidelity or chart rendering, which belong to the owning branches.

## Delivery

Two PRs, each with a cross-family review:

1. `publish new|build|approve` with guided mode, the report, the skill and the docs, on GEDCOM and native input.
2. `publish package` with the print handoff and reader package, plus the poster item once the poster lands.

## Done when

1. `uvx --from pytest pytest -q` passes.
2. On the invented fixture, `publish new tests/fixtures/publish/thornbury.ged <tmp>/book --root I1 --generations 4` exits 0 and writes `preview/book.pdf`, `preview/report.json` and `preview/report.html`, and the fixture GEDCOM's SHA-256 is unchanged.
3. Running `publish new` with a native workspace as input leaves that workspace's `git status` clean and its files' hashes unchanged.
4. With the privacy branch merged, the fixture's restricted person appears under "Withheld", not by name in the PDF text, and `approve` exits 2 until `publish.json` has a decision for her.
5. `approve` without a terminal and without `--confirm` exits 2. With the right code it writes `approval.json`.
6. Changing one byte of `preview/book.pdf` after approval makes `package` exit 2.
7. `package --reader` writes both manifests. `content_sha256` matches a recomputation, and no file in either package contains a withheld person's name, the GEDCOM or the report.
8. `--couple` on two partners with a shared child gives a book whose Ahnentafel 2 and 3 are those partners.
