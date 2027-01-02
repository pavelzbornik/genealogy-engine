# Czech deaths after about 1950: cemeteries and death notices

Death registers of these years are closed (SKILL.md, section 3), so the date often comes from a grave register, a notice or a newspaper. None of them is an act, so nothing read from them is `doc`. Rules of the sites checked in January 2027.

**An entry in a grave register does not prove a death. Only a burial date does.** Registers also list living people who hold a grave. The municipal graves of `grave <id>` have no burial field: there a stated death date (`Úmrtí`) counts.

**Do not take over relatives named in a notice without need: many of them are alive.**

## Order of work

1. **War dead** (`death_sources.py war-dead "Novák Josef"`): the best of these sources, with the birth date, birthplace, death date, place and cause for many people. The search finds every word anywhere in the name, in any order, maiden names included ("Jaroš" also finds every Jaroslav). When the full name finds nothing, search the surname alone. A result has a permanent page.
2. **Graves**: for Prague, `death_sources.py prague` (below). Elsewhere `graves "Nováková Anna"`, then `grave <id>`: the surname comes first. The site sends at most 15 names and doesn't say when it leaves some out. After the "may be missing" warning, search again with the given name before you log a miss. Check the [list of mapped cemeteries](https://www.ceskehrbitovy.cz/zmapovane-hrbitovy) too: a miss says nothing about a village that isn't on it. A search result has no dates, so open each grave whose name fits (a result without an address has no page). Match the birth or death date exactly, and compare everyone in the grave with the tree: a wife lies there under her married name. When a home village of the family is on the list, search it for every surname in the tree. Some graves have no dates at all.
3. **Recent notices** (`notices "Novák"`, on pohrebniradce.cz): a stem finds both the man's and the woman's surname. Most notices are from autumn 2026 on, with a few older remembrances. The site's rules let AI services read and quote pages with a link, and forbid copying a substantial part of the database; its `robots.txt` disallows only `/track/`. A notice's own page (`engine brake curl <url>`) carries its text: the age, often the maiden name ("rozená"), the relatives by role and sometimes by name, and the funeral. Check the image when the text looks cut.
4. **Local newspapers and town newsletters** (`kramerius7.py search "Nováková" --from 1990`, which reads the South Bohemian library; add `--library cdk` for all Czech libraries): the place to look for the decades before online notices, since a notice as old as 2017 is rarely online. Some town newsletters print the names, ages and villages of the dead each month. For a page that isn't public, use the snippet and have the user read the page in the library.

## Prague cemeteries (`death_sources.py prague`)

```
death_sources.py prague "Nováková" "Anna"
```

- One surname and given name per call, no listing by surname. The helper removes diacritics, which the map's search needs: with them it finds nothing, and that looks like "no record".
- It first looks up a grave known to exist. "The search does not work" is not a miss: log nothing as `not_found` and tell the user.
- A name can match longer ones ("Vít" also finds Vítězslav). For a name with too many entries the map lists none: ask the user to search [the map](https://mapy.hrbitovy.cz/#/plugin/cemetery) with one cemetery chosen.
- An entry has one date: a birth date or a burial date. A birth date never proves a death; the helper prints such an entry as "no proof of death, may be living". The same person can stand at two graves.
- The entry's address opens the grave: cemetery, section, grave number and a photo. Read a single grave with `engine brake curl <url>`.
- The older search form at `212.47.2.130` asks for a code to copy. It is for the user only.
- The map has no `robots.txt` and states no terms of its own. The operator gives no data about the holders of a grave to third parties, so do not collect them: a living holder found here goes into the tree only when the research needs them.

## Other sites

- **partezlin.cz**: notices from Zlín, searched on its [search page](https://www.partezlin.cz/index.php?usp=hledat). Single pages only.
- **kdozemrel.cz** has a security check that also stops `trawl`. Only the user's browser.
- **Tichá vzpomínka** (`tichavzpominka`): its terms allow single records for personal use and forbid repeated automated download. `robots.txt` disallows the name search (`/hledat`), and the site answered a script with 403. Ask the user to search there. Every tool of yours needs its own yes first (`genealogy-core/trawl.md`).
- **smutecnioznameni.eu** is a web app that a script can't read. Leave it to the user's browser.
- A funeral service's own site usually shows notices for a few weeks only. Many cemetery offices keep their register offline. A letter to one is a request (genealogy-requests).

## Recording

- Record an accepted match in a volume for the site, kind `other`, confidence `prob`, with the result's address in `url` and the organisation that runs the site in the volume description. Accept it only when the birth date, or the age and the place, or named relatives agree with the tree.
- From the Prague register, add a death only when there is a burial date, and record the burial, not a guessed death date. Without one, add no death and no burial.
- From a municipal grave (`grave <id>`), record the death date it states. Without one, add no death.
- From a notice, add only the relatives the research needs, each as a `mentioned` participant, with a relationship only where the notice states it. Mark one named as surviving with `person living <id> true`, unless the tree already records their death. This replaces "add every relative" in the French press rules.
- Leads and the search log: as in `genealogy-core/graves-and-notices.md`, but a search that `death_sources.py` ran has `"access": "script"` in its `coverage` entry.
