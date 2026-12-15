---
name: genealogy-places
description: "Houses, addresses, and historical maps. Use when geolocating a house or street address, linking census/vital records to canonical place_id and address_id, or tracking renumbering."
---

# Places, Houses, and Historical Addresses

Canonical locations live in `data/places.json` and `data/addresses.json`.

## Rules
1. **Canonical `place_id`:** Every municipality/commune has one entry in `data/places.json` with `country` (ISO-2: `CZ`, `FR`, `AT`, `US`, ...), `aliases[]`, optional `admin_code` (RÚIAN / INSEE), and time-bounded `jurisdictions[]` (`parish`, `civil_registry`, `cadastre`).
2. **Canonical `address_id`:** Supports both Central European house numbers (`kind: "house_number"`, e.g. `čp. 81`) and Western European street/hamlet addresses (`kind: "street"` / `"hamlet"` / `"lieu_dit"`, e.g. `12 rue Royale` or `hameau du Moulin`). In rural France/Europe where acts name a hamlet (*hameau / lieu-dit*) without a street number, **register the hamlet in `data/addresses.json` with `kind: "hamlet"` and GPS coordinates** rather than leaving it in `address_unresolved`.
3. **Never leave house or hamlet mentions unlinked:** Whenever a transcribed record names a house number, street, or rural hamlet in a known place, register it and link `address_id` on the event in `record apply` (use `address_unresolved` only when the mention is truly unreadable or unidentifiable). `record apply` reads the summary, the original text and the translation for these mentions, and `audit --section extraction` lists older records that still miss one (`address_not_recorded`, `address_not_linked`).
4. **Precision & renumbering:** Record coordinate `precision` honestly (`exact`, `approx`, `village`) and preserve historical renumbering in `history[]` (`[{period, label, note}]`). Never guess exact coordinates when unverified (`lat: null, lon: null`).
5. **Update via CLI:** Use `python -I -X utf8 -m engine registry upsert places <place_id> work/place.json` and `python -I -X utf8 -m engine registry upsert addresses <addr_id> work/addr.json` (plus link archive `volume_ids` in `places[].jurisdictions[]`), then run `python -I -X utf8 -m engine sync`.
6. Inspect both entries with `registry show`. Preview `registry merge places <keep> <drop> --dry-run` to check aliases and possible duplicate addresses. Then use `registry merge addresses <keep> <drop> --reason "Same house" --dry-run` to see which events and files would change. Resolve conflicting fields with `registry upsert` first. The address merge refuses unresolved links and leaves historical logs intact. Omit `--dry-run` to apply.
7. Use `registry remove places <id>` or `registry remove addresses <id>` for unused entries. Preview with `--dry-run` first.
