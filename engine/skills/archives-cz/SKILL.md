---
name: archives-cz
description: "Czech and Austrian archive research. Use when locating parishes, downloading scans from SOA Trebon, ARON, AHMP, Porta Fontium, eBadatelna, Matricula, or handling archive rate limits and CAPTCHAs."
---

# Czech & Austrian Archival Research (`adapters/cz`)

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
