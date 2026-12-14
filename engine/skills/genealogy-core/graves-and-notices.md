# Recent deaths, death notices and graves

Civil registers from recent decades are rarely online. In France, births stay closed for 75 years, and a recent death act has to be requested from the mairie. Three kinds of online source fill that gap for the 20th and 21st centuries. None of them is an act, so nothing read from them is `doc`.

| Source | Registry name | Covers | How to read it |
| --- | --- | --- | --- |
| INSEE death file via matchID | `insee-deces` | Deaths in France since 1970 | Scripted API, 2 s between requests |
| Libra Memoria (French press notices) | `libramemoria` | Notices from recent years | The user's own browser only |
| BillionGraves | `billiongraves` | Photographed gravestones, worldwide | `trawl`, one page at a time |
| Find a Grave | `findagrave` | Memorials, some with photos | `trawl`, one page at a time |

The rules for each host live in `adapters/common/sources.py`; `brake` enforces them. `trawl.md` covers when `trawl` may be used at all.

## Order of work

1. Search the INSEE file for every person in the tree who was alive in 1970 and has no death event. It gives exact birth and death dates, both places as INSEE codes, and the act number, which is what a mairie needs for a copy of the act.
2. For a death found there, ask the user to look for a press notice. A notice names the surviving family, often the funeral place, and sometimes the cemetery.
3. Search the grave sites for the surname and the commune. A stone often names several generations buried together.
4. Request the act itself from the mairie when the case needs `doc` (genealogy-requests).

## INSEE death file (`insee-deces`)

The matchID API needs no key. Search by name and, when known, birth year:

```sh
curl -s "https://deces.matchid.io/deces/api/v1/search?q=Jean+Muster+1921&size=20"
```

Each person in `response.persons` has `name.first`, `name.last`, `birth.date`, `birth.location` (city, `departmentCode`), `death.date`, `death.location` and `death.certificateId` (the act number). Accept a match only when the birth date and place agree with the tree; a common name returns many people.

Record each accepted entry in a volume such as `insee_fichier_deces`, kind `index`, confidence `prob`. Put the raw line of the file in `transcription.orig` and the search URL in `url`. The volume description should say it is an index of deaths reported by the mairies, not the act.

## Press death notices (`libramemoria`)

Libra Memoria's `robots.txt` disallows AI agents by name and disallows paged listings. Do not fetch it with curl, `trawl` or an automated browser. Ask the user to open `https://www.libramemoria.com/avis/nom-<surname>` in their browser and paste or screenshot the notices that match. Many entries there are copies of the INSEE file with no text; only notices with text add anything.

Record a notice in a press volume (for example `presse_<newspaper>_avis_deces`), kind `other`, confidence `prob`, with a note that the act was not read. Then:

- Add every relative the notice names as a `mentioned` participant on the funeral or burial event. A burial event needs a `place_id`; when the notice gives no cemetery, use an `other` event dated `before` the notice date.
- Add a relationship only where the notice states it ("son épouse", "ses enfants"). "Ses petits-enfants Paul et Anne" does not say which child is their parent.
- Give each living relative an estimated birth year (`about`, `prob`) from their generation, so `is_living` comes out as 1 and the privacy rules apply.
- A bundle's relationships replace the evidence already stored on them. Before applying a notice that touches an existing relationship, copy the existing evidence into the bundle.
- Log what the notice suggests but does not prove (a cemetery, a married name) with `research add`.

## Grave databases (`billiongraves`, `findagrave`)

Both sites are behind a Cloudflare check, so plain `read` of a search page can return only the cookie banner. On BillionGraves, `trawl` `extract` works on the search results:

- URL: `https://billiongraves.com/search/results?given_names=&family_names=Muster&action=search&exact=false`
- `waitForSelector`: `a[href*="/grave/"]`
- `itemSelector`: `*:has(> a[href*="/grave/"])`
- Fields: `text` and `href` from `a[href*="/grave/"]`, and the location line from `:scope > *:last-child`

The search is fuzzy ("Muster" also returns "Mustre") and ignores the country filter, so read the location of each hit. A grave page (`/grave/<Name>/<id>`) reads with `trawl` `read` and gives the cemetery, the dates and who photographed it. Find a Grave search and memorial pages also read with `trawl` `read`.

Treat a grave entry as a lead. The dates are a volunteer's transcription of the stone, and the stone itself may be wrong.

- Check the person against the INSEE file first. A married woman's grave often reads "Marie Durand (Muster)", which gives her married name.
- Log the grave with `research add`, quoting the grave URL, until an act or the user confirms who it is.
- Once confirmed, record it in a volume for that site, kind `other`, confidence `prob`, with the grave URL in `url`. The photos belong to the people who took them, so do not download them or publish them with `record media`. A photo the family took goes in a family volume instead (SKILL.md, section 3).
- A search that finds nothing is still a result: `log add --outcome not_found`.
