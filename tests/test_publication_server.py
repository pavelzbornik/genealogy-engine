"""The private local proof page (spec: The local route). Invented data; the server listens on 127.0.0.1 only."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.core.publication_server import start_proof_server  # noqa: E402
from measure_once import measured_once  # noqa: E402,F401
from test_publication_flow import _answer_all, _proof, renderer  # noqa: E402,F401


@pytest.fixture
def served(tmp_path, renderer):
    out, report = _proof(tmp_path)
    server = start_proof_server(out)
    yield out, report, server
    server.stop()


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def _post(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_the_page_listens_on_localhost_with_a_token(served):
    out, report, server = served
    assert server.url.startswith("http://127.0.0.1:") and "?t=" in server.url
    status, kind, body = _get(server.url)
    assert status == 200 and "text/html" in kind
    page = body.decode()
    assert "Private proof, only on this computer" in page
    assert "Approve edition" in page and "Free PDF" in page


def test_without_the_token_nothing_is_served(served):
    _, _, server = served
    base = server.url.split("?")[0]
    for path in ("", "file/proof/book-interior.pdf"):
        with pytest.raises(urllib.error.HTTPError) as err:
            _get(base + path)
        assert err.value.code == 403


def test_the_page_offers_each_open_decision_with_its_allowed_answers(served):
    out, report, server = served
    page = _get(server.url)[2].decode()
    restricted = next(d for d in report["decisions"] if d["kind"] == "restricted_confirm")
    assert restricted["message"] in page and 'value="keep_hidden"' in page
    assert 'value="show"' not in page


def test_approving_with_open_decisions_is_refused(served):
    out, report, server = served
    status, _ = _post(server.endpoint("approve"), {})
    assert status == 409 and not (out / "approval.json").exists()


def test_answers_then_approval_through_the_page(served):
    out, report, server = served
    for d in report["decisions"]:
        if d["blocking"]:
            choice = {"restricted_confirm": "keep_hidden", "owner_review": "reviewed",
                      "privacy_warning": "acknowledged"}[d["kind"]]
            status, _ = _post(server.endpoint("answer"), {"decision": d["id"], "choice": choice})
            assert status in (200, 303)
    status, body = _post(server.endpoint("approve"), {})
    assert status in (200, 303)
    assert json.loads((out / "approval.json").read_text(encoding="utf-8"))["edition_version"] == 1
    assert "Approved on this device. Nothing uploaded." in _get(server.url)[2].decode()


def test_an_answer_whose_book_could_not_be_built_says_so(served, monkeypatch):
    from engine.core import publication_server
    refused = {"verdict": "refused", "decisions": [], "refusals": [{"message": "The chosen file does not exist."}]}
    monkeypatch.setattr(publication_server, "answer", lambda *args: refused)
    status, body = _post(served[2].endpoint("answer"), {"decision": "x", "choice": "y"})
    assert (status, body) == (409, b"The chosen file does not exist.")


def test_only_proof_pdfs_are_served(served):
    out, _, server = served
    status, kind, body = _get(server.endpoint("file/proof/shared/book-interior.pdf"))
    assert status == 200 and kind == "application/pdf" and body.startswith(b"%PDF")
    for path in ("file/publish.json", "file/work/book-interior.html", "file/../../etc/passwd",
                 "file/proof/report.json"):
        with pytest.raises(urllib.error.HTTPError) as err:
            _get(server.endpoint(path))
        assert err.value.code == 404
