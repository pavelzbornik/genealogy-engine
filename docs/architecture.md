# Where to change an engine command

Start with the [command family guide](command-boundaries.md) to find where
to register arguments and call the operation. The [dispatcher](../engine/__main__.py)
owns global options and top-level help order. Only `main(argv)` and
`build_parser()` are [public CLI entry points](versioning.md#what-compatibility-covers)
for Python callers.

Keep each command under its existing parent. For example,
[Connections](../engine/core/connections_cli.py) registers on the root
parser and [publishing](../engine/cli/publishing.py) registers
[chart export](../engine/core/charts_cli.py) under `export`.
When changing arguments or output, follow the [CLI contract checks](cli-contracts.md#checking-a-change)
and update the [command reference](cli-reference.md).

## Replacing an operation in a CLI test

Patch the name the command looks up. For `record apply`, patch
`engine.__main__.apply_record_bundle` because `_main` passes that function
to [`records.run`](../engine/cli/records.py). For `coverage`, patch
`engine.cli.reports.build_coverage` because [`reports.run`](../engine/cli/reports.py)
looks it up in its own module.

## Adding a chart option

1. Define valid combinations and reasons for refusal in the
   [catalogue](../engine/core/charts.py). Keep `CHART_KINDS` in sync with
   the renderer. Test the drawing and its version 1 report together.
2. Add the option and help in `charts_cli.register(exp_sub)`. Pass the value
   to `render_chart` in `charts_cli.run(args, root, db_path)`. The adapter
   syncs unless the caller passes `--no-sync`, then opens SQLite read-only.
   The branch tree uses a lineage slug in the same position as a person ID.
3. Keep `--variant` free text so the renderer can explain refusals in JSON.
   For example, `python -m engine --root ../my-family-tree export chart pedigree I12 --variant curved -o tree.html`
   must report an `unsupported` reason and exit 2 without writing the chart.
   The renderer checks the variant before looking up the person. To test
   success, omit `--variant curved` and use an existing person ID. The
   command writes the chart, prints the report and returns 0.

The default audience is private. With `--shared`, the renderer checks
clearance before writing. A failed check raises `SharedEditionBlocked`.
[Publication approval](../engine/core/publication_approval.py) still
applies to the exact shared files. The [poster builder](../engine/core/publication_posters.py)
can use preloaded branch data and produce a separate list.

## Other boundaries

Keep canonical edits in the workspace operations shared by the CLI, batch
and Desk. [Sync](../engine/core/db.py) updates the [SQLite projection](database-architecture.md).
Follow the [recovery rules](database-rebuild.md) when changing how readers
handle a failed sync. Check changes to research recommendations against the
[known answers](research-accuracy.md). Before exposing a field, check
[which outputs may show it](privacy-contracts.md).

The [skill manifest](../engine/skills/manifest.json) selects instructions
for a workspace. Write command examples in inline code or shell fences.
The [skill test](../tests/test_skill_commands.py) walks the parser for
`engine`, `genealogy-engine`, Python module and `cli.py` invocations.
It checks each route in `report person|volume` and treats `<B|M|D>` as a
value. Separate pipeline stages with spaces around the pipe. The test
checks command and flag spelling only. It never runs examples or checks
workspace state, permissions or argument values.

## Focused checks

```sh
uvx --from pytest pytest -q tests/test_command_boundaries.py tests/test_cli_lifecycle.py \
  tests/test_charts_cli.py tests/test_chart_report_contract.py \
  tests/test_wing_charts.py::test_cli_exports_the_wing_kinds \
  tests/test_branch_chart.py::test_the_command_takes_a_lineage_slug \
  tests/test_couple_chart.py::test_shared_chart_passes_clearance_and_blocks_a_leak
uvx --from pytest pytest -q tests/test_skill_commands.py tests/test_docs_lint.py \
  tests/test_skills_sync.py tests/test_skills_drift_hook.py tests/test_engine_extract.py
```

Run the affected renderer tests too. Follow the [repository gate](../AGENTS.md)
before pushing.
