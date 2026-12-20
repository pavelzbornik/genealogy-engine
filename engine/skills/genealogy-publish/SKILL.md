---
name: genealogy-publish
description: "Family book publishing. Use when someone wants a printable family book or poster from a GEDCOM file, a ZIP exported by a genealogy program, or an engine workspace: build the private proof, help the owner answer its questions, stop at the approval that only the owner gives, and, when they ask, hand a selection to a host through the local connector, which only they confirm."
---

# Publishing a family book

The `publish` command turns a tree the person already has into a private book proof on their own computer. It never changes their research files, never uploads anything, and needs no account. This skill runs that command for them and stops where a decision is theirs.

## 1. Build the proof

```sh
python -I -X utf8 -m engine publish <family.ged | export.zip | workspace> [<folder>] --no-browser
```

- Inside an engine workspace, use the workspace itself as the input.
- `--focus @F1@` picks the couple the book is about, and `--focus @I3@` picks one person. `--generations N` keeps N generations, counting the focus as 1. `--language cs|fr|en` sets the language.
- To add a story or pictures, help the person write `publication.json` as described in the engine's publishing guide ("Publishing a family book"). To print a picture beside a paragraph, give its `illustrations` entry a `section` (the exact `##` heading) and a `paragraph` number. Never guess placement from names in the story; ask the person where each picture belongs.
- A refused input names its reason. Tell the person what to fix. Never work around a refusal.

## 2. Show the proof and the questions

Tell the person where the proof is (`<folder>/proof/`). Run `python -I -X utf8 -m engine publish <input> <folder>` without `--no-browser` when they want the private proof page, which opens on their own computer only.

The summary lists the questions left before approval. Read each one to the person in your own words and ask for their answer. Record an answer only when they gave it:

```sh
python -I -X utf8 -m engine publish answer <folder> --decision <id> --choice <choice>
```

- People marked private can only stay hidden.
- A picture needs the person's own word that they may reproduce it (`permit`), or it stays out (`leave_out`).
- "Read the stories" and "look at the pictures" mean the person reads them in the PDF. Do not answer `reviewed` for them.

## 3. Approval belongs to the person

Approval fixes the exact files others may receive. Never approve on the person's behalf, never press Approve edition on the proof page, and never answer the terminal prompt for them. Tell them to run this themselves, or to use the page:

```sh
python -I -X utf8 -m engine publish approve <folder>
```

After approval, `publish package <folder>` writes the print handoff and the reader package into `<folder>/editions/`. Sharing them, ordering prints and paying are separate choices the person makes elsewhere. Apart from the connector step below, which only the person confirms, this skill never uploads. It never emails, shares, orders or pays.

## 4. Sending to a host, only when the person asks

Some hosts make the book or a reading site. When the person wants that and their client runs the engine's `genealogy-publish` connector (`publish mcp --host <url>`, configured by them):

1. Create the draft with the host's own tool, passing only an idempotency key and counts.
2. Call `choose_input`, then `describe_input` to tell the person the counts.
3. Call `select_and_send` with the draft id and the input handle. The person chooses and presses Send on their own screen. You cannot confirm, and you never press Send for them.
4. Report the result and the draft status. `declined` means nothing was sent.

Never pick or change the host, never retry a send the person declined, and never share, order or pay. The host's own review and approval come next, in the host's pages.

## 5. What stays out of your messages

Quote counts, page numbers, decision ids and file paths. Do not paste GEDCOM content, story text, names of people the proof hides, `report.json`, or PDF contents into the conversation.
