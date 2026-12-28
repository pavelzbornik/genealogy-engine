# Publishing a family book

`publish` turns a family tree you already have into a private book proof on your own computer. It needs no account, no service and no particular agent. Your research files are never changed: the command works on copies in a new folder.

```sh
python -m engine publish family.ged
python -m engine publish family.ged ./our-book --focus @F1@ --generations 4 --language fr
```

The input can be:

- a GEDCOM 5.5.1 file exported by your genealogy program (GEDCOM 5.5 works with `--profile local`);
- a ZIP from your genealogy program, holding one GEDCOM and the photos it links;
- a publication ZIP, which adds your own chapters and pictures through a `publication.json` file (see below);
- an engine workspace folder.

Every input goes through the same checks, whether it is a plain GEDCOM or a ZIP. Pictures in a ZIP are fully decoded before they are accepted, which needs the Pillow image library. Without it, a ZIP with pictures is refused, and the tree alone still works.

## What you get

The folder (by default `<input name>-publication` beside the input) holds:

- `proof/book-interior.pdf`: the book pages without the cover, as a printer takes them;
- `proof/book-cover.pdf`: the cover on its own;
- `proof/report.json`: what the proof includes, leaves out, estimates and withholds, with any decision still open.

The PDFs are full quality and free to keep or print anywhere. The terminal prints a short summary: page count, hidden people, left-out photo links, and the decisions to make before approving.

`proof/shared/` holds the book made for sharing, and `proof/poster.pdf` the matching 70 × 50 cm poster when the tree has a couple to draw. `work/` holds the temporary copy of your tree. Delete the whole folder when you are done; nothing outside it changes.

Rebuilding the same input in the same folder gives byte-identical PDFs and report, so a printer quote or a checksum stays valid. The build stamps a fixed date unless `SOURCE_DATE_EPOCH` is already set. A build in another folder looks the same but can differ in internal image names.

## Checking, approving and packaging

`publish` opens a private proof page in your browser, served from your own computer for as long as the command runs. Add `--no-browser` to skip it. The page shows the book the way others would receive it, a free PDF download, and the questions left before approval, each with the answers it allows. People marked private can only stay hidden. A picture is in an approved book only when you confirm you may reproduce it. Reading the stories and looking at the pictures yourself are questions too, because no automatic check can judge them.

Without the page, answer from the terminal:

```sh
python -m engine publish answer ./our-book --decision review:stories --choice reviewed
python -m engine publish approve ./our-book
python -m engine publish package ./our-book
```

- Approving fixes the exact files others may receive: the book made for sharing, and the poster when it is cleared. It uploads nothing. `publish approve` asks at the terminal, and refuses while a question is open or when no person is at the terminal.
- Any rebuild deletes the approval, and the next approval is a new edition.
- `publish package` writes `editions/<id>-v<N>/` with `manifest.json`, `print/` (the artwork and the measurements a printer needs to quote, with no names) and `reader/` (the people, chapters and pictures the shared book prints, for a private family reading site). It refuses without a valid approval. Sharing the packages and ordering prints are separate choices you make elsewhere. Copies you share or print cannot be recalled.

An agent can do all of this with the `genealogy-publish` skill, which `skills sync` installs in an engine workspace. The skill never approves, shares or orders for you.

## Choosing what the book covers

- `--focus @F1@` builds the book around one couple from the GEDCOM. The book is numbered from one of that couple's own children, so both partners' ancestor lines appear. A couple with no child in the tree is refused; choose one partner with `--focus @I3@` instead.
- `--generations N` keeps N generations, counting the focus as 1, and leaves older ancestors out.
- For an engine workspace, `--focus` and `--generations` are refused in this version. Export the workspace with `export gedcom` to choose them. `--title` and `--language` work for every input.
- `--language` picks Czech, French or English for headings and labels. `--edition personal` keeps reader-specific wording (see [book export](book-export.md)).

## Posters, for a program that hosts publishing

`engine.core.publication_posters` changes the posters of a finished proof without building the book again. The input must be the file the proof was made from. Sizes are `a3`, `a2`, `50x70`, `a1` and `a0`.

- `set_couple_poster_size(path, out_dir, size, style=None)` draws the couple's poster again on other paper or in another style, with the people of the book. The styles are `cards`, `wings` and `tree`; without one the poster keeps its own. `build_proof` takes the same choices as `settings["poster_size"]` and `settings["poster_style"]`.
- `name_choices(path, focus)` lists the family names of the subject's own line and how many people have each spelling in the file. It suggests nothing about which spellings are one family.
- `set_name_poster(path, out_dir, {"person", "name", "forms", "size"})` adds a second poster of everyone born with a name in the given spellings, side branches included. It is drawn from the whole input, so it names people the book leaves out. Living and restricted people and their descendants are left out and looked for in the finished files. It comes with a "Who is who" as A4 pages, and opens the question `review:name-poster`. `None` instead of a choice removes it, without the input.

A poster that cannot be drawn raises `PosterRefused` and leaves the folder as it was. Its `reason` is `does_not_fit`, `nothing_to_draw`, `blocked`, `unknown_person`, `another_input` or `no_poster`. Any change to a poster deletes the approval.

An edition carries the second poster as the print item `name-poster`. The reader package holds it with the role `name_poster`, and the list with the role `name_list`. The list is never a print item. A new `build_proof` starts without the second poster, so a host adds it again.

## Privacy

Living people never appear by name. People your GEDCOM marks with a privacy restriction stay hidden in engine versions that carry those restrictions. In earlier versions the report says "restrictions not enforced" and the proof cannot be approved. Photo links on the internet are counted and never downloaded.

## Adding chapters and pictures

A publication ZIP holds one GEDCOM, a `publication.json` at the root, chapter Markdown under `stories/` and pictures under `media/`:

```json
{
  "format": "genealogy-publication-input",
  "version": 1,
  "tree": "family.ged",
  "audience": "private-draft",
  "title": "Ashwell & Corran",
  "focus": {"family": "@F1@"},
  "chapters": [{"file": "stories/wedding.md", "family": "@F1@", "illustrations": ["media/brockmere.jpg"]}],
  "media": [
    {"file": "media/brockmere.jpg", "caption": "Brockmere, an imagined view", "rights": "review_required"},
    {"file": "media/tom-1950.jpg", "caption": "Tom Ashwell, 1950", "rights": "permitted", "person": "@I1@"}
  ]
}
```

This engine version prints one chapter. A package with more than one chapter is refused with that reason. Each chapter names the family it is about. A picture is shown with a person (`person`), in a chapter (`illustrations`), or wherever the GEDCOM already links it.

### Placing pictures in a story

To print a picture beside the paragraph it belongs to, give the chapter's `illustrations` entry as an object instead of a plain path:

```json
"illustrations": [
  {"file": "media/portrait-1846.jpg", "section": "In Springfield", "paragraph": 1},
  {"file": "media/portrait-mary.jpg", "section": "In Springfield", "paragraph": 1},
  {"file": "media/album-1864.jpg", "section": "The boy beside the chair", "paragraph": 2}
]
```

- `section` is the exact text of a `##` heading in the chapter. Leave it out for the paragraphs before the first heading.
- `paragraph` counts the paragraphs of that section from 1. The picture prints after that paragraph. Leave it out to print the picture at the end of the section.
- A plain path, as before, prints the picture at the end of the chapter.
- Pictures given the same section and paragraph print side by side in one row at one height.
- The check refuses an unknown section, a paragraph number the section does not have, or a key other than `file`, `section` and `paragraph`, and names the field.

The placement is explicit: the engine never guesses where a picture goes from names or words in the story. Permitted pictures without a placement print in a "Photographs" gallery after the chapters, and no picture prints twice. Placement only decides where a picture goes. A picture still needs `"rights": "permitted"` and your confirmation, and a picture of someone who is hidden never prints, wherever it is placed.

Each picture keeps its proportions and its caption, and stays in the text column. It prints no larger than 300 pixels per inch allows, up to 120 mm tall on its own or 95 mm in a row. A picture too small for 50 mm at 200 pixels per inch is flagged in the report as low resolution. `report.json` lists the printed size and effective resolution of every picture under `photos`. Every file in the ZIP must be the GEDCOM, `publication.json`, a chapter, or a picture used one of those ways; anything else stops the check with the file's name. A picture without `"rights": "permitted"` waits for your decision and never prints until you confirm it.

The full rules, including every check and its message, are in the [guided publishing spec](superpowers/specs/2026-12-19-guided-publishing-design.md). A synthetic example lives in `tests/fixtures/publication/ashwell/`.

## Sending a selection to a host

This is optional. Building the proof, approving and packaging need no host, no account and no connector.

Some hosts make the book or a family reading site for you. The engine sends them nothing on its own. A host may offer its own agent tools and a page where you upload a GEDCOM or a publication ZIP and finish the draft in your browser; you do not need the engine for that. If you use the engine and want your agent to hand a selection over from your computer, run the optional local connector, an MCP server on your own computer:

```json
{"mcpServers": {"genealogy-publish": {"command": "python",
  "args": ["-I", "-X", "utf8", "-m", "engine", "publish", "mcp", "--host", "https://host.example"]}}}
```

You set `--host` in your client's configuration, so the agent cannot choose where your files go. Started inside an engine workspace, or with the workspace path after `mcp`, the connector uses that workspace. The agent then has three tools:

- `choose_input` opens a page on your computer where you pick the GEDCOM or ZIP, unless a workspace is already set. It refuses a workspace with the reason `withheld_name_in_text` when a note or another text names a living or restricted person. Run `export gedcom` to see [which entries to edit](workspaces.md#texts-that-name-a-withheld-person).
- `describe_input` gives counts only: people, families, chapters, and pictures by rights.
- `select_and_send` takes the draft the host's own tools created. It signs you in through your browser the first time and opens the selection screen. There you choose who the book is about, the chapters and each picture's rights, and prepare the file. The screen shows the file's SHA-256, the host and the draft. Nothing leaves your computer until you press "Send this selection". "Do not send" deletes the file.

Uploading always needs your explicit consent: the connector sends only the exact file shown on the screen, with its SHA-256, after you press "Send this selection".

The agent sees counts, reason codes, opaque handles and the draft's status. It never sees names, file names, paths, file contents, upload links or your sign-in. Names and files appear only on the pages served on your computer. A workspace sends its tree only; chapters and pictures travel in a publication ZIP that passes the same checks as `publish`. The connector never shares, invites, orders or pays.

### The upload contract

A host that accepts selections publishes `/.well-known/genealogy-upload.json` (format `genealogy-upload`, version 1). It lists `authorize_url`, `token_url`, `client_id`, an optional `scope`, the templates `draft_url`, `confirm_url` and `slot_url` (each with `{draft_id}`), and `max_bytes`. The connector:

1. signs in with an authorization code and PKCE through a loopback redirect, asking for the advertised `scope`, and keeps the token in a file only you can read. The connector is a public client with no secret, registered with the host under `client_id`;
2. posts `{"sha256", "bytes", "summary"}` to the confirmation URL once you press Send, which moves the draft to `awaiting_upload`. `summary` holds counts only (`chapters`, `media`) for the host's review page;
3. asks the slot URL for a single-use upload URL and sends the ZIP with `PUT`, `Content-Type: application/zip` and `Content-SHA256`;
4. after a lost response, reads the draft status and asks for a fresh slot only while the draft still awaits upload. It never sends to a slot twice and never makes a second draft.

Draft statuses are `awaiting_confirmation`, `awaiting_upload`, `processing`, `ready`, `expired`, `cancelled` and `failed`; the connector reports anything else as `unknown`. A status never carries the reason; the host's review page does.

A few response rules the connector relies on:

- Any 2xx answer to the `PUT` means the upload arrived. Its body is not read, so object storage may answer XML or nothing.
- If the answer to a slot request is lost, the connector reads the draft status and asks for a new slot while the draft still awaits upload, at most three slots in all. It never uses a slot whose URL it did not receive, so a host may expire unused slots.
- A 401 on any draft call makes the connector forget its session and sign in again through the browser once before it gives up.
- Contract URLs answer directly; the connector refuses redirects.

Only HTTPS hosts are accepted, apart from hosts on your own computer, which tests use.
