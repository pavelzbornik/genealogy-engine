# Kramerius 7 responses

Responses in the shape of the Kramerius 7 client API (`/search/api/client/v7.0/`) of the JVK library
(kramerius.cbvk.cz). They started as real public responses and were edited: the surname in the hits and the town
in the titles are swapped for neutral ones, and the `responseHeader` block is left out.

- `search.json`: `text_ocr:Dvořák`, model page, accessibility public, years 1800–1920, rows 2, hl.fl text_ocr, hl.fragsize 120.
- `title.json`: `title.search:Blatná`, rows 3.
- `maps.json`: `title.search:"Blatná"`, model map, years 1900–1920, rows 2.
- `item.json`: `pid:"uuid:81d9edc5-435f-11dd-b505-00145e5790ea"`, rows 1.
- `ocr.txt`: an excerpt of `/items/uuid:81d9edc5-435f-11dd-b505-00145e5790ea/ocr/text` around the word Dvořák.

`numFound` counts all results; `docs` holds only the rows asked for.
