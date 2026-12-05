#!/usr/bin/env python3
"""Guard against two Windows traps (a PreToolUse hook in the project's .claude/settings.json, a project extension).

It denies, in Bash and PowerShell:
- Python as a heredoc (`python ... - <<'EOF'`): in Git Bash it fails with "unexpected EOF" and writes CRLF,
- `python -I` without `-X utf8`: `-I` ignores PYTHONUTF8, so the output is in cp1250/cp1252 and Czech text fails
  with UnicodeEncodeError.
AGENTS.md forbids both, yet they kept recurring in sessions (session review of 8 Nov 2026). It is a text
heuristic; on an error of its own it lets the command through, because a broken guard must not block the work.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # with -I the script folder is not on the path
from hlidac_site import CMD

PYTHON = re.compile(CMD + r"(?:\S*/)?python(?:\.exe)?((?:\s+-[A-Za-z]+(?:\s+utf8\b)?)*)(?=\s|$)", re.I)
HEREDOC = re.compile(r"\s-\s*<<")


def duvod(nastroj, prikaz):
    """Why to deny the command, or None."""
    if nastroj not in ("Bash", "PowerShell"):
        return None
    for m in PYTHON.finditer(prikaz or ""):
        volby = m.group(1)
        if HEREDOC.match(prikaz, m.end(1)):
            return ('Do not write Python as a heredoc (in Git Bash it fails with "unexpected EOF"). Write the script to a file '
                    "in pracovni/ (with the Write tool) and run `python -I -X utf8 pracovni/<script>.py`.")
        if re.search(r"-I\b", volby) and not re.search(r"-X\s+utf8", volby):
            return ("Always use `python -I` with `-X utf8` (`python -I -X utf8 ...`), otherwise Czech text in the output breaks "
                    "and the tools fail with UnicodeEncodeError.")
    return None


def main():
    try:
        d = json.load(sys.stdin)
        r = duvod(d.get("tool_name"), (d.get("tool_input") or {}).get("command", ""))
    except Exception:
        return 0
    if r:
        print(r, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
