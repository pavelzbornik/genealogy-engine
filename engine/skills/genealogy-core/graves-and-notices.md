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
| Prague grave register (also lists living holders of graves) | `prazskehrbitovy` | Graves in Prague cemeteries | `death_sources.py prague` |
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

## Czech sources

Czech deaths after about 1950, cemeteries and notices: archives-cz `deaths.md`. Its rule for relatives named in a notice is stricter than the French one above.
