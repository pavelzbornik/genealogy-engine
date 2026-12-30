# Finding the entry: districts, indexes and Kurrent

## Was this scan already read?

Before you download one scan, run `python -I -X utf8 -m engine report volume <volume_id> --scan <n>`. `scan_check.already_read` is true when a record, a log entry or a working file under `pracovni/` already covers the scan, so read those instead of fetching it again. Read the entries in `log_to_check` yourself: they name the volume only in their text, and their scan number may belong to another volume. This saves the daily limits at MZA, ZA Opava and FamilySearch.

## Which archive holds the registers

The regions of 1960–2000 decide which archive holds the registers, not today's regions: the Semily and Havlíčkův Brod districts are in Zámrsk (ARON), Pelhřimov in Třeboň, Prostějov at MZA Brno and Vsetín at ZA Opava. When a village is missing from a portal, check its district before you record the book as not online.

## matriky.online register list (each tool needs the user's yes)

[matriky.online](https://matriky.online/) lists about 108,000 registers from nine sources in one table: SOA Litoměřice, ZA Opava, Porta Fontium, SOA Praha, SOA Třeboň, Zámrsk, MZA Brno, AHMP and the Jewish registers of the National Archives. Use it when you don't know which archive or parish has the book, or when a portal's own search fails.

Its `robots.txt` bans AI agents by name. Tell the user that, and ask before you use each tool, as "Choosing an access layer" in `genealogy-core/trawl.md` says. Prefer the browser: open the site only while `engine page layers matriky.online --check browser` exits 0, and record the result with `--note browser`. Without a yes, give the user the link and ask them to paste the matching rows.

Open one filtered search per question, never a loop over result pages: `https://matriky.online/rejstrik?q=Lhota&rok_od=1780&rok_do=1800&has_n=1`. URL-encode the values. `q` takes a municipality, parish or shelfmark. `has_n`, `has_o` and `has_z` keep births, marriages and deaths. Add `archive=` to keep one archive: `litomerice`, `opava`, `plzen`, `praha_soa`, `trebon`, `zamrsk`, `brno`, `ahmp` or `nacr`. `puvodce=` with the exact parish name drops books of other parishes that only mention the village. The site scrambles the table text in the page source, so read the rows from a screenshot and don't try to decode the text.

A row is a lead. The list includes books that nobody has scanned, with the same "archive" link as the rest, and its shelfmark can differ from the archive's. Look the book up in the archive's own portal, under that portal's rules, before you call it online, and cite the shelfmark given there. Don't open or save the table's `go.php` links: `robots.txt` closes them to every crawler, and they carry an expiry time and a token. The site says it is unfinished, and [users report](https://genealogie.taby.cz/viewtopic.php?f=12&p=299528) map errors and missing year ranges. When a search finds nothing, try again without the years, and never record the book as `not_found` from this list alone.

## PM Genealogie surname index

[pmgenealogie.cz](https://pmgenealogie.cz/seznammatrik) is a volunteer index of about 1.1 million birth, marriage and death entries from about 1,080 books, two thirds of them from MZA Brno, plus SOA Praha, Zámrsk ("SOA HK") and ZA Opava ("ZAO"). A hit gives the shelfmark and page or folio, so ask it before you spend MZA's daily scan limit. Check first that `seznammatrik` lists the book. If it does not, an empty result says nothing. Query one family and village at a time through the brake (`vendor/engine/engine/adapters/common/brake.py`, or `tools/brake.py` in an older workspace), never whole books: `python3 -I vendor/engine/engine/adapters/common/brake.py curl -sS -G 'https://pmgenealogie.cz/Birth' --data-urlencode 'SearchString=Novotn_' --data-urlencode 'SearchString3=Babice' --data-urlencode 'SearchString4=1790' --data-urlencode 'SearchString5=1800'` (`Birth`, `Death` or `Marriage`; `SearchString` surname, `2` given name, `3` place, `4` and `5` year range; `_` matches one letter, `%` any run, diacritics don't matter). A hit is a lead: read the entry on the scan before you mark it `doc`. Log an empty result as `limited`, never `not_found`.

## National Library newspapers and books (Kramerius)

Search the page text with `kramerius.py 'text_ocr:"Jan Novák" AND datum_begin:[1860 TO 1920]' [rows] [--public-only]` (public search on `kramerius5.nkp.cz`, 1 request per 10 s). Take page images only from works marked `public`. A work marked `private` gives you the snippet only.

Signed-in reading on `ndk.cz` and `digitalniknihovna.cz` is manual only (`engine access status ndk`): no scripts, no `trawl`, no automated browser. The [terms](https://ndk.cz/assets/pages/terms_of_use.html) forbid machine extraction and downloading of works out of commerce (DNNT), and the library blocks the reader's account for it. Give the user the title, date and page, and ask for the citation or a transcript.

## Indexes and Kurrent

Ornate initials in 17th- and 18th-century indexes file names under unexpected letters. Š is written "St" or "Sſt" (Sſtiepanek = Štěpánek), W stands for V and O (Wawra, Wotawa), and C, G and K swap. Always verify the initial letter of a surname at ~3× zoom against known words by the same hand and the index letter: `ſſ` (= Š) is often misread as `P` (e.g. `ſſawelka` = Šavelka), two-stem initials (`Sl-`, `Kl-`, `Bl-`, `Hl-`) as `K` (e.g. `Slama` as `Kama`), and in Kurrent the long ſ looks like f, e like n, a capital W like St or B, and a final -ek like -er. Before you log "not under this letter", read the other letters the clerk may have used, and check adjacent `matrikaId` (±5) on eBadatelna for split standalone index volumes. German entries drop the -ová ending (Maria Novak = Marie Nováková). Verify every index entry, especially lines added later, in the register itself.

## Baptism & candidate-linkage traps

- Verify the baptism month from the column header, and do not confuse the midwife's (*obstetrix*/*Hebamme*) house number with the child's birth house.
- Before accepting an age-matched baptism candidate, check burials in the years right after birth (a repeated sibling name is strong indirect evidence the elder died).
- Watch for remarried widows (`1mo voto` / `vdova po`), tabular registers indexing a child under the first given name when the adult used the second, and family trees swapping Roman months (`III`×`VIII`, `IV`×`IX`).

## Czech census sheets (1857–1921) by archive

Census sheets record whole households by house number, bridging post-1910 birth privacy periods. Birth dates come from memory (treat as `prob`, registers win); 1857 records birth year only. Watch for vertical birth-date columns (rotate crop 90°), red statistical pencil codes (skip them), and post-1900 house renumbering.

- **SOA Plzeň / West Bohemia:** `portafontium.py census [village] [district]` + `houses <id>`.
- **SOA Třeboň:** Start with *HLEDÁNÍ → Jmenné rejstříky* (`Typ materiálu: Sčítání lidu`) to search across the archive by surname.
- **SOA Litoměřice:** *Operáty* — press Enter inside the *Místo / Lokalita* field (the top search icon clears filters); download via `soal_zoomify.py` (`.../ximage/operaty/zoomify/...`, ≥8 s pauses).
- **ZA Opava:** *Sčítání* (press Enter inside *Místo / Lokalita*; often under district office fonds such as NAD 158).
- **SOA Praha:** eBadatelna *Archiválie* → type *Sčítací operáty* (mostly 1869).
- **MZA Brno:** `www.mza.cz/scitacioperaty/digisada/search` (browser-only; shares the daily scan limit with registers).
- **FamilySearch:** Collection `1930345` (*Czech Republic Censuses and Inhabitant Registers, 1800–1990*; browse by district → village → year).
- **Slovakiana (Slovakia 1930–1940):** Browse `slovakiana.sk` (≥10 s between steps) via *Prehľad sčítacieho obvodu* to jump directly to a house sheet for post-1900 Slovak lines.

## Additional portal notes (SOA Litoměřice, zayt.org, Arolsen)

- **SOA Litoměřice image throttling:** `images.soalitomerice.cz` rate-limits bursts (429/503 → 2h/8h blocks); download scans one at a time via `soal_zoomify.py` with ≥8 s pauses.
- **Jewish registers & familiant books (`zayt.py`):** Search `matriky` (1784–1949), `kontrolni` (Catholic-kept copies, mainly pre-1849), and `familianti` (Bohemia 1811–1848); cite the National Archives fond, inv. no., and folio (`zayt.py info`).
- **Arolsen Archives (`arolsen.py`):** Do not republish card image copies on family websites (transcript, citation, and link only).
