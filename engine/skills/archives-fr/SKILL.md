---
name: archives-fr
description: "French archive research. Use when working with Archives departementales (IIIF), FamilySearch microfilm frames when a portal is blocked, tables decennales, 5-year censuses, FranceArchives/Memoire des hommes, mairie civil registry requests, Republican calendar dates, or offline Geneanet GEDCOM diffs."
---

# French Archival Research (`adapters/fr`)

Folder names below are the English ones (`work/`, `sources/`, `crops/`); a workspace not yet migrated uses `pracovni/`, `zdroje/` and `vyrezy/` instead (see genealogy-core).

## Find the archive

Identify the *commune*, its department, and the event year. Search the relevant *Archives départementales* for *état civil*, *registres paroissiaux*, or *recensements*. Use FranceArchives to locate catalogs and archive offices. For example, the Archives d'Alsace has a dedicated portal for its holdings. [FranceArchives](https://francearchives.gouv.fr/) · [Archives d'Alsace](https://archives.alsace.eu/)

Open the relevant annual or ten-year index when available, then use its date or act number to read the full register entry. Cite the archive, commune, register reference, act number or page, and stable link. If the event is too recent for the online collection, check the holder's access and copy request instructions.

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

## 3. Downloading Scans from *Archives départementales* (IIIF)
Inspect an IIIF Presentation 2.0/3.0 manifest, generate a `data/volumes.json` entry, or politely download canvases (respecting delay between requests, max 1 worker per archive):
```bash
python -I -X utf8 -m engine fr iiif "<manifest_url>" --volume-id ad69_lyon_n_1850
python -I -X utf8 -m engine fr iiif "<manifest_url>" --out work/scans/ad69_lyon_n_1850 --start 1 --end 5 --delay 3.0
```

**Arkothèque viewers (AD38 Isère, `archivesenligne1.archives-isere.fr`).** These portals answer `curl` and other scripts with a JavaScript cookie check, so don't fetch them from the shell and don't try to get past the check. Download through a browser tab instead (in T3, the preview browser). The archive allows downloads (`allowDownload: true`), and you get full-size views (about 3500 px wide), which read better than viewer screenshots.
1. Open the volume's viewer URL (the `url` in `data/volumes.json`) in a browser tab.
2. Print the downloader script, then run it in that tab (`preview_evaluate`). It returns at once and downloads one view at a time (default 6 s apart, never under 3 s) as `<prefix>-vue-N.jpg`. Use a prefix unique to the volume and batch (for example `lt1-b3`), so an old download of another volume can't be filed by mistake:
   ```bash
   python -I -X utf8 -m engine fr arko js "<viewer_url>" --views 97-116 --prefix lt1-b3
   python -I -X utf8 -m engine fr arko status-js   # run its output in the tab to see progress: "done 97:1079897 98:…"
   ```
3. When the status says `done`, save the `downloads` list from `preview_status` (each entry has `fileName` and `path`) to a JSON file and copy the batch into the scan folder. Files are matched by name; when a name was downloaded twice, the latest one wins. Nothing is deleted:
   ```bash
   python -I -X utf8 -m engine fr arko collect work/arko-downloads.json work/scans/<volume> --prefix lt1-b3 --views 97-116 --status "done 97:1079897 98:…"
   ```
   The T3 preview browser keeps only its 20 most recent downloads, so a batch holds at most 20 views. Collect each batch before you start the next one; the script refuses to start while a batch is still running. Pass the status line as `--status`: each file must then have the size the server sent, or its view is listed under `size_mismatch` and not copied. `collect` exits with 1 when a view is `missing` or mismatched; download it again with a new prefix. Never number views by download time.
4. **Volume limits and blocks.** On 5 December 2026 AD38's firewall blocked two threads on the same machine (one IP address): it returned a 403 "Attack detected" page of 654 bytes after about 150 views in 20 minutes per thread, at 3.2–3.5 s spacing. The trigger is volume, not only spacing, and the block still held more than 8 hours later. `fr arko js` therefore books each batch in the machine-wide `brake` budget and refuses a batch while the portal is stopped, within 10 minutes of the previous batch, or when it would pass 30 views in the last hour, for all threads together (`BROWSER_LIMITS` in `brake.py`). Don't download from any other Arkothèque portal, by `fr arko` or by hand, until an engine pull request has added it to `LIMITS` and `BROWSER_LIMITS` with the same pacing, since no other is known to be safer; `brake book` alone would give it the loose default budget. Download only the views you need. Any other download from the portal in a browser tab (a script you wrote, saved viewer screenshots) books its views first with `python3 -I -X utf8 vendor/engine/cli.py brake book <viewer_url> <views>`, which draws on the same budget; exit 2 means wait, exit 3 means the portal is stopped. AD38's reuse terms allow free private use; showing its images on a public website counts as distribution and needs a free licence (write to the archive first).
   When the status line says `BLOCKED` or `ERROR`, or a page shows "Attack detected" / "Your request has been blocked", stop at once and record it, so every process halts; the downloader never saves the block page as a view:
   ```bash
   python -I -X utf8 -m engine fr arko stop "<viewer_url>" "Attack detected at view 97"
   ```
   Don't retry, don't reach the portal another way (another tool, address or headers), and tell the user. Reading the same register on FamilySearch microfilm (below) is a separate source and is allowed. `brake` lifts the stop after 30 minutes (2 h and 8 h after repeated blocks within 24 h); even then, test with a single view first.

**FamilySearch microfilm when the portal is blocked or has no scans.** FamilySearch filmed many departmental registers. For Isère, the collection is "France, Isère, parish and civil registration, 1540-1900" (`cc=3661061`). Use it when the archive's portal is stopped in `brake`, keeps answering with a block page (AD38 still said "Attack detected" on its first request on 6 December 2026), or doesn't put the register online. It needs a FamilySearch account signed in to the browser tab (in T3, the preview browser). FamilySearch refuses scripts, so the engine only prints scripts to run in that tab. Never fetch it from the shell. If a sign-in page or CAPTCHA appears, ask the user.
1. Find the film in the catalog by place: `https://www.familysearch.org/en/search/catalog/results?count=20&query=%2Bplace%3A%22France%2C%20Is%C3%A8re%2C%20<Commune>%22`. The catalog entry (for example Theys état civil, `koha:726885`) lists each film with its DGS number and contents. Note the original archive cote from the entry's notes.
2. On a `www.familysearch.org` tab, run the frame-list script and save the JSON it returns to a file. `total` gives the film's frame count:
   ```bash
   python -I -X utf8 -m engine fr fsfilm list-js 008728734 --frames 1200-1210   # prints the script; it returns {dgs, total, frames, unresolved}
   ```
   Films often group years by act type: all the births, then the marriages, then the deaths (Theys 1863–1882 is filmed that way). Use the contents note and a few probe frames to find a year before you download a batch.
3. Print the downloader script. It writes the URL of the batch's first full image (`…/deepzoomcloud/dz/v1/3:1:…/dist.jpg`, about 3200×2500 px, greyscale) to stderr. Navigate the tab to that URL, because the image host refuses cross-origin fetches from `www.familysearch.org`. Then run the script there. It downloads one frame at a time as `<prefix>-fN.jpg`, 5 s apart by default and never under 4 s:
   ```bash
   python -I -X utf8 -m engine fr fsfilm js work/fsfilm-008728734.json --frames 1200-1210 --prefix theys-b1
   python -I -X utf8 -m engine fr fsfilm status-js   # "done 1200:812345 1201:…"
   ```
4. Each JPEG carries a COM marker such as `film 8728734, frame 01200`, so `collect` names the files from their content, whatever names the browser gave them. Save the `downloads` list from `preview_status` to a JSON file, or point `collect` at the downloads folder:
   ```bash
   python -I -X utf8 -m engine fr fsfilm collect work/fs-downloads.json work/scans/fs-008728734 --film 008728734 --frames 1200-1210
   ```
   Pass `--film` with `--frames`, or a frame of an earlier film with the same number counts as found.
   Files arrive as `film8728734-frame01200.jpg`. With `--frames`, `collect` copies only those frames. Files without the marker, such as an error page, appear under `not_a_frame`. Files without the JPEG end marker, from a download that was cut off, appear under `truncated` and aren't copied. A missing or cut-off frame makes the command exit 1. Download it again in a new batch.

Pacing follows the Arkothèque rules: one worker, only the frames you need, and at most 20 frames per batch, because the T3 browser keeps only its 20 most recent downloads. `fr fsfilm js` books each batch in the machine-wide FamilySearch budget (`BROWSER_LIMITS` in `brake.py`), the same one `brake book familysearch.org <views>` draws on, so frames booked either way count for both. It refuses a batch until the previous one has had time to finish (its frames times the delay, plus 30 s, and at least 2 minutes after the previous `js` batch), or when the batch would pass 120 frames in the last hour for all threads together (exit 2: wait). While FamilySearch is stopped, `js` exits 3. Run the script as soon as `js` prints it, because the booking starts when it prints. Any other FamilySearch download in a browser tab books its views first with `python3 -I -X utf8 vendor/engine/cli.py brake book familysearch.org <views>` (the bare domain, so older copies of the engine count it too). Such a booking counts toward the hour but doesn't hold off a `js` batch, so don't run one while a `js` batch is downloading, and the other way round. When the status says `SIGNED OUT`, the session expired: sign in again in the browser, with no brake stop. The failed batch still holds its pause and its frames count toward the hourly limit, so the next batch may have to wait. When it says `BLOCKED` or `ERROR`, or the site shows a refusal or rate-limit page, run `python -I -X utf8 -m engine fr fsfilm stop "HTTP 429 at frame 1200"`, stop, and tell the user.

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
Never bypass CAPTCHAs or archive anti-bot gates; ask the user if one appears.

## 4. Military Records (*Registres matricules* & *Mémoire des hommes*)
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

#### AD69 Rhône (série 1RP)
The Archives du Rhône portal (archives.rhone.fr) answers scripts. Send every request through the brake (`python3 -I -X utf8 vendor/engine/cli.py brake curl ...`), which holds the site to 1 request per 3 s, and fetch only the views you need.
1. The inventory PDF `https://archives.rhone.fr/media/e4429d7c-b3d8-4a56-a15c-94c0af9eee61.pdf` maps class, bureau (Lyon Nord, Lyon Sud, Lyon Central ...) and number range to the cote (for example `1RP3011`).
2. The classification plan API lists the volumes in cote order: `https://archives.rhone.fr/api/classificationPlan/v1/children/<id>` with `Accept: application/json`. The répertoires are under `de2cbec9-55c7-4da3-8144-4fa41080b96b_45d937ef-d6cf-4749-9bc5-d6d980bdd201`, the registers under `0fc83133-7d4a-4076-9d70-ec30d8fe8069_45d937ef-d6cf-4749-9bc5-d6d980bdd201`. Each child carries an ark.
3. `https://archives.rhone.fr/record/28729/<ark>/content` shows a volume's cote and dates; check the cote before you read.
4. `https://archives.rhone.fr/visualizer/api?arkName=<ark>&start=<a>&end=<b>&group=0` returns the views from index `a` to `b` (0-based) with their image URLs. Keep `start` and `end` inside the volume: to find its last view, test single indexes by binary search (a view outside the volume returns no `uuid`).
5. Registers from class 1931 onward (for example `1RP3011`) are not online: the viewer shows only the inventory PDF. Their répertoires are online, so read the répertoire for the number, then log the register with `access: on_request` and ask the archive for a copy.

The ids above were read on 7 December 2026. If one returns 404, open the 1RP series from the portal's search page in a browser and read the new id from its address.

## 5. Drafting *Mairie* Civil Registry Requests
Generate a polite French request letter/email with automatic legal basis and Republican date conversion (always confirm with the user before sending!):
```bash
python -I -X utf8 -m engine fr mairie --commune "Lyon" --departement "Rhone (69)" --kind birth --name "Jean Dupont" --date "14 Nivose An VII"
```

## 6. Geocoding French Communes (INSEE → GPS)
Populate latitude/longitude for French places in `data/places.json` from official 5-digit INSEE codes (`geo.api.gouv.fr`):
```bash
python -I -X utf8 -m engine fr geocode
```

## 7. Safe Offline Geneanet Comparison (Zero Scraping)
Never scrape Geneanet web pages. Instead, ask the user to export a `.ged` file and run the safe read-only diff (protects `doc`-verified local facts):
```bash
python -I -X utf8 -m engine fr geneanet-diff work/geneanet_export.ged --surname Dupont
```
