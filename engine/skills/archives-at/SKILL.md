---
name: archives-at
description: "Austrian genealogy research. Use for Matricula parish registers, historical jurisdictions, civil registry offices, ANNO newspapers, and Austrian military holdings."
---

# Austrian archive research

1. Identify the locality, historical parish, denomination, and year. Check which parish served a village at the time. For a place formerly in Austria-Hungary, find its present location and search the relevant country's archives using historical spellings.
2. In Matricula, browse by diocese and parish. Pick the *Taufbuch* (baptisms), *Trauungsbuch* (marriages), or *Sterbebuch* (deaths) covering that year. Look for a *Namensregister* or index in a separate volume or at the end of the book. Check the original entry for the house number and parents. [Matricula Online](https://data.matricula-online.eu/en/)
3. If the parish books are missing online, check with the parish or diocesan archive. For a civil register entry, identify the responsible *Standesamt* and read its access and request instructions. Confirm who held the records for the locality and year before choosing a registrar. [Austria's public service portal](https://www.oesterreich.gv.at/)
4. Search the Austrian State Archives' *Kriegsarchiv* for military records, using the regiment, rank, recruiting district, and service period when known. Search ANNO for obituaries or notices with historical place and surname variants. [Austrian State Archives](https://www.oesta.gv.at/) · [ANNO](https://anno.onb.ac.at/)

## Geneanet indexes and trees

Geneanet can point to Austrian parishes and borderland families when direct archive searches stall. Even on a free account, its indexes cover Vienna parish registers (1600 to 1960) and Lower Austria / Diocese of St. Pölten registers (1628 to 1955), alongside user trees for border areas such as Waldviertel and northern Bohemia. Free accounts hide exact dates in archival index hits, but show the parish name, spouse, place of origin, and a 25-year window. That is enough to open the matching parish book on Matricula Online and read the original scan.

- **No scraping.** `geneanet.org` (including `gw.geneanet.org`) forbids scraping and is script-banned in `sources.py`. Automated browsers trigger Cloudflare Turnstile on nearly every search query and every `gw.geneanet.org` page, even when submitting the in-page "Edit search" form. Never click through or wait out Cloudflare in the preview browser yourself. The `trawl` MCP server may read single Geneanet pages within the limits in `genealogy-core/trawl.md`, never search sweeps.
- **Avoid one-by-one searches in an automated browser.** For broad surname searches, ask the user to search in a normal browser and share the hits. When checking a specific GeneWeb tree for several surnames, open all `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` tabs at once so the user can confirm Cloudflare in one pass. With the `trawl` MCP server you can read a known GeneWeb tree yourself: `extract` on `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` (items `li:has(a[href*="p="])`, `maxItems` up to 100 since the default is 25) lists the tree's people with that surname, and `read` or `extract` opens one person page (`?lang=en&n=<surname>&p=<given>`). Open only person pages and `m=N` or `m=P` lists: the tree host's `robots.txt` disallows every other `m=` mode (ancestors, descendants, relationship, in-tree search) and other views such as `/pdf/`, `/treeprint/`, `type=graph`, `color=` and `templ=`, so don't follow those links. Geneanet search results need a sign-in, which `trawl` lacks, so searches stay with the user.
- **Treat Geneanet as leads only.** Other users' trees grant `Visitor` access only and do not allow GEDCOM export. Record Geneanet trees as unverified leads, check FamilySearch for the same regional branch (which often has FamilySearch IDs and no Cloudflare), and verify every fact on primary archive scans (`doc`).

Record the parish, register type, shelfmark, page or image number, and stable link. Use `genealogy-core` to apply the transcribed record and log the sources and dates searched.
