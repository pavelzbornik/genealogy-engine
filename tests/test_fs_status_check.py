"""The FamilySearch status check (engine/skills/genealogy-fs/fs-status-check.js) in a fake window."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.skills_sync import sync_skills  # noqa: E402

SKILL = ROOT / "engine" / "skills" / "genealogy-fs"
SCRIPT = SKILL / "fs-status-check.js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

FAKE_WINDOW = r"""
const vm = require('node:vm');
const source = require('node:fs').readFileSync(process.argv[1], 'utf8');
const SITE = 'https://www.familysearch.org';
const IMAGE = '/records/images/orchestration/';
function makePage({ path = '/ark:/61903/3:1:TEST-AAAA?i=1&token=secret', nav = 200, support = true } = {}) {
  let now = 100, size = 250, list = [], full = [];
  const navigation = { name: SITE + path, responseStatus: nav };
  if (!support) delete navigation.responseStatus;
  const performance = {
    now: () => now,
    setResourceTimingBufferSize: (n) => { size = n; },
    clearResourceTimings: () => { list = []; },
    addEventListener: (type, fn) => { if (type === 'resourcetimingbufferfull') full.push(fn); },
    // Like the browser: an entry is added when its request ends, and the list is sorted by when it began.
    getEntriesByType: (type) => (type === 'navigation' ? [navigation] : [...list].sort((a, b) => a.startTime - b.startTime)),
  };
  const window = { performance, URL, URLSearchParams, setTimeout, document: { body: { innerText: 'Image viewer' } } };
  window.window = window;
  window.location = new URL(SITE + path);
  vm.createContext(window);
  const page = {
    window,
    tick: (ms) => { now += ms; },
    add(url, status = 200, began = null) {
      now += 1;
      if (list.length >= size) { full.forEach((fn) => fn()); return; }
      const entry = { name: url.startsWith('http') ? url : SITE + url, startTime: began ?? now };
      if (support) entry.responseStatus = status;
      list.push(entry);
    },
    fill(n, url = 'https://assets.example.org/a.js', status = 200) { for (let i = 0; i < n; i++) page.add(url, status); },
    load: () => vm.runInContext(source, window),
    go: (to) => { window.location = new URL(SITE + to); },
    crumbs: (items) => {
      window.__SENTRY__ = { '9.0.0': { defaultIsolationScope: { _breadcrumbs: items.map((data) => ({ data })) } } };
    },
    check: (request = IMAGE) => window.fsStatus.check({ request, waitMs: 0 }),
  };
  return page;
}
(async () => {
  const result = await (async () => { __CASE__ })();
  console.log(JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def run(case: str):
    res = subprocess.run(
        ["node", "-e", FAKE_WINDOW.replace("__CASE__", case), str(SCRIPT)],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


GOOD = "const p = makePage(); p.load(); p.fill(20); p.add(IMAGE + 'x');"


@needs_node
def test_a_page_with_its_own_request_at_200_is_ok():
    out = run(GOOD + "return p.check();")
    assert out["verdict"] == "ok"
    assert out["reasons"] == []
    assert out["sentry"] is False  # no Sentry on the page is no obstacle


@needs_node
def test_requests_sent_before_the_file_was_loaded_count():
    assert run("const p = makePage(); p.add(IMAGE); p.fill(100); p.load(); return p.check();")["verdict"] == "ok"


@needs_node
def test_a_503_as_entry_300_is_refused():
    out = run("const p = makePage(); p.load(); p.add(IMAGE); p.fill(298);"
              "p.add('/records/images/orchestration/?access_token=secret', 503); p.fill(5); return p.check();")
    assert out["verdict"] == "refused"
    assert out["refusals"] == [
        {"status": 503, "url": "https://www.familysearch.org/records/images/orchestration/", "seen": "request"}
    ]


@needs_node
@pytest.mark.parametrize("status", [403, 429, 503])
def test_a_refused_page_or_other_host_is_refused(status: int):
    out = run("const p = makePage({ nav: %d }); p.load(); return p.check();" % status)
    assert (out["verdict"], out["refusals"][0]["status"], out["refusals"][0]["seen"]) == ("refused", status, "page")
    out = run(GOOD + "p.add('https://images.example.org/tile', %d); return p.check();" % status)
    assert out["verdict"] == "refused"


@needs_node
def test_a_sentry_breadcrumb_with_an_error_is_refused():
    out = run(GOOD + "p.crumbs([{ status_code: 200, url: '/a' }, { status_code: 429, url: '/service/tree?sid=secret' }]);"
              "return p.check();")
    assert out["verdict"] == "refused"
    assert out["refusals"] == [{"status": 429, "url": "https://www.familysearch.org/service/tree", "seen": "sentry"}]
    ok = run(GOOD + "p.crumbs([{ status_code: 200, url: '/a' }]); return p.check();")
    assert (ok["verdict"], ok["sentry"]) == ("ok", True)


@needs_node
def test_a_refusal_wins_over_an_unknown():
    out = run("const p = makePage(); p.fill(250); p.load(); p.add('/x', 429); return p.check();")
    assert out["verdict"] == "refused"
    assert "prepared-late" in out["reasons"]


UNKNOWN = {
    "own-request-missing": "const p = makePage(); p.load(); p.fill(20); return p.check();",
    "own-request-not-200": "const p = makePage(); p.load(); p.add(IMAGE, 204); return p.check();",
    "status-0-on-site": GOOD + "p.add('/service/tree', 0); return p.check();",
    "no-request-named": GOOD + "return window_check(p);",
    "page-status-unknown": "const p = makePage({ nav: 0 }); p.load(); p.add(IMAGE); return p.check();",
    # The browser's default list was full before the file ran, so entries may be gone already.
    "prepared-late": "const p = makePage(); p.add(IMAGE); p.fill(260); p.load(); return p.check();",
    "list-full": "const p = makePage(); p.window.performance.setResourceTimingBufferSize = () => {};"
                 "p.load(); p.add(IMAGE); p.fill(260); return p.check();",
    "list-cleared": "const p = makePage(); p.fill(5); p.load(); p.window.performance.clearResourceTimings();"
                    "p.add(IMAGE); p.fill(20); return p.check();",
    # The page kept its own reference to the clearing function before the file ran.
    " list-cleared": "const p = makePage(); p.fill(5); const clear = p.window.performance.clearResourceTimings;"
                     "p.load(); p.add('/x', 503); clear(); p.add(IMAGE); return p.check();",
    # Nothing was listed yet when the file ran.
    "list-cleared ": "const p = makePage(); p.load(); p.add('/x', 503); p.window.performance.clearResourceTimings();"
                     "p.add(IMAGE); return p.check();",
    "block-text": GOOD + "p.window.document.body.innerText = 'Too many requests'; return p.check();",
    "page-text-unreadable": GOOD + "p.window.document.body = null; return p.check();",
    "sentry-unreadable": GOOD + "p.crumbs([{ status_code: 'n/a', url: '/a' }]); return p.check();",
    # A Sentry whose breadcrumbs are kept somewhere this file doesn't know.
    "sentry-unreadable ": GOOD + "p.window.__SENTRY__ = { hub: { scopes: [] } }; return p.check();",
    "page-changed": GOOD + "p.go('/ark:/61903/3:1:TEST-BBBB?i=2'); return p.check();",
}


@needs_node
@pytest.mark.parametrize("reason", sorted(UNKNOWN))
def test_what_is_not_proven_is_unknown(reason: str):
    case = "const window_check = (p) => p.window.fsStatus.check({ waitMs: 0 });" + UNKNOWN[reason]
    out = run(case)
    assert (out["verdict"], out["reasons"]) == ("unknown", [reason.strip()])


LATE = "const p = makePage(); p.add('/first.css'); p.fill(4); p.load();"


@needs_node
def test_requests_that_began_earlier_and_ended_later_are_no_cleared_list():
    out = run(LATE + "for (let i = 0; i < 5; i++) p.add('/late.css', 200, 50 + i); p.add(IMAGE); return p.check();")
    assert (out["verdict"], out["reasons"]) == ("ok", [])


@needs_node
@pytest.mark.parametrize("clear", ["p.window.performance.clearResourceTimings()", "clear()"])
@pytest.mark.parametrize("refill", ["", "p.add('/first.css');", "p.add('/first.css'); p.add('/late.css', 200, 50);"])
def test_a_cleared_list_is_noticed_also_when_it_fills_up_again(clear: str, refill: str):
    # clear() stands for a page that kept its own reference to the function from before the file ran.
    out = run("const p = makePage(); const clear = p.window.performance.clearResourceTimings; p.add('/first.css');"
              "p.fill(4); p.load(); p.add('/x', 503); %s; %s p.add(IMAGE); return p.check();" % (clear, refill))
    assert (out["verdict"], out["reasons"]) == ("unknown", ["list-cleared"])


@needs_node
def test_an_empty_list_when_the_file_runs():
    start = "const p = makePage(); p.load(); p.add('/late.css', 200, 50); p.add(IMAGE);"
    assert run(start + "return p.check();")["verdict"] == "ok"
    assert run(start + "p.window.performance.clearResourceTimings(); p.add(IMAGE); return p.check();"
               )["reasons"] == ["list-cleared"]


@needs_node
def test_a_browser_without_response_status_is_unknown():
    out = run("const p = makePage({ support: false }); p.load(); p.add(IMAGE); return p.check();")
    assert out["verdict"] == "unknown"
    assert {"page-status-unknown", "status-0-on-site"} <= set(out["reasons"])


@needs_node
@pytest.mark.parametrize("request_js", ["''", "'/'", "'records'", "[]", "['/a', '']", "'/a?b=1'", "7", "null"])
def test_a_request_name_that_proves_nothing_is_unknown(request_js: str):
    out = run(GOOD + "return p.check(%s);" % request_js)
    assert (out["verdict"], out["reasons"]) == ("unknown", ["no-request-named"])


@needs_node
def test_status_0_on_other_hosts_is_counted_but_does_not_block():
    out = run(GOOD + "p.fill(126, 'https://images.example.org/tile', 0); return p.check();")
    assert (out["verdict"], out["otherHostsZero"]) == ("ok", 126)


@needs_node
def test_the_own_request_counts_only_on_the_site_and_in_the_path():
    for url in ("https://other.example.org/records/images/orchestration/", "/log?u=/records/images/orchestration/",
                "/log/records/images/orchestration/"):
        out = run("const p = makePage(); p.load(); p.add(%s); return p.check();" % json.dumps(url))
        assert out["reasons"] == ["own-request-missing"], url


@needs_node
def test_a_named_request_matches_whole_path_parts():
    case = "const p = makePage(); p.load(); p.add('%s'); return p.check('/service/one');"
    assert run(case % "/service/one-extra")["reasons"] == ["own-request-missing"]
    for path in ("/service/one", "/service/one/", "/service/one/5?x=1"):
        assert run(case % path)["verdict"] == "ok", path


@needs_node
def test_every_named_request_must_be_there():
    case = "const p = makePage({ path: '/some/page' }); p.load(); p.add('/service/one'); %s return p.check(['/service/one', '/service/two']);"
    assert run(case % "")["reasons"] == ["own-request-missing"]
    assert run(case % "p.add('/service/two');")["verdict"] == "ok"


@needs_node
def test_an_earlier_image_does_not_vouch_for_the_next_one():
    move = GOOD + "await p.check(); p.tick(50); p.window.fsStatus.prepare(); p.tick(50); p.go('/ark:/61903/3:1:TEST-BBBB?i=2');"
    assert run(move + "return p.check();")["reasons"] == ["own-request-missing"]
    assert run(move + "p.add(IMAGE); return p.check();")["verdict"] == "ok"
    # Without a new prepare() the check can't tell the two images apart.
    assert run(GOOD + "await p.check(); p.go('/ark:/61903/3:1:TEST-BBBB?i=2'); p.add(IMAGE); return p.check();"
               )["reasons"] == ["page-changed"]
    # After a prepared move was checked, a second move needs its own prepare().
    assert run(move + "p.add(IMAGE); await p.check(); p.go('/ark:/61903/3:1:TEST-CCCC?i=3'); return p.check();"
               )["reasons"] == ["page-changed"]


@needs_node
def test_the_same_page_can_be_checked_twice():
    assert run(GOOD + "await p.check(); return p.check();")["verdict"] == "ok"


@needs_node
def test_loading_the_file_twice_keeps_what_the_first_load_saw():
    # 260 entries are no late prepare when the first load already enlarged the list.
    out = run("const p = makePage(); p.load(); p.add(IMAGE); p.fill(260); p.load(); return p.check();")
    assert out["reasons"] == ["own-request-missing"]  # the second load starts a new image
    out = run("const p = makePage(); p.fill(250); p.load(); p.load(); p.add(IMAGE); return p.check();")
    assert out["reasons"] == ["prepared-late"]


@needs_node
def test_a_refusal_while_the_check_waits_is_seen():
    out = run(GOOD + "const c = p.window.fsStatus.check({ request: IMAGE, waitMs: 30 }); p.add('/x', 503); return c;")
    assert out["verdict"] == "refused"


@needs_node
def test_the_result_holds_no_query_token_page_text_or_person():
    out = run("const p = makePage({ path: '/tree/person/details/ABCD-123?token=secret', nav: 403 }); p.load();"
              "p.window.document.body.innerText = 'Jana Testova, too many requests';"
              "p.add('/service/tree/ABCD-123/Jana%20Testova/eyJhbGciOi.J9?sessionId=secret#frag', 403);"
              "p.add('/service/persons/jana-testova/abcdefghijklmnop', 403);"
              "p.add('https://user:secret@www.familysearch.org/x', 403);"
              "p.crumbs([{ status_code: 403, url: '/service/persons/ABCD-123?cookie=secret' }]);"
              "return [p.load(), await p.check('/service/persons')];")
    text = json.dumps(out)
    for leak in ("secret", "ABCD", "Jana", "Testova", "jana", "testova", "abcdef", "eyJ", "frag", "user:", "?"):
        assert leak not in text, leak
    assert "https://www.familysearch.org/service/tree/*/*/*" in text


def test_the_check_and_its_note_reach_the_workspace(tmp_path: Path):
    sync_skills(str(tmp_path), adapters=["global"])
    synced = tmp_path / ".agents" / "skills" / "genealogy-fs"
    for name in ("fs-status-check.js", "status-check.md"):
        assert (synced / name).read_bytes() == (SKILL / name).read_bytes()
        assert f"skills/genealogy-fs/{name}" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "`status-check.md`" in (synced / "SKILL.md").read_text(encoding="utf-8")


@needs_node
def test_sentry_v7_hub_breadcrumbs_are_readable_and_catch_refusals():
    v7 = (
        "p.window.__SENTRY__ = { extensions: [], hub: { _version: 7.12,"
        " _isolationScope: { _breadcrumbs: [{ data: { status_code: 200, url: '/service/tree/tree-data/v8/person/ABCD-123/summary' } }] },"
        " _stack: [{ scope: { _breadcrumbs: [{ data: { status_code: %d, url: '/service/tree/tree-data/v8/person/ABCD-123/summary?token=secret' } }] } }] } };"
    )
    ok = run(GOOD + (v7 % 200) + "return p.check();")
    assert (ok["verdict"], ok["reasons"], ok["sentry"]) == ("ok", [], True)
    bad = run(GOOD + (v7 % 429) + "return p.check();")
    assert bad["verdict"] == "refused"
    assert bad["refusals"][0]["status"] == 429
    assert "ABCD" not in json.dumps(bad) and "secret" not in json.dumps(bad)


@needs_node
def test_profile_page_preset_allows_optional_portrait_404_and_match_204():
    case = (
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 200);"
        "p.add('/service/tree/tree-data/r9/family-members/person/ABCD-123', 200);"
        "p.add('/service/tree/tree-data/match/persons/ABCD-123', 204);"
        "p.add('/service/memories/tps/persons/ABCD-123/portrait', 404);"
        "p.add('/service/external/hints/myheritage/persons/ABCD-123/hints', 404);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    )
    out = run(case)
    assert out["verdict"] == "ok"
    assert out["reasons"] == []
    assert out["optional404"] == 2


@needs_node
@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_optional_endpoint_refusal_still_triggers_refused(status: int):
    case = (
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 200);"
        "p.add('/service/memories/tps/persons/ABCD-123/portrait', %d);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    ) % status
    out = run(case)
    assert out["verdict"] == "refused"
    assert out["refusals"][0]["status"] == status


@needs_node
@pytest.mark.parametrize("status", [404, 410])
def test_missing_or_gone_profile_is_unknown_not_refused(status: int):
    case = (
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', %d);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    ) % status
    out = run(case)
    assert out["verdict"] == "unknown"
    assert "own-request-not-found" in out["reasons"]
    assert out["refusals"] == []
    assert out["notFound"][0]["status"] == status
    assert "ABCD" not in json.dumps(out)


@needs_node
def test_unexpected_404_is_unknown_not_refused():
    case = (
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 200);"
        "p.add('/service/other/unexpected', 404);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    )
    out = run(case)
    assert out["verdict"] == "unknown"
    assert "unexpected-404" in out["reasons"]
    assert out["refusals"] == []
    assert out["notFound"][0]["status"] == 404
    # A 404 under the named request path itself is reported as own-request-not-found even alongside a 200 sibling.
    own_404 = run(
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/card', 200);"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 404);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    )
    assert own_404["verdict"] == "unknown"
    assert "own-request-not-found" in own_404["reasons"]


@needs_node
def test_sign_in_redirect_reports_signed_out_unless_refused():
    signin_base = (
        "const p = makePage();"
        "p.window.location = new URL('https://ident.familysearch.org/en/identity/login/?state=https://www.familysearch.org/en/tree/person/details/ABCD-123');"
        "p.window.performance.getEntriesByType = (t) => t === 'navigation' ? [{ name: p.window.location.href, responseStatus: 200 }] : [];"
        "p.load();"
    )
    out = run(signin_base + "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });")
    assert out["verdict"] == "signed_out"
    assert "signed-out" in out["reasons"]
    blocked = run(signin_base + "p.window.document.body.innerText = 'Too many requests'; return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });")
    assert blocked["verdict"] == "unknown"
    assert "block-text" in blocked["reasons"]
    refused = run(
        signin_base
        + "p.window.performance.getEntriesByType = (t) => t === 'navigation' ? [{ name: p.window.location.href, responseStatus: 429 }] : [];"
        + "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    )
    assert refused["verdict"] == "refused"


@needs_node
def test_image_preset_matches_orchestration_request():
    out = run(GOOD + "return p.window.fsStatus.check({ page: 'image', waitMs: 0 });")
    assert out["verdict"] == "ok"


@needs_node
def test_broad_prefix_with_200_and_sibling_204_is_ok():
    case = (
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 200);"
        "p.add('/service/tree/tree-data/match/persons/ABCD-123', 204);"
        "return p.window.fsStatus.check({ request: '/service/tree/', waitMs: 0 });"
    )
    out = run(case)
    assert out["verdict"] == "ok"


@needs_node
def test_sentry_404_distinguishes_optional_from_unexpected():
    ok = run(
        GOOD
        + "p.crumbs([{ status_code: 404, url: '/service/memories/tps/persons/ABCD-123/portrait' }]);"
        + "return p.check();"
    )
    assert (ok["verdict"], ok["optional404"]) == ("ok", 1)
    unk = run(
        GOOD
        + "p.crumbs([{ status_code: 404, url: '/service/tree/tree-data/v8/person/ABCD-123/summary' }]);"
        + "return p.check();"
    )
    assert unk["verdict"] == "unknown"
    assert "unexpected-404" in unk["reasons"]
    assert unk["notFound"][0]["seen"] == "sentry"
    assert "ABCD" not in json.dumps(unk)


@needs_node
def test_profile_preset_requires_the_requested_person_id():
    other_only = run(
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ZZZZ-999/card', 200);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    )
    assert (other_only["verdict"], other_only["reasons"]) == ("unknown", ["own-request-missing"])
    non_profile = run(
        "const p = makePage({ path: '/en/tree/pedigree' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 200);"
        "return p.window.fsStatus.check({ page: 'profile', waitMs: 0 });"
    )
    assert (non_profile["verdict"], non_profile["reasons"]) == ("unknown", ["no-request-named"])


@needs_node
def test_broad_service_prefix_ignores_optional_portrait_404():
    out = run(
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/tree/tree-data/v8/person/ABCD-123/summary', 200);"
        "p.add('/service/memories/tps/persons/ABCD-123/portrait', 404);"
        "return p.window.fsStatus.check({ request: '/service/', waitMs: 0 });"
    )
    assert (out["verdict"], out["reasons"], out["optional404"]) == ("ok", [], 1)
    only_opt = run(
        "const p = makePage({ path: '/en/tree/person/details/ABCD-123' }); p.load();"
        "p.add('/service/memories/tps/persons/ABCD-123/portrait', 404);"
        "return p.window.fsStatus.check({ request: '/service/', waitMs: 0 });"
    )
    assert (only_opt["verdict"], only_opt["reasons"]) == ("unknown", ["own-request-missing"])

