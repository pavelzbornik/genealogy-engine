# Guided publishing

Status: draft, revised on 19 December 2026 after review. Not approved.

## Goal

A family historian can turn what they already have into a book and poster they trust. They can do this alone and free on their own computer. If they choose, they can also hand a selection to a hosting or print service, either by uploading a file or through an agent. Both routes produce the same private proof from the same engine code, so pages, omissions, privacy and approval agree. The engine stays host-neutral: it names no service, needs no account and runs fully offline.

The shared example in every demo is the invented *Lavergne & Morel*, Edition 2, chapter "The wedding in Montfleury" (Jean-Baptiste Lavergne and Marie-Thérèse Morel, married in Montfleury in 1921), from the couple chart's French fixture. Demo page numbers are illustrative. Real ones come from generated output.

# Part 1: what the historian does

1. **Start from what they have.** A GEDCOM file, a ZIP exported by their genealogy program, or their engine workspace. They can add a story and the photos they may reproduce. Their research files are never changed.
2. **Pick a route.**
   - *On their own computer, free.* One command opens a private proof in their browser.
   - *Through a service, by file.* They upload the GEDCOM or ZIP on the service's page.
   - *Through a service, by agent.* They ask their agent, for example: "a French book and poster about the 1921 wedding". A selection screen opens on their own computer. There they pick the branch, the story and the permitted illustrations, see where it will go, and press "Send this selection". The agent never sees the files or names. They get a private review link back.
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
| Ask what to send, confirm, stream the selection | local connector, with a trusted picker and selection screen | `create_draft` (no family data), records the confirmation, issues single-use upload slots to the signed-in connector only, applies its own size limits |
| Hosted MCP tools (create draft, status, quote, order) | no | yes |
| Storage, retention, deletion of raw input | deletes its own temporary folders | deletes uploads after processing, cancellation or expiry |
| Accounts, invitations, payment, printing | no | yes |
| Approved edition packages (print, reader) | writes them | consumes them |

## Input

The engine accepts three inputs. All of them go through the existing importer and the fidelity branch's package reader and accounting. This work adds no second GEDCOM parser or ZIP reader.

1. **A plain GEDCOM** (5.5 or 5.5.1). It gives a reference book with no media.
2. **A ZIP** holding one GEDCOM and the files it references. This covers ZIPs from genealogy programs and the engine's own `export gedcom --bundle zip`. Media paths are resolved relative to the GEDCOM. A ZIP needs no `publication.json`.
3. **A native engine workspace.** It is read, never written. Its canonical data is copied into a temporary workspace.

A ZIP may also carry `publication.json`, versioned and optional, which the engine both reads and writes:

```json
{
  "format": "genealogy-publication-input", "version": 1,
  "tree": "family.ged",
  "language": "fr",
  "title": "Lavergne & Morel",
  "focus": {"family": "@F1@"},
  "chapters": [{"file": "stories/mariage.md", "family": "@F1@", "illustrations": ["media/montfleury.jpg"]}],
  "media": [{"file": "media/montfleury.jpg", "caption": "Montfleury", "kind": "illustration", "rights": "review_required"}],
  "audience": "private-draft"
}
```

- `focus` names one GEDCOM family (a couple) or one person (`{"person": "@I1@"}`). The book and poster are built around it.
- `chapters` are author Markdown files placed by family. The first goes in the existing main-story path, `data/story.md`.
- Each `media` entry is `rights`: `permitted`, `review_required` (the default) or `withheld`. Only `permitted` media can be printed. `review_required` becomes one decision in the proof. Media of restricted people stay withheld whatever the file says.
- `audience` is always `private-draft` in input. Input never authorizes sharing.
- Unknown fields are ignored and listed in the details. An unknown `version` is refused.

Division of work with the fidelity branch (proposed in both specs):

- The fidelity branch owns extraction: `engine.core.gedcom_package.open_package(path, tmp_dir, gedcom=None) -> Package` unpacks a ZIP or folder into a temporary folder the caller provides. It rejects unsafe entries (absolute or `..` names, symlinks, device files, encrypted or nested archives, oversize entries or totals) and finds the single GEDCOM. It also owns the read-only accounting, `account(package) -> fidelity`.
- This work owns `publication.json`: its schema, versions, focus, chapters, captions, rights and audience. The importer never reads it. The publisher resolves it and passes plain arguments: `approved_media=[{path, caption, kind, rights}]` for media the owner explicitly permitted, and `extra_media=[...]` for author files no GEDCOM record references, such as an illustration. `review_required` counts as not approved.
- This work copies chapter Markdown in, the first as `data/story.md` and the rest as `data/stories/<name>.md` with front matter.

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

A hosted MCP endpoint cannot read files on the historian's computer. The engine therefore ships a local connector: an MCP server over stdio (`python -m engine publish mcp`), with the same functions as CLI subcommands. It runs where the research is. The engine defines only the connector and a small upload contract. Hosted tools belong to each host.

**What the agent sees.** Model messages and logs carry only counts, reason codes, opaque ids, statuses and the host's signed-in review link. They never carry names, file names, paths, file contents, upload URLs or tokens.

| Where | Tool | Returns to the agent |
| --- | --- | --- |
| host | `create_draft(idempotency_key, counts?)` | `draft_id`, review link (works only when signed in), `status: awaiting_confirmation`. Arguments are the key and optional non-identifying counts only: no titles, names, focus ids, chapter labels, paths or credentials. An empty draft expires after an hour. |
| local | `choose_input()` | an opaque `input_handle`. Inside an engine workspace, or when the skill runs where the research lives, the handle is that workspace and no file is shown. Otherwise the person picks the GEDCOM, ZIP or workspace in a trusted local picker (desktop file dialog or local page). |
| local | `describe_input(input_handle)` | counts per category (people, families, chapters, media by rights) and whether a focus can be chosen |
| local | `select_and_send(draft_id, input_handle)` | `sent`, `declined` or `failed` with a reason code, plus `status` |
| host | `draft_status(draft_id)`, `cancel_draft(draft_id)` | status (`awaiting_confirmation`, `awaiting_upload`, `processing`, `ready`, `expired`, `cancelled`), counts-only omission report, review link |

The CLI still takes a plain path, because a person typing a command is not a model message.

**Sequence.**
1. The agent calls the host's `create_draft` with an idempotency key and, optionally, non-identifying counts. The host returns `draft_id`, the review link and `awaiting_confirmation`.
2. The agent calls `select_and_send(draft_id, input_handle)`. The connector shows the selection on the person's screen: through MCP elicitation when the client offers a trusted form, otherwise as a local browser page (`127.0.0.1`, random port and token). There the person sees names and files and picks the focus, the chapters and each illustration's rights (`permitted`, `review_required`, `withheld`). The connector builds the input ZIP in a temporary folder before confirmation: one GEDCOM, the chosen media and chapters, and a `publication.json` holding those choices. The screen shows the ZIP's digest and the destination host and draft. The person presses "Send this selection". The agent cannot confirm, and no tool argument can confirm.
3. The connector records the confirmation with the host, outside model messages, using the person's signed-in session. That moves the draft to `awaiting_upload`. Declining sends no family data, requests no upload slot and deletes the ZIP, and the empty draft expires.
4. While the draft is `awaiting_upload`, the connector asks the host's slot endpoint for that draft (for example `POST /drafts/<draft_id>/slot`, with an upload-scoped sign-in) for a short-lived, single-use slot. It sends the ZIP with HTTPS `PUT`, `Content-Type: application/zip` and `Content-SHA256`, then deletes the ZIP. `create_draft` never returns a slot, and slots never leave the connector.

**Sign-in.** The connector signs in through the person's browser: an authorization-code flow with a loopback redirect to `127.0.0.1`. It stores the session outside model context. It does not depend on the device authorization grant.

The selection details go to the host only, never to the agent. The host's report back to the agent holds counts and reason codes. Detailed names stay in the private proof.

**Lost responses.** The connector never retries a slot it has used. After a lost response it calls `draft_status` for the same draft. It requests a fresh slot only if the draft is still `awaiting_upload`. Otherwise it reports the status. It never creates a second draft for one selection.

**Declining** sends nothing and deletes the temporary ZIP.

**After transfer.** The host deletes the raw input after processing, cancellation or expiry, and keeps only the derived draft artifacts needed for review and approval. Changing the selection after that cleanup needs a new transfer and a new confirmation. The browser route needs no install: the person uploads the GEDCOM or ZIP, makes the same choices, confirms and reviews in the host's own pages. The connector is only for agents.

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

`engine/skills/genealogy-publish/SKILL.md` is in the `common` group. Someone without a workspace copies the folder into their agent's skills directory. It wraps the local helper:

- When the person asks to send work to a service, it calls the host's `create_draft`, then `choose_input` (automatic inside a workspace) and `select_and_send`, and lets the person choose and confirm on their own screen.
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

Hosted MCP tools, storage, accounts, invitations, payment and printing, which belong to hosts. New research, scraping or registry access. Changes to the privacy rules, importer fidelity or chart rendering, which belong to their branches. An agent end-to-end run, which the maintainer skipped.

## Delivery

Three PRs, each with a cross-family review, after PRs #176 and #177:

1. Input reading (plain GEDCOM, ZIP, optional `publication.json`, native workspace), the headless API through `build_proof`, `answer` and `approve`, the local proof page and its details.
2. `package` with print and reader parts, using the shared rendition.
3. The local connector, the selection screen, the upload contract and the skill.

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
