---
name: archives-cz
description: "Czech archive research. Use for regional parish registers, civil records, Prague archives, and archive tools for SOA Trebon, ARON, AHMP, Porta Fontium, and eBadatelna."
---

# Czech archive research

## Find the register

1. Identify the village, historical parish, denomination, and year. Check alternate Czech and German names and the parishes that served the village at the time.
2. Choose the archive by locality. Start with the Třeboň Digital Archive for its South Bohemian holdings, eBadatelna for the State Regional Archives in Prague, ARON for the State Regional Archives in Hradec Králové, or the Prague City Archives for Prague. Check Porta Fontium for western Bohemian and Bavarian collections. [Třeboň](https://digi.ceskearchivy.cz/) · [eBadatelna](https://ebadatelna.soapraha.cz/) · [ARON](https://aron.vychodoceskearchivy.cz/) · [Prague City Archives](https://digi.ahmp.cz/) · [Porta Fontium](https://www.portafontium.eu/)
3. Browse the relevant *matrika narozených* (births), *oddaných* (marriages), or *zemřelých* (deaths). Start with an index if available, then verify the entry and record the shelfmark, image, and house number. For books still held by a registry office, find the responsible *matriční úřad* and check its request procedures.
4. For SOA Plzeň and West Bohemian district archive land books and urbariums (*gruntovní/pozemkové knihy*, *urbáře* under Porta Fontium's *Úřední knihy*, URL `.../amtsbuch/<archive>/<fond>/<book>`), pass the book URL or `<archive>/<fond>/<book>` directly to `portafontium.py` (`info`, `scan`, `link`, `volume`) to download full-resolution IIIF scans instead of screenshotting the browser, and read dense 18th-century hands in 3–4 line contrast-stretched strips.

## Principles
1. **Polite traffic limits:** At most ONE downloading worker per archive portal at a time. Space page-by-page browsing by ~10 seconds. Stop immediately on HTTP `403`, `429`, `503`, or rate-limit notices.
2. **Never bypass anti-bot protection:** If an archive or cadastre shows a CAPTCHA, open it visibly for the user to solve and resume only after confirmation.
3. **Check volume history first:** Before opening a parish book, run:
   ```bash
   python -I -X utf8 -m engine report volume <volume_id>
   ```
   to see which scans have already been checked.
4. **Read scans carefully:** Always use the strongest vision-capable model (never lightweight text models) in a short helper context that returns the transcription text, keeping main conversation context lean.
5. **Record everything read:** Every transcribed entry goes into canonical data via `engine record apply` (even non-relatives / excluded homonyms, marked clearly so nobody re-reads the same page) and every attempt is logged via `engine log add`.
6. **Regional historical rules (`engine/adapters/cz/ontology.json`):** Keep in mind civil registry milestones (Bohemia civil marriage from 1870, house numbering from 1770/1771, parish boundary shifts tracked in `data/places.json → jurisdictions[]`).
