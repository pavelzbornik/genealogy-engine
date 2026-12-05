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


def test_aron_volume_command_writes_one_volume(workspace, tmp_path):
    # aron_img keeps its volume cache beside the adapters folder, so run a copy to keep the cache in tmp_path.
    adapters = tmp_path / "adapters" / "cz"
    adapters.mkdir(parents=True)
    shutil.copyfile(CZ / "aron_img.py", adapters / "aron_img.py")
    cache = tmp_path / "adapters" / "pracovni" / ".cache_aron"
    cache.mkdir(parents=True)
    apu = "12345678-aaaa-bbbb-cccc-000000000000"
    (cache / f"{apu}.json").write_text(json.dumps({"id": apu, "name": "Fond: Horní Lhota"}), encoding="utf-8")
    code = ("import runpy, sys\n"
            "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
            "sys.argv = sys.argv[3:]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")

    run = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code, str(COMMON), str(ROOT),
                          str(adapters / "aron_img.py"), apu, "volume", "--engine-root", workspace.root],
                         capture_output=True, encoding="utf-8", timeout=60)

    assert run.returncode == 0, run.stderr
    assert read_json(workspace.volumes_path())["12345678"]["title"] == "Horní Lhota"
    assert read_json(workspace.volumes_path())["12345678"]["archive"] == "Fond"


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
