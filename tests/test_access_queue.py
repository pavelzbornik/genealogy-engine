"""Tests for the shared FIFO ticket queue (engine.adapters.common.access)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def isolated_brake(tmp_path, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    return tmp_path


def test_take_go_then_wait_then_go_after_done_and_pause(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    r1 = access.take("ad38", count=20, owner="thread-a", now=t)
    assert isinstance(r1, access.Grant)
    assert r1.source == "ad38"
    assert r1.count == 20
    assert r1.expires_at == pytest.approx(t + 900)

    r2 = access.take("ad38", count=10, owner="thread-b", now=t + 10)
    assert isinstance(r2, access.Waiting)
    assert r2.position == 1
    assert r2.estimated_at >= t + 900 + 600

    # Done on r1 at t+60 starts the 600s pause
    access.done(r1.ticket, now=t + 60)

    # Poll during pause -> still waiting, does not enqueue a second time
    r2_poll = access.take("ad38", count=10, owner="thread-b", ticket=r2.ticket, now=t + 300)
    assert isinstance(r2_poll, access.Waiting)
    assert r2_poll.ticket == r2.ticket
    assert r2_poll.position == 1

    # Poll after pause (t+60+600 = t+660) -> granted
    r2_go = access.take("ad38", count=10, owner="thread-b", ticket=r2.ticket, now=t + 660)
    assert isinstance(r2_go, access.Grant)
    assert r2_go.ticket == r2.ticket


def test_fifo_three_tickets_no_overtaking(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g1 = access.take("ad38", count=10, owner="a", now=t)
    assert isinstance(g1, access.Grant)
    w2 = access.take("ad38", count=10, owner="b", now=t + 5)
    w3 = access.take("ad38", count=10, owner="c", now=t + 10)
    assert isinstance(w2, access.Waiting) and w2.position == 1
    assert isinstance(w3, access.Waiting) and w3.position == 2

    access.done(g1.ticket, now=t + 20)

    # Both poll during the 600s pause to stay alive
    assert isinstance(access.take("ad38", count=10, owner="b", ticket=w2.ticket, now=t + 300), access.Waiting)
    assert isinstance(access.take("ad38", count=10, owner="c", ticket=w3.ticket, now=t + 305), access.Waiting)

    # c polls first after pause — must NOT overtake b
    c_poll = access.take("ad38", count=10, owner="c", ticket=w3.ticket, now=t + 620)
    assert isinstance(c_poll, access.Waiting)
    assert c_poll.position == 2

    # b polls -> gets granted
    b_go = access.take("ad38", count=10, owner="b", ticket=w2.ticket, now=t + 625)
    assert isinstance(b_go, access.Grant)


def test_hourly_budget_enforced_for_ad38_and_familysearch(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g1 = access.take("ad38", count=20, owner="a", now=t)
    access.done(g1.ticket, now=t + 10)

    # 20 used, 10 left in the hour -> 15 must wait until t+3600
    w = access.take("ad38", count=15, owner="b", now=t + 610)
    assert isinstance(w, access.Waiting)
    assert w.estimated_at >= t + 3600

    # At t+3601, old items expired -> granted
    # Keep ticket alive with an intermediate poll before 600s timeout
    for step in range(1, 7):
        res = access.take("ad38", count=15, owner="b", ticket=w.ticket, now=t + 610 + step * 500)
        if step < 6:
            assert isinstance(res, access.Waiting)
        else:
            assert isinstance(res, access.Grant)


def test_lease_expiry_and_waiting_timeout(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g1 = access.take("ad38", count=10, owner="a", now=t)
    w2 = access.take("ad38", count=10, owner="b", now=t + 5)
    assert isinstance(g1, access.Grant)
    assert isinstance(w2, access.Waiting)

    # b never polls for >600s -> b is dropped; g1 expires at t+900 and pause ends at t+1500
    g3 = access.take("ad38", count=10, owner="c", now=t + 1500)
    assert isinstance(g3, access.Grant)

    # Polling dropped ticket w2 raises TicketError
    with pytest.raises(access.TicketError):
        access.take("ad38", count=10, owner="b", ticket=w2.ticket, now=t + 1505)


def test_done_returns_unused_items_to_hourly_budget(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g1 = access.take("ad38", count=20, owner="a", now=t)
    # Only used 5 of 20 -> 15 returned, so 25 remain in hourly budget
    access.done(g1.ticket, used=5, now=t + 10)

    g2 = access.take("ad38", count=20, owner="b", now=t + 610)
    assert isinstance(g2, access.Grant)


def test_stop_in_other_folder_or_old_host_file_exits_3(tmp_path, monkeypatch):
    from engine.adapters.common import access, brake

    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(), other.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(own))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])

    now = 1_000_000.0
    (other / "archivesenligne1.archives-isere.fr.json").write_text(
        json.dumps({"stop": now + 3600, "duvod": "old host block", "odmitnuti": [now - 10]})
    )
    with pytest.raises(brake.Stopped) as exc:
        access.take("ad38", count=5, owner="a", now=now)
    assert exc.value.code == 3


def test_budget_counted_across_folders_and_mirrored_to_legacy_keys(tmp_path, monkeypatch):
    from engine.adapters.common import access, brake

    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(), other.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(own))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])

    now = 1_000_000.0
    # Legacy state in other folder already booked 25 views
    (other / "archives-isere.fr.json").write_text(
        json.dumps({"arko_views": [now - 100] * 25, "arko_last_batch": now - 700})
    )
    w = access.take("ad38", count=10, owner="a", now=now)
    assert isinstance(w, access.Waiting)

    # 5 views fit, and granting mirrors to browser_views + arko_views
    g = access.take("ad38", count=5, owner="b", now=now)
    # Note: a is ahead of b, so cancel a first
    access.done(w.ticket, now=now)
    g = access.take("ad38", count=5, owner="b", ticket=g.ticket, now=now)
    assert isinstance(g, access.Grant)
    st = json.loads((own / "arkotheque.json").read_text())
    assert len(st["browser_items"]) == 5
    assert st["browser_views"] == st["browser_items"]
    assert st["arko_views"] == st["browser_items"]


def test_next_item_enforces_gap_and_limit(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("familysearch", count=2, owner="fs-reader", now=t)
    assert isinstance(g, access.Grant)
    assert g.kind == "view"

    slept = []
    assert access.next_item(g.ticket, now=t, sleep=slept.append) == 1
    assert slept == []

    # 5s later: needs 15s more to reach 20s item_gap
    assert access.next_item(g.ticket, now=t + 5, sleep=slept.append) == 2
    assert slept == [pytest.approx(15.0)]

    # 3rd item exceeds count=2
    with pytest.raises(access.TicketError, match="used up"):
        access.next_item(g.ticket, now=t + 30, sleep=slept.append)


def test_count_validation_and_unknown_source(isolated_brake):
    from engine.adapters.common import access

    with pytest.raises(ValueError):
        access.take("ad38", count=0, owner="a", now=1_000_000.0)
    with pytest.raises(ValueError):
        access.take("ad38", count=21, owner="a", now=1_000_000.0)
    with pytest.raises(ValueError):
        access.take("familysearch", count=11, owner="a", now=1_000_000.0)
    with pytest.raises(ValueError):
        access.take("nominatim", count=1, owner="a", now=1_000_000.0)  # no browser policy


def test_block_releases_ticket_and_stops_site(isolated_brake):
    from engine.adapters.common import access, brake

    t = 1_000_000.0
    g = access.take("ad38", count=5, owner="a", now=t)
    with pytest.raises(SystemExit) as exc:
        access.block(g.ticket, "Attack detected", now=t + 10)
    assert exc.value.code == 3

    st = json.loads((isolated_brake / "arkotheque.json").read_text())
    assert st["queue"] == []
    assert st["stop"] > 0


def test_take_wait_polls_until_granted(isolated_brake):
    from engine.adapters.common import access

    clock = [1_000_000.0]
    g1 = access.take("ad38", count=5, owner="a", now=clock[0])
    access.done(g1.ticket, now=clock[0] + 10)

    clock[0] = 1_000_602.0  # 8s left in pause
    slept = []

    def fake_sleep(dt):
        slept.append(dt)
        clock[0] += dt

    res = access.take("ad38", count=5, owner="b", wait=30, now=clock[0], sleep=fake_sleep)
    assert isinstance(res, access.Grant)
    assert slept == [5.0, 5.0]


def test_legacy_book_views_cannot_overlap_granted_ticket(isolated_brake):
    from engine.adapters.common import access, brake

    t = 1_000_000.0
    g = access.take("familysearch", count=10, owner="fs-reader", now=t)
    assert isinstance(g, access.Grant)

    # Legacy brake.book_views must be refused while ticket lease is active
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("familysearch.org", 10, now=t + 10)

    # After done() + 120s pause, legacy booking is allowed again
    access.done(g.ticket, now=t + 60)
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("familysearch.org", 10, now=t + 100)
    brake.book_views("familysearch.org", 10, now=t + 180)


def test_granted_ticket_in_other_state_folder_blocks_overlap_and_appears_in_status(tmp_path, monkeypatch):
    from engine.adapters.common import access, brake

    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(), other.mkdir()
    now = 1_000_000.0

    # Folder 'other' holds a granted AD38 ticket
    monkeypatch.setattr(brake, "_state_dir", lambda: str(other))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(own)])
    g_other = access.take("ad38", count=10, owner="other-thread", now=now)
    assert isinstance(g_other, access.Grant)

    # Folder 'own' must wait rather than grant an overlapping ticket
    monkeypatch.setattr(brake, "_state_dir", lambda: str(own))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])
    w_own = access.take("ad38", count=10, owner="own-thread", now=now + 10)
    assert isinstance(w_own, access.Waiting)

    # Status from 'own' includes both tickets
    st = access.status("ad38", now=now + 10)[0]
    tickets = {e["ticket"] for e in st["queue"]}
    assert g_other.ticket in tickets and w_own.ticket in tickets


def test_cross_folder_fifo_head_prevents_starvation(tmp_path, monkeypatch):
    from engine.adapters.common import access, brake

    f1, f2 = tmp_path / "f1", tmp_path / "f2"
    f1.mkdir(), f2.mkdir()
    t = 1_000_000.0

    # f1 grants a FamilySearch ticket, then enqueues a waiter w1
    monkeypatch.setattr(brake, "_state_dir", lambda: str(f1))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(f2)])
    g1 = access.take("familysearch", count=5, owner="a", now=t)
    w1 = access.take("familysearch", count=5, owner="b", now=t + 10)
    assert isinstance(g1, access.Grant) and isinstance(w1, access.Waiting)
    access.done(g1.ticket, now=t + 20)

    # After the 120s pause, a newcomer in f2 must wait behind w1 (position 2)
    monkeypatch.setattr(brake, "_state_dir", lambda: str(f2))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(f1)])
    w2 = access.take("familysearch", count=5, owner="c", now=t + 150)
    assert isinstance(w2, access.Waiting)
    assert w2.position == 2


def test_legacy_book_views_honors_post_expiry_pause_without_done(isolated_brake):
    from engine.adapters.common import access, brake

    t = 1_000_000.0
    g = access.take("ad38", count=10, owner="a", now=t)
    assert isinstance(g, access.Grant)
    # Lease expires at t+900 without done(); post-batch pause runs until t+1500
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("archives-isere.fr", 10, now=t + 900)
    brake.book_views("archives-isere.fr", 10, now=t + 1500)


def test_require_granted_refuses_second_dispatch_on_download_ticket(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("ad38", count=10, owner="a", now=t)
    assert isinstance(g, access.Grant)

    g1 = access.require_granted(g.ticket, "ad38", count=5, now=t + 1)
    assert g1.ticket == g.ticket

    with pytest.raises(access.TicketError, match="already"):
        access.require_granted(g.ticket, "ad38", count=5, now=t + 2)

    # Ticket is still releasable via done()
    access.done(g.ticket, used=5, now=t + 10)


def test_done_clamp_releases_when_used_exceeds_count(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("ad38", count=3, owner="a", now=t)
    assert isinstance(g, access.Grant)

    # With clamp=True, used is clamped to count and the lease is released
    access.done(g.ticket, used=5, now=t + 10, clamp=True)
    st = access.status("ad38", now=t + 10)[0]
    assert st["queue"] == []
    assert st["items_last_hour"] == 3


def test_done_without_used_on_view_ticket_returns_unused_frames(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("familysearch", count=10, owner="fs-reader", now=t)
    assert isinstance(g, access.Grant)
    assert access.next_item(g.ticket, now=t, sleep=lambda _: None) == 1
    assert access.next_item(g.ticket, now=t + 20, sleep=lambda _: None) == 2

    # Done without explicit used defaults to tracked entry["used"] == 2
    access.done(g.ticket, now=t + 30)
    st = access.status("familysearch", now=t + 30)[0]
    assert st["queue"] == []
    assert st["items_last_hour"] == 2


def test_block_unbraked_host_raises_value_error(isolated_brake):
    from engine.adapters.common import access

    with pytest.raises(ValueError, match="not a braked host"):
        access.block("localhost", "test", now=1_000_000.0)
    with pytest.raises(ValueError, match="not a braked host"):
        access.block("http://127.0.0.1:8080/test", "test", now=1_000_000.0)


def test_arkotheque_portals_share_one_queue(isolated_brake):
    from engine.adapters.common import access

    t = 1_800_000_000.0
    g = access.take("ad04", count=20, owner="a", now=t)
    assert isinstance(g, access.Grant) and g.source == "ad04"
    for name in ("ad04", "ad83", "ad38"):
        assert isinstance(access.take(name, count=1, owner="b", now=t + 1), access.Waiting)


def test_an_image_ticket_is_the_default_use(isolated_brake):
    from engine.adapters.common import access

    g = access.take("familysearch", count=2, owner="a", now=1_000_000.0)
    assert (g.use, g.unit, g.item_gap, g.request_gap) == ("image", "image", 20, 20)
    assert access.take("ad38", count=2, owner="a", now=1_000_000.0).to_dict()["unit"] == "image"


def test_api_use_has_its_own_gap_and_keeps_the_shared_limits(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("familysearch", count=10, owner="a", use="api", now=t)
    assert isinstance(g, access.Grant)
    assert (g.use, g.unit, g.item_gap, g.request_gap) == ("api", "person or plan item", 4, 4)

    slept = []
    assert access.next_item(g.ticket, now=t, sleep=slept.append) == 1
    assert access.next_item(g.ticket, now=t + 1, sleep=slept.append) == 2
    assert slept == [pytest.approx(3.0)]

    # one queue and one hourly budget for both uses
    assert isinstance(access.take("familysearch", count=1, owner="b", now=t + 5), access.Waiting)
    assert access.status("familysearch", now=t + 5)[0]["items_last_hour"] == 10
    with pytest.raises(ValueError, match="between 1 and 10"):
        access.take("familysearch", count=11, owner="a", use="api", now=t)


def test_a_ticket_keeps_its_use_when_polled(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("familysearch", count=1, owner="a", now=t)
    w = access.take("familysearch", count=1, owner="b", use="api", now=t + 1)
    assert isinstance(w, access.Waiting) and w.use == "api"
    access.done(g.ticket, now=t + 2)
    with pytest.raises(ValueError, match="api"):
        access.take("familysearch", count=1, owner="b", use="image", ticket=w.ticket, now=t + 3)
    polled = access.take("familysearch", count=1, owner="b", ticket=w.ticket, now=t + 200)
    assert isinstance(polled, access.Grant) and polled.use == "api"


def test_unknown_use_is_refused_and_an_old_ticket_counts_as_image(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    with pytest.raises(ValueError, match="image, api"):
        access.take("familysearch", count=1, use="tree", now=t)
    with pytest.raises(ValueError, match="image"):
        access.take("ad38", count=1, use="api", now=t)

    g = access.take("familysearch", count=2, owner="a", now=t)
    path = isolated_brake / "familysearch.org.json"
    st = json.loads(path.read_text())
    del st["queue"][0]["use"]   # written by an engine from before ticket uses
    path.write_text(json.dumps(st))
    assert access.take("familysearch", count=2, ticket=g.ticket, now=t).use == "image"
    slept = []
    access.next_item(g.ticket, now=t, sleep=slept.append)
    access.next_item(g.ticket, now=t, sleep=slept.append)
    assert slept == [pytest.approx(20.0)]


def test_done_records_an_overrun(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("familysearch", count=10, owner="a", now=t)
    assert access.done(g.ticket, used=20, now=t + 100) == 10
    st = access.status("familysearch", now=t + 100)[0]
    assert st["queue"] == [] and st["items_last_hour"] == 20

    g = access.take("familysearch", count=10, owner="a", now=t + 220)
    with pytest.raises(ValueError, match="0 or more"):
        access.done(g.ticket, used=-1, now=t + 230)
    with pytest.raises(ValueError, match="typo"):
        access.done(g.ticket, used=10_000_000, now=t + 230)
    assert access.done(g.ticket, used=10, now=t + 230) == 0
    assert access.status("familysearch", now=t + 230)[0]["items_last_hour"] == 30


def test_an_overrun_past_the_hourly_budget_holds_the_queue(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("familysearch", count=10, owner="a", now=t)
    access.done(g.ticket, used=75, now=t + 100)
    w = access.take("familysearch", count=1, owner="b", now=t + 400)
    assert isinstance(w, access.Waiting)
    assert w.estimated_at == pytest.approx(t + 100 + 3600)


def test_polling_a_ticket_under_another_source_of_the_group_is_refused(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("ad04", count=1, owner="a", now=t)
    with pytest.raises(access.TicketError, match="not issued for ad38"):
        access.take("ad38", count=1, ticket=g.ticket, now=t + 1)
    assert isinstance(access.take("ad04", count=1, ticket=g.ticket, now=t + 1), access.Grant)


def test_waiting_and_status_name_the_shared_queue(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    access.take("ad04", count=1, owner="a", now=t)
    w = access.take("ad38", count=1, owner="b", now=t + 1)
    assert w.group == "arkotheque" and w.group_members == ("ad38", "ad04", "ad83")
    row = access.status("ad83", now=t + 1)[0]
    assert row["group"] == {"name": "arkotheque", "members": ["ad38", "ad04", "ad83"]}
    assert access.status("familysearch", now=t)[0]["group"] is None


def test_take_on_a_manual_only_source_gives_the_reason(isolated_brake):
    from engine.adapters.common import access

    for name in ("matricula", "https://data.matricula-online.eu/en/", "findagrave"):
        with pytest.raises(ValueError, match="manual only"):
            access.take(name, count=1, owner="a", now=1_000_000.0)
    with pytest.raises(ValueError, match="terms"):
        access.take("matricula", count=1, owner="a", now=1_000_000.0)


def test_soa_trebon_grants_one_holder_at_a_time(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    a = access.take("soa-trebon", count=15, owner="lane-a", now=t)
    assert isinstance(a, access.Grant) and a.item_gap == 20 and a.expires_at == t + 900
    b = access.take("digi.ceskearchivy.cz", count=15, owner="lane-b", now=t + 5)
    assert isinstance(b, access.Waiting) and b.position == 1
    access.done(a.ticket, used=12, now=t + 400)
    assert isinstance(access.take("soa-trebon", 15, "lane-b", ticket=b.ticket, now=t + 519), access.Waiting)
    assert isinstance(access.take("soa-trebon", 15, "lane-b", ticket=b.ticket, now=t + 521), access.Grant)
    assert access.status("soa-trebon", now=t + 521)[0]["items_last_hour"] == 12 + 15
    with pytest.raises(ValueError):
        access.take("soa-trebon", count=16, owner="lane-c", now=t)


def test_soa_trebon_tickets_and_brake_book_share_one_budget(isolated_brake):
    """A ticket books its own items, so a lane that also runs `brake book` pays for the batch twice."""
    from engine.adapters.common import access, brake

    host, t = "digi.ceskearchivy.cz", 1_000_000.0
    g = access.take("soa-trebon", count=15, owner="lane-a", now=t)
    with pytest.raises(brake.BookingRefused, match="pause"):   # nobody books over a running ticket
        brake.book_views(host, 15, now=t + 60)
    access.done(g.ticket, used=15, now=t + 400)
    assert brake.book_views(host, 15, now=t + 520) == (30, 120)
    w = access.take("soa-trebon", count=15, owner="lane-a", now=t + 530)   # booked first: the batch waits and counts again
    assert isinstance(w, access.Waiting)
    assert isinstance(access.take("soa-trebon", 15, "lane-a", ticket=w.ticket, now=t + 641), access.Grant)
    assert access.status("soa-trebon", now=t + 641)[0]["items_last_hour"] == 45


def test_soa_trebon_hourly_budget_covers_bookings_and_tickets(isolated_brake):
    from engine.adapters.common import access, brake

    t = 1_000_000.0
    brake.book_views("digi.ceskearchivy.cz", 110, now=t)
    w = access.take("soa-trebon", count=15, owner="lane-a", now=t + 200)
    assert isinstance(w, access.Waiting) and w.estimated_at >= t + 3600
    assert isinstance(access.take("soa-trebon", count=15, owner="lane-a", ticket=w.ticket, now=t + 500), access.Waiting)
