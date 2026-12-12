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

- **No scraping and no anti-bot bypass.** `geneanet.org` (including `gw.geneanet.org`) forbids scraping and is script-banned in `sources.py`. Search pages can trigger Cloudflare Turnstile. Use one visible T3 preview tab for an individual user-requested search and let automatic verification finish. If an interactive check appears or the challenge persists, ask the user to complete it in that tab. Never solve the challenge with automation, use a resolver, or change User-Agent, headers, proxies, or tools to evade it.
- **Resume only after normal content loads.** Use the site's own search form in the same tab and browser profile. Never export Cloudflare or session cookies for scripted requests. If Cloudflare returns, pause and hand the tab back to the user. For broad searches, ask the user to search in a normal browser and share the hits instead of opening batches of challenged tabs.
- **Treat Geneanet as leads only.** Other users' trees grant `Visitor` access only and do not allow GEDCOM export. Record Geneanet trees as unverified leads, check FamilySearch for the same regional branch (which often has FamilySearch IDs and no Cloudflare), and verify every fact on primary archive scans (`doc`).

Record the parish, register type, shelfmark, page or image number, and stable link. Use `genealogy-core` to apply the transcribed record and log the sources and dates searched.
