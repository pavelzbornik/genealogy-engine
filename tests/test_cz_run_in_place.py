"""Every Czech adapter finds the engine's common/ modules when it runs from its own folder, without a PYTHONPATH."""
import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ADAPTERS = ROOT / "engine" / "adapters"
CZ, COMMON = ADAPTERS / "cz", ADAPTERS / "common"
SHARED = {p.stem for p in COMMON.glob("*.py")} - {"__init__"}
# Adapters that import a common module inside a function: the call that reaches it.
LAZY = {"death_sources.py": "_fetch('https://example.org/')", "kramerius7.py": "_fetch('https://example.org/')",
        "parishes.py": "save_parishes({})"}

# Stops at the first import of a common module and prints the file it resolves to, so no adapter reaches the network.
PROBE = """
import importlib.machinery, json, os, runpy, sys
script, call, shared = sys.argv[1], sys.argv[2], set(json.loads(sys.argv[3]))
sys.path[:0] = sys.argv[4:]
class Probe:
    def find_spec(self, name, path=None, target=None):
        if name in shared:
            spec = importlib.machinery.PathFinder.find_spec(name, path)
            print(name, spec.origin if spec else "MISSING", flush=True)
            os._exit(0)
sys.meta_path.insert(0, Probe())
sys.argv = [script, "1", "2", "3", "4"]
module = runpy.run_path(script, run_name="probe")
eval(call or "None", module)
"""


def _imports(path):
    """(at module level, inside a function) names of common modules the file imports by bare name."""
    tree = ast.parse(path.read_text(encoding="utf-8"))

    def names(nodes):
        return {a.name for n in nodes if isinstance(n, ast.Import) for a in n.names} & SHARED

    inside = [n for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(f)]
    return names(set(ast.walk(tree)) - set(inside)), names(inside)


USERS = {p.name: _imports(p) for p in sorted(CZ.glob("*.py")) if any(_imports(p))}


def _first_common_import(script, *path):
    call = "" if USERS[script.name][0] else LAZY[script.name]
    res = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", PROBE, str(script), call, json.dumps(sorted(SHARED)), *map(str, path)],
                         capture_output=True, encoding="utf-8", cwd=script.parent.parent)
    assert res.stdout, res.stderr
    name, origin = res.stdout.strip().split(" ", 1)
    return name, origin


def test_the_table_of_lazy_imports_is_complete():
    assert {n for n, (top, inside) in USERS.items() if not top and inside} == set(LAZY)
    assert {"anno.py", "portafontium.py", "kramerius.py"} <= USERS.keys()


@pytest.mark.parametrize("name", USERS)
def test_an_adapter_run_in_place_finds_the_common_modules(name):
    module, origin = _first_common_import(CZ / name)
    assert origin != "MISSING", f"{name} cannot import {module}"
    assert Path(origin).resolve() == COMMON / f"{module}.py"


@pytest.mark.parametrize("name", USERS)
def test_a_workspace_tool_beside_the_adapter_comes_first(name, tmp_path):
    """A workspace runs this code from tools/, where its tools/slusne.py must stay the brake (issue #17). Its forwarder
    has put the engine's folders ahead of tools/ on the path by then."""
    (tmp_path / "tools").mkdir()
    for shared in SHARED:
        (tmp_path / "tools" / f"{shared}.py").write_text("", encoding="utf-8")
    shutil.copy(CZ / name, tmp_path / "tools" / name)
    module, origin = _first_common_import(tmp_path / "tools" / name, CZ, COMMON, ROOT, tmp_path / "tools")
    assert Path(origin).resolve() == (tmp_path / "tools" / f"{module}.py").resolve()
