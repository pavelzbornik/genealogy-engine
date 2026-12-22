# Finding the entry: districts, indexes and Kurrent

## Was this scan already read?

Before you download one scan, run `python -I -X utf8 -m engine report volume <volume_id> --scan <n>`. `scan_check.already_read` is true when a record, a log entry or a working file under `pracovni/` already covers the scan, so read those instead of fetching it again. Read the entries in `log_to_check` yourself: they name the volume only in their text, and their scan number may belong to another volume. This saves the daily limits at MZA, ZA Opava and FamilySearch.

## Which archive holds the registers

The regions of 1960–2000 decide which archive holds the registers, not today's regions: the Semily and Havlíčkův Brod districts are in Zámrsk (ARON), Pelhřimov in Třeboň, Prostějov at MZA Brno and Vsetín at ZA Opava. When a village is missing from a portal, check its district before you record the book as not online.

## PM Genealogie surname index

[pmgenealogie.cz](https://pmgenealogie.cz/seznammatrik) is a volunteer index of about 1.1 million birth, marriage and death entries from about 1,080 books, two thirds of them from MZA Brno, plus SOA Praha, Zámrsk ("SOA HK") and ZA Opava ("ZAO"). A hit gives the shelfmark and page or folio, so ask it before you spend MZA's daily scan limit. Check first that `seznammatrik` lists the book. If it does not, an empty result says nothing. Query one family and village at a time through the brake (`vendor/engine/engine/adapters/common/brake.py`, or `tools/brake.py` in an older workspace), never whole books: `python3 -I vendor/engine/engine/adapters/common/brake.py curl -sS -G 'https://pmgenealogie.cz/Birth' --data-urlencode 'SearchString=Novotn_' --data-urlencode 'SearchString3=Babice' --data-urlencode 'SearchString4=1790' --data-urlencode 'SearchString5=1800'` (`Birth`, `Death` or `Marriage`; `SearchString` surname, `2` given name, `3` place, `4` and `5` year range; `_` matches one letter, `%` any run, diacritics don't matter). A hit is a lead: read the entry on the scan before you mark it `doc`. Log an empty result as `limited`, never `not_found`.

## National Library newspapers and books (Kramerius)

Search the page text with `kramerius.py 'text_ocr:"Jan Novák" AND datum_begin:[1860 TO 1920]' [rows] [--public-only]` (public search on `kramerius5.nkp.cz`, 1 request per 10 s). Take page images only from works marked `public`. A work marked `private` gives you the snippet only.

Signed-in reading on `ndk.cz` and `digitalniknihovna.cz` is manual only (`engine access status ndk`): no scripts, no `trawl`, no automated browser. The [terms](https://ndk.cz/assets/pages/terms_of_use.html) forbid machine extraction and downloading of works out of commerce (DNNT), and the library blocks the reader's account for it. Give the user the title, date and page, and ask for the citation or a transcript.

## Indexes and Kurrent

Ornate initials in 17th- and 18th-century indexes file names under unexpected letters. Š is written "St" or "Sſt" (Sſtiepanek = Štěpánek), W stands for V and O (Wawra, Wotawa), and C, G and K swap. In Kurrent the long ſ looks like f, e like n, a capital W like St or B, and a final -ek like -er. Before you log "not under this letter", read the other letters the clerk may have used, and compare an uncertain letter with a certain one by the same hand. German entries drop the -ová ending (Maria Novak = Marie Nováková). Verify every index entry, especially lines added later, in the register itself.
