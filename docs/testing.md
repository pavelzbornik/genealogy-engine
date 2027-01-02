# Focused engine tests

Run these commands from the repository root while editing. Before pushing,
follow the [repository gate](../AGENTS.md#gate), including its documentation
exception.

## Pick tests from your changes

These commands need [just](https://just.systems) and `uv`. They save time while
editing and never replace the gate.

| Command | What it runs |
| --- | --- |
| `just test-changed` | Tests for everything that differs from where the branch left `origin/main`, including uncommitted and new files |
| `just test-charts` | Charts and their layouts |
| `just test-publishing` | Books, publication packages and shared-edition privacy |
| `just test-web` | Both website suites. Run `npm ci` in `engine/web` first |
| `just test-full` | The Python gate from [AGENTS.md](../AGENTS.md#gate) |
| `just verify-release` / `just test-release` | Full [release verification](release-verification.md) matrix for the current clean commit; writes JSON to stdout and a summary to stderr |

Add `--explain` to `test-changed`, `test-charts`, `test-publishing`, `test-web`
or `test-full` to see the selection and its reasons without running it.
`just test-changed --base <branch>` compares with another branch.
`just verify-release` and `just test-release` run the same release verifier
and accept `--help` and `--offline`; see [release verification](release-verification.md).

`test-changed` reads [selection_map.json](../tests/selection_map.json), which
records the test files that ran each engine file, subprocesses included. It
adds tests that name the changed file, every test that is new or changed since
the recording, and tests of callers that changed since. A test also counts as
changed when a helper or another test it imports from did. Tests that skipped
something during the recording are listed as `partial` and also run when they
name the file or a module that uses it. A changed test brings the tests that
import from it. A changed engine file selects the website suites when they ran
it, when the website's source names it, or when a caller they ran changed
since.

A change in `engine/web/` selects the website suites and the Python tests that
name its folder or import from `engine.web`. A Python file there also selects
the tests that ran it and every new or changed test.

These changes select the full gate and the website suites:

* an engine file that more than 60 test files run, such as `core/db.py`
* anything in `engine/database/`, which callers reach through `core/db.py`
* a new or removed engine file, or one no test ran
* skills, ontology, Desk assets, `pyproject.toml`, `cli.py` and `conftest.py`
* any path without a rule, a missing map, or a base Git cannot find

A check that cannot run, such as the website without `node_modules`, fails.

The website suite skips four workspace tests unless `GENEALOGY_ENGINE_DB`
points at a database. `just test-web` passes the variable on. Use the
[Vale fixture](reader-compatibility.md#running-the-checks) for a complete run.

### Limits

The map ages, and selections get broader until it is recorded again. The
reasons name the cause.

* When a file that selects the full gate starts to use a module, a change to
  that module selects the full gate too.
* When a website test, its helpers, its fixtures or `package.json` changed,
  every engine change also selects the website.
* New and changed tests run with every change to a Python file of the engine,
  because their recording is missing or out of date. The reason gives their
  number.
* When `conftest.py` changed, a test runs if it imports the module or one of
  its callers.
* A map that is damaged or comes from another version selects everything.

The selector reads source text, so it finds an import statement, a script path
such as `adapters/x.py`, a dotted name that starts with `engine.` and a string
that is exactly a module name. It does not find a name built at run time, for
example from a country code. After a recording it can also miss an unchanged
test that now reaches the module through

* a changed engine file that already used the module and now calls more of it
* a changed engine file more than one import away from the module
* a changed `conftest.py`, beyond the imports above

It can also miss

* a value that passes through more than one other module
* a test that skipped during the recording, beyond the imports above

The full gate catches these, as far as its optional libraries are installed.
Record the map again after a large refactor with `just record-test-map`. It
takes about 17 minutes with two workers (1030 s in the latest clean run) and
writes nothing if a test fails. Edit the map only this way.

The map records the environment that produced it in its `environment` field:
the Python version, optional package versions (including WeasyPrint), and
whether `magick`, `convert`, `fc-list`, `gs`, and `pdftotext` were on `PATH`.
A missing converter can send code down a fallback path without skipping a
test. The current map was recorded on Python 3.13.18 with WeasyPrint 70.0,
PyMuPDF 2.3, Pillow 13.0.0, DuckDB 2.0.1, PyArrow 27.0.0, ImageMagick 7
(`magick` and `convert`), `fc-list`, and `gs` on `PATH`, and without
`pdftotext`.

## Compatibility checks

* For a command change, check the [CLI contracts](cli-contracts.md#checking-a-change)
  and compare the generated reference with the parser.
* For workspace changes, [test migration and recovery](workspace-upgrades.md#repeat-the-checks)
  and compare incremental sync with a rebuild.
* For format or privacy changes, run the [reader checks](reader-compatibility.md#running-the-checks)
  with the optional libraries. The website example supplies a temporary
  database for tests that would otherwise skip.
* For website dependency changes, check the [SVGO overrides](web-dependencies.md)
  and run the [visitor privacy tests](research-tracking.md#testing-visitor-research-privacy).
* For packaging changes, [build and install both wheels](packaging.md)
  from the Git index.
* For changes to matching, extraction or evidence rules, compare the
  [research accuracy](research-accuracy.md) results before and after.
* For an integrated commit or pre-release check, run `just verify-release`
  (or `just test-release`). See [release verification](release-verification.md).

## Reports and records

Run the four report files together to exercise both in-memory and file-backed
SQLite databases. Each fixture creates its own schema in one transaction.
Inserts and later edits keep their own commit boundaries.

```sh
uvx --from pytest pytest -q tests/test_line_reports.py tests/test_engine_reports.py \
  tests/test_report_volume_scan.py tests/test_backlog.py
uvx --from pytest pytest -q tests/test_record_lifecycle.py
```

The record tests call the CLI for every command. Each test builds its own
parser. When adding a command with a mutable default, check that running it
twice with different flags gives the same results as two fresh parsers.

The research tests call the CLI through `cli_result` in
[cli_contract.py](../tests/cli_contract.py). It gives the exit code and output
of a separate process and shares one parser between calls, so the same check
applies.

## Chart commands and ancestry

For chart CLI changes, run the [chart command checks](architecture.md#focused-checks)
and the tests for the variant you edit. The command checks cover the report
contract, registration, lineage arguments, wing exports and shared output.

For ancestry changes, check both the Python reports and the website's pedigree
and year formatting. Changes to web output or its inputs also need the web
suite and privacy checks.

```sh
uvx --from pytest pytest -q tests/test_line_reports.py tests/test_line_sync.py tests/test_link_strength.py
node --test engine/web/scripts/pedigreeSteps.test.mjs engine/web/scripts/yearText.test.mjs
```

## Compare timings

Run the same selection serially before and after the change. Add `--durations=20`
to see which setup or call took time. Save each run with a separate
`--junitxml=...` path outside the checkout. Compare the sorted pairs of
`classname` and `name` on the `testcase` elements, including parameter IDs,
and compare outcomes. Report new tests separately.

To measure the full gate, keep its four workers and default scheduler. For
example, set `results` to an unused file outside the checkout and run

```sh
uvx --from pytest --with pytest-xdist pytest -q -n 4 -rs --junitxml="$results"
```

With `-n`, [conftest.py](../tests/conftest.py) puts the temporary folders in
`/dev/shm`, so SQLite does not wait for the disk. It needs 4 GB of free memory
and a mount that can run programs. Otherwise, and on macOS and Windows, pytest
uses its normal folder. `--basetemp`, `TMPDIR`, `TEMP`, `TMP` or
`PYTEST_DEBUG_TEMPROOT` also turns it off. Set the same ones for both runs of a
comparison. pytest deletes the folder of a passed test when the test ends and
keeps the folder of a failed one. To look at the files of a passed test, add
`-o tmp_path_retention_policy=all`. A run that was killed leaves its numbered
`pytest-<n>` folder in `/dev/shm/pytest-of-<user>`. Once no pytest of yours runs
any more, delete that folder. The others may belong to a running gate or hold
the files of a failed test.

Use pytest's final elapsed time for wall time. Sum the XML `time` values
by test module to see where workers spent time, including setup and teardown.
Workers overlap, so those sums can exceed wall time. Repeat runs under similar
load and report the spread and any skip reasons. A skipped renderer test
leaves that output unverified.
