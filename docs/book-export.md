# Genealogy books

The exporter builds the book from synchronized stories, records, people, surname statistics and local media. It writes HTML alongside each PDF. WeasyPrint renders the PDF. Keep the HTML and thumbnails private because the HTML can contain local paths.

```sh
python -m engine --root ./tree export book --scope family -o family.pdf
python -m engine --root ./tree export book --scope lineage --target kovar --edition personal -o lineage.pdf
python -m engine --root ./tree export book --scope surname --target kovar -o surname.pdf
```

The website's lineage downloads follow both parents of the configured anchor. The register starts its ancestor numbers at 1 for that anchor and follows the recorded links to each parent. It includes the partners and children of these ancestors under a P number when they have no ancestor number of their own. A person with several pedigree positions has one full entry listing their other numbers. The personal edition highlights the direct line in place. Both editions link children to their parents in the register.

Use `--scope surname` for a register of people with the selected surname or one of its configured spellings. A lineage slug such as `kovar` prints the configured family name on the cover. A literal surname such as `Kovář` keeps its spelling. Both editions use descendant numbering and separate unlinked namesakes. Lineages without a known pedigree anchor retain surname selection. The source register also includes eligible records cited in the printed stories.

Printers take the cover and the interior as separate files. Add `--cover omit` for the interior alone and `--cover only` for the cover page alone. The default keeps the cover as the first page.

The general edition is the default. Write the shared story in a neutral voice. Use the optional Markdown front matter field `personal_lead` for a reader-specific introduction. An existing website story can keep its introduction and supply `book_lead` for the general edition. Personal editions use the website wording when no personal introduction is supplied.

Both editions filter living people from the register and check story text against known living-only names and links. Review unlinked prose, photographs, scans and captions before sharing. A first name alone can refer to several people. The exporter cannot reliably identify every reference to the reader.

A person whose canonical record has a `privacy` value other than `default` is withheld the same way, whether or not the living rule counts them as living. The GEDCOM importer sets `privacy: restricted` for an individual `RESN privacy` or `RESN confidential`. The book prints no name, dates, estimated birth window, place or occupation for them. Charts and continuation headings label them "Protected person" or "private". A source record linked to a restricted person stays out even when it also names permitted relatives. Branch descriptions that name a withheld person are dropped. A lineage anchored on a restricted person is left out, unless a published ancestor carries the lineage's exact name. Its branches go with it, and so do its stories, whether front matter, a branch or the file path ties them to it. The front matter says such people were omitted. The export result gives their number as `restricted` and adds a line to `privacy_warnings`.

### Records that involve living people

A record that is about a living person stays out of every book, in both editions and both renditions, whatever `living_policy.show_on_web` says. Its title, date, volume, link, scan and summary are left out, and so is its year in the span on the cover. The source numbers close up. A record that only mentions living people stays in the source register with its title, date and volume. Its scan, its summary and the link to the archive page are left out, because all three can show the person's name.

The person's role and the kind of record decide which case it is.

| Kind of record | About the person | Only mentions the person |
| --- | --- | --- |
| Birth, baptism, legitimation | principal, child | father, mother, spouse |
| Marriage, banns, divorce | groom, bride, spouse, principal | father, mother, child |
| Death, burial, succession, gravestone | principal of the death, burial or succession | everyone else, also an heir or a grandchild whose birth cites the record |
| Census, residence | household head, principal | resident, child, spouse |
| Every other kind | principal, resident, household head, spouse, child | father, mother |

A godparent, witness, midwife, heir or person entered as `mentioned` is only mentioned in every kind. If a person has several roles in a record, any role that makes them the subject decides. When the part is unclear, the person counts as the subject. That is the case for an unknown role, for a link made by hand (`person link-record`, except to a record of a death), and for a census that is cited for a person's birth without saying who they are in the household. An act can carry more than its own event, such as a marriage or divorce written in the margin of a birth act. When the act's own accepted event is clear, the people of its other events are only mentioned: a birth or baptism with its child, a marriage with both partners, and any record of a death. So the birth act of a dead man stays as a source although the margin names his living widow. The strict side holds when the act's own event is missing, disputed or incomplete, and for a second marriage noted on a marriage act, which looks like the act itself.

A parent or couple link that cites a record, without an event of the person, says less. On a birth its child is the subject, and on a marriage the couple. The parents on a birth or marriage, the child on a census and everyone on a record of a death are only mentioned. In all other cases the part is unclear, because the same link fits a child's own marriage and the marriage of the parents.

The rule ignores the officiant. Officials without dates count as living, and a register entry should not lose its scan because of the priest. An undated official's name is still a living person's name, so a summary or title that has it in full stays blank. A doctor or registrar entered as a witness does count.

Details of a reduced record:

- The date and volume stay only when the record is about a dead person in the tree. Otherwise the date could be the birthday of someone living who is not in the tree, so the date, the volume and a title with a number in it are left out.
- A title that names the living person is left blank.
- Another record with exactly the same link loses that link too, and a story prints the link's label without the address. A place map that is the scan of such a record is not drawn.

`privacy.living_records` in the export result lists what happened to the records of that book, by ID: `left_out`, `reduced`, `link_dropped` (the same page) or `kept` (your choice), with the reason and the IDs of the living people. It is for the owner. Don't pass it on with the book.

To print such a record all the same, set `book.records.<record ID>.publication` to `both`, `general` or `personal`. This restores the scan, summary, date and link in the editions named. A shared rendition still leaves out a record that is about a living person. It accepts your choice for a record that only mentions one. The books on the website are proof renditions, so there your explicit choice also restores a record about a living person, with its scan and link, for everyone who can open the site. `privacy.living_records` marks such a record with `"overrides": "left_out"`, and the publisher prints a line that names it. `web` and `private` keep a record out as before, and a record linked to a restricted person stays out whatever you choose.

No check can judge what a scan shows, a copy of a scan under another name, a link to the same page with a different address, a first name or nickname in a title, or what a story says. A living person who is not linked to the record, or not in the tree, is unknown to the exporter. Read the stories and look at the pictures before you share a book.

### Restricted events

The importer cannot store a restriction on a single event or family. It leaves such events out, records their kind on each person concerned as `restricted_events` (for example `["birth"]`, with no date, place or text), and reports each one under `privacy_warnings`, naming the GEDCOM id and tag only. The book treats a restricted kind as unknown for that person, so no estimated year or era stands in for it. `RESN locked` guards against editing, not publication, so it is reported and imported without a restriction. Lineages seeded at import skip restricted ancestors, because a lineage takes its name from its anchor's surname.

A baptism can reveal a restricted birth. A burial or succession can reveal a restricted death. The book leaves out the corresponding evidence, including sources cited only for parentage, links to the same archive page and maps drawn from the scan. A parent's own birth restriction does not hide a birth they witnessed. An occupation or address known only from the withheld evidence stays out. A separate permitted source can support that fact.

## Archival plates

A plate shows a record's scan with its title, summary and source. When the record has them, the plate also shows:

- **The entry.** Each box set with `record boxes` gets a thin outline. A box that covers 85% or more of the picture gets none, because it would only frame it.
- **The text.** The stored translation stands under the summary. Without one, the original transcription stands there. A long text may run on to the next page.

The text is left out when the record is linked to a living or restricted person or to someone with a restricted event, or when the text itself names a living or restricted person. Someone who is in the record only as its officiant doesn't count as linked, because officials without dates count as living and are on most registers. Their full name in the text still removes it. The export result lists those records in `privacy.plates_without_text`. The check finds full names as the tree stores them, so read the plates before sharing: it can miss a nickname, an inflected name or a first name alone.

## Proof and shared renditions

`--rendition proof` (the default) is the author's private review. It labels withheld slots, counts withheld descendants and notes that restricted people were omitted, so the author can see what is missing.

`--rendition shared` is the file for other readers. Withheld people leave an empty slot that looks like an unknown one, with no label, count or note. The ancestors of a restricted person are left out too, because a known grandparent above an empty slot shows that it hides someone. The ancestors of a living person stay. A lineage whose anchor is not published is left out with its stories. Surname statistics in a shared file count only the people it prints.

Before writing a shared file, the exporter checks the generated HTML. It refuses when a withheld person's name (one no published person shares), anchor or a proof-only label appears. It also refuses when a record that is about a living person is listed or appears with its title and exact date, or when the scan, the summary or the link of any record that involves a living person appears. Quotes in stories are not refused. A refused export writes no HTML or PDF, prints the reasons by GEDCOM id and exits with status 2. In Python it raises `SharedEditionBlocked`. The check covers what the engine generates. It cannot tell whether free text, a scan or an image is safe, so the result lists those under `needs_owner_review`.

The export result carries a `privacy` block (`version`, `rendition`, `restricted`, `left_out_ancestors`, `restricted_events`, `living_records`, `plates_without_text`, `clearance`, `needs_owner_review`). `engine/core/publication_privacy.py` holds the same rules for other renderers: `is_restricted`, `is_withheld`, `restricted_events`, `living_record_rules`, `officiant_links`, `clearance_problems` and `record_problems`. `WithheldNames` in the same module looks for names in many short texts and serves the GEDCOM export.

## Shared story metadata

Keep each account in its website Markdown file. These optional single-line fields associate it with the genealogy even if the filename changes.

```markdown
---
id: mill-history
type: family_history
lineage: millers
voice: neutral
order: 10
publication: both
title: At the mill
---

## The village

<!-- map: pl_hill -->

<!-- personal: Your ancestors worked here. -->
The family worked here.
```

Headings need no blank line around them. Every heading level and the underlined `===`/`---` form start a section, and a leading `# Title` gives a story without a `title` field its title. Fenced code blocks stay as written.

The website and general book use the visible paragraph. The personal book uses the comment immediately above it instead. Keep each variant to one paragraph. Wrap website navigation in the visible text with `<!-- web -->` and `<!-- /web -->` to omit it from both books. Keep comments separate, since the website parser does not support nested comments. Set `voice: neutral` to skip legacy wording adjustments. The map marker follows the heading above it. For opening maps, use `places: pl_hill, pl_river` instead. Use `book_title` for a shorter heading in print.

In the existing lineage entry, set `main_story` to the history ID. An optional `origin` accepts `place_id`, `places`, `title`, `description`, `direct_title`, `branch` (ID) and `story` (ID). Describe uncertainty in the evidence. The exporter uses the anchor person's Kekulé number when available and includes lineage `forms` in surname matching.

Use `branch_history` with a `branch` ID, or `side_story` with a `parent_story` ID in the same lineage. A side story inherits the parent branch. Set `story_key` to the website link suffix, such as `millers/river`. Other supported types are `biography`, `research_note` and `historical_context`. Lower order numbers come first within a group, after the origin and main history.

Publication controls book inclusion only. Use `both` (default), `general`, `personal`, or `web` or `private` to omit from both editions. Apply the same rule to a record with `book.records.<record ID>.publication` in project settings. A record left out this way also leaves the span of years on the cover, and later source numbers move up. For a record that involves a living person, see [the rules above](#records-that-involve-living-people). `export book` reads these settings from the synchronized database. It syncs first, and with `--no-sync` it refuses when `project.json` has changed since the last sync. Website access is managed separately.

### Maintaining a workspace

Use `registry list branches`, `registry show branches ID`, `registry upsert branches ID JSON` and `registry remove branches ID --reason TEXT`. Writes accept `--dry-run`. Set `extra.book_title` for a print label. Use `direct`, `collateral`, `probable`, `unlinked` or `by_marriage`. Marriage connections remain in the tree and are omitted from the surname chapter list.

Run `book migrate plan.json --dry-run` before applying the same command without the flag. The JSON object accepts three optional keys.

* `lineages` maps existing slugs to `main_story` and `origin` updates. Use null to clear either field.
* `stories` maps existing canonical paths to objects with the full new Markdown `body` and an `expected_sha256` of the current UTF-8 text with LF endings and no BOM. Remove fields by leaving them out of the revised Markdown.
* `book` accepts `primary_lineage` and `records`. Set a record's options to null to remove its override.

The command checks the proposed catalogue before writing. Each file is replaced separately. Run it in a clean checkout and inspect the diff before committing.

## Side stories

Link a companion article from the main family history to include it after the history and its pedigree. For example, a link to `/recits/kovar/moulin/` in `data/stories/kovar.md` points to `data/stories/kovar/moulin.md`. The book prints the page number beside the link and gives the article a separate heading and bookmark. The same convention works with `/stories/` and `/pribehy/`.

The exporter keeps configured branch stories and the selected origin story in their usual positions. Research lists remain in the text and do not supply pull quotes.

## Reading the printed register

Read an ancestor tree from left to right. The middle column shows the person's parents and the last column shows each parent's parents. A cross on a fork marks a recorded union. Siblings can share a fork leading to a common parent. Larger groups and relatives with different parent links have labelled rows below the tree.

In a descendant tree, start with the founder. Follow the arrows to children and then grandchildren. When several siblings continue together, the heading names their shared parent or parents. A vertical line joins the siblings and each row follows one sibling's children to the right. Two entries with the same name keep separate numbers.

A compact line with two groups of children by different recorded parents can run down the page. Follow each fork to the children of that pair. The headings can name a deceased, publishable parent outside the surname selection without adding a biography or including that parent's other relatives. Only accepted parent links count. If the diagram would be too tall, the book uses the horizontal trees and repeats the parent where a family spans sheets.

Ancestor trees label each person's generation with G. Family and anchored lineage registers count back from the starting person (G1) to parents (G2) and grandparents (G3). Children of the starting person in a lineage book are G0. Descendant trees label each row or column with its generation, counting forward from each founder (1) to children (2) and grandchildren (3). Use the full person number to distinguish people in the same generation. Repeated names link to the biography. They show known years and omit the lower bound of a calculated birth range.

Follow the line in the right margin from a grandparent or grandchild to the same person at the start of another tree. Up to five overlapping arrows use different colours and stroke patterns so they also work in grayscale. A page reference takes over when a branch continues on another page or the margin is full. Use the person number in the source key to find the corresponding records. The story, name index and place index still point to the full biography.

General and personal print PDFs use the same layout for family, lineage, surname and branch books. The latter two keep their descendant numbers and separate registers. Standalone HTML keeps the two-column family register and the generation bands in lineage registers. Mobile books use a single column.

The same ancestor numbers appear in the fan, pedigree charts, story diagrams and cross-references. Czech uses K, French uses Sosa and English uses Ahnentafel. The first column gives the prefix and number. Parents and grandparents show just the number. Descendant numbering is unchanged. Life dates next to a name anywhere in the book use recorded years. The exporter still uses calculated ranges for sorting and broad time periods.

For accurate page breaks, export directly to PDF. The exporter measures rows with WeasyPrint through its Python package or uvx. Standalone HTML and installations with only the WeasyPrint executable use estimated heights. If an individual family diagram cannot fit a page, the book uses the flowing text register so that long biographies can continue on the next page.

## Family branches page

A lineage or surname book has a "Family branches" page in its overview when the lineage has branches to show. A family book has the page for its primary lineage. It holds the [branch tree](couple-chart.md#branch-tree), a table of the coloured branches with years, number of people and page references, and the families without a proven link. Names stand beside the dots as on the [A4 chart](couple-chart.md#branch-tree). The main line gets space first. On a crowded tree its birth years can sit below the names. A reference leads to the branch's chapter, or to its founder in the register when there is no chapter. The page takes the place of the timeline of lines. A lineage too small for the page keeps the timeline, and branch books do not have the page.

A "Who is who" list follows the page. It gives every parent with their children in the order they stand on the tree, including the families without a proven link, and links to the people who have an entry in the book.

Every edition and rendition leaves out withheld people and their descendants, in the drawing and in the counts, and the page says so. The total can therefore be lower than on the website. A shared rendition has no page for a lineage whose anchor person is withheld. The general edition writes "Main line" where the personal one writes "Direct line".

## Reference pages

The print edition fits up to two four-generation continuation charts on a page. A chart moves to the next page if it needs more room. Each printed tree register begins on a new page. The source register orders dated entries by the date shown and keeps undated entries at the end.

Unknown people retain their numbers in the ancestor register. The person index omits unnamed entries. When using the WeasyPrint Python package or uvx, the PDF exporter resolves the place index after pagination and links to the first six distinct pages for each place. Standalone HTML and the executable-only fallback list individual references because the exporter cannot inspect their page numbers.

## Family diagrams in stories

Link people in the website story to show their relationships in the book. When a parent and child appear within four paragraphs, the exporter can insert a small diagram linking back to the register. Both people must appear in that edition's register and have a recorded parent-child relationship. The diagram shows up to three children mentioned nearby, so it can omit siblings.

Long stories can show several generations. The exporter favors sibling groups, spaces diagrams at least three prose paragraphs apart within a story and shows each parent once per chapter.

French stories use `/personne/` and `/parent/` links for people and `/acte/` for archival citations. Use the same identifier as the website, which falls back to the person ID when there is no slug.

## Legacy editorial settings

Define branches in the workspace's `data/branches.json` so the website and the book share them. Each entry has a stable ID, a lineage slug, a branch slug, a name and a list of founding person IDs. Use `relation_type` to distinguish a direct line (`direct`), a collateral branch (`bocni`), a probable connection (`prob`) or an unconfirmed connection (`none`). The exporter follows the founders' recorded descendants. A book title override only changes the label. The [branch rules](workspaces.md#family-branches) say which of these fields the engine now works out from the tree.

The book skips empty surname profiles. A short origin note can share a page with the map or the story. When the timeline has one or two lines, it follows the opening map on the same page if space permits. Each line spans the recorded births and deaths of the people shown. The people and place indexes each start on a new page and have separate contents links. Empty indexes are omitted.

Put these settings under `book` in the workspace project configuration or pass a private JSON file with `--editorial`. A file replaces matching top-level book settings for that run. It leaves the website and source files unchanged.

```json
{
  "primary_lineage": "kovar",
  "branch_titles": {"kovar/roots": "Horní Ves · probable connection"},
  "story_titles": {"data/pribehy/kovar/roots.md": "The mill at Horní Ves"},
  "omit_stories": ["data/pribehy/kovar/in-laws.md"],
  "omit_records": ["survey_1890"],
  "shared_replacements": {"see the website": "see the register"},
  "origins": {
    "kovar": {
      "direct_title": "The direct line from Dolní Lhota",
      "place_id": "PL1",
      "title": "Horní Ves",
      "intro": "The parish register first mentions the household in 1742.",
      "story": "data/pribehy/kovar/roots.md",
      "branch": "kovar/roots",
      "places": ["PL2", "PL3"]
    }
  },
  "stories": {
    "data/pribeh.md": {
      "general_lead": "The family lived in the valley for four generations.",
      "personal_lead": "Your family lived in the valley for four generations.",
      "general_headings": {"Your grandparents": "The next generation"},
      "personal_headings": {"The next generation": "Your grandparents"}
    }
  },
  "maps": {
    "data/pribeh.md": {"PL2": "The mill"},
    "data/pribehy/kovar/roots.md": ["PL3"]
  },
  "replacements": {"our family line": "this family line"}
}
```

Use a lineage slug for each origin. The branch ID selects the first chapter of a lineage book. The story path selects the first story within its chapter. The register keeps its original numbering. Choose origins from evidence and state any uncertain connections in the introduction. For older prose, general-edition replacements match literal text. Keep them specific enough to preserve historical namesakes.

`primary_lineage` assigns the main website story to a lineage. Its `direct_title` labels that story in the family book and the opening story chapter in the lineage book. In general lineage, surname and branch books, the register keeps people with their descendants. These editions omit direct-line highlighting and remove standard relationship labels after a middle dot in branch headings. For example, `Hill Farm · probable link` appears as `Hill Farm`. Keep evidence for uncertain connections in the story.

Personal lineage books highlight the direct line in the family trees. The direct line follows the site's `surname_line` list of person slugs, falling back to the paternal chain through the lineage's Kekulé number. The family fan shows five generations, with links to the register for deceased ancestors. Pedigree sheets cover four generations each.

Surname books and lineages without an anchor match complete current or birth surnames, ignoring accents and case. Set `names` in the surname data to include historical spellings. Without it the exporter uses the names in the statistics, then the lineage root's surname. The family book still covers all ancestor lines.

Key branch titles by branch ID and story titles by path. Both editions apply `shared_replacements` to story prose. Omit a story by path and a source by record ID. These settings leave the tree intact. Check cross-references in the remaining prose when omitting material.

A map entry can list place IDs for the start of a story or pair them with exact second-level headings. If a heading is missing, its map appears at the start of the story. The exporter uses the first available local map crop and its caption from the place record. An origin map takes precedence over a later appearance of the same map.

Regional diagrams prioritize configured places and then frequent birth and death locations. A dotted line joins the two recorded endpoints of one person's life. Intermediate stops are unknown. National maps use the website's regional boundaries. Czech decade bars group residents by birth decade at the stated reference date. French bars show published births.

The website and books share [surname statistics](surnames.md) across editions. French figures compare eligible births in the connected tree with INSEE totals. Czech figures compare people presumed alive in 2017 throughout the database with the ministry’s January resident count. These aggregate counts can include living people. Their names and individual details stay out of the book.

Add `--basemap` to embed Esri World Topographic Map backgrounds. On a cache miss the exporter sends the map bounds to Esri. These can reveal a small locality. Names, pins and routes stay local. The exporter caches each JPEG in `.book_thumbs` beside the HTML. A failed download stops the export. Omit the flag for offline diagrams.

## Reading pages in print

Family and lineage covers use a decorative fan. The fan inside the book still shows the recorded ancestry. Set `"cover_style": "archive"` in `book` or the editorial JSON to use the archival cover. Maps label the places directly when the names fit. Crowded maps use the numbered key. The rectangle on a historical map marks the enlarged centre of the sheet. It makes no claim about a particular house.

The portrait before the register follows one child and both recorded parents, with links to their entries. It requires two documented parents with at least one source between them. The child must be documented or identified by a family account, which the page labels. A line to a child indicates parentage. The exporter only draws older generations where it has documented names in this volume.

The closing invites relatives to answer up to three questions. Add `"full_research": true` to an editorial file for an additional print copy with the full public question list. Mobile editions keep that list. These choices leave the research database untouched.

Only open questions marked public with a public title qualify. Every linked person must be eligible to appear in the book. These rules also apply to short mentions in the closing. The list can include the public remaining work. Private titles, next steps and replies stay in the workspace.

To choose the household, supply the child's person ID. The following example also supplies text for one parent, a recollection, a record ID and one question.

```json
{
  "family_sheet": {
    "child": "I4",
    "paragraphs": {"I8": "Tom grew up in East Mere."},
    "record": "mill_register",
    "note": "The family remembers a mill ledger. Its whereabouts are unknown."
  },
  "memory_questions": [{"person": "I8", "text": "What do you remember about the mill?"}],
  "memory_record": "mill_photo"
}
```

These settings take plain text. Review it for publication in every edition that uses the file. The images must be local crops of eligible sources linked to the featured people. An empty record ID suppresses that image. Edit the values to revise a page or remove the keys to return to automatic selection.

The export result and download catalogue report `proof_checks`. The `research_language` count flags paragraphs with possible internal terms. When PyMuPDF is installed, `references` compares printed contents and index numbers with their destinations in the final PDF. It reports counts for checked, missing and incorrect numbers. A status of `unavailable` means the inspection could not run. HTML alone returns `not_rendered`. Review the proof before printing.

## Reader guide and glossary

The guide follows the contents. Its three-generation example uses anonymous positions. Family books trace ancestors using Kekulé, Sosa or Ahnentafel numbers. Surname and branch books trace descendants with d’Aboville numbers. Each descendant section gets a letter in register order (A through Z, then AA, AB and so on). A1 and A2 start separate trees. A1.2 is the second listed child of A1. References are unique within the edition and can change when the register changes. The symbol key reflects the entries in the edition.

The alphabetical glossary comes before the indexes. Page links lead to the relevant register, chapter or reference section. The exporter selects definitions by section and looks for archival terms and occupations in the included stories, register details and source titles.

The book and the website helper `glossaryFor(project)` share Czech, French and English definitions in `engine/ontology/glossary.json`. To add a local term, edit the `site.glossary` object in `project.json` and sync the workspace. Each key is a term and its value is a public plain-text definition. For example, an English project might add `"Wheelwright": "A craftsperson who made and repaired wooden wheels."` Edit or remove that key to change or withdraw the definition. The book matches whole words without regard to case. Include the spelling used in the story. Keep personal details out of definitions.

## Website downloads

The SSR book page offers one volume for the whole family and one for each configured lineage. The family link opens that lineage directly. Both editions omit living people from the registers and exclude private record scans. A workspace that explicitly enables `living_policy.show_on_web` also gets the personal edition. The personal edition changes the narrative perspective and highlights the direct line. It does not grant access to restricted material.

Under the book of a lineage the page offers its [branch tree](couple-chart.md#branch-tree) as a wall poster in A3, A2, A1 and A0, with an A4 list of who is who. General posters leave out living people and their descendants. With `living_policy.show_on_web` on, a switch also offers posters that name living people. A size on which the names do not fit is not offered, and a lineage that cannot be drawn has no poster. The publisher prints a line for each poster that it leaves out because it would show a withheld name.

After syncing the workspace, run this from the engine checkout with the workspace directory as the argument.

```sh
uv run --script engine/web/scripts/publish-books.py /path/to/workspace --jobs 2
```

The command uses the synchronized database. It produces the books and posters as PDFs with JPEG previews in the workspace work directory under `books/`. Run it again after sync or schedule it on a timer. It skips unchanged input. Use `--force` after replacing scans, changing fonts or updating the renderer. Keep the whole directory outside the web root and version control. Review stories and images before enabling downloads for an audience. Anyone with site access can save a copy.

**Upgrading a download library.** Update the publisher and website together. The website now requires a version 2 privacy guard. Version 1 cannot establish which questions or evidence an earlier book printed, even if the current database has none. Until you run the command above, the website hides the entire old set, including posters and previews. The publisher builds a fresh set without reusing its PDFs. No workspace data migration is needed.

After the build, check the catalog, a PDF and its preview. If the build fails, correct the reported problem and run the command again. Keep downloads disabled if you revert the software. An older reader rejects version 2 but can serve a version 1 catalog without the new checks. Never change the version number by hand or restore an unverified catalog.

Each job prints both editions of one volume, because they share most of their pages. `--jobs 2` needs about 2 GB of memory for books of 200 pages.

When something changed, the publisher works every volume out again from the current data, up to its finished HTML. It prints the volumes whose HTML or pictures differ and takes the others over from the set online. Posters are compared by what they are drawn from. Any of the following forces a full reprint.

- The previous set fails the permission checks below.
- A person or record that the previous build knew was removed, merged away, or got another living state, privacy mark or restricted event.
- `living_policy` changed in any way.
- The engine's code, a Python package, a text library or a font changed, or the system can't tell (it needs Linux and `fc-list`).
- You passed `--force`.

New people and records do not have this effect. They change a volume only through its text. The file `reuse.json` in the folder of a set holds the marks that this check compares, as salted checksums without names or IDs. Keep it with the rest of the folder, outside the web root.

The publisher lays a volume out in parts that start on a new page. The result is the same file that one WeasyPrint run would give. `engine/core/book_layout.py` also skips some of WeasyPrint's repeated work, for the one release named there. With another release it leaves that out and only takes longer. When you update WeasyPrint, compare a library printed by both releases before you change the number.

For basemaps the publisher requests the map bounds from ArcGIS. It draws names and pins locally. It keeps the maps that the current set uses in `books/maps`.

If a sync is pending or failed, the publisher refuses to reuse or build books, even with `--force`. It checks the live database before reuse and the snapshot before rendering. [Finish or repair the sync](database-rebuild.md) before trying again.

After all volumes finish, the publisher takes SQLite's writer lock while it checks the live sync status and privacy guard and switches the catalog. It needs write access to the database for the lock but changes no data. If the database stays busy, wait for the other writer to finish and retry. A failed build leaves the previous catalog in place. Readers can use it only after sync succeeds and while its own guard passes.

After a sync a download can be out of date. SSR checks the catalog guard against the current database on each request. Any of these changes makes all book links return 404 immediately.

- A person who could appear in the set becomes living or restricted, gets another restricted event, or is removed.
- A person was merged or renamed and the old ID leads to a withheld person, nowhere, a cycle or several people. Undoing a merge checks the restored person too.
- An eligible question disappears, loses permission, changes its public title or remaining work, or gains a link to a missing or withheld person.
- A record becomes private, disappears or gains a link to restricted evidence. Removing a printed scan or map, or marking it as restricted evidence, also hides the set.
- A restricted record now points to a page linked from the book, even if the link appeared only in a story.
- An event supplying an address or occupation disappears, loses those facts or depends solely on restricted evidence.
- A living or restricted person is added to a printed scan, or a restricted one to a cited record.
- A living person becomes restricted or is removed from the tree, even one the books do not name.
- A living person gets another restricted event. A poster can print a birth year.
- `living_policy` changes, including switching the personal edition off or tightening any `living_policy.sensitive_organizations` category to `"hide"`. Relaxing a category from missing or `"hide"` to `"show"` keeps existing PDFs online because books omit living people.
- The guard is missing, damaged or has an unsupported version.

The guard records eligible question IDs and a checksum of each question's public wording. Closing a question alone leaves the existing set available while its permission and wording hold. New books omit closed questions. The checks cover the whole library, so a change can hide volumes that never printed that question.

Run one publication per workspace at a time. The guard sees these markers only. A detail deleted from a story, note or record text stays in the old PDF until the next successful build. To withdraw the library at once, remove `books/catalog.json` and disable any timer. Already downloaded PDFs remain with their readers.

Links from the last 20 sets lead to the same volume or poster of the current set. They never open an old file.

## Netlify deployments

Static sites cannot check the current database on each request. When permission changes, take affected copies offline and rebuild and redeploy the site, including its search index and downloads. Syncing or rebuilding the SSR library alone leaves the deployed files unchanged.

Before deploying an invite-only site, check each item on the draft. Get the owner's approval before uploading a draft or publishing it.

- [ ] Open every listed PDF and poster with an invite and check the previews.
- [ ] Compare the old addresses with the generated `_redirects` file. Try a former person address in each language and a download and preview from an earlier set. Check the family and edition. Check that no address identifies a living or restricted person.
- [ ] Run the refusal test without an invite or saved cookies. The homepage, person pages, old addresses, PDFs and previews must all return the invite login with HTTP 401. Check that no page or file gets through.
- [ ] Confirm the owner approved this deployment.

The static build sends former IDs and page names in `legacy_ids` straight to the person's current page. These former addresses work with both the ancestor and relative prefixes in English, Czech and French. The current page name works only under its current prefix. The build skips ambiguous addresses, missing pages, living people and people with restrictions.

The invite-only deploy adds old book links when it copies the downloads. It matches the family and edition, and for a poster the size, in the local library catalog and the last 20 production sets. Keep `netlify-book-links.json` in the workspace work directory when moving deployments to another machine. The file records volume and poster numbers, families, editions and sizes. Check older hand-written links separately if neither source records their set.

Run `python -I -X utf8 vendor/engine/cli.py deploy netlify` from the workspace. Add `--draft` to check a preview. Both commands rebuild every volume when `site.auth_mode` is `netlify-invites`, even if the previous books are current. Install Node.js, npm, uv and the WeasyPrint system libraries first. Allow space in the workspace work directory for the database, media, books and static site.

The command creates a fresh database and uses it for the PDFs and the website. It copies only the PDFs and previews in the catalog, posters included, into the download directory. It checks the draft homepage and every download and preview for the invite login response before publication. A failed build leaves the current site in place. The command removes its temporary files when it exits. The SSR catalog and its refresh schedule stay independent.

Netlify serves a snapshot until the next deployment. An older deployment URL keeps its original books and invite list. A manual `npm run build:static` produces the print view. Open sites use that build and refuse a bundle containing a books directory.
