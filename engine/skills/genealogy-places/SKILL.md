---
name: genealogy-places
description: "Houses, addresses, and historical maps. Use when geolocating a house or street address, linking census/vital records to canonical place_id and address_id, or tracking renumbering."
---

# Places, Houses, and Historical Addresses

Canonical locations live in `data/places.json` and `data/addresses.json`.

## Rules
1. **Canonical `place_id`:** Every municipality/commune has one entry in `data/places.json` with `country` (ISO-2: `CZ`, `FR`, `AT`, `US`, ...), `aliases[]`, optional `admin_code` (RÚIAN / INSEE), and time-bounded `jurisdictions[]` (`parish`, `civil_registry`, `cadastre`).
2. **Canonical `address_id`:** Supports both Central European house numbers (`kind: "house_number"`, e.g. `čp. 81`) and Western European street/hamlet addresses (`kind: "street"` / `"hamlet"` / `"lieu_dit"`, e.g. `12 rue Royale`).
3. **Never leave house mentions unlinked:** Whenever a transcribed record names a house number or street in a known place, link `address_id` on the event in `record apply` (or explicitly set `address_unresolved` with a reason).
4. **Precision & renumbering:** Record coordinate `precision` honestly (`exact`, `approx`, `village`) and preserve historical renumbering in `history[]` (`[{period, label, note}]`). Never guess exact coordinates when unverified (`lat: null, lon: null`).
5. **Update via CLI:** Use `python -I -X utf8 -m engine registry upsert places <place_id> pracovni/place.json` and run `python -I -X utf8 -m engine sync` afterward.
