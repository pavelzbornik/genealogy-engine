"""Tests for the generic French Ligéo archive adapter (AD69, AD73, etc.)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_ligeo_url_builders_and_portal_resolution():
    from engine.adapters.fr import ligeo

    assert ligeo.resolve_host("ad69") == "archives.rhone.fr"
    assert ligeo.resolve_host("AD73") == "archives.savoie.fr"
    assert ligeo.resolve_host("https://archives.savoie.fr/search/results?q=test") == "archives.savoie.fr"
    assert ligeo.resolve_host("archives.example.fr") == "archives.example.fr"

    assert ligeo.search_url("ad69", "cadastre Belleville") == (
        "https://archives.rhone.fr/search/results?q=cadastre+Belleville"
    )
    assert ligeo.record_content_url("ad69", "28729", "abc123") == (
        "https://archives.rhone.fr/record/28729/abc123/content"
    )
    assert ligeo.visualizer_api_url("ad73", "xyz789", start=90, end=95, group=0) == (
        "https://archives.savoie.fr/visualizer/api?arkName=xyz789&start=90&end=95&group=0"
    )


def test_ligeo_parse_ark_url():
    from engine.adapters.fr import ligeo

    p1 = ligeo.parse_ark_url("https://archives.rhone.fr/ark:/28729/abc123def")
    assert p1 == {"host": "archives.rhone.fr", "naan": "28729", "ark": "abc123def"}

    p2 = ligeo.parse_ark_url("https://archives.savoie.fr/record/47248/xyz987/content")
    assert p2 == {"host": "archives.savoie.fr", "naan": "47248", "ark": "xyz987"}

    p3 = ligeo.parse_ark_url("https://archives.savoie.fr/visualizer/api?arkName=xyz987&start=10&end=12&group=0")
    assert p3["host"] == "archives.savoie.fr"
    assert p3["ark"] == "xyz987"

    p4 = ligeo.parse_ark_url("abc123def", host="ad69", naan="28729")
    assert p4 == {"host": "archives.rhone.fr", "naan": "28729", "ark": "abc123def"}

    with pytest.raises(ValueError):
        ligeo.parse_ark_url("abc123def")


def test_ligeo_parse_visualizer_response_list_and_dict_quirk():
    """Ligéo /visualizer/api returns a JSON list when start==0, but a string-keyed dict when start>0."""
    from engine.adapters.fr import ligeo

    list_payload = [
        {"uuid": "u-0", "url": "/media/view0.jpg", "label": "Vue 1", "width": 2000, "height": 1500},
        {"uuid": "u-1", "image_url": "https://archives.rhone.fr/media/view1.jpg", "label": "Vue 2"},
        {"label": "Out of bounds"},  # no uuid -> skipped
    ]
    views0 = ligeo.parse_visualizer_response(list_payload, host="archives.rhone.fr", start=0)
    assert len(views0) == 2
    assert views0[0].index == 0
    assert views0[0].uuid == "u-0"
    assert views0[0].image_url == "https://archives.rhone.fr/media/view0.jpg"
    assert views0[0].width == 2000
    assert views0[1].index == 1
    assert views0[1].image_url == "https://archives.rhone.fr/media/view1.jpg"

    dict_payload = {
        "92": {"uuid": "u-92", "src": "/media/view92.jpg", "label": "Vue 93"},
        "90": {"uuid": "u-90", "url": "/media/view90.jpg", "label": "Vue 91"},
        "91": {"label": "Missing uuid"},
    }
    views90 = ligeo.parse_visualizer_response(dict_payload, host="archives.savoie.fr", start=90)
    assert [v.index for v in views90] == [90, 92]
    assert views90[0].uuid == "u-90"
    assert views90[0].image_url == "https://archives.savoie.fr/media/view90.jpg"
    assert views90[1].uuid == "u-92"
    assert views90[1].image_url == "https://archives.savoie.fr/media/view92.jpg"


def test_ligeo_parse_record_content_json_and_html():
    from engine.adapters.fr import ligeo

    meta_json = ligeo.parse_record_content({"title": "Matrice cadastrale", "cote": "3 P 124", "dates": "1820-1914"})
    assert meta_json["title"] == "Matrice cadastrale"
    assert meta_json["cote"] == "3 P 124"

    html_doc = "<h1>Table des successions et absences</h1><div class='cote'>3 Q 456</div><p>1850-1865</p>"
    meta_html = ligeo.parse_record_content(html_doc)
    assert "Table des successions et absences" in meta_html["title"]
    assert "3 Q 456" in meta_html["text"]


def test_ligeo_fetch_and_download_views_and_volume_entry(tmp_path: Path):
    from engine.adapters.fr import ligeo

    requested: List[str] = []

    def fake_fetch(url: str, *, accept: str = "*/*", timeout: int = 30, user_agent: str = ligeo.DEFAULT_USER_AGENT) -> bytes:
        requested.append(url)
        if "/visualizer/api" in url:
            return json.dumps({
                "90": {"uuid": "u-90", "url": "/media/90.jpg", "label": "Vue 91"},
                "91": {"uuid": "u-91", "url": "/media/91.jpg", "label": "Vue 92"},
            }).encode("utf-8")
        if url.endswith("/media/90.jpg"):
            return b"\xff\xd8\xff\xe0FAKEJPG90"
        if url.endswith("/media/91.jpg"):
            return b"\xff\xd8\xff\xe0FAKEJPG91"
        raise AssertionError(f"Unexpected URL: {url}")

    views = ligeo.fetch_visualizer_views("ad73", "ark123", start=90, end=91, fetch_bytes=fake_fetch)
    assert len(views) == 2
    assert requested[0] == "https://archives.savoie.fr/visualizer/api?arkName=ark123&start=90&end=91&group=0"

    downloaded = ligeo.download_views("ad73", "ark123", str(tmp_path), start=90, end=91, fetch_bytes=fake_fetch)
    assert len(downloaded) == 2
    assert Path(downloaded[0]["path"]).read_bytes() == b"\xff\xd8\xff\xe0FAKEJPG90"
    assert Path(downloaded[1]["path"]).read_bytes() == b"\xff\xd8\xff\xe0FAKEJPG91"

    vol = ligeo.volume_entry(
        "ad73",
        "ark123",
        "v_ad73_3q_12",
        naan="47248",
        title="Table des successions et absences (1850-1865)",
        cote="3 Q 12",
        kind="succession",
        place_id="pl_valmont",
        scan_count=120,
    )
    assert vol["id"] == "v_ad73_3q_12"
    assert vol["portal"] == "ad73"
    assert vol["kind"] == "succession"
    assert vol["cote"] == "3 Q 12"
    assert vol["url"] == "https://archives.savoie.fr/ark:/47248/ark123"


def test_ligeo_cli_subcommands(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    from engine.__main__ import main
    from engine.adapters.fr import ligeo

    rc = main(["fr", "ligeo", "search", "ad73", "cadastre Valmont"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["url"] == "https://archives.savoie.fr/search/results?q=cadastre+Valmont"

    monkeypatch.setattr(
        ligeo,
        "fetch_visualizer_views",
        lambda host, ark, start=0, end=0, group=0, **kw: [
            ligeo.LigeoView(index=90, uuid="u-90", image_url=f"https://{ligeo.resolve_host(host)}/media/90.jpg", label="Vue 91")
        ],
    )
    rc2 = main(["fr", "ligeo", "views", "https://archives.savoie.fr/ark:/47248/ark123", "--start", "90", "--end", "90"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["host"] == "archives.savoie.fr"
    assert out2["views"][0]["index"] == 90
    assert out2["views"][0]["uuid"] == "u-90"

    # Unknown volume --kind exits 2 cleanly
    rc3 = main([
        "fr", "ligeo", "views", "https://archives.savoie.fr/ark:/47248/ark123",
        "--volume-id", "v_bad", "--kind", "not_a_kind",
    ])
    assert rc3 == 2
    assert "Unknown volume kind" in capsys.readouterr().err

    # Network/JSON error exits 1 cleanly instead of raising a traceback
    import urllib.error
    monkeypatch.setattr(
        ligeo,
        "fetch_visualizer_views",
        lambda *a, **kw: (_ for _ in ()).throw(urllib.error.URLError("connection refused")),
    )
    rc4 = main(["fr", "ligeo", "views", "https://archives.savoie.fr/ark:/47248/ark123"])
    assert rc4 == 1
    assert "ligeo request failed" in capsys.readouterr().err

    monkeypatch.setattr(
        ligeo,
        "fetch_visualizer_views",
        lambda *a, **kw: (_ for _ in ()).throw(json.JSONDecodeError("Expecting value", "", 0)),
    )
    rc5 = main(["fr", "ligeo", "views", "https://archives.savoie.fr/ark:/47248/ark123"])
    assert rc5 == 1
    assert "ligeo request failed" in capsys.readouterr().err
