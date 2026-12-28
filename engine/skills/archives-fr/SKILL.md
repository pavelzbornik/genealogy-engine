---
name: archives-fr
description: "French archive research. Use when working with Archives departementales (IIIF), FamilySearch microfilm frames when a portal is blocked, tables decennales, 5-year censuses, telephone directories, FranceArchives/Memoire des hommes, mairie civil registry requests, Republican calendar dates, or offline Geneanet GEDCOM diffs."
---

# French Archival Research (`adapters/fr`)

Folder names below are the English ones (`work/`, `sources/`, `crops/`); a workspace not yet migrated uses `pracovni/`, `zdroje/` and `vyrezy/` instead (see genealogy-core).

## Find the archive

Identify the *commune*, its department, and the event year. Search the relevant *Archives départementales* for *état civil*, *registres paroissiaux*, or *recensements*. Use FranceArchives to locate catalogs and archive offices. For example, the Archives d'Alsace has a dedicated portal for its holdings. [FranceArchives](https://francearchives.gouv.fr/) · [Archives d'Alsace](https://archives.alsace.eu/)

Open the relevant annual or ten-year index when available, then use its date or act number to read the full register entry. Cite the archive, commune, register reference, act number or page, and stable link. If the event is too recent for the online collection, check the holder's access and copy request instructions.

## Offline finding aids and candidate comparisons

These commands print JSON. Read the original record before accepting any lead. Use historical commune names. Supply a department code to narrow a common name. A departmental directory entry alone gives no guarantee of local holdings.

```bash
genealogy-engine fr coverage Goncelin --kind census --from 1836 --to 1921
genealogy-engine fr sources --dept 38 --holder society --indexed yes
genealogy-engine fr sources --place Paris --kind succession --images yes
genealogy-engine fr explain "AD38 BMS ° x † RP"
genealogy-engine fr succession --place Paris --from 1860 --to 1875 --surname Vallombre
genealogy-engine fr property --place Grenoble --dept 38 --owner Vallombre --parcel F12
genealogy-engine fr emigration --surname Vallombre --variant Valombre --port "Le Havre" --destination USA
```

The [AD38 inventory](https://archives.isere.fr/sites/isere-archives-fr/files/inline-files/Num_recensements_pop_internet_0.pdf) dated 31 January 2017 lists online returns by commune. Compare [departmental gaps and reading room instructions](https://archives.isere.fr/page/recensements-de-population). A missing prefecture copy can coexist with an online municipal copy. The separate prefecture list flags documented losses, including the named canton seats for the 1901 gap. Check other communes against the historical arrondissement. Review anomalous dates and unexpanded ranges in the PDF. An unlisted year remains unknown. The year grid follows the engine's national schedule through 1946.

For Savoie and Rhône, try `genealogy-engine fr coverage Hauteluce --dept 73` or `genealogy-engine fr property --place Haute-Rivoire --dept 69 --owner Vallombre`. Use the first coverage link for the commune search. Years in `listed` have a catalogue entry but access remains unknown. Shared names require `--dept`. For Isère scripts add `--dept 38` for Beaufort, Chasselay, Le Pont-de-Beauvoisin, Saint-Pierre-d’Entremont and Saint-Vérand. Savoie's guide gives 1876 as the usual start. Earlier returns include Chambéry in 1866 and Bourget-en-Huile in 1872. For Décines-Charpieu use Rhône for civil registers and cadastre, and Isère for historical censuses. Check earlier Sardinian records separately.

The source directory distinguishes image access from name indexing. Each can be yes, partial, no or unknown. A departmental date range does not guarantee local coverage. In Rhône, use SOCFACE for names and the departmental portal for images. Search Lyon parish and civil records at the municipal archive. In both departments, follow succession tables to the separate declarations. Confirm the office for the residence and date before requesting the original. Search terms and links help locate the original. Check each portal's access rules. Confirm that a passenger list covers the right direction of travel.

After `genealogy-engine sync`, add `--person PERSON_ID --transcription work/estate.json` to the succession command to compare against accepted parents, children and partners. Use this file structure.

```json
{"reference":"Q 12, page 7","property":["F12"],"heirs":[{"name":"Léane Vallombre","relationship":"child","residence":"Valfictif"}]}
```

Use child, parent or spouse for relationship checks. Other roles give name comparisons only. The report retains property and residence as evidence. Verify possible new relatives against the whole tree and original act. Omitted relatives may still be alive.

### Local INSEE death files

Download the official [fixed-width text files](https://www.data.gouv.fr/fr/datasets/fichier-des-personnes-decedees/). Keep these and reports private in the workspace scratch directory. Import several files together to avoid copying the cache repeatedly.

```bash
genealogy-engine fr insee import work/deces-2001.txt
genealogy-engine fr insee status
genealogy-engine fr insee search Vallombre --birth 1930
genealogy-engine sync
genealogy-engine fr insee match --tree
```

The registration period comes from the filename or an explicit `--period`. Search later files for delayed registrations. Zero components mean unknown dates. The same record can occur in overlapping files. The index retains the first source line. The act number ends at column 176. The importer accepts blank padding and the 1994 suffix (N, D, A, M or a space, then 13 spaces and eight zeros). If a non-leap year has a February 29 date, the importer skips the row without guessing a correction. Import and status list the file, line and affected field under `skipped`. File row totals include skipped rows. The index count excludes them and duplicates. Other malformed records stop the import and leave the previous index intact. To correct the index, import the complete replacement set with `--replace`. To delete just the cache, run `genealogy-engine fr insee clear --confirm`.

Matching reads the last synced projection. It uses surname or maiden surname, leading given names and birth year when known. It skips accepted deaths and births known to precede 1840. An accepted baptism places an upper bound on birth, even when the tree has no birth record. It does not establish an exact birth date. The matcher excludes candidates born after or dead before events that required the person to be alive, such as a wedding for the bride or groom. A parent named at a child's birth, baptism or marriage must have been born by then, but may already have died. Ranges and one-sided dates constrain only the known bounds. Approximate dates and disputed events impose no cutoff.

Without a definite birth year, the matcher requires a given name and the report returns up to 100 candidates per person and flags truncated lists. Multiple accepted births produce one ambiguous result with checks by event. Check all candidates against the act, including strong matches. Foreign birth codes can identify an entire country. Keep INSEE data out of public exports. Anyone redistributing data must apply the official opposition file linked on the dataset page. For single lookups, the matchID instructions still apply.

## Naturalisation decrees and application dossiers

`fr sources --kind naturalisation` finds the Archives nationales register **BB/34/462**, finding aid **FRAN_IR_057671**. Its verified dates are **5 January–27 March 1928**, not all of 1928. Name indexing and image coverage remain partial. Start with [FranceArchives](https://francearchives.gouv.fr/fr/findingaid/b2e501e43a6aa2002848867d3fa80c56bffdcdcf) or the [SIV finding aid](https://www.siv.archives-nationales.culture.gouv.fr/siv/IR/FRAN_IR_057671).

For other years, the [parent finding aid FRAN_IR_057397](https://francearchives.gouv.fr/findingaid/57aeb73eadb06c61850fc238d0b5dbb4df5eb55c) describes decrees from **1883–1948** and identifies indexed years separately. That catalogue span does not mean every year or every family member is searchable by name.

Search a surname in FranceArchives or SIV, including women's maiden and married names. Follow `Consulter le document numérisé`, then `Consulter les archives numérisées associées` in SIV. The gallery offers a JPEG download. Read the original before accepting a notice's dates or localities, which can contain transcription errors. Separate decrees for men and women can share a date; compare their dossier numbers and inspect any children listed with the applicant. A child need not have an individual catalogue notice.

Keep three citations separate: the searchable notice, the **BB/34 decree image**, and the underlying **BB/11 application dossier**. The notice can give a dossier number such as `12345 X 27` without its BB/11 shelfmark. Locate that shelfmark in the Archives nationales finding aids before requesting the file. A digitised decree does not establish that the full dossier is online. Record the decree date, page, dossier number, verbatim identity details and discrepancies. A negative name search covers the catalogue examined, not all naturalisations or other ways of acquiring nationality. The finding aid allows private reproduction under its stated conditions; check reuse terms before publication.

## 1. Civil Registry & Historical Rules (`engine/adapters/fr/ontology.json`)
- **Civil registry (*état civil*)** begins **20 September 1792** (*actes de naissance, mariage, décès* kept by *commune*, deposited at *Archives départementales* after 100 years / *mairies* for recent decades). Before Sept 1792, use parish registers (*registres paroissiaux BMS*).
- **French Republican Calendar (22 Sept 1792 – 31 Dec 1805 / An I–XIV):**
  Convert and verify dates via:
  ```bash
  python -I -X utf8 -m engine date "14 Nivose An VII"
  ```
- **Communicability (*Code du patrimoine*, art. L213-2):**
  - *Actes de décès*: **0-year delay** (immediately public).
  - *Actes de naissance & mariage*: **75-year delay** (or 25 years after death); younger acts require direct filiation proof.

## 2. Finding Indexes & Censuses (*Tables décennales* & *Recensements*)
Compute the exact *tables décennales* 10-year index volumes and 5-year nominative census years (automatically accounting for 1871→1872 and skipped 1916/1941):
```bash
python -I -X utf8 -m engine fr td 1830 1925
```

### Isère and the Dauphiné: CGD indexes
The Centre Généalogique du Dauphiné indexes parish and civil acts on GeneaBank. Search it with `fr cgd` instead of a one-off script. The index is `bap` (baptisms), `mar` (marriages), `dec` (deaths) or `sep` (burials). Names accept the `*` wildcard, and `--commune` repeats:
```bash
python -I -X utf8 -m engine fr cgd mar --husband "GRISOL*" --wife "BAT*" --commune GONCELIN --commune "SAINT PIERRE*" --from 1760 --to 1775
python -I -X utf8 -m engine fr cgd bap --surname "BOURN*" --given JEAN --mother "BIL*" --from 1755 --to 1775
```
The command reads robots.txt first, waits 10 s between requests through the shared brake, and saves each raw result page with its URL as `work/cgd-<index>-<names>-<commune>-<years>-<hash>.html` and `.url`, where the hash of the URL keeps similar searches apart. A network error stops the run, keeps the results so far and exits 1. The site asks robots to visit between 01:00 and 06:45 UT. Outside that window a run makes at most 3 searches and lists the communes it skipped. A hit gives the year and names only. Read the act itself in the AD38 registers before you record it, and cite the CGD page as a finding aid in `log add`.

### GeneaBank coverage catalog (offline cache)
To check which communes, notaries, record types, and year spans are indexed on GeneaBank without hitting the site repeatedly, cache the regional coverage list into `work/geneabank_catalog.sqlite` (or `pracovni/` in unmigrated workspaces):
```bash
python -I -X utf8 -m engine fr geneabank refresh            # or --file path/to/listdatabase.html
python -I -X utf8 -m engine fr geneabank status
python -I -X utf8 -m engine fr geneabank search --dept 38 --place "Saint Etienne" --type mariages --year 1750
python -I -X utf8 -m engine fr geneabank search --dept 38 --type contrats --from 1700 --to 1760 --limit 50
```
`refresh` checks `robots.txt`, downloads through the shared brake, and rebuilds the SQLite index atomically. `search` runs offline with accent-insensitive substring matching on `--place`, `--type`, and `--association`, plus `--dept`, `--country`, `--year` or `--from`/`--to`, and `--limit`. When the cache is present, `fr cgd` also emits a non-blocking warning if a searched commune has no matching coverage for the requested years.

[Telephone directories](../genealogy-places/directories.md#france)

## 3. Downloading Scans from *Archives départementales* (IIIF)
Inspect an IIIF Presentation 2.0/3.0 manifest, generate a `data/volumes.json` entry, or politely download canvases (respecting delay between requests, max 1 worker per archive):
```bash
python -I -X utf8 -m engine fr iiif "<manifest_url>" --volume-id ad69_lyon_n_1850
python -I -X utf8 -m engine fr iiif "<manifest_url>" --out work/scans/ad69_lyon_n_1850 --start 1 --end 5 --delay 3.0
```

**Arkothèque viewers (AD38 Isère `archivesenligne1.archives-isere.fr`, AD04 Alpes-de-Haute-Provence `archives04.fr`, AD83 Var `archives.var.fr/arkotheque/`).** These portals answer `curl` and other scripts with a JavaScript cookie check, so don't fetch them from the shell or with a script, and don't try to get past the check that way. Since 21 December 2026 their firewall also refuses the T3 preview browser on sight ("Attack detected"), so **never open them in a preview tab**. They let a real browser through: the **workspace browser** (below), or the user's own browser. They may show a "click to continue" gate first ("Anti-scraping protection. Move the mouse … or click to continue"). AD38 allows downloads (`allowDownload: true`) and gives full-size views (about 3500 px wide); AD04 and AD83 have not been checked for either yet. AD38 moved to a new viewer in December 2026, and the `url` values in `data/volumes.json` still work.
1. **With the workspace browser** (the owner listed `"workspace-browser"` in `optional_tools` and set `workspace_browser`; `engine browser status` exits 0): take a ticket, then let `fr arko fetch` open the viewer in that browser, fetch full-size views inside the page and write them into the scan folder. It takes a brake turn per view, spaces views at least `--delay` seconds apart (default 6, never under 3), writes JPEGs only, and releases the ticket with the views it fetched:
   ```bash
   python -I -X utf8 -m engine access take ad38 --count 20 --wait 300   # prints "go <ticket> until ..." or "wait <ticket> position P, about ..."
   python -I -X utf8 -m engine fr arko fetch "<viewer_url>" --views 97-116 --dest work/scans/<volume> --ticket <ticket>
   ```
   - Exit 0: done; exit 1: some views `missing` (fetch them again under a new ticket), or the portal answered with an error such as HTTP 500 and the batch ended there.
   - Exit 4: the portal shows its gate and you didn't pass `--click-gate`, or no live allowance covers it, or the gate stayed up after one click, or the page is another kind of check (a CAPTCHA or sign-in: never clicked, ask the user), or the tab left the portal, or the firewall answered the image list or a view with its JavaScript check (the message says "JavaScript bot check"; the viewer itself may have opened normally). For the JavaScript check, tell the user and don't fetch again on your own; [`javascript-check.md`](javascript-check.md) says when the engine may load it once. `--click-gate` doesn't cover it. For the gate, in a workspace whose `project.json` has `"gate_click": "ask"`, ask the user in the question dialog (`AskUserQuestion` in Claude Code, `request_user_input` in Codex). Name the portal and say the gate is the site's anti-scraping check. Offer "I'll click it in the workspace browser" first, then "Let the agent click it for N hours in this workspace". Only on that second answer run `python -I -X utf8 -m engine page gate "<viewer_url>" --allow --hours N --reason "<their answer, quoted>"`, take a new ticket and run `fetch` again with `--click-gate`; it clicks once. Pass `--click-gate` only in the conversation where you recorded that answer, never on an allowance you found already live, and never in a night run. On the first answer, give the user the viewer URL to open in the workspace browser (over its VNC session, for example) and click the gate there; `fetch` already closed its own tab. After their "done", take a new ticket and run `fetch` again without `--click-gate`: the gate's cookie lets it through. Without the key, ask the user to click it, and don't suggest turning the setting on. In a night run, never record an allowance: the work waits.
   - Exit 3: the portal is stopped, or refused us now and `fetch` recorded the stop (step 4). Tell the user; no retry by any route.
   - Never record `--allow` without the user's answer in this conversation, never reuse an answer from another one, and never edit `gate_click`, `optional_tools` or `workspace_browser`, or start or restart the owner's browser. A yes covers one portal: AD38's doesn't cover AD04. A CAPTCHA or a sign-in page is never clicked through.
2. **Without the workspace browser**, tell the user that these portals now need it (the owner turns it on; see the README), or a manual download in their own browser, or FamilySearch microfilm where it covers the register (below). For a manual download, take the ticket and print the downloader script; the user opens the viewer URL in their browser, clicks the gate if shown, and pastes the script into the DevTools console. It downloads one view at a time as `<prefix>-vue-N.jpg`; `fr arko status-js` prints a line the user can run there to see progress. Use a prefix unique to the volume and batch (for example `lt1-b3`):
   ```bash
   python -I -X utf8 -m engine fr arko js "<viewer_url>" --views 97-116 --prefix lt1-b3 --ticket <ticket>
   ```
   Each download ticket serves a single `fr arko js` call; to re-print the script, release it with `access done <ticket> --used 0` and take a new ticket.
3. For a manual download, when the user's status line says `done`, write the list of downloaded files (`fileName` and `path` of each, from the user's download folder) to a JSON file and copy the batch into the scan folder, passing `--ticket` to release the lease. Files are matched by name; nothing is deleted:
   ```bash
   python -I -X utf8 -m engine fr arko collect work/arko-downloads.json work/scans/<volume> --prefix lt1-b3 --views 97-116 --status "done 97:1079897 98:…" --ticket <ticket>
   ```
   With `--status`, each file must have the size the server sent, or its view is listed under `size_mismatch` and not copied. `collect` exits with 1 when a view is `missing` or mismatched. Never number views by download time.
4. **Volume limits and blocks.** On 5 December 2026 AD38's firewall blocked two threads on the same machine (one IP address): it returned a 403 "Attack detected" page of 654 bytes after about 150 views in 20 minutes per thread, at 3.2–3.5 s spacing. The trigger is volume, not only spacing, and the block still held more than 8 hours later. All browser work on AD38 therefore shares one FIFO ticket queue (`engine access take ad38`): at most 20 views per ticket, 30 views per rolling hour across all threads, and a 10-minute pause after each batch (`sources.py`). AD04 (`engine access take ad04`) and AD83 (`engine access take ad83`) share AD38's queue, budget and stops (one Arkothèque group in `sources.py`); take the ticket for the portal you use, and give all three portals to one thread, since a ticket for one blocks the others. AD04's firewall blocked access on 5 December 2026 and reopened on 6 December, so keep to its budget. AD83's viewer sits under `/arkotheque/`; `fr arko js` has not yet been checked on it, so take one view first, and if the infos request fails with 404 (a wrong path, not a block), don't run `fr arko stop`: release the ticket and report it. Don't download from any other Arkothèque portal, by `fr arko` or by hand, until an engine pull request has added it to `sources.py` with the same pacing, since no other is known to be safer. Download only the views you need. Any other download from the portal in a browser tab (a script you wrote, saved viewer screenshots) must take a ticket first (`engine access take ad38|ad04|ad83 --count N`) and release it with `engine access done <ticket> [--used M]`; exit 2 means wait, exit 3 means the portal is stopped. Give `--used` the real number, also above the count (genealogy-core `tickets.md`). AD38's reuse terms allow free private use; showing its images on a public website counts as distribution and needs a free licence (write to the archive first).
   When the status line says `BLOCKED` or `ERROR`, or a page shows "Attack detected" / "Your request has been blocked", stop at once and record it, so every process halts; the downloader never saves the block page as a view:
   ```bash
   python -I -X utf8 -m engine fr arko stop "<viewer_url>" "Attack detected at view 97"
   ```
   Don't retry, don't reach the portal another way (another tool, address or headers), and tell the user. Reading the same register on FamilySearch microfilm (below) is a separate source and is allowed. `brake` lifts the stop after 30 minutes (2 h and 8 h after repeated blocks within 24 h); even then, test with a single view first.

**FamilySearch microfilm when the portal is blocked or has no scans (view-only lease).** FamilySearch filmed many departmental registers. For Isère, the collection is "France, Isère, parish and civil registration, 1540-1900" (`cc=3661061`). Use it when the archive's portal is stopped in `brake`, keeps answering with a block page, or doesn't put the register online. FamilySearch's terms of use (updated 2023-09-01) state that without prior written permission users will not "use any software, technology, or device to perform a bulk download, to scrape content", or "circumvent any of the controls or usage rules". Therefore **never run a scripted bulk downloader against FamilySearch**. Sign-in stays manual in the browser tab (in T3, the preview browser); never fetch FamilySearch from the shell, and if a sign-in page or CAPTCHA appears, ask the user.
1. Find the film in the catalog by place: `https://www.familysearch.org/en/search/catalog/results?count=20&query=%2Bplace%3A%22France%2C%20Is%C3%A8re%2C%20<Commune>%22`. The catalog entry (for example Theys état civil, `koha:726885`) lists each film with its DGS number and contents. Note the original archive cote from the entry's notes.
2. Optionally, under a granted ticket (`engine access take familysearch --use api --count 1`), run a single film-data lookup on a signed-in `www.familysearch.org` tab to map frame numbers to image ark ids (`total` gives the film's frame count):
   ```bash
   python -I -X utf8 -m engine fr fsfilm list-js 008728734 --frames 1200-1210
   ```
   Films often group years by act type: all the births, then the marriages, then the deaths (Theys 1863–1882 is filmed that way).
3. Read frames one by one under a shared FamilySearch viewing lease (1 item = 1 frame, one thread at a time, at most 10 frames per ticket, 60 frames/hour across all threads, 20 s minimum gap between frames, 2-minute pause between leases):
   ```bash
   python -I -X utf8 -m engine access take familysearch --count 5 --wait 300
   python -I -X utf8 -m engine access next <ticket>   # sleeps until the 20 s gap has passed, then prints 1, 2, ...
   # open and read that frame in the FamilySearch viewer
   python -I -X utf8 -m engine access done <ticket> --used 3
   ```
4. If you manually save a frame from the viewer for transcription, each JPEG carries a COM marker such as `film 8728734, frame 01200`, so `fr fsfilm collect` files it cleanly and can release your ticket:
   ```bash
   python -I -X utf8 -m engine fr fsfilm collect work/fs-downloads.json work/scans/fs-008728734 --film 008728734 --frames 1200-1202 --ticket <ticket>
   ```
   Pass `--film` with `--frames`, or a frame of an earlier film with the same number counts as found. Files arrive as `film8728734-frame01200.jpg`. Files without the marker appear under `not_a_frame`; cut-off downloads appear under `truncated` and exit 1.
   If the session expires, ask the user to sign in again (no brake stop). If FamilySearch returns a refusal or rate-limit page (403/429), run `python -I -X utf8 -m engine fr fsfilm stop "HTTP 429 at frame 1200"`, stop, and tell the user.

This route is for reading only. Read the act on the frame, then record it with `record apply` and cite the film image as the source. Cite three things: the image ark URL (`https://familysearch.org/ark:/61903/3:1:…`), the film and frame (`FamilySearch DGS 008728734, frame 1200`), and the original register's archive cote as the catalog note gives it. A filmed register is a direct view of the original, so `doc` confidence applies as it would to the portal's scan. Never edit the FamilySearch tree from this route. The living-person rules in genealogy-fs and genealogy-core still apply.

Downloaded canvases in `work/scans/` are a local working cache only (not served by the web). Whenever you transcribe an act and save it via `record apply`:
1. **Extract every structured detail from the French civil act (*acte d'état civil*):**
   - **Professions & ages** (`occupation`, `age_text`) for parents, spouses, declarant, and witnesses (`cultivateur`, `propriétaire`, `ménagère`, `charron`, `maréchal ferrant`, `gendarme`, etc.).
   - **All participants:** `principal`, `father`, `mother`, `witness` (both *témoins*), `officiant` (*maire / adjoint*), and `mentioned` (declarant if not the father, e.g. uncle or midwife), creating standalone `new_persons` when not yet in the tree.
   - **Domiciles & hamlets (*hameaux / lieux-dits*):** register named hamlets in `data/addresses.json` (`kind: "hamlet"`, `registry upsert addresses`) with IGN/OSM GPS coordinates instead of leaving them in `address_unresolved`, emit `residence` events when domicile differs from the commune or names a hamlet (*hameau de la Combe*, *lieu-dit du Moulin*), and note literacy/signatures (*signe / déclare ne pas savoir signer*) and birth/declaration hours in `detail`.
   - **Marginal notes (*mentions marginales*):** always extract marginal marriages, divorces, legitimations, and deaths as separate structured events (`date_mismatch_note` citing the marginal note).
   - **Name variants & inferred ages:** record acts' exact surname spellings (e.g. simple vs compound *dit*-names) via `person name-variant <person_id> "<variant>" --record <record_id>`, and add approximate `prob` birth events from stated ages for newly discovered parents who have no birth date yet.
   - **Offline blockers & *mairie* leads:** register every post-1902/communicability blocker or *mairie* verification need via `research add`.
   - **Handwriting escalation:** on difficult pre-1792 parish registers (*registres paroissiaux BMS*) or cramped marginal notes, verify uncertain readings with the strongest vision model before writing `doc` facts.
2. **Publish its scan and highlight box** into `sources/<record_id>.jpg` and `crops/<record_id>.jpg` (tracked by Git LFS) plus `record boxes` so the record page displays the archival image with the exact act highlighted:
```bash
python -I -X utf8 -m engine record media work/scans/<dir>/<scan.jpg> <record_id> [x0,y0,x1,y1]
```
A CAPTCHA or anti-bot check may be solved through the `trawl` MCP server within the limits in `genealogy-core/trawl.md`; otherwise ask the user. A block page ("Attack detected", "Your request has been blocked") is a refusal, not a check: stop and record it as above, and never retry it on the same layer. For a public page, only the user can open another layer, as "Choosing an access layer" in `genealogy-core/trawl.md` says; ticketed portals (Arkothèque) follow the steps above.

## 4. Military Records (*Registres matricules* & *Mémoire des hommes*)
For Red Cross prisoner cards (1914-1918) and the Arolsen Archives, see [War records](../genealogy-core/war-records.md).

Calculate the conscription class (*classe de recrutement* = `birth_year + 20`, with WWI early-mobilization notes) and get direct *Mémoire des hommes* + *FranceArchives* links:
```bash
python -I -X utf8 -m engine fr military Dupont 1896 --given Jean --dept 69
```

Mémoire des hommes publishes every name database (WWI and WWII military deaths, war graves, victims of German repression, WWII civilian victims and more) as free CSV files. Download them once, then search offline. With no `--surname`, the search covers every surname and maiden name of the main family component:
```bash
python -I -X utf8 -m engine fr mdh list                       # base keys, and which ones are cached
python -I -X utf8 -m engine fr mdh fetch mpf-14-18 militaires-39-45 victimes-civiles-39-45   # no key: all bases
python -I -X utf8 -m engine fr mdh search --place "Lyon" --born-from 1870 --born-to 1925
```
Fetch only the bases you need: `mpf-14-18` alone unpacks to 1.3 GB. A base whose download stopped halfway is left out of the search until `fetch` finishes it. The search prints one TSV line per hit and a coverage entry per base for `log add`. Use the new host www.memoiredeshommes.defense.gouv.fr; the old `sga.` host returns 403.

`fr classe` gives the conscription class and the series to search, from a birth year or from an age stated in a record (two possible birth years, so two classes). A French class is the birth year + 20, and the man registered in the département where he lived at 20. An Italian class (*classe di leva*) is the birth year itself, and the ruoli are kept by the military district of birth. With `--place`, the command reads the birthplace from `data/places.json`: its country picks the rules and, for France, its INSEE code gives the département. Other countries are refused.
```bash
python -I -X utf8 -m engine fr classe --born 1911 --place pl_lyon
python -I -X utf8 -m engine fr classe --age 30 --on 1941-06-09 --country it
```

### Registres matricules
A man's *registre matricule* is filed under his class (birth year + 20) and the recruiting bureau of the département where he lived at 20, not where he was born. Find his number (*numéro matricule*) in the alphabetical *répertoire* of the class and bureau first, then open the register volume that holds that number. Mémoire des hommes's `registres-matricules` base (`fr mdh`) indexes some registers too.

#### Portals hosted by Naoned: AD69 Rhône (série 1RP, 3 P, 3 Q) & AD73 Savoie
Both Archives du Rhône (`archives.rhone.fr`, `ad69`) and Archives de la Savoie (`archives.savoie.fr`, `ad73`) are hosted by Naoned, and `fr ligeo` reads them. Since 22 December 2026 both can answer a script with a JavaScript check ("Vérification de votre navigateur"). `fr ligeo` then exits 4: send no more script requests there (on both, follow-up requests got HTTP 403), and run `engine page layers <site>`. The home pages of both open in the workspace browser without a click (on AD73 the check cleared by itself); search and scans are untested there. An agent's browser on these sites still needs the user's yes to the `browser` layer (`genealogy-core/trawl.md`). Use `fr ligeo`, which routes every request through the shared `brake` at 1 request per 3 s and handles the `/visualizer/api` quirk (JSON `list` when `start == 0`, string-keyed `dict` when `start > 0`):
```bash
python -I -X utf8 -m engine fr ligeo search ad73 "cadastre"
python -I -X utf8 -m engine fr ligeo record https://archives.rhone.fr/ark:/28729/<ark>
python -I -X utf8 -m engine fr ligeo views https://archives.savoie.fr/ark:/<naan>/<ark> --start 90 --end 95 --out work/scans/<dir>
```
AD01 Ain (`www.archives.ain.fr`) and AD31 Haute-Garonne (`archives.haute-garonne.fr`) serve a JavaScript anti-bot challenge (*"Making sure you're not a bot!"*) and are script-banned in `sources.py`. Their `robots.txt` asks for 5 s between requests and disallows result pages and image views. On 22 December 2026 both answered agent browsers with HTTP 403, a refusal: stop and ask the user to open the page in their own browser; `engine page layers` says when a lower layer may try again.

AD42 Loire (`archives.loire.fr`, `ad42`) is browser-only with the user's yes, at 6 s per page: it answers scripts with HTTP 403, and its `robots.txt` disallows searches, result pages and image views. Its terms of use don't mention automated access. Publishing its images needs AD42's signed reuse licence. Cite as "Archives départementales de la Loire, <cote>".

For AD69 *registres matricules* (série 1RP), fetch the addresses below that `fr ligeo` doesn't cover through the brake, never with raw `curl` (`genealogy-core/trawl.md` gives the command):
1. The inventory PDF `https://archives.rhone.fr/media/e4429d7c-b3d8-4a56-a15c-94c0af9eee61.pdf` maps class, bureau (Lyon Nord, Lyon Sud, Lyon Central ...) and number range to the cote (for example `1RP3011`).
2. The classification plan API lists the volumes in cote order: `https://archives.rhone.fr/api/classificationPlan/v1/children/<id>` with `Accept: application/json`. The répertoires are under `de2cbec9-55c7-4da3-8144-4fa41080b96b_45d937ef-d6cf-4749-9bc5-d6d980bdd201`, the registers under `0fc83133-7d4a-4076-9d70-ec30d8fe8069_45d937ef-d6cf-4749-9bc5-d6d980bdd201`. Each child carries an ark.
3. `https://archives.rhone.fr/record/28729/<ark>/content` shows a volume's cote and dates; check the cote before you read.
4. `https://archives.rhone.fr/visualizer/api?arkName=<ark>&start=<a>&end=<b>&group=0` returns the views from index `a` to `b` (0-based). Each view's `url` is the HTML viewer page; the full-resolution scan is `location.original` (`https://archives.rhone.fr/images/<uuid>.jpg`), which `fr ligeo views --out` downloads and checks for JPEG bytes. A range that starts past the volume's end gets HTTP 400 (a view outside it can also come back without a `uuid`); `--out` stops there, so `--end` may overshoot. To find the last view by hand, test single indexes by binary search.
5. Registers from class 1931 onward (for example `1RP3011`) are not online: the viewer shows only the inventory PDF. Their répertoires are online, so read the répertoire for the number, then log the register with `access: on_request` and ask the archive for a copy.

The ids above were read on 7 December 2026. If one returns 404, open the 1RP series from the portal's search page in a browser and read the new id from its address.

## 5. Drafting *Mairie* Civil Registry Requests
For a death after 1970, find the act number in the INSEE death file first, and look for a press notice and a grave (`genealogy-core/graves-and-notices.md`).

Generate a polite French request letter/email with automatic legal basis and Republican date conversion (always confirm with the user before sending!):
```bash
python -I -X utf8 -m engine fr mairie --commune "Lyon" --departement "Rhone (69)" --kind birth --name "Jean Dupont" --date "14 Nivose An VII"
```

## 6. Geocoding French Communes (INSEE → GPS)
Populate latitude/longitude for French places in `data/places.json` from official 5-digit INSEE codes (`geo.api.gouv.fr`):
```bash
python -I -X utf8 -m engine fr geocode
```

### Surname counts (INSEE *Fichier des noms*)
The lineage pages' surname maps use INSEE's births by surname and département, 1891–2000. Download `noms2008dep_txt.zip` and `noms2008nat_txt.zip` from https://www.insee.fr/fr/statistiques/3536630, unzip them, then run `python -I -X utf8 -m engine surname import fr-insee --dep noms2008dép_txt.txt --nat noms2008nat_txt.txt`.

## 7. Safe Offline Geneanet Comparison (Zero Scraping)
Never scrape Geneanet web pages (`geneanet.org` and `gw.geneanet.org` are script-banned in `sources.py`). When the user can export a `.ged` file (their own tree or a shared export), run the safe read-only diff (protects `doc`-verified local facts):
```bash
python -I -X utf8 -m engine fr geneanet-diff work/geneanet_export.ged --surname Dupont
```
Other users' trees grant `Visitor` access only and cannot be exported as GEDCOM. Automated browsers trigger Cloudflare Turnstile on nearly every Geneanet search query and every `gw.geneanet.org` page, even through the in-page "Edit search" form. For broad searches, ask the user to search in a normal browser and share the hits; when checking a known GeneWeb tree for a few surnames, open all `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` tabs together so the user can confirm Cloudflare in one pass. The `trawl` MCP server may read single Geneanet pages within the limits in `genealogy-core/trawl.md`, never search sweeps. With the `trawl` MCP server you can read a known GeneWeb tree yourself: `extract` on `https://gw.geneanet.org/<user>?lang=en&m=N&v=<Surname>` (items `li:has(a[href*="p="])`, `maxItems` up to 100 since the default is 25) lists the tree's people with that surname, but person pages (`?lang=en&n=<surname>&p=<given>`) often don't come through: `read` returns only the tree owner's header and sources, and `scrape` cuts off before the person's data. Ask the user to open those few pages in a normal browser. Through `trawl`, open only `m=N` or `m=P` lists: the tree host's `robots.txt` allows those and person pages, and disallows every other `m=` mode (ancestors, descendants, relationship, in-tree search) and other views such as `/pdf/`, `/treeprint/`, `type=graph`, `color=` and `templ=`, so don't follow those links. For a single search, `read` `https://en.geneanet.org/fonds/individus/?go=1&nom=<Surname>&prenom=<Given>&size=20` (without `go=1` Geneanet drops the query and shows only the form). A free account shows no more detail per hit than a signed-out search, and `trawl` cannot sign in anyway. Premium-only details (parish, parents) come back as scrambled text; never transcribe them. Run searches one at a time, never as a sweep. Geneanet caps signed-out visitors at roughly 25 page views per IP, and every thread shares the one `trawl` IP. Plan about 12 targeted searches or page views per session, and keep only one thread on Geneanet at a time. Once the cap is hit, every request redirects to `https://<lang>.geneanet.org/connexion/?from=view_limit_redirect`; spacing requests out does not prevent it, and when it resets is unknown. Treat that redirect as a refusal: stop, record it with `python -I -X utf8 -m engine brake stop geneanet.org "view limit"`, don't retry, and don't sign in to get around it. Treat hits from other users' trees as unverified leads until confirmed on primary archive scans (`doc`).
