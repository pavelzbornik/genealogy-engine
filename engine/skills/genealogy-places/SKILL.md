---
name: genealogy-places
description: "Use for historical maps, house or street geolocation, census and vital record links to place_id and address_id, renumbering, directories and searches for living relatives."
---

# Places and historical addresses

1. Give each municipality one `place_id` in `data/places.json` with ISO-2 `country`, `aliases[]`, optional `admin_code` (RÚIAN/INSEE), and time-bounded `jurisdictions[]` (`parish`, `civil_registry`, `cadastre`, `estate`/`bezirk`/`canton`; optional `seat_place_id`, `denomination`, `volume_ids`). Run `spatial bootstrap`, `spatial index update --country CZ` (once), and `spatial geocode --dry-run` before applying.
2. In `data/addresses.json`, use `kind` values `house_number` (čp. 81), `street`, `hamlet` or `lieu_dit`. Register an unnumbered hameau or lieu-dit as `kind: "hamlet"` with GPS coordinates.
3. In a known place, register every house number, street or hamlet and link the event's `address_id` in `record apply`. Use `address_unresolved` only for unreadable or unidentifiable mentions. The command checks the summary, original and translation. Run `audit --section extraction` for older omissions (`address_not_recorded`, `address_not_linked`).
4. Set `precision` to `exact`, `approx` or `village`. Leave unverified coordinates null (`lat: null, lon: null`). Keep renumbering in `history[]` (`[{period, label, note}]`).

[Telephone and address directories](directories.md) and [living relatives](directories.md#living-relatives)

## Registry

Prefix commands with `python -I -X utf8 -m engine`. Run `registry upsert places <place_id> work/place.json` or `registry upsert addresses <addr_id> work/addr.json`, then `sync`.

Inspect entries with `registry show`. Preview `registry merge places <keep> <drop> --dry-run` or `registry merge addresses <keep> <drop> --reason "Same house" --dry-run` before omitting `--dry-run`. Resolve conflicting fields with `registry upsert` first; address merges refuse unresolved links and keep historical logs.

Remove unused entries with `registry remove places <id>` or `registry remove addresses <id>` (`--dry-run` first).
