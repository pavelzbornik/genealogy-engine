# Czech, Italian and Austrian archive research

Researchers need to know where a record might survive, who is worth looking up and what evidence would distinguish a namesake. Extend the Italian CLI and add cz and at command groups. Share the catalogue, evidence comparison and report formats. Keep national rules and citations with each country's data. Three independent implementations would duplicate the same uncertainty and evidence checks. A national death database would require named exports we have yet to verify.

## Commands

Each country exposes these JSON reports. Place and date filters use the original spelling, optional district, and inclusive year bounds. A catalogue query works without a tree. Tree comparisons open the local database read-only. Report malformed input with its location and return a nonzero exit status.

| Command | Result |
| --- | --- |
| sources and coverage | Find collections by kind, historical place and period. Cite the custodian, reference, URL, language, access conditions and verified dates. Separate individual years, series spans, known gaps and unknowns. |
| residence | List accepted residence events and relevant household sources. Show missing evidence and recorded prior searches separately. Compare dated household transcriptions by address and person, showing arrivals, departures and ambiguous identities. Co-residence alone establishes no relationship. |
| succession | Resolve the court or archive by date and last address. Show what to request. Compare a local heir transcription against relatives using French comparison semantics, including possible new heirs, ties and conflicts. |
| property | Follow a house or parcel through cadastral district, land book, transfer or mortgage and deed. Return local terms, required identifiers and the next lookup. |
| emigration | Connect departure, destination and dated cross-border routes. Retain the original place wording and flag competing jurisdictions. |
| explain | Expand local shorthand in context, preserving the citation, unknown terms and alternative readings. Distinguish page, image, volume and inventory number. |
| index | Search permitted local text or CSV and match against the tree offline. Each candidate carries its source location, evidence for and against, and uncertainty. |

Use dated aliases such as Prag/Praha, Wien/Vídeň and Triest/Trst/Trieste. Distinguish parish, court, municipality and legal domicile. Ask for disambiguation when needed. A broad historical country label cannot identify a village. Return only applicable regional guidance when local holdings are unknown. Mark scans, searchable names, OCR, inventories, reading room, paid access and requests separately.

## Initial sources and practical workflows

* Czechia. Connect [Prague police registrations](https://digi.nacr.cz/prihlasky2/) to the [municipal population register](https://www.ahmp.cz/index.html?mid=83). A research queue distinguishes uncovered people from those with an identifiable earlier search. Unknown log coverage stays explicit. Include [district probate](https://www.ahmp.cz/index.html?mid=142) with the 1883 jurisdiction change, [Brno census and directories](https://archiv.brno.cz/digitalni-badatelna), [Opava](https://www.archives.cz/web/digitalni_badatelna/), Jewish registers, cadastral maps, land books, domicile and passport leads.
* Italy. Use [Trieste household series](https://archiviodistatotrieste.it/servizi/guida-alle-ricerche/ricerche-anagrafiche/), the 1924 transition, [Trentino gaps](https://www.natitrentino.mondotrentino.net/I-registri-parrocchiali/I-registri-mancanti), Aosta municipal inventories, wills, succession declarations, [Florence mortgages](https://archiviodistatofirenze.cultura.gov.it/asfi/fileadmin/risorse/allegati_inventari_on_line/Amm_registro_aziende_riunite.pdf) and [CISEI](https://www.ciseionline.it/2012/index.asp). Reuse holdings, inventory and rubrica. Add an Italian residence queue for people whose known dates and places overlap municipal holdings, including missing birth or baptism evidence. Generate an editable Italian request on stdout with series, reference, date window and placeholders. Add an it military queue by verified Ivrea district, birth class and index initial. Explain uncertain eligibility and never infer service.
* Austria. Connect [Vienna death registers](https://www.geschichtewiki.wien.gv.at/Totenbeschauprotokoll) to [probate, address and registration records](https://www.wien.gv.at/bildung/wiener-stadt-landesarchiv-recherche-nach-personen). Include event-specific 1938 and 1939 civil registration changes, historical cadastral records, Grundbuch restrictions, [Trieste passenger lists and settlement indexes](https://www.oesta.gv.at/benutzung/Recherche-zu-Hause/forschungshinweise/allgemeines-verwaltungsarchiv.html). Use [Lehmann directories](https://www.digital.wienbibliothek.at/wbrobv/periodical/titleinfo/2316398) as the first OCR source.

## Evidence and privacy

Read user-supplied files in place. Document a common CSV schema with source reference, record type, name, optional date and precision, address, occupation, spouse and parents. Preserve raw readings. Keep death, burial, notice and directory appearance separate. Normalize spelling for retrieval only. Compare known life intervals, age, address and supporting details. Report ambiguous and truncated results explicitly. A surname alone cannot establish identity. Vienna OCR carries a repeated surname across dash entries only within the same unambiguous list. Reset on page, column and section boundaries.

No persistent index or new stored objects. Users manage their input files and saved drafts directly. No tree edits, website changes, automated requests, restricted retrieval or new portal scraping. Matricula references are manual only. Keep the existing downloader outside these new workflows. Public tests use synthetic people and household data. Keep private validation separate from the repository.

## Done when

* All seven capabilities work under cz, it and at from an installed wheel. Existing French and Italian commands retain their behavior. Guides include examples, source links and access limits.
* Prague tests separate documented residence, missing evidence, previous searches and unknown search history. Brno 1910 is physical only. Probate tests cover changed courts, ties and a potential new heir.
* A municipal series spanning 1858 to 1882 yields an unsent request and eligible candidates without claiming annual scans. Ivrea tests distinguish covered and unsupported classes. The Florence inventory example retains the estate reference and page.
* Vienna tests recover a dash entry, reject an impossible age and leave an uncorroborated adult match tentative. A post-1920 death does not point to the earlier death series. Cross-border searches, property identifiers, ambiguous abbreviations and household moves have regression tests.
* Offline tests exercise malformed input, missing dates, duplicate names, result limits and unchanged tree data. Run the full repository gate and repeat the two private workspace trials in isolation. Compare leads with the earlier trials, explain differences and verify unchanged family files. Send no archive requests.
