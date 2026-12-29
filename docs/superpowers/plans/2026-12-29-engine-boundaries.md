# Isolate the chart command and check skill examples

Follow the [engine boundaries](../specs/2026-12-29-engine-boundaries-design.md).

1. Extend the wing CLI test for version 1 success and refusal. Check the
   exact JSON reason, exit status and file effects. Add cases for missing
   arguments, private defaults, a lineage, sync control and a shared chart
   with a withheld name injected into the rendered HTML.
2. Walk the real parser and compare its chart kinds with `CHART_KINDS` in
   both directions. Exercise each documented variant on a valid layout.
   Check that variants on the wrong kind still get the catalogue response.
3. Record help before moving the code. Extract `charts_cli.register(exp_sub)`
   and `charts_cli.run(args, root, db_path)`. Leave explicit calls in
   `engine/__main__.py`. Compare help again and repeat the same tests.
   Reverting this move requires no changes to callers or data.
4. Check explicit commands in shipped Markdown against the parser. Test
   misspelled routes and flags as well as real aliases, placeholders,
   alternatives and pipelines. Never execute an example. Document how to
   run the checks and where new options belong.

Run the chart checks before and after the move.

```sh
uvx --from pytest pytest -q tests/test_chart_report_contract.py tests/test_cli_lifecycle.py \
  tests/test_charts_cli.py tests/test_wing_charts.py::test_cli_exports_the_wing_kinds \
  tests/test_couple_chart.py::test_shared_chart_passes_clearance_and_blocks_a_leak
```

Run the skill checks alongside the existing distribution checks.

```sh
uvx --from pytest pytest -q tests/test_skill_commands.py tests/test_docs_lint.py \
  tests/test_skills_sync.py tests/test_skills_drift_hook.py tests/test_engine_extract.py
```

Keep changes to ancestry, website contracts, fixture cost and layout in
separate patches. For ancestry, compare line reports, sync and link strength
with the website pedigree tests before moving shared queries. Run both web
unit and privacy suites for changes to visitor data. For performance work,
compare the same test cases and report skips and wall time separately.
Run `uvx --from pytest --with pytest-xdist pytest -q -n 4` before pushing.
