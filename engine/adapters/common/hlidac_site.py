#!/usr/bin/env python3
"""Guard for network commands (an optional PreToolUse hook in the project's .claude/settings.json).

The command `novy_projekt.py <projekt> --hlidac` turns it on, `--bez-hlidace` turns it off.
Before Claude runs a command in Bash or PowerShell, the guard checks whether it reaches an archive site outside the
brake (tools/slusne.py): curl/wget with an address, a Python script with a network import, a shell script with curl,
Invoke-WebRequest in PowerShell and so on. It denies such a command and tells Claude how to run it through the brake.
It also denies WebFetch to an archive site (it lets other sites, such as Wikipedia, through), since the brake does
not cover it. The guard downloads nothing and sends nothing anywhere. It is a text heuristic, not airtight protection.
On any error of its own it lets the command through, because a broken guard must not block the work.
"""
import json, os, re, sys

CMD = r"(?:^|[;&|(\n`]|\$\(|\b(?:then|do|else|exec|env|time|nohup|xargs|sudo)\s|\b(?:bash|sh|zsh)\s+-c\s+[\"']|\beval\s+[\"']?)\s*"
CURL = re.compile(CMD + r"(curl|wget)(?:\.exe)?(?=\s|$)", re.I)
PYTHON = re.compile(CMD + r"(?:\S*/)?(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?(?:\s+-3)?(?=\s|$)", re.I)   # python3.11 too
SHELL = re.compile(CMD + r"(?:(?:bash|sh|zsh)\s+|\./)(\S+\.sh)\b")
SIT_MOD = r"(?:requests|httpx|aiohttp|urllib3|pycurl|socket|urllib\.request|http\.client)\b"
ZAC = r"(?:^|[;\"'])\s*"   # start of a line, of a command after a semicolon, or of code in python -c "..."


def _sit_py(zac):
    return re.compile(zac + r"from\s+" + SIT_MOD +
                      "|" + zac + r"import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*" + SIT_MOD +   # also "import json, urllib.request"
                      "|" + zac + r"from\s+urllib\s+import\s+.*\brequest\b|urllib\.request\.|urlopen\(", re.M)


SIT_PY = _sit_py(ZAC)
SIT_PY_RADEK = _sit_py(r"(?:^|;)\s*")   # code in a heredoc: import only at the start of a line, not "import http.client" in a string
HEREDOC = re.compile(r"<<-?\s*['\"]?\w+|@['\"]\s*\n")   # bash <<EOF, PowerShell @' ... '@
PS = re.compile(r"\b(Invoke-WebRequest|Invoke-RestMethod|iwr|irm|curl\.exe|wget|Start-BitsTransfer|Net\.WebClient|"
                r"HttpClient|DownloadString|DownloadFile)\b", re.I)
URL = re.compile(r"https?://([^/\s\"'`:;)]+)", re.I)
VOLNE = ("localhost", "127.0.0.1", "0.0.0.0", "netlify.app", "netlify.com", "workers.dev", "cloudflare.com", "github.com", "githubusercontent.com",
         "npmjs.org", "pypi.org", "pythonhosted.org")
RADA = ("Reach archive sites only through the brake that prevents blocking (tools/slusne.py), helpers included:\n"
        "  python3 -I tools/slusne.py curl ...            instead of curl/wget\n"
        "  python3 -I tools/slusne.py pracovni/x.py ...   instead of python3 pracovni/x.py (a script that uses the network)\n"
        "  python3 -I tools/slusne.py bash pracovni/x.sh ...\n"
        "The tools in tools/ have the brake built in, so run them normally. Do not get around the brake (another command, the browser).")


# Archive sites for WebFetch (it goes through neither the brake nor the browser; other sites, such as Wikipedia,
# pass). The sites the brake in tools/slusne.py knows (LIMITY, ZAKAZ) are added, so a new archive only needs adding there.
ARCHIVY = ["mza.cz", "actapublica.eu", "archives.cz", "ceskearchivy.cz", "soapraha.cz", "portafontium.eu",
           "soalitomerice.cz", "vychodoceskearchivy.cz", "ahmp.cz", "nacr.cz", "matricula-online.eu", "familysearch.org"]
RADA_WEBFETCH = ("Do not read archive sites with WebFetch. It bypasses the brake that prevents blocking, and some archives "
                 "forbid automated downloads. Use a tool in tools/ (through the brake), or the browser as reference/portaly.md "
                 "describes (at least 10 s between pages, SKILL.md, the section on being gentle with archives). Do not get around the brake.")


def archiv(host):
    vse = list(ARCHIVY)
    try:   # only here, since loading the brake takes ~0.1 s and the guard runs before every command
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import slusne
        vse += [h for h in (*slusne.LIMITY, *slusne.ZAKAZ) if "openstreetmap" not in h]
    except Exception:   # without the brake, the list above is enough
        pass
    host = host.lower().rstrip(".")
    return any(host == a or host.endswith("." + a) for a in vse)


def volny(host):
    host = host.lower().rstrip(".")
    return any(host == v or host.endswith("." + v) for v in VOLNE)


def jen_volne(text):
    hosts = URL.findall(text)
    return bool(hosts) and all(volny(h) for h in hosts)


def cist(path, cwd):
    try:
        with open(os.path.join(cwd, os.path.expanduser(path)), encoding="utf-8", errors="replace") as f:
            return f.read(500_000)
    except OSError:
        return ""


RETEZEC = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'')
SPUSTI_RETEZEC = re.compile(r"(?:-c|\beval)\s*$")
HEREDOC_TELO = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)^\s*\1\s*$", re.S | re.M)
PY_C = re.compile(r"""^((?:\s+-[IuBEsSOqvbdx]+|\s+-X\s+\S+|\s+-W\s+\S+)*)\s+-c\s*("(?:[^"\\]|\\.)*"|'[^']*'|\S+)""")


def bez_textu(cmd):
    """The command with the content of quoted text blanked out ('git commit -m "...; curl ..."' runs nothing), except
    text that really runs: after `-c` (bash/sh -c) or `eval`, and with `$(...)` or `...` inside double quotes."""
    def nahrad(m):
        t = m.group(0)
        if SPUSTI_RETEZEC.search(cmd[:m.start()]) or (t[0] == '"' and ("$(" in t or "`" in t)):
            return t
        return t[0] + " " * (len(t) - 2) + t[-1]
    return RETEZEC.sub(nahrad, cmd)


def python_kod(cmd, od):
    """Code that the Python started at position `od` really runs: the text after -c (with only Python options before it)
    and the heredoc bodies in the command (including a heredoc that only writes the script, when the file does not exist yet)."""
    m = PY_C.match(cmd[od:])
    return ([m.group(2).strip("\"'")] if m else []), [t for _, t in HEREDOC_TELO.findall(cmd)]


def posoudit(tool, cmd, cwd, url=""):
    """Returns the reason to deny, or None (let it through)."""
    if tool == "WebFetch":
        m = URL.match(url.strip())
        return f"WebFetch to an archive site ({m.group(1)})" if m and archiv(m.group(1)) else None
    if tool == "Monitor":   # runs a command in bash just like Bash
        tool = "Bash"
    if tool == "PowerShell":
        if PS.search(cmd) and "slusne.py" not in cmd and not jen_volne(cmd):
            return "PowerShell downloads from the web outside the brake"
        tool = "Bash"   # judge python and curl.exe in PowerShell the same way
    if tool != "Bash":
        return None
    holy = bez_textu(cmd)   # curl/wget/script only where it really runs, not in quoted text
    for m in CURL.finditer(holy):
        zbytek = re.split(r"[;&|\n]", cmd[m.end():], maxsplit=1)[0]
        if (URL.search(zbytek) or "$" in zbytek) and not jen_volne(zbytek):
            return f"{m.group(1)} straight to the web"
    for m in PYTHON.finditer(cmd):
        zbytek = re.split(r"[;&|]", cmd[m.end():], maxsplit=1)[0].split()
        args = [a for a in zbytek if a not in ("-I", "-u", "-X", "utf8", "-B", "-E", "-s")]
        if args and args[0].strip("\"'").endswith("slusne.py"):
            continue
        if args and args[0] == "-m":
            continue
        if args and args[0].strip("\"'").endswith(".py"):
            obsah = cist(args[0].strip("\"'"), cwd)
            if "import slusne" in obsah:          # tools in tools/ apply the brake themselves
                continue
            if SIT_PY.search(obsah) and not jen_volne(obsah):   # network use only to allowed sites (verze.py -> GitHub) passes
                return f"Python script {args[0]} uses the network"
        c_kod, heredocy = python_kod(cmd, m.end())   # only code that Python really runs, not the rest of the command
        if args and args[0] == "-" and not heredocy:   # code on stdin from a pipe (python -): judge the whole command
            c_kod.append(cmd)
        if any(SIT_PY.search(k) and not jen_volne(k) for k in c_kod) or \
                any(SIT_PY_RADEK.search(t) and not jen_volne(t) for t in heredocy):
            return "Python with a network import right in the command"
    for m in SHELL.finditer(holy):
        obsah = cist(m.group(1), cwd)
        if "slusne.py" not in obsah and CURL.search(obsah) and not jen_volne(obsah):
            return f"shell script {m.group(1)} calls curl/wget"
    return None


def main():
    try:
        if hasattr(sys.stdin, "reconfigure"):   # Claude Code sends UTF-8; on Windows it would be read as cp1250
            sys.stdin.reconfigure(encoding="utf-8-sig")
        vstup = json.load(sys.stdin)
        tool = vstup.get("tool_name", "")
        ti = vstup.get("tool_input") or {}
        cmd = ti.get("command", "") or ""
        duvod = posoudit(tool, cmd, vstup.get("cwd") or os.getcwd(), ti.get("url", "") or "")
    except Exception:          # a broken guard lets the command through
        return 0
    if duvod:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"Network guard: {duvod}.\n{RADA_WEBFETCH if tool == 'WebFetch' else RADA}"}}))
        # json.dumps writes \uXXXX, so non-ASCII text survives cp1250 too
    return 0


if __name__ == "__main__":
    sys.exit(main())
