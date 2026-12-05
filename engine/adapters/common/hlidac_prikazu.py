#!/usr/bin/env python3
"""Guard against two Windows traps (a PreToolUse hook in the project's .claude/settings.json, a project extension).

It denies, in Bash and PowerShell:
- Python as a heredoc (`python ... - <<'EOF'`): in Git Bash it fails with "unexpected EOF" and writes CRLF,
- `python -I` without `-X utf8`: `-I` ignores PYTHONUTF8, so the output is in cp1250/cp1252 and Czech text fails
  with UnicodeEncodeError.
AGENTS.md forbids both, yet they kept recurring in sessions (session review of 8 Nov 2026). It is a text
heuristic; on an error of its own it lets the command through, because a broken guard must not block the work.
"""
import functools, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # with -I the script folder is not on the path
from hlidac_site import CMD


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function for one release, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"hlidac_prikazu.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap

PYTHON = re.compile(CMD + r"(?:\S*/)?python(?:\.exe)?((?:\s+-[A-Za-z]+(?:\s+utf8\b)?)*)(?=\s|$)", re.I)
HEREDOC = re.compile(r"\s-\s*<<")


@_old_kwargs(nastroj="tool", prikaz="command")
def reason(tool, command):
    """Why to deny the command, or None."""
    if tool not in ("Bash", "PowerShell"):
        return None
    for m in PYTHON.finditer(command or ""):
        opts = m.group(1)
        if HEREDOC.match(command, m.end(1)):
            return ('Do not write Python as a heredoc (in Git Bash it fails with "unexpected EOF"). Write the script to a file '
                    "in pracovni/ (with the Write tool) and run `python -I -X utf8 pracovni/<script>.py`.")
        if re.search(r"-I\b", opts) and not re.search(r"-X\s+utf8", opts):
            return ("Always use `python -I` with `-X utf8` (`python -I -X utf8 ...`), otherwise Czech text in the output breaks "
                    "and the tools fail with UnicodeEncodeError.")
    return None


def main():
    try:
        d = json.load(sys.stdin)
        r = reason(d.get("tool_name"), (d.get("tool_input") or {}).get("command", ""))
    except Exception:
        return 0
    if r:
        print(r, file=sys.stderr)
        return 2
    return 0


# --- Czech names kept for one release ------------------------------------------------------------------------------
_DEPRECATED = {
    "duvod": "reason",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"hlidac_prikazu.{name} is deprecated, use hlidac_prikazu.{new}", DeprecationWarning, stacklevel=2)
    return globals()[new]


_module_getattr = __getattr__
_patched = {}   # English value saved when a test sets the old name, restored when it deletes it


class _CompatModule(type(sys.modules[__name__])):
    """Setting an old Czech name (e.g. monkeypatch.setattr in a test) sets the English one, which the code uses."""
    def __getattr__(self, name):   # a module subclass no longer falls back to the module-level __getattr__
        return _module_getattr(name)

    def __setattr__(self, name, value):
        new = _DEPRECATED.get(name)
        if new is not None:
            _warn_renamed(name, new)
            _patched.setdefault(new, vars(self)[new])
            name = new
        super().__setattr__(name, value)

    def __delattr__(self, name):
        new = _DEPRECATED.get(name)
        if new is not None and new in _patched:
            _warn_renamed(name, new)
            return super().__setattr__(new, _patched.pop(new))
        super().__delattr__(name)


def _warn_renamed(old, new):
    import warnings
    warnings.warn(f"hlidac_prikazu.{old} is deprecated, use hlidac_prikazu.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    sys.exit(main())
