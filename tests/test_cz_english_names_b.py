"""English names in cz/portafontium.py and cz/aron_img.py, with the Czech names kept as deprecated aliases.

ahmp_parse.py, ahmp_scan.py and aron_search.py had no Czech identifiers or subcommands, so they need no test here.
The CLIs run in process through runpy on a copy of the script in tmp_path, so their pracovni/ cache lands in tmp_path;
the cache is filled beforehand and urlopen is stubbed to fail, so no test reaches the network.
"""
from __future__ import annotations

import importlib
import json
import runpy
import shutil
import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

CZ = ROOT / "engine" / "adapters" / "cz"

RENAMED = {
    "portafontium": {
        "ARCHIV": "ARCHIVE", "PAUZA": "PAUSE_S", "kniha_page": "book_page", "snimek": "fetch_scan",
        "fara": "parish_books", "obec": "place_books", "vypis_obec": "print_by_parish", "zkrat": "shorten",
        "svazek": "write_volume",
    },
    "aron_img": {
        "sken": "published_scan_url", "fetch_sken": "fetch_scan", "bez_snimku": "missing_scan",
        "SIT": "NETWORK_ERRORS", "chyba_archivu": "archive_error",
    },
}
PAIRS = [(mod, old, new) for mod, names in RENAMED.items() for old, new in sorted(names.items())]


def _import(mod, monkeypatch):
    # portafontium.py prints its help and exits at import when it gets no arguments
    monkeypatch.setattr(sys, "argv", [f"{mod}.py", "x"])
    return importlib.import_module(mod)


@pytest.mark.parametrize("mod,old,new", PAIRS)
def test_czech_name_is_a_deprecated_alias(mod, old, new, monkeypatch):
    m = _import(mod, monkeypatch)
    assert hasattr(m, new)
    with pytest.warns(DeprecationWarning, match=f"{mod}.{old} is deprecated, use {mod}.{new}"):
        assert getattr(m, old) is getattr(m, new)


@pytest.mark.parametrize("mod", sorted(RENAMED))
def test_unknown_name_still_raises_attribute_error(mod, monkeypatch):
    with pytest.raises(AttributeError):
        getattr(_import(mod, monkeypatch), "no_such_name")


@pytest.fixture
def run_cli(tmp_path, monkeypatch, capsys):
    """Run a copy of tools/<script> as __main__ with the given arguments; returns (exit message or None, stdout)."""
    def offline(*a, **k):
        raise AssertionError("a test reached the network")

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    monkeypatch.setattr(sys, "path", list(sys.path))
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)

    def run(script, *args):
        shutil.copy(CZ / script, tools / script)
        monkeypatch.setattr(sys, "argv", [script, *args])
        try:
            runpy.run_path(str(tools / script), run_name="__main__")
            code = None
        except SystemExit as e:
            code = e.code
        return code, capsys.readouterr().out

    return run


@pytest.mark.parametrize("cmd", ["scan", "snimek"])
def test_portafontium_scan_and_czech_alias_reject_a_bad_crop(cmd, run_cli):
    code, _ = run_cli("portafontium.py", cmd, "dolni-bela-17", "1", "out.jpg", "1,2")
    assert code == 'give crop "1,2" as four numbers x0,y0,x1,y1 (fractions 0-1)'


@pytest.mark.parametrize("cmd", ["parish", "fara", "place", "obec", "volume", "svazek"])
def test_portafontium_subcommand_and_czech_alias_without_argument_print_usage(cmd, run_cli):
    code, _ = run_cli("portafontium.py", cmd)
    assert "portafontium.py parish <parish>" in code


@pytest.mark.parametrize("cmd,word", [("volume", "print"), ("svazek", "vypis"), ("volume", "vypis")])
def test_portafontium_volume_print_and_czech_alias_keep_the_czech_keys(cmd, word, run_cli, tmp_path):
    cache = tmp_path / "pracovni" / ".cache_pf"
    cache.mkdir(parents=True)
    (cache / "dolni-bela-17.html").write_text(
        '<div class="field-label">Signatura:</div> <div class="field-items">17</div> </div>'
        '<a href="/iipimage/1/a"><img data-iip-path="/x/a.jp2"></a>', encoding="utf-8")
    code, out = run_cli("portafontium.py", cmd, "dolni-bela-17", word)
    assert code is None
    key, _, entry = out.partition(" ")
    assert key == "pf_dolni-bela-17"
    record = json.loads(entry)
    assert record["svazek"] == "17" and record["snimku"] == 1
    assert {"archiv", "portal", "svazek", "popis", "snimku", "url"} == set(record)


def test_portafontium_help_names_the_english_subcommands(run_cli):
    code, _ = run_cli("portafontium.py", "--help")
    for name in ("portafontium.py parish", "portafontium.py place", "portafontium.py scan", "portafontium.py volume",
                 "[preview]", "[print]"):
        assert name in code
    assert "Czech aliases" in code


@pytest.mark.parametrize("cmd", ["volume", "svazek"])
def test_aron_img_volume_and_czech_alias_write_the_czech_keys(cmd, run_cli, tmp_path, monkeypatch):
    apu = "abcdef12-0000-0000-0000-000000000000"
    cache = tmp_path / "proj" / "pracovni" / ".cache_aron"   # the cache lives in the --engine-root workspace
    cache.mkdir(parents=True)
    (cache / f"{apu}.json").write_text(json.dumps({
        "id": apu, "name": "Fond X: Kniha 5", "description": "Vinice",
        "digitalObjects": [{"id": "d", "files": [{"type": "TILE", "order": 1, "referencedFile": "u"}]}]}),
        encoding="utf-8")
    import engine.core.ref_data as ref_data
    calls = []
    monkeypatch.setattr(ref_data, "upsert_volume_engine", lambda root, key, entry: calls.append((key, entry)))
    code, out = run_cli("aron_img.py", apu, cmd, "--engine-root", str(tmp_path / "proj"))
    assert code == 0
    assert out.strip() == "abcdef12 -> Kniha 5"
    assert calls == [("abcdef12", {"archiv": "Fond X", "portal": "ARON", "svazek": "Kniha 5", "popis": "Vinice",
                                   "snimku": 1, "url": f"https://aron.vychodoceskearchivy.cz/apu/{apu}"})]


def test_aron_img_help_names_the_english_subcommands(run_cli):
    code, _ = run_cli("aron_img.py", "--help")
    for name in ("<apu_id> <scan> [level] [output.jpg]", "aron_img.py <apu_id> volume"):
        assert name in code
    assert "Czech alias" in code
