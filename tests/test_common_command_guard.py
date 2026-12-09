"""The command guard hook (common/hlidac_prikazu.py): Python heredocs and `python -I` without `-X utf8` are denied."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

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
