# Full gate timings

How long the [full gate](../AGENTS.md#gate) takes, where the time goes and what made it shorter. To repeat a
measurement, follow [Compare timings](testing.md#compare-timings).

## Result on 2026-12-30

Both runs used the same machine with 16 CPU threads, Python 3.15.3, four workers and the default scheduler, one right
after the other. The load, with the gate itself, stayed near 7.

| | `main` at `33b914db` | With the changes, `5b7b543e` |
| --- | --- | --- |
| Wall time | 433.7 s | 308.6 s |
| Sum over the workers | 1682.8 s | 1201.8 s |
| Passed | 7827 | 7939 |
| Skipped | 44 | 44 |

Every earlier case ran in both, with the same outcome and the same skip reason. The 112 new cases belong to the changes.
Outside the chart modules and the six publication modules below, the median test over 0.3 s took the same time in both.

A pair on the evening before took 529.0 s on `eaf00542` and 388.2 s with the changes.

The target is 240 s on an idle machine. This run missed it by 69 s. Other programs were running, so no run was on an idle
machine.

## What changed

| Cost | Before | After |
| --- | --- | --- |
| Five organic chart layouts, CPU time | 37.7 s | 22.6 s |
| The six publication modules that measure book text, summed over the workers | 276.3 s | 53.8 s |
| Finding the deepest line in a family of 3000, CPU time | 10.46 s | 0.03 s |

- **Places on a chart.** `nearest_spot` measures places in the order of a lower bound and stops when none can win.
  The cells that names take are counted a row at a time. `tests/test_layout_search_equivalence.py` keeps plain versions
  of both searches and compares order, ties, edges, whole sheets and a refusal.
- **Book text.** Each proof starts the real renderer to measure its rows. In one run 270 measurements covered 16
  different texts. `tests/measure_once.py` keeps the answer for the same command, search path and text within one test
  process. Every test still builds, approves and changes its own files.
- **The deepest line.** The helper built the whole tree again for each of 702 people. Now it builds the tree once.

## What is left

- **All of the work.** The workers ended within 4 s of each other, so 240 s needs about a fifth less work. In earlier runs
  the last worker ended 35 to 170 s after the others, because the scheduler hands out tests in blocks.
- **Chart layouts.** The chart modules still take 521 s of worker time. Keeping points between searches and marking
  branches row by row drew the same sheets, but saved 3% or less, so neither stayed.
- **Command line tests.** Each start of the CLI takes about 0.2 s. `test_engine_research.py` alone takes 65 to 89 s of
  worker time.

## Skipped tests

The 44 skips need WeasyPrint, PyMuPDF, Pillow, DuckDB, PyArrow or ImageMagick inside the test environment. These runs
do not verify that output.
