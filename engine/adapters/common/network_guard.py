#!/usr/bin/env python3
"""Guard for network commands (an optional PreToolUse hook in the project's .claude/settings.json).

The command `novy_projekt.py <projekt> --hlidac` turns it on, `--bez-hlidace` turns it off.
Before Claude runs a command in Bash or PowerShell, the guard checks whether it reaches an archive site outside the
brake (tools/brake.py): curl/wget with an address, a Python script with a network import, a shell script with curl,
Invoke-WebRequest in PowerShell and so on. It denies such a command and tells Claude how to run it through the brake.
It also denies WebFetch to an archive site (it lets other sites, such as Wikipedia, through), since the brake does
not cover it. The guard downloads nothing and sends nothing anywhere. It is a text heuristic, not airtight protection.
On any error of its own it lets the command through, because a broken guard must not block the work.
"""
import functools, json, os, re, sys


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"network_guard.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap

BRAKE_FILES = ("brake.py", "slusne.py")   # slusne.py is the old name of brake.py, still used by workspaces
BRAKE_MENTION = re.compile(r"(?:^|[\s/\\\"'=])(?:brake|slusne)\.py\b")   # the brake run by file name, not just a word ending in it
CMD = r"(?:^|[;&|(\n`]|\$\(|\b(?:then|do|else|exec|env|time|nohup|xargs|sudo)\s|\b(?:bash|sh|zsh)\s+-c\s+[\"']|\beval\s+[\"']?)\s*"
CURL = re.compile(CMD + r"(curl|wget)(?:\.exe)?(?=\s|$)", re.I)
PYTHON = re.compile(CMD + r"(?:\S*/)?(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?(?:\s+-3)?(?=\s|$)", re.I)   # python3.11 too
SHELL = re.compile(CMD + r"(?:(?:bash|sh|zsh)\s+|\./)(\S+\.sh)\b")
NET_MODULES = r"(?:requests|httpx|aiohttp|urllib3|pycurl|socket|urllib\.request|http\.client)\b"
LINE_START = r"(?:^|[;\"'])\s*"   # start of a line, of a command after a semicolon, or of code in python -c "..."


def _net_py(prefix):
    return re.compile(prefix + r"from\s+" + NET_MODULES +
                      "|" + prefix + r"import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*" + NET_MODULES +   # also "import json, urllib.request"
                      "|" + prefix + r"from\s+urllib\s+import\s+.*\brequest\b|urllib\.request\.|urlopen\(", re.M)


NET_PY = _net_py(LINE_START)
NET_PY_LINE = _net_py(r"(?:^|;)\s*")   # code in a heredoc: import only at the start of a line, not "import http.client" in a string
HEREDOC = re.compile(r"<<-?\s*['\"]?\w+|@['\"]\s*\n")   # bash <<EOF, PowerShell @' ... '@
PS = re.compile(r"\b(Invoke-WebRequest|Invoke-RestMethod|iwr|irm|curl\.exe|wget|Start-BitsTransfer|Net\.WebClient|"
                r"HttpClient|DownloadString|DownloadFile)\b", re.I)
URL = re.compile(r"https?://([^/\s\"'`:;)]+)", re.I)
UNBRAKED = ("localhost", "127.0.0.1", "0.0.0.0", "netlify.app", "netlify.com", "workers.dev", "cloudflare.com", "github.com", "githubusercontent.com",
         "npmjs.org", "pypi.org", "pythonhosted.org")
ADVICE = ("Reach archive sites only through the brake that prevents blocking (tools/brake.py; tools/slusne.py in a "
          "workspace that has no brake.py yet), helpers included:\n"
        "  python3 -I tools/brake.py curl ...            instead of curl/wget\n"
        "  python3 -I tools/brake.py pracovni/x.py ...   instead of python3 pracovni/x.py (a script that uses the network)\n"
        "  python3 -I tools/brake.py bash pracovni/x.sh ...\n"
        "The tools in tools/ have the brake built in, so run them normally. Do not get around the brake (another command, the browser).")


# Archive sites for WebFetch (it goes through neither the brake nor the browser; other sites, such as Wikipedia,
# pass). The sites the brake in tools/brake.py knows (LIMITS, BANNED) are added, so a new archive only needs adding there.
ARCHIVE_SITES = ["mza.cz", "actapublica.eu", "archives.cz", "ceskearchivy.cz", "soapraha.cz", "portafontium.eu",
           "soalitomerice.cz", "vychodoceskearchivy.cz", "ahmp.cz", "nacr.cz", "matricula-online.eu", "familysearch.org"]
ADVICE_WEBFETCH = ("Do not read archive sites with WebFetch. It bypasses the brake that prevents blocking, and some archives "
                 "forbid automated downloads. Use a tool in tools/ (through the brake), or the browser as reference/portaly.md "
                 "describes (at least 10 s between pages, archives-cz SKILL.md, 'Polite traffic limits'). Do not get around the brake.")


def is_archive(host):
    all_sites = list(ARCHIVE_SITES)
    try:   # only here, since loading the brake takes ~0.1 s and the guard runs before every command
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import brake
        all_sites += [h for h in (*brake.LIMITS, *brake.BANNED) if "openstreetmap" not in h]
    except Exception:   # without the brake, the list above is enough
        pass
    host = host.lower().rstrip(".")
    return any(host == a or host.endswith("." + a) for a in all_sites)


def is_unbraked(host):
    host = host.lower().rstrip(".")
    return any(host == v or host.endswith("." + v) for v in UNBRAKED)


def only_unbraked(text):
    hosts = URL.findall(text)
    return bool(hosts) and all(is_unbraked(h) for h in hosts)


def read_file(path, cwd):
    try:
        with open(os.path.join(cwd, os.path.expanduser(path)), encoding="utf-8", errors="replace") as f:
            return f.read(500_000)
    except OSError:
        return ""


QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'')
RUNS_QUOTED = re.compile(r"(?:-c|\beval)\s*$")
HEREDOC_BODY = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)^\s*\1\s*$", re.S | re.M)
PY_C = re.compile(r"""^((?:\s+-[IuBEsSOqvbdx]+|\s+-X\s+\S+|\s+-W\s+\S+)*)\s+-c\s*("(?:[^"\\]|\\.)*"|'[^']*'|\S+)""")


def without_quoted_text(cmd):
    """The command with the content of quoted text blanked out ('git commit -m "...; curl ..."' runs nothing), except
    text that really runs: after `-c` (bash/sh -c) or `eval`, and with `$(...)` or `...` inside double quotes."""
    def blank(m):
        t = m.group(0)
        if RUNS_QUOTED.search(cmd[:m.start()]) or (t[0] == '"' and ("$(" in t or "`" in t)):
            return t
        return t[0] + " " * (len(t) - 2) + t[-1]
    return QUOTED.sub(blank, cmd)


@_old_kwargs(od="pos")
def python_code(cmd, pos):
    """Code that the Python started at position `pos` really runs: the text after -c (with only Python options before it)
    and the heredoc bodies in the command (including a heredoc that only writes the script, when the file does not exist yet)."""
    m = PY_C.match(cmd[pos:])
    return ([m.group(2).strip("\"'")] if m else []), [t for _, t in HEREDOC_BODY.findall(cmd)]


def judge(tool, cmd, cwd, url=""):
    """Returns the reason to deny, or None (let it through)."""
    if tool == "WebFetch":
        m = URL.match(url.strip())
        return f"WebFetch to an archive site ({m.group(1)})" if m and is_archive(m.group(1)) else None
    if tool == "Monitor":   # runs a command in bash just like Bash
        tool = "Bash"
    if tool == "PowerShell":
        if PS.search(cmd) and not BRAKE_MENTION.search(cmd) and not only_unbraked(cmd):
            return "PowerShell downloads from the web outside the brake"
        tool = "Bash"   # judge python and curl.exe in PowerShell the same way
    if tool != "Bash":
        return None
    bare = without_quoted_text(cmd)   # curl/wget/script only where it really runs, not in quoted text
    for m in CURL.finditer(bare):
        rest_of_cmd = re.split(r"[;&|\n]", cmd[m.end():], maxsplit=1)[0]
        if (URL.search(rest_of_cmd) or "$" in rest_of_cmd) and not only_unbraked(rest_of_cmd):
            return f"{m.group(1)} straight to the web"
    for m in PYTHON.finditer(cmd):
        rest_of_cmd = re.split(r"[;&|]", cmd[m.end():], maxsplit=1)[0].split()
        args = [a for a in rest_of_cmd if a not in ("-I", "-u", "-X", "utf8", "-B", "-E", "-s")]
        if args and os.path.basename(args[0].strip("\"'")) in BRAKE_FILES:
            continue
        if args and args[0] == "-m":
            continue
        if args and args[0].strip("\"'").endswith(".py"):
            content = read_file(args[0].strip("\"'"), cwd)
            if "import brake" in content or "import slusne" in content:   # tools in tools/ apply the brake themselves
                continue
            if NET_PY.search(content) and not only_unbraked(content):   # network use only to allowed sites (verze.py -> GitHub) passes
                return f"Python script {args[0]} uses the network"
        c_code, heredocs = python_code(cmd, m.end())   # only code that Python really runs, not the rest of the command
        if args and args[0] == "-" and not heredocs:   # code on stdin from a pipe (python -): judge the whole command
            c_code.append(cmd)
        if any(NET_PY.search(k) and not only_unbraked(k) for k in c_code) or \
                any(NET_PY_LINE.search(t) and not only_unbraked(t) for t in heredocs):
            return "Python with a network import right in the command"
    for m in SHELL.finditer(bare):
        content = read_file(m.group(1), cwd)
        if not BRAKE_MENTION.search(content) and CURL.search(content) and not only_unbraked(content):
            return f"shell script {m.group(1)} calls curl/wget"
    return None


def main():
    try:
        if hasattr(sys.stdin, "reconfigure"):   # Claude Code sends UTF-8; on Windows it would be read as cp1250
            sys.stdin.reconfigure(encoding="utf-8-sig")
        payload = json.load(sys.stdin)
        tool = payload.get("tool_name", "")
        ti = payload.get("tool_input") or {}
        cmd = ti.get("command", "") or ""
        reason = judge(tool, cmd, payload.get("cwd") or os.getcwd(), ti.get("url", "") or "")
    except Exception:          # a broken guard lets the command through
        return 0
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"Network guard: {reason}.\n{ADVICE_WEBFETCH if tool == 'WebFetch' else ADVICE}"}}))
        # json.dumps writes \uXXXX, so non-ASCII text survives cp1250 too
    return 0


# --- Czech names kept until every known workspace uses the English names (issue #17) --
_DEPRECATED = {
    "ARCHIVY": "ARCHIVE_SITES", "RADA": "ADVICE", "RADA_WEBFETCH": "ADVICE_WEBFETCH", "VOLNE": "UNBRAKED",
    "SIT_PY": "NET_PY", "archiv": "is_archive", "volny": "is_unbraked", "jen_volne": "only_unbraked",
    "posoudit": "judge", "bez_textu": "without_quoted_text", "python_kod": "python_code", "cist": "read_file",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"network_guard.{name} is deprecated, use network_guard.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"network_guard.{old} is deprecated, use network_guard.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    sys.exit(main())
