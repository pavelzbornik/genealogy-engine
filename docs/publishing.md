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

ZIP inputs need the engine's package reader. An engine version without it says so and asks for the `.ged` file instead. Without the package reader, a plain GEDCOM is read but marked "unchecked": you can look at the proof, but it cannot be approved for sharing.

## What you get

The folder (by default `<input name>-publication` beside the input) holds:

- `proof/book-interior.pdf`: the book pages without the cover, as a printer takes them;
- `proof/book-cover.pdf`: the cover on its own;
- `proof/report.json`: what the proof includes, leaves out, estimates and withholds, with any decision still open.

The PDFs are full quality and free to keep or print anywhere. The terminal prints a short summary: page count, hidden people, left-out photo links, and the decisions to make before approving.

`work/` holds the temporary copy of your tree. Delete the whole folder when you are done; nothing outside it changes.

## Choosing what the book covers

- `--focus @F1@` builds the book around one couple from the GEDCOM. The book is numbered from one of that couple's own children, so both partners' ancestor lines appear. A couple with no child in the tree is refused; choose one partner with `--focus @I3@` instead.
- `--generations N` keeps N generations, counting the focus as 1, and leaves older ancestors out.
- For an engine workspace, `--focus` and `--generations` are refused in this version. Export the workspace with `export gedcom` to choose them. `--title` and `--language` work for every input.
- `--language` picks Czech, French or English for headings and labels. `--edition personal` keeps reader-specific wording (see [book export](book-export.md)).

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

This engine version prints one chapter and does not print pictures yet. A package with more than one chapter is refused with that reason, and accepted pictures are listed in the report as not printed. Chapters will print in the order listed. Each chapter names the family it is about. A picture is shown with a person (`person`), in a chapter (`illustrations`), or wherever the GEDCOM already links it. Every file in the ZIP must be the GEDCOM, `publication.json`, a chapter, or a picture used one of those ways; anything else stops the check with the file's name. A picture without `"rights": "permitted"` waits for your decision and never prints until you confirm it.

The full rules, including every check and its message, are in the [guided publishing spec](superpowers/specs/2026-12-19-guided-publishing-design.md). A synthetic example lives in `tests/fixtures/publication/ashwell/`.
