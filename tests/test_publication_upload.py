"""The genealogy-upload v1 client against a local test host. Invented data only."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core import publication_upload as up  # noqa: E402
from publication_test_host import LocalHost  # noqa: E402

DATA = b"PK\x03\x04 invented test archive"
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def host():
    h = LocalHost()
    yield h
    h.stop()


def _follow(url: str) -> None:
    """Stands in for the person's browser: open the authorize URL and follow the redirect to the loopback."""
    urllib.request.urlopen(url, timeout=10).read()


def _client(host, tmp_path) -> up.HostClient:
    client = up.HostClient(host.url(), store_dir=tmp_path / "tokens")
    client.sign_in(open_url=_follow, timeout=10)
    return client


def test_discovery_reads_the_contract_and_refuses_plain_http_off_this_computer(host):
    found = up.discover(host.url())
    assert found["format"] == "genealogy-upload" and found["version"] == 1
    with pytest.raises(up.UploadError) as err:
        up.check_url("http://example.invalid/upload")
    assert err.value.code == "insecure_url"
    up.check_url("https://example.invalid/upload")


def test_sign_in_uses_pkce_and_keeps_the_token_in_a_private_file(host, tmp_path):
    client = _client(host, tmp_path)
    assert client.signed_in()
    files = list((tmp_path / "tokens").iterdir())
    assert len(files) == 1
    if os.name == "posix":
        assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
    authorize = next(r for r in host.requests if r["path"].startswith("/authorize"))
    assert "code_challenge_method=S256" in authorize["path"]
    # A second client for the same host reuses the stored session.
    assert up.HostClient(host.url(), store_dir=tmp_path / "tokens").signed_in()


def test_a_confirmed_selection_is_put_once_with_its_digest(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    result = up.send_selection(client, draft, DATA, SHA)
    assert result == {"result": "sent", "status": "processing"}
    assert host.received[draft] == DATA
    puts = [r for r in host.requests if r["method"] == "PUT"]
    assert len(puts) == 1 and puts[0]["headers"]["content-sha256"] == SHA
    assert puts[0]["headers"]["content-type"] == "application/zip"


def test_a_lost_upload_response_is_settled_by_status_without_a_second_upload(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.drop_put_responses = 1
    result = up.send_selection(client, draft, DATA, SHA)
    assert result == {"result": "sent", "status": "processing"}
    assert len([r for r in host.requests if r["method"] == "PUT"]) == 1
    assert len(host.slots) == 1 and len(host.drafts) == 1


def test_a_draft_no_longer_awaiting_upload_is_reported_not_retried(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.drafts[draft]["status"] = "cancelled"
    result = up.send_selection(client, draft, DATA, SHA)
    assert result["result"] == "failed" and result["status"] == "cancelled"
    assert not [r for r in host.requests if r["method"] == "PUT"] and not host.slots


def test_a_used_slot_is_never_sent_again(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    client.confirm(draft, SHA, len(DATA))
    slot = client.slot(draft)
    client.put(slot, DATA, SHA)
    with pytest.raises(up.UploadError) as err:
        client.put(slot, DATA, SHA)
    assert err.value.code == "http_410"


def test_an_expired_session_asks_for_sign_in_and_nothing_is_uploaded(host, tmp_path):
    client = _client(host, tmp_path)
    host.tokens.clear()
    draft = host.create_draft()
    result = up.send_selection(client, draft, DATA, SHA)
    assert result == {"result": "failed", "reason": "sign_in_required", "status": "unknown"}
    assert not host.received


def test_errors_and_results_name_no_url_token_or_path(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.drop_put_responses = 1
    result = up.send_selection(client, draft, DATA, SHA)
    text = json.dumps(result)
    assert "http" not in text and "upload" not in text.replace('"result"', "") and str(tmp_path) not in text
    token = next(iter(host.tokens))
    assert token not in text


# review round 1 --------------------------------------------------------------------------------------------------

def test_a_redirect_is_refused_and_the_token_goes_nowhere_else(host, tmp_path):
    other = LocalHost()
    try:
        client = _client(host, tmp_path)
        draft = host.create_draft()
        host.redirect_drafts_to = other.url("/api/drafts/" + draft)
        with pytest.raises(up.UploadError) as err:
            client.status(draft)
        assert err.value.code == "redirect_refused"
        assert other.requests == []
    finally:
        other.stop()


def test_a_host_status_outside_the_contract_is_reported_as_unknown(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.status_override = "Jane Hale /home/someone/tree.ged"
    assert client.status(draft) == "unknown"


def test_an_upload_lost_before_it_arrived_gets_one_fresh_slot(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.lose_puts = 1
    assert up.send_selection(client, draft, DATA, SHA) == {"result": "sent", "status": "processing"}
    assert len(host.slots) == 2 and all(s["used"] for s in host.slots.values())
    assert host.received[draft] == DATA and len(host.drafts) == 1


def test_a_failed_draft_is_reported_as_failed_and_not_retried(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.status_override = "failed"
    assert client.status(draft) == "failed"
    host.drafts[draft]["status"] = "failed"
    result = up.send_selection(client, draft, DATA, SHA)
    assert result["result"] == "failed" and result["status"] == "failed" and not host.slots


# PR #197 review threads ------------------------------------------------------------------------------------------

def test_a_rejected_session_is_forgotten_so_the_next_call_signs_in_again(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.tokens.clear()                                   # the host revoked the session early
    with pytest.raises(up.UploadError) as err:
        client.status(draft)
    assert err.value.code == "sign_in_required"
    assert not client.signed_in()
    assert not up.HostClient(host.url(), store_dir=tmp_path / "tokens").signed_in()


def test_a_successful_upload_without_a_json_body_counts_as_sent(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.put_body = b"<?xml version='1.0'?><PostResponse/>"
    assert up.send_selection(client, draft, DATA, SHA) == {"result": "sent", "status": "processing"}
    assert len([r for r in host.requests if r["method"] == "PUT"]) == 1


def test_a_lost_slot_response_gets_one_fresh_slot_while_the_draft_awaits_upload(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.drop_slot_responses = 1
    assert up.send_selection(client, draft, DATA, SHA) == {"result": "sent", "status": "processing"}
    assert len(host.slots) == 2 and sum(s["used"] for s in host.slots.values()) == 1
    assert len([r for r in host.requests if r["method"] == "PUT"]) == 1 and len(host.drafts) == 1


def test_lost_slot_responses_stop_after_the_attempt_limit(host, tmp_path):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.drop_slot_responses = 5
    result = up.send_selection(client, draft, DATA, SHA)
    assert result == {"result": "failed", "reason": "upload_retries_exhausted", "status": "awaiting_upload"}
    assert len(host.slots) == 3 and not host.received


def test_a_2xx_upload_whose_body_breaks_off_still_counts_as_sent(host, tmp_path, monkeypatch):
    client = _client(host, tmp_path)
    draft = host.create_draft()
    host.truncate_put_body = True
    monkeypatch.setattr(up, "_safe_status", lambda client, draft_id: "unknown")   # no status to fall back on
    assert up.send_selection(client, draft, DATA, SHA) == {"result": "sent", "status": "unknown"}
    assert len([r for r in host.requests if r["method"] == "PUT"]) == 1
