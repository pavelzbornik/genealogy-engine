# Researching Czech, Italian and Austrian families

Use the engine prefix for your workspace. Examples below show the installed CLI. Each command prints JSON. The new reports work offline and never send a request. Running the suggested `it rubrica` or `it inventory` command separately can download and cache archive files. Run `sync` first for reports that read the tree. Keep the output private.

## Matricula consent

Matricula's [terms](https://data.matricula-online.eu/de/nutzungsbedingungen/) prohibit automated retrieval of images and metadata. Explain this before asking the user which records to read, with which tool and for how long. Without consent, give the user the link for manual reading.

1. Run `engine page layers matricula-online.eu` in the workspace root. Each tool needs its own permission. Choose `reader`, `trawl`, `browser` or `script`. The script allowance applies to all scripts using the brake from this workspace, including the adapter. A robots override is separate.
2. Record an explicit yes with `engine page layers matricula-online.eu --allow <layer> --hours 2 --reason "<quoted answer>"`. Add `--source chat` for the user's own message in this conversation. Follow the [consent rules](../engine/skills/genealogy-core/trawl.md). Unattended runs cannot use an allowance.
3. Check `engine page layers matricula-online.eu --check <layer>` before use. Browser scans also require [access tickets](../engine/skills/genealogy-core/tickets.md). For scripts run `python -I tools/matricula_img.py <book-url> info` or `python -I tools/matricula_img.py <book-url> <page> <output.jpg>` from the workspace root. Use public links only. Never copy session credentials.
4. Stop on refusal and tell the user. Record results with `--note`. End permission early with `engine page layers matricula-online.eu --clear <layer>`.

## Find a collection

```sh
genealogy-engine cz sources --place Prag --kind residence
genealogy-engine cz coverage Brünn --from 1910 --to 1910
genealogy-engine it coverage Triest --from 1912 --to 1914
genealogy-engine at explain 'WStLA KG 3 EZ 12 fol. 8'
```

All three groups support the same reports. Each source supplies its URL, reference, holder, language and access conditions. Start and end are inclusive collection bounds. For general collections, the years array lists individually verified years. An empty array leaves individual years unknown. Tree queues also check local aliases, historical names and parent places. Confirm that the name applied in the year of interest. A country guide can appear alongside a local gap. Check the original spelling, denomination and historical district before ordering. The catalogue covers selected locations. Aliases help locate sources and preserve the original query. The names shown for the period before 1919 are search suggestions, not exclusive dates of use.

## Compare people and households

```sh
genealogy-engine cz residence --place Praha --tree
genealogy-engine it residence --place Introd --tree --draft
genealogy-engine it military --place Ivrea
genealogy-engine at residence --place Wien --household households.csv
```

A missing documentary citation means the event has no record link rated doc. A probable reading may still exist. Review prior searches and mentions separately. The log check uses selected collection terms in person-linked entries. Unknown history cannot establish that nobody searched. Households compare names in successive snapshots. An arrival or departure means a change in the transcription. It cannot establish kinship or prove a move.

For Italy, the queue also checks dated births, baptisms, marriages and deaths against municipal series spans. Review the Italian draft, supply missing details and confirm the custodian yourself. No message is sent. The military queue uses accepted male births. Check `uncertain_class` for estimates and review the separate `uncertain` list for unresolved births.

## Find an Aosta conscription unit

```sh
genealogy-engine it military --place Introd --class 1843
genealogy-engine it sources --place Introd --kind military --from 1842 --to 1843
genealogy-engine it coverage Introd --kind military --from 1875 --to 1875
```

These lookups work without a tree. Use the birth year as the class. For Introd in 1843, [AS Torino’s inventory](https://archiviodistatotorino.beniculturali.it/inventari/?id=509020) gives Mandamento I di Aosta on page 1, alphabetical and extraction lists 99 and 100 on page 5, and board decisions 227 on page 9. Cite the *numero di corda* and confirm the full shelfmark with the archive. Several units can cover the same class. The inventory gives no names or personal outcomes.

The units cover 1792–1904. Page 1 limits board decisions to 1799–1890. Later cards give no assurance that decisions survive. Within that span, decision volumes are unlisted for 1806, 1840 and 1880–1882. Their survival is unknown. The conscription office moved to Ivrea for the 1905 class and Torino for 1918. The separate Ivrea service index covers 1846–1926. Running `it military` without `--class` reads the tree and returns relevant units per person alongside any applicable index command. The queue uses the nearest listed commune. An enclosing Aosta may be the province, so only a direct Aosta label qualifies for that town. The top-level `district` echoes the filter. Read each candidate’s `conscription.mandamento` for the district in the inventory.

## Follow other leads

```sh
genealogy-engine cz succession --place Praha --district Josefov --from 1897 --to 1897
genealogy-engine at succession --place Wien --person P1 --transcription heirs.json
genealogy-engine it property --place Firenze --parcel 42 --from 1850 --to 1850
genealogy-engine cz emigration --place Brno --port Triest --destination USA --from 1913 --to 1913
```

For succession, supply a local JSON object such as `{"heirs":[{"name":"Dino Vallombre","relationship":"child"}]}`. The comparison checks accepted child, spouse and parent links. Verify namesakes and conflicts in the original. For Florence use the returned PDF with `it inventory`. Check the year of departure separately from arrival.

## Search permitted local files

```sh
genealogy-engine at index search edition.txt --lehmann 1912 --surname Vallombre
genealogy-engine at index match edition.txt --lehmann 1912 --person P1
genealogy-engine it index search local.csv --surname Vallombre
genealogy-engine cz index match local.csv --limit 50
```

Use UTF-8. For CSV supply the first five columns below. The rest are optional. A household file needs dated residence rows with given names and addresses for one sequence, one address per observation. Give every row a source label or page reference.

```csv
source,kind,surname,given,date,address,occupation,spouse,parents
Book A p.4,residence,Vallombre,Dino,1899,West 1,smith,,
Book B p.7,residence,Vallombre,Dino,1905,East 3,smith,,
```

Use birth, death, burial, notice, residence or directory. Leave dates blank when unknown or use YYYY, YYYY-MM or YYYY-MM-DD. Search returns original fields. Match checks given names and surnames including maiden names, then compares intervals and supporting details. A first given name can suffice for a tentative candidate. Missing details carry no weight. Check both record and candidate truncation flags. The default limit is 100. Repeat --person to narrow a match.

For [Lehmann](https://www.digital.wienbibliothek.at/wbrobv/periodical/titleinfo/2316398), save the edition's plain OCR text. Use one entry per line and separate columns and pages with blank lines, tabs or form feeds. Repeated surname dashes inherit only within a run of parsed entries. OCR can lose boundaries. Confirm the printed entry and address. The adult directory check flags ages below 18 for review. A conflict stays visible. See [Matricula consent](#matricula-consent) before using a tool. No local index is retained.
