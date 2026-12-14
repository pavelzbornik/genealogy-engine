"""Outbound requests: create, edit and remove them, plan what to send, and turn a draft into email links."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.parse

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.storage import CanonicalStore, append_jsonl, read_json, write_json_atomic

CLI = os.path.join(ROOT, "cli.py")


@pytest.fixture
def ws(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test"})
    directory = store.research_dir()
    write_json_atomic(os.path.join(directory, "sources.json"), {
        "ARCH": {"id": "ARCH", "name": "State Archive Testville"},
        "OFFICE": {"id": "OFFICE", "name": "Registry Office Sampleton"},
    })
    write_json_atomic(os.path.join(directory, "items.json"), {
        "Q1": {"id": "Q1", "title": "Baptism of Adam Example"},
        "Q2": {"id": "Q2", "title": "Marriage of Adam Example"},
    })
    return store


def cli(store, *args, ok=True):
    result = subprocess.run([sys.executable, "-I", "-X", "utf8", CLI, "--root", store.root, "research", *args],
                            capture_output=True, text=True, encoding="utf-8")
    assert (result.returncode == 0) == ok, result.stderr
    return json.loads(result.stdout) if ok else result.stderr


def entry(store, data, name="request"):
    path = os.path.join(store.root, name + ".json")
    write_json_atomic(path, data)
    return path


def put(store, request_id, ok=True, **fields):
    return cli(store, "request", "set", request_id, entry(store, fields), ok=ok)


def event(store, **fields):
    cli(store, "event", entry(store, fields, "event"))


def requests_file(store):
    return read_json(os.path.join(store.research_dir(), "requests.json"), {})


# --- create, edit, remove ---------------------------------------------------------------------------------------

def test_set_creates_a_request_with_channel_and_waits_on(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"], channel={"kind": "email", "address": "reading@archive.example"})
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"], channel={"kind": "data_box", "address": "abc1234"},
        waits_on=["R1"])
    saved = requests_file(ws)
    assert saved["R1"] == {"id": "R1", "source_id": "ARCH", "item_ids": ["Q1"],
                           "channel": {"kind": "email", "address": "reading@archive.example"}}
    assert saved["R2"]["waits_on"] == ["R1"]


def test_set_edits_only_the_given_fields(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"], title="Baptism extract")
    put(ws, "R1", channel={"kind": "post"})
    saved = requests_file(ws)["R1"]
    assert saved["title"] == "Baptism extract" and saved["channel"] == {"kind": "post"}


def test_set_with_null_clears_a_field(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"], channel={"kind": "post"})
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"], waits_on=["R1"])
    put(ws, "R2", waits_on=None)
    assert "waits_on" not in requests_file(ws)["R2"]


@pytest.mark.parametrize("fields", [
    {"source_id": "NOPE", "item_ids": ["Q1"]},
    {"item_ids": ["Q1"]},                                   # a new request needs a source
    {"source_id": "ARCH", "item_ids": ["NOPE"]},
    {"source_id": "ARCH", "item_ids": ["Q1"], "channel": {"kind": "pigeon"}},
    {"source_id": "ARCH", "item_ids": ["Q1"], "channel": "email"},
    {"source_id": "ARCH", "item_ids": ["Q1"], "channel": {"kind": "email", "address": "not an address"}},
    {"source_id": "ARCH", "item_ids": ["Q1"], "waits_on": ["NOPE"]},
    {"source_id": "ARCH", "item_ids": ["Q1"], "waits_on": ["R9"]},   # itself
    {"source_id": "ARCH", "item_ids": ["Q1"], "waits_on": "R1"},
    {"source_id": "ARCH", "item_ids": ["Q1"], "id": "OTHER"},
    {"source_id": "ARCH", "item_ids": ["Q1"], "status": "odeslano"},  # status comes from events
])
def test_set_rejects_bad_fields(ws, fields):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R9", ok=False, **fields)
    assert set(requests_file(ws)) == {"R1"}


def test_set_rejects_a_waits_on_cycle(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"], waits_on=["R1"])
    assert "cycle" in put(ws, "R1", ok=False, waits_on=["R2"])


def test_set_rejects_dropping_an_item_an_event_already_uses(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1", "Q2"])
    event(ws, kind="koncept", item_ids=["Q2"], request_id="R1", date="2026-01-01")
    put(ws, "R1", ok=False, item_ids=["Q1"])


def test_remove_an_unused_request(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    cli(ws, "request", "remove", "R1")
    assert requests_file(ws) == {}


def test_remove_refuses_a_request_with_events_or_dependants(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R2", source_id="OFFICE", item_ids=["Q2"], waits_on=["R1"])
    assert "R2" in cli(ws, "request", "remove", "R1", ok=False)
    event(ws, kind="koncept", item_ids=["Q2"], request_id="R2", date="2026-01-01")
    assert "konec_zadosti" in cli(ws, "request", "remove", "R2", ok=False)
    assert set(requests_file(ws)) == {"R1", "R2"}


def test_a_cancelled_event_still_holds_its_request_and_items(ws):
    """A cancelled event can be restored with `research fix`, so its request and items must stay."""
    put(ws, "R1", source_id="ARCH", item_ids=["Q1", "Q2"])
    event(ws, kind="koncept", item_ids=["Q2"], request_id="R1", date="2026-01-01")
    rows = [json.loads(line) for line in open(os.path.join(ws.research_dir(), "events.jsonl"), encoding="utf-8")]
    cli(ws, "fix", rows[0]["id"], entry(ws, {"cancel": True}, "cancel"))
    cli(ws, "request", "remove", "R1", ok=False)
    put(ws, "R1", ok=False, item_ids=["Q1"])


def test_remove_unknown_request_fails(ws):
    cli(ws, "request", "remove", "NOPE", ok=False)


def test_requests_written_by_hand_keep_working(ws):
    """Older workspaces have requests.json rows with only id and source_id."""
    write_json_atomic(os.path.join(ws.research_dir(), "requests.json"), {"OLD": {"id": "OLD", "source_id": "ARCH"}})
    status = cli(ws, "status", "--today", "2026-02-01")
    assert status["request_plan"]["send_now"] == ["OLD"]


# --- plan and warnings ------------------------------------------------------------------------------------------

def test_status_groups_requests_by_what_to_do_next(ws):
    put(ws, "DRAFT", source_id="OFFICE", item_ids=["Q1"])
    put(ws, "SENT", source_id="ARCH", item_ids=["Q1"])
    put(ws, "BLOCKED", source_id="ARCH", item_ids=["Q2"], waits_on=["SENT"])
    put(ws, "REPLIED", source_id="OFFICE", item_ids=["Q2"])
    put(ws, "DONE", source_id="OFFICE", item_ids=["Q1"])
    put(ws, "AFTER_DONE", source_id="OFFICE", item_ids=["Q1"], waits_on=["DONE"])
    event(ws, kind="koncept", item_ids=["Q1"], request_id="DRAFT", date="2026-01-01")
    event(ws, kind="odeslani", item_ids=["Q1"], request_id="SENT", date="2026-01-02")
    event(ws, kind="odeslani", item_ids=["Q2"], request_id="REPLIED", date="2026-01-02")
    event(ws, kind="odpoved", item_ids=["Q2"], request_id="REPLIED", date="2026-01-20")
    event(ws, kind="odeslani", item_ids=["Q1"], request_id="DONE", date="2026-01-02")
    event(ws, kind="konec_zadosti", item_ids=["Q1"], request_id="DONE", result="vyrizeno", date="2026-01-25")
    status = cli(ws, "status", "--today", "2026-01-30")
    assert status["request_plan"] == {"send_now": ["AFTER_DONE", "DRAFT"], "blocked": ["BLOCKED"], "sent": ["SENT"],
                                      "replied": ["REPLIED"], "closed": ["DONE"], "unclear": []}
    assert status["requests"]["BLOCKED"]["blocked_by"] == ["SENT"]
    assert status["requests"]["AFTER_DONE"]["blocked_by"] == []


def test_a_migrated_free_text_status_is_unclear_not_ready(ws):
    """migrate_v1 copies the old free-text state into requests.json; the plan must not guess from it."""
    write_json_atomic(os.path.join(ws.research_dir(), "requests.json"), {
        "M1": {"id": "M1", "source_id": "ARCH", "status": "sent, waiting for a reply"},
        "M2": {"id": "M2", "source_id": "OFFICE", "status": "odeslano"},
    })
    plan = cli(ws, "status")["request_plan"]
    assert plan["unclear"] == ["M1"] and plan["sent"] == ["M2"] and plan["send_now"] == []


def test_a_reply_unblocks_the_requests_that_wait_on_it(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"], waits_on=["R1"])
    event(ws, kind="odeslani", item_ids=["Q1"], request_id="R1", date="2026-01-02")
    assert cli(ws, "status", "--today", "2026-01-03")["request_plan"]["blocked"] == ["R2"]
    event(ws, kind="odpoved", item_ids=["Q1"], request_id="R1", date="2026-01-10")
    assert cli(ws, "status", "--today", "2026-01-11")["request_plan"]["send_now"] == ["R2"]


def test_two_open_requests_to_one_source_need_a_link(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"])
    put(ws, "R3", source_id="OFFICE", item_ids=["Q2"])
    warnings = cli(ws, "status")["request_warnings"]
    assert len(warnings) == 1 and "R1" in warnings[0] and "R2" in warnings[0] and "ARCH" in warnings[0]
    put(ws, "R2", waits_on=["R1"])
    assert cli(ws, "status")["request_warnings"] == []


def test_a_closed_request_does_not_count_as_open(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"])
    event(ws, kind="konec_zadosti", item_ids=["Q1"], request_id="R1", result="zruseno", date="2026-01-02")
    assert cli(ws, "status")["request_warnings"] == []


def test_handoff_lists_ready_requests_and_warnings(ws):
    from engine.core.db import connect_db, default_db_path
    from engine.core.reports import format_handoff, handoff_report
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"])
    put(ws, "R2", source_id="ARCH", item_ids=["Q2"])
    con = connect_db(default_db_path(ws.root), read_only=True)
    try:
        report = handoff_report(con, ws.root, today="2026-02-01")
    finally:
        con.close()
    assert [r["id"] for r in report["ready_requests"]] == ["R1", "R2"]
    text = format_handoff(report)
    assert "## Requests ready to send" in text and "- R1 to ARCH" in text
    assert "R1 and R2" in text


# --- mailto ---------------------------------------------------------------------------------------------------

DRAFT = (
    "To: reading@archive.example, copies@archive.example\n"
    "Cc: me@home.example\n"
    "Subject: Baptism of Adam Example, Testville 1850\n"
    "\n"
    "Dear Sir or Madam,\n"
    "\n"
    "I ask for a copy of the entry.\n"
    "To: this line is part of the letter\n"
)


def draft(store, text=DRAFT, name="letter.md"):
    path = os.path.join(store.root, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def decode_mailto(url):
    head, _, query = url.partition("?")
    params = urllib.parse.parse_qs(query, keep_blank_values=True)
    return urllib.parse.unquote(head[len("mailto:"):]), {k: v[0] for k, v in params.items()}


def test_mailto_link_carries_recipients_subject_and_body(ws):
    res = cli(ws, "mailto", draft(ws))
    link = res["links"][0]
    assert link["kind"] == "mailto" and link["length"] == len(link["url"]) and not link.get("warning")
    to, params = decode_mailto(link["url"])
    assert to == "reading@archive.example,copies@archive.example"
    assert params["cc"] == "me@home.example"
    assert params["subject"] == "Baptism of Adam Example, Testville 1850"
    assert params["body"] == ("Dear Sir or Madam,\r\n\r\nI ask for a copy of the entry.\r\n"
                              "To: this line is part of the letter")
    assert "%0D%0A" in link["url"] and "+" not in link["url"]


def test_mailto_web_links(ws):
    res = cli(ws, "mailto", draft(ws), "--gmail", "--outlook")
    links = {link["kind"]: link["url"] for link in res["links"]}
    gmail = urllib.parse.urlsplit(links["gmail"])
    assert gmail.netloc == "mail.google.com"
    q = {k: v[0] for k, v in urllib.parse.parse_qs(gmail.query).items()}
    assert q["view"] == "cm" and q["su"].startswith("Baptism") and q["to"].startswith("reading@")
    outlook = urllib.parse.urlsplit(links["outlook"])
    q = {k: v[0] for k, v in urllib.parse.parse_qs(outlook.query).items()}
    assert outlook.netloc == "outlook.office.com" and q["subject"].startswith("Baptism") and q["cc"] == "me@home.example"


def test_mailto_warns_when_the_link_is_long(ws):
    res = cli(ws, "mailto", draft(ws, DRAFT + "x" * 2000))
    assert "1800" in res["links"][0]["warning"]


def test_mailto_takes_the_recipient_from_the_request_channel(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"], channel={"kind": "email", "address": "reading@archive.example"})
    res = cli(ws, "mailto", draft(ws, "Subject: Baptism\n\nText\n"), "--request", "R1")
    assert decode_mailto(res["links"][0]["url"])[0] == "reading@archive.example"


def test_mailto_refuses_a_request_without_an_email_channel(ws):
    put(ws, "R1", source_id="ARCH", item_ids=["Q1"], channel={"kind": "data_box", "address": "abc1234"})
    assert "data_box" in cli(ws, "mailto", draft(ws, "Subject: Baptism\n\nText\n"), "--request", "R1", ok=False)


@pytest.mark.parametrize("text", ["Subject: no recipient\n\nText\n", "To: a@archive.example\n\nText\n",
                                  "To: a@archive.example\nFrom: x\nSubject: s\n\nText\n"])
def test_mailto_rejects_incomplete_or_unknown_headers(ws, text):
    cli(ws, "mailto", draft(ws, text), ok=False)


def test_mailto_reads_a_bom_and_crlf_draft(ws):
    path = os.path.join(ws.root, "win.md")
    with open(path, "wb") as fh:
        fh.write(b"\xef\xbb\xbfTo: a@archive.example\r\nSubject: S\r\n\r\nLine 1\r\nLine 2\r\n")
    to, params = decode_mailto(cli(ws, "mailto", path)["links"][0]["url"])
    assert to == "a@archive.example" and params["subject"] == "S" and params["body"] == "Line 1\r\nLine 2"
