"""English names in slusne.py, with the Czech names kept as deprecated aliases for one release."""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.common import slusne  # noqa: E402

# Czech name -> English name. Public names first, then the private helpers other modules use.
RENAMED = {
    "DOTAZ": "REQUEST_GAP",
    "OBRAZEK": "IMAGE_GAP",
    "LIMITY": "LIMITS",
    "ZAKAZ": "BANNED",
    "VOLNE": "UNBRAKED",
    "STOPKY": "STOP_DURATIONS",
    "OKNO": "REFUSAL_WINDOW",
    "STAV": "STATE_DIR",
    "KOD": "EXIT_CODE",
    "Zastaveno": "Stopped",
    "je_obrazek": "is_image",
    "zakaz": "check_banned",
    "pockej": "wait_turn",
    "zastav": "stop_site",
    "kontroluj_odpoved": "check_response",
    "zapocti": "count_image",
    "_slozka": "_state_dir",
    "_skupina": "_site_group",
    "_Zamek": "_FileLock",
    "_cesta": "_state_path",
    "_nacti": "_load",
    "_uloz": "_save",
    "_cas": "_fmt_time",
    "_stav_mezipameti": "_cache_status",
}


@pytest.mark.parametrize("old,new", sorted(RENAMED.items()))
def test_czech_name_is_a_deprecated_alias(old, new):
    assert hasattr(slusne, new)
    with pytest.warns(DeprecationWarning, match=f"slusne.{old} is deprecated, use slusne.{new}"):
        assert getattr(slusne, old) is getattr(slusne, new)


def test_from_import_of_a_czech_name_still_works():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        from engine.adapters.common.slusne import LIMITY, Zastaveno, pockej
    assert LIMITY is slusne.LIMITS and Zastaveno is slusne.Stopped and pockej is slusne.wait_turn


def test_unknown_name_still_raises_attribute_error():
    with pytest.raises(AttributeError):
        slusne.no_such_name  # noqa: B018


def test_stopped_still_escapes_except_exception():
    assert issubclass(slusne.Stopped, SystemExit)


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(slusne, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(slusne, "_announced", set())
    return tmp_path


@pytest.mark.parametrize("cmd", ["status", "stav", "--stav"])
def test_status_subcommand_and_czech_aliases(cmd, state, capsys):
    slusne.main([cmd])
    out = capsys.readouterr().out
    assert out.startswith("Limits: ") and "no site is stopped" in out


@pytest.mark.parametrize("stop,unblock", [("stop", "unblock"), ("zastav", "odblokuj")])
def test_stop_and_unblock_subcommands_and_czech_aliases(stop, unblock, state, capsys):
    with pytest.raises(slusne.Stopped) as exc:
        slusne.main([stop, "ebadatelna.soapraha.cz", "HTTP 403 in the browser"])
    assert exc.value.code == 3
    slusne.main(["status"])
    assert "STOPPED ebadatelna.soapraha.cz" in capsys.readouterr().out
    slusne.main([unblock, "ebadatelna.soapraha.cz"])
    assert "unblocked: ebadatelna.soapraha.cz" in capsys.readouterr().out
    slusne.main(["status"])
    assert "no site is stopped" in capsys.readouterr().out


def test_stop_without_a_site_prints_english_usage(state):
    with pytest.raises(SystemExit) as exc:
        slusne.main(["stop"])
    assert str(exc.value).startswith("slusne.py stop <site or address> [reason]")


def test_help_names_the_english_subcommands(capsys):
    slusne.main(["--help"])
    out = capsys.readouterr().out
    for line in ("slusne.py status", "slusne.py unblock [site]", "slusne.py stop <site|url> [reason]"):
        assert line in out
    assert "Czech aliases" in out


def test_calls_inside_without_rewrite_are_not_sent_back_through_the_brake():
    # A clean interpreter: in the test run two copies of slusne are loaded, and only the first patches Popen.
    import subprocess
    script = (
        "import sys, slusne\n"
        "seen = []\n"
        "slusne._rewrite_argv = lambda argv: seen.append(list(argv)) or argv\n"
        "slusne._without_rewrite(slusne.subprocess.run, [sys.executable, '-c', 'pass'])\n"
        "assert seen == [], seen   # the real curl and bash run as they are, or slusne.py curl calls itself forever\n"
        "slusne.subprocess.run([sys.executable, '-c', 'pass'])\n"
        "assert len(seen) == 1, seen\n"
    )
    common = ROOT / "engine" / "adapters" / "common"
    # The test process has the brake loaded too, and it rewrites argv lists; a shell command is left alone.
    import os
    import shlex
    argv = [sys.executable, "-c", script]
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)   # cmd.exe vs. sh quoting
    r = subprocess.run(command, shell=True, cwd=common, capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(common)})
    assert r.returncode == 0, r.stderr
