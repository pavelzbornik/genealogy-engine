# Genealogy books

The exporter builds the book from synchronized stories, records, people, surname statistics and local media. It writes HTML alongside each PDF. WeasyPrint renders the PDF. Keep the HTML and thumbnails private because the HTML can contain local paths.

```sh
python -m engine --root ./tree export book --scope family --editorial ./book.json -o family.pdf
python -m engine --root ./tree export book --scope lineage --target kovar --edition personal --editorial ./book.json -o lineage.pdf
```

The general edition is the default. Write the shared story in a neutral voice. Use the optional Markdown front matter field `personal_lead` for a reader-specific introduction. An existing website story can keep its introduction and supply `book_lead` for the general edition. Personal editions use the website wording when no personal introduction is supplied.

Both editions filter living people from the register and check story text against known living-only names and links. Review unlinked prose, photographs, scans and captions before sharing. A first name alone can refer to several people. The exporter cannot reliably identify every reference to the reader.

## Side stories

Link a companion article from the main family history to include it after the history and its pedigree. For example, a link to `/recits/kovar/moulin/` in `data/stories/kovar.md` points to `data/stories/kovar/moulin.md`. The book prints the page number beside the link and gives the article a separate heading and bookmark. The same convention works with `/stories/` and `/pribehy/`.

The exporter keeps configured branch stories and the selected origin story in their usual positions. Research lists remain in the text and do not supply pull quotes.

## Family diagrams in stories

Link people in the website story to show their relationships in the book. When a parent and child appear within four paragraphs, the exporter can insert a small diagram linking back to the register. Both people must appear in that edition's register and have a recorded parent-child relationship. The diagram shows up to three children mentioned nearby, so it can omit siblings.

Long stories can show several generations. The exporter favors sibling groups, spaces diagrams at least three prose paragraphs apart within a story and shows each parent once per chapter.

French stories use `/personne/` and `/parent/` links for people and `/acte/` for archival citations. Use the same identifier as the website, which falls back to the person ID when there is no slug.

## Editorial settings

Define branches in the workspace's `data/branches.json` so the website and the book share them. Each entry has a stable ID, a lineage slug, a branch slug, a name and a list of founding person IDs. Use `relation_type` to distinguish a direct line (`direct`), a collateral branch (`bocni`), a probable connection (`prob`) or an unconfirmed connection (`none`). The exporter follows the founders' recorded descendants. A book title override only changes the label.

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

`primary_lineage` assigns the main website story to a lineage. Its `direct_title` labels that story in the family book and the direct chapter and register in the lineage book. The direct line follows the site's `surname_line` list of person slugs, falling back to the paternal chain through the lineage's Kekulé number. The family fan shows five generations, with links to the register for deceased ancestors. Pedigree sheets cover four generations each.

Lineage and surname books match complete current or birth surnames, ignoring accents and case. Set `names` in the surname data to include historical spellings. Without it the exporter uses the names in the statistics, then the lineage root's surname. The family book still covers all ancestor lines.

Key branch titles by branch ID and story titles by path. Both editions apply `shared_replacements` to story prose. Omit a story by path and a source by record ID. These settings leave the tree intact. Check cross-references in the remaining prose when omitting material.

A map entry can list place IDs for the start of a story or pair them with exact second-level headings. If a heading is missing, its map appears at the start of the story. The exporter uses the first available local map crop and its caption from the place record. An origin map takes precedence over a later appearance of the same map.

Regional diagrams prioritize configured places and then frequent birth and death locations. A dotted line joins the two recorded endpoints of one person's life. Intermediate stops are unknown. National maps use the website's regional boundaries. Czech decade bars group residents by birth decade at the stated reference date. French bars show published births.

Add `--basemap` to embed Esri World Topographic Map backgrounds. On a cache miss the exporter sends the map bounds to Esri. These can reveal a small locality. Names, pins and routes stay local. The exporter caches each JPEG in `.book_thumbs` beside the HTML. A failed download stops the export. Omit the flag for offline diagrams.
