# Country adapter interfaces

Country adapters offer the three capabilities in this table. The callers listed
below it ask an adapter for them instead of importing a country's module by
name. Other code still [imports country modules](#what-stays-outside-the-interface).
[countries.py](../engine/adapters/common/countries.py) lists the adapters.
[interfaces.py](../engine/adapters/common/interfaces.py) defines their types.

| Capability | `cz` | `fr` | `it` |
| --- | --- | --- | --- |
| `place_index`, an offline list of places | ČÚZK RÚIAN | INSEE COG | no |
| `open_data`, searches in downloaded registers | justice, ARES, elections and others | INSEE deaths, Léonore and others | no |
| `surname_statistics`, published counts per surname | MV ČR | INSEE | no |

```python
from engine.adapters.common.countries import country_adapter, country_adapters

country_adapters("place_index")          # the Czech and French adapters
country_adapter("fr").place_index()      # a new FrCogProvider
country_adapter("it").place_index()      # raises UnsupportedCapability
```

These callers use the adapters:

- `spatial` commands and geocoding take their place index from them.
- `open-data status` and `open-data search` take the default folder, the
  search and the national surname counts. Each search gets every option in an
  `OpenDataQuery`, and the country ignores the ones it has no use for. The
  adapter also opens the place index for the search. The French adapter keeps
  one connection open on its own provider until the search ends. The Czech
  adapter uses the registered provider and opens a connection for each lookup.
  Threads can share a registered provider, because each thread has its own
  connections.
- `surname import` and the batch steps call `surname_statistics("fr-insee")`
  from `countries.py`. The adapter names the files it needs, in order.

`UnsupportedCapability` is a `ValueError`, so commands that already report a
`ValueError` report it too. An unknown country or a misspelt capability is also
a `ValueError`. Listing capabilities imports no country module.

## What stays outside the interface

The rules that match an open data result to a person stay in
[open_data.py](../engine/core/open_data.py). They still name both countries for
surname spelling, large cities, volumes and record IDs. Command options and
batch fields also stay explicit, so a new provider needs its own.

Coordinate lookups in `geocoder.py`, the Italian and Kotík surname lookups, the
coverage reports and the archive commands also import country modules by name.

Most archive tools serve one portal and share nothing worth a common method.
Call those modules directly. The capability table does not list them.

Hosts, request spacing, script bans, access tickets, consent and sign-in belong
to [sources.py](../engine/adapters/common/sources.py). The brake applies them.
Do not repeat them in an adapter. See [archive tools and access](archive-access.md).

## Requests

Use `polite_get(url, headers=..., timeout=...)` from
[polite_fetch.py](../engine/adapters/common/polite_fetch.py) for a plain GET.
It loads the brake, sends one request and returns the body. On a stopped or
script-banned site the brake ends the command with exit code 3 before any
connection. It also records a stop and exits when the site answers 429 or 503,
or 403 to anything but an image. Other HTTP errors, such as 404, reach the
caller. Catch only what you handle, and never retry a refusal.

Each adapter passes its own user agent and timeout. Keep a separate function
when the tool needs cookies, a POST, response headers or a download streamed to
disk. The stand-alone scripts in `engine/adapters/cz` also keep theirs, because
they run from a workspace's `tools/` folder and load the brake by its old name.

French geocoding with `fr geocode` now goes through the brake as well. The
spacing is still 0.2 seconds. A refusal stops the command, where it used to
count the place as failed and ask for the next one. Places found earlier in
that run are not saved, so run the command again after the stop ends.

## Adding a capability to a country

1. Add an offline test with invented data to the
   [interface tests](../tests/test_adapter_interfaces.py) and watch it fail.
2. Write the module in the country's folder. A place index stored in SQLite
   subclasses [SqlitePlaceIndexProvider](../engine/adapters/common/sqlite_place_index.py),
   which handles read-only connections and sessions. Add `build`, `status` and
   the lookups. Surname statistics need a function that takes the file paths and
   returns a function from `{line: names}` to `{line: figures}`.
3. Add a loader to `countries.py` that imports the module inside the function,
   and pass it to the country's `CountryAdapter`.
4. Give any new host an entry in `sources.py`.

A new country also needs an `ontology.json` in its folder and an entry in the
`package-data` lists of `pyproject.toml` and
[extract.py](../engine/extract.py).

Add a new capability only when two countries have it and a caller needs it.
Add its name to `CAPABILITIES`, a `load_<name>` field and a method to
`CountryAdapter`.

## Checks

```sh
uvx --from pytest pytest -q tests/test_adapter_interfaces.py tests/test_ruian_place_index.py \
  tests/test_adapter_dispatch.py tests/test_open_data_threads.py tests/test_open_data.py \
  tests/test_surnames.py tests/test_cli_contract_adapters.py
```

The tests replace the network and never contact an archive.
