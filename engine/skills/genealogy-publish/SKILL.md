---
name: genealogy-publish
description: "Family book publishing. Use when someone wants a printable family book or poster from a GEDCOM file, a genealogy program's ZIP or an engine workspace: build the private proof, help the owner answer its questions, stop at the approval only they give, and, if they ask, hand a selection to a host through the local connector, which only they confirm."
---

# Publishing a family book

`publish` turns a tree the person has into a private proof on their computer. It never changes their files and needs no account. Details are in the engine's guide, "Publishing a family book".

## 1. Build the proof

```sh
python -I -X utf8 -m engine publish <family.ged | export.zip | workspace> [<folder>] --no-browser
```

- In an engine workspace, use the workspace as the input. `--focus @F1@` or `@I3@`, `--generations N` and `--language cs|fr|en` shape the book.
- For stories and pictures, help them write `publication.json`. A picture goes beside a paragraph only where they say (`section`, `paragraph`); never guess from names.
- A refusal names its reason. Tell them what to fix; never work around it.

## 2. The questions

Show them `<folder>/proof/`, or run without `--no-browser` for the private proof page. Read each open question in your own words and record only the answer they gave:

```sh
python -I -X utf8 -m engine publish answer <folder> --decision <id> --choice <choice>
```

Private people stay hidden. A picture needs their word that they may reproduce it (`permit`), or it stays out. "Read the stories" and "look at the pictures" mean they read the PDF; never answer `reviewed` for them.

## 3. Approval is theirs

Never approve for them, on the page or at the prompt. They run `publish approve <folder>` themselves. `publish package <folder>` then writes the print and reader packages to `<folder>/editions/`.

## 4. Sending to a host, only when asked

With the connector they configured (`publish mcp --host <url>`): create the draft with the host's tool (key and counts only), then call `choose_input`, `describe_input` and `select_and_send`. They choose and press Send on their own screen; you cannot confirm. Report the result and status; `declined` means nothing was sent. Never pick or change the host, and never retry a declined send. Review and approval then continue in the host's pages.

Apart from that step, which only they confirm, never upload, email, share, order or pay.

## 5. Out of your messages

Quote counts, page numbers, decision ids and paths. Never paste GEDCOM content, story text, names the proof hides, `report.json` or PDF contents.
