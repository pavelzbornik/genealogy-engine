# Genealogy books

The exporter builds the book from synchronized stories, records, people, surname statistics and local media. It writes HTML alongside each PDF. WeasyPrint renders the PDF. Keep the HTML and thumbnails private because the HTML can contain local paths.

```sh
python -m engine --root ./tree export book --scope family --editorial ./book.json -o family.pdf
python -m engine --root ./tree export book --scope lineage --target kovar --edition personal --editorial ./book.json -o lineage.pdf
```

The general edition is the default. Write the shared story in a neutral voice. Use the optional Markdown front matter field `personal_lead` for a reader-specific introduction. An existing website story can keep its introduction and supply `book_lead` for the general edition. Personal editions use the website wording when no personal introduction is supplied.

Both editions filter living people from the register and check story text against known living-only names and links. Review unlinked prose, photographs, scans and captions before sharing. A first name alone can refer to several people. The exporter cannot reliably identify every reference to the reader.

## Editorial settings

Put these settings under `book` in the workspace project configuration or pass a private JSON file with `--editorial`. A file replaces matching top-level book settings for that run. It leaves the website and source files unchanged.

```json
{
  "origins": {
    "kovar": {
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

A map entry can list place IDs for the start of a story or pair them with exact second-level headings. If a heading is missing, its map appears at the start of the story. The exporter uses the first available local map crop and its caption from the place record. An origin map takes precedence over a later appearance of the same map.

Regional diagrams prioritize configured places and then frequent birth and death locations. A dotted line joins the two recorded endpoints of one person's life. Intermediate stops are unknown. National maps use the website's regional boundaries. Czech decade bars group residents by birth decade at the stated reference date. French bars show published births.
