# Verify one engine commit

Run the [verifier](../tests/verify_release.py) from a clean Git checkout on
a POSIX host. It checks the current commit without tagging or publishing it.
Keep the JSON report outside the checkout. A new untracked file makes the
source dirty, even if the shell created it to capture the report.

## Prepare the host

Install Git, uv with uvx, Python 3.9 and 3.14, and a working `python3`.
Install ImageMagick 7 (`magick`), the native libraries for WeasyPrint and
the system libraries for Playwright Chromium. Put a current Node major
newer than 22 and npm on `PATH`. Point `RELEASE_NODE_MIN_BIN` at the
absolute path of a second bin directory containing Node 22.23.4. The
verifier checks which Node version npm actually uses in each environment.

```sh
export RELEASE_NODE_MIN_BIN="$HOME/node-v22.23.4/bin"
report=$(mktemp)
python3 -I -S tests/verify_release.py > "$report"
```

The example assumes you installed the minimum Node there. Package and
Chromium installs need network access or warm caches. The tests use
fictional workspaces and local services. The verifier makes a temporary
local clone at the recorded commit. It removes its clone, virtual
environment, fixtures and test output on normal exit, Ctrl-C, SIGTERM
or SIGHUP. A forced kill can leave temporary files. Package and browser
caches can persist. Playwright browser garbage collection stays off.

## Read the result

Standard error shows a summary. Standard output contains one JSON object
with `schema_version` 1, the full `commit`, overall `status` and a `checks`
object keyed by check name. Each check records its status and applicable
versions, counts or reason. A command error includes its exit code.
The report omits child output, paths, fixture text and individual test IDs.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `passed` | All checks passed for the same clean commit. |
| 1 | `failed` | A command failed or results contradicted a compatibility requirement. |
| 2 | `incomplete` | A prerequisite, required test or result was missing, or the checkout changed. |

The run stops at the first unsuccessful check. Later checks remain `incomplete`
with reason `not run`. A missing report also leaves the commit unverified.
Use the named check below to reproduce a problem locally. After fixing it,
repeat the whole run on the intended commit.

## What the verifier runs

* The [version guide](versioning.md), source and CLI must agree. The
  [four-worker gate](../AGENTS.md#gate) uses the Python interpreter that
  launched the verifier and records its version. It supplies JUnit results for the
  version and packaging tests, [CLI contracts](cli-contracts.md#checking-a-change)
  and [migration tests](workspace-upgrades.md#repeat-the-checks).
* The [reader checks](reader-compatibility.md#running-the-checks) run
  with two workers in a fresh environment with WeasyPrint 70.0, PyMuPDF,
  Pillow, DuckDB and PyArrow. The verifier requires real PDF, edition
  and portrait checks, including withdrawal of portrait permission.
  The gate keeps its original skip count. Each skip
  needs a matching pass here, including the parameter ID. A collection
  skip for the book layout module needs passing tests from that module.
  Any remaining skip leaves verification incomplete.
* The [wheel check](packaging.md) builds checkout and standalone wheels.
  Both must install without dependencies on Python 3.9 and 3.14 and
  report the source version.
* Each Node version gets a fresh `npm ci --no-audit`. The verifier compares
  the manifest and lockfile, then checks `npm ls --all css-what domutils`
  with and without `--package-lock-only`. Every copy must meet the
  [known floors](web-dependencies.md) of css-what 8.1.0 and domutils 4.1.0.
  This check uses local dependency metadata. It makes no advisory queries.
* Each installation runs `npm test` with the fictional database and
  added news item from the reader guide, then `npm run test:privacy`
  with research, living person and cross-output fixtures. Both commands
  need positive test counts and zero skips.

Run the verifier's offline controls with
`uvx --offline --from pytest pytest -q tests/test_verify_release.py`
when pytest is cached. These tests simulate the expensive commands.
