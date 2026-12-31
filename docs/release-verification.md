# Verify one engine commit

Run `just verify-release` (or `just test-release`, which runs the same command)
from a clean Git checkout on a POSIX host. You can also run
[tests/verify_release.py](../tests/verify_release.py) directly with
`python3 -I -S`. The verifier checks the current commit without tagging or
publishing it. Keep the JSON report outside the checkout. A new untracked file
makes the source dirty, even if the shell created it to capture the report.

## Prepare the host

Install Git, `just`, `uv` with `uvx`, Python 3.9 and 3.14, and a working
`python3`. Install ImageMagick 7 (`magick`), the native libraries for
WeasyPrint and the system libraries for Playwright Chromium. Put a current Node
major newer than 22 and npm on `PATH`. Point `RELEASE_NODE_MIN_BIN` at the
absolute path of a second bin directory containing Node 22.23.4. The verifier
checks which Node version npm actually uses in each environment.

```sh
export RELEASE_NODE_MIN_BIN="$HOME/node-v22.23.4/bin"
report=$(mktemp)
just verify-release > "$report"
```

`just test-release > "$report"` and
`python3 -I -S tests/verify_release.py > "$report"` run the same checks with
the same arguments, output and exit codes. Pass `--offline` or set
`UV_OFFLINE=1` to run offline against warm local `uv`, npm and Playwright
caches. In offline mode, `npm ci` runs with `--offline`, `uv` and `uvx` receive
`UV_OFFLINE=1`, and Playwright checks the cached Chromium executable without
downloading. Missing cached wheels, packages or Chromium binaries report
`incomplete` (exit 2).

The verifier strips inherited workspace, test, Python, Node and legacy brake
overrides (`SLUSNE_STAV`, `SLUSNE_CURL`) from child processes. Tests use
fictional workspaces and local services. The verifier makes a temporary local
clone at the recorded commit and removes its clone, virtual environments,
fixtures and test output on normal exit, Ctrl-C, SIGTERM or SIGHUP. On POSIX,
the verifier installs its own SIGHUP handler, so SIGHUP interrupts a run with
status `incomplete` even under `nohup`. A forced kill can leave temporary
files. Package and browser caches can persist. Playwright browser garbage
collection stays off.

## Help and report examples

Check the command options with `just verify-release --help` or
`just test-release --help`:

```text
usage: verify_release.py [-h] [--offline]

Verify a clean engine commit against the release matrix. Writes a JSON report
to stdout and a human summary to stderr. See docs/release-verification.md.

options:
  -h, --help  show this help message and exit
  --offline   use local package, wheel and browser caches only; report missing
              prerequisites as incomplete (also enabled by UV_OFFLINE=1)
```

Standard error shows a summary. Standard output contains one JSON object with
`schema_version` 1, the full `commit`, overall `status` and a `checks` object
keyed by check name. Each check records its status and applicable versions,
counts or reason. A command error includes its exit code. The report omits
child output, paths, fixture text and individual test IDs.

```json
{
  "schema_version": 1,
  "commit": "<40-hex commit>",
  "status": "passed",
  "checks": {
    "source": {"status": "passed"},
    "version": {"status": "passed", "engine": "0.2.0"},
    "lock": {"status": "passed", "packages": {"css-what": ["8.1.0"], "domutils": ["4.1.2"]}},
    "tools": {"status": "passed", "magick": "7.1.2-18", "offline": false,
              "minimum": {"node": "22.23.4", "npm": "11.19.1"},
              "current": {"node": "24.22.3", "npm": "11.19.1"}},
    "full-gate": {"status": "passed", "python": "3.13.18", "passed": 8500, "skipped": 41},
    "version-tests": {"status": "passed", "passed": 7},
    "cli": {"status": "passed", "passed": 107},
    "migration": {"status": "passed", "passed": 51},
    "regressions": {"status": "passed", "passed": 180},
    "optional-install": {"status": "passed", "packages": {"weasyprint": "70.0", "pymupdf": "2.3", "pillow": "13.0.0", "duckdb": "2.0.1", "pyarrow": "27.0.0"}},
    "renderers": {"status": "passed", "passed": 2800, "skipped": 0},
    "gate-skips": {"status": "passed", "covered": 41},
    "publication-no-magick": {"status": "passed", "passed": 7, "skipped": 0},
    "python39": {"status": "passed", "python": "3.9.25", "passed": 390, "skipped": 6},
    "python39-fixture": {"status": "passed", "python": "3.9.25"},
    "wheels": {"status": "passed",
               "installs": {"checkout": ["3.9.25", "3.14.4"], "standalone": ["3.9.25", "3.14.4"]},
               "desk_assets": ["index.html", "desk.js", "profile.js", "evidence.js", "tree.js", "labels.js", "desk.css"]},
    "web-fixture": {"status": "passed", "python": "3.13.18"},
    "minimum-install": {"status": "passed", "packages": {"css-what": ["8.1.0"], "domutils": ["4.1.2"]}},
    "minimum-web": {"status": "passed", "passed": 415},
    "minimum-privacy": {"status": "passed", "passed": 10},
    "current-install": {"status": "passed", "packages": {"css-what": ["8.1.0"], "domutils": ["4.1.2"]}},
    "current-web": {"status": "passed", "passed": 415},
    "current-privacy": {"status": "passed", "passed": 10},
    "final-source": {"status": "passed"}
  }
}
```

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `passed` | All checks passed for the same clean commit. |
| 1 | `failed` | A command failed or results contradicted a compatibility requirement. |
| 2 | `incomplete` | A prerequisite, required test or result was missing, or the checkout changed. |

The run stops at the first unsuccessful check. Later checks remain `incomplete`
with reason `not run`. A missing report also leaves the commit unverified. Use
the named check below to reproduce a problem locally. After fixing it, repeat
the whole run on the intended commit.

## What the verifier runs

* **Version and full gate (`version`, `full-gate`, `version-tests`, `cli`,
  `migration`, `regressions`).** The [version guide](versioning.md), source and
  CLI must agree. The [four-worker gate](../AGENTS.md#gate) keeps the
  interpreter that `uvx` selects and records its version. Its JUnit XML
  supplies results for the version and packaging tests,
  [CLI contracts](cli-contracts.md#checking-a-change),
  [migration tests](workspace-upgrades.md#repeat-the-checks) and integrated
  regressions covering volume privacy and stale projection recovery, conflicting
  stillbirth dates, private GEDCOM death ranges and uncertain death cutoffs,
  book publication and reuse, and JPEG metadata fallback.
* **Optional renderers (`optional-install`, `renderers`, `gate-skips`).** The
  [reader checks](reader-compatibility.md#running-the-checks) run with two
  workers on Python 3.14 in a fresh environment with WeasyPrint 70.0, PyMuPDF,
  Pillow, DuckDB and PyArrow, and working ImageMagick 7 on `PATH`. The verifier
  requires real PDF, edition and portrait checks, including withdrawal of
  portrait permission. The gate keeps its original skip count. Each skip needs
  a matching pass here, including the parameter ID. A collection skip for the
  book layout module needs passing tests from that module. Any remaining skip
  leaves verification `incomplete`.
* **Publication without ImageMagick (`publication-no-magick`).** Using the same
  Python 3.14 optional environment with `magick` hidden from `PATH`, the
  verifier runs `tests/test_book_image_metadata.py` and
  `tests/test_privacy_contracts.py::test_approval_and_reader_files_follow_portrait_permission`.
  This checks approved print and reader PDFs, JPEG metadata stripping and
  portrait permission withdrawal when ImageMagick cannot produce thumbnails.
* **Targeted Python 3.9 compatibility (`python39`, `python39-fixture`).** See
  [Python 3.9 subset](#python-39-subset) below.
* **Wheels and Desk assets (`wheels`).** The [wheel check](packaging.md) builds
  checkout and standalone wheels. Before running `tests/check_wheels.py`, the
  verifier confirms it checks every Desk asset (`index.html`, `desk.js`,
  `profile.js`, `evidence.js`, `tree.js`, `labels.js`, `desk.css`) over
  loopback during `check_install`. Both wheels must install without
  dependencies on Python 3.9 and 3.14 and report the source version.
* **Website and privacy (`web-fixture`, `minimum-*`, `current-*`).** The
  verified full-gate Python executable builds and re-syncs the fictional Vale
  fixture with the added Brookford news item. Each Node version gets a fresh
  `npm ci --no-audit` (`--offline` when offline). The verifier compares the
  manifest and lockfile, then checks `npm ls --all css-what domutils` with and
  without `--package-lock-only`. Every copy must meet the
  [known floors](web-dependencies.md) of `css-what` 8.1.0 and `domutils` 4.1.0.
  This check uses local dependency metadata and makes no advisory queries. Each
  installation runs `npm test` with the fictional database (requiring the
  filtered profile age regression cases in `unnamedPeople.test.mjs`) and
  `npm run test:privacy` with research, living person and cross-output fixtures.
  Both commands need positive test counts and zero skips.

## Python 3.9 subset

The `python39` check runs a targeted 27-module subset with two workers under
Python 3.9 (`uvx --python 3.9 --from pytest --with pytest-xdist`), followed by
`python39-fixture`, which runs the fictional Vale fixture and re-sync under the
verified Python 3.9 interpreter in a fresh temporary directory. Missing Python
3.9, `pytest`, `pytest-xdist`, required modules or fixture outputs stop the run
with status `incomplete` (exit 2). Setup errors or test failures stop with
status `failed` (exit 1).

| Area | Modules |
| --- | --- |
| CLI and database boundaries | `test_cli_lifecycle`, `test_command_boundaries`, `test_database_boundaries` |
| Sync and recovery | `test_database_rebuild`, `test_incremental_sync`, `test_volume_reader_facts`, `test_reasoner_sync` |
| Scratch handling | `test_batch_scratch`, `test_scratch_snapshots` |
| Offline adapters and policy | `test_adapter_interfaces`, `test_adapter_dispatch`, `test_brake_proxy_policy` |
| Privacy and GEDCOM masking | `test_person_privacy`, `test_gedcom_privacy`, `test_privacy_contracts`, `test_engine_gedcom`, `test_unnamed_people` |
| Book publication and reuse | `test_book_library`, `test_book_pending_sync`, `test_book_reuse`, `test_python39_writes`, `test_book_image_metadata` |
| Place index concurrency | `test_place_index_threads`, `test_open_data_threads` |
| Open data and accuracy | `test_open_data`, `test_open_data_year_conflicts`, `test_research_accuracy` |

**Difference from a full suite and exclusions.** This subset does not replace
the four-worker full gate. It runs 27 targeted modules rather than the entire
test suite, and it does not install optional renderer or DuckDB packages on
Python 3.9. WeasyPrint 70.0 requires Python 3.10 or later, so the six optional
WeasyPrint/PyMuPDF and DuckDB test cases inside `test_gedcom_privacy`,
`test_privacy_contracts` and `test_open_data` skip on Python 3.9 and must match
passing cases in the Python 3.14 `renderers` run. Any other skip on Python 3.9
fails closed as `incomplete`. Any supplemental Python 3.9 renderer run with an
older WeasyPrint release is outside this pinned check and must be reported
separately.

Run the verifier's offline controls with
`uvx --offline --from pytest pytest -q tests/test_verify_release.py`
when pytest is cached. These tests simulate the expensive commands.
