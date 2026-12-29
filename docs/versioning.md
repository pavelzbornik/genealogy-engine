# Engine versions and the road to 1.0

The engine is in development at **0.2.0**. This number identifies a milestone.
Several commits can report the same version. Include the commit ID when
reporting a problem with a checkout.

Run `python -m engine --version` in the repository or `genealogy-engine --version`
after installation. Both print `genealogy-engine 0.2.0` and exit successfully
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

The gate and wheel checks passed on `cea05dd8` during 0.2.0 development.
The skipped tests passed separately with their optional dependencies.

- [x] [Version tests](../tests/test_engine_version.py) cover a workspace-free
  invocation, both build configurations, a changed source version and an
  approved edition.
- [x] [Route checks](../tests/test_cli_lifecycle.py) compare every command
  and its parsed defaults with the reference and exercise usage errors.
  [Invocation tests](cli-contracts.md#checking-a-change) check responses,
  exit codes and refusals, including [chart reports](../tests/test_chart_report_contract.py).
  They use previews or doubles for live services and deployment.
- [x] [Upgrade tests](../tests/test_workspace_upgrades.py) cover a legacy
  rodokmen project and both Czech and English schema 1 layouts. They test
  recovery and compare records, links and restrictions across
  [incremental sync and rebuilds](../tests/test_incremental_sync.py).
  Follow the [upgrade guide](workspace-upgrades.md) to back up media and
  review privacy defaults after legacy conversion.
- [x] The [reader guide](reader-compatibility.md) lists earlier and current
  fixtures, accepted formats and refusals. The [privacy tests](../tests/test_gedcom_privacy.py)
  use WeasyPrint and PyMuPDF to render and inspect proof and shared PDFs.
  [Edition tests](../tests/test_publication_package.py) check approval
  hashes and refuse changed files with both real PDFs and a
  [PDF test double](../tests/test_publication_flow.py). Pillow opens the
  packaged JPEG. Separate tests check metadata removal with synthetic EXIF
  and the 1,600-pixel portrait limit with ImageMagick and the PDF double.
- [x] The [wheel check](packaging.md) compared both builds with tracked
  files and installed each without dependencies on Python 3.9 and 3.14.
  All four installs passed version, Desk, workspace creation and skill
  sync checks and exported GEDCOM, an HTML fan chart and surname books
  with Czech and French maps. The Astro site requires a source tree.

## Preparing a release

1. Review changes since the previous release, choose the bump and update the
   notes and examples. Change the literal in [engine/__init__.py](../engine/__init__.py).
   Setuptools reads it in both the checkout and the extracted source tree.
2. Run the [focused checks](testing.md) and [repository gate](../AGENTS.md#gate).
   Record skips and run any affected optional suites with their dependencies.
3. Run the [wheel check](../tests/check_wheels.py) from a clean checkout.
   It builds from the checkout and a [standalone extraction](../engine/extract.py),
   checks for zero required runtime packages and compares installed metadata
   with `engine.__version__` and both version commands. Check that the test
   still covers the oldest and newest supported Python versions.
4. Record the tested commit, compatibility results and any migration steps.
   For 1.0, repeat the checklist on that commit. Obtain maintainer approval
   before tagging or publishing.
