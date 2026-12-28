# Register pages kept as text

When you read a whole register page and its entries are about strangers, keep the page as one record of kind `page_text`. The people on it stay in the text. Nobody has to read the scan again, and `engine search` finds the names.

```json
{"record": {"id": "hilltown_baptisms_03_sn10", "volume_id": "vol_hilltown_3", "kind": "page_text", "scan": "10",
            "date": {"iso": "1732", "year": 1732, "precision": "year", "orig_text": "2. 3. – 6. 4. 1732"},
            "title": "Hilltown, baptisms 1732 (scan 10)", "url": "https://...",
            "summary": "8 baptisms from Hilltown, none linked to the family.",
            "transcription": {"orig": "...", "orig_lang": "cs", "translation": "..."}}}
```

- For an act of the family, place the reading of each line on its scan as `scan-marks.md` explains.
- One record per page. `scan`, `summary` and the transcription are required. Put the page's date range in `date.orig_text`.
- `record apply` refuses `events`, `new_persons` and `relationships` on it. An entry about the family gets its own act record.
- House numbers in the text need no `address_id`, and the extraction audit skips the record.
- Don't use `index` for such a page. `index` is for an entry in a name index or a table that points to an act.

Pages stored as `index` before this kind existed: run `backfill-page-text --summary-prefix "<how their summaries begin>"`, read the list, then add `--apply`. It leaves records that are cited, belong to an index volume, or lack the scan or text. It also leaves and lists those that mention an index, have one line of text, or match `--review "<regex>"`. Check each of these and convert a real page with `record update <id> '{"kind":"page_text"}'`.
