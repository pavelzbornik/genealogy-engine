---
name: archives-at
description: "Austrian genealogy research. Use for Matricula parish registers, historical jurisdictions, civil registry offices, ANNO newspapers, telephone and address directories, and Austrian military holdings."
---

# Austrian archive research

1. Identify the locality, historical parish, denomination, and year. Check which parish served a village at the time. For a place formerly in Austria-Hungary, find its present location and search the relevant country's archives using historical spellings.
2. Ask the researcher for a manual Matricula citation. Its terms prohibit automated image and metadata retrieval. For manual research, browse by diocese and parish. Pick the *Taufbuch* (baptisms), *Trauungsbuch* (marriages), or *Sterbebuch* (deaths) covering that year. Look for a *Namensregister* or index in a separate volume or at the end of the book. Check the original entry for the house number and parents. [Matricula Online](https://data.matricula-online.eu/en/)
3. If the parish books are missing online, check with the parish or diocesan archive. For a civil register entry, identify the responsible *Standesamt* and read its access and request instructions. Confirm who held the records for the locality and year before choosing a registrar. [Austria's public service portal](https://www.oesterreich.gv.at/)
4. Search the Austrian State Archives' *Kriegsarchiv* for military records, using the regiment, rank, recruiting district, and service period when known. Search ANNO for obituaries or notices with historical place and surname variants. [Austrian State Archives](https://www.oesta.gv.at/) · [ANNO](https://anno.onb.ac.at/)

## Geneanet indexes and trees

Geneanet can point to Austrian parishes and borderland families when direct archive searches stall. Even on a free account, its indexes cover Vienna parish registers (1600 to 1960) and Lower Austria / Diocese of St. Pölten registers (1628 to 1955), alongside user trees for border areas such as Waldviertel and northern Bohemia. Archival index hits hide exact dates from free accounts, but show the spouse, collection, region and a 25-year window, and in some collections (Vienna) the parish name and place of origin. Where the parish is shown, that is enough to open the matching parish book on Matricula Online and read the original scan; in others (the St. Pölten index) parish and parents are Premium-only.

- **No scraping.** `geneanet.org` (including `gw.geneanet.org`) forbids scraping and is script-banned in `sources.py`. Automated browsers trigger Cloudflare Turnstile on nearly every search query and every `gw.geneanet.org` page, even when submitting the in-page "Edit search" form. Never click through or wait out Cloudflare in the preview browser yourself. The `trawl` MCP server may read single Geneanet pages within the limits in `genealogy-core/trawl.md`, never search sweeps.
- **Avoid one-by-one searches in an automated browser.** For broad surname searches, ask the user to search in a normal browser and share the hits. When checking a specific GeneWeb tree for several surnames, open all `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` tabs at once so the user can confirm Cloudflare in one pass. With the `trawl` MCP server you can read a known GeneWeb tree yourself: `extract` on `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` (items `li:has(a[href*="p="])`, `maxItems` up to 100; the default is 25) lists the tree's people with that surname. Person pages (`?lang=en&n=<surname>&p=<given>`) often return only the owner's header, so ask the user to open those few. Through `trawl`, open only `m=N` or `m=P` lists: the tree host's `robots.txt` disallows every other `m=` mode and views such as `/pdf/`, `/treeprint/`, `type=graph`, `color=` and `templ=`. For a single search, `read` `https://en.geneanet.org/fonds/individus/?go=1&nom=<Surname>&prenom=<Given>&size=20` (without `go=1` Geneanet drops the query). A free account shows no more per hit than a signed-out search. Premium-only details (parish, parents) come back scrambled; never transcribe them. Signed-out visitors get roughly 25 page views per IP, shared by every thread on `trawl`, so plan about 12 searches or page views per session, one thread at a time. Once capped, requests redirect to `https://<lang>.geneanet.org/connexion/?from=view_limit_redirect`, a refusal under `trawl.md`: stop and run `python -I -X utf8 -m engine brake stop geneanet.org "view limit"`.
- **Treat Geneanet as leads only.** Other users' trees grant `Visitor` access only and do not allow GEDCOM export. Record Geneanet trees as unverified leads, check FamilySearch for the same regional branch (which often has FamilySearch IDs and no Cloudflare), and verify every fact on primary archive scans (`doc`).

Record the parish, register type, shelfmark, page or image number, and stable link. Use `genealogy-core` to apply the transcribed record and log the sources and dates searched.

## Telephone and address directories

- For recent subscriber listings, use *Personensuche* with a name and town or postcode. [Herold Telefonbuch](https://www.herold.at/telefonbuch/)
- For Vienna, try *Lehmanns Wohnungsanzeiger*, the city's historical address directory, published from 1859 through 1942 with some early years missing. The City Archives' guide describes the series. Edition scans are in the Wienbibliothek viewer, which may require browser verification. For a dated telephone book, search the Austrian National Library catalog for *Telefonbuch* or *Fernsprechbuch* with the locality and year. [Vienna City Archives guide](https://www.geschichtewiki.wien.gv.at/Special:URIResolver/?curid=6380) · [Lehmann editions](https://www.digital.wienbibliothek.at/nav/classification/2609) · [Austrian National Library catalog](https://search.onb.ac.at/)

Follow [the shared directory workflow](../genealogy-places/SKILL.md#telephone-and-address-directories) to assess and cite an entry.

## Offline research queue

Use `at residence --place Wien --tree` and `at index match edition.txt --lehmann 1912` with public-domain plain text. Separate pages and columns with blank lines. Verify each dash entry in the printed directory. Follow a last address with `at succession --place Wien`. Use sources, coverage, property, emigration and explain to check other holdings and references.
