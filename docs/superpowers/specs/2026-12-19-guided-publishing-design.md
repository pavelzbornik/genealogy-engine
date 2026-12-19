# Guided local publishing

Status: draft, revised after review on 19 December 2026. Not approved.

## Goal

Someone who has only a GEDCOM file, or a native engine workspace, can make a book they trust without moving their research into the engine. One command builds a private preview in a fresh folder. A report shows what the book contains and what it leaves out, and the command refuses to package anything for sharing until the owner approves those exact files. An optional agent skill runs the same command. Everything runs locally and free, with no sign-in, hosted service or particular agent.

# Part 1: what the historian does

This part describes the experience only. Part 2 says how it is built. Every demo uses the group's shared example: *Lavergne & Morel*, Edition 2, chapter "The wedding in Montfleury" (Jean-Baptiste Lavergne and Marie-Thérèse Morel, married in Montfleury in 1921), from the couple chart's invented French fixture. Demo page numbers are illustrative until the engine generates the real book. Mocks label them as such.

1. **Start from what they have.** The historian runs one command and picks a GEDCOM file or their engine workspace. An agent can run the command for them. They can add their own story and the photos they may reproduce. The engine works on copies, so their research stays untouched.
2. **See the book itself.** A private preview opens in their browser on their own computer, at the spread that needs checking, here the wedding chapter, at full size. The header reads "Lavergne & Morel · Edition 2 · Historian's private proof". A Book and Poster switch, the page position ("Pages 14–15 of 48" in the demo, the real count in generated output) and an Enlarge control sit outside the artwork. The pages are the engine's Heirloom pages, the same files a printer would receive. The preview never recolours or restyles them, and puts no controls inside the artwork.
3. **One decision at a time, beside the page it affects.** Example: "This photo of the wedding has no permission recorded. Leave it out, or confirm you may reproduce it." Each answer says what it does to the page. Restricted and living people stay hidden whatever is clicked, and the preview never offers to show them. Counts, checks and the full list of what was left out sit behind a details link.
4. **Keep the free PDF.** A "Free PDF" link is always there. The full-quality PDF is free, needs no approval, account or service, and works at any printer.
5. **Approve this exact edition when they are happy with it.** One click on "Approve edition", the page's single main action, fixes these exact files. It uploads nothing. The line under it says so before the click: "This is your local proof. Approving it keeps it private." Afterwards the page shows a clean approved state, "Approved on this device. Nothing uploaded.", with the next steps. Changing anything later makes a new edition that needs a new approval.
6. **Then, only if they want, share or order prints, as separate choices.** "Share with family" prepares a read-only package for a reader site. "Prepare for printing" prepares the artwork and the measurements a printer needs. Permission for relatives to buy prints is off until the historian turns it on, and that happens where the edition is hosted, not here. Before either package is written, the page says what would leave the computer and what stays. The engine sends nothing itself.

The opening view passes a simple test: the historian can tell which family and edition this is, see that nobody else can see it yet, and find the next step.

Intended UI: the group's combined walkthrough, which the strategy thread owns, shows this step on the shared example. It replaces the two earlier mocks, which were rejected as too dense.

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
| Couple poster and spread | poster branch | `render_couple_chart(con, root, out, partner_a, partner_b, layout="poster"|"spread", theme, locale, audience="shared")` (PR #177; `audience="shared"` leaves no trace of withheld people and raises `ValueError` when a partner is withheld, which the publisher reports as an open decision), reading `report["print"]` (`trim_mm`, `bleed_mm` 3, `pages`, `pdf`) and `report["privacy"]` (counts only) |

Until a branch lands, the report says what that branch will add (for example "citations: read 1, not reported by this importer version") instead of guessing.

## The publishing folder

`publish` creates one folder that holds everything for one edition. The owner's input files are copied in, never modified, and never written back.

```
thornbury-book/
  publish.json        settings and decisions the owner edits
  input/              copies of the GEDCOM, story.md and permitted photos
  work/               disposable engine workspace and SQLite (rebuilt each time)
  preview/            book.pdf, book.html, pages/*.jpg, report.json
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
python -m engine publish <gedcom|workspace> [<publishing-folder>] [--root ID | --couple ID ID] [--generations N] [--language L] [--edition general|personal] [--story FILE] [--no-browser]
python -m engine publish approve <publishing-folder>
python -m engine publish package <publishing-folder> [--print] [--reader]
```

- `publish` with an input creates or refreshes the publishing folder, builds the book, and opens the private preview. With no input in a terminal, it asks for one, offering a desktop file dialog through `tkinter` when available. It asks for nothing else: root, generations, language and edition have defaults the preview shows, and the flags change them. Without `--root`, it uses the importer's choice and lists the alternatives in the details panel.
- The preview is a page served by Python's built-in HTTP server on `127.0.0.1` only, on a random port, with a random token in the URL. It closes when the terminal command ends. The page shows the PDF pages rendered as images (PyMuPDF through `uvx`, or the PDF itself in the browser's viewer when that is unavailable), the current decision, the download button and the approve button. Its own controls use plain neutral styling and never touch the book's pages.
- Answering a decision on the page writes it to `publish.json`, rebuilds, and moves to the next decision. A rebuild clears any approval.
- "Approve edition" is enabled only when no decision remains. Clicking it writes `approval.json` with the SHA-256 of each approved file.
- `publish approve` is the no-browser route. In a terminal it shows the summary and asks "Approve these exact files? [y/N]". Outside a terminal it refuses with exit 2 and prints the preview path for a person to open. An agent therefore cannot approve from a script. It could still click the local page, so the skill forbids that, and the docs say plainly that approval is a human act the engine cannot fully enforce on a machine the agent controls.
- `package` checks that the approved files still match `approval.json` byte for byte, then writes `editions/<id>/print/` and, with `--reader`, `editions/<id>/reader/`. It never uploads anything. The preview's two choices after approval call the same code.

Exit codes: 0 done, 1 input or settings error, 2 blocked (open decisions, missing approval, files changed since approval, or approval attempted without a terminal).

## What the preview knows (details)

`preview/report.json` holds everything the details link shows. It is private, names withheld people so the owner can check them, and never goes into a package. The main page shows only the current decision. The details panel lists:

- **Open decisions**, which block approval: a person with a privacy restriction whose descendants are shown (kept hidden, the owner only confirms), a person with no dates whose living status the engine cannot decide (deceased or keep hidden), a photo without a recorded permission (leave out or confirm permission), a withheld person's name found in the story text, and each exporter privacy warning.
- **In the book**: people, generations, chapters, stories, photos printed.
- **Left out**: living people, restricted people, photos without permission, stories marked private.
- **Estimated**: people shown with estimated, not recorded, years.
- **Read but not printed**: per GEDCOM category (sources, citations, media, notes, other tags), from the fidelity branch's `fidelity` key when present, otherwise a raw tag count marked "not reported by this importer version".
- **Print notes**: trim size, bleed, colour, fonts embedded, and the edition's content hash.

## Shareable packages

Both packages are versioned, provider-neutral directories. No vendor name appears in a format string, a path or the engine code. Neither package contains raw research, source files, the GEDCOM, logs, scans that were not printed, scripts or the report.

The edition id is `<YYYYMMDD>-<first 12 hex digits of content_sha256>`. `content_sha256` is the SHA-256 of the sorted lines `"<sha256>  <path>\n"` for the approved files. The same inputs and settings with the same engine version give the same PDF bytes where WeasyPrint allows. `build` records `input_sha256` and the full settings so anyone can rebuild an edition and compare.

**Print handoff**, `editions/<id>/print/manifest.json`. It carries quote metadata and artwork only, with no names:

```json
{"format": "genealogy-print-handoff", "version": 1,
 "edition": {"id", "publication_id", "edition_version", "title", "edition_label", "created_at", "approved_at", "engine_version", "content_sha256"},
 "items": [{"id": "book", "product": "book",
   "quote": {"trim_mm": [210, 297], "bleed_mm": 0, "pages": 18, "color": "4/4", "paper_hint": "uncoated 100 gsm", "binding_hint": "perfect"},
   "artwork": [{"path": "book-interior.pdf", "sha256", "bytes", "role": "interior"}]}]}
```

Print and reader both key an edition as `"<publication_id>@v<edition_version>"`. `publication_id` is created once per publishing folder and kept in `publish.json`. `edition_version` goes up by one with each new approval. `title` comes from `publish.json` and is also the book's cover title. `approved_at` is never null in a written package. A poster becomes a second item when the poster branch lands. The print thread has accepted this shape.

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

Images are written without EXIF, XMP, IPTC or GPS metadata. The engine strips these segments from JPEG and WebP containers itself, with no image library, and never re-encodes the pixels. Restricted and living people are left out of every reader file. Where a parent is left out, `parent_ids` holds `null`, and the host says "not included in this edition" without guessing. Allowed extensions are json, md, pdf, jpg and webp, plus the optional selfhost page. A host must reject files the manifest does not list.

**Edition index**, `editions/<id>/manifest.json`: `{"format": "family-edition", "version": 1, "edition": {...}, "parts": {"reader": {"manifest", "sha256"} | null, "print": {"manifest", "sha256"} | null}}`. The shared `edition` block holds `rendition` (always `"shared"` in a written package; the engine never packages a private review), `publication_id` (stable across editions of one publication), `edition_version`, `title`, `edition_label`, `language`, `created_at`, `approved_at` and `engine_version`. Each part validates from its own manifest, so a host never needs the print part and a printer never needs the reader part. The private reader thread has agreed this shape and keeps a hand-made example of it as a test fixture.

## The skill

`engine/skills/genealogy-publish/SKILL.md`, in the `common` group, so `skills sync` installs it in native workspaces. Someone without a workspace copies that one folder into their agent's skills directory. The skill:

- runs `python -m engine publish` and `publish package` and nothing else that writes
- shows the owner the report's "Needs your decision" items and edits `publish.json` only with the owner's answer
- never answers a decision or approves on the owner's behalf, never opens or clicks the preview's approve control, and never uploads, emails or sends files. It gives the owner the preview link and waits
- keeps GEDCOM contents, the report and PDFs out of its messages, quoting counts and file paths instead

The no-agent route is the same `publish` command plus a short section in `docs/publishing.md`.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Publishing folder | `publish <input>` | the private preview | answers in the preview, flags, or `publish.json`, then `publish` again | delete the folder | Holds only copies, so deleting it never touches the original research |
| Preview | `publish` | browser page, `preview/` | rebuilt after each answer or settings change | the next build replaces it | A build deletes the approval |
| Approval | approve button, or `publish approve` in a terminal | approved state in the preview, `approval.json` | no: approve again after a rebuild | any rebuild, or delete `approval.json` | Refused without a terminal or the local page |
| Edition package | `publish package` | `editions/<id>/` manifests | no: a change makes a new edition id | delete `editions/<id>/` | Copies already shared or printed cannot be recalled, and the docs say so |

## Out of scope

Uploading, quoting, checkout, hosting, invitations and payment. New research, scraping or registry access. Bleed and crop marks in the book PDF (tracked as a gap in the report and the manifest). Changes to the privacy rules, importer fidelity or chart rendering, which belong to the owning branches.

## Delivery

Two PRs, each with a cross-family review:

1. `publish` and `publish approve` with the local preview, its details, the skill and the docs, on GEDCOM and native input.
2. `publish package` with the print handoff and reader package, plus the poster item once the poster lands.

## Done when

1. `uvx --from pytest pytest -q` passes.
2. On the shared French fixture, `publish <tmp>/lavergne.ged <tmp>/book --couple <Jean-Baptiste> <Marie-Thérèse> --no-browser` exits 0 and writes `preview/book.pdf` and `preview/report.json`, and the GEDCOM's SHA-256 is unchanged.
3. Running `publish` with a native workspace as input leaves that workspace's `git status` clean and its files' hashes unchanged.
4. With the privacy branch merged, the fixture's restricted person appears under "Withheld", not by name in the PDF text, and `approve` exits 2 until `publish.json` has a decision for her.
5. `publish approve` without a terminal exits 2. In a terminal with `y` it writes `approval.json`. A request to the preview's approve endpoint without the run's token gets 403, and with open decisions gets 409.
6. Changing one byte of `preview/book.pdf` after approval makes `package` exit 2.
7. `package --reader` writes both manifests. `content_sha256` matches a recomputation, and no file in either package contains a withheld person's name, the GEDCOM or the report.
8. `--couple` on two partners with a shared child gives a book whose Ahnentafel 2 and 3 are those partners.
