# Guided publishing

Status: approved for implementation. Revised on 21 December 2026 to keep the free local route independent of any host and to mark the connector as an optional adapter.

## Goal

A family historian can turn what they already have into a book and poster they trust. They can do this alone and free on their own computer. If they choose, they can also hand a selection to a hosting or print service, either by uploading a file or through an agent. Both routes produce the same private proof from the same engine code, so pages, omissions, privacy and approval agree. The engine stays host-neutral: it names no service, needs no account and runs fully offline.

## What ships and what is planned

- **Ships, free and independent.** The local route (`publish`, `answer`, `approve`, `package`), the private proof page, the approved edition packages and the `genealogy-publish` skill. They need no account, no host and no connector, and they work offline.
- **Optional, held for review.** The local connector (`publish mcp`), an MCP server over stdio that an engine user may run to hand a selection to a host. It is an adapter on the person's own computer, not a host's remote MCP service. No host may require it, and nobody needs to install the engine to use a host.
- **Belongs to each host.** Its hosted MCP tools, its own publishing skill, its upload page, and completion of the same draft in the person's browser with no engine. Review, sharing, invitations, ordering and payment are the host's too.
- **One input format for everyone.** A host accepts a conforming `genealogy-publication-input` v1 package from any producer: the engine, the connector, another program, or a file the person uploads. The upload contract below is the only interface between the connector and a host.
- **Inputs.** A workspace sends its tree only. Chapters and pictures travel in a conforming publication package (a ZIP with `publication.json`).
- **Consent.** Nothing is uploaded without the owner's explicit confirmation, on their own screen, of the exact file shown with its digest.

The shared example in every demo is the invented *Lavergne & Morel*, Edition 2, chapter "The wedding in Montfleury" (Jean-Baptiste Lavergne and Marie-Thérèse Morel, married in Montfleury in 1921), from the couple chart's French fixture. Demo page numbers are illustrative. Real ones come from generated output.

# Part 1: what the historian does

1. **Start from what they have.** A GEDCOM file, a ZIP exported by their genealogy program, or their engine workspace. They can attach photos they may reproduce to a person or a chapter, and paste their own story into a chapter, without editing any file. Their research files are never changed.
2. **Pick a route.**
   - *On their own computer, free.* One command opens a private proof in their browser.
   - *Through a service, by file.* They upload the GEDCOM or ZIP on the service's page.
   - *Through a service, by agent.* They ask their agent, for example: "a French book and poster about the 1921 wedding". The agent uses the service's own tools, and the person uploads or completes the draft in the service's browser page, with no engine installed. An engine user can instead run the optional local connector: a selection screen opens on their own computer, where they pick the branch, the story and the permitted illustrations, see where it will go, and press "Send this selection". Either way the agent never sees the files or names, and the person gets a private review link back.
3. **See the book itself.** The proof opens at the spread that needs checking, at full size, with the matching poster one click away. The pages are the engine's own, and the same files a printer would receive.
4. **One decision at a time, beside the page it affects.** Example: "This illustration has no recorded permission. Leave it out, or confirm you may reproduce it." Restricted and living people stay hidden, and the proof never offers to show them. Counts and checks sit behind a details link.
5. **Keep the free PDF.** The full-quality PDF is free to download at any time.
6. **Approve this exact edition** with one click. Approving fixes the files and publishes nothing. "Approved on this device. Nothing uploaded." on the local route, or the service's equivalent.
7. **Then, only if they want:** share with family, or order prints. These are separate choices made by the historian, never by an agent. Permission for relatives to buy prints is off until the historian turns it on.

Consent is split into separate steps. Sending a selection to a service only creates a draft. It grants no right to publish, invite relatives, order or pay. Each of those is a later, separate human choice.

The group's combined walkthrough, which the strategy thread owns, shows these steps. It replaces the two earlier mocks in this folder, which were rejected as too dense.

# Part 2: how it is built

## Who does what

| Responsibility | Engine (public, local) | Host (any service that chooses to run the engine) |
| --- | --- | --- |
| Read GEDCOM, ZIP and workspace input | yes, one importer and package reader (fidelity branch) | calls the engine |
| Build the proof: pages, report, decisions | yes, headless API | calls the engine in a temporary folder |
| Privacy rules and shared artwork | yes (privacy and couple branches) | must not alter them |
| Free full-quality PDF | yes | offers the same file for download |
| Local browser proof and approval | yes | no |
| Hosted proof page and approval | no | yes, showing the engine's pages unchanged |
| Ask what to send, confirm, stream the selection | optional local connector for engine users, with a trusted picker and selection screen; never required by a host | `create_draft` (no family data), records the confirmation, issues single-use upload slots to the signed-in connector only, applies its own size limits; also lets the person upload and complete the same draft in its own browser page with no engine |
| Hosted MCP tools (create draft, status, quote, order) | no | yes |
| Storage, retention, deletion of raw input | deletes its own temporary folders | deletes uploads after processing, cancellation or expiry |
| Accounts, invitations, payment, printing | no | yes |
| Approved edition packages (print, reader) | writes them | consumes them |
| Layout facts: interior pages per layout and volume, trim, bleed | yes, from the rendered files | reads them |
| Product rules, page minimums and multiples, prices and quotes | no | yes |

## Input

All routes use the existing importer and the fidelity branch's package reader and accounting. This work adds no second GEDCOM parser or ZIP reader. The local route also reads a native engine workspace: its canonical data is copied into a temporary workspace and the original is never written.

### Published input contract, version 1

| Input | Required | What the proof can include |
| --- | --- | --- |
| Standalone GEDCOM | One readable GEDCOM 5.5.1 file with a header, data records, at least one usable person and a trailer. | Family facts and charts. Remote links and missing images are listed as omissions. |
| Tree and media ZIP | Exactly one GEDCOM 5.5.1 file. Every other file is a supported local image referenced by a GEDCOM media record. A ZIP holding only the GEDCOM also qualifies. No manifest. | The same, plus the linked photos the owner approves. |
| Publication ZIP | One GEDCOM plus `publication.json` at the ZIP root. Every chapter and every image not referenced by the GEDCOM is declared in it. | The same, plus authored chapters, placements, captions and permissions. |

The engine also reads GEDCOM 5.5 locally. GEDCOM 7 and `.gdz` (GEDZIP) get an actionable "unsupported version" message. Vendor dialects and encodings are tested one by one before the published list grows. Paths inside the GEDCOM resolve relative to the GEDCOM's folder. Paths in `publication.json` resolve relative to the ZIP root. Every path must resolve inside the package to exactly one regular file. The engine never follows a URL.

### `publication.json` version 1

```json
{
  "format": "genealogy-publication-input",
  "version": 1,
  "tree": "family.ged",
  "audience": "private-draft",
  "language": "en",
  "title": "Ashwell & Corran",
  "focus": {"family": "@F1@"},
  "chapters": [
    {"file": "stories/wedding.md", "title": "The wedding at Brockmere", "family": "@F1@", "illustrations": ["media/brockmere.jpg"]}
  ],
  "media": [
    {"file": "media/brockmere.jpg", "kind": "illustration", "caption": "Brockmere, an imagined view", "rights": "review_required"},
    {"file": "media/tom-1950.jpg", "kind": "photo", "caption": "Tom Ashwell, 1950", "rights": "permitted", "person": "@I1@"}
  ]
}
```

| Field | Rule |
| --- | --- |
| `format` | Required. Exactly `"genealogy-publication-input"`. |
| `version` | Required. The integer `1`. Any other value stops with "unsupported publication.json version". |
| `tree` | Required. Root-relative path of the package's only GEDCOM. |
| `audience` | Required. Exactly `"private-draft"`. Input never authorizes sharing. |
| `language` | Optional. `cs`, `fr` or `en`. Defaults to `en`. |
| `title` | Optional. At most 120 characters. Becomes the cover title and `edition.title`. |
| `example` | Optional boolean. Informational only: it marks a demonstration package and changes nothing. |
| `focus` | Optional. Exactly one of `{"family": xref}` or `{"person": xref}`, and the record must exist in the tree. Defaults to the importer's choice. |
| `chapters` | Optional, ordered. The array order is the book order. Each entry has: `file` (required, a root-relative path under `stories/` to a UTF-8 Markdown file of at most 1 MB); `family` (required, a family xref in the tree); `title` (optional); and `illustrations` (optional, root-relative file paths, each matching a `media[].file`). Chapters carry no id: the engine derives internal names from the order (`chapter-1`, `chapter-2`, ...). |
| `chapters[].illustrations[]` | A root-relative path (the picture prints at the end of the chapter), or an object `{"file", "section", "paragraph"}`: `section` is the exact text of a `##` heading (omitted: the paragraphs before the first heading), `paragraph` counts that section's paragraphs from 1 (omitted: the end of the section). Pictures with the same section and paragraph share a row. Added 20 December 2026; plain paths keep their meaning. |
| `media` | Optional. Each entry has: `file` (required, root-relative, unique; either an added image under `media/`, or the resolved path of a GEDCOM media file whose caption or rights it sets); `kind` (optional: `photo`, `illustration` or `document`); `caption` (optional); `rights` (`permitted`, `review_required` or `withheld`, defaulting to `review_required`); and `person` (optional, an individual xref in the tree, for a new photo of that person). Media entries carry no id. An entry must be placed in at least one way: a GEDCOM media record referencing the file, `person`, or a chapter's `illustrations`. |

Unknown fields are reported in the details and ignored. Markdown may not contain raw HTML, scripts, iframes or remote resources. Images in Markdown are not allowed: pictures enter only through `media`.

### Checks, in order

The local route, the connector and any host run the same checks. The first failure stops the build before rendering, and its message names the field or entry.

1. **Package** (`open_package`, fidelity branch, with the publication profile). Any upload, including a plain GEDCOM, is at most 50 MB. Unsafe names are refused: absolute paths, `..`, symlinks, devices, encrypted or nested archives, and directory or regular-file entries only. So are packages over 2,000 entries, 500 MB expanded, 25 MB for one image, or 100:1 expansion. Content is checked, not just the file extension. Two GEDCOMs stop with "This package holds two family trees. Choose one." The engine never guesses or combines.
2. **Tree.** The existing importer detects the version and encoding. It refuses a broken structure or a tree with no usable person. It lists unsupported fields, unresolved links and records it cannot place. It drops nothing silently. A privacy or family restriction it cannot interpret keeps the affected material out of sharing.
3. **Inventory.** The importer's accounting resolves every GEDCOM media reference: present locally, missing, or remote. Remote links are counted and never requested ("12 photo links found. No photos included."). A GEDCOM link to a file that is not in the package is an omission: the proof lists it and continues. A broken `publication.json` is an error that stops the build (check 5).
4. **Assignment.** Every file other than the GEDCOM and `publication.json` must be either a supported image referenced by the GEDCOM or declared in `publication.json`. Anything else is unassigned: a Word document, a loose photo, an unsupported format. An unassigned file refuses the whole package with a correction. The selection screen and the host offer two ways forward: send the tree alone, or link the photos and paste the story there. A partial submission is never accepted silently.
5. **Manifest**, when present. The checks run in this order: `format`, `version`, `tree`, `audience`, `focus`, each chapter (file, family, illustrations), each media entry (file, kind, rights, person, placement). The message names the first failing field with its JSON path, for example `chapters[0].file: stories/wedding.md is missing`.
6. **Images.** JPEG, PNG and WebP only. The fidelity layer decodes every image completely, because a header check cannot show that a corrupt file will print. The fidelity branch's `check_image(path, profile)` does this with an optional decoder that must already be installed locally. Validation never downloads anything and never reaches the network. If no decoder is installed, or an included image does not decode, the package is blocked from publication with a named reason. The owner can explicitly retry with the tree alone. A file whose content disagrees with its name is refused. A file referenced by both the GEDCOM and the manifest counts once.
7. **Rights.** A missing value means `review_required`. A file's `permitted` is the author's statement. In the proof, the owner still confirms once for all permitted pictures ("I may reproduce these 3 pictures"). Media of restricted people stay withheld, whatever the file says. Unapproved media never reach print or sharing.

Temporary source files are deleted after the run, a refusal, a cancellation or expiry. A new selection needs a new confirmation.

### Adding photos and stories without editing JSON

The local proof and the connector's selection screen let the owner:
- attach a photo from their computer to a person (`media[].person`) or to a chapter (its path in `chapters[].illustrations`), with a caption and a rights choice;
- paste or write text into a new or existing chapter and place it in the chapter order;
- send the tree alone.

Each action writes the file into the selection and updates `publication.json`. The screen re-runs the checks before it shows "Send this selection", so the connector only ever produces a package that passes them. The connector puts the GEDCOM at the root with its media at their GEDCOM-relative paths, authored chapters under `stories/` and added images under `media/`.

### Division of work with the fidelity branch (proposed in both specs)

- The fidelity branch owns extraction: `engine.core.gedcom_package.open_package(path, tmp_dir, gedcom=None) -> Package`. It also owns the read-only accounting, `account(package) -> fidelity`, run with the publication profile, which provides the inventory in check 3. Image decoding is the same branch's `check_image(path, profile)`.
- This work owns `publication.json` and checks 4 to 7. It passes the importer plain arguments: `approved_media=[{path, caption, kind, rights}]`, and `extra_media=[...]` for declared files no GEDCOM record references. `review_required` counts as not approved.
- This work copies chapters in, in array order: the first as `data/story.md`, the rest as `data/stories/chapter-<n>.md` with front matter.

## Headless API

One module, `engine/core/publication.py`, is used by the local command, the local helper and any host. It has no network code.

```python
inspect_input(path) -> InputSummary            # no import: counts per category, focus candidates, media with rights,
                                               # chapters, unknown fields. Safe to show before anything is sent.
build_proof(path, work_dir, settings=None) -> Proof
                                               # temporary workspace, import, book + poster, page images, report,
                                               # open decisions, file hashes
answer(work_dir, decision_id, choice) -> Proof # records a decision and rebuilds
approve(work_dir, expected_hashes) -> Approval # refuses if any file differs from what the person saw
package(work_dir, out_dir, parts=("print", "reader")) -> Edition
cleanup(work_dir)                              # removes the temporary workspace and raw input copies
```

- `settings` holds focus, generations, language, edition and theme. It overrides `publication.json`.
- The book uses `export_book` and the poster and spread use `render_couple_chart(..., audience="shared")` from PR #177. This work adds no chart code.
- Artwork that anyone other than the owner can receive (reader files, print packages) is always the shared rendition, with no placeholder, count or clue about withheld people. The proof shows exactly that rendition, so the owner approves what others will see. A private-review proof is never packaged. An item goes into a package only when its renderer's report states that it was rendered for a shared audience: no placeholder slots, no counts, and no estimated years derived from or replacing a withheld person's facts (for example a birth year inferred from a permitted death). Absent names are not proof of safety. An item without that statement stays available in the private proof and is refused for packaging, with the reason "not proven safe to share" in the details. Today the chart states it (`audience="shared"`, PR #177). The book does not: with the privacy branch (#176) it withholds restricted people but still prints protected slots and can print an inferred year. So book items are refused until the book export gains such a mode, and this work does not change #176.
- `approve` takes the hashes the person was shown, so a host page and the local page bind approval to the same bytes.
- Browser and agent routes match because both hand the same kind of input ZIP to `build_proof`. The same selection gives the same proof whichever route carried it.

## Layout facts

The engine reports what it rendered. Pricing, supplier products, minimums and page multiples belong to the host. The engine contains no prices and estimates nothing from file size, surname counts or numbers of people.

`report.json` has a `layouts` list, with one entry per rendered alternative:

```json
{"id": "branch+sources", "label": "Ashwell branch with the source register", "product": "book",
 "settings": {"focus": "@F1@", "generations": 5, "include": ["stories", "register", "sources", "index"]},
 "trim_mm": [210, 297], "bleed_mm": 3,
 "volumes": [{"volume": 1, "interior_pages": 48, "chapters": ["chapter-1"], "cover": "separate"}]}
```

- `interior_pages` counts the pages of the interior PDF and excludes covers. The book's cover becomes separate artwork, through a `cover=False` option this work adds to the book export, so supplier pages are never counted. A poster reports `sheets` and `trim_mm` instead, and passes on what the chart states: `generations` drawn, `requested_generations`, `recorded_generations` per partner and `min_pt`. Its `warnings` list holds stable codes: `poster_underfilled`, `generations_limited`, `compact_cards`, `partner_withheld`, `chart_note` for anything else the chart says, and `trim_box_mismatch` from the engine's own PDF check. The list is empty when there is nothing to say. `notes` keeps the chart's own wording for people. A host shows these as they are and computes no layout facts itself.
- **Alternatives are real renders.** In the proof, the owner can ask for alternatives to compare: a branch alone, the branch plus registers or sources, more or fewer generations, with or without a chapter. Each one is rendered and reported with its own facts. The engine labels the differences and never interpolates between them.
- **No silent changes to length.** The engine never pads, truncates or drops content to meet a page range. If the host says a product cannot take the page count, the proof shows that next to the free PDF, and the owner chooses what to change.
- **Several volumes: requirements only for now.** The current contracts carry a single book interior: the print handoff's `items[]`, the reader's `book.pdf` and the edition fingerprint. They stay unchanged and compatible. A multi-volume edition must meet these requirements:
  - It is only made when the owner asks, for volumes of at most N interior pages, where N comes from the host's product.
  - Splits fall only at chapter boundaries, and a chapter longer than N is reported as unsplittable.
  - Each volume has fresh pagination and its own contents, index and cover, and reports its own facts.
  - Nothing is padded or truncated.
  - The owner approves the set as a whole.

  Ordering a set stays unavailable until a later version of the handoff identifies each approved volume, its covers, the order and the set, and until every consumer can recheck those exact files. This spec defines no set format.

## The local route

```
python -m engine publish <gedcom|zip|workspace> [<folder>] [--focus ID] [--generations N] [--language L] [--edition general|personal] [--no-browser]
python -m engine publish approve <folder>
python -m engine publish package <folder> [--print] [--reader]
```

- `publish` calls `build_proof` in `<folder>/work` and opens the private proof. The proof is a page served by Python's built-in HTTP server on `127.0.0.1`, on a random port, with a random token in the URL, for as long as the command runs. It shows the page images, the current decision, "Free PDF" and "Approve edition". Its controls never touch the pages.
- With no input in a terminal, it asks for a file, offering a desktop file dialog through `tkinter` when available.
- `publish approve` is the no-browser route. In a terminal it asks "Approve these exact files? [y/N]". Outside a terminal it exits 2 and prints the proof link.
- `package` writes approved editions locally. It is the alternate route for people who host or print without a service.

Exit codes: 0 done, 1 input or settings error, 2 blocked (open decisions, no approval, files changed since approval, or approval attempted without a terminal).

## Optional transfer to a host

A hosted MCP endpoint cannot read files on the historian's computer. For people who use the engine, it offers an optional local connector: an MCP server over stdio (`python -m engine publish mcp`) that runs where the research is. It is an adapter, not a host's MCP service. A host must not require it: the person can always upload a conforming file or complete the same draft in the host's browser page without the engine. The engine defines only the connector and a small upload contract, which any producer may follow. Hosted tools and a host's own publishing skill belong to that host. The local route works the same whether or not the connector is used.

**What the agent sees.** Model messages and logs carry only counts, reason codes, opaque ids, statuses and the host's signed-in review link. They never carry names, file names, paths, file contents, upload URLs or tokens.

| Where | Tool | Returns to the agent |
| --- | --- | --- |
| host | `create_draft(idempotency_key, counts?)` | `draft_id`, review link (works only when signed in), `status: awaiting_confirmation`. Arguments are the key and optional non-identifying counts only: no titles, names, focus ids, chapter labels, paths or credentials. An empty draft expires after an hour. |
| local | `choose_input()` | an opaque `input_handle`. Inside an engine workspace, or when the skill runs where the research lives, the handle is that workspace and no file is shown. Otherwise the person picks the GEDCOM, ZIP or workspace in a trusted local picker (desktop file dialog or local page). |
| local | `describe_input(input_handle)` | counts per category (people, families, chapters, media by rights) and whether a focus can be chosen |
| local | `select_and_send(draft_id, input_handle)` | `sent`, `declined` or `failed` with a reason code, plus `status` |
| host | `draft_status(draft_id)`, `cancel_draft(draft_id)` | status (`awaiting_confirmation`, `awaiting_upload`, `processing`, `ready`, `expired`, `cancelled`, `failed`), counts-only omission report, review link |

The CLI still takes a plain path, because a person typing a command is not a model message.

**Sequence.**
1. The agent calls the host's `create_draft` with an idempotency key and, optionally, non-identifying counts. The host returns `draft_id`, the review link and `awaiting_confirmation`.
2. The agent calls `select_and_send(draft_id, input_handle)`. The connector shows the selection on the person's screen: through MCP elicitation when the client offers a trusted form, otherwise as a local browser page (`127.0.0.1`, random port and token). There the person sees names and files and picks the focus, the chapters and each illustration's rights (`permitted`, `review_required`, `withheld`). The connector builds the input ZIP in a temporary folder before confirmation: one GEDCOM, the chosen media and chapters, and a `publication.json` holding those choices. The screen shows the ZIP's digest and the destination host and draft. The person presses "Send this selection". The agent cannot confirm, and no tool argument can confirm.
3. The connector records the confirmation with the host, outside model messages, using the person's signed-in session. That moves the draft to `awaiting_upload`. Declining sends no family data, requests no upload slot and deletes the ZIP, and the empty draft expires.
4. While the draft is `awaiting_upload`, the connector asks the host's slot endpoint for that draft (for example `POST /drafts/<draft_id>/slot`, with an upload-scoped sign-in) for a short-lived, single-use slot. It sends the ZIP with HTTPS `PUT`, `Content-Type: application/zip` and `Content-SHA256`, then deletes the ZIP. `create_draft` never returns a slot, and slots never leave the connector.

**Version 1 limits.** The first connector shows the selection as a local browser page in every client; MCP elicitation is left for later because clients differ in whether their forms are trusted. A workspace sends its tree only, exported as GEDCOM; its stories and pictures need a family per chapter, so they travel through a publication ZIP for now. The host is fixed by `--host` in the client's configuration, so a tool argument can never change the destination.

**Sign-in.** The connector signs in through the person's browser: an authorization-code flow with a loopback redirect to `127.0.0.1`. It stores the session outside model context. It does not depend on the device authorization grant.

The selection details go to the host only, never to the agent. The host's report back to the agent holds counts and reason codes. Detailed names stay in the private proof.

**Lost responses.** The connector never retries a slot it has used. After a lost response it calls `draft_status` for the same draft. It requests a fresh slot only if the draft is still `awaiting_upload`. Otherwise it reports the status. It never creates a second draft for one selection.

**Declining** sends nothing and deletes the temporary ZIP.

**After transfer.** The host deletes the raw input after processing, cancellation or expiry, and keeps only the derived draft artifacts needed for review and approval. Changing the selection after that cleanup needs a new transfer and a new confirmation. The browser route needs no install. The person chooses the GEDCOM or ZIP, the host's page runs the same checks and shows the selection and destination, and the person confirms before the browser uploads anything. They then review in the host's own pages. The connector is only for agents.

The connector never shares, invites, orders or pays.

## What the proof knows (details)

`report.json` holds what the details link shows. It is private, names withheld people so the owner can check them, and never goes into a package or a model message:

- **Open decisions** (block approval). A restricted person whose descendants are shown: kept hidden, and the owner confirms. A person with no dates whose living status is undecided: deceased or keep hidden. Media with `review_required`. A withheld person's name in story text. A partner the chart refuses to draw. Each exporter privacy warning.
- **In the book.** People, generations, chapters, stories, illustrations.
- **Left out.** Living, restricted, media without permission, private stories.
- **Estimated.** People shown with estimated, not recorded, years.
- **Read but not printed.** Per GEDCOM category, from the fidelity branch's `fidelity` key when present, otherwise a raw tag count marked "not reported by this importer version".
- **Print notes.** Trim, bleed, colour, embedded fonts, content hash.

## Approved edition packages

These are as agreed with the print and reader threads. Both are versioned and provider-neutral. Approving a proof never publishes or sends anything. Packages are written only by a separate step.

There are two kinds of package, and they never mix:

- **Shared** (`rendition: "shared"`). Reader and print packages for anyone other than the owner. They contain only items whose renderer states a shared rendering (see Headless API). This is the default and the only kind with a reader part.
- **Owner-only print** (`rendition: "owner"`). A proposed policy, off by default. It lets the owner order their own copy of the private artwork, placeholders included. It needs a second, explicit approval of those exact owner files, separate from approving the shared edition. It has no reader part and can never be offered to relatives. It is refused while any rights or restriction decision is open, and when the edition has no artwork the owner explicitly made eligible.

**Edition index**, `manifest.json`: `{"format": "family-edition", "version": 1, "edition": {...}, "parts": {"reader": {"manifest", "sha256"} | null, "print": {"manifest", "sha256"} | null}}`. The `edition` block holds `rendition` (`"shared"`, or `"owner"` for an owner-only print package), `publication_id`, `edition_version`, `title`, `edition_label`, `language`, `created_at`, `approved_at` and `engine_version`. Print and reader key an edition as `"<publication_id>@v<edition_version>"`. Each part validates from its own manifest.

**Print handoff**, `print/manifest.json`. Quote metadata and artwork only, no names:

```json
{"format": "genealogy-print-handoff", "version": 1, "edition": {...},
 "items": [{"id": "book", "product": "book|poster",
   "quote": {"trim_mm": [210, 297], "bleed_mm": 3, "pages": 2, "color": "4/4", "paper_hint": "...", "binding_hint": "none|perfect|case"},
   "artwork": [{"path": "book-interior.pdf", "sha256": "...", "bytes": 0, "role": "interior|cover|poster"}]}]}
```

`content_sha256` is the SHA-256 of the sorted lines `"<sha256>  <path>\n"`. Trim, bleed and pages come from the renderers' reports.

**Reader package**, `reader/manifest.json` (`genealogy-reader-package` v1), with:
- `tree.json`: people, root and selection note. Each person has `parent_ids [father_or_null, mother_or_null]`, ordered `partner_ids`, `child_ids` and optional `first_page`, `ahnentafel`, `story`, `portrait` and `role`.
- `contents.json`, `stories/<slug>.md` and `media/<sha256>.jpg|webp`, with image metadata stripped and no re-encoding.
- Optional `book.pdf` and `poster.pdf`, byte-identical to the shared print artwork.

Withheld and living people are absent from every reader file. Only json, md, pdf, jpg and webp are allowed.

## The skill

`engine/skills/genealogy-publish/SKILL.md` is in the `common` group. Someone without a workspace copies the folder into their agent's skills directory. It wraps the free local route and depends on no host. A host ships its own skill for its own tools.

- Only when the person asks to send work to a service and runs the optional connector, it calls the host's `create_draft`, then `choose_input` (automatic inside a workspace) and `select_and_send`, and lets the person choose and confirm on their own screen.
- It gives the person the proof or review link and stops. It never answers decisions, approves, shares, orders or pays.
- It keeps GEDCOM contents, names, file names, story text, images, reports, PDFs, upload slots and tokens out of messages. It quotes counts, statuses and ids.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Local publishing folder | `publish <input>` | local proof | answers, flags, `publish.json` | delete the folder | Holds only copies |
| Prepared selection | selection screen in `select_and_send` | the same screen | choose again before sending | deleted after sending, declining or when the connector exits | A change after the host's cleanup needs a new transfer and confirmation |
| Owner-only print approval | second explicit approval (proposed, off by default) | approved state | no: approve again | any rebuild | Blocked while rights or restriction decisions are open; never reaches readers |
| Proof | `build_proof` | local or hosted proof page | rebuilt after each answer | `cleanup`, or the next build | A rebuild clears approval |
| Approval | approve button, or `publish approve` in a terminal | approved state | no: approve again | any rebuild | Refused without a person at a terminal or page |
| Edition package | `package` | manifests | no: a change makes a new edition | delete it | Copies already shared or printed cannot be recalled |

## Out of scope

Hosted MCP tools, a host's own publishing skill and browser completion, storage, accounts, invitations, payment and printing, which belong to hosts. New research, scraping or registry access. Changes to the privacy rules, importer fidelity or chart rendering, which belong to their branches. An agent end-to-end run, which the maintainer skipped.

## Delivery

Three PRs, each with a cross-family review, after PRs #176 and #177:

1. Input reading (plain GEDCOM, ZIP, optional `publication.json`, native workspace), the headless API through `build_proof`, `answer` and `approve`, the local proof page and its details.
2. `package` with print and reader parts, using the shared rendition.
3. The optional local connector, the selection screen and the upload contract (#197). It stays unmerged until an agent journey that uses only a host's own tools, with no engine installed, has been shown, and the maintainer approves it separately. The skill and the local route ship without it.

## Examples

These are synthetic cases for the tests. The family, places and pictures are invented.

```gherkin
Feature: Publishing input

  Scenario: A GEDCOM with photo links and no local images
    Given a GEDCOM 5.5.1 file with 12 media records pointing at https URLs
    When the proof is built
    Then the book is built from the facts alone
    And the details say "12 photo links found. No photos included."
    And no network request is made

  Scenario: Documents and loose photos without a tree
    Given a ZIP holding two .docx files and five .jpg files
    When the package is checked
    Then it is refused with "We need your family tree. Choose the .ged file exported by your genealogy program."

  Scenario: A tree with unassigned extras
    Given a ZIP holding one GEDCOM, one .docx file and 40 images no GEDCOM record references, and no publication.json
    When the package is checked
    Then it is refused before rendering, and the unassigned entries are counted
    And the owner is offered "send the tree alone" or "link the photos and paste the story"

  Scenario: Two trees
    Given a ZIP holding two GEDCOM files
    When the package is checked
    Then it stops with "This package holds two family trees. Choose one."
    And nothing is imported from either

  Scenario: An export ZIP without a manifest
    Given a ZIP holding one GEDCOM and the three images its media records reference, one of them missing
    When the proof is built
    Then the two present images are review decisions
    And the missing one is listed as an omission, not as a package error

  Scenario: A publication ZIP
    Given the synthetic package "Ashwell & Corran": eight people, one chapter on family @F1@ and one illustration with rights "review_required"
    When the proof is built
    Then the register holds eight people and the chapter appears where the chapters array puts it
    And the illustration is held for one review decision and is printed only after the owner permits it

  Scenario Outline: A manifest error stops before rendering
    Given a publication ZIP whose publication.json has <fault>
    When the package is checked
    Then it stops with a message naming <field>
    And no page is rendered

    Examples:
      | fault                                  | field                |
      | "version": 2                           | version              |
      | a chapter file that is not in the ZIP  | chapters[0].file     |
      | "family": "@F9@", which is not in the tree | chapters[0].family |
      | a media entry with no GEDCOM reference, person or chapter | media[0] |
      | an image that does not decode completely | media[0].file |

  Scenario: No image decoder installed
    Given a publication ZIP with one image and no local image decoder
    When the package is checked
    Then publication of that package is blocked with "Images cannot be checked on this computer"
    And no download is attempted
    And the owner can explicitly retry with the tree alone

  Scenario: An upload over 50 MB
    Given a plain GEDCOM file of 51 MB
    When it is chosen
    Then it is refused with the 50 MB limit named, before any upload

  Scenario: The same selection by browser and by connector
    Given one selection made once in the browser upload and once through the connector
    When both proofs are built
    Then they have the same content, omissions, privacy results and interior page counts

  Scenario: Declining in the selection screen
    Given a draft awaiting confirmation
    When the person declines
    Then no family data and no upload slot leave the computer

Feature: Layout facts

  Scenario: Page count follows the chosen content, not the number of people
    Given one tree rendered once with the chapter and once without it
    Then each layout reports its own interior page count from its own PDF
    And neither count includes the cover

  Scenario: A book outside a product's page range
    Given a rendered book of 19 interior pages and a host product that needs at least 24
    Then the proof shows the limit next to the free PDF
    And nothing is padded

  Scenario: Several volumes are requested
    Given a 500-page book and a requested limit of 200 pages per volume
    Then the engine proposes splits at chapter boundaries only, each volume freshly paginated with its own contents and index
    And ordering the set stays unavailable while the handoff carries a single interior
```

## Done when

1. `uvx --from pytest pytest -q` passes.
2. A plain GEDCOM and a ZIP of the same GEDCOM without `publication.json` give the same people, pages and omissions from `build_proof`. Adding `publication.json` with a chapter and a permitted illustration changes only what it adds, and the details list the addition. The checks never compare different selections.
3. The input files and a native workspace are byte-identical after any run, and the workspace's `git status` is clean.
4. The publisher hands every ZIP to `open_package` and writes nothing outside the temporary folder. A ZIP the package reader rejects stops the build with its reason shown in the details.
5. A `review_required` illustration is an open decision. Approval is refused until it is answered. When left out, it appears in no output file.
6. In every packaged file, the PDF text and the JSON contain no name, year or placeholder of a withheld or living person from the fictional fixture.
7. `approve` with hashes that differ from the current files is refused. Changing one byte of an approved PDF makes `package` exit 2.
8. `publish approve` without a terminal exits 2. The local approve endpoint answers 403 without the run's token and 409 with open decisions.
9. Against a local test host: `create_draft` arguments hold only the key and counts. Before confirmation the host receives no family data and issues no slot. Declining leaves an empty draft and no slot. A confirmed send `PUT`s bytes whose SHA-256 equals the digest shown on the confirmation screen. After a dropped response the connector calls `draft_status`, gets a fresh slot only while the draft is `awaiting_upload`, never reuses a slot, and the host sees a single draft.
10. No tool argument, tool result or connector log line contains a person's name, a file name, a path, file contents, an upload URL or a token. A test scans all of them for the fixture's names, file names and the slot URL.
11. `package` refuses any item whose renderer report does not state a shared rendering, including today's book, and the details say "not proven safe to share". The same book stays downloadable from the private proof.
12. `cleanup` leaves no temporary workspace or input copy behind.
13. An owner-only print package is refused without its own explicit approval, refused while a rights or restriction decision is open, and never has a reader part.
14. Every scenario under Examples passes as a test on synthetic data, except the multi-volume rendering, which stays a requirement.
15. `report.json` lists one entry in `layouts` for each rendered alternative, with `interior_pages` equal to the interior PDF's page count, covers excluded. No engine file contains a price.
16. With remote media links present, the test asserts zero network connections, through a socket guard.
