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


def _ligeo_item(uid: str) -> Dict[str, Any]:
    """A visualizer item shaped like the AD69 response: `url` is the HTML viewer, the scan is under location."""
    return {
        "uuid": uid,
        "url": f"https://archives.rhone.fr/visualizer/view/{uid}",
        "location": {"original": f"https://archives.rhone.fr/images/{uid}.jpg"},
        "label": "Vue",
    }


def test_ligeo_view_prefers_location_original_over_viewer_url():
    from engine.adapters.fr import ligeo

    views = ligeo.parse_visualizer_response([_ligeo_item("u-0")], host="archives.rhone.fr", start=0)
    assert views[0].image_url == "https://archives.rhone.fr/images/u-0.jpg"

    rel = {"uuid": "u-1", "url": "/visualizer/view/u-1", "location": {"original": "/images/u-1.jpg"}}
    views = ligeo.parse_visualizer_response([rel], host="archives.rhone.fr", start=0)
    assert views[0].image_url == "https://archives.rhone.fr/images/u-1.jpg"


def test_ligeo_download_fetches_original_jpeg(tmp_path: Path):
    from engine.adapters.fr import ligeo

    requested: List[str] = []

    def fake_fetch(url: str, **kw: Any) -> bytes:
        requested.append(url)
        if "/visualizer/api" in url:
            return json.dumps([_ligeo_item("u-0")]).encode("utf-8")
        if url.endswith("/images/u-0.jpg"):
            return b"\xff\xd8\xff\xe0REALJPEG"
        return b"<!DOCTYPE html><html>viewer</html>"

    downloaded = ligeo.download_views("ad69", "arkX", str(tmp_path), start=0, end=0, fetch_bytes=fake_fetch)
    assert requested[1] == "https://archives.rhone.fr/images/u-0.jpg"
    assert Path(downloaded[0]["path"]).read_bytes() == b"\xff\xd8\xff\xe0REALJPEG"


def test_ligeo_download_refuses_non_jpeg(tmp_path: Path):
    from engine.adapters.fr import ligeo

    def fake_fetch(url: str, **kw: Any) -> bytes:
        if "/visualizer/api" in url:
            return json.dumps([{"uuid": "u-0", "url": "/visualizer/view/u-0"}]).encode("utf-8")
        return b"<!DOCTYPE html><html>viewer</html>"

    with pytest.raises(ValueError, match="not a JPEG"):
        ligeo.download_views("ad69", "arkX", str(tmp_path), start=0, end=0, fetch_bytes=fake_fetch)
    assert not list(tmp_path.iterdir())


def _http_400(url: str) -> Exception:
    import io
    import urllib.error

    return urllib.error.HTTPError(url, 400, "Bad Request", {}, io.BytesIO(b""))


def test_ligeo_http_400_past_volume_end_is_end_of_volume(tmp_path: Path):
    """AD69 answers HTTP 400 for an index past the last view; the downloader stops there instead of failing."""
    from engine.adapters.fr import ligeo
    import urllib.parse

    last_index = 11

    def fake_fetch(url: str, **kw: Any) -> bytes:
        if "/visualizer/api" in url:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            start, end = int(qs["start"][0]), int(qs["end"][0])
            if end > last_index:
                raise _http_400(url)
            return json.dumps({str(i): _ligeo_item(f"u-{i}") for i in range(start, end + 1)}).encode("utf-8")
        return b"\xff\xd8\xff\xe0JPEG"

    downloaded = ligeo.download_views("ad69", "arkX", str(tmp_path), start=10, end=14, fetch_bytes=fake_fetch)
    assert [d["index"] for d in downloaded] == [10, 11]

    # A far overshoot finds the end by binary search, not one request per index.
    api_calls: List[str] = []

    def counting(url: str, **kw: Any) -> bytes:
        if "/visualizer/api" in url:
            api_calls.append(url)
        return fake_fetch(url, **kw)

    downloaded = ligeo.download_views("ad69", "arkX", str(tmp_path), start=0, end=500, fetch_bytes=counting)
    assert [d["index"] for d in downloaded] == list(range(12))
    assert len(api_calls) <= 12

    assert ligeo.download_views("ad69", "arkX", str(tmp_path), start=20, end=20, fetch_bytes=fake_fetch) == []

    def bad_ark(url: str, **kw: Any) -> bytes:
        raise _http_400(url)

    import io
    import urllib.error
    with pytest.raises(urllib.error.HTTPError):
        ligeo.download_views("ad69", "arkX", str(tmp_path), start=0, end=0, fetch_bytes=bad_ark)
    with pytest.raises(urllib.error.HTTPError):
        ligeo.download_views("ad69", "arkX", str(tmp_path), start=0, end=5, fetch_bytes=bad_ark)

    def server_error(url: str, **kw: Any) -> bytes:
        raise urllib.error.HTTPError(url, 500, "Server Error", {}, io.BytesIO(b""))

    with pytest.raises(urllib.error.HTTPError):
        ligeo.download_views("ad69", "arkX", str(tmp_path), start=10, end=14, fetch_bytes=server_error)


CHECK_PAGE = """<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Vérification</title></head><body>
<h1>Vérification de votre navigateur…</h1><p>Cette vérification protège le site contre les robots.</p>
<script>var n = Number(sessionStorage.getItem('js_challenge_tries') || 0);</script></body></html>""".encode("utf-8")


@pytest.mark.parametrize("path", ["search", "record", "views", "download_list", "download_image"])
def test_a_bot_check_is_never_a_result(tmp_path: Path, path: str):
    from engine.adapters.common import brake
    from engine.adapters.fr import ligeo

    requested: List[str] = []

    def fetch(url: str, **kwargs: Any) -> bytes:
        requested.append(url)
        if path == "download_image" and "/visualizer/api" in url:
            return json.dumps([_ligeo_item("u-0"), _ligeo_item("u-1")]).encode("utf-8")
        return CHECK_PAGE

    calls = {
        "search": lambda: ligeo.fetch_search("ad73", "cadastre", fetch_bytes=fetch),
        "record": lambda: ligeo.fetch_record_content("ad73", "12345", "arkX", fetch_bytes=fetch),
        "views": lambda: ligeo.fetch_visualizer_views("ad73", "arkX", fetch_bytes=fetch),
        "download_list": lambda: ligeo.download_views("ad73", "arkX", str(tmp_path), start=3, end=9, fetch_bytes=fetch),
        "download_image": lambda: ligeo.download_views("ad69", "arkX", str(tmp_path), end=1, fetch_bytes=fetch),
    }
    with pytest.raises(ligeo.BotCheck) as exc:
        calls[path]()
    host = "archives.rhone.fr" if path == "download_image" else "archives.savoie.fr"
    assert f"engine page layers {host}" in str(exc.value)
    assert len(requested) == (2 if path == "download_image" else 1)   # nothing after the first check
    assert list(tmp_path.iterdir()) == []
    assert not brake.stopped_until(host) and brake.layer_results(host) == {}


def test_ligeo_cli_exits_4_on_a_bot_check(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    from engine.__main__ import main
    from engine.adapters.fr import ligeo

    monkeypatch.setattr(ligeo, "_fetch_bytes", lambda url, **kw: CHECK_PAGE)
    for args in (["search", "ad69", "cadastre", "--fetch"], ["record", "https://archives.rhone.fr/ark:/28729/arkX"],
                 ["views", "https://archives.rhone.fr/ark:/28729/arkX"]):
        assert main(["fr", "ligeo", *args]) == 4, args
        got = capsys.readouterr()
        assert got.out == "" and "engine page layers archives.rhone.fr" in got.err


def test_ordinary_text_about_checks_is_not_a_bot_check():
    from engine.adapters.fr import ligeo

    page = "<html><head><title>Résultats</title></head><body><p>Un instant, just a moment: lettre de 1850</p></body></html>"
    out = ligeo.fetch_search("ad73", "lettre", fetch_bytes=lambda url, **kw: page.encode("utf-8"))
    assert "lettre de 1850" in out["text"]
    meta = json.dumps({"title": "Vérification de votre navigateur"}).encode("utf-8")   # data, not a page
    assert ligeo.fetch_record_content("ad73", "12345", "arkX", fetch_bytes=lambda url, **kw: meta)["title"]


def test_page_reader_knows_the_french_checks():
    from engine.adapters.common import page_reader, workspace_browser

    assert page_reader.CHALLENGE.search(CHECK_PAGE.decode("utf-8"))
    state = workspace_browser.classify("Vérification", "Vérification de votre navigateur…")
    assert state == {"gate": True, "blocked": False, "clickable": False}
    assert page_reader.bot_check(b"<html><title>Just a moment...</title></html>")
    assert not page_reader.bot_check(b"\xff\xd8\xff js_challenge_tries")
    assert not page_reader.bot_check(b"")
