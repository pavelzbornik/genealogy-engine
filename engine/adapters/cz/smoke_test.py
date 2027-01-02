#!/usr/bin/env python3
"""Live health check for network archive adapters (ported from rodokmen-skill #125).

Usage:
  smoke_test.py                  -> run one safe search per adapter (no scan downloads)
  smoke_test.py aron kramerius   -> run only named adapters
  smoke_test.py --list           -> list available checks without running them

Statuses: OK | ERROR | UNAVAILABLE | BRAKED | SKIPPED.
Exits 1 only when at least one adapter returns ERROR (portal answered, expected output missing).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
COMMON = os.path.normpath(os.path.join(HERE, "..", "common"))
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

PY = [sys.executable, "-I", "-X", "utf8"]

TESTS = [
    ("aron", ["aron_search.py", "Holice"], "count", False),
    ("portafontium", ["portafontium.py", "parish", "Dolní Bělá"], "dolni-bela", False),
    ("kramerius", ["kramerius.py", 'text_ocr:"Jan Novák" AND datum_begin:[1900 TO 1905]', "3"], "found", False),
    ("anno", ["anno.py", '"Johann Nowak"', "1880", "1890", "1"], "", True),
    ("cintoriny", ["cintoriny.py", "search", "--surname", "Novák", "--pages", "1"], "|", False),
    ("war-dead", ["death_sources.py", "war-dead", "Novák Josef"], "People/Detail", False),
    ("graves", ["death_sources.py", "graves", "Novák Josef"], "grave_id=", False),
    ("notices", ["death_sources.py", "notices", "Novák"], "/parte/oznameni/", False),
    # a made-up name, as JSON: a failure quotes the last line of the output, which then never holds anyone's entry
    ("prague", ["death_sources.py", "prague", "Qqxqq", "Qqx", "--json"], '"total": 0', False),
    ("brno", ["brno_encyklopedie.py", "search", "Bakala dirigent"], "Bakala", False),
    ("mauthausen", ["mauthausen.py", "search", "Novak", "--pages", "1"], "Novak", False),
    ("holocaust", ["holocaust.py", "search", "--surname", "Neumannová", "--given", "Anna", "--pages", "1"], "Neumann", False),
    ("arolsen", ["arolsen.py", "search", "Novák Josef 1905", "--max", "3"], "|", False),
]

NETWORK_SIGNALS = (
    "urlopen error", "timed out", "Connection", "connection", "Name or service",
    "Temporary failure", "CERTIFICATE", "HTTP Error 403", "HTTP Error 5",
    "HTTP Error 429", "Max retries", "remote end closed", "RemoteDisconnected",
    "Errno 104", "Errno 111", "gaierror", "Server Exception", "blocked", "blokac",
)


def evaluate(code: int, stdout: str, stderr: str, expected: str, optional: bool, elapsed: str = "0s") -> tuple[str, str]:
    """Classify (status, detail) from subprocess exit code and output.
    Exit 3 = rate-limit brake stopped the site; exit 4 = waiting for user terms consent."""
    combined = ((stdout or "") + "\n" + (stderr or "")).strip()
    lines = combined.splitlines()
    last = (lines[-1] if lines else "no output")[:140]
    if code == 3:
        return "BRAKED", last
    if code == 4:
        return "SKIPPED", "waiting for user terms consent (run tool's `consent` command)"
    if code == 0 and expected in (stdout or ""):
        return "OK", elapsed
    if any(sig in combined for sig in NETWORK_SIGNALS) or optional:
        return "UNAVAILABLE", last
    return "ERROR", f"{elapsed}; expected {expected!r}; last line: {last}"


def run_check(cmd_spec: list[str], expected: str, optional: bool) -> tuple[str, str]:
    if cmd_spec[0] == "@bash":
        if not shutil.which("bash"):
            return "SKIPPED", "bash not available"
        script_path = os.path.join(HERE, cmd_spec[1])
        cmd = ["bash", script_path, *cmd_spec[2:]]
    else:
        script_path = os.path.join(HERE, cmd_spec[0])
        runner = (
            "import runpy, sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]; "
            "sys.argv = sys.argv[3:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        cmd = [*PY, "-c", runner, HERE, COMMON, script_path, *cmd_spec[1:]]
    if not os.path.exists(script_path):
        return "SKIPPED", f"tool {os.path.basename(script_path)} not present"
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=90)
    except subprocess.TimeoutExpired:
        return "UNAVAILABLE", "timed out after 90s"
    dt = f"{time.monotonic() - t0:.1f}s"
    return evaluate(proc.returncode, proc.stdout, proc.stderr, expected, optional, dt)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "-h" in args or "--help" in args:
        print(__doc__.strip())
        return 0
    if "--list" in args or "--seznam" in args:
        for name, cmd, expected, _ in TESTS:
            print(f"{name:14s} | {' '.join(cmd)} | expect={expected!r}")
        return 0
    wanted = set(args)
    selected = [t for t in TESTS if not wanted or t[0] in wanted]
    if not selected:
        sys.stderr.write(f"Unknown adapter(s): {', '.join(args)}. Use --list.\n")
        return 2
    errors = 0
    for idx, (name, cmd, expected, optional) in enumerate(selected):
        if idx > 0:
            time.sleep(1.5)
        status, detail = run_check(cmd, expected, optional)
        print(f"{status:11s} | {name:14s} | {detail}")
        if status == "ERROR":
            errors += 1
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
