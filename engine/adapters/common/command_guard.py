#!/usr/bin/env python3
"""Guard against recurring CLI traps (a PreToolUse hook in `.claude/settings.json`).

Denies in Bash and PowerShell:
- Python as a heredoc (`python ... - <<'EOF'`): fails on Windows Git Bash with "unexpected EOF" and writes CRLF.
- `python -I` without `-X utf8`: `-I` ignores PYTHONUTF8, breaking UTF-8 output on Windows.
- Concurrent-session git hazards: `git add .` / `-A` / `--all`, `git commit -a` / `-am`, `git push --force` / `-f`,
  and `git checkout --ours` / `--theirs` targeting `data/` or `project.json`.
- Bare `convert` command (Windows system tool trap; use `magick` from ImageMagick 7).

It is a text heuristic; on an error of its own it lets the command through, because a broken guard must not block work.
"""
import functools, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # with -I the script folder is not on the path
from network_guard import CMD, without_quoted_text


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"command_guard.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap

PYTHON = re.compile(CMD + r"(?:\S*/)?python(?:\.exe)?((?:\s+-[A-Za-z]+(?:\s+utf8\b)?)*)(?=\s|$)", re.I)
HEREDOC = re.compile(r"\s-\s*<<")
GIT_CMD = re.compile(CMD + r"(?:\S*/)?git(?:\.exe)?(?=\s)", re.I)
CONVERT_CMD = re.compile(CMD + r"convert(?:\.exe)?(?=\s|$)", re.I)


def _short_bundle_has(tok, flag_char, value_flags=""):
    """Check whether a short-option bundle (e.g. `-am`, `-uf`) sets `flag_char`, stopping at flags that take an inline value."""
    if not (tok.startswith("-") and not tok.startswith("--") and len(tok) > 1):
        return False
    for ch in tok[1:]:
        if ch == flag_char:
            return True
        if ch in value_flags:
            return False
    return False


def _git_subcommand_reason(segment):
    """Inspect a single unquoted git command segment (after `git`) for concurrent-session hazards."""
    tokens = segment.split()
    i = 0
    # Skip global git flags before the subcommand (e.g. -C path, -c k=v, --git-dir=...)
    while i < len(tokens) and tokens[i].startswith("-"):
        tok = tokens[i]
        if tok in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") and i + 1 < len(tokens):
            i += 2
        else:
            i += 1
    if i >= len(tokens):
        return None
    sub = tokens[i]
    rest = tokens[i + 1:]
    if sub in ("add", "stage"):
        for tok in rest:
            if tok == "--":
                continue
            if tok in (".", "./", "-A", "--all", ":/", ":/."):
                return ("Never stage everything with `git add .` / `-A` / `--all` / `:/` (concurrent threads share the checkout). "
                        "Stage only your own explicit file paths.")
    elif sub == "commit":
        for tok in rest:
            if tok == "--":
                break
            if tok == "--all" or _short_bundle_has(tok, "a", value_flags="cCFmStu"):
                return ("Never use `git commit -a` / `--all` (concurrent threads share the checkout). "
                        "Stage only your own explicit file paths first.")
    elif sub == "push":
        pos_args = 0
        past_sep = False
        for tok in rest:
            if tok == "--":
                past_sep = True
                continue
            if not past_sep and tok.startswith("-"):
                if tok == "--force" or _short_bundle_has(tok, "f", value_flags="o"):
                    return ("Never force-push (`git push --force` / `-f`). Run `git pull --rebase` and push normally.")
            else:
                pos_args += 1
                if pos_args >= 2 and tok.startswith("+"):
                    return ("Never force-push with a `+refspec` (`git push origin +branch`). Run `git pull --rebase` and push normally.")
    elif sub in ("checkout", "restore"):
        has_side = any(tok in ("--ours", "--theirs") for tok in rest)
        touches_data = any(
            tok == "project.json" or tok == "data" or tok.startswith("data/") or tok == "."
            for tok in rest
            if not tok.startswith("-")
        )
        if has_side and touches_data:
            return ("Never resolve `data/` or `project.json` conflicts with `git checkout/restore --ours/--theirs`. "
                    "Read the conflicting keys, merge both sides by hand, and `git add` the resolved file.")
    return None


@_old_kwargs(nastroj="tool", prikaz="command")
def reason(tool, command):
    """Why to deny the command, or None."""
    if tool not in ("Bash", "PowerShell"):
        return None
    cmd = command or ""
    for m in PYTHON.finditer(cmd):
        opts = m.group(1)
        if HEREDOC.match(cmd, m.end(1)):
            return ('Do not write Python as a heredoc (in Git Bash it fails with "unexpected EOF"). Write the script to a file '
                    "in pracovni/ (with the Write tool) and run `python -I -X utf8 pracovni/<script>.py`.")
        if re.search(r"-I\b", opts) and not re.search(r"-X\s+utf8", opts):
            return ("Always use `python -I` with `-X utf8` (`python -I -X utf8 ...`), otherwise Czech text in the output breaks "
                    "and the tools fail with UnicodeEncodeError.")
    bare = without_quoted_text(cmd)
    for m in GIT_CMD.finditer(bare):
        seg = re.split(r"[;&|\n]", bare[m.end():], maxsplit=1)[0]
        git_err = _git_subcommand_reason(seg)
        if git_err:
            return git_err
    if CONVERT_CMD.search(bare):
        return "Do not call `convert` (Windows system tool trap). Use ImageMagick 7 `magick` instead."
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


# --- Czech names kept until every known workspace uses the English names (issue #17) --
_DEPRECATED = {
    "duvod": "reason",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"command_guard.{name} is deprecated, use command_guard.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"command_guard.{old} is deprecated, use command_guard.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    sys.exit(main())
