"""Old name of command_guard.py, kept until every known workspace uses command_guard.py (issue #17).

Imported, it is the command_guard module itself, so `import hlidac_prikazu` and monkeypatching keep working. Run as a script, or run by a
workspace forwarder that executes this file's code in its own globals (a workspace's tools/_adapter_shim.py, which keeps
the tool's __file__ so ROOT is the workspace), it runs command_guard.py's code the same way. Loading this file with
importlib.util.spec_from_file_location gives an empty module; import it by name instead.
"""
import os as _os
import sys as _sys

_here = _os.path.dirname(_os.path.abspath(__file__))
_target = _os.path.join(_here, "command_guard.py")
if __name__ == "__main__" or not _os.path.isfile(_target):
    if not _os.path.isfile(_target):   # a forwarder in another folder: command_guard.py is on the path it set up
        import importlib.util
        _spec = importlib.util.find_spec("command_guard")
        if _spec is None or not _spec.origin:
            _sys.exit(f"{__file__}: cannot find command_guard.py next to it or on sys.path; update vendor/engine or the forwarder")
        _target = _spec.origin
    with open(_target, "rb") as _f:
        exec(compile(_f.read(), _target, "exec"), globals())
else:
    import importlib
    import warnings
    _caller = _sys._getframe(1)
    while _caller is not None and _caller.f_code.co_filename.startswith("<frozen"):
        _caller = _caller.f_back   # past the import machinery
    _adapters = _os.path.dirname(_here)   # engine/adapters, if this shim sits in the engine
    _real = lambda p: _os.path.normcase(_os.path.realpath(p))   # symlinked vendor/engine, drive-letter case
    _ours = (_os.path.basename(_adapters) == "adapters" and _os.path.isfile(_os.path.join(_adapters, "common", "brake.py"))
             and _caller is not None and _real(_caller.f_code.co_filename).startswith(_real(_adapters) + _os.sep))
    if not _ours:
        warnings.warn("hlidac_prikazu is deprecated, use command_guard", DeprecationWarning, stacklevel=2)   # not for the engine's own adapters
    if __package__:
        _sys.modules[__name__] = importlib.import_module("." + "command_guard", __package__)
    else:
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        _sys.modules[__name__] = importlib.import_module("command_guard")
