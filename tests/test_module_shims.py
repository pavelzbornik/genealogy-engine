"""English module filenames, with the Czech files kept as thin shims (issue #17)."""
from __future__ import annotations

import importlib
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

COMMON = ROOT / "engine" / "adapters" / "common"
CZ = ROOT / "engine" / "adapters" / "cz"
SHIMS = [  # (package, old module, new module)
    ("common", "slusne", "brake"),
    ("common", "vyrez", "crop"),
    ("common", "zamek", "json_lock"),
    ("common", "hlidac_site", "network_guard"),
    ("common", "hlidac_prikazu", "command_guard"),
    ("cz", "fary", "parishes"),
    ("cz", "policie_prihlasky", "police_registrations"),
    ("cz", "cuzk_mapy", "cuzk_maps"),
]
IMPORTABLE = [s for s in SHIMS if s[1] != "policie_prihlasky"]   # that script exits at import without arguments


@pytest.mark.parametrize("pkg,old,new", IMPORTABLE)
def test_the_old_module_is_the_new_module(pkg, old, new):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        assert importlib.import_module(old) is importlib.import_module(new)
        assert importlib.import_module(f"engine.adapters.{pkg}.{old}") is \
            importlib.import_module(f"engine.adapters.{pkg}.{new}")


@pytest.mark.parametrize("pkg,old,new", SHIMS)
def test_each_shim_is_a_few_lines_that_point_at_the_new_file(pkg, old, new):
    folder = COMMON if pkg == "common" else CZ
    text = (folder / f"{old}.py").read_text(encoding="utf-8")
    assert f"{new}.py" in text and len(text.splitlines()) < 45
    assert (folder / f"{new}.py").is_file()


def test_importing_an_old_name_warns():
    sys.modules.pop("vyrez", None)
    with pytest.warns(DeprecationWarning, match="vyrez is deprecated, use crop"):
        importlib.import_module("vyrez")


def run(script, *args, stdin=None):
    """Run a file the way a hook or a workspace runs it: python -I, no package on the path."""
    import os
    import shlex
    argv = [sys.executable, "-I", "-X", "utf8", str(script), *args]
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)   # bypass the loaded brake
    env = {**os.environ, "PYTHONWARNINGS": "error::DeprecationWarning"}
    return subprocess.run(command, shell=True, capture_output=True, text=True, input=stdin, env=env)


@pytest.mark.parametrize("old,new,args", [
    ("slusne", "brake", ["--help"]),
    ("vyrez", "crop", []),
    ("cuzk_mapy", "cuzk_maps", []),
])
def test_running_an_old_file_runs_the_new_one(old, new, args):
    folder = CZ if old == "cuzk_mapy" else COMMON
    a, b = run(folder / f"{old}.py", *args), run(folder / f"{new}.py", *args)
    assert (a.returncode, a.stdout) == (b.returncode, b.stdout)
    assert "DeprecationWarning" not in a.stderr   # a hook's output must not change


def test_the_old_network_guard_hook_still_denies():
    import json
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "curl https://www.mza.cz/x"}})
    r = run(COMMON / "hlidac_site.py", stdin=payload)
    assert r.returncode == 0 and json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_guard_accepts_both_brake_spellings():
    guard = importlib.import_module("network_guard")
    for name in ("slusne.py", "brake.py"):
        assert guard.judge("Bash", f"python3 -I tools/{name} curl https://www.mza.cz/x", ".") is None


# --- a workspace forwarder that runs the adapter's code in its own globals (a workspace's tools/_adapter_shim.py) -----
FORWARDER = '''import os, sys


def load_adapter(globs, group, filename):
    eng = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "engine")
    for p in (eng, os.path.join(eng, "engine", "adapters", "common"), os.path.join(eng, "engine", "adapters", group)):
        if p not in sys.path:
            sys.path.insert(0, p)
    target = os.path.join(eng, "engine", "adapters", group, filename)
    with open(target, "rb") as fh:
        exec(compile(fh.read(), target, "exec"), globs)   # keeps the tool's __file__, so ROOT is the workspace
'''
TOOL = '''import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _adapter_shim import load_adapter
load_adapter(globals(), {group!r}, {filename!r})
'''


@pytest.fixture
def forwarding_workspace(tmp_path):
    ws = tmp_path / "ws"
    (ws / "tools").mkdir(parents=True)
    (ws / "vendor").mkdir()
    try:
        (ws / "vendor" / "engine").symlink_to(ROOT, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not available")
    (ws / "tools" / "_adapter_shim.py").write_text(FORWARDER, encoding="utf-8")
    for group, old, _ in SHIMS:
        (ws / "tools" / f"{old}.py").write_text(TOOL.format(group=group, filename=f"{old}.py"), encoding="utf-8")
    return ws


def test_a_forwarded_old_tool_still_runs(forwarding_workspace):
    tools = forwarding_workspace / "tools"
    a, b = run(tools / "slusne.py", "--help"), run(COMMON / "brake.py", "--help")
    assert a.returncode == 0 and a.stdout == b.stdout, a.stderr
    r = run(tools / "fary.py")
    assert r.returncode == 1 and "Parish overview" in r.stdout, r.stderr


def test_a_forwarded_cz_tool_keeps_the_workspace_as_its_root(forwarding_workspace):
    import os
    import shlex
    code = ("import sys; sys.argv = ['fary.py']; sys.path.insert(0, 'tools'); import runpy; "
            "g = runpy.run_path('tools/fary.py', run_name='not_main'); print(g['ROOT'])")
    argv = [sys.executable, "-I", "-c", code]
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    r = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=forwarding_workspace)
    assert r.returncode == 0 and r.stdout.strip() == str(forwarding_workspace), r.stderr


def test_a_forwarded_old_hook_still_denies(forwarding_workspace):
    import json
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "curl https://www.mza.cz/x"}})
    r = run(forwarding_workspace / "tools" / "hlidac_site.py", stdin=payload)
    assert r.returncode == 0 and json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny", r.stderr


def test_importing_an_old_name_through_the_package_warns():
    sys.modules.pop("engine.adapters.common.zamek", None)
    with pytest.warns(DeprecationWarning, match="zamek is deprecated, use json_lock"):
        importlib.import_module("engine.adapters.common.zamek")


@pytest.mark.parametrize("script", ["pracovni/nobrake.py", "skip_brake.py"])
def test_the_guard_does_not_trust_a_script_that_only_ends_in_brake(script, tmp_path):
    guard = importlib.import_module("network_guard")
    (tmp_path / Path(script).parent).mkdir(parents=True, exist_ok=True)
    (tmp_path / script).write_text("import urllib.request\nurllib.request.urlopen('https://www.mza.cz/x')\n")
    assert guard.judge("Bash", f"python3 {script}", str(tmp_path)) is not None


@pytest.mark.parametrize("pkg,old,new", SHIMS)
def test_every_forwarded_old_tool_runs_without_a_traceback(forwarding_workspace, pkg, old, new):
    r = run(forwarding_workspace / "tools" / f"{old}.py", "--help", stdin="{}")
    assert "Traceback" not in r.stderr and "cannot find" not in r.stderr, r.stderr


def test_a_forwarded_shim_that_cannot_find_its_module_says_so(tmp_path):
    (tmp_path / "tools").mkdir()
    shim = (COMMON / "slusne.py").read_text(encoding="utf-8")
    (tmp_path / "tools" / "slusne.py").write_text(shim, encoding="utf-8")   # copied alone, no brake.py anywhere
    r = run(tmp_path / "tools" / "slusne.py", "status")
    assert r.returncode != 0 and "cannot find brake.py" in r.stderr and "Traceback" not in r.stderr


def test_children_of_a_forwarded_adapter_run_through_the_workspace_forwarder(forwarding_workspace):
    # A workspace's case: a forwarded adapter imports the brake, which reruns child Python scripts through the brake file.
    # That file must be the workspace's tools/slusne.py, so the child can still import the tools' own helpers.
    ws = forwarding_workspace
    (ws / "tools" / "ebadatelna.py").write_text(TOOL.format(group="cz", filename="ebadatelna.py"), encoding="utf-8")
    (ws / "tools" / "helper_only_in_tools.py").write_text("VALUE = 42\n", encoding="utf-8")
    (ws / "child.py").write_text("import helper_only_in_tools\nprint(helper_only_in_tools.VALUE)\n", encoding="utf-8")
    code = ("import sys, subprocess; sys.path.insert(0, 'tools'); import ebadatelna; "
            "r = subprocess.run([sys.executable, '-I', 'child.py'], capture_output=True, text=True); "
            "print(r.stdout.strip() or r.stderr[-300:])")
    import os
    import shlex
    argv = [sys.executable, "-I", "-c", code]
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    r = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=ws)
    assert r.stdout.strip() == "42", (r.stdout, r.stderr)


def test_the_engines_own_adapters_import_the_old_brake_name_without_a_warning():
    import os
    import shlex
    argv = [sys.executable, "-I", "-W", "error::DeprecationWarning", "-c",
            f"import sys; sys.path[:0] = [{str(CZ)!r}, {str(COMMON)!r}]; import ebadatelna, cache; "
            "cache._brake(); print('ok')"]
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    r = subprocess.run(command, shell=True, capture_output=True, text=True)
    assert r.stdout.strip() == "ok", r.stderr


def test_the_brake_shim_stays_while_the_engines_adapters_import_it():
    # cz/ and cache.py import "slusne as brake" so a workspace's tools/slusne.py forwarder stays the brake;
    # removing common/slusne.py would break them in the engine itself.
    importers = [p.name for p in list(CZ.glob("*.py")) + [COMMON / "cache.py"] if "import slusne as brake" in p.read_text(encoding="utf-8")]
    assert importers and (COMMON / "slusne.py").is_file()
