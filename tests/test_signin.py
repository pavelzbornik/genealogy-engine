"""`engine signin` hands a source's credentials to a browser tab once, over loopback, and
keeps one shared sign-in record per source for every thread on the machine."""
from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.common import signin, sources  # noqa: E402

FS = "familysearch"
USER = "demo.user"
PASSWORD = 'p</script>"x'
T0 = 1_000_000.0


def _env(monkeypatch, user=USER, password=PASSWORD):
    monkeypatch.setenv("GENEALOGY_FAMILYSEARCH_USERNAME", user)
    monkeypatch.setenv("GENEALOGY_FAMILYSEARCH_PASSWORD", password)


def _no_env(monkeypatch):
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_USERNAME", raising=False)
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_PASSWORD", raising=False)


@pytest.fixture
def demo(monkeypatch):
    src = sources.Source(
        name="demo",
        hosts=("demo.example.org",),
        credentials=("GENEALOGY_DEMO_USERNAME", "GENEALOGY_DEMO_PASSWORD"),
        signin=sources.SigninPolicy(
            origin="https://login.demo.example.org",
            login_url="https://login.demo.example.org/",
            username_selector="#user",
            failure_cooldown=60,
            attempts_per_hour=1,
        ),
    )
    monkeypatch.setitem(sources.SOURCES, "demo", src)
    monkeypatch.setenv("GENEALOGY_DEMO_USERNAME", "demo-u")
    monkeypatch.setenv("GENEALOGY_DEMO_PASSWORD", "demo-p")
    return "demo"


def test_familysearch_declares_slots_and_a_sign_in_policy():
    src = sources.SOURCES[FS]
    assert src.credentials == ("GENEALOGY_FAMILYSEARCH_USERNAME", "GENEALOGY_FAMILYSEARCH_PASSWORD")
    assert src.signin is not None and src.signin.origin == "https://ident.familysearch.org"


def test_a_source_without_policy_is_refused(capsys, tmp_path):
    from engine.__main__ import main

    with pytest.raises(ValueError, match="signs in by hand"):
        signin.policy("ad38")
    assert main(["--root", str(tmp_path), "signin", "start", "ad38"]) == 2


def test_page_posts_only_to_the_policy_origin_and_cannot_break_out_of_the_script():
    page = signin.render_page("https://login.example.org", USER, PASSWORD)
    assert "postMessage" in page
    assert json.dumps("https://login.example.org") in page
    assert page.count("</script>") == 1
    assert "\\u003c/script\\u003e" in page


def test_not_opted_in_fails_without_leaking(monkeypatch, tmp_path):
    _no_env(monkeypatch)
    (tmp_path / ".env").write_text("GENEALOGY_FAMILYSEARCH_PASSWORD=plain-secret\n", encoding="utf-8")
    with pytest.raises(signin.credentials.CredentialError) as exc:
        signin.Handoff(FS, tmp_path / ".env")
    assert "plain-secret" not in str(exc.value)


def test_plain_env_file_is_enough(monkeypatch, tmp_path):
    _no_env(monkeypatch)
    (tmp_path / ".env").write_text(
        "GENEALOGY_FAMILYSEARCH_USERNAME=file.user\nGENEALOGY_FAMILYSEARCH_PASSWORD=file-pass\n", encoding="utf-8"
    )
    handoff = signin.Handoff(FS, tmp_path / ".env", timeout=0.1)
    assert (handoff._username, handoff._password) == ("file.user", "file-pass")
    handoff.serve()


def test_serves_once_to_the_token_then_stops(monkeypatch):
    _env(monkeypatch)
    handoff = signin.Handoff(FS, None, timeout=10)
    info = handoff.info()
    assert info["url"] == f"http://127.0.0.1:{info['port']}/{info['token']}"
    assert info["token"] in info["js"] and PASSWORD not in info["js"] and USER not in info["js"]
    assert info["login_url"].startswith("https://www.familysearch.org/")
    worker = threading.Thread(target=handoff.serve)
    worker.start()

    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/nope", timeout=5)
    assert exc.value.code == 404

    body = urllib.request.urlopen(info["url"], timeout=5).read().decode()
    assert USER in body and json.dumps("https://ident.familysearch.org") in body
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert handoff.served is True
    with pytest.raises(OSError):
        urllib.request.urlopen(info["url"], timeout=2)


def test_times_out_when_nobody_asks(monkeypatch):
    _env(monkeypatch)
    handoff = signin.Handoff(FS, None, timeout=0.3)
    worker = threading.Thread(target=handoff.serve)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert handoff.served is False


def test_tab_script_uses_the_policy_selectors(demo):
    js = signin.Handoff(demo, None, timeout=0.1).info()["js"]
    assert json.dumps("#user") in js and "demo-p" not in js


def test_cli_start_prints_the_tab_script_and_records_an_abandoned_try(monkeypatch, capsys, tmp_path):
    from engine.__main__ import main

    _env(monkeypatch)
    monkeypatch.setattr(signin.Handoff, "serve", lambda self: None)
    rc = main(["--root", str(tmp_path), "signin", "start", FS, "--timeout", "1", "--owner", "t1"])
    out = capsys.readouterr().out
    assert rc == 1
    first = json.loads(out.splitlines()[0])
    assert {"port", "token", "url", "js", "login_url", "attempt"} <= set(first)
    assert PASSWORD not in out and USER not in out
    assert signin.status(FS)["state"] == "abandoned"


def test_cli_without_slots_says_sign_in_by_hand(monkeypatch, capsys, tmp_path):
    from engine.__main__ import main

    _no_env(monkeypatch)
    assert main(["--root", str(tmp_path), "signin", "start", FS]) == 2
    assert "signs in by hand" in capsys.readouterr().err
    assert signin.status(FS)["state"] == "none"


# Shared record


def test_status_starts_empty():
    st = signin.status(FS, now=T0)
    assert st["state"] == "none" and st["may_start"] is True


def test_a_running_sign_in_blocks_others_until_it_goes_stale():
    signin.begin(FS, "thread-a", timeout=120, now=T0)
    with pytest.raises(signin.SigninBusy, match="thread-a"):
        signin.begin(FS, "thread-b", timeout=120, now=T0 + 30)
    stale = T0 + 120 + signin.REPORT_GRACE + 1
    assert signin.status(FS, now=stale)["may_start"] is True
    signin.begin(FS, "thread-b", timeout=120, now=stale)


def test_success_blocks_a_second_sign_in_unless_forced():
    a = signin.begin(FS, "a", timeout=60, now=T0)
    signin.finish(FS, a, "ok", now=T0 + 20)
    st = signin.status(FS, now=T0 + 60)
    assert st["state"] == "signed_in" and st["may_start"] is False and "--force" in st["reason"]
    with pytest.raises(signin.SigninBusy):
        signin.begin(FS, "b", timeout=60, now=T0 + 60)
    signin.begin(FS, "b", timeout=60, force=True, now=T0 + 60)


def test_an_old_success_is_reported_as_expired():
    fresh = sources.SOURCES[FS].signin.signed_in_fresh
    a = signin.begin(FS, "a", timeout=60, now=T0)
    signin.finish(FS, a, "ok", now=T0 + 20)
    assert signin.status(FS, now=T0 + 20 + fresh - 1)["state"] == "signed_in"
    st = signin.status(FS, now=T0 + 20 + fresh)
    assert st["state"] == "expired" and st["may_start"] is True and st["age_s"] == fresh
    signin.begin(FS, "b", timeout=60, now=T0 + 20 + fresh)


def test_a_failure_holds_everyone_off_even_with_force():
    cooldown = sources.SOURCES[FS].signin.failure_cooldown
    a = signin.begin(FS, "a", timeout=60, now=T0)
    signin.finish(FS, a, "failed", now=T0 + 20)
    with pytest.raises(signin.SigninBusy, match="failed"):
        signin.begin(FS, "b", timeout=60, force=True, now=T0 + 60)
    signin.begin(FS, "b", timeout=60, now=T0 + 20 + cooldown + 1)


def test_attempts_per_hour_are_capped():
    cap = sources.SOURCES[FS].signin.attempts_per_hour
    t = T0
    for _ in range(cap):
        a = signin.begin(FS, "a", timeout=60, force=True, now=t)
        signin.finish(FS, a, "abandoned", now=t + 1)
        t += 10
    with pytest.raises(signin.SigninBusy, match="per hour"):
        signin.begin(FS, "a", timeout=60, force=True, now=t)
    signin.begin(FS, "a", timeout=60, force=True, now=T0 + 3601)


def test_each_source_has_its_own_record_and_limits(demo):
    a = signin.begin(demo, "a", timeout=60, now=T0)
    assert signin.status(FS, now=T0)["state"] == "none"
    signin.finish(demo, a, "abandoned", now=T0 + 1)
    with pytest.raises(signin.SigninBusy, match="cap is 1 per hour"):
        signin.begin(demo, "a", timeout=60, now=T0 + 2)


def test_report_and_status_cli(capsys, tmp_path):
    from engine.__main__ import main

    attempt = signin.begin(FS, "x", timeout=60)
    assert main(["--root", str(tmp_path), "signin", "report", FS, "ok", "--attempt", "nope"]) == 3
    assert signin.status(FS)["state"] == "in_progress"
    assert main(["--root", str(tmp_path), "signin", "report", FS, "ok", "--attempt", attempt]) == 0
    assert signin.status(FS)["state"] == "signed_in"
    assert main(["--root", str(tmp_path), "signin", "status", FS]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["owner"] == "x"


def test_a_stale_report_cannot_overwrite_a_newer_attempt():
    a = signin.begin(FS, "ws", timeout=60, now=T0)
    stale = T0 + 60 + signin.REPORT_GRACE + 1
    b = signin.begin(FS, "ws", timeout=60, now=stale)
    with pytest.raises(signin.SigninBusy, match="stale"):
        signin.finish(FS, a, "abandoned", now=stale + 1)
    with pytest.raises(signin.SigninBusy, match="is signing in"):
        signin.begin(FS, "other", timeout=60, now=stale + 2)
    signin.finish(FS, b, "ok", now=stale + 3)
    assert signin.status(FS, now=stale + 4)["state"] == "signed_in"


def test_no_temp_fallback_for_the_shared_record(monkeypatch, tmp_path):
    from engine.adapters.common import brake

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(brake, "STATE_DIR", str(blocker / "state"))
    with pytest.raises(signin.SigninBusy, match="shared state folder"):
        signin.begin(FS, "a", timeout=60, now=T0)


def test_a_stalled_connection_does_not_outlive_the_deadline(monkeypatch):
    import socket
    import time as _time

    _env(monkeypatch)
    handoff = signin.Handoff(FS, None, timeout=0.5)
    info = handoff.info()
    worker = threading.Thread(target=handoff.serve)
    worker.start()
    stalled = socket.create_connection(("127.0.0.1", info["port"]))
    stalled.sendall(b"GET /")   # never finishes the request line
    started = _time.monotonic()
    worker.join(timeout=10)
    stalled.close()
    assert not worker.is_alive()
    assert _time.monotonic() - started < 5
    assert handoff.served is False


def test_the_token_expires_at_the_deadline(monkeypatch):
    _env(monkeypatch)
    handoff = signin.Handoff(FS, None, timeout=30)
    worker = threading.Thread(target=handoff.serve)
    worker.start()
    handoff.deadline = 0   # past, while the server still runs
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(handoff.info()["url"], timeout=5)
        assert exc.value.code == 404
        assert handoff.served is False
    finally:
        handoff._server.shutdown()
        worker.join(timeout=5)
