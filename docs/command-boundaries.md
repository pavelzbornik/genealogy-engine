# Command families

The [entry point](../engine/__main__.py) owns `build_parser()`, `main(argv)`,
the global flags and the order of top-level help. It resolves the workspace
root and database path once. Each branch calls a family explicitly and
returns its exit code. The engine does not scan for plugins.

| Commands | Where to change the arguments and invocation |
| --- | --- |
| `record`, `extraction`, `log`, `mark` | [records](../engine/cli/records.py) |
| `case`, `research` | [research](../engine/cli/research.py) |
| `report`, `sql`, `coverage`, `ideas` | [reports](../engine/cli/reports.py) |
| `book`, `export`, `invites`, `deploy`, `publish` | [publishing](../engine/cli/publishing.py) |
| `fr`, `it`, `cz`, `at` | [archives](../engine/cli/archives.py) |
| `brake`, `access`, `downloads`, `fs-local`, `signin`, `page`, `browser` | [access](../engine/cli/access.py) |
| `desk` | [Desk](../engine/cli/desk.py) |

Publishing registers [chart export](../engine/core/charts_cli.py) under
`export`. [Connections](../engine/core/connections_cli.py) still registers
on the root parser and supplies report hints. Other commands, including
`person`, `event` and `sync`, remain in the entry point.

## Changing a family

Add arguments in `register(sub)`. When other commands appear between two
groups in help, the entry point calls separate registration functions in
order. For example, `records.register_marks(sub)` follows `surname`.
For a new top-level name, add it to the dispatch branch too.

Use `run(args, root, db_path, parser)` to translate arguments, call the
operation and format its result. Pass the original parser to preserve
usage diagnostics. Keep validation and writes shared with Desk and batch
in the underlying operations. A family can import those operations and
[shared CLI helpers](../engine/cli/common.py) directly. Importing the
entry point from a family would load the whole dispatcher and could
create an import cycle.

Python callers can still import the previous names from
`engine.__main__`. The dispatcher passes existing operation hooks such as
`apply_record_bundle` by keyword so callers can replace them there.
Family tests can call `run` directly with the default operations or
supply a test double.

## Checking a move

The [boundary tests](../tests/test_command_boundaries.py) exercise each
family with a small parser and check import direction, global paths,
exit status and top-level order. The [contract checks](cli-contracts.md#checking-a-change)
cover the full parser, response streams and refusals. Use both.

```sh
uvx --from pytest pytest -q tests/test_command_boundaries.py tests/test_cli_lifecycle.py \
  tests/test_cli_contract_*.py tests/test_chart_report_contract.py \
  tests/test_connections_cli.py tests/test_charts_cli.py
```

Compare help with the previous revision on the same Python version and
terminal width. The reference omits help text. To compare parser setup
time, run this command on both revisions under similar load.

```sh
uv run --no-project --python 3.14 python -m timeit -n 5 -r 5 \
  -s 'import gc; gc.enable(); from engine.__main__ import build_parser' 'build_parser()'
```

When moving files, stage them before checking [both wheels](packaging.md).
The check reads the Git index and installs the checkout and extracted
distributions in separate environments.
