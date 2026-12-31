"""Verify a clean engine commit. See docs/release-verification.md."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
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
DESK_ASSETS = ("index.html", "desk.js", "profile.js", "evidence.js", "tree.js", "labels.js", "desk.css")
WEB_REGRESSIONS = (
    "removing the only death record with a restricted witness keeps the age off the timeline",
    "scrubbing a shared birth outcome keeps the named child's private death age off the timeline",
    "filtering preserves public evidence, ordinary accounts and witness ages",
)


class Incomplete(Exception):
    """The evidence is missing."""


class Failure(Exception):
    """A check contradicted the release contract."""


def is_offline(offline=False):
    if offline:
        return True
    return os.environ.get("UV_OFFLINE", "").strip().lower() in {"1", "true", "yes", "on"}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="verify_release.py",
        description=(
            "Verify a clean engine commit against the release matrix. "
            "Writes a JSON report to stdout and a human summary to stderr. "
            "See docs/release-verification.md."
        ),
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use local package, wheel and browser caches only; report missing prerequisites as incomplete (also enabled by UV_OFFLINE=1)",
    )
    return parser.parse_args(argv)


def command(cwd, *args, env=None, setup=None, offline=False):
    # Keep child logs, test names, paths and inherited workspace settings out of the report.
    clean = {k: v for k, v in os.environ.items() if not k.startswith(
        ("GENEALOGY_", "GIT_", "PYTHON", "PYTEST_", "NODE_", "NPM_CONFIG_", "npm_config_", "VIRTUAL_ENV"))}
    for key in ("UV_PYTHON", "SLUSNE_STAV", "SLUSNE_CURL"):
        clean.pop(key, None)
    clean.update(UV_PYTHON_DOWNLOADS="never", PLAYWRIGHT_SKIP_BROWSER_GC="1", ASTRO_TELEMETRY_DISABLED="1",
                 npm_config_audit="false", npm_config_fund="false", NO_COLOR="1")
    if is_offline(offline):
        clean["UV_OFFLINE"] = "1"
        clean["npm_config_offline"] = "true"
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


def no_magick_path(tmp, path_env=None):
    """Build a temporary PATH where ImageMagick (`magick`) is absent while other commands remain."""
    raw = os.environ.get("PATH", "") if path_env is None else path_env
    root = tmp / "no-magick-path"
    root.mkdir(exist_ok=True)
    parts = []
    for index, entry in enumerate(raw.split(os.pathsep)):
        if not entry:
            continue
        directory = Path(entry)
        try:
            has_magick = (directory / "magick").exists()
        except OSError:
            has_magick = False
        if not has_magick:
            parts.append(entry)
            continue
        shim = root / f"bin-{index}"
        shim.mkdir(exist_ok=True)
        try:
            for child in directory.iterdir():
                if child.name == "magick":
                    continue
                target = shim / child.name
                if not target.exists() and not target.is_symlink():
                    target.symlink_to(child)
        except OSError:
            raise Incomplete("could not isolate ImageMagick from PATH") from None
        parts.append(str(shim))
    filtered = os.pathsep.join(parts)
    if shutil.which("magick", path=filtered) is not None:
        raise Incomplete("could not hide ImageMagick from PATH")
    return filtered


def version(root, cli):
    source = (root / "engine/__init__.py").read_text(encoding="utf-8")
    docs = (root / "docs/versioning.md").read_text(encoding="utf-8")
    match = re.search(rf'^__version__ = "({TRIPLE})"$', source, re.M)
    if not match or cli != f"genealogy-engine {match[1]}":
        raise Failure("source and CLI version mismatch")
    if f"The engine is in development at **{match[1]}**" not in docs or f"`{cli}`" not in docs:
        raise Failure("stale version guide")
    return match[1]


def require_wheel_desk_checks(root):
    missing = [name for name in DESK_ASSETS if not (root / "engine/desk" / name).is_file()]
    if missing:
        raise Incomplete("Desk assets missing from checkout")
    try:
        tree = ast.parse((root / "tests/check_wheels.py").read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        raise Incomplete("wheel verification script unavailable") from None
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    desk_fn, install_fn = functions.get("check_desk"), functions.get("check_install")
    if desk_fn is None or install_fn is None:
        raise Incomplete("wheel Desk asset checks missing")
    checked = {node.value for node in ast.walk(desk_fn)
               if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    calls_desk = any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "check_desk"
        for node in ast.walk(install_fn)
    )
    if not set(DESK_ASSETS) <= checked or not calls_desk:
        raise Incomplete("wheel Desk asset checks missing")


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


def node_tests(output, required=()):
    # Node prints TAP or spec summaries depending on its version and terminal.
    rows = re.findall(r"^(?:#|ℹ) (tests|pass|fail|cancelled|skipped|todo) ([0-9]+)$", output, re.M)
    counts = {key: int(value) for key, value in rows}
    if (len(rows) != 6 or len(counts) != 6 or not counts["tests"] or counts["pass"] != counts["tests"]
            or any(counts[key] for key in ("fail", "cancelled", "skipped", "todo"))):
        raise Incomplete("missing, skipped or unfinished Node tests")
    for name in required:
        pattern = rf"^[ \t]*(?:ok [0-9]+ - |✔ ){re.escape(name)}(?: \([^)]+\))?$"
        if not re.search(pattern, output, re.M):
            raise Incomplete("required website regression test missing")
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
            or not (web / "scripts/unnamedPeople.test.mjs").is_file()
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

    def require_cases(self, cases):
        for module, wanted in cases:
            if wanted.endswith("[*]"):
                prefix = wanted[:-3] + "["
                hits = [name for mod, name in self.passed if mod == module and name.startswith(prefix)]
                skips = [name for mod, name in self.skipped if mod == module and name.startswith(prefix)]
                if not hits or skips:
                    raise Incomplete("required Python test case missing or skipped")
            elif (module, wanted) not in self.passed or (module, wanted) in self.skipped:
                raise Incomplete("required Python test case missing or skipped")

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
    "regressions": [
        "test_volume_reader_facts", "test_unnamed_people", "test_engine_gedcom",
        "test_book_image_metadata", "test_book_library", "test_book_pending_sync",
        "test_book_reuse", "test_python39_writes",
    ],
}
REGRESSION_CASES = (
    # E29 volume privacy and stale projection recovery
    ("tests.test_volume_reader_facts", "test_withdraw_and_restore_volume"),
    ("tests.test_volume_reader_facts", "test_delete_volume_file"),
    ("tests.test_volume_reader_facts", "test_upgrade_clean_manifest[*]"),
    ("tests.test_volume_reader_facts", "test_failed_upgrade_stays_pending"),
    # E31 conflicting date evidence and withheld stillbirth in private GEDCOM
    ("tests.test_unnamed_people", "test_stillbirth_and_death_dates[*]"),
    ("tests.test_unnamed_people", "test_private_gedcom_masks_recent_stillbirth[*]"),
    ("tests.test_unnamed_people", "test_private_gedcom_keeps_mask_for_conflicting_stillbirth[*]"),
    ("tests.test_unnamed_people", "test_private_gedcom_hides_shared_source_outside_subtree"),
    # E32 private GEDCOM death ranges and scoped exports
    ("tests.test_engine_gedcom", "test_private_death_range_uses_latest_accepted_end[*]"),
    ("tests.test_engine_gedcom", "test_private_death_range_hides_shared_source_outside_subtree[*]"),
    ("tests.test_engine_gedcom", "test_private_death_range_preserves_disputed_burial_mask"),
    # E34 uncertain deaths, spare year, reliable bounds and family-only evidence
    ("tests.test_engine_gedcom", "test_private_uncertain_death_protects_person_and_shared_source[*]"),
    ("tests.test_engine_gedcom", "test_private_uncertain_death_cutoff[*]"),
    ("tests.test_engine_gedcom", "test_private_uncertain_death_needs_reliable_upper_bound[*]"),
    ("tests.test_engine_gedcom", "test_private_uncertain_death_cannot_use_relatives"),
    ("tests.test_engine_gedcom", "test_private_uncertain_death_uses_only_roles_requiring_life[*]"),
    ("tests.test_engine_gedcom", "test_private_uncertain_death_keeps_mask_for_conflicting_bounds[*]"),
    # E26 Python 3.9 book writes and fixtures
    ("tests.test_python39_writes", "test_published_json_bytes_and_permissions"),
    ("tests.test_python39_writes", "test_failed_write_preserves_published_set[*]"),
    ("tests.test_python39_writes", "test_drop_log_preserves_utf8_and_lf"),
    ("tests.test_python39_writes", "test_vale_markdown_bytes"),
    # E35 Python 3.9 book and poster reuse and length mismatch rejection
    ("tests.test_book_reuse", "test_unchanged_books_and_posters_are_reused_with_guards_permissions_and_hashes"),
    ("tests.test_book_reuse", "test_reusable_rejects_both_maps_on_length_mismatch[books_shorter]"),
    ("tests.test_book_reuse", "test_reusable_rejects_both_maps_on_length_mismatch[books_longer]"),
    ("tests.test_book_reuse", "test_reusable_rejects_both_maps_on_length_mismatch[posters_shorter]"),
    ("tests.test_book_reuse", "test_reusable_rejects_both_maps_on_length_mismatch[posters_longer]"),
    ("tests.test_book_reuse", "test_reusable_works_without_zip_strict_keyword"),
    # E27 fallback image metadata stripping without ImageMagick
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[missing]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[failed]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[no-output]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_only_display_information_from_camera_headers"),
)
NO_MAGICK_CASES = (
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[missing]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[failed]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[no-output]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[launch-error]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_the_picture_and_tracks_the_original[no-thumbnails]"),
    ("tests.test_book_image_metadata", "test_fallback_keeps_only_display_information_from_camera_headers"),
    ("tests.test_privacy_contracts", "test_approval_and_reader_files_follow_portrait_permission"),
)
PY39_TESTS = (
    "test_cli_lifecycle", "test_command_boundaries", "test_database_boundaries",
    "test_database_rebuild", "test_incremental_sync", "test_volume_reader_facts", "test_reasoner_sync",
    "test_batch_scratch", "test_scratch_snapshots",
    "test_adapter_interfaces", "test_adapter_dispatch", "test_brake_proxy_policy",
    "test_person_privacy", "test_gedcom_privacy", "test_privacy_contracts",
    "test_engine_gedcom", "test_unnamed_people",
    "test_book_library", "test_book_pending_sync", "test_book_reuse",
    "test_python39_writes", "test_book_image_metadata",
    "test_place_index_threads", "test_open_data_threads",
    "test_open_data", "test_open_data_year_conflicts",
    "test_research_accuracy",
)
PY39_REQUIRED = REGRESSION_CASES + (
    ("tests.test_incremental_sync", "test_incremental_equals_rebuild"),
    ("tests.test_book_library", "test_an_older_set_survives_ordinary_changes"),
    ("tests.test_book_pending_sync", "test_failed_sync_blocks_even_current_books_until_recovery[*]"),
)
PY39_OPTIONAL_SKIPS = {
    ("tests.test_gedcom_privacy", "test_real_book_pdfs_keep_restrictions_and_drop_protected_branches_when_shared"),
    ("tests.test_privacy_contracts", "test_approval_and_reader_files_follow_portrait_permission"),
    ("tests.test_open_data", "test_cz_ares_duckdb_adapter_and_same_ico_clustering"),
    ("tests.test_open_data", "test_insee_parquet_requires_opposition_and_normalizes_act_zeros"),
    ("tests.test_open_data", "test_res_text_ic_zuj_subpart_resolves_canonical_municipality"),
    ("tests.test_open_data", "test_volby_kodzastup_resolution_and_mdh_death_conflict_guard"),
}
CHECKS = (
    "source", "version", "lock", "tools",
    "full-gate", *GROUPS,
    "optional-install", "renderers", "gate-skips", "publication-no-magick",
    "python39", "python39-fixture",
    "wheels",
    "web-fixture",
    "minimum-install", "minimum-web", "minimum-privacy",
    "current-install", "current-web", "current-privacy",
    "final-source",
)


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


def verify(source, tmp, report, offline=False):
    clean_commit(source, report)
    root = tmp / "checkout"
    command(tmp, "git", "clone", "--quiet", "--shared", "--no-checkout", source, root)
    command(root, "git", "checkout", "--quiet", "--detach", report.commit)
    clean_commit(root, report)
    report.passed()

    report.start("version")
    engine = version(root, command(root, sys.executable, "-I", "-S", "cli.py", "--version", offline=offline))
    report.passed(engine=engine)
    report.start("lock")
    locked = lock_versions(root / "engine/web")
    require_web_suites(root / "engine/web")
    report.passed(packages=locked)

    matrix(root, tmp, report, engine, locked, offline=offline)
    report.start("final-source")
    clean_commit(root, report)
    clean_commit(source, report)
    report.passed()


def main(source=ROOT, argv=None):
    args = parse_args([] if argv is None else argv)
    offline = is_offline(args.offline)
    report = Report()
    previous_tmp = os.environ.get("TMPDIR")
    try:
        with tempfile.TemporaryDirectory(prefix="verify-release-") as directory:
            # Node fixtures and nested test commands create their own temporary directories.
            os.environ["TMPDIR"] = directory
            verify(source, Path(directory), report, offline=offline)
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


def python39_tests(root):
    tests = []
    for module in PY39_TESTS:
        path = root / "tests" / f"{module}.py"
        if not path.is_file():
            raise Incomplete("required Python 3.9 tests absent")
        tests.append(str(path.relative_to(root)))
    return tests


def python_checks(root, tmp, report, engine, offline=False):
    report.start("full-gate")
    results = tmp / "gate.xml"
    runner = ("uvx", "--from", "pytest", "--with", "pytest-xdist")
    # Keep uvx's normal choice, which can differ from the verifier's own Python.
    probe = "import sys, pytest, xdist; print(sys.version.split()[0]); print(sys._base_executable)"
    selected = command(root, *runner, "python", "-I", "-c", probe, env={"UV_ISOLATED": "1"},
                       setup="uvx, pytest or pytest-xdist", offline=offline)
    gate_version, _, gate_executable = selected.partition("\n")
    if not re.fullmatch(TRIPLE, gate_version) or not Path(gate_executable).is_absolute():
        raise Incomplete("gate interpreter unavailable")
    report.row["python"] = gate_version
    command(root, *runner, "pytest", "-q", "-n", "4", "--junitxml", results, "--basetemp", tmp / "gate",
            env={"UV_ISOLATED": "1", "UV_PYTHON": gate_executable}, offline=offline)
    gate = outcomes(results)
    report.passed(**gate.counts())
    for name, modules in GROUPS.items():
        report.start(name)
        count = gate.require_modules(modules)
        if name == "regressions":
            gate.require_cases(REGRESSION_CASES)
        report.passed(passed=count)

    report.start("optional-install")
    venv = tmp / "readers"
    python = venv / "bin/python"
    command(root, "uv", "venv", "--python", "3.14", venv, setup="Python 3.14 environment", offline=offline)
    command(root, "uv", "pip", "install", "--python", python, "pytest", "pytest-xdist",
            "weasyprint==70.0", *LIBRARIES[1:], setup="optional libraries", offline=offline)
    probe = ("import json, weasyprint, pymupdf, PIL, duckdb, pyarrow; from importlib.metadata import version; "
             f"print(json.dumps({{key:version(key) for key in {LIBRARIES!r}}}))")
    versions = json.loads(command(root, python, "-I", "-c", probe,
                                  setup="optional libraries or native dependencies", offline=offline))
    if (set(versions) != set(LIBRARIES) or versions["weasyprint"] != "70.0"
            or not all(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", v) for v in versions.values())):
        raise Incomplete("optional library versions unverified")
    report.passed(packages=versions)

    report.start("renderers")
    tests = reader_tests(root)
    results = tmp / "optional.xml"
    command(root, python, "-m", "pytest", "-q", "-rs", "-n", "2", "--junitxml", results,
            "--basetemp", tmp / "optional", *tests, offline=offline)
    optional = outcomes(results)
    report.row.update(optional.counts())
    optional.require_modules([Path(test).stem for test in tests])
    if not REAL_RENDERERS <= optional.passed or optional.skipped:
        raise Incomplete("missing real renderer results or required tests skipped")
    report.passed()

    report.start("gate-skips")
    gate.require_reruns(optional)
    report.passed(covered=len(gate.skipped))

    report.start("publication-no-magick")
    without_magick = no_magick_path(tmp)
    results = tmp / "no-magick.xml"
    command(root, python, "-m", "pytest", "-q", "-rs", "--junitxml", results,
            "--basetemp", tmp / "no-magick-bt",
            "tests/test_book_image_metadata.py",
            "tests/test_privacy_contracts.py::test_approval_and_reader_files_follow_portrait_permission",
            env={"PATH": without_magick}, offline=offline)
    no_magick = outcomes(results)
    report.row.update(no_magick.counts())
    if no_magick.skipped:
        raise Incomplete("no-ImageMagick publication check skipped required cases")
    no_magick.require_cases(NO_MAGICK_CASES)
    report.passed()

    report.start("python39")
    py39_files = python39_tests(root)
    py39_runner = ("uvx", "--python", "3.9", "--from", "pytest", "--with", "pytest-xdist")
    py39_probe = "import sys, pytest, xdist; print(sys.version.split()[0]); print(sys._base_executable)"
    py39_selected = command(root, *py39_runner, "python", "-I", "-c", py39_probe, env={"UV_ISOLATED": "1"},
                            setup="Python 3.9, pytest or pytest-xdist", offline=offline)
    py39_version, _, py39_executable = py39_selected.partition("\n")
    if (not re.fullmatch(TRIPLE, py39_version) or not py39_version.startswith("3.9.")
            or not Path(py39_executable).is_absolute()):
        raise Incomplete("Python 3.9 interpreter unavailable")
    report.row["python"] = py39_version
    results = tmp / "py39.xml"
    command(root, *py39_runner, "pytest", "-q", "-rs", "-n", "2", "--junitxml", results,
            "--basetemp", tmp / "py39", *py39_files,
            env={"UV_ISOLATED": "1", "UV_PYTHON": py39_executable}, offline=offline)
    py39 = outcomes(results)
    report.row.update(py39.counts())
    wanted_py39 = {"tests." + module for module in PY39_TESTS}
    found_py39 = {module for module, _ in py39.passed if module in wanted_py39}
    if wanted_py39 != found_py39:
        raise Incomplete("required Python 3.9 module missing")
    py39.require_cases(PY39_REQUIRED)
    if py39.skipped - PY39_OPTIONAL_SKIPS:
        raise Incomplete("unexpected Python 3.9 skips")
    py39.require_reruns(optional)
    report.passed()

    report.start("python39-fixture")
    family39 = tmp / "family-py39"
    fixture39 = (py39_executable, "-B", "-m", "engine.web.scripts.fixtures.living_family", family39, "en", "true")
    command(root, *fixture39, offline=offline)
    with (family39 / "data/news.md").open("a", encoding="utf-8", newline="\n") as news:
        news.write("- New map of [Brookford](/place/pl_brookford/).\n")
    command(root, *fixture39, offline=offline)
    if not ((family39 / "data/stories/vale.md").is_file()
            and (family39 / "data/news.md").is_file()
            and (family39 / "work/engine.sqlite").is_file()):
        raise Incomplete("Python 3.9 fictional fixture outputs missing")
    report.passed(python=py39_version)

    report.start("wheels")
    require_wheel_desk_checks(root)
    if is_offline(offline):
        command(root, "uv", "run", "--isolated", "--no-project", "--python", "3.14",
                "--with", "setuptools>=61.0", "python", "-I", "-c", "import setuptools",
                setup="wheel build backend", offline=offline)
    output = command(root, "uv", "run", "--isolated", "--no-project", "--python", "3.14",
                     "tests/check_wheels.py", offline=offline)
    report.passed(installs=wheels(output, engine), desk_assets=list(DESK_ASSETS))
    return gate_version, gate_executable


def web_checks(root, family, report, label, env, locked, offline=False):
    web = root / "engine/web"
    report.start(label + "-install")
    ci_args = ("npm", "ci", "--offline", "--no-audit", "--include=dev", "--engine-strict") if is_offline(offline) else (
        "npm", "ci", "--no-audit", "--include=dev", "--engine-strict")
    command(web, *ci_args, env=env, setup="npm ci", offline=offline)
    for flags in ([], ["--package-lock-only"]):
        listing = command(web, "npm", "ls", "--all", "--json", *flags, *FLOORS, env=env, offline=offline)
        if selectors(json.loads(listing)) != locked:
            raise Failure("installed or resolved selectors differ from lockfile")
    if is_offline(offline):
        probe = ("import fs from 'node:fs'; import { chromium } from 'playwright'; "
                 "const p = chromium.executablePath(); if (!p || !fs.existsSync(p)) process.exit(1);")
        command(web, "node", "--input-type=module", "-e", probe, env=env,
                setup="Playwright Chromium", offline=offline)
    else:
        command(web, "npx", "--no-install", "playwright", "install", "chromium", env=env,
                setup="Playwright Chromium", offline=offline)
    report.passed(packages=locked)

    report.start(label + "-web")
    database = family / "work/engine.sqlite"
    if not database.is_file():
        raise Incomplete("missing fictional database")
    output = command(web, "npm", "test", env={**env, "GENEALOGY_ENGINE_DB": str(database)}, offline=offline)
    report.passed(passed=node_tests(output, required=WEB_REGRESSIONS))
    report.start(label + "-privacy")
    output = command(web, "npm", "run", "test:privacy", env=env, offline=offline)
    report.passed(passed=node_tests(output))


def matrix(root, tmp, report, engine, locked, offline=False):
    report.start("tools")
    if os.name != "posix":
        raise Incomplete("release checks need a POSIX host")
    for python in ("3.9", "3.14"):
        command(root, "uv", "python", "find", python, setup=f"uv or Python {python}", offline=offline)
    magick = command(root, "magick", "-version", setup="ImageMagick 7", offline=offline)
    match = re.match(r"Version: ImageMagick (7\.[0-9]+\.[0-9]+(?:-[0-9]+)?)\b", magick)
    if not match:
        raise Incomplete("ImageMagick 7 required")
    report.row.update(magick=match[1], offline=is_offline(offline))
    minimum = os.environ.get("RELEASE_NODE_MIN_BIN")
    if not minimum or not Path(minimum).is_absolute():
        raise Incomplete("set RELEASE_NODE_MIN_BIN to the minimum Node bin directory")
    environments = {"minimum": {"PATH": minimum + os.pathsep + os.environ["PATH"]}, "current": {}}
    for label, env in environments.items():
        data = json.loads(command(root / "engine/web", "npm", "--versions", "--json", env=env,
                                  setup=f"{label} Node or npm", offline=offline))
        if not all(re.fullmatch(TRIPLE, data[name]) for name in ("node", "npm")):
            raise Incomplete("unrecognized Node or npm version")
        report.row[label] = {"node": data["node"], "npm": data["npm"]}
        if label == "minimum" and data["node"] != MIN_NODE:
            raise Incomplete("minimum Node unavailable")
        if label == "current" and numbers(data["node"])[0] <= numbers(MIN_NODE)[0]:
            raise Incomplete("put a newer Node major on PATH")
    report.passed()

    gate_version, gate_executable = python_checks(root, tmp, report, engine, offline=offline)
    report.start("web-fixture")
    family = tmp / "family"
    fixture = (gate_executable, "-B", "-m", "engine.web.scripts.fixtures.living_family", family, "en", "true")
    command(root, *fixture, offline=offline)
    with (family / "data/news.md").open("a", encoding="utf-8", newline="\n") as news:
        news.write("- New map of [Brookford](/place/pl_brookford/).\n")
    command(root, *fixture, offline=offline)
    if not (family / "work/engine.sqlite").is_file():
        raise Incomplete("missing fictional database")
    report.passed(python=gate_version)
    for label, env in environments.items():
        web_checks(root, family, report, label, env, locked, offline=offline)


if __name__ == "__main__":
    if os.name == "posix":
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        signal.signal(signal.SIGHUP, signal.default_int_handler)
    sys.exit(main(argv=sys.argv[1:]))
