# CLI contracts

The [command reference](cli-reference.md) lists every route from
`python -m engine` and the installed `genealogy-engine` command. It records
the arguments a script can pass, the fields it can read and the exit codes
it should handle. See [versioning](versioning.md) for what can change.

## Reading the reference

Put `--root` and `--db` before the command. By default the engine uses the
current directory and resolves the database from the environment or workspace
layout. `--version` prints the engine name and version and exits 0 without
opening a workspace. Each command accepts `-h` and `--help`. A missing
command, missing required argument or invalid choice exits 2 with a diagnostic
on stderr. Use full flag names.

* Positional arguments appear in order inside angle brackets. They take text
  unless a type follows the name. A suffix of `?` means optional, `*` means
  zero or more, `+` means one or more and `...` takes the remaining arguments.
* A leading `!` marks a required option. A slash separates aliases. Braces
  list choices. `×2` takes two values and `…` marks a repeatable option.
* An option without a type is a switch, off by default unless the table says
  otherwise. For paired switches, `sets` gives the value each selects.
  An equals sign gives the parsed default. Without a default, an omitted
  value is null. `unset` means the command decides the default later.
  For example, Connections uses a page size of 20 and starts at offset 0.
* A response lists representative fields. Brackets describe a list, including
  lists of objects. A command marked `--json` needs that option for the JSON
  response. Read one JSON value from stdout unless the row specifies another
  stream or format. Readers should tolerate additional fields.

## Refusals and alternate outputs

Check the exit code before interpreting an empty result. A search can return
an empty list with exit 0. Checks can return findings with exit 1. A waiting
access ticket has JSON and exit 2. A stop can exit 3 even when the engine
successfully recorded it. The `brake` command forwards `status`, `book`,
`stop`, `unblock` and `curl` to the brake.

An unsupported chart combination still produces a version 1 JSON report
with a reason in `unsupported`, a null path and exit 2. A bad person ID can
instead produce an `error` object. Neither writes a chart. On a blocked
GEDCOM export the engine reserves stdout for the tree and writes the JSON
diagnostic to stderr. With `--out` it writes the diagnostic to stdout.
A missing GEDCOM input and an already initialized target without
`--overwrite` both exit 2 with a diagnostic on stderr and leave the workspace
unchanged.

`record apply` and `log add` each take a file containing a JSON object.
Missing files, malformed JSON and other JSON values such as `[]` produce
exit 2 and a diagnostic on stderr before the engine calls a writer.

Import a GEDCOM file into an initialized workspace. Export an engine package
to a fresh directory unless you intend to replace it. Both commands refuse
invalid destinations with exit 2. `it window --age` needs a valid `--on`
date. A missing or invalid date also gives exit 2.

Check the exit status before parsing stdout. For `upstream check`,
`fr iiif`, `it iiif` and `it inventory`, an I/O failure gives exit 1 and
a timeout gives exit 2. These failures have a diagnostic on stderr and
no JSON response. A failed download can leave files from earlier requests.

`signin start` writes two JSON lines on success. `publish` accepts a tree
or the actions `answer`, `approve`, `package` and `mcp`. The last exchanges
JSON-RPC messages over standard input and output. See
[publishing](publishing.md) for proof and edition formats.

## Checking a change

[Route tests](../tests/test_cli_lifecycle.py) compare the current grammar
with the checked-in table, including parsed defaults, aliases, choices,
argument counts and exclusions. They also reject incomplete command groups
and exercise usage errors for every route. The table excludes help text,
argument abbreviations and wording intended for people.

The [CLI runner](../tests/cli_contract.py) calls `main(argv)` with a fresh
namespace and a temporary root. The tests parse stdout and check values
against fictional inputs. They cover [edits](../tests/test_cli_contract_edits.py),
[reports and exports](../tests/test_cli_contract_reports.py),
[charts](../tests/test_chart_report_contract.py),
[adapters](../tests/test_cli_contract_adapters.py),
[workspace and service commands](../tests/test_cli_contract_operations.py)
and [input refusals](../tests/test_cli_contract_refusals.py).
They use previews and test doubles for destructive actions, live services,
archives, browser interaction and deployment. These checks cover CLI
behavior at those boundaries. They cannot establish that an external service
is available or that its responses still match the fixtures.

For a new command, classify the route, add successful and refused invocations
where applicable, and describe each response mode in the corresponding
`RESPONSES` entry. Run the tests before updating the table. After deciding
which changes to accept, regenerate it and inspect the diff.

```sh
uv run --no-project --with pytest python tests/cli_reference.py
git diff -- docs/cli-reference.md
uvx --from pytest pytest -q tests/test_cli_lifecycle.py tests/test_cli_contract_*.py tests/test_chart_report_contract.py
```

Record incompatible changes and migration steps under the
[versioning rules](versioning.md). Run the [repository gate](../AGENTS.md#gate)
before pushing.
