# French archive research

A researcher can check which records survive, find the relevant office and compare leads with the tree. Extend the existing French CLI and installed research guides. Keep the web app, canonical data and existing commands unchanged. Use Python's standard library. All new searches work offline. The researcher opens linked archives under their existing access rules.

## Find a source

Ship a versioned catalogue with the package. Each entry identifies the holder, place or jurisdiction, period, record type, evidence URL and date checked. Track image availability separately from name indexing. A directory link alone proves neither. Keep national census years as a reference and overlay local evidence.

Start with the [Isère census inventory](https://archives.isere.fr/sites/isere-archives-fr/files/inline-files/Num_recensements_pop_internet_0.pdf) across communes and the [department's exceptions](https://archives.isere.fr/page/recensements-de-population). Preserve municipal copies independently of gaps in the prefectural collection. Flag suspect dates for inspection. Never infer destruction from omission. Support historical names and distinguish ambiguous places by department or code.

- `fr coverage PLACE --kind census` shows years online, offline, known missing or unknown, with evidence and optional year bounds.
- `fr sources` filters by place, department, period, collection, holder type and name indexing. Include verified municipal archives, CGD and other societies, Protestant registers and parish lists, as well as national and departmental finding aids. State geographic limits in results.
- `fr explain TEXT` expands common French genealogical abbreviations and symbols in citations, preserves the original and marks ambiguous readings.

## Follow an archival lead

Use the catalogue for three guided searches. Return source links, search terms, steps, evidence to capture and gaps. Give office names only where historical jurisdiction is documented. Start with [Paris fiscal collections](https://archives.paris.fr/archives-numerisees/archives-fiscales), Isère finding aids and verified French port collections. These are guided searches of archival material. Automatic handwriting recognition and bulk portal downloads fall outside this change.

- `fr succession` takes residence, period and surname. Follow the registration office's table to the declaration using date and reference. Accept a local transcription with heirs, relationships, residences and property. Compare named heirs against relatives of a specified tree person. List agreements, conflicts, possible new relatives and ambiguous matches with their evidence. Never infer death or disinheritance from an omitted heir.
- `fr property` takes place, period and owner or parcel. Trace cadastral plans and matrices to transfers, mortgage references and deeds. Keep ownership separate from residence.
- `fr emigration` takes surname, period and optional port and destination. Suggest relevant passport, passenger and crew collections and destination records, with name variants and corroborating details. Distinguish intended travel from recorded arrival.

## Search deaths locally

Keep the existing matchID guidance for individual queries. For repeated searches, import official [INSEE fixed-width files](https://www.data.gouv.fr/fr/datasets/fichier-des-personnes-decedees/) supplied locally into a separate SQLite database under ignored pracovni/. Stream records, preserve codes and act numbers as text, handle partial dates and foreign births, report malformed lines by number and deduplicate overlapping files. Store source provenance and registration periods. Registration can follow death in a later year.

`fr insee search SURNAME --birth YEAR` returns candidates with birth and death details and act references. `fr insee match --tree` checks people with no recorded death who could have lived since 1970. Use indexed name and date searches, explain mismatches and keep ties visible. Require agreement on birth date and place for a strong match. Never promote a hit to a documented fact. Keep output local, exclude the index from exports and explain INSEE redistribution objections in the guide.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
| --- | --- | --- | --- | --- | --- |
| Local INSEE cache | fr insee import | fr insee status and search | Import additional files or rebuild from replacement files | fr insee clear with explicit confirmation | Replace atomically. Clear only the managed cache. Preserve input files and tree records. |

The catalogue ships with the engine. Researchers retain their own transcription files. Reports go to standard output. No new persistent research objects or automatic tree writes.

## Done when

- Installed commands and skills can find the catalogue outside the checkout. CLI help and README show runnable examples and coverage limits.
- Goncelin lists 1851, 1896, 1901 and 1906 online. An unlisted year stays unknown without stronger evidence. Tests cover municipal exceptions, reading room access, name indexing and ambiguous places.
- Each guided search returns a cited route for a covered example and explains missing coverage elsewhere. A synthetic succession identifies a known heir, a possible new heir and a tie without changing the tree.
- Citation tests preserve unknown text. Directory filters distinguish municipal holdings, society indexes and parish material.
- Synthetic INSEE tests cover repeated imports, failed replacement, partial dates, foreign births, search, conflicting and tied tree candidates, status and safe removal. No tests require network access or private data.
- The full repository gate passes with `uvx --from pytest pytest -q`. Cross-family review covers the branch and security checks include local file handling and personal data.
