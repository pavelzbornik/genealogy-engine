"""The brake's command line: help never touches the shared state, and only a host name can be stopped or booked."""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.common  # noqa: E402,F401  (puts common/ on sys.path)

brake = importlib.import_module("brake")


def _records():
    d = brake._state_dir()
    return sorted(f for f in os.listdir(d) if f.endswith(".json"))


@pytest.mark.parametrize("flag", ["--help", "-h"])
@pytest.mark.parametrize("cmd", ["status", "unblock", "stop", "book", "curl", "bash", "zastav", "odblokuj", "stav"])
def test_help_of_each_subcommand_prints_usage_and_writes_nothing(cmd, flag, capsys):
    assert brake.main([cmd, flag]) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: brake.py " + brake._CLI_ALIASES.get(cmd, cmd))
    assert _records() == []


def test_help_after_the_site_writes_nothing_either(capsys):
    assert brake.main(["stop", "archives.example.org", "--help"]) == 0
    assert brake.main(["book", "archives.example.org", "5", "-h"]) == 0
    assert capsys.readouterr().out.count("usage: ") == 2 and _records() == []


def test_a_script_keeps_its_own_help(tmp_path, capsys):
    script = tmp_path / "x.py"
    script.write_text("import sys\nprint('mine', sys.argv[1:])\n", encoding="utf-8")
    brake.main([str(script), "--help"])
    assert "mine ['--help']" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["--halp", "help", "ad38", "two words.example.org", "-x.example.org", "a..b", "1.5",
                                  "http://[bad", "example.org-", "--layer"])
def test_stop_and_book_refuse_what_is_not_a_host_name(name):
    for args in (["stop", name, "HTTP 403"], ["book", name, "5"]):
        with pytest.raises(SystemExit) as exc:
            brake.main(args)
        assert not isinstance(exc.value, brake.Stopped) and "not a host name" in str(exc.value), args
    assert _records() == []


@pytest.mark.parametrize("name,record", [
    ("https://www.archives.example.org/a?b=c", "www.archives.example.org"), ("192.0.2.7", "192.0.2.7"),
    ("archives-example.org:8080", "archives-example.org"), ("arkotheque", "arkotheque"),
    ("müster.example.org", "m_ster.example.org")])
def test_stop_still_takes_hosts_addresses_and_brake_groups(name, record):
    with pytest.raises(brake.Stopped):
        brake.main(["stop", name, "HTTP 403"])
    assert f"{record}.json" in _records()


def test_unblock_removes_a_bogus_entry_left_by_the_old_stop(capsys):
    with pytest.raises(brake.Stopped):
        brake.stop_site("--help", "by hand: the archive refused the browser")
    with pytest.raises(brake.Stopped):
        brake.stop_site("archives.example.org", "HTTP 403")
    capsys.readouterr()
    assert brake.main(["unblock", "--help"]) == 0 and "--help.json" in _records()   # help, not a site
    assert "unblock -- --help" in capsys.readouterr().out
    brake.main(["unblock", "--", "--help"])
    assert "unblocked: --help" in capsys.readouterr().out
    assert "--help.json" not in _records()
    assert brake.stopped_until("archives.example.org")   # the real stop stays


@pytest.mark.parametrize("host,typed", [
    ("müster.example.org", "m_ster.example.org"), ("müster.example.org", "m!ster.example.org"),
    ("2001:db8::1", "2001_db8__1")])
def test_unblock_by_the_name_on_disk_keeps_a_real_record(host, typed):
    """`brake status` prints the file name, where "ü" and ":" became "_"."""
    with pytest.raises(brake.Stopped):
        brake.stop_site(host, "HTTP 403")
    brake.main(["unblock", typed])
    st = json.loads(Path(brake._state_path(host)).read_text(encoding="utf-8"))
    assert "stop" not in st


def test_unblock_never_deletes_a_record_that_holds_more_than_a_stop():
    path = Path(brake._state_path("oldname"))
    path.write_text(json.dumps({"stop": brake.time.time() + 600, "layer_allow": {"trawl": {}}}), encoding="utf-8")
    brake.main(["unblock", "oldname"])
    assert json.loads(path.read_text(encoding="utf-8"))["layer_allow"] == {"trawl": {}}


def test_unblock_keeps_the_record_of_a_real_site():
    with pytest.raises(brake.Stopped):
        brake.stop_site("archives.example.org", "HTTP 403")
    brake.main(["unblock", "archives.example.org"])
    st = json.loads(Path(brake._state_path("archives.example.org")).read_text(encoding="utf-8"))
    assert "stop" not in st


def test_the_engine_command_passes_help_and_curl_to_the_brake(capsys, monkeypatch):
    from engine.__main__ import main
    from engine.adapters.common import brake as engine_brake

    assert main(["brake", "stop", "--help"]) == 0
    assert "usage: brake.py stop" in capsys.readouterr().out and _records() == []
    seen = []
    monkeypatch.setattr(engine_brake, "_curl", lambda args: seen.append(args) or 0)
    assert main(["brake", "curl", "-sS", "https://archives.example.org/"]) == 0
    assert seen == [["-sS", "https://archives.example.org/"]]
    monkeypatch.setattr(engine_brake, "_unblock", lambda site=None: seen.append(site))
    main(["brake", "unblock", "--", "--help"])
    assert seen[-1] == "--help"
