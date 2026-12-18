"""Offline unit tests for engine/adapters/cz/aron_img.py (scan links, link fixer, default resolution)."""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CZ_DIR = ROOT / "engine" / "adapters" / "cz"
COMMON_DIR = ROOT / "engine" / "adapters" / "common"
for _p in (str(ROOT), str(CZ_DIR), str(COMMON_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _files(kind, orders):
    return [
        {"id": f"{kind.lower()}-{n}", "type": kind, "order": n, "referencedFile": f"/ref/{kind.lower()}/{n}"}
        for n in orders
    ]


def _write_cached_volume(proj_root, apu, files, name="Fictional Parish N 1800-1850"):
    cache_dir = proj_root / "work" / ".cache_aron"
    cache_dir.mkdir(parents=True, exist_ok=True)
    vol = {"id": apu, "name": name, "digitalObjects": [{"id": "dao-" + apu[:4], "files": files}]}
    (cache_dir / f"{apu}.json").write_text(json.dumps(vol), encoding="utf-8")
    return vol


def _run_aron(*args, cwd):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(CZ_DIR), str(COMMON_DIR)])
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(CZ_DIR / "aron_img.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(cwd),
        env=env,
    )


def test_aron_link_prefers_tile_then_published_then_thumbnail(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.json").write_text(json.dumps({"layout": "english"}), encoding="utf-8")

    apu_tile = "aaaaaaaa-1111-4111-8111-111111111111"
    apu_pub = "bbbbbbbb-2222-4222-8222-222222222222"
    apu_thumb = "cccccccc-3333-4333-8333-333333333333"

    _write_cached_volume(
        proj, apu_tile,
        _files("PUBLISHED", [1, 2, 3]) + _files("THUMBNAIL", [1, 2, 3]) + _files("TILE", [1, 2, 3]),
    )
    _write_cached_volume(
        proj, apu_pub,
        _files("THUMBNAIL", [1, 2]) + _files("PUBLISHED", [1, 2]),
    )
    _write_cached_volume(
        proj, apu_thumb,
        _files("THUMBNAIL", [1]),
    )

    r_tile = _run_aron(apu_tile, "link", "2", "--engine-root", str(proj), cwd=tmp_path)
    assert r_tile.returncode == 0, r_tile.stderr
    assert r_tile.stdout.strip() == f"https://aron.vychodoceskearchivy.cz/apu/{apu_tile}/dao/dao-aaaa/file/tile-2"

    r_pub = _run_aron(apu_pub, "link", "1", "--engine-root", str(proj), cwd=tmp_path)
    assert r_pub.returncode == 0, r_pub.stderr
    assert r_pub.stdout.strip() == f"https://aron.vychodoceskearchivy.cz/apu/{apu_pub}/dao/dao-bbbb/file/published-1"

    r_thumb = _run_aron(apu_thumb, "link", "1", "--engine-root", str(proj), cwd=tmp_path)
    assert r_thumb.returncode == 0, r_thumb.stderr
    assert r_thumb.stdout.strip() == f"https://aron.vychodoceskearchivy.cz/apu/{apu_thumb}/dao/dao-cccc/file/thumbnail-1"

    r_miss = _run_aron(apu_tile, "link", "9", "--engine-root", str(proj), cwd=tmp_path)
    assert r_miss.returncode != 0
    assert "Scan 9 is not in the volume" in r_miss.stderr
    assert "1-3" in r_miss.stderr


def test_aron_fix_links_dry_run_and_apply(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.json").write_text(json.dumps({"layout": "english"}), encoding="utf-8")
    data_dir = proj / "data"
    data_dir.mkdir(parents=True)

    apu = "11111111-1111-4111-8111-111111111111"
    dao_id = "22222222-2222-4222-8222-222222222222"
    pub_id = "33333333-3333-4333-8333-333333333333"
    tile_id = "44444444-4444-4444-8444-444444444444"
    ok_tile_id = "55555555-5555-4555-8555-555555555555"
    unknown_id = "66666666-6666-4666-8666-666666666666"

    cache_dir = proj / "work" / ".cache_aron"
    cache_dir.mkdir(parents=True)
    vol = {
        "id": apu,
        "name": "Fictional Parish N 1800-1850",
        "digitalObjects": [{
            "id": dao_id,
            "files": [
                {"id": pub_id, "type": "PUBLISHED", "order": 20},
                {"id": tile_id, "type": "TILE", "order": 20},
                {"id": ok_tile_id, "type": "TILE", "order": 21},
            ],
        }],
    }
    (cache_dir / f"{apu}.json").write_text(json.dumps(vol), encoding="utf-8")

    old_url = f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao_id}/file/{pub_id}"
    new_url = f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao_id}/file/{tile_id}"
    ok_url = f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao_id}/file/{ok_tile_id}"
    unk_url = f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao_id}/file/{unknown_id}"

    rec_path = data_dir / "records.json"
    notes_path = data_dir / "notes.md"
    rec_orig = json.dumps({"a": old_url, "b": ok_url}, indent=2) + "\r\n"
    notes_orig = f"See {old_url} and {unk_url}\n"
    rec_path.write_bytes(rec_orig.encode("utf-8"))
    notes_path.write_bytes(notes_orig.encode("utf-8"))

    # Dry run: reports findings without modifying files
    r_dry = _run_aron("links", "--engine-root", str(proj), cwd=tmp_path)
    assert r_dry.returncode == 0, r_dry.stderr
    assert rec_path.read_bytes() == rec_orig.encode("utf-8")
    assert notes_path.read_bytes() == notes_orig.encode("utf-8")
    assert "to fix" in r_dry.stdout
    assert unknown_id in r_dry.stdout

    # Apply with --fix: rewrites PUBLISHED -> TILE and preserves CRLF/LF and unknown links
    r_fix = _run_aron("links", "--fix", "--engine-root", str(proj), cwd=tmp_path)
    assert r_fix.returncode == 0, r_fix.stderr
    rec_after = rec_path.read_bytes().decode("utf-8")
    notes_after = notes_path.read_bytes().decode("utf-8")
    assert new_url in rec_after and old_url not in rec_after and ok_url in rec_after
    assert rec_after.endswith("\r\n")
    assert new_url in notes_after and unk_url in notes_after

    # Second run finds nothing to fix
    r_again = _run_aron("links", "--engine-root", str(proj), cwd=tmp_path)
    assert r_again.returncode == 0, r_again.stderr
    assert "to fix" not in r_again.stdout


def test_aron_fix_links_accepts_fallback_links_and_handles_network_errors(tmp_path, monkeypatch, capsys):
    """Non-tiled PUBLISHED/THUMBNAIL links count as valid (I1), root= uses that cache (M3), and fetch errors don't abort (M2)."""
    aron_img = importlib.import_module("aron_img")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.json").write_text(json.dumps({"layout": "english"}), encoding="utf-8")
    (proj / "data").mkdir()

    apu_pub = "aaaaaaaa-1111-4111-8111-111111111111"
    dao_pub = "bbbbbbbb-2222-4222-8222-222222222222"
    pub_id = "cccccccc-3333-4333-8333-333333333333"
    apu_err = "dddddddd-4444-4444-8444-444444444444"
    dao_err = "eeeeeeee-5555-4555-8555-555555555555"
    err_file = "ffffffff-6666-4666-8666-666666666666"

    cache_dir = proj / "work" / ".cache_aron"
    cache_dir.mkdir(parents=True)
    vol = {
        "id": apu_pub,
        "name": "Fictional Non-Tiled Parish",
        "digitalObjects": [{"id": dao_pub, "files": [{"id": pub_id, "type": "PUBLISHED", "order": 1}]}],
    }
    (cache_dir / f"{apu_pub}.json").write_text(json.dumps(vol), encoding="utf-8")

    pub_url = f"https://aron.vychodoceskearchivy.cz/apu/{apu_pub}/dao/{dao_pub}/file/{pub_id}"
    err_url_1 = f"https://aron.vychodoceskearchivy.cz/apu/{apu_err}/dao/{dao_err}/file/{err_file}"
    err_url_2 = f"https://aron.vychodoceskearchivy.cz/apu/{apu_err}/dao/{dao_err}/file/11111111-6666-4666-8666-666666666666"
    (proj / "data" / "notes.md").write_text(f"{pub_url}\n{err_url_1}\n{err_url_2}\n", encoding="utf-8")

    fetch_calls = []

    def fake_get(url, binary=False, tries=4):
        fetch_calls.append(url)
        raise aron_img.urllib.error.URLError("offline")

    monkeypatch.setattr(aron_img, "get", fake_get)
    result = aron_img.fix_links(apply=False, root=str(proj))
    out = capsys.readouterr().out
    assert result["ok"] == 1
    assert result["fixed"] == 0
    assert result["unknown"] == []
    assert len(result["unreachable"]) == 2
    assert len(fetch_calls) == 1   # failed volume is memoized, not retried per link
    assert "1 valid" in out and "2 unreachable" in out and "not found in volume" not in out


def test_aron_default_resolution_is_full_and_override_works():
    aron_img = importlib.import_module("aron_img")
    apu = "aaaaaaaa-1111-4111-8111-111111111111"

    n, lo, out, crop = aron_img.parse_download_args(apu, ["5"])
    assert (n, lo, out, crop) == (5, 0, "aaaaaaaa_0005.jpg", None)

    n, lo, out, crop = aron_img.parse_download_args(apu, ["5", "1", "out.jpg", "0.1,0.2,0.8,0.9"])
    assert (n, lo, out, crop) == (5, 1, "out.jpg", (0.1, 0.2, 0.8, 0.9))

    n, lo, out, crop = aron_img.parse_download_args(apu, ["5", "2"])
    assert (n, lo, out, crop) == (5, 2, "aaaaaaaa_0005.jpg", None)
