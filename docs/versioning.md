# Engine versions and the road to 1.0

The engine is in development at **0.5.0**. This number identifies a milestone.
Several commits can report the same version. Include the commit ID when
reporting a problem with a checkout.

Run `python -m engine --version` in the repository or `genealogy-engine --version`
after installation. Both print `genealogy-engine 0.5.0` and exit successfully
without opening a workspace. Put the option before any command.

## Choosing a version

We follow Semantic Versioning 2.0.0 (MAJOR.MINOR.PATCH). Use only three
decimal integers without leading zeros. We omit prerelease labels and build
metadata so Python packaging and the CLI report the same spelling.

* Before 1.0, use a patch for compatible fixes. Increase the minor number
  and reset the patch to zero for new features or incompatible changes.
  List breaking changes and upgrade instructions in the release notes.
* Starting at 1.0, use a patch for compatible fixes, a minor for compatible
  additions or deprecations, and a major for incompatible changes. Reset
  lower numbers to zero. Document a replacement before removing a deprecated
  interface in a later major version.
* A released version is immutable. Give corrections a new number.

## What compatibility covers

The [command reference](cli-reference.md) lists the intended CLI interfaces
for 1.0, including full option names, defaults, exit codes and representative
JSON fields. The [CLI contracts](cli-contracts.md) explain response modes
and streams. For every command, the parser writes a diagnostic to stderr
and exits 2 on a missing command, missing required argument or invalid
choice. An unsupported chart combination must still produce a report,
exit 2 and leave no chart file. Scripts should use complete flag names.
Argparse abbreviations, help wrapping and the wording of human reports can
change.

Keep the Python entry points `engine.__main__.main(argv)` and
`engine.__main__.build_parser()` and the string `engine.__version__` available.
Treat other Python helpers, parser internals, SQL tables and indexes as
implementation details. The private Astro package has its own version.
See the [architecture guide](architecture.md) for command boundaries.

Workspace and output compatibility matters even when format numbers stay
the same. Track these separately from the engine version.

| Data | Upgrade rule |
| --- | --- |
| `project.json` and canonical JSON and JSONL files | Preserve existing records, IDs, links and privacy restrictions. For incompatible changes, document supported inputs, backup, migration, verification and restore steps before upgrading. Test on a copy first. |
| Derived SQLite database | [Sync](../engine/core/db.py) checks its own schema version and rebuilds on mismatch. Keep the canonical files as the source of truth. |
| Chart JSON and [publication packages](publishing.md) | Read the chart's `report_version` or the manifest's `format` and `version`. Keep old readers working for compatible additions. For incompatible changes, version the format and document conversion or refusal. |
| [Bundled skills](../engine/skills/manifest.json) | The manifest's `schema_version` describes its structure. Check command examples against the parser and test skill sync separately. |

## Selected changes since 0.2.0 (unreleased)

The items below consolidate changes landed since 0.2.0. Earlier commits did
not report intermediate 0.3.0 or 0.4.0 versions.

* **Workspace schema and SQLite reliability.** Versions 0.1.0, 0.2.0 and
  0.5.0 all use workspace schema 1, so updating the engine requires no folder
  migration. [SQLite recovery](database-rebuild.md) keeps the last complete
  projection open for private readers after a failed sync and blocks website
  reads while changed inputs or a stale schema are pending. Concurrent edits
  during sync exit with status 2. Scratch validation, hooks and batch
  rehearsals now copy live databases with [SQLite backup](snapshot-performance.md)
  instead of raw file copies and retry transient recovery locks within a
  five-second deadline. Standalone reasoner writes reserve SQLite's writer
  lock before reading so they cannot persist stale findings across a
  concurrent sync.
* **SQLite schema 1.3.44 and automatic rebuilds.** Sync now refreshes reader
  facts when volume privacy changes and withholds stillbirth claims
  contradicted by later disjoint death dates. Workspaces on older schemas
  (1.3.41 through 1.3.43) rebuild their SQLite projection automatically on an
  ordinary `sync`.
* **Modular boundaries inside one distribution.** CLI registration and
  invocation now live in explicit [command families](command-boundaries.md)
  while preserving `engine.__main__.main(argv)`, `engine.__main__.build_parser()`,
  top-level help order and existing operation hooks. SQLite schema, projection,
  indexing, search and website query modules now sit behind `engine.core.db`
  and `engine/web/src/lib/db.ts` with no schema migration; see
  [where to change the database](database-architecture.md). Czech and French
  place indexes, open-data searches and surname statistics now share
  [country adapter interfaces](adapter-interfaces.md) with thread-isolated
  SQLite place index sessions. Archive stops and request spacing follow the
  original destination behind configured HTTP proxies. `fr geocode` uses the
  shared brake too, so a refusal now stops the command and discards places
  found earlier in that run.
* **Cross-output privacy and book publication guards.**
  [Cross-output privacy checks](privacy-contracts.md) exercise CLI, Desk,
  visitor search, website builds, shared charts, GEDCOM profiles, books and
  approved editions on one invented family. Saved book downloads require guard
  version 2 in Python and the website, and publication refuses a pending or
  failed sync. Legacy version 1 or damaged sets stay withheld until you
  [rebuild the library](book-export.md#website-downloads). On rollback to an
  older engine, keep downloads disabled while that older engine is in use;
  re-enable them only after returning to a version 2 publisher and website
  and rebuilding.
* **Book PDF metadata and Python 3.9 publication.** Book PDF exports strip
  JPEG comments and private camera fields even when ImageMagick is absent or
  fails, preserving orientation and color data. Python 3.9 support is restored
  for book writes, sync fixtures and book or poster reuse: after a core change
  the first rebuild reprints once, and later unchanged builds reuse artifacts.
* **Private GEDCOM masking, imports and filtered profiles.** Private GEDCOM
  exports now mask recent death ranges by their latest accepted end year,
  protect cited stillbirth claims even when conflicting dates withhold the
  stillbirth label, and mask uncertain or open deaths ("about" with ten extra
  years, and "after" or undated deaths bounded only by the person's own
  accepted events plus one spare year), including shared sources outside a
  scoped subtree. Review or regenerate previously exported private GEDCOM
  files that may contain recent death ranges, uncertain deaths or conflicting
  stillbirth claims. GEDCOM imports preserve Julian and dual-year dates as
  text with `unknown` precision (check original files for earlier imports),
  and new citations of `kind: "index"` records now default to `prob` instead
  of `doc`. Filtered website profiles omit withheld death ages when the only
  death record has a restricted witness or a scrubbed shared birth outcome.
  Static websites require a rebuild and redeployment to update built pages or
  indexes.
* **Research accuracy, Desk and tooling.** Open-data matching rejects
  conflicting death dates and conflicting birth or death years. On the offline
  [research accuracy suite](research-accuracy.md) (38 invented multilingual
  cases, 26 expected positives), accuracy rose from 33/38 (`b6694b79`) and
  36/38 (`3a1be6ee`) to 38/38 with zero false positives, misses or serious
  false links. Desk adds branch browsing, evidence comparison, unnamed people
  with cited outcomes and inbox links to branch tasks.
  [Focused test selection](testing.md) (`just test-changed`, `test-charts`,
  `test-publishing`, `test-web`, `test-full`) and the fail-closed
  [release verifier](release-verification.md) (`just verify-release` /
  `just test-release`) check changes and clean commits. Chart layout and
  book-measurement work cut four-worker full-gate wall time by 29% in the best
  same-machine pair (`433.7 s` to `308.6 s`, load near 7), still above the
  240 s idle target; see [full gate timings](test-performance.md).

## Selected changes since 0.1.0 (unreleased)

* The new top-level `--version` works from source and in both Python builds.
  Both wheels include the ontology, skill manifest and guides, Desk files,
  coverage rules, adapter data and map boundaries for surname books.
* [Connections](research-tracking.md#follow-connections-in-local-records)
  can compare paths between people and show evidence for missing parents.
  The [private dashboard](research-tracking.md#private-research-dashboard)
  shows research progress and open findings.
* A missing GEDCOM input, a repeat `init` without `--overwrite` and invalid
  JSON input to `record apply` or `log add` now give a diagnostic and exit 2
  before writing.
* Both engine versions use workspace schema 1. No folder migration is
  required. The optional switch to English names now stops before it
  overwrites parish data or a recovery copy.
* The GEDCOM decoder [rejects truncated PNGs](../tests/test_gedcom_images.py)
  even after WeasyPrint changes Pillow's settings.
* The chart command now registers its arguments in a separate module.
  [Skill tests](../tests/test_skill_commands.py) check command examples
  against the parser.
* Newly packaged editions record the engine version in `edition.engine_version`.
  Repackaging with a different engine version changes manifest bytes and the
  manifest hashes in the index. It does not by itself change the approved
  artwork, edition number or package format.
* The [website](workspaces.md) now requires Node.js 22.23.4 or newer.
  The [SVGO dependency guide](web-dependencies.md) explains the selector
  overrides and when to remove them.

## 1.0 readiness checklist

This checklist records 1.0 readiness evidence during 0.5.0 development. It is
not a 1.0.0 release, tag or publication; bumping to 1.0.0 still requires
maintainer approval. Earlier development checks ran on `cea05dd8` (0.2.0) and
across commits developed under 0.2.0; the full 24-check release matrix runs
on the clean 0.5.0 milestone commit through
[verify_release.py](../tests/verify_release.py) (`just verify-release`).

- [x] [Version tests](../tests/test_engine_version.py) and
  [release verification](release-verification.md) check workspace-free
  invocation, source and guide parity, both build configurations, a changed
  source version and an approved edition.
- [x] [Route checks](../tests/test_cli_lifecycle.py) and
  [command boundary tests](../tests/test_command_boundaries.py) compare every
  command, family import direction and parsed defaults against the reference.
  [Invocation tests](cli-contracts.md#checking-a-change) check responses,
  exit codes and refusals, including [chart reports](../tests/test_chart_report_contract.py).
  They use previews or doubles for live services and deployment.
- [x] [Upgrade tests](../tests/test_workspace_upgrades.py) and
  [SQLite recovery tests](../tests/test_database_rebuild.py) cover a legacy
  rodokmen project, Czech and English schema 1 layouts, pending-sync reader
  protection, stale schema rebuilds and parity across
  [incremental sync and rebuilds](../tests/test_incremental_sync.py).
  Follow the [upgrade guide](workspace-upgrades.md) to back up media and
  review privacy defaults after legacy conversion.
- [x] The [reader guide](reader-compatibility.md) and
  [cross-output privacy checks](../tests/test_privacy_contracts.py) cover
  earlier and current fixtures, accepted formats, refusals and cross-output
  visibility. Dedicated regression suites cover
  [volume privacy changes](../tests/test_volume_reader_facts.py),
  [withheld stillbirths](../tests/test_unnamed_people.py),
  [recent or uncertain death masking in private GEDCOM](../tests/test_engine_gedcom.py)
  and [filtered website profiles](../engine/web/scripts/unnamedPeople.test.mjs).
  [Privacy tests](../tests/test_gedcom_privacy.py) and
  [edition tests](../tests/test_publication_package.py) render and inspect
  proof and shared PDFs with WeasyPrint and PyMuPDF, check approval hashes
  with real PDFs and a [PDF test double](../tests/test_publication_flow.py),
  and verify [JPEG metadata stripping](../tests/test_book_image_metadata.py)
  with ImageMagick 7 and with ImageMagick absent from `PATH`.
- [x] [Python 3.9 compatibility checks](../tests/test_python39_writes.py) and
  [book reuse tests](../tests/test_book_reuse.py) run in the targeted 27-module
  Python 3.9 suite and fictional fixture re-sync alongside the
  [wheel check](packaging.md). Both checkout and standalone wheels install
  without dependencies on Python 3.9 and 3.14, pass version, Desk asset
  serving, workspace creation and skill sync checks, and export GEDCOM, an
  HTML fan chart and surname books with Czech and French maps.
- [x] Website and Chromium privacy suites run through `just verify-release`
  on minimum Node 22.23.4 and a newer Node major (newer than 22, verified on
  Node 24), checking lockfile consistency, `css-what` (`>= 8.1.0`) and
  `domutils` (`>= 4.1.0`) floors, filtered profile age checks and Pagefind
  visitor privacy with zero skips.
- [x] Offline [research accuracy tests](../tests/test_research_accuracy.py)
  and [SQLite scratch snapshot checks](snapshot-performance.md) verify
  known-answer regressions, backup integrity and recovery lock retries.

### Known limits and caveats

* **Linux-only verification.** Integrated release verification, SQLite
  recovery tests, scratch snapshot benchmarks and Chromium privacy runs
  executed on Linux. Native Windows behavior, including SQLite file locking
  and website suites, remains unverified.
* **Full-gate duration.** The four-worker Python gate remains above the
  240 s idle target. The best same-machine pair in [full gate timings](test-performance.md)
  measured `308.6 s` and the final-code pair measured `344.9 s`, both under
  non-idle load.
* **Database benchmark scope.** The 100,000-person scratch snapshot timings
  (`341.28 ms` median open WAL backup, `8,087.89 ms` `check_changes`) come
  from one Linux machine on schema 1.3.41 with small WALs and synthetic
  pairs; a later two-pair run on schema 1.3.42 verified correctness only.
  Large WALs, deep pedigrees and Windows remain unmeasured.
* **Accuracy and test-selector limits.** The 38-case accuracy suite catches
  regressions on handpicked invented inputs and cannot estimate real-archive
  precision or recall. `just test-changed` relies on a recorded map that ages
  with edits and cannot trace runtime-constructed module names or changes
  more than one import away, so the full gate stays mandatory before push.
* **Minor non-blocking web test-harness items.** Two test-only issues remain
  open without affecting production: a theoretical `ENOENT` race if Python
  writes bytecode while `privacySite.test.mjs` copies fixture scripts on a
  fresh checkout (no failure observed), and a ~1 in 3,120 flake in
  `engine/web/scripts/restricted.test.mjs` when a random 24-hex pseudonym
  contains `1947` (observed once, passed on rerun).
* **Upgrade and rollback actions.** Rebuild legacy guard v1 book libraries,
  let ordinary `sync` rebuild SQLite schemas 1.3.41 through 1.3.43, rebuild
  static sites after privacy changes, review earlier Julian/dual-year GEDCOM
  imports, and regenerate pre-fix private GEDCOM exports that may include
  recent death ranges, uncertain deaths or conflicting stillbirths. On
  rollback to an older engine, keep book downloads disabled until returning to
  a version 2 publisher and website and rebuilding.

## Preparing a release

1. Review changes since the previous release, choose the bump and update the
   notes and examples. Change the literal in [engine/__init__.py](../engine/__init__.py)
   and keep both version strings in this guide in sync. Setuptools reads the
   literal in both the checkout and the extracted source tree.
2. Run the [focused checks](testing.md) and [repository gate](../AGENTS.md#gate).
   Record skips and run any affected optional suites with their dependencies.
3. Run `just verify-release` (see [release verification](release-verification.md))
   from a clean checkout on a POSIX host with the required Python, Node and
   renderer toolchains. It runs the full gate, optional renderers with and
   without ImageMagick, the targeted Python 3.9 subset, [both wheels](../tests/check_wheels.py)
   on the oldest and newest supported Python versions, and the website and
   privacy suites on minimum and current Node.
4. Record the tested commit, JSON report, compatibility results and any
   migration steps. For 1.0, repeat the verifier on that commit and obtain
   maintainer approval before tagging or publishing.
