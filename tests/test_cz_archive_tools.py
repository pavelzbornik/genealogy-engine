"""Volume records from the cz archive adapters and archive responses, without network access."""
from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)
from engine.core.storage import CanonicalStore, read_json  # noqa: E402

CZ = ROOT / "engine" / "adapters" / "cz"
COMMON = ROOT / "engine" / "adapters" / "common"


@pytest.fixture
def workspace(tmp_path):
    store = CanonicalStore(str(tmp_path / "ws"))
    store.save_project({"id": "test"})
    return store


@pytest.fixture
def portafontium(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["portafontium.py", "info"])   # portafontium exits at import on a short argv
    m = importlib.import_module("portafontium")
    scans = [1, 2, 3]
    monkeypatch.setattr(m, "info", lambda book: (book, {"Signatura": "1", "Typ": "N"}, scans, None))
    monkeypatch.setattr(m, "scans", scans, raising=False)
    return m


def test_portafontium_print_only_writes_nothing(portafontium, workspace, monkeypatch, capsys):
    monkeypatch.setattr(portafontium, "ENGINE_ROOT", workspace.root)

    portafontium.write_volume("horni-lhota", print_only=True)

    assert not os.path.exists(workspace.volumes_path())
    out = capsys.readouterr().out
    assert out.startswith("pf_horni-lhota ")
    assert json.loads(out.split(" ", 1)[1])["snimku"] == 3


def test_portafontium_refreshes_a_volume_and_keeps_other_fields(portafontium, workspace, monkeypatch):
    from engine.core import edits
    monkeypatch.setattr(portafontium, "ENGINE_ROOT", workspace.root)
    edits.upsert_registry(workspace.root, "volumes", "manual", {"title": "Another archive", "snimku": 2})
    edits.upsert_registry(workspace.root, "volumes", "pf_horni-lhota", {"obce": ["Horní Lhota"]})

    portafontium.write_volume("horni-lhota")
    portafontium.scans.append(4)
    portafontium.write_volume("horni-lhota")

    volumes = read_json(workspace.volumes_path())
    assert volumes["manual"] == {"id": "manual", "title": "Another archive", "snimku": 2}
    assert volumes["pf_horni-lhota"] == {
        "id": "pf_horni-lhota", "obce": ["Horní Lhota"], "archive": "SOA Plzeň – Sbírka matrik západních Čech",
        "portal": "Porta fontium", "title": "1, N", "description": "", "snimku": 4,
        "url": "https://www.portafontium.eu/register/soap-pn/horni-lhota",
    }


def test_ebadatelna_writes_one_volume(workspace, monkeypatch):
    ebadatelna = importlib.import_module("ebadatelna")
    monkeypatch.setattr(ebadatelna, "ENGINE_ROOT", workspace.root)
    from engine.core import edits
    edits.upsert_registry(workspace.root, "volumes", "manual", {"title": "Another archive"})

    ebadatelna.write_volume("ebad_42", {"svazek": "Horní Lhota"})

    volumes = read_json(workspace.volumes_path())
    assert volumes["manual"] == {"id": "manual", "title": "Another archive"}
    assert volumes["ebad_42"] == {"id": "ebad_42", "title": "Horní Lhota"}


# Run an adapter in place from engine/adapters/cz/ with only cz/ and common/ on sys.path, the way the workspace's
# tools/ shim imports them, but without the engine checkout: the adapter must find the engine package itself.
IN_PLACE = ("import runpy, sys\n"
            "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
            "sys.argv = sys.argv[3:]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")


def _run_in_place(script, *args, cwd):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", IN_PLACE, str(CZ), str(COMMON),
                           str(CZ / script), *args], capture_output=True, encoding="utf-8", timeout=60, cwd=cwd)


def _adapter_caches():
    """Cache files in the engine's own adapters folder. Only files count, so an empty leftover folder in a
    developer's checkout does not fail the test."""
    return [p for name in ("work", "pracovni") for p in (ROOT / "engine" / "adapters" / name).rglob("*") if p.is_file()]


@pytest.fixture(params=["czech", "english"])
def any_layout(request, workspace):
    """The workspace in either folder layout; returns the store and its scratch folder."""
    from engine.core.layout import folder
    if request.param == "english":
        workspace.save_project({"id": "test", "layout": "english"})
    return workspace, Path(folder(workspace.root, "work"))


def test_aron_volume_command_writes_one_volume(any_layout, tmp_path):
    workspace, work = any_layout
    cache = work / ".cache_aron"
    cache.mkdir(parents=True)
    apu = "12345678-aaaa-bbbb-cccc-000000000000"
    (cache / f"{apu}.json").write_text(json.dumps({"id": apu, "name": "Fond: Horní Lhota"}), encoding="utf-8")

    run = _run_in_place("aron_img.py", apu, "volume", "--engine-root", workspace.root, cwd=tmp_path)

    assert run.returncode == 0, run.stderr
    assert read_json(workspace.volumes_path())["12345678"]["title"] == "Horní Lhota"
    assert read_json(workspace.volumes_path())["12345678"]["archive"] == "Fond"
    assert _adapter_caches() == []


def test_portafontium_volume_command_reads_the_workspace_cache(any_layout, tmp_path):
    workspace, work = any_layout
    cache = work / ".cache_pf"
    cache.mkdir(parents=True)
    (cache / "dolni-bela-17.html").write_text(
        '<div class="field-label">Signatura:</div> <div class="field-items">17</div> </div>'
        '<a href="/iipimage/1/a"><img data-iip-path="/x/a.jp2"></a>', encoding="utf-8")

    run = _run_in_place("portafontium.py", "--engine-root", workspace.root, "volume", "dolni-bela-17", cwd=tmp_path)

    assert run.returncode == 0, run.stderr
    assert read_json(workspace.volumes_path())["pf_dolni-bela-17"]["title"] == "17"
    assert _adapter_caches() == []


def test_portafontium_amtsbuch_address_info_scan_and_volume(workspace, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["portafontium.py", "info"])
    pf = importlib.import_module("portafontium")
    monkeypatch.setattr(pf, "ENGINE_ROOT", workspace.root)

    fixture_html = (ROOT / "tests" / "fixtures" / "portafontium" / "amtsbuch_kolinec_k05.html").read_text(encoding="utf-8")
    fetched = []

    def fake_get(url, binary=False):
        fetched.append(url)
        if url == "/amtsbuch/soap-kt/am-kolinec/k05":
            return fixture_html
        return "<html></html>"

    monkeypatch.setattr(pf, "get", fake_get)

    assert pf.address("soap-kt/am-kolinec/k05") == ("soap-kt/am-kolinec/k05", "/amtsbuch/soap-kt/am-kolinec/k05")
    assert pf.address("https://www.portafontium.eu/amtsbuch/soap-kt/am-kolinec/k05?page=1") == (
        "soap-kt/am-kolinec/k05", "/amtsbuch/soap-kt/am-kolinec/k05"
    )
    assert pf.address("dolni-bela-17") == ("dolni-bela-17", "/register/soap-pn/dolni-bela-17")
    assert pf.address("https://www.portafontium.eu/register/soap-pn/dolni-bela-17") == (
        "dolni-bela-17", "/register/soap-pn/dolni-bela-17"
    )

    book, fields, scans, _ = pf.info("https://www.portafontium.eu/amtsbuch/soap-kt/am-kolinec/k05")
    assert book == "soap-kt/am-kolinec/k05"
    assert fields["Typ knihy"] == "pozemková kniha"
    assert fields["Datace"] == "1779–1816"
    assert len(scans) == 5

    _, _, path, link = pf.scan("soap-kt/am-kolinec/k05", "2")
    assert path.endswith("am-kolinec_k05_0020.jp2")
    assert link.endswith("am-kolinec_k05_0020")

    pf.write_volume("soap-kt/am-kolinec/k05")
    vol = read_json(workspace.volumes_path())["pf_soap-kt_am-kolinec_k05"]
    assert vol["archive"] == "Klatovy (státní archiv) – Archiv města Kolinec"
    assert vol["title"] == "K 5, pozemková kniha"
    assert vol["url"] == "https://www.portafontium.eu/amtsbuch/soap-kt/am-kolinec/k05"
    assert vol["snimku"] == 5
    assert fetched == ["/amtsbuch/soap-kt/am-kolinec/k05"]


def test_ebadatelna_writes_a_volume_when_run_in_place(workspace, tmp_path):
    code = ("import sys\n"
            "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
            "import ebadatelna\n"
            "ebadatelna.ENGINE_ROOT = sys.argv[3]\n"
            "ebadatelna.write_volume('ebad_42', {'svazek': 'Horní Lhota'})\n")

    run = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code, str(CZ), str(COMMON), workspace.root],
                         capture_output=True, encoding="utf-8", timeout=60, cwd=tmp_path)

    assert run.returncode == 0, run.stderr
    assert read_json(workspace.volumes_path())["ebad_42"] == {"id": "ebad_42", "title": "Horní Lhota"}


@pytest.mark.parametrize("script", ["parishes.py", "fary.py"])
def test_parishes_missing_with_engine_root_runs_from_the_engine(tmp_path, script):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "places.json").write_text(json.dumps({"p": {"name": "Horní Lhota"}}), encoding="utf-8")

    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(CZ / script), "--engine-root", str(tmp_path),
                          "missing"], capture_output=True, encoding="utf-8", timeout=60, cwd=tmp_path)

    assert run.returncode == 0, run.stderr
    assert "Horní Lhota" in run.stdout


def test_an_adapter_cache_inside_the_engine_is_git_ignored():
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("needs a git checkout")
    paths = [f"engine/adapters/{work}/{cache}" for work in ("work", "pracovni")
             for cache in (".cache_pf/book.html", ".cache_aron/apu.json")]
    run = subprocess.run(["git", "check-ignore", *paths], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=30)
    assert run.stdout.split() == paths


@pytest.mark.parametrize("host", ["kramerius.cbvk.cz", "kramerius.svkpk.cz"])
def test_regional_kramerius_waits_ten_seconds_between_requests(host):
    slusne = importlib.import_module("slusne")
    assert slusne._site_group(host) == (host, (10.0, 10.0))


@pytest.mark.parametrize("snippets", [[], [{"imageURL": "https://example.invalid/no-crop"}]])
def test_anno_snap_reports_a_page_without_a_usable_crop(tmp_path, snippets):
    response = {"snippetPages": [{"page": 7, "pageLabel": "7", "snippets": snippets}]}
    out = tmp_path / "crop.jpg"
    code = """
import io, runpy, sys, urllib.request
sys.path.insert(0, sys.argv[1])
import slusne
response = sys.argv[2].encode('utf-8')
urllib.request.urlopen = lambda *args, **kwargs: io.BytesIO(response)
sys.argv = sys.argv[3:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code, str(COMMON), json.dumps(response),
                          str(CZ / "anno_snap.py"), "doc", "query", str(out), "7"],
                         capture_output=True, encoding="utf-8", timeout=20)

    assert run.returncode != 0
    assert "returned no usable crop" in run.stderr
    assert "Traceback" not in run.stderr
    assert not out.exists()


def test_aron_link_uses_tile_file_id_not_published(tmp_path):
    """PR #22/#89: ARON viewer opens scan n by its TILE file id; PUBLISHED opens scan 1."""
    work = tmp_path / "pracovni"
    cache = work / ".cache_aron"
    cache.mkdir(parents=True)
    apu = "12345678-aaaa-bbbb-cccc-000000000001"
    dao_id = "dddddddd-1111-2222-3333-444444444444"
    tile_id = "11111111-aaaa-bbbb-cccc-000000000005"
    pub_id = "99999999-aaaa-bbbb-cccc-000000000005"
    vol = {
        "id": apu,
        "name": "Fond: Horní Lhota",
        "digitalObjects": [{
            "id": dao_id,
            "files": [
                {"id": pub_id, "type": "PUBLISHED", "order": 5, "referencedFile": "https://example.invalid/pub.jpg"},
                {"id": tile_id, "type": "TILE", "order": 5, "referencedFile": "https://example.invalid/tile.dzi"},
            ],
        }],
    }
    (cache / f"{apu}.json").write_text(json.dumps(vol), encoding="utf-8")

    run = _run_in_place("aron_img.py", apu, "link", "5", "--engine-root", str(tmp_path), cwd=tmp_path)

    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao_id}/file/{tile_id}"


def test_aron_defaults_to_full_resolution_level_zero():
    """PR #120: aron_img defaults to level_offset=0 (full resolution) for reading scans."""
    import inspect
    aron_img = importlib.import_module("aron_img")
    assert inspect.signature(aron_img.fetch_image).parameters["level_offset"].default == 0
    assert inspect.signature(aron_img.fetch_scan).parameters["level_offset"].default == 0
    _, lo, _, _ = aron_img.parse_download_args("12345678-aaaa-bbbb-cccc-000000000001", ["5"])
    assert lo == 0


def test_ebadatelna_logs_retries_to_stderr(monkeypatch, capsys):
    """PR #47: eBadatelna reports retry reason, wait time, and attempt number on stderr."""
    import io, urllib.error
    ebadatelna = importlib.import_module("ebadatelna")

    class FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return b"ok"
        def geturl(self): return "https://example.test/ok"

    err = urllib.error.HTTPError("https://example.test", 503, "Service Unavailable", {}, io.BytesIO(b""))
    calls = iter([err, FakeResp()])
    def fake_open(req, timeout=90):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(ebadatelna.time, "sleep", lambda s: None)
    monkeypatch.setattr(ebadatelna._op, "open", fake_open)

    body, url = ebadatelna.get("https://example.test")
    assert body == "ok"
    assert url == "https://example.test/ok"
    stderr = capsys.readouterr().err
    assert "503" in stderr
    assert "2/4" in stderr


def test_aron_link_falls_back_to_published_when_no_tiles(tmp_path):
    """v0.12.4: ARON link falls back TILE -> PUBLISHED -> THUMBNAIL for volumes without tiles."""
    work = tmp_path / "pracovni"
    cache = work / ".cache_aron"
    cache.mkdir(parents=True)
    apu = "12345678-aaaa-bbbb-cccc-000000000002"
    dao_id = "dddddddd-1111-2222-3333-444444444445"
    pub_id = "99999999-aaaa-bbbb-cccc-000000000009"
    vol = {
        "id": apu,
        "name": "Fond: Dolní Lhota",
        "digitalObjects": [{
            "id": dao_id,
            "files": [
                {"id": pub_id, "type": "PUBLISHED", "order": 3, "referencedFile": "https://example.invalid/pub.jpg"},
            ],
        }],
    }
    (cache / f"{apu}.json").write_text(json.dumps(vol), encoding="utf-8")

    run = _run_in_place("aron_img.py", apu, "link", "3", "--engine-root", str(tmp_path), cwd=tmp_path)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao_id}/file/{pub_id}"


def test_aron_tile_fallback_uses_half_res_without_explicit_level_or_crop():
    """v0.12.4: tile fallback caps whole-page downloads at level >= 1 unless level or crop was explicit."""
    aron_img = importlib.import_module("aron_img")
    assert aron_img.tile_level(0, False, None) == 1
    assert aron_img.tile_level(0, True, None) == 0
    assert aron_img.tile_level(0, False, (0.0, 0.0, 0.5, 0.5)) == 0
    assert aron_img.tile_level(2, False, None) == 2


def test_kramerius_parenthesizes_query_rejects_unknown_flags_and_marks_private():
    """v0.12.4: kramerius wraps user query in parens, rejects typos, and labels non-public docs."""
    code = """
import io, json, runpy, sys, urllib.request
sys.path.insert(0, sys.argv[1])
import slusne
captured = {}
def fake_open(url, timeout=90):
    captured['url'] = url
    doc = {'PID': 'uuid:1', 'root_title': 'Lidové noviny', 'datum_str': '1935', 'details': '', 'dostupnost': 'private'}
    return io.BytesIO(json.dumps({'response': {'numFound': 1, 'docs': [doc]}, 'highlighting': {}}).encode('utf-8'))
urllib.request.urlopen = fake_open
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name='__main__')
print('CAPTURED_URL:' + captured['url'])
"""
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code, str(COMMON),
                          str(CZ / "kramerius.py"), 'text_ocr:"Novák" OR text_ocr:"Nowak"', "--all"],
                         capture_output=True, encoding="utf-8", timeout=20)
    assert run.returncode == 0, run.stderr
    import urllib.parse
    url_line = next(line for line in run.stdout.splitlines() if line.startswith("CAPTURED_URL:"))
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url_line.split("CAPTURED_URL:", 1)[1]).query)
    assert qs["q"][0].startswith('(text_ocr:"Novák" OR text_ocr:"Nowak") AND fedora.model:page')
    assert "PRIVATE (" in run.stdout

    bad = subprocess.run([sys.executable, "-I", "-X", "utf8", str(CZ / "kramerius.py"),
                          'text_ocr:"Novák"', "--bogus-flag"],
                         capture_output=True, encoding="utf-8", timeout=20)
    assert bad.returncode != 0


def test_brake_rechecks_stop_after_sleep_and_retries_save_permission_error(tmp_path, monkeypatch):
    """v0.12.4: brake re-checks stop after sleeping and retries os.replace on Windows PermissionError."""
    brake = importlib.import_module("brake")
    state_dir = tmp_path / "brake_state"
    state_dir.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(state_dir))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    host = "example-test-recheck.invalid"
    state_path = Path(brake._state_path(host))
    # Seed a future slot so wait_turn() sleeps, then simulate another process stopping the host during sleep.
    import time as _time
    now = _time.time()
    state_path.write_text(json.dumps({"dalsi_dotaz": now + 0.5, "stop": 0}), encoding="utf-8")

    def fake_sleep(_seconds):
        state_path.write_text(json.dumps({"dalsi_dotaz": now + 0.5, "stop": _time.time() + 300, "duvod": "HTTP 429"}), encoding="utf-8")

    monkeypatch.setattr(brake.time, "sleep", fake_sleep)
    with pytest.raises(brake.Stopped):
        brake.wait_turn(host)

    # _save retries os.replace on PermissionError
    attempts = {"n": 0}
    real_replace = brake.os.replace

    def flaky_replace(src, dst):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise PermissionError("file in use")
        return real_replace(src, dst)

    monkeypatch.setattr(brake.os, "replace", flaky_replace)
    monkeypatch.setattr(brake.time, "sleep", lambda _s: None)
    target = str(tmp_path / "state.json")
    brake._save(target, {"ok": True})
    assert attempts["n"] == 3
    assert json.loads(Path(target).read_text(encoding="utf-8")) == {"ok": True}


def test_ahmp_scan_mentions_new_permalink_format():
    """v0.12.4: ahmp_scan.py points to digi.ahmp.cz/pragapublica/permalink/<XID> instead of legacy query permalink."""
    src = (CZ / "ahmp_scan.py").read_text(encoding="utf-8")
    assert "https://digi.ahmp.cz/pragapublica/permalink/" in src
    assert "'permalink',f'https://katalog.ahmp.cz/pragapublica/permalink?xid=" not in src


