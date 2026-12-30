"""Verify a clean engine commit. See docs/release-verification.md."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
FLOORS = {"css-what": "8.1.0", "domutils": "4.1.0"}
NUMBER = r"(?:0|[1-9][0-9]*)"
TRIPLE = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"


class Incomplete(Exception):
    """The evidence is missing."""


class Failure(Exception):
    """A check contradicted the release contract."""


def command(cwd, *args, env=None, setup=None):
    # Keep child logs, test names, paths and inherited workspace settings out of the report.
    clean = {k: v for k, v in os.environ.items() if not k.startswith(
        ("GENEALOGY_", "GIT_", "PYTHON", "PYTEST_", "NODE_", "NPM_CONFIG_", "npm_config_", "VIRTUAL_ENV"))}
    clean.pop("UV_PYTHON", None)
    clean.update(UV_PYTHON_DOWNLOADS="never", PLAYWRIGHT_SKIP_BROWSER_GC="1", ASTRO_TELEMETRY_DISABLED="1",
                 npm_config_audit="false", npm_config_fund="false", NO_COLOR="1")
    clean.update(env or {})
    try:
        with subprocess.Popen(args, cwd=cwd, env=clean, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True) as child:
            try:
                output = child.communicate(timeout=1800)[0]
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                # Stop only the process group this invocation created, including test workers.
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise Incomplete("command timed out or interrupted") from None
    except OSError:
        raise Incomplete(f"{setup or 'required command'} unavailable") from None
    if child.returncode:
        if setup:
            raise Incomplete(f"{setup} unavailable", child.returncode)
        raise Failure("command failed", child.returncode)
    return output.decode("utf-8", errors="replace").strip()


def version(root, cli):
    source = (root / "engine/__init__.py").read_text(encoding="utf-8")
    docs = (root / "docs/versioning.md").read_text(encoding="utf-8")
    match = re.search(rf'^__version__ = "({TRIPLE})"$', source, re.M)
    if not match or cli != f"genealogy-engine {match[1]}":
        raise Failure("source and CLI version mismatch")
    if f"The engine is in development at **{match[1]}**" not in docs or f"`{cli}`" not in docs:
        raise Failure("stale version guide")
    return match[1]


def wheels(output, expected):
    lines = iter(output.splitlines())
    installs = {}
    for kind in ("checkout", "standalone"):
        if next(lines, "") != f"Building {kind}":
            raise Incomplete("missing wheel build")
        installs[kind] = []
        for python in ("3.9", "3.14"):
            match = re.fullmatch(rf"Passed on Python ({TRIPLE}) with genealogy-engine ({TRIPLE})", next(lines, ""))
            if not match or not match[1].startswith(python + "."):
                raise Incomplete("missing Python install")
            if match[2] != expected:
                raise Failure("wheel version mismatch")
            installs[kind].append(match[1])
    if next(lines, None) is not None:
        raise Incomplete("unexpected wheel results")
    return installs


def node_tests(output):
    # Node prints TAP or spec summaries depending on its version and terminal.
    rows = re.findall(r"^(?:#|ℹ) (tests|pass|fail|cancelled|skipped|todo) ([0-9]+)$", output, re.M)
    counts = {key: int(value) for key, value in rows}
    if (len(rows) != 6 or len(counts) != 6 or not counts["tests"] or counts["pass"] != counts["tests"]
            or any(counts[key] for key in ("fail", "cancelled", "skipped", "todo"))):
        raise Incomplete("missing, skipped or unfinished Node tests")
    return counts["pass"]


def numbers(value):
    return tuple(map(int, value.split(".")))


def selectors(tree):
    versions = {name: set() for name in FLOORS}

    def visit(package):
        for name, child in package.get("dependencies", {}).items():
            if name in FLOORS:
                value = child.get("version", "")
                if not re.fullmatch(TRIPLE, value) or numbers(value) < numbers(FLOORS[name]):
                    raise Failure(f"{name} below fixed version or invalid")
                versions[name].add(value)
            visit(child)

    visit(tree)
    if not all(versions.values()):
        raise Failure("selector dependency missing")
    return {name: sorted(values, key=numbers) for name, values in versions.items()}


def lock_versions(web):
    manifest = json.loads((web / "package.json").read_text(encoding="utf-8"))
    packages = json.loads((web / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    for field in ("name", "version", "dependencies", "devDependencies", "optionalDependencies", "engines"):
        if packages[""].get(field) != manifest.get(field):
            raise Failure("lockfile differs from manifest")
    if manifest["engines"]["node"] != ">=" + MIN_NODE:
        raise Failure("Node minimum differs from matrix")
    # Include nested copies even if npm ls omits them on this platform.
    copies = {}
    for path, entry in packages.items():
        name = path.split("/")[-1]
        if name in FLOORS:
            copies[path] = {"dependencies": {name: {"version": entry["version"]}}}
    return selectors({"dependencies": copies})


def require_web_suites(web):
    scripts = json.loads((web / "package.json").read_text(encoding="utf-8"))["scripts"]
    suites = {path.relative_to(web).as_posix() for path in (web / "scripts").glob("*Privacy.mjs")}
    privacy = scripts.get("test:privacy", "").split()
    if (scripts.get("test") != "node --test scripts/*.test.mjs"
            or privacy[:2] != ["node", "--test"]
            or not {"scripts/researchPrivacy.mjs", "scripts/livingPrivacy.mjs", "scripts/crossOutputPrivacy.mjs"} <= suites
            or not suites <= set(privacy)):
        raise Incomplete("website or privacy suite missing")


class Outcomes:
    def __init__(self):
        self.passed = set()
        self.skipped = set()

    def counts(self):
        return {"passed": len(self.passed), "skipped": len(self.skipped)}

    def require_modules(self, modules):
        wanted = {"tests." + name for name in modules}
        found = {module for module, _ in self.passed if module in wanted}
        if wanted != found or any((module or case) in wanted for module, case in self.skipped):
            raise Incomplete("required Python module missing or skipped")
        return sum(module in wanted for module, _ in self.passed)

    def require_reruns(self, rerun):
        if rerun.skipped:
            raise Incomplete("optional suite skipped required checks")
        for module, name in self.skipped:
            # Pytest reports this collection skip under the dotted module name.
            if not module and name == "tests.test_book_layout":
                rerun.require_modules(["test_book_layout"])
                continue
            if (module, name) not in rerun.passed:
                raise Incomplete("gate skips lack matching passes")


def outcomes(path):
    results = Outcomes()
    try:
        suite, = ElementTree.parse(path).getroot().findall("testsuite")
        for case in suite.findall("testcase"):
            target = results.skipped if case.find("skipped") is not None else results.passed
            target.add((case.attrib["classname"], case.attrib["name"]))
        if (suite.attrib["errors"] == suite.attrib["failures"] == "0" and results.passed
                and int(suite.attrib["tests"]) == len(results.passed) + len(results.skipped)
                and int(suite.attrib["skipped"]) == len(results.skipped)):
            return results
    except (ElementTree.ParseError, OSError, KeyError, ValueError):
        pass
    raise Incomplete("missing or inconsistent pytest results")


MIN_NODE = "22.23.4"
GROUPS = {
    "version-tests": ["test_engine_version", "test_engine_packaging"],
    "cli": ["test_cli_lifecycle", "test_chart_report_contract",
            "test_cli_contract_adapters", "test_cli_contract_edits", "test_cli_contract_operations",
            "test_cli_contract_refusals", "test_cli_contract_reports"],
    "migration": ["test_workspace_upgrades", "test_engine_migrate_v1", "test_migrate", "test_incremental_sync"],
}
CHECKS = ("source", "version", "lock", "tools", "full-gate", *GROUPS, "optional-install", "renderers",
          "gate-skips", "wheels", "web-fixture", "minimum-install", "minimum-web", "minimum-privacy",
          "current-install", "current-web", "current-privacy", "final-source")


class Report:
    def __init__(self):
        self.commit = None
        self.checks = {name: {"status": "incomplete", "reason": "not run"} for name in CHECKS}
        self.start("source")

    def start(self, name):
        self.row = self.checks[name]
        self.row.clear()
        self.row["status"] = "incomplete"

    def passed(self, **details):
        self.row.update(status="passed", **details)

    def finish(self):
        statuses = {row["status"] for row in self.checks.values()}
        overall = "failed" if "failed" in statuses else "incomplete" if "incomplete" in statuses else "passed"
        print(f"Release verification {self.commit or 'unknown'} {overall}", file=sys.stderr)
        for name, row in self.checks.items():
            facts = " ".join(f"{key}={value}" for key, value in row.items() if key != "status")
            print(f"  {name} {row['status']} {facts}".rstrip(), file=sys.stderr)
        print(json.dumps(dict(schema_version=1, commit=self.commit, status=overall, checks=self.checks)))
        return {"passed": 0, "failed": 1, "incomplete": 2}[overall]


def clean_commit(source, report):
    commit = command(source, "git", "rev-parse", "--verify", "HEAD")
    if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit):
        raise Incomplete("cannot identify commit")
    if report.commit and commit != report.commit:
        raise Incomplete("source moved")
    report.commit = commit
    if command(source, "git", "status", "--porcelain", "--untracked-files=all"):
        raise Incomplete("dirty checkout")


def verify(source, tmp, report):
    clean_commit(source, report)
    root = tmp / "checkout"
    command(tmp, "git", "clone", "--quiet", "--shared", "--no-checkout", source, root)
    command(root, "git", "checkout", "--quiet", "--detach", report.commit)
    clean_commit(root, report)
    report.passed()

    report.start("version")
    engine = version(root, command(root, sys.executable, "-I", "-S", "cli.py", "--version"))
    report.passed(engine=engine)
    report.start("lock")
    locked = lock_versions(root / "engine/web")
    require_web_suites(root / "engine/web")
    report.passed(packages=locked)

    matrix(root, tmp, report, engine, locked)
    report.start("final-source")
    clean_commit(root, report)
    clean_commit(source, report)
    report.passed()


def main(source=ROOT):
    report = Report()
    previous_tmp = os.environ.get("TMPDIR")
    try:
        with tempfile.TemporaryDirectory(prefix="verify-release-") as directory:
            # Node fixtures and nested test commands create their own temporary directories.
            os.environ["TMPDIR"] = directory
            verify(source, Path(directory), report)
    except (Failure, Incomplete) as exc:
        report.row.update(status="failed" if isinstance(exc, Failure) else "incomplete", reason=exc.args[0])
        if len(exc.args) == 2:
            report.row["exit_code"] = exc.args[1]
    except KeyboardInterrupt:
        report.row.update(status="incomplete", reason="interrupted")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        report.row.update(status="incomplete", reason="invalid or unavailable evidence")
    finally:
        if previous_tmp is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = previous_tmp
    return report.finish()


LIBRARIES = ("weasyprint", "pymupdf", "pillow", "duckdb", "pyarrow")
READER_TESTS = (
    "reader_compatibility", "optional_data_readers", "*gedcom*", "publication*", "*chart*", "book_*",
    "export_book", "pdf_facts", "privacy_contracts", "layout", "organic_sizes", "lifelines_hourglass",
    "it_rubrica", "batch", "open_data",
)
REAL_RENDERERS = {
    ("tests.test_privacy_contracts", "test_approval_and_reader_files_follow_portrait_permission"),
    ("tests.test_gedcom_privacy", "test_real_book_pdfs_keep_restrictions_and_drop_protected_branches_when_shared"),
    ("tests.test_publication_package", "test_real_edition_contains_only_approved_artwork_stories_and_portraits"),
    ("tests.test_publication_package", "test_reader_portraits_are_no_larger_than_1600_px"),
}


def reader_tests(root):
    tests = set()
    for pattern in READER_TESTS:
        paths = list(root.glob(f"tests/test_{pattern}.py"))
        if not paths:
            raise Incomplete("required reader tests absent")
        tests.update(str(path.relative_to(root)) for path in paths)
    return sorted(tests)


def python_checks(root, tmp, report, engine):
    report.start("full-gate")
    results = tmp / "gate.xml"
    runner = ("uvx", "--from", "pytest", "--with", "pytest-xdist")
    # Keep uvx's normal choice, which can differ from the verifier's own Python.
    probe = "import sys, pytest, xdist; print(sys.version.split()[0]); print(sys._base_executable)"
    selected = command(root, *runner, "python", "-I", "-c", probe, env={"UV_ISOLATED": "1"},
                       setup="uvx, pytest or pytest-xdist")
    version, _, executable = selected.partition("\n")
    if not re.fullmatch(TRIPLE, version) or not Path(executable).is_absolute():
        raise Incomplete("gate interpreter unavailable")
    report.row["python"] = version
    command(root, *runner, "pytest", "-q", "-n", "4", "--junitxml", results, "--basetemp", tmp / "gate",
            env={"UV_ISOLATED": "1", "UV_PYTHON": executable})
    gate = outcomes(results)
    report.passed(**gate.counts())
    for name, modules in GROUPS.items():
        report.start(name)
        report.passed(passed=gate.require_modules(modules))

    report.start("optional-install")
    venv = tmp / "readers"
    python = venv / "bin/python"
    command(root, "uv", "venv", "--python", "3.14", venv, setup="Python 3.14 environment")
    command(root, "uv", "pip", "install", "--python", python, "pytest", "pytest-xdist",
            "weasyprint==70.0", *LIBRARIES[1:], setup="optional libraries")
    probe = ("import json, weasyprint, pymupdf, PIL, duckdb, pyarrow; from importlib.metadata import version; "
             f"print(json.dumps({{key:version(key) for key in {LIBRARIES!r}}}))")
    versions = json.loads(command(root, python, "-I", "-c", probe, setup="optional libraries or native dependencies"))
    if (set(versions) != set(LIBRARIES) or versions["weasyprint"] != "70.0"
            or not all(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", v) for v in versions.values())):
        raise Incomplete("optional library versions unverified")
    report.passed(packages=versions)

    report.start("renderers")
    tests = reader_tests(root)
    results = tmp / "optional.xml"
    command(root, python, "-m", "pytest", "-q", "-rs", "-n", "2", "--junitxml", results,
            "--basetemp", tmp / "optional", *tests)
    optional = outcomes(results)
    report.row.update(optional.counts())
    optional.require_modules([Path(test).stem for test in tests])
    if not REAL_RENDERERS <= optional.passed or optional.skipped:
        raise Incomplete("missing real renderer results or required tests skipped")
    report.passed()

    report.start("gate-skips")
    gate.require_reruns(optional)
    report.passed(covered=len(gate.skipped))
    report.start("wheels")
    output = command(root, "uv", "run", "--isolated", "--no-project", "--python", "3.14", "tests/check_wheels.py")
    report.passed(installs=wheels(output, engine))


def web_checks(root, family, report, label, env, locked):
    web = root / "engine/web"
    report.start(label + "-install")
    command(web, "npm", "ci", "--no-audit", "--include=dev", "--engine-strict", env=env, setup="npm ci")
    for flags in ([], ["--package-lock-only"]):
        listing = command(web, "npm", "ls", "--all", "--json", *flags, *FLOORS, env=env)
        if selectors(json.loads(listing)) != locked:
            raise Failure("installed or resolved selectors differ from lockfile")
    command(web, "npx", "--no-install", "playwright", "install", "chromium", env=env, setup="Playwright Chromium")
    report.passed(packages=locked)

    report.start(label + "-web")
    database = family / "work/engine.sqlite"
    if not database.is_file():
        raise Incomplete("missing fictional database")
    output = command(web, "npm", "test", env={**env, "GENEALOGY_ENGINE_DB": str(database)})
    report.passed(passed=node_tests(output))
    report.start(label + "-privacy")
    output = command(web, "npm", "run", "test:privacy", env=env)
    report.passed(passed=node_tests(output))


def matrix(root, tmp, report, engine, locked):
    report.start("tools")
    if os.name != "posix":
        raise Incomplete("release checks need a POSIX host")
    for python in ("3.9", "3.14"):
        command(root, "uv", "python", "find", python, setup=f"uv or Python {python}")
    magick = command(root, "magick", "-version", setup="ImageMagick 7")
    match = re.match(r"Version: ImageMagick (7\.[0-9]+\.[0-9]+(?:-[0-9]+)?)\b", magick)
    if not match:
        raise Incomplete("ImageMagick 7 required")
    report.row.update(magick=match[1])
    minimum = os.environ.get("RELEASE_NODE_MIN_BIN")
    if not minimum or not Path(minimum).is_absolute():
        raise Incomplete("set RELEASE_NODE_MIN_BIN to the minimum Node bin directory")
    environments = {"minimum": {"PATH": minimum + os.pathsep + os.environ["PATH"]}, "current": {}}
    for label, env in environments.items():
        data = json.loads(command(root / "engine/web", "npm", "--versions", "--json", env=env,
                                  setup=f"{label} Node or npm"))
        if not all(re.fullmatch(TRIPLE, data[name]) for name in ("node", "npm")):
            raise Incomplete("unrecognized Node or npm version")
        report.row[label] = {"node": data["node"], "npm": data["npm"]}
        if label == "minimum" and data["node"] != MIN_NODE:
            raise Incomplete("minimum Node unavailable")
        if label == "current" and numbers(data["node"])[0] <= numbers(MIN_NODE)[0]:
            raise Incomplete("put a newer Node major on PATH")
    report.passed()

    python_checks(root, tmp, report, engine)
    report.start("web-fixture")
    family = tmp / "family"
    fixture = ("python3", "-m", "engine.web.scripts.fixtures.living_family", family, "en", "true")
    command(root, *fixture)
    with (family / "data/news.md").open("a", encoding="utf-8", newline="\n") as news:
        news.write("- New map of [Brookford](/place/pl_brookford/).\n")
    command(root, *fixture)
    report.passed()
    for label, env in environments.items():
        web_checks(root, family, report, label, env, locked)


if __name__ == "__main__":
    if os.name == "posix":
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        signal.signal(signal.SIGHUP, signal.default_int_handler)
    sys.exit(main())
