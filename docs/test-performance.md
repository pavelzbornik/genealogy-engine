# Full gate timings

How long the [full gate](../AGENTS.md#gate) takes, where the time goes and what made it shorter. To repeat a
measurement, follow [Compare timings](testing.md#compare-timings).

## Result on 2026-12-29

Both runs used the same machine with 16 CPU threads, Python 3.15.3, four workers and the default scheduler. The second
started as soon as the first ended. Other work on the machine kept the load between 4 and 8.

| | `main` at `eaf00542` | With the changes, `990f3d96` |
| --- | --- | --- |
| Wall time | 529.0 s | 388.2 s |
| Sum over the workers | 1520.8 s | 1280.7 s |
| Passed | 7714 | 7824 |
| Skipped | 43 | 43 |

Every earlier case ran in both, with the same outcome and the same skip reason. The 110 new cases belong to the changes.

An earlier run of the same changes took 311.2 s, against 441.6 s for `3a1be6ee` about 90 minutes before it. Load
from other work on the machine may explain the spread, but these runs do not measure its share. Outside the
chart modules and the six publication modules below, the median test over 0.3 s ran 11% slower in the second run of the
pair above.

The target is 240 s on an idle machine. The best run missed it by 71 s. No run had the machine to itself.

## What changed

| Cost | Before | After |
| --- | --- | --- |
| Five organic chart layouts, CPU time | 37.7 s | 22.6 s |
| The six publication modules that measure book text, summed over the workers | 240.1 s | 55.5 s |
| Finding the deepest line in a family of 3000, CPU time | 10.46 s | 0.03 s |

- **Places on a chart.** `nearest_spot` measures places in the order of a lower bound and stops when none can win.
  The cells that names take are counted a row at a time. `tests/test_layout_search_equivalence.py` keeps plain versions
  of both searches and compares order, ties, edges, whole sheets and a refusal.
- **Book text.** Each proof starts the real renderer to measure its rows. In one run 270 measurements covered 16
  different texts. `tests/measure_once.py` keeps the answer for the same command, search path and text within one test
  process. Every test still builds, approves and changes its own files.
- **The deepest line.** The helper built the whole tree again for each of 702 people. Now it builds the tree once.

## What is left

- **Workers wait at the end.** The scheduler hands out tests in blocks. The last worker finished 54 s after the others
  in the run with the changes, and 170 s after them on `main`.
- **Chart layouts.** The chart modules still take 543 s of worker time. Keeping points between searches and marking
  branches row by row drew the same sheets, but saved 3% or less, so neither stayed.
- **Command line tests.** Each start of the CLI takes about 0.2 s. `test_engine_research.py` alone takes 65 to 89 s.

## Skipped tests

The 43 skips need WeasyPrint, PyMuPDF, Pillow, DuckDB, PyArrow or ImageMagick inside the test environment. These runs do
not verify that output.
