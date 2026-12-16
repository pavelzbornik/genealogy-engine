---
name: archives-cz
description: "Czech archive research. Use for regional parish registers, civil records, Prague archives, telephone directories, Tereziánský katastr český, and archive tools for SOA Trebon, ARON, AHMP, Porta Fontium, and eBadatelna."
---

# Czech archive research

## Find the register

1. Identify the village, historical parish, denomination, and year. Check alternate Czech and German names and the parishes that served the village at the time.
2. Choose the archive by locality. Start with the Třeboň Digital Archive for its South Bohemian holdings, eBadatelna for the State Regional Archives in Prague, ARON for the State Regional Archives in Hradec Králové, or the Prague City Archives for Prague. Check Porta Fontium for western Bohemian and Bavarian collections. [Třeboň](https://digi.ceskearchivy.cz/) · [eBadatelna](https://ebadatelna.soapraha.cz/) · [ARON](https://aron.vychodoceskearchivy.cz/) · [Prague City Archives](https://digi.ahmp.cz/) · [Porta Fontium](https://www.portafontium.eu/)
3. Browse the relevant *matrika narozených* (births), *oddaných* (marriages), or *zemřelých* (deaths). Start with an index if available, then verify the entry and record the shelfmark, image, and house number. Archive transfer periods (Act 301/2000 Coll. § 23) are counted from the *last* entry in the volume: **100 years** for births, **75 years** for marriages and **75 years** for deaths (the 30-year death period applies only to requesting an individual entry at a *matriční úřad*).
4. For SOA Plzeň and West Bohemian district archive land books and urbariums (*gruntovní/pozemkové knihy*, *urbáře* under Porta Fontium's *Úřední knihy*, URL `.../amtsbuch/<archive>/<fond>/<book>`), pass the book URL or `<archive>/<fond>/<book>` directly to `portafontium.py` (`info`, `scan`, `link`, `volume`) to download full-resolution IIIF scans instead of screenshotting the browser, and read dense 18th-century hands in 3–4 line contrast-stretched strips.
5. **Non-Catholic, Moravian & older sources:**
   - Protestant/non-Catholic families (Evangelical, Helvetic/Augsburg confession) have separate registers by congregation (*sbor*), not Catholic parish; before the 1781 Patent of Toleration and in mixed marriages, check Catholic books too.
   - Parishes often kept separate books per village with shared parish-wide entry numbering (gaps in entry numbers do not mean missing pages). Marriages normally occurred in the bride's parish/congregation.
   - On MZA Brno (*Acta Publica*), use the browser only (never curl/tile scraping). On SOA Třeboň (`digi.ceskearchivy.cz`), always read zoomed (`45–55%` page, `80–100%` single entry via `/<book>/<scan>/<x>/<y>/<zoom>/0`), pace to ≤1 scan per ~20 s, and treat any browser "Příliš mnoho požadavků" warning as a hard stop (`brake stop digi.ceskearchivy.cz`). When the workspace provides `da_prohlizec.js`, inject it into an open Třeboň tab (`window.da`; re-inject after page navigation): call `da.davka([[book, scan], ...])` synchronously and poll `window.daStav`/`window.daHotovo` (do not `.then()` it; `da.fary`, `da.rejstrik`, `da.poznamky` are async). Collect browser-downloaded scans with `python -I -X utf8 -m engine downloads ingest <dest>`.
   - When parish registers run out (pre-1650, newcomers, missing parents), check estate records (*Velkostatek* fonds: *soupisy poddaných*, marriage contracts, orphan/probate files), *zemské desky* (for freeholders/estate owners), and `vodnimlyny.cz` (for millers).
   - **Tereziánský katastr český (1713–1757):** For early-18th-century Bohemian gaps, bridge 1654 *Berní rula* and 18th-century parish registers or trace pre-1770 house-name (*po chalupě*) continuity via the Bohemian Theresian Cadastre (1713–1715 *rustikální fase* and 1720s–1757 revisions/*operáty*). It covers **landed householders only** (*usedlí*: *sedláci*, *chalupníci*, *zahradníci*, *baráčníci*); landless *podruzi* and *nádeníci* are omitted. Browse original scans at [Národní archiv Digitální badatelna](https://digitalnibadatelna.nacr.cz/) (browser-only: `robots.txt Disallow: /`; pace views and collect saved scans via `python -I -X utf8 -m engine downloads ingest <dest>`). Check the printed summary edition (*Tereziánský katastr český* sv. 1–3, 1964–1970, DNNT in ČDK/Kramerius 7; `theresian_cadastre.py editions`) and regional *Velkostatek* copies in SOA/SOkA. Use `theresian_cadastre.py` (`normalize-url`, `cite`, `volume`) to register volumes (`portal: "nacr-badatelna"`, `kind: "cadastre"`) and apply records with `record.kind: "cadastre"` and `event.kind: "property"`.
6. **Census, cemeteries, 20th-century victim archives & health checks:**
   - **West Bohemian censuses (1857–1921):** `portafontium.py census [village] [district]` and `portafontium.py houses <id>` (then `info`/`scan`/`link` on the numeric house id). Note 1857 sheets record birth year only.
   - **Slovak 1930–1940 census:** Browse Slovakiana (`slovakiana.sk`) census sheets by enumeration district (*sčítací obvod*) for post-1900 Slovak lines.
   - **Browserless Central-European tools:** `cintoriny.py` (Slovak & selected Czech graves; `01.01.` dates are often year-only placeholders), `brno_encyklopedie.py` (Brno biographies/addresses/graves), `mauthausen.py` (Raum der Namen), `arolsen.py` (Arolsen Archives), and `holocaust.py` (holocaust.cz). `arolsen.py` and `holocaust.py` require interactive user terms consent (`consent` subcommand; agents never accept terms on the user's behalf).
   - **Adapter health check:** Run `smoke_test.py` (`--list` to inspect) to verify live archive endpoints without downloading scans.

## Telephone directories

- For recent subscriber listings, enter the name in *Co* and the town in *Kde*. Leave *Firma* unchecked for a residential search. [1188](https://www.1188.cz/)
- For dated editions, search the Czech Digital Library for *telefonní seznam* or *seznam telefonních účastníků* plus the town. The 1946 Šternberk directory opens online and links to individual pages. The 1950 and 1952 Prague editions have restricted access. Check the edition's access label before planning a lookup. [Czech Digital Library](https://ceskadigitalniknihovna.cz/) · [Šternberk 1946](https://ceskadigitalniknihovna.cz/uuid/uuid:079ad320-3f66-11e6-a5c5-005056827e51)

Follow [the shared directory workflow](../genealogy-places/SKILL.md#telephone-and-address-directories) to assess and cite an entry.

## Surname counts (MV ČR)
2017 tables: https://web.archive.org/web/20180210214901/https://www.mvcr.cz/clanek/cetnost-jmen-a-prijmeni.aspx (`četnost-příjmení-obec.xls`, `četnost-příjmení-dnar.xls`). Import: `uv run --no-project --with xlrd python -I -X utf8 vendor/engine/cli.py surname import cz-mvcr --obec <obec.xls> --dnar <dnar.xls>`.

## Principles
1. **Polite traffic limits:** At most ONE downloading worker per archive portal at a time. Space page-by-page browsing by ~10 seconds. Stop immediately on HTTP `403`, `429`, `503`, or rate-limit notices.
2. **Anti-bot protection:** If an archive or cadastre shows a CAPTCHA, the `trawl` MCP server may solve it within the limits in `genealogy-core/trawl.md`. Without `trawl`, or if it fails, open the page visibly for the user to solve and resume only after confirmation.
3. **Check volume history first:** Before opening a parish book, run:
   ```bash
   python -I -X utf8 -m engine report volume <volume_id>
   ```
   to see which scans have already been checked.
4. **Read scans carefully:** Always use the strongest vision-capable model (never lightweight text models) in a short helper context that returns the transcription text, keeping main conversation context lean.
5. **Record everything read:** Every transcribed entry goes into canonical data via `engine record apply` (even non-relatives / excluded homonyms, marked clearly so nobody re-reads the same page) and every attempt is logged via `engine log add`.
6. **Regional historical rules (`engine/adapters/cz/ontology.json`):** Keep in mind civil registry milestones (Bohemia civil marriage from 1870, house numbering from 1770/1771, *Berní rula* 1654, *Tereziánský katastr český* 1713–1715 *rustikální fase* / 1748–1757, parish boundary shifts tracked in `data/places.json → jurisdictions[]`).

## Offline research queue

Run `cz residence --place Praha --tree` after sync. Look at uncorroborated events and distinguish searches from mentions. Try `cz coverage Brno --kind census`, then `cz succession --place Praha --district Josefov --from 1897 --to 1897` for a dated court lookup. Use `cz sources`, `property`, `emigration`, `explain` and `index match` for related leads. Confirm each candidate against the cited record.
