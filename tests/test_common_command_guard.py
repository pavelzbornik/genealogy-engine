"""The command guard hook (common/hlidac_prikazu.py): Python heredocs and `python -I` without `-X utf8` are denied."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.common  # noqa: E402,F401  (puts common/ on sys.path)

reason = importlib.import_module("hlidac_prikazu").reason
HOOK = ROOT / "engine" / "adapters" / "common" / "hlidac_prikazu.py"


def _hook(command):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    return subprocess.run([sys.executable, "-I", "-X", "utf8", str(HOOK)], input=payload.encode(), capture_output=True)


def test_hook_as_claude_code_runs_it():
    r = _hook('python -I -c "print(1)"')
    assert r.returncode == 2 and "-X utf8" in r.stderr.decode("utf-8")
    assert _hook("python -I -X utf8 tools/check.py").returncode == 0


def test_hook_lets_unreadable_input_through():
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(HOOK)], input=b"not json", capture_output=True)
    assert r.returncode == 0


def test_python_heredoc_is_denied():
    assert "pracovni/" in reason("Bash", "cd x && python -I -X utf8 - <<'EOF'\nprint(1)\nEOF")
    assert "pracovni/" in reason("Bash", "python - <<EOF\nprint(1)\nEOF")


def test_python_without_utf8_is_denied():
    assert "-X utf8" in reason("Bash", 'python -I -c "import json"')
    assert "-X utf8" in reason("PowerShell", "python -I tools/check.py")
    assert "-X utf8" in reason("Bash", "cd /d/x; python.exe -I tools/write.py records k p.json")


def test_correct_commands_pass():
    for c in ["python -I -X utf8 tools/check.py",
              "python -X utf8 -I tools/write.py records k pracovni/x.json",
              "cd web && npm run dev",
              "python -I -X utf8 tools/slusne.py curl -sS https://x",
              "grep -n 'python -I' CLAUDE.md",
              "git commit -m 'docs: python -I without utf8'",
              "python --version"]:
        assert reason("Bash", c) is None, c


def test_other_tools_are_ignored():
    assert reason("Edit", "python -I x.py") is None


def test_concurrent_session_git_hazards_are_denied():
    assert "git add" in reason("Bash", "git add .")
    assert "git add" in reason("Bash", "git add -A")
    assert "git add" in reason("Bash", "git -C /tmp/repo add --all")
    assert "git add" in reason("Bash", "git stage .")
    assert "git add" in reason("Bash", "git add :/")
    assert "git commit" in reason("Bash", "git commit -a -m 'oops'")
    assert "git commit" in reason("Bash", "git commit -am 'oops'")
    assert "force-push" in reason("Bash", "git push --force origin main")
    assert "force-push" in reason("Bash", "git push -f")
    assert "force-push" in reason("Bash", "git push -uf origin main")
    assert "force-push" in reason("Bash", "git push origin +main")
    assert "data/" in reason("Bash", "git checkout --ours -- data/persons/a.json")
    assert "data/" in reason("Bash", "git checkout --theirs project.json")
    assert "data/" in reason("Bash", "git restore --ours -- data/persons/a.json")


def test_safe_git_and_quoted_mentions_pass():
    for c in [
        "git add data/persons/a.json data/log/2026.jsonl",
        "git commit -m 'never use git add . or git push --force'",
        "git commit --amend --no-edit",
        "git commit -uall -m 'ok'",
        "git push origin main",
        "git checkout --ours README.md",
        "git restore --ours README.md",
        "grep -n 'git add -A' AGENTS.md",
    ]:
        assert reason("Bash", c) is None, c


def test_bare_convert_is_denied_and_magick_passes():
    assert "magick" in reason("Bash", "convert scan.png -quality 85 out.jpg")
    assert reason("Bash", "magick scan.png -quality 85 out.jpg") is None
    assert reason("Bash", "git commit -m 'convert script'") is None


UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"


@pytest.mark.parametrize("command", [
    "curl https://archives.savoie.fr/",
    "curl -sS -A '%s' https://archives.savoie.fr/search/results?q=x" % UA,      # a semicolon inside the User-Agent
    'curl -A "%s" -o out.html "https://archives.savoie.fr/a?b=1&c=2"' % UA,
    "curl -s \\\n  -H 'Accept: a; b' \\\n  https://archives.savoie.fr/",
    "cd x && curl -sS archives.savoie.fr/robots.txt | head",
    "curl --url https://archives.savoie.fr/",
    "/usr/bin/curl https://archives.savoie.fr/",
    "LANG=C timeout 30 curl https://archives.savoie.fr/",
    "if ! curl -f https://archives.savoie.fr/; then echo no; fi",
    'X="$(curl -A \'%s\' https://archives.savoie.fr/)"' % UA,
    "bash -c 'curl \"https://archives.savoie.fr/\"'",
    "bash <<'EOF'\ncurl https://archives.savoie.fr/\nEOF",
    "U=https://archives.savoie.fr/ark; curl -s \"$U/1\"",
    "for u in https://archives.savoie.fr/1 https://archives.savoie.fr/2; do curl -s $u; done",
    "echo https://archives.savoie.fr/ | xargs -n1 curl -s",
    "curl -s 2>&1 https://archives.savoie.fr/",
    "curl -s > out.html https://archives.savoie.fr/",
    r"""curl -s -H "X: \"a b\"" https://archives.savoie.fr/""",
    "curl -s https:\\/\\/archives.savoie.fr/",
    "wget https://archives.savoie.fr/",
    "wget -c https://archives.savoie.fr/x.jpg",                                    # wget's -c takes no value, curl's does
    "wget -q -O - 'https://archives.savoie.fr/'",
])
def test_raw_curl_and_wget_to_an_archive_are_denied(command):
    r = reason("Bash", command)
    assert r and "brake curl" in r and "archives.savoie.fr" in r


def test_hosts_from_the_registry_and_from_the_network_guard_are_covered():
    for host in ("www.mza.cz", "archivesenligne1.archives-isere.fr", "digi.ahmp.cz", "data.matricula-online.eu",
                 "gw.geneanet.org", "recherches.archives-lyon.fr", "nominatim.openstreetmap.org"):
        assert host in (reason("Bash", f"curl -s https://{host}/x") or ""), host
    assert "archives.savoie.fr" in reason("PowerShell", "curl.exe https://archives.savoie.fr/")


@pytest.mark.parametrize("command", [
    "python3 -I tools/brake.py curl -sS https://archives.savoie.fr/",
    "python -I -X utf8 -m engine brake curl https://archives.savoie.fr/",
    "python3 -I tools/brake.py bash -c 'cd x; curl https://archives.savoie.fr/'",
    "curl http://localhost:4321/?u=https://archives.savoie.fr/",
    "curl http://localhost:$PORT/ -d '{\"url\": \"https://archives.savoie.fr/\"}'",
    "curl -e https://archives.savoie.fr/ https://api.github.com/",
    "curl https://fr.wikipedia.org/wiki/Savoie",
    "curl -s https://api.github.com/ && echo https://archives.savoie.fr/",
    "curl --version; echo https://archives.savoie.fr/",
    "git commit -m 'fix: curl https://archives.savoie.fr/ is refused'",
    "git commit -m \"$(cat <<'EOF'\nfix: don't\n\ncurl https://archives.savoie.fr/\nEOF\n)\"",
    "grep -rn 'curl https://archives.savoie.fr' docs",
    "rg \"; curl https://archives.savoie.fr\" docs | head",
    "cat > notes.md <<EOF\ncurl https://archives.savoie.fr/\nEOF",
    "echo curl https://archives.savoie.fr/",
    r"""curl -s http://localhost:8191/v1 -d "{\"note\": \"from https://archives.savoie.fr/\"}" """,
    r"""curl -s http://localhost:8000/ -d '{"msg": "don'\''t visit https://archives.savoie.fr/"}'""",
    "curl -s http://localhost:8000/ > archives.savoie.fr",
    "curl -s http://localhost:8000/ 2>>archives.savoie.fr",
    "echo 'checked archives.savoie.fr' && printf '%s' https://api.github.com/ | xargs -n1 curl -s",
    "python3 -I tools/brake.py \\\n  bash <<'EOF'\ncurl https://archives.savoie.fr/\nEOF",
    "man curl",
    "which curl wget",
])
def test_other_commands_that_name_an_archive_pass(command):
    assert reason("Bash", command) is None


def test_the_hook_denies_raw_curl_as_claude_code_runs_it():
    r = _hook("curl https://archives.savoie.fr/")
    assert r.returncode == 2 and "brake curl" in r.stderr.decode("utf-8")
    assert _hook("python3 -I tools/brake.py curl https://archives.savoie.fr/").returncode == 0
