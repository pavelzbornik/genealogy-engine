# Focused engine tests

Run these commands from the repository root while editing. Before pushing,
follow the [repository gate](../AGENTS.md#gate), including its documentation
exception.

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

Use pytest's final elapsed time for wall time. Sum the XML `time` values
by test module to see where workers spent time, including setup and teardown.
Workers overlap, so those sums can exceed wall time. Repeat runs under similar
load and report the spread and any skip reasons. A skipped renderer test
leaves that output unverified.
