# Where to change an engine command

The [entry point](../engine/__main__.py) builds the public parser, reads
global options and dispatches explicitly. Keep `main(argv)` and
`build_parser()` usable by other Python callers. A command family can
register its own arguments, as [Connections](../engine/core/connections_cli.py)
and [chart export](../engine/core/charts_cli.py) do. Register it under the
existing parent so its command path and help order stay stable.
When changing arguments or output, follow the [CLI contract checks](cli-contracts.md#checking-a-change)
and update the [command reference](cli-reference.md).

## Adding a chart option

1. Define valid combinations and reasons for refusal in the
   [catalogue](../engine/core/charts.py). Keep `CHART_KINDS` in sync with
   the renderer. Test the drawing and its version 1 report together.
2. Add the option and help in `charts_cli.register(exp_sub)`. Pass the value
   to `render_chart` in `charts_cli.run(args, root, db_path)`. The adapter
   syncs unless the caller passes `--no-sync`, then opens SQLite read-only.
   The branch tree uses a lineage slug in the same position as a person ID.
3. Check both success and refusal. Keep `--variant` free text. For example,
   `pedigree --variant curved` must produce a JSON report with an
   `unsupported` reason, exit 2 and no file. An argparse choice would lose
   that report. A successful export prints the report and returns 0.

The default audience is private. With `--shared`, the renderer checks
clearance before writing. A failed check raises `SharedEditionBlocked`.
[Publication approval](../engine/core/publication_approval.py) still
applies to the exact shared files. The [poster builder](../engine/core/publication_posters.py)
can use preloaded branch data and produce a separate list.

## Other boundaries

Keep canonical edits in the workspace operations used by CLI, batch and
Desk. [Sync](../engine/core/db.py) rebuilds the [SQLite projection](database-architecture.md). Research queries
interpret evidence. Keep private research details out of visitor data and
apply each output's visibility rules. See the [design](superpowers/specs/2026-12-29-engine-boundaries-design.md)
for the differences between pedigree charts, reports and the website.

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
uvx --from pytest pytest -q tests/test_charts_cli.py tests/test_chart_report_contract.py \
  tests/test_cli_lifecycle.py tests/test_wing_charts.py::test_cli_exports_the_wing_kinds \
  tests/test_branch_chart.py::test_the_command_takes_a_lineage_slug \
  tests/test_couple_chart.py::test_shared_chart_passes_clearance_and_blocks_a_leak
uvx --from pytest pytest -q tests/test_skill_commands.py tests/test_docs_lint.py \
  tests/test_skills_sync.py tests/test_skills_drift_hook.py tests/test_engine_extract.py
```

Run the affected renderer tests too. Follow the [repository gate](../AGENTS.md)
before pushing.
