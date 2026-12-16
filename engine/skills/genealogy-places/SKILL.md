---
name: genealogy-places
description: "Use for historical maps, house or street geolocation, census and vital record links to place_id and address_id, and renumbering."
---

# Places and historical addresses

1. Give each municipality or commune one `place_id` in `data/places.json`. Include ISO-2 `country`, `aliases[]`, optional `admin_code` (RÚIAN or INSEE) and time-bounded `jurisdictions[]` (`parish`, `civil_registry`, `cadastre`). Link archive `volume_ids` in each relevant jurisdiction.
2. In `data/addresses.json`, use `kind` values `house_number` (čp. 81), `street`, `hamlet` or `lieu_dit`. Register an unnumbered hameau or lieu-dit as `kind: "hamlet"` with GPS coordinates.
3. In a known place, register every house number, street or hamlet and link the event's `address_id` in `record apply`. Use `address_unresolved` only for unreadable or unidentifiable mentions. The command checks the summary, original and translation. Run `audit --section extraction` for older omissions (`address_not_recorded`, `address_not_linked`).
4. Set `precision` to `exact`, `approx` or `village`. Leave unverified coordinates null (`lat: null, lon: null`). Keep renumbering in `history[]` (`[{period, label, note}]`).

## Telephone and address directories

- Search by name and known locality. A hit identifies a listing, and a miss tells you only what that search returned. Check another record for a matching address, occupation, or other identifying detail before linking the listing to a profile. For an unresolved match, use `log add --outcome limited` and note what still needs corroboration.
- For a verified match in a dated edition, cite the directory title, publisher or archive, locality, edition year, page and stable URL. Use `record apply` to cite the entry on a `residence` event when the listed address is corroborated as a residence for that period. Use the edition year or year range unless the entry gives a more precise date. An undated web listing, a shared surname, or a shared number does not establish a life date or a family relationship.
- Keep telephone numbers, living people's current street addresses, and links or scans that expose those details out of published tree data. Use `log add --outcome limited` when you reached only the catalog or access was blocked. Include a `coverage` item with the repository, locality, editions sought, access method, and the furthest stage you checked (`catalog`, `index`, or `register`). Use `access: "blocked"` if the site refused access.

## Registry

Prefix commands with `python -I -X utf8 -m engine`. Run `registry upsert places <place_id> work/place.json` or `registry upsert addresses <addr_id> work/addr.json`, then `sync`.

Inspect both entries with `registry show`. Preview `registry merge places <keep> <drop> --dry-run` to check aliases and possible duplicate addresses. Then use `registry merge addresses <keep> <drop> --reason "Same house" --dry-run` to see which events and files would change. Resolve conflicting fields with `registry upsert` first. The address merge refuses unresolved links and leaves historical logs intact. Omit `--dry-run` to apply.

Use `registry remove places <id>` or `registry remove addresses <id>` for unused entries. Preview with `--dry-run` first.
