---
name: archives-at
description: "Austrian genealogy research. Use for Matricula parish registers, historical jurisdictions, civil registry offices, ANNO newspapers, telephone and address directories, and Austrian military holdings."
---

# Austrian archive research

1. Identify locality, historical parish, denomination, and year; for former Austria-Hungary, find the present location and search that country's archives with historical spellings. If missing from the home parish, run `engine nearby-parishes --person <id> --kind <B|M|D> --with-gov` before guessing neighbors.
2. Matricula's [terms](https://data.matricula-online.eu/de/nutzungsbedingungen/) prohibit automated retrieval of images and metadata. Ask before using each tool (`engine page layers matricula-online.eu`, `genealogy-core/trawl.md`). Use `script` for `matricula_img.py` from the workspace root. Browse by diocese and parish. Pick the *Taufbuch* (baptisms), *Trauungsbuch* (marriages), or *Sterbebuch* (deaths) covering that year. Look for a *Namensregister* or index in a separate volume or at the end of the book. Check the original entry for the house number and parents. [Matricula Online](https://data.matricula-online.eu/en/)
3. If the parish books are missing online, check with the parish or diocesan archive. The state registers begin on 1 August 1938 for marriages and 1 January 1939 for births and deaths, but on 1 October 1895 in Burgenland. For a civil register entry, identify the responsible *Standesamt* and read its access and request instructions. [Austria's public service portal](https://www.oesterreich.gv.at/)
4. Search the Austrian State Archives' *Kriegsarchiv* for military records, using the regiment, rank, recruiting district, and service period when known. Search ANNO for obituaries or notices with historical place and surname variants. [Austrian State Archives](https://www.oesta.gv.at/) · [ANNO](https://anno.onb.ac.at/)
   Service records of men whose home right lay outside today's Austria stayed in the successor states. [War records](../genealogy-core/war-records.md)
5. *NÖ Landesarchiv* (`noela.findbuch.net`): `robots.txt` disallows its catalogue and scans; no scripts. Ask the user to open records in their own browser.
6. For Tyrol, Vienna burials, Jewish registers in Vienna and the GenTeam name indexes, see [More Austrian sources](sources.md).

## Geneanet indexes and trees

Geneanet can point to Austrian parishes and borderland families when direct archive searches stall. Even on a free account, its indexes cover Vienna parish registers (1600 to 1960) and Lower Austria / Diocese of St. Pölten registers (1628 to 1955), alongside user trees for border areas such as Waldviertel and northern Bohemia. Archival index hits hide exact dates from free accounts, but show the spouse, collection, region and a 25-year window, and in some collections (Vienna) the parish name and place of origin. Where the parish is shown, that is enough to open the matching parish book on Matricula Online and read the original scan; in others (the St. Pölten index) parish and parents are Premium-only.

- **No scraping.** `geneanet.org` (including `gw.geneanet.org`) forbids scraping and is script-banned in `sources.py`. Automated browsers trigger Cloudflare Turnstile on nearly every search query and every `gw.geneanet.org` page, even when submitting the in-page "Edit search" form. Never click through or wait out Cloudflare in the preview browser yourself. The `trawl` MCP server may read single Geneanet pages within the limits in `genealogy-core/trawl.md`, never search sweeps.
- **Avoid one-by-one searches in an automated browser.** For broad surname searches, ask the user to search in a normal browser. For a specific GeneWeb tree, open all `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` tabs at once for one Cloudflare check, or use `trawl` `extract` (`li:has(a[href*="p="])`, `maxItems` up to 100). Through `trawl`, open only `m=N`/`m=P` lists (robots disallows other modes, `/pdf/`, `/treeprint/`, `type=graph`, `color=`, `templ=`); ask the user to open person pages. For a single search, `trawl` `read` `https://en.geneanet.org/fonds/individus/?go=1&nom=<Surname>&prenom=<Given>&size=20` (keep `go=1`; never transcribe scrambled Premium fields). Plan ~12 views/session, one thread at a time (≈25/IP cap shared across threads); on `view_limit_redirect`, stop and run `engine brake stop geneanet.org "view limit"`.
- **Treat Geneanet as leads only.** Other users' trees grant `Visitor` access only and do not allow GEDCOM export. Record Geneanet trees as unverified leads, check FamilySearch for the same regional branch (which often has FamilySearch IDs and no Cloudflare), and verify every fact on primary archive scans (`doc`).

Record the parish, register type, shelfmark, page or image number, and stable link. Use `genealogy-core` to apply the transcribed record and log the sources and dates searched.

[Telephone and address directories](../genealogy-places/directories.md#austria) · [Offline research](../genealogy-places/directories.md#austrian-offline-research)
