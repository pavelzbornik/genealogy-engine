# Full gate timings

How long the [full gate](../AGENTS.md#gate) takes, where the time goes and what made it shorter. To repeat a
measurement, follow [Compare timings](testing.md#compare-timings).

## Result on 2027-01-02 (charts and local servers)

Each pair ran one right after the other on the same machine with 16 CPU threads, Python 3.13.18, pytest 9.2.0,
pytest-xdist 3.9.0, four workers and the default scheduler. Load is the one-minute average when the run started. The
last column is the median time ratio of untouched tests taking at least 0.3 s (branch divided by `main`).

| Pair | `main` at `88784c96` | Load | Branch `a46d0187` | Load | Untouched ratio |
| --- | --- | --- | --- | --- | --- |
| Branch first | 217.8 s (771.9 s workers) | 3.7 | 143.7 s (523.3 s workers) | 0.9 | 0.963 |
| `main` first | 314.5 s (1149.8 s workers) | 11.8 | 146.1 s (534.8 s workers) | 9.6 | 0.608 |
| `main` first | 222.2 s (832.8 s workers) | 4.1 | 182.3 s (687.7 s workers) | 7.8 | 1.157 |

Pair 1 and Pair 3 bracket the gain: 34% less wall time (32% less worker sum) when untouched tests ran 4% faster, and
18% less wall time (17% less worker sum) when untouched tests ran 16% slower on the branch under heavier load. Pair 2
had a much busier machine during `main` and confirms case parity.

In all three pairs `main` had 8681 passed tests and the branch 8712, with 41 skipped in both. No earlier case was
missing and no outcome changed. `tests/test_chart_perf_parity.py` adds parity checks against plain reference
implementations (curve sampling, visible runs, text widths, `Free.take_line`/`spots`, `branch_names.place`, and canopy
`Room`/`Block`), a canopy golden-HTML digest, and reuse and `poll_interval` invariants.

- **Organic name search and heading placement.** `branch_names.place` combines fixed and name occupancy into one grid
  during search, inlines hairline and segment checks, and stops an angle ring once a zero-penalty spot wins.
  `branch_chart.nearest_spot` expands a 1D lower-bound window outward from the branch dots instead of scanning and
  heapifying every free cell on the sheet. `organic_chart._Attempt` reuses the base `Free` grid across tunes that share
  the same spread, and clones the coarse grid for `airy` in `labels`. `Curve.sample`, `visible_runs`, and
  `chart_text.text_width` remove per-point and per-character overhead with identical output.
- **Canopy canvas reuse and spatial checks.** `canopy_chart._draw` builds the branches, frame, couple, descendants, and
  parents once per `signs` mode and clones that state across the four `shrink` steps. `_lay_out_canopy` reuses the
  layout across `@explains_signs` passes when the legend fits on the existing footer lines. `Room` stores branch
  samples on a finer cell grid, checks dots and text blocks before branch samples, and caches block bounds.
  `test_canopy_chart.py` shares a module-scoped read-only `full` fixture across the eight tests that previously rebuilt
  it.
- **Local HTTP server shutdown.** `LocalHost` in `tests/publication_test_host.py` and the loopback `QuietServer` and
  proof servers in `publication_upload.py`, `publication_mcp.py`, `publication_selection.py`, and
  `publication_server.py` pass a shorter `poll_interval` (0.01 s or 0.02 s instead of 0.5 s) to `serve_forever`.

In Pair 1, worker sums dropped as follows:

| Module | `main` (`88784c96`) | Branch (`a46d0187`) | Change |
| --- | --- | --- | --- |
| `test_organic_chart.py` | 98.0 s | 38.2 s | -59.9 s |
| `test_organic_sizes.py` | 79.6 s | 28.4 s | -51.3 s |
| `test_canopy_chart.py` | 53.6 s | 20.5 s | -33.1 s |
| `test_publication_upload.py` | 16.1 s | 0.6 s | -15.5 s |
| `test_rough_years_charts.py` | 23.2 s | 8.8 s | -14.3 s |
| `test_publication_mcp.py` | 16.3 s | 2.7 s | -13.7 s |
| `test_branch_tones.py` | 24.1 s | 12.7 s | -11.4 s |
| `test_couple_name_living.py` | 9.9 s | 3.5 s | -6.5 s |
| `test_publication_selection.py` | 5.0 s | 1.3 s | -3.8 s |
| `test_publication_server.py` | 4.6 s | 1.3 s | -3.3 s |
| `test_branch_chart.py` | 6.8 s | 4.7 s | -2.2 s |

## Result on 2027-01-02 (memory temp root and in-process research)

The gate meets its target of 240 s. Each pair ran one right after the other on the same machine with 16 CPU threads,
Python 3.13.18, pytest 9.2.0, pytest-xdist 3.9.0, four workers and the default scheduler. The load is the one-minute
average when the run started. Other programs ran on the machine during every gate.

| Pair | `main` at `9d51bf7d` | Load | With the changes | Load |
| --- | --- | --- | --- | --- |
| Changes first, `829f54a5` | 346.4 s | 3.7 | 189.5 s | 4.1 |
| Changes first, `45ef5998` | 438.3 s | 4.2 | 219.0 s | 10.4 |
| `main` first, `45ef5998` | 673.9 s | 31.7 | 358.0 s | 19.8 |

The first two pairs give the gain, 45% and 50% less wall time. In the second, the changes ran under more load than
`main`. The third pair ran while other programs loaded the machine much more during the first gate, so it confirms only
the cases. `829f54a5` and `45ef5998` differ only in documentation.

In every pair `main` had 8557 passed tests and the changes 8571, with 41 skipped in both. No earlier case was missing
and no outcome changed. The 14 new cases belong to the changes.

- **Temporary folders in memory.** Nearly every test builds databases, and SQLite waited for the disk about 20 ms for
  each commit. The gate now keeps these folders in `/dev/shm` and deletes the folder of a passed test at once. They
  took 113 MB at most in any of the three gates. [Compare timings](testing.md#compare-timings) says when the gate uses
  the disk instead.
- **Research commands.** `test_engine_research.py` and `test_research_requests.py` started a Python process for each
  command. They now call the same entry point in the test process. In the first pair they went from 59.7 s of worker
  time to 1.6 s.

In the first pair the sum over the workers went from 1349 s to 725 s. Of these 725 s, 685 s are CPU time, so four
workers need at least 171 s on this machine unless the tests compute less. The chart modules take 303 s. The workers
ended within 9 s of each other, so another `--dist` mode could save about 5 s. None was timed. In
`test_branch_tones.py` and `test_rough_years_charts.py` only 5 of 63 CPU seconds repeat an earlier layout, so keeping
finished layouts would save little there. The two larger chart modules were not checked for this.

A run on a busy machine shows how much the old gate depended on the disk. `main` took 628.5 s while other programs
loaded the machine and its disk, with a load of 9.6 at the start and 15.5 at the end.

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

This pair gives the best estimate, 29% less wall time. It ran before the two changes to the workers and the book
guard below. The other pairs were less even. The last column is the median ratio of the tests that the changes do not
touch, so a value below 1 means that the machine explains part of the gain.

| Pair | `main` | With the changes | Untouched tests |
| --- | --- | --- | --- |
| Evening before, `eaf00542` and `990f3d96` | 529.0 s | 388.2 s | 1.11 |
| Final code, `98062cc1` and `917c20c8` | 479.3 s | 344.9 s | 0.88 |

In the pair on the final code, the sum over the workers went from 1853.9 s to 1075.5 s. `main` had 7923 passed tests and
the branch 8041, with 44 skipped in both. No earlier case was missing and no outcome changed. The 118 new cases belong
to the changes.

A later pair ran `45a90d07` and `06c0a56a`, which has the same changes as `917c20c8`. They took 1223.8 s and 956.6 s.
Other programs loaded the machine much more during the first gate, with a mean load of 16.1 against 9.8, so this pair
says nothing about the gain. It does confirm the cases. 7943 tests passed on `main` and 8061 with the changes, with the
same 44 skips. No case was missing, no outcome changed and all 118 new cases passed.

The target is 240 s on an idle machine. These changes missed it, the best estimate by 69 s and the final code by 105 s.
Other programs were running, so no run was on an idle machine.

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
- **Garbage collection in the workers.** `book_library` collects garbage after every book, and each pass looked through
  the whole collected suite. A worker of the gate now collects once after collection and calls `gc.freeze()`, so later
  passes skip the suite. Objects that tests make are still collected. A pytest without xdist runs as before, and so does
  the engine.
- **The site's guard.** `test_book_guard_merge.py` starts Node many times in one test. Node now keeps its compiled code
  in a folder of that test, so only the first start compiles it. Tests share no cache.

The last two were measured in one pair of gates, summed over the workers. Untouched tests ran at 0.86 of their earlier
time in the second gate, so part of each drop is noise. The highest worker memory was 396 MiB before and 386 MiB after.

| Module | Before | After |
| --- | --- | --- |
| `test_book_reuse.py` | 34.6 s | 10.6 s |
| `test_book_library.py` | 12.2 s | 2.0 s |
| `test_book_posters.py` | 7.1 s | 1.4 s |
| `test_book_guard_merge.py` | 30.5 s | 20.5 s |

## Tried and dropped

- **Smaller blocks of tests.** xdist hands out tests in blocks. A limit of 32 tests per block took 346.3 s, against
  344.9 s without it. The workers then ended within 3 s of each other instead of 83 s, but untouched tests ran 18%
  slower in that gate. The pair shows no gain and does not rule one out.
- **More reuse in the layouts.** Keeping points between searches and marking branches row by row drew the same sheets,
  but saved 3% or less.
- **A server that forks CLI commands.** It halved the time of one command, from 0.31 s to 0.15 s, but only 162 of 324
  commands gained. That is about 24 s of worker time for 130 lines of test code.

## What is left

- **Uneven ends.** In the best pair the workers ended within 4 s of each other. In other runs the last worker ended up
  to 170 s after the others, because the slow chart modules stand together and can land in one block.
- **Chart layouts.** The chart modules took 521 s of worker time in the best pair.
- **Command line tests.** Each start of the CLI takes about 0.2 s. The research tests no longer start it, other modules
  still do.

## Skipped tests

The 44 skips need WeasyPrint, PyMuPDF, Pillow, DuckDB, PyArrow or ImageMagick inside the test environment. The gates
above do not verify that output. A separate run on `06c0a56a` had all six installed. The 16 modules with these skips
passed all 527 tests, with none skipped. One of the 44 skips stands for a whole module, `test_book_layout.py`, which has
13 tests.
