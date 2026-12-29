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

The intended public interfaces for 1.0 include the documented CLI commands,
full option names, defaults, exit codes and machine-readable output. For
example, an unsupported chart combination must still produce a report,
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

## Changes since 0.1.0 (unreleased)

* The new top-level `--version` works from source and in both Python builds.
  The extracted wheel now includes the ontology JSON needed to start the CLI.
* Newly packaged editions record the engine version in `edition.engine_version`.
  Repackaging with a different engine version changes manifest bytes and the
  manifest hashes in the index. It does not by itself change the approved
  artwork, edition number or package format.
* The chart command now registers its arguments in a separate module.
  Tests check command examples in the shipped skills against the parser.
  This version change requires no workspace migration.

## 1.0 readiness checklist

- [x] [Version tests](../tests/test_engine_version.py) cover a workspace-free
  invocation, both build configurations, a changed source version and an
  approved edition. Both wheels passed isolated Python 3.9 version checks.
- [ ] List every supported command and JSON response. Extend the
  [route checks](../tests/test_cli_lifecycle.py) and
  [chart contract tests](../tests/test_chart_report_contract.py) to cover
  defaults, exit codes and refusals for each documented interface.
- [ ] Keep a workspace fixture for each supported older format. Test upgrades
  and recovery, then compare [incremental and clean sync](../tests/test_incremental_sync.py)
  and verify that no records or restrictions disappeared.
- [ ] Exercise each supported reader with old and new fixtures. Require
  [privacy checks](../tests/test_gedcom_privacy.py) and
  [approval and package checks](../tests/test_publication_package.py) to pass
  with the real optional renderers as well as test doubles.
- [ ] Verify a fresh workspace, skill sync and representative exports from
  both installed wheels on the oldest and newest supported Python. The
  extracted wheel still omits assets present in the source, including the
  skill manifest and guides, Desk files, coverage rules and adapter data.

## Preparing a release

1. Review changes since the previous release, choose the bump and update the
   notes and examples. Change the literal in [engine/__init__.py](../engine/__init__.py).
   Setuptools reads it in both the checkout and the extracted source tree.
2. Run the [focused checks](testing.md) and [repository gate](../AGENTS.md#gate).
   Record skips and run any affected optional suites with their dependencies.
3. Build a wheel from a clean checkout and another from a fresh
   [standalone extraction](../engine/extract.py). Install each into a separate
   empty environment. Outside the source trees, compare
   `importlib.metadata.version("genealogy-engine")`, `engine.__version__` and
   both version commands. Check the supported Python range and zero required
   runtime packages.
4. Record the tested commit, compatibility results and any migration steps.
   For 1.0, close every checklist item first. Obtain maintainer approval
   before tagging or publishing.
