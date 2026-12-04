#!/usr/bin/env python3
"""Hlídač dvou pastí Windows (hook PreToolUse v .claude/settings.json projektu, rozšíření projektu).

Zamítne v Bash a PowerShellu:
- Python jako heredoc (`python … - <<'EOF'`): v Git Bash padá na „unexpected EOF“ a píše CRLF,
- `python -I` bez `-X utf8`: `-I` ignoruje PYTHONUTF8, výstup je pak v cp1250/cp1252 a čeština spadne
  na UnicodeEncodeError.
Obojí zakazuje AGENTS.md, a přesto se to v sezeních opakovalo (rozbor sezení 8. 11. 2026). Je to textová
heuristika; při vlastní chybě příkaz pustí, rozbitý hlídač nesmí zablokovat práci.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # s -I složka skriptu v cestě není
from hlidac_site import CMD

PYTHON = re.compile(CMD + r"(?:\S*/)?python(?:\.exe)?((?:\s+-[A-Za-z]+(?:\s+utf8\b)?)*)(?=\s|$)", re.I)
HEREDOC = re.compile(r"\s-\s*<<")


def duvod(nastroj, prikaz):
    """Proč příkaz zamítnout, nebo None."""
    if nastroj not in ("Bash", "PowerShell"):
        return None
    for m in PYTHON.finditer(prikaz or ""):
        volby = m.group(1)
        if HEREDOC.match(prikaz, m.end(1)):
            return ("Python nepiš jako heredoc (v Git Bash padá na „unexpected EOF“). Zapiš skript do souboru "
                    "v pracovni/ (nástrojem Write) a spusť `python -I -X utf8 pracovni/<skript>.py`.")
        if re.search(r"-I\b", volby) and not re.search(r"-X\s+utf8", volby):
            return ("`python -I` vždy s `-X utf8` (`python -I -X utf8 …`), jinak se čeština ve výstupu rozbije "
                    "a nástroje padají na UnicodeEncodeError.")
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
