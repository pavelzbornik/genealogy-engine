"""Failed connections count across processes, curl --retry stays inside the brake, and Zoomify scans get their pause.

Nothing here reaches an archive: curl runs with --connect-to 127.0.0.1:9 or is a fake, and every brake state lives
in a temporary folder.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BRAKE = ROOT / "engine" / "adapters" / "common" / "brake.py"
ARON = "http://aron.vychodoceskearchivy.cz/x"
SCAN = "https://images.soalitomerice.cz/ximage/matriky/zoomify/cz/archives/CZ-214000010/NAD-1/dao/images/0001/a.jpg"


@pytest.fixture
def isolated_brake(tmp_path, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(brake, "_legacy_counterpart", lambda: str(tmp_path / "legacy"))
    monkeypatch.setattr(brake, "_announced", set())
    return tmp_path


def _env(tmp_path, **extra):
    """An environment whose every brake folder (state, legacy home folder, temp fallbacks) is under tmp_path."""
    env = {k: v for k, v in os.environ.items() if k not in ("SLUSNE_STAV", "SLUSNE_CURL", "GENEALOGY_BRAKE_CURL")}
    for name in ("home", "cache", "tmp"):
        (tmp_path / name).mkdir(exist_ok=True)
    env.update(GENEALOGY_BRAKE_STATE=str(tmp_path / "state"), HOME=str(tmp_path / "home"),
               LOCALAPPDATA=str(tmp_path / "cache"), TMPDIR=str(tmp_path / "tmp"), **extra)
    return env


def _brake_curl(tmp_path, *args, **env):
    return subprocess.run([sys.executable, "-I", str(BRAKE), "curl", *args], capture_output=True, text=True,
                          env=_env(tmp_path, **env), timeout=60)


def _fake_curl(tmp_path):
    """A curl that logs its arguments and answers with FAKE_CODE / FAKE_EXIT."""
    script = tmp_path / "fakecurl"
    script.write_text(f"#!{sys.executable}\n" + textwrap.dedent('''\
        import json, os, sys
        args = sys.argv[1:]
        if args == ["--version"]:
            print("curl 8.0.0 (fake)")
            sys.exit(0)
        with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps(args) + "\\n")
        if "-w" in args:
            w = args[args.index("-w") + 1].replace("%{http_code}", os.environ.get("FAKE_CODE", "200"))
            w = w.replace("%{url_effective}", next(a for a in args if a.startswith("http")))
            sys.stderr.write(w.split("%{stderr}", 1)[-1])
        sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
        '''), encoding="utf-8")
    script.chmod(0o755)
    return str(script)


@pytest.mark.skipif(os.name == "nt", reason="the fake curl is a POSIX script")
def test_failed_connections_in_separate_curl_runs_stop_the_site(tmp_path):
    codes = [_brake_curl(tmp_path, "-sS", "--connect-timeout", "2", "--connect-to", "::127.0.0.1:9", ARON,
                         "-o", os.devnull).returncode for _ in range(4)]
    assert codes == [7, 7, 3, 3]
    assert (tmp_path / "state" / "aron.vychodoceskearchivy.cz.json").is_file()


@pytest.mark.skipif(os.name == "nt", reason="the fake curl is a POSIX script")
def test_a_response_resets_the_count(tmp_path):
    curl, log = _fake_curl(tmp_path), tmp_path / "log"
    runs = [("000", "7"), ("000", "7"), ("200", "0"), ("000", "7"), ("000", "7")]
    codes = [_brake_curl(tmp_path, "-s", ARON, GENEALOGY_BRAKE_CURL=curl, FAKE_LOG=str(log), FAKE_CODE=c,
                         FAKE_EXIT=e).returncode for c, e in runs]
    assert codes == [7, 7, 0, 7, 7]


@pytest.mark.skipif(os.name == "nt", reason="the fake curl is a POSIX script")
def test_curl_retry_is_switched_off(tmp_path):
    import json

    curl, log = _fake_curl(tmp_path), tmp_path / "log"
    p = _brake_curl(tmp_path, "-s", "--retry", "5", ARON, GENEALOGY_BRAKE_CURL=curl, FAKE_LOG=str(log))
    assert p.returncode == 0
    args = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert args[-2:] == ["--retry", "0"]


@pytest.mark.skipif(os.name == "nt", reason="the fake curl is a POSIX script")
def test_curl_retry_is_switched_off_before_the_end_of_options(tmp_path):
    import json

    curl, log = _fake_curl(tmp_path), tmp_path / "log"
    _brake_curl(tmp_path, "-s", "--retry", "5", "--", ARON, GENEALOGY_BRAKE_CURL=curl, FAKE_LOG=str(log))
    args = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert args[-4:] == ["--retry", "0", "--", ARON]


@pytest.mark.skipif(os.name == "nt", reason="the fake curl is a POSIX script")
def test_curl_without_retry_gets_no_extra_option(tmp_path):
    import json

    curl, log = _fake_curl(tmp_path), tmp_path / "log"
    _brake_curl(tmp_path, "-s", ARON, GENEALOGY_BRAKE_CURL=curl, FAKE_LOG=str(log))
    assert "--retry" not in json.loads(log.read_text(encoding="utf-8").splitlines()[0])


def test_curl_code_zero_does_not_reset_the_count(isolated_brake):
    from engine.adapters.common import brake

    host = "aron.vychodoceskearchivy.cz"
    for _ in range(2):
        brake._connection_failed(host, ConnectionError("x"))
    brake.check_response(host, 0, False)   # curl's %{http_code} for a connection that failed
    with pytest.raises(brake.Stopped):
        brake._connection_failed(host, ConnectionError("x"))


def test_failures_expire(isolated_brake, monkeypatch):
    from engine.adapters.common import brake

    host, now = "aron.vychodoceskearchivy.cz", [1_800_000_000.0]
    monkeypatch.setattr(brake.time, "time", lambda: now[0])
    for _ in range(2):
        brake._connection_failed(host, ConnectionError("x"))
    now[0] += brake.CONNECTION_FAILURE_WINDOW + 1
    brake._connection_failed(host, ConnectionError("x"))   # the two old ones have expired: no stop
    assert brake.stopped_until(host) is None


def test_group_members_share_one_count(isolated_brake):
    from engine.adapters.common import brake

    brake._connection_failed("archivesenligne1.archives-isere.fr", ConnectionError("x"))
    brake._connection_failed("archives04.fr", ConnectionError("x"))
    with pytest.raises(brake.Stopped):
        brake._connection_failed("www.archives.var.fr", ConnectionError("x"))
    assert brake.stopped_until("archives04.fr")


def test_a_response_on_one_member_resets_the_group(isolated_brake):
    from engine.adapters.common import brake

    brake._connection_failed("archivesenligne1.archives-isere.fr", ConnectionError("x"))
    brake._connection_failed("archives04.fr", ConnectionError("x"))
    brake.check_response("www.archives.var.fr", 200, False)
    brake._connection_failed("archives04.fr", ConnectionError("x"))
    assert brake.stopped_until("archives04.fr") is None


class _Clock:
    def __init__(self, brake):
        self.now, self.waits, self.strftime, self.localtime = 1_800_000_000.0, [], brake.time.strftime, brake.time.localtime

    def time(self):
        return self.now

    def sleep(self, s):
        self.waits.append(s)
        self.now += s


def test_zoomify_scan_pause_is_between_scans_not_tiles(isolated_brake, monkeypatch):
    from engine.adapters.common import brake

    clock = _Clock(brake)
    monkeypatch.setattr(brake, "time", clock)
    brake.wait_turn(SCAN + "/ImageProperties.xml")
    for i in range(50):
        brake.wait_turn(f"{SCAN}/TileGroup0/5-{i}-0.jpg")
    assert sum(clock.waits) < 6
    clock.waits.clear()
    brake.wait_turn(SCAN + "/ImageProperties.xml")
    assert 7.5 < sum(clock.waits) <= 8


def test_a_waiting_scan_honours_tiles_downloaded_meanwhile(isolated_brake, monkeypatch):
    """Scan B waits while another process still downloads scan A's tiles: B starts 8 s after A's last tile."""
    from engine.adapters.common import brake

    clock = _Clock(brake)
    monkeypatch.setattr(brake, "time", clock)
    brake.wait_turn(SCAN + "/ImageProperties.xml")
    last_tile, plain_sleep, busy = [0.0], clock.sleep, [False]

    def sleep(s):   # the first wait of scan B: meanwhile the other process fetches one more tile after 5 s
        if busy[0]:
            return plain_sleep(s)
        busy[0] = True
        plain_sleep(5)
        brake.wait_turn(f"{SCAN}/TileGroup0/5-0-0.jpg")
        last_tile[0] = clock.now
        plain_sleep(s - 5)

    clock.sleep = sleep
    brake.wait_turn(SCAN + "/ImageProperties.xml")
    assert clock.now - last_tile[0] >= 8


def test_two_waiting_scans_do_not_start_together(isolated_brake, monkeypatch):
    from engine.adapters.common import brake

    clock = _Clock(brake)
    monkeypatch.setattr(brake, "time", clock)
    starts = []
    for _ in range(3):
        brake.wait_turn(SCAN + "/ImageProperties.xml")
        starts.append(clock.now)
    assert starts[1] - starts[0] >= 8 and starts[2] - starts[1] >= 8


def test_a_tile_never_moves_a_reserved_scan_slot_earlier(isolated_brake, monkeypatch):
    from engine.adapters.common import brake

    clock = _Clock(brake)
    monkeypatch.setattr(brake, "time", clock)
    path = brake._state_path("images.soalitomerice.cz")
    brake._save(path, {"dalsi_dotaz": clock.now + 24})
    brake.wait_turn(f"{SCAN}/TileGroup0/5-0-1.jpg")
    assert brake._load(path)["dalsi_dotaz"] >= clock.now + 20


def test_image_properties_of_other_archives_stay_images():
    from engine.adapters.common import brake

    assert brake.is_image("https://katalog.example.cz/zoomify/a/ImageProperties.xml")
    assert not brake.is_image(SCAN + "/ImageProperties.xml")
    # http.client passes only the path, so the connection's host decides
    assert not brake.is_image("/zoomify/a/ImageProperties.xml", "images.soalitomerice.cz")
    assert brake.is_image("/zoomify/a/ImageProperties.xml", "katalog.example.cz")
