# Where to change the database

The CLI, Desk and website share one SQLite projection of the workspace.
Python callers import [engine.core.db](../engine/core/db.py). Website
callers import [db.ts](../engine/web/src/lib/db.ts). Moving a query or a
loader leaves the schema version alone. Existing workspaces need no migration.

## Python writes and private reads

`sync_db` owns the connection, manifest comparison, transaction and order
of work. Pass its open connection to each step. A loader that commits,
reopens SQLite or uses `executescript` can leave a partial projection
after a failure. The [recovery rules](database-rebuild.md) explain the
separate commit that blocks website reads while changed inputs are pending.

| Change | Implementation |
| --- | --- |
| Tables, indexes, schema version and recognition of old manifests | [schema.py](../engine/database/schema.py) |
| Rows for one canonical file, private record text and research status | [projection.py](../engine/database/projection.py) |
| Family graph, living status, record links and lineage rows | [derived.py](../engine/database/derived.py) |
| Log corrections, links to named people and restricted log entries | [logs.py](../engine/database/logs.py) |
| Working text and the separate visitor search index | [indexing.py](../engine/database/indexing.py) |
| CLI full-text search, partial matches, snippets and letter folding | [search.py](../engine/database/search.py) |

A new file kind needs a deletion path as well as a loader. Check which
derived rows and visitor entries can change when someone edits or removes
that file. Compare the [incremental results](../tests/test_incremental_sync.py)
and [visitor index](../tests/test_visitor_index.py) with a forced rebuild.

Schema and search use only the standard library. The index writer shares
letter folding with search. Log and file loaders use the index writer.
These modules accept connections from the facade and never import it.
The facade also keeps the helper names used by scratch validation and
the reasoner. Both [Python wheels](packaging.md) include the database package.

## Website reads

[Access](../engine/web/src/lib/database/access.ts) resolves workspace paths
and opens a read transaction. Use `withDb` for visitor queries. Keep related
reads in the same callback and pass its connection to helpers such as
[getProjectConfigFromDb](../engine/web/src/lib/database/project.ts).
When the site must hide people, the callback receives a
[filtered copy](../engine/web/src/lib/restricted.ts). The copy has its own
generation check. Both read paths refuse a pending generation.
The [book guard](../engine/web/src/lib/bookLibrary.ts) uses `withUnfilteredDb`
to decide which downloads to withhold.

Edit the query for [people and photos](../engine/web/src/lib/database/people.ts),
[places and addresses](../engine/web/src/lib/database/places.ts),
[records and media](../engine/web/src/lib/database/records.ts),
[organizations](../engine/web/src/lib/database/organizations.ts) or
[site lists](../engine/web/src/lib/database/listings.ts). They share
[visibility and old-column checks](../engine/web/src/lib/database/visibility.ts).
[Visitor search](../engine/web/src/lib/database/search.ts) queries
`visitor_fts`. Falling back to the CLI's `search_fts` would expose private
working text. Keep the query modules independent of each other and export
their public functions through the facade.

## Focused checks

Run these from the repository root with the [gate prerequisites](../AGENTS.md#gate).

```sh
uvx --from pytest pytest -q tests/test_database_boundaries.py tests/test_database_rebuild.py \
  tests/test_incremental_sync.py tests/test_visitor_index.py tests/test_invite_stage.py
(cd engine/web && node --test --test-concurrency=2 scripts/databaseBoundaries.test.mjs scripts/databaseRebuild.test.mjs)
```

The Python checks cover rollback, imports and a real CLI search. The Node
checks trace imports, interleave filtered and unfiltered reads, and exercise
older schemas and failed rebuilds. For the full website suite, use the
[fictional family and privacy checks](reader-compatibility.md#running-the-checks).
