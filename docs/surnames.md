# Surname origins and distribution

This guide covers the lineage surname section, French INSEE birth coverage, Czech resident counts, offline Italian surname lookup, and Czech lookup via Antonín Kotík's 1897 dictionary.

## Lineage surname commands

```bash
# Surname section of the lineage pages: names to look up, cited origin text, official counts
python -I -X utf8 -m engine --root ./my-family-tree surname show
python -I -X utf8 -m engine --root ./my-family-tree surname origin fontanel --text "A diminutive of *fontaine* …" --source "A. Dauzat, *Dictionnaire étymologique des noms de famille* (1951)"
python -I -X utf8 -m engine --root ./my-family-tree surname import fr-insee --dep noms2008dep.txt --nat noms2008nat.txt --dry-run
```

## Czech surname coverage (MV ČR)

The website shows the share of people in the connected tree whose recorded surname matches a published spelling, including accents. The PDF uses the people printed in its register. Both count each person once across all generations.

The ministry counted residents in January 2017. A separate comparison with that total appears only when there is evidence of residence in Czechia that month. It uses accepted residence events for the principal, resident or household head, dated to January 2017 or spanning the year. A birthplace alone cannot establish residency. This comparison measures documented coverage and may miss people who have no surviving residence record.

## French surname coverage (INSEE)

After a French INSEE import, each lineage page compares the published births with connected people in the synced tree. It uses the birth surname and the spellings in the imported counts. Sync after editing the tree and rebuild static sites to refresh the estimate. Reimport after changing lookup spellings.

The national estimate applies metropolitan French date rules to births with an unknown country and to French births with no known department. The card states how many it includes this way. Only known French departments receive regional counts. Known foreign births stay excluded.

The [INSEE scope](https://www.insee.fr/fr/statistiques/3536630) excludes metropolitan births before 1946 when the person died before 1972. The four overseas departments and Saint-Pierre-et-Miquelon start in 1900. Anonymous totals cannot identify individuals. A suppressed spelling prevents a comparison. When several spellings share a pooled count, the site shows only the national ratio because a departmental total may be incomplete.

## Italian surname lookup

Run `python -I -X utf8 -m engine surname lookup Fontello --source it` to check saved Italian pages. The command works offline and leaves the tree unchanged. Use `--directory PATH` or put UTF-8 HTML files in `genealogy-engine/it-surnames` under `XDG_DATA_HOME`, then `LOCALAPPDATA`, otherwise `~/.local/share`. An explicit `--directory` must exist. Either file is optional.

- Save the appropriate letter page from [Ganino](https://ganino.com/cognomi_italiani) as `cognomi_italiani_f.html` for F. The lookup compares whole headwords, ignoring case and normalizing curly apostrophes. Accents and spelling differences matter. A short excerpt may discuss several spellings. Read the source before assigning a meaning.
- Save the Italian-language surname page from [Antenati Italiani](https://www.antenati-italiani.org/it/cognomi) as `antenati-italiani-fontello.html` for Fontello. Use the lowercase name with spaces and straight apostrophes preserved. Keep the canonical link in the HTML. The table counts contributed events by municipality and period. Multiple events may concern one person. A shared surname alone establishes no family connection.
- The [Mappa dei Cognomi](https://www.mappadeicognomi.it/info.php) link opens a map based on 1990s telephone directories. Check it manually. Its municipal coverage cannot be compared to birth counts.

`not_loaded` means the file is absent. `no_exact_match` means the saved dictionary page contained no matching headword. `link_only` means the command generated a URL without visiting it. Cite checked results with `surname origin --source` and retain any existing national birth statistics.

## Czech surname lookup (Kotík 1897)

Build once from local OCR of Antonín Kotík, *Naše příjmení* (Prague, 1897):

```bash
python -I -X utf8 -m engine surname index-kotik /path/to/ocr
python -I -X utf8 -m engine surname lookup Rybníček
```

In one directory, save the DjVu XML file `naepijmenstudie00kotgoog_djvu.xml` as `book.xml` and the Czech National Library's Kramerius `TEXT_OCR` pages from volume `uuid:21318cf0-28b5-11dd-93aa-000d606f5dc6` as UTF-8 files named by printed page (`48.txt`, etc.). The XML repeats early pages and skips 48 through 89. Those 42 text files are required. Include the rest of pages 1 through 290 to match both transcriptions. The importer checks the XML digest because the scan numbering applies only to this copy.

`surname index-kotik DIRECTORY` rebuilds `~/.local/share/genealogy-engine/kotik-1897/book.sqlite`. The data directory follows `XDG_DATA_HOME` or `LOCALAPPDATA` when set. Both commands accept `--book PATH` for a separate database. Delete the generated file to remove the index.

No family records change. `surname lookup NAME` works offline and ignores case and diacritics. Results retain each spelling, printed page, chapter, original index line, and any matching excerpt:

- `gloss_candidate` is a possible explanation copied from OCR.
- `passage` locates the name in context.
- `index_only` has a page reference without a confirmed passage.
- `text_only` lists capitalized words in the book that could be the name when no indexed passage matches. An empty list means no match.
- `unparsed_index_lines` includes headers and other nonempty lines without a usable reference.

To save short excerpts for a lineage, run `surname import kotik --line rybnicek --dry-run`, then repeat without `--dry-run`. Repeat `--line` for several lineages. This uses the local index and the same optional `--book PATH`. The site reads saved evidence offline. Each Kotík citation links to the printed page in the Czech National Library. Only following the link opens the library. For other citations, use `[article title](https://example.org/article)` in `--source`. If the book cannot be read, the command reports failure and keeps the previous result. A first failed import records that the book was unavailable. Changing lookup names clears saved evidence. Use `surname clear-book rybnicek` to remove it independently.

Use `surname origin rybnicek --meaning "By a pond" --category "Residence" --text "A possible reference to a small pond." --source "Illustrative dictionary" --status possible` to supply a reading. Only set `--status reviewed` after checking the source. A changed excerpt flags a reviewed reading for another look. Wording edits keep an omitted heading, category, and status. Replacing the heading defaults to `possible`. Set an explicit status to acknowledge the new evidence, or use `--clear` to remove the editorial reading alone. Batch steps use `lines` for the book import, `line` for single edits, and `sources` for citations.

Review the wording before writing a family origin. The book can give several explanations for one spelling.
