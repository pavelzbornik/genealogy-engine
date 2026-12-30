# SQLite scratch snapshot costs

The timings and resource tables below describe schema 1.3.41. With
100,000 fictional people, [SQLite backup](../engine/core/scratch_snapshot.py)
took a median 341 ms with a committed write-ahead log (WAL). A complete
[edit check](../engine/core/write_checks.py) with an empty change set took
8.09 s, including its own backup. Each scratch database needed another
197,623,808 bytes on the temporary filesystem.

Keep SQLite backup for live validation. A plain copy can omit a committed
birth that would disprove a proposed death date. Copying sidecars separately
can mix generations if a writer commits or the last connection closes.
If the database stays busy, [wait and retry](database-rebuild.md#when-scratch-validation-reports-a-busy-database).

## Repeat the measurements

Run one size at a time from the repository root with Python and SQLite
with FTS5. The [benchmark](../tests/benchmark_scratch_snapshots.py) uses
the standard library and local engine code. It takes no database or
workspace path. Each run builds a temporary fictional workspace and prints
JSON with individual observations and summaries.

```sh
python3 -B tests/benchmark_scratch_snapshots.py --people 1000 --pairs 6
python3 -B tests/benchmark_scratch_snapshots.py --people 10000 --pairs 6
python3 -B tests/benchmark_scratch_snapshots.py --people 100000 --pairs 6
uvx --from pytest pytest -q tests/test_snapshot_benchmark.py tests/test_scratch_snapshots.py
```

Choose 2 to 100,000 people and 1 to 10 pairs. The parent stops the worker
after 300 seconds and removes its directory. A timeout leaves no usable
samples. For an integrity check with both copy orders, try `--pairs 2`.

On a second machine with schema 1.3.42, six pairs at 100,000 people hit
that limit before the benchmark reported its results. A separate two-pair
run verified both generations, the committed WAL changes and the edit
checks. The database and each scratch copy measured 197,963,776 bytes.
We used that run only to check correctness.

The worker requires at least 128 MiB free plus 32 KiB per person,
about 3.18 GiB for the largest
run. It checks free space once and cannot prevent other processes from
using it. The benchmark sets no memory limit. Use a local disk with SQLite
locking and room for both sync and scratch files.

## Six pairs per size on schema 1.3.41

Each cell gives the median in milliseconds and the observed minimum and
maximum in parentheses. The first three rows use a closed, checkpointed
source. The first operation alternates between pairs. The delta is the
median of the six within-pair differences.

| Operation | 1,000 people | 10,000 people | 100,000 people |
| --- | ---: | ---: | ---: |
| Former writer control, `shutil.copy2` | 0.72 (0.60 to 0.81) | 6.00 (5.90 to 6.28) | 62.36 (62.13 to 65.98) |
| Closed backup | 21.42 (19.77 to 22.94) | 49.62 (48.68 to 56.16) | 328.87 (315.99 to 420.34) |
| Backup minus control | 20.67 (19.02 to 22.30) | 43.66 (42.62 to 50.15) | 266.13 (253.86 to 358.12) |
| Open WAL backup | 20.02 (19.49 to 22.30) | 48.73 (45.78 to 53.48) | 341.28 (319.95 to 478.78) |
| Open WAL `check_changes` | 70.40 (68.97 to 74.51) | 661.67 (633.86 to 700.82) | 8,087.89 (7,960.69 to 8,256.55) |

The control measures the old main-file copy on a source where that copy
is safe. It has different durability costs. The 266 ms difference estimates
the extra cost per closed copy here. It cannot predict how much a live
edit slowed down. The open WAL trials follow the closed pairs. Each
validation calls the real backup again, syncs the scratch copy and runs
the reasoner twice. An actual change can also require recomputation.

The timer wraps each call with `perf_counter_ns`. It includes opening and
closing connections inside the call. It excludes process startup, fixture
generation, external verification, and the benchmark's directory creation
and deletion. Validation includes its own scratch cleanup. The runs used
warm filesystem caches without flushing between trials. No timing threshold
applies to the ordinary tests.

## Data and resource costs

[Engine sync](../engine/core/db.py) built the schema, derived rows, ordinary
indexes and both FTS5 indexes from invented JSON shards. Each person has
one birth, one participant row, one evidence row, one record and one
computed profile. Each even-numbered person has the preceding ID as father.
The registers hold at most 1,000 short entries each.

| Measure | 1,000 people | 10,000 people | 100,000 people |
| --- | ---: | ---: | ---: |
| Parent links | 500 | 5,000 | 50,000 |
| Rows per full-text index | 2,001 | 20,001 | 200,001 |
| Database bytes, also each scratch file | 2,359,296 | 19,247,104 | 197,623,808 |
| Workspace bytes after closing SQLite, including database | 3,317,050 | 27,578,080 | 281,217,094 |
| Median open WAL ms per MiB of database | 8.90 | 2.65 | 1.81 |
| Peak resident memory in KiB | 53,356 | 131,064 | 984,372 |
| Total elapsed seconds | 1.49 | 9.26 | 106.44 |
| One-minute load at start and finish | 0.75 / 0.77 | 0.71 / 0.75 | 1.02 / 1.12 |

The open WAL held 8,272 bytes and shared memory held 32,768 bytes in each
case. The normalized time divides the median by database bytes / 1,048,576.
GNU `/usr/bin/time -f '%e %M'` measured elapsed seconds and maximum resident
set size for the whole run, including setup and validation. Those figures
do not isolate backup memory. File sizes are logical bytes. Temporary
journals and intermediate files during sync can raise peak storage.

We measured schema 1.3.41 on 2026-12-30 using `2011c069` with the retry
fix described below. The machine ran Linux 7.0.0-48, Python 3.14.4 and
SQLite 3.46.1. It had an AMD Ryzen 7 8745HS (8 cores,
16 threads), 26.65 GiB RAM and an ext4 NVMe volume with 133.8 to 134.2 GB free.
We discarded a run that overlapped a test suite. The reported 100,000-person
run held the shared job lock from 13:20:12 to 13:21:59 UTC with no concurrent
tests. These figures cover one machine, simple family pairs and a
small WAL. Long transcriptions, large WALs, deep pedigrees, other storage
and native Windows remain unmeasured.

## What the checks prove

Every timed copy passed `PRAGMA integrity_check` and matched the source's
generation, marker and table counts. A digest checked the closed main file
before and after the pairs. A reader pinned generation 1 while another
connection committed generation 2 and a new note, then wrote a pending note.
Every live backup saw generation 2 and the committed note. The reader still
saw generation 1. The writer kept its transaction, the WAL size stayed
constant and the reader saw generation 2 after both transactions ended.
Failure controls change counts, markers, generation, file contents or the
source and check that the benchmark refuses the result and cleans up.

The [lock tests](../tests/test_scratch_snapshots.py) release a real
exclusive lock on the first busy callback and verify the new commit.
They also hold the lock through a zero retry budget. Both modes of
`hook check`, `check --staged`, `batch --dry-run`, `person living` and
`record apply` exit 1 with a short message on stderr, leave canonical data
unchanged, remove scratch files and succeed after release. An unrelated
SQLite error still propagates.

The crash test exits a writer without closing SQLite and checks that the
snapshot recovers only the committed row. In a separate contention experiment
a writer committed 3,000 rows of 3,600 bytes with WAL autocheckpoint disabled,
inserted one more row and exited with `os._exit`. A barrier started a normal
reader and a backup together on each fresh database. On `2011c069`, 9 of 10
backups failed with `SQLITE_BUSY_RECOVERY` (261). With the retry fix,
nine extended busy results and one ordinary busy result led to ten intact
copies of 3,000 rows. Thread scheduling determines which code appears.

The deterministic tests inject extended busy and locked (262) statuses
and advance a test clock. They cover retry and expiry even when the real
race does not occur. We observed 261 in recovery and simulated 262 only.
All retries share one five-second deadline checked on busy or locked
callbacks. Polling, scheduling and work inside a single SQLite step can
extend elapsed time. An artificial shared-memory lock arrangement without
SQLite's normal coordination lock blocked inside a step until an external
timeout at eight seconds. We did not observe that stall in live recovery.
