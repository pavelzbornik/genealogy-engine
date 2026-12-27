# Recent deaths, death notices and graves

Civil registers from recent decades are rarely online. In France, births stay closed for 75 years, and a recent death act has to be requested from the mairie. Online death files, press notices and grave databases fill that gap for the 20th and 21st centuries. None of them is an act, so nothing read from them is `doc`.

| Source | Registry name | Covers | How to read it |
| --- | --- | --- | --- |
| INSEE death file via matchID | `insee-deces` | Deaths in France since 1970 | Scripted API, 2 s between requests |
| Libra Memoria (French press notices) | `libramemoria` | Notices from recent years | The user's own browser only |
| BillionGraves | `billiongraves` | Photographed gravestones, worldwide | The user's own browser only |
| Find a Grave | `findagrave` | Memorials, some with photos | The user's own browser only |
| Czech war graves (Ministry of Defence) | `cevh` | War dead buried or commemorated in Czechia, and Czech war dead abroad | `death_sources.py war-dead` |
| České a moravské hřbitovy | `ceskehrbitovy` | About 150 mapped municipal cemeteries | `death_sources.py graves` and `grave` |
| Pohřební rádce (Czech notices) | `pohrebniradce` | Notices from funeral services, mostly from autumn 2026 on | `death_sources.py notices` |
| Tichá vzpomínka (Czech notices) | `tichavzpominka` | Notices since early 2026 | The user's own browser; each tool of an agent needs the user's yes |

The rules for each host live in `adapters/common/sources.py`; `brake` enforces them. The robots.txt files of Libra Memoria, BillionGraves and Find a Grave disallow AI agents by name (`Claude-User`, `ChatGPT-User` and others), so `trawl` and automated browsers stay off them too (`trawl.md`).

## Order of work

1. Search the INSEE file for every person in the tree who was alive in 1970 and has no death event. It gives exact birth and death dates, both places as INSEE codes, and the act number, which is what a mairie needs for a copy of the act.
2. For a death found there, ask the user to look for a press notice. A notice names the surviving family, often the funeral place, and sometimes the cemetery.
3. Ask the user to search the grave sites for the surname and the commune. A stone often names several generations buried together.
4. Request the act itself from the mairie when the case needs `doc` (genealogy-requests).

## INSEE death file (`insee-deces`)

The matchID API needs no key. Search by name and, when known, birth year:

```
https://deces.matchid.io/deces/api/v1/search?q=Jean+Muster+1921&size=20
```

A script calls `brake.wait_turn(url)` before each request, so the 2 s gap and any stop apply.

Each person in `response.persons` has `name.first`, `name.last`, `birth.date`, `birth.location` (city, `departmentCode`), `death.date`, `death.location` and `death.certificateId` (the act number). Accept a match only when the birth date and place agree with the tree; a common name returns many people.

Record each accepted entry in a volume such as `insee_fichier_deces`, kind `index`, confidence `prob`. Put the raw line of the file in `transcription.orig` and the search URL in `url`. The volume description should say it is an index of deaths reported by the mairies, not the act.

## Press death notices (`libramemoria`)

Libra Memoria's `robots.txt` disallows AI agents by name and disallows paged listings. Do not fetch it with curl, `trawl` or an automated browser. Ask the user to open `https://www.libramemoria.com/avis/nom-<surname>` in their browser and paste or screenshot the notices that match. Many entries there are copies of the INSEE file with no text; only notices with text add anything.

Record a notice in a press volume (for example `presse_<newspaper>_avis_deces`), kind `other`, confidence `prob`, with a note that the act was not read. Then:

- Add every relative the notice names as a `mentioned` participant on the funeral or burial event, with the date the notice gives for it (often a day after publication). A burial needs a place or at least a year. If the notice gives the burial date but no cemetery, omit `place_id`. Use an `other` event for a funeral when the notice gives no burial details.
- Add a relationship only where the notice states it ("son épouse", "ses enfants"). "Ses petits-enfants Paul et Anne" does not say which child is their parent.
- Mark each relative the notice names as surviving with `person living <id> true`, unless the tree already records their death or the notice calls them deceased. The override outranks death events, so remove it (`person living <id> auto`) when a death turns up later. An estimated birth year does not do this reliably: anyone estimated more than `presumed_dead_after_years` (default 100) back counts as dead. Add a birth estimate (`about`, `prob`) only when the notice supports one, such as an age.
- A bundle adds its record to the evidence of a relationship that is already stored, and the earlier evidence stays. Give the same ID, people, kind and role.
- Log what the notice suggests but does not prove (a cemetery, a married name) with `research add`.

## Grave databases (`billiongraves`, `findagrave`)

Ask the user to search in their browser and paste the hits with their grave URLs, for example `https://billiongraves.com/search/results?family_names=Muster&exact=false` or a Find a Grave search. The BillionGraves search is fuzzy ("Muster" also returns "Mustre") and ignores the country filter, so check the location of each hit. A grave page (`/grave/<Name>/<id>`) gives the cemetery, the dates and who photographed it.

Treat a grave entry as a lead. The dates are a volunteer's transcription of the stone, and the stone itself may be wrong.

- Check the person against the INSEE file first. A married woman's grave often reads "Marie Durand (Muster)", which gives her married name.
- Log the grave with `research add`, quoting the grave URL, until an act or the user confirms who it is.
- Once confirmed, record it in a volume for that site, kind `other`, confidence `prob`, with the grave URL in `url`. The photos belong to the people who took them, so do not download them or publish them with `record media`. A photo the family took goes in a family volume instead (SKILL.md, section 3).
- Log each search with `log add entry.json --person <ID>:searched --outcome found|not_found|limited` (`limited` when only part was searched), with a `coverage` entry naming the site and `"access": "browser"` (`log add --help`).

## Czech sources (`death_sources.py`)

Checked in December 2026. Search in this order:

1. **War dead** (`death_sources.py war-dead "Novák Josef"`): the best of these sources, with the birth date, birthplace, death date, place and cause for many people. The search finds every word anywhere in the name, in any order, maiden names included ("Jaroš" also finds every Jaroslav). When the full name finds nothing, search the surname alone. A result has a permanent page.
2. **Graves** (`graves "Nováková Anna"`, then `grave <id>`): the surname comes first. The site sends at most 15 names and doesn't say when it leaves some out. After the "may be missing" warning, search again with the given name before you log a miss. Check the [list of mapped cemeteries](https://www.ceskehrbitovy.cz/zmapovane-hrbitovy) too: a miss says nothing about a village that isn't on it. A search result has no dates, so open each grave whose name fits (a result without an address has no page). Match the birth or death date exactly, and compare everyone in the grave with the tree: a wife lies there under her married name. When a home village of the family is on the list, search it for every surname in the tree. Some graves have no dates at all.
3. **Recent notices** (`notices "Novák"`): a stem finds both the man's and the woman's surname. Most notices are from autumn 2026 on, with a few older remembrances. The site's rules let AI services read and quote pages with a link, and forbid copying a substantial part of the database. A notice's own page (`engine brake curl <url>`) carries its text: the age, often the maiden name ("rozená"), the relatives by role and sometimes by name, and the funeral. Check the image when the text looks cut.
4. **Local newspapers and town newsletters** (`kramerius7.py search "Nováková" --from 1990`, which reads the South Bohemian library; add `--library cdk` for all Czech libraries): the only one of these sources with notices from the decades before 2026. Some town newsletters print the names, ages and villages of the dead each month. For a page that isn't public, use the snippet and have the user read the page in the library.

Other sites:

- **Tichá vzpomínka** (`tichavzpominka`): its terms allow single records for personal use and forbid repeated automated download. `robots.txt` disallows the name search, and the site answered a script with 403. Ask the user to search there. Every tool of yours needs its own yes first (`trawl.md`).
- **kdozemrel.cz** answers with a bot check. **smutecnioznameni.eu** is a web app that a script can't read. Leave both to the user's browser.
- **Prague cemeteries** (`https://mapy.hrbitovy.cz/#/plugin/cemetery`): search in a browser, without accents. A grave opens at `https://mapy.hrbitovy.cz/basproxy/sph/mpo_sph/sphm.do?id_hrobu=<id>`. The register lists living tenants of graves with their birth dates, so an entry without a death date doesn't prove a death.
- A funeral service's own site usually shows notices for a few weeks only. Many cemetery offices keep their register offline. A letter to one is a request (genealogy-requests).

Record an accepted match in a volume for the site, kind `other`, confidence `prob`, with the result's address in `url` and the organisation that runs the site in the volume description. Accept it only when the birth date, or the age and the place, or named relatives agree with the tree. The rules above for relatives, living people, leads and the search log apply here too.
