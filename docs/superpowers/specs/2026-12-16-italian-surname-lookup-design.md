# Italian surname evidence

The existing surname lookup gains an Italian source option. Read saved Ganino dictionary letter pages and Italian-language Antenati Italiani surname pages offline. Compare whole headwords, preserve each source URL and distinguish missing files from a checked dictionary without an exact entry. Supply a link to Mappa dei Cognomi and identify the source as 1990s telephone directories. A link alone says nothing about the number of listings.

Keep community-contributed events, dictionary text and directory coverage separate from French birth statistics. No automatic etymology or family relationship follows from a similar name or a shared municipality. Editors can cite checked results through the existing surname origin command. No layout or data schema changes.

## Done when

- Synthetic tests distinguish exact names, similar spellings, prose mentions, missing files and mismatched pages. The existing Czech lookup still works.
- An offline run on saved pages returns the cited municipality, dates and event count independently of dictionary matches.
- The private card preserves its original French figures and opens the cited Italian sources. The public repository contains only synthetic examples.

## Build

Write the failing tests first. Verify each task before committing.
1. Add tests/test_it_surnames.py, engine/adapters/it/surnames.py and the engine/__main__.py options. Run `uvx --from pytest pytest -q tests/test_it_surnames.py tests/test_kotik.py tests/test_cli_lifecycle.py`. Depends on: none.
2. Check saved sources, document file names and interpretation in README.md, run `uvx --from pytest pytest -q` and review the release. After rollout verify the separate private editorial update. Depends on: 1.
