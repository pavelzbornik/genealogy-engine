"""Source groups in the brake: portals on one platform share one stop, spacing, queue and budget."""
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
    monkeypatch.setattr(brake, "_announced", set())
    return tmp_path


def test_arkotheque_sources_share_one_group():
    from engine.adapters.common import brake

    for host in ("archivesenligne1.archives-isere.fr", "archives04.fr", "www.archives.var.fr"):
        assert brake._site_group(host)[0] == "arkotheque"


def test_stop_on_ad38_stops_ad04(isolated_brake):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("archivesenligne1.archives-isere.fr", "HTTP 403")
    with pytest.raises(brake.Stopped):
        brake.wait_turn("archives04.fr")
    assert (isolated_brake / "arkotheque.json").is_file()


def test_access_take_ad04_reads_the_budget_ad38_used(isolated_brake):
    from engine.adapters.common import access

    t = 1_000_000.0
    g = access.take("ad38", count=20, owner="a", now=t)
    assert isinstance(g, access.Grant)
    w = access.take("ad04", count=5, owner="b", now=t + 5)
    assert isinstance(w, access.Waiting)
    rows = {r["source"]: r for r in access.status(now=t + 6)}
    assert rows["ad04"]["queue"] == rows["ad38"]["queue"]


def test_old_per_host_stop_still_holds_the_group(isolated_brake):
    from engine.adapters.common import brake

    (isolated_brake / "archives04.fr.json").write_text(
        json.dumps({"stop": brake.time.time() + 600, "duvod": "old record"}), encoding="utf-8")
    with pytest.raises(brake.Stopped):
        brake.wait_turn("archives.var.fr")


def test_unblock_by_member_host_clears_the_group(isolated_brake, capsys):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("archives.var.fr", "HTTP 503")
    brake._unblock("archives04.fr")
    assert "unblocked: arkotheque" in capsys.readouterr().out
    brake.wait_turn("archives04.fr")


def test_group_members_share_policy_and_block_text():
    from engine.adapters.common import sources

    groups = {}
    for src in sources.SOURCES.values():
        if src.group:
            groups.setdefault(src.group, []).append(src)
    assert set(s.name for s in groups["arkotheque"]) == {"ad38", "ad04", "ad83"}
    for members in groups.values():
        first = members[0]
        for src in members[1:]:
            assert src.browser == first.browser, (src.name, first.name)
            assert (src.request_gap, src.image_gap) == (first.request_gap, first.image_gap), src.name
            assert (src.block_text.pattern if src.block_text else None) == \
                (first.block_text.pattern if first.block_text else None), src.name


def test_block_text_applies_to_every_member():
    from engine.adapters.common import brake

    assert brake.BAN_TEXT["arkotheque"].search(b"<title>Attack detected</title>")


def test_group_stop_is_copied_to_member_records_for_older_copies(isolated_brake):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("archives04.fr", "HTTP 403")
    for member in ("archives-isere.fr", "archives04.fr", "archives.var.fr"):
        st = json.loads((isolated_brake / f"{member}.json").read_text(encoding="utf-8"))
        assert st["stop"] > brake.time.time()
    brake._unblock("archives.var.fr")
    brake.wait_turn("archives04.fr")


def test_a_ticket_validates_only_for_its_own_source(isolated_brake):
    from engine.adapters.common import access

    g = access.take("ad04", count=5, owner="a", now=1_000_000.0)
    with pytest.raises(access.TicketError):
        access.require_granted(g.ticket, "ad38", now=1_000_001.0)
    assert access.require_granted(g.ticket, "ad04", now=1_000_001.0).ticket == g.ticket


def test_a_source_without_spacing_keeps_one_record_for_all_its_hosts(isolated_brake):
    """AD01 and Geneanet have no LIMITS entry: a stop recorded on www. or gw. must hold for the whole source."""
    from engine.adapters.common import brake

    assert brake._site_group("www.archives.ain.fr")[0] == "archives.ain.fr"
    assert brake._site_group("gw.geneanet.org")[0] == "geneanet.org"
    with pytest.raises(brake.Stopped):
        brake.stop_site("www.archives.ain.fr", "simulated block")
    with pytest.raises(brake.Stopped):
        brake.wait_turn("archives.ain.fr")
    with pytest.raises(brake.Stopped):
        brake.wait_turn("https://other.archives.ain.fr/x".split("//")[1].split("/")[0])
    assert (isolated_brake / "archives.ain.fr.json").is_file()


def test_an_old_per_host_stop_still_holds_its_source(isolated_brake):
    from engine.adapters.common import brake

    (isolated_brake / "www.archives.ain.fr.json").write_text(
        json.dumps({"stop": brake.time.time() + 600, "duvod": "recorded before the fix"}), encoding="utf-8")
    with pytest.raises(brake.Stopped):
        brake.wait_turn("archives.ain.fr")
    brake._unblock("www.archives.ain.fr")
    brake.wait_turn("archives.ain.fr")


def test_unknown_hosts_keep_their_own_record():
    from engine.adapters.common import brake

    assert brake._site_group("www.example.org")[0] == "www.example.org"


def test_registry_names_do_not_pick_up_default_spacing():
    from engine.adapters.common import brake

    assert brake._site_group("ad38") == ("ad38", (brake.REQUEST_GAP, brake.IMAGE_GAP))   # not a host: its own record
    assert brake._site_group("arkotheque")[1] == (6.0, 6.0)


def test_old_per_host_bookings_still_count_for_the_source(isolated_brake):
    from engine.adapters.common import brake

    now = 1_000_000.0
    (isolated_brake / "gw.geneanet.org.json").write_text(json.dumps({"browser_views": [now - 60] * 120}),
                                                         encoding="utf-8")
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views("gw.geneanet.org", 1, now=now)


def test_mirrored_refusal_number_ignores_an_old_stop_on_a_member_record(isolated_brake):
    from engine.adapters.common import brake

    old = brake.time.time() - 10 * 86400                  # a stop days ago, outside the 24 h window
    (isolated_brake / "archives-isere.fr.json").write_text(
        json.dumps({"stop": old + 1800, "duvod": "old block", "odmitnuti": [old], "poradi": 2}), encoding="utf-8")
    with pytest.raises(brake.Stopped):
        brake.stop_site("archives04.fr", "Attack detected")
    group = json.loads((isolated_brake / "arkotheque.json").read_text(encoding="utf-8"))
    member = json.loads((isolated_brake / "archives-isere.fr.json").read_text(encoding="utf-8"))
    assert group["poradi"] == 1 and len(member["odmitnuti"]) == 1
    assert member["poradi"] == 1
