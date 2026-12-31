"""Pick the tests for the files a branch changes, for quick checks while editing. See docs/testing.md.

The repository gate in AGENTS.md still decides what may be pushed. Anything this file does not understand selects
that gate and the website suites. selection_map.json records which test files ran each engine file.
"""
from __future__ import annotations

import argparse
import ast
import functools
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = "tests/selection_map.json"
PYTEST = ["uvx", "--from", "pytest", "--with", "pytest-xdist", "pytest", "-q", "-n"]
GATE = [*PYTEST, "4"]
WEB = (["npm", "test"], ["npm", "run", "test:privacy"])
DOC_TESTS = ("tests/test_docs_lint.py", "tests/test_cli_lifecycle.py", "tests/test_engine_extract.py")
DOCS = {"README.md", "AGENTS.md", "CLAUDE.md", "PRODUCT.md"}
OWN = {"justfile", MAP, "tests/select_tests.py"}
GROUPS = {
    "charts": ("test_*chart*.py", "test_branch*.py", "test_canopy_*.py", "test_couple_*.py", "test_organic_*.py",
               "test_lifelines_hourglass.py", "test_layout_search_equivalence.py"),
    "publishing": ("test_publication*.py", "test_book_*.py", "test_export_book.py", "test_gedcom_clearance.py",
                   "test_gedcom_images.py", "test_gedcom_package.py", "test_gedcom_privacy.py", "test_privacy_contracts.py"),
}
OPTIONAL_PACKAGES = ("weasyprint", "pymupdf", "pillow", "duckdb", "pyarrow")
CONVERTERS = ("magick", "convert", "fc-list", "gs", "pdftotext")
# How a test names the website: a path, a folder in quotes, or a Python import
WEB_USE = r"""engine/web|\bweb/(?:src|scripts)|["']web["']|\bengine\.web\b|\bfrom\s+engine\s+import\b(?:\s*\([^)]*|.*)\bweb\b"""
BROAD = 60   # a file that more test files than this ran selects the gate


def _git(root, *args):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    return done.stdout.decode("utf-8", "surrogateescape") if done.returncode == 0 else None


def changed_paths(root, base):
    """Every path that differs from where the branch left `base`: committed, staged, unstaged, removed or new.

    None when Git cannot tell. That is not the same as no changes, and callers must select everything.
    """
    start = _git(root, "merge-base", base, "HEAD")
    if start is None:
        return None
    # A renamed file counts under both names. The index is read too: it can differ from the folder and the base.
    diff = ("diff", "--name-only", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", "-z")
    listings = (_git(root, *diff, start.strip(), "--"), _git(root, *diff, "--cached", start.strip(), "--"),
                _git(root, "ls-files", "--others", "--exclude-standard", "--full-name", "-z"))
    if None in listings:
        return None
    return {path for listing in listings for path in listing.split("\0") if path}


@dataclass
class Choice:
    full: bool = False
    web: bool = False
    tests: set = field(default_factory=set)
    reasons: dict = field(default_factory=dict)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def load_map(root):
    """The recorded map, or None when it is missing, damaged or written by another version of this file."""
    try:
        recording = json.loads((Path(root) / MAP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return recording if _is_map(recording) else None


def _is_environment(value):
    if not isinstance(value, dict) or not isinstance(value.get("python"), str):
        return False
    packages, converters = value.get("packages"), value.get("converters")
    return (isinstance(packages, dict) and all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in packages.items())
            and isinstance(converters, dict) and all(isinstance(k, str) and isinstance(v, bool) for k, v in converters.items()))


def _is_map(value):
    def names(item):
        return isinstance(item, list) and all(isinstance(name, str) for name in item)

    shapes = {"recorded": lambda item: isinstance(item, str), "web_checks": lambda item: isinstance(item, str),
              "runs": lambda item: item == "all" or names(item), "callers": names}
    return (isinstance(value, dict) and all(names(value.get(key)) for key in ("web", "partial"))
            and ("environment" not in value or _is_environment(value["environment"]))
            and all(isinstance(value.get(key), dict) and all(map(good, value[key].values())) for key, good in shapes.items()))


@functools.lru_cache(maxsize=None)
def _stem(path):
    return Path(path).stem


@functools.lru_cache(maxsize=None)
def _uses(text):
    """Names a file imports or loads: imports, and strings that hold a module name, a dotted one or a script path.

    A test's bare strings are mostly data, so `tests_using` counts them for the engine only.
    """
    imported, strings = set(), set()
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except SyntaxError:   # half an edit: every word may be a use
        words = set(re.findall(r"\w+", text))
        return words, words
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [alias.name for alias in node.names] + [getattr(node, "module", None) or ""]
            imported.update(part for name in names for part in name.split("."))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if ".py" in node.value:
                imported.update(re.findall(r"(\w+)\.py\b", node.value))
            if "engine." in node.value:
                imported.update(part for dotted in re.findall(r"\bengine(?:\.\w+)+", node.value) for part in dotted.split("."))
            if node.value.isidentifier():
                strings.add(node.value)
    return imported, imported | strings


class _Sources:
    """The text of the tests and the engine, to see who names whom."""

    def __init__(self, root):
        self.root = root = Path(root)
        self._web = None
        self.text = {path.relative_to(root).as_posix(): path.read_text(encoding="utf-8", errors="replace")
                     for path in [*root.glob("tests/*.py"), *root.glob("engine/**/*.py")]
                     if "node_modules" not in path.parts}
        helpers = [p for p in self.text if p.startswith("tests/") and p not in OWN]   # tests import from tests too
        words = {p: set(re.findall(r"\w+", text)) for p, text in self.text.items()}
        self.tests = {p for p in self.text if p.startswith("tests/test_")}
        # A test also names what its helpers name, and what their helpers name.
        reach = {p: {h for h in helpers if h != p and _stem(h) in words[p]} for p in self.text if p.startswith("tests/")}
        for _ in helpers:
            for p in reach:
                reach[p] = reach[p].union(*(reach[h] for h in reach[p]))
        self.words = {p: words[p].union(*(words[h] for h in reach.get(p, ()))) for p in self.text}
        self.reach = reach
        self.full_text = {p: "\n".join([self.text[p], *(self.text[h] for h in reach[p])]) for p in self.tests}

    def tests_naming(self, stems):
        return {t for t in self.tests if self.words[t] & set(stems)}

    def tests_using(self, stems, among):
        """Parsing is slow, so only the tests that hold one of the words are parsed."""
        return {t for t in self.tests_naming(stems) & among
                if any(_uses(self.text[p])[0] & set(stems) for p in {t, *self.reach[t]})}

    def tests_matching(self, pattern):
        return {t for t in self.tests if re.search(pattern, self.full_text[t])}

    def callers(self, path):
        stem = _stem(path)
        return {p for p in self.text if p.startswith("engine/") and p != path and stem in self.words[p]
                and stem in _uses(self.text[p])[1]}

    def web_names(self, name):
        if self._web is None:
            self._web = "\n".join(path.read_text(encoding="utf-8", errors="replace")
                                  for folder in ("scripts", "src") for path in (self.root / "engine/web" / folder).rglob("*")
                                  if path.suffix in (".mjs", ".js", ".ts", ".astro"))
        return name in self._web


def _web_checks(root):
    """The website tests, their helpers and fixtures. Only a recording knows which engine code they reach."""
    files = [root / "engine/web/package.json", *root.glob("engine/web/scripts/**/*")]
    return {path.relative_to(root).as_posix(): digest(path) for path in sorted(files)
            if path.is_file() and "__pycache__" not in path.parts}


def references(root):
    """Who used whom at the time of the recording, so that later uses stand out."""
    root = Path(root)
    sources = _Sources(root)
    return {"callers": {p: sorted(sources.callers(p)) for p in sorted(sources.text) if p.startswith("engine/")},
            "web_checks": _web_checks(root)}


def select(root, changed, recording):
    """What to run for the changed paths. Every path gets a reason."""
    choice = Choice()

    def full(path, why):
        choice.full = choice.web = True
        choice.reasons[path] = f"full gate and website: {why}"

    if changed is None:
        full("(changes)", "Git cannot compare this branch with the base")
        return choice
    if not changed:
        return choice
    if recording is None:
        full(MAP, "the map is missing, damaged or from another version. Run `just record-test-map`")
        return choice
    root, sources = Path(root), _Sources(root)
    recorded, runs = recording["recorded"], recording["runs"]
    moved_files = {p for p in sources.text if recorded.get(p) != digest(root / p)}
    drifted = moved_files & set(recorded)
    # The recording of a test holds for the text it had, and for that of the helpers and tests it imports from. A new
    # or changed one may reach anything, for example through the command line, so it runs with every engine module.
    stale = {t for t in sources.tests if moved_files & {t, *sources.reach[t]}}
    new_web_checks = _web_checks(root) != recording["web_checks"]
    # conftest.py belongs to every test. Running them all would be the full gate, so here an import has to lead there.
    unsure = sources.tests if moved_files & {"tests/conftest.py", *sources.reach.get("tests/conftest.py", ())} else set(recording["partial"])

    def add(path, tests, why, web=False):
        choice.tests |= tests
        choice.web |= web
        choice.reasons[path] = f"{len(tests)} test files{' and website' if web else ''}: {why}"

    aged = f" ({len(stale)} new or changed since the recording)" if stale else ""
    for path in sorted(changed):
        if path in DOCS or path.startswith("docs/"):
            add(path, set(DOC_TESTS), "documents")
        elif path in OWN:
            add(path, {"tests/test_select_tests.py"} & sources.tests, "the focused checks themselves")
        elif path.startswith("engine/database/"):
            full(path, "part of the database behind engine/core/db.py")
        elif path.startswith("engine/web/"):
            if runs.get(path) == "all":
                full(path, f"more than {BROAD} test files run it")
            else:
                tests, why = sources.tests_matching(WEB_USE), "website, and tests that use its folder"
                if path.endswith(".py"):   # the map covers only the Python here
                    tests, why = tests | stale | set(runs.get(path, ())) & sources.tests, f"{why} or may run it{aged}"
                add(path, tests, why, web=True)
        elif re.fullmatch(r"tests/test_\w+\.py", path):
            add(path, {path} & sources.tests | sources.tests_naming([_stem(path)]), "the test and those that import from it")
        elif re.fullmatch(r"tests/(?!conftest)\w+\.py", path):
            users = sources.tests_naming([_stem(path)])
            add(path, users, "tests that use this helper") if users else full(path, "no test names this helper")
        elif path.startswith("tests/fixtures/"):
            parts = path.split("/")
            name = re.escape(parts[2])
            users = sources.tests_matching(name if len(parts) == 3 else rf"fixtures/{name}\b|[\"']{name}[\"']")
            web = sources.web_names("fixtures/" + parts[2])
            add(path, users, "readers of this fixture", web) if users or web else full(path, "nothing names this fixture")
        elif path.endswith(".py") and path in runs:
            if path not in sources.text:
                full(path, "removed engine file")
            elif runs[path] == "all":
                full(path, f"more than {BROAD} test files run it")
            else:
                callers = sources.callers(path)
                late_uses = sorted(c for c in callers - set(recording["callers"].get(path, ())) if runs.get(c, "all") == "all")
                if late_uses:
                    full(path, f"used since the recording by {', '.join(late_uses)}. Record the map again to narrow it")
                    continue
                stems = {_stem(p) for p in {path, *callers} - {"engine/__main__.py"}}
                moved = {t for caller in callers & drifted if runs.get(caller, "all") != "all" for t in runs[caller]}
                late = sources.tests_using(stems, unsure)
                tests = (set(runs[path]) | sources.tests_naming([_stem(path)]) | moved | late | stale) & sources.tests
                add(path, tests, f"ran it when recorded, name it, or may since{aged}"
                    + (", and website checks changed since" if new_web_checks else ""),
                    new_web_checks or bool(({path} | callers & drifted) & set(recording["web"])) or sources.web_names(path.removeprefix("engine/")))
        else:
            full(path, "no rule or recording covers it")
    return choice


def group_tests(root, group):
    return sorted({f"tests/{path.name}" for glob in GROUPS[group] for path in (Path(root) / "tests").glob(glob)})


def run(command, cwd, env=None):
    print("+", " ".join(command), flush=True)
    return subprocess.call([shutil.which(command[0]) or command[0], *command[1:]], cwd=cwd, env=env)


def _python_env():
    """Keep exported website database paths out of Python test subprocesses."""
    return {k: v for k, v in os.environ.items() if k != "GENEALOGY_ENGINE_DB"}


def web_problem(root):
    web = Path(root) / "engine/web"
    if not (shutil.which("node") and shutil.which("npm")):
        return "Node.js is missing"
    if not (web / "node_modules").is_dir():
        return "run `npm ci` in engine/web first"
    need = re.findall(r"\d+", json.loads((web / "package.json").read_text(encoding="utf-8"))["engines"]["node"])
    have = re.findall(r"\d+", subprocess.run(["node", "--version"], capture_output=True, text=True).stdout)
    if [int(n) for n in have] < [int(n) for n in need]:
        return f"Node {'.'.join(have)} is older than {'.'.join(need)}"
    return None


def execute(root, choice, workers=4):
    """Run every part, also after a failure. A part that cannot run is a failure."""
    failed = 0
    py_env = _python_env()
    if choice.full:
        failed |= run(GATE, root, env=py_env) != 0
    elif choice.tests:
        failed |= run([*PYTEST, str(workers), *sorted(choice.tests)], root, env=py_env) != 0
    if choice.web:
        problem = web_problem(root)
        if problem:
            print(f"The website checks did not run: {problem}. This check is incomplete.")
            failed = 1
        else:
            for command in WEB:
                failed |= run(command, Path(root) / "engine/web") != 0
    return int(failed)


def explain(choice):
    for path, why in choice.reasons.items():
        print(f"{path}\n    {why}")
    print("\nSelected:", "the full gate" if choice.full else f"{len(choice.tests)} test files",
          "and the website suites" if choice.web else "")
    for test in [] if choice.full else sorted(choice.tests):
        print("   ", test)
    print("The gate in AGENTS.md still applies before a push.")


# Recording the map

def _body_lines(path):
    """Lines inside functions. The rest of a module runs whenever something imports it."""
    return {line for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for line in range(node.body[0].lineno, node.end_lineno + 1)}


def _values(path):
    """Module-level names that are not functions or classes."""
    targets = [t for node in ast.parse(path.read_text(encoding="utf-8")).body
               for t in (node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else [])]
    return {name.id for t in targets for name in ast.walk(t) if isinstance(name, ast.Name)}


def recorded_outcome(code, log):
    """Skipped tests leave a recording partial: it cannot say what they would have run."""
    if code not in (0, 5):
        return "failed"
    return "partial" if re.search(r"\b\d+ skipped\b", log) else "failed" if code else "ok"


def recording_environment():
    """Versions and PATH converters active during a recording. A missing converter can change paths without a skip."""
    packages = {}
    for name in OPTIONAL_PACKAGES:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {
        "python": ".".join(map(str, sys.version_info[:3])),
        "packages": packages,
        "converters": {name: shutil.which(name) is not None for name in CONVERTERS},
    }


def build_map(root, data):
    """Read the coverage and the pytest log in data/<test file stem>/, and the coverage in data/web/."""
    from coverage import CoverageData

    root, data = Path(root).resolve(), Path(data)
    engine = {p.relative_to(root).as_posix(): p for p in root.glob("engine/**/*.py") if "node_modules" not in p.parts}
    bodies = {name: _body_lines(path) for name, path in engine.items()}
    ran = {name: set() for name in engine}
    for folder in data.iterdir():
        for part in folder.glob("data*"):
            coverage = CoverageData(basename=str(part))
            coverage.read()
            for measured in coverage.measured_files():
                name = os.path.relpath(measured, root).replace(os.sep, "/")
                if bodies.get(name, set()) & set(coverage.lines(measured) or ()):
                    ran[name].add(folder.name)
    # A constant is read without running its module, so its readers count for the module as well.
    direct = {name: set(users) for name, users in ran.items()}
    words = {name: set(re.findall(r"\w+", path.read_text(encoding="utf-8"))) for name, path in engine.items()}
    for name, path in engine.items():
        values = _values(path)
        for other in engine:
            if other != name and _stem(name) in words[other] and values & words[other]:
                ran[name] |= direct[other]
    tests = sorted(p.relative_to(root).as_posix() for p in root.glob("tests/test_*.py"))
    runs = {name: (lambda t: "all" if len(t) > BROAD else t)(sorted(f"tests/{u}.py" for u in users - {"web"}))
            for name, users in sorted(ran.items()) if users}
    helpers = sorted(p.relative_to(root).as_posix() for p in root.glob("tests/*.py") if not p.name.startswith("test_"))
    logs = {f"tests/{folder.name}.py": folder / "log" for folder in data.iterdir()}
    partial = [t for t in tests if t in logs and recorded_outcome(0, logs[t].read_text(encoding="utf-8")) == "partial"]
    return {"environment": recording_environment(), "partial": partial,
            "recorded": {name: digest(root / name) for name in [*helpers, *tests, *sorted(engine)]}, "runs": runs,
            "web": sorted(name for name, users in ran.items() if "web" in users), **references(root)}


def record(root, workers):
    """Run every test file on its own under coverage, then the website suites. Takes 20 to 30 minutes."""
    problem = web_problem(root)
    if problem:
        print(f"Cannot record the website: {problem}.")
        return 1
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)

        def rc(name, extra=""):
            (folder / name).mkdir()
            path = folder / f"{name}.ini"
            path.write_text(f"[run]\nparallel = True\nsource = {root}\ndata_file = {folder / name / 'data'}\n{extra}",
                            encoding="utf-8")
            return str(path)

        py_env = _python_env()

        def one(test):
            done = subprocess.run([sys.executable, "-m", "coverage", "run", f"--rcfile={rc(test.stem, 'patch = subprocess')}",
                                   "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test)], cwd=root, env=py_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            (folder / test.stem / "log").write_bytes(done.stdout)
            outcome = recorded_outcome(done.returncode, done.stdout.decode("utf-8", "replace"))
            print(test.name, outcome, flush=True)
            return outcome != "failed"

        with ThreadPoolExecutor(workers) as pool:
            good = all(list(pool.map(one, sorted((root / "tests").glob("test_*.py")))))
        env = {**os.environ, "COVERAGE_PROCESS_START": rc("web"),
               "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])}
        for command in WEB:
            good &= subprocess.call([shutil.which(command[0]), *command[1:]], cwd=root / "engine/web", env=env) == 0
        if not good:
            print("The map was not written, because a test failed.")
            return 1
        recording = build_map(root, folder)
        write_map(root, recording)
        print(f"Recorded. {len(recording['partial'])} test files skipped something. Install optional libraries to record them fully.")
    return 0


def write_map(root, recording):
    with open(Path(root) / MAP, "w", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(recording, indent=1) + "\n")


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", choices=["changed", *GROUPS, "web", "full", "record"])
    parser.add_argument("--base", default="origin/main", help="branch to compare with (default: origin/main)")
    parser.add_argument("--explain", action="store_true", help="show the selection and the reasons, run nothing")
    parser.add_argument("--workers", type=int,
                        help="processes for a focused run (default: 4) or a recording (default: 2), never for the gate")
    args = parser.parse_args(argv)
    if args.what == "record":
        return record(Path(root), args.workers or 2)
    if args.what == "changed":
        choice = select(root, changed_paths(root, args.base), load_map(root))
    elif args.what in GROUPS:
        choice = Choice(tests=set(group_tests(root, args.what)))
    else:
        choice = Choice(full=args.what == "full", web=args.what == "web")
    if args.explain:
        explain(choice)
        return 0
    for path, why in choice.reasons.items():
        print(f"{path}: {why}")
    if not (choice.full or choice.tests or choice.web):
        print("No changes, so no tests were selected.")
        return 0
    return execute(root, choice, args.workers or 4)


if __name__ == "__main__":
    sys.exit(main())
