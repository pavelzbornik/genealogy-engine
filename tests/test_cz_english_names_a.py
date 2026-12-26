"""English names in cz/ebadatelna, anno, anno_snap and matricula_img, with the Czech CLI spellings kept as aliases.

anno.py and anno_snap.py exit at import when argv is short (and anno_snap runs its whole job at import), so they get
no deprecated-alias block; anno is imported here with a harmless argv and anno_snap is only run through --help.
"""
from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

CZ = ROOT / "engine" / "adapters" / "cz"

RENAMED = {
    "ebadatelna": {
        "NEEXISTUJE": "MISSING_PAGE_MARK", "PAUZA": "PAUSE_S", "Chyba": "ToolError", "udrzba": "maintenance_hint",
        "roky": "years", "bez_diakritiky": "strip_diacritics", "radky": "info_rows", "lokality": "localities",
        "stranka": "fetch_page", "hledat": "find_localities", "matriky": "list_registers", "radek_matriky": "register_row",
        "rozmer": "dimensions", "odkaz": "scan_link", "snimek": "save_scan", "zapis_svazek": "write_volume",
        "zkrat": "shorten", "svazek": "volume", "a_svazek": "a_volume", "PRIKAZY": "COMMANDS",
    },
}
PAIRS = [(mod, old, new) for mod, names in RENAMED.items() for old, new in sorted(names.items())]


@pytest.mark.parametrize("mod,old,new", PAIRS)
def test_czech_name_is_a_deprecated_alias(mod, old, new):
    m = importlib.import_module(mod)
    assert hasattr(m, new)
    with pytest.warns(DeprecationWarning, match=f"{mod}.{old} is deprecated, use {mod}.{new}"):
        assert getattr(m, old) is getattr(m, new)


@pytest.mark.parametrize("mod", sorted(RENAMED))
def test_unknown_name_still_raises_attribute_error(mod):
    with pytest.raises(AttributeError):
        getattr(importlib.import_module(mod), "no_such_name")


# ---------- ebadatelna CLI ----------

@pytest.fixture
def ebad():
    return importlib.import_module("ebadatelna")


@pytest.mark.parametrize("cmd", ["scan", "snimek", "a-scan", "a-snimek", "volume", "svazek", "a-volume", "a-svazek"])
def test_ebadatelna_id_commands_and_czech_aliases_check_the_id(cmd, ebad):
    with pytest.raises(ebad.ToolError, match='the id must be a number \\(got "x"\\)'):
        ebad.main([cmd, "x", "1", "out.jpg"])


@pytest.mark.parametrize("cmd", ["registers", "matriky"])
def test_ebadatelna_registers_and_czech_alias_refuse_a_numeric_locality(cmd, ebad, monkeypatch):
    monkeypatch.setattr(ebad, "get", lambda *a, **k: pytest.fail("no network"))
    with pytest.raises(ebad.ToolError, match="no numeric locality ids.*from `search`"):
        ebad.main([cmd, "123"])


@pytest.mark.parametrize("cmd", ["search", "hledat"])
def test_ebadatelna_search_and_czech_alias_list_matches(cmd, ebad, monkeypatch, capsys):
    monkeypatch.setattr(ebad, "_search_page", lambda: (["Kladno - obec Kladno - okres Kladno", "Most"], "", ""))
    ebad.main([cmd, "kladno"])
    assert capsys.readouterr().out == "Kladno - obec Kladno - okres Kladno\n"


@pytest.mark.parametrize("opt", ["preview", "nahled"])
def test_ebadatelna_preview_option_and_czech_alias_are_not_taken_as_a_crop(opt, ebad, tmp_path):
    with pytest.raises(ebad.ToolError, match='crop "0,0,2,2" must be'):
        ebad.main(["scan", "1", "1", str(tmp_path / "o.jpg"), opt, "0,0,2,2"])


def test_ebadatelna_help_names_the_english_subcommands(ebad):
    with pytest.raises(SystemExit) as exc:
        ebad.main([])
    text = str(exc.value)
    for name in ("ebadatelna.py search", "ebadatelna.py registers", "ebadatelna.py scan", "ebadatelna.py volume",
                 "ebadatelna.py a-scan", "ebadatelna.py a-volume", "[preview]"):
        assert name in text
    assert "Czech aliases" in text


# ---------- anno ----------

@pytest.fixture
def anno(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["anno.py", "x"])   # the import-time usage check needs an argument
    sys.modules.pop("anno", None)
    mod = importlib.import_module("anno")
    calls = []
    monkeypatch.setattr(mod, "search", lambda *a: calls.append(a))
    mod.calls = calls
    return mod


@pytest.mark.parametrize("flag", ["--casualties", "--ztraty"])
def test_anno_casualties_flag_and_czech_alias_query_the_casualty_lists(flag, anno):
    anno.main(["Novak", "1914", "1919", flag], {})
    assert [c[-1] for c in anno.calls] == ["vll", "vlv", "nvv"]
    assert all(c[0] == "Novak" for c in anno.calls)


def test_anno_help_names_the_english_flag():
    r = subprocess.run([sys.executable, str(CZ / "anno.py"), "--help"], capture_output=True, text=True)
    assert "--casualties" in r.stderr and "Czech alias" in r.stderr


# ---------- matricula_img ----------

@pytest.mark.parametrize("opt", ["preview", "nahled"])
def test_matricula_preview_and_czech_alias_resize(opt, monkeypatch, tmp_path, capsys):
    mi = importlib.import_module("matricula_img")
    runs = []

    class Resp:
        def read(self):
            return b"\xff\xd8\xffjpeg\xff\xd9"

    monkeypatch.setattr(mi, "book", lambda url: (["http://hosted-images.matricula-online.eu/1.jpg"], ["L1"]))
    monkeypatch.setattr(mi.brake, "check_banned", lambda host, url: None)

    def public_scan(request, **kwargs):
        assert request.full_url == "https://hosted-images.matricula-online.eu/1.jpg"
        return Resp()

    monkeypatch.setattr(mi.urllib.request, "urlopen", public_scan)
    monkeypatch.setattr(mi.shutil, "which", lambda name: "magick")
    monkeypatch.setattr(mi.subprocess, "run", lambda cmd, check: runs.append(cmd))
    out = str(tmp_path / "o.jpg")
    monkeypatch.setattr(sys, "argv", ["matricula_img.py", "https://data.matricula-online.eu/book", "1", out, opt])
    mi.main()
    assert runs == [["magick", out, "-resize", "25%", out]]


@pytest.mark.parametrize("rest", [["info"], ["1", "out.jpg"]])
def test_matricula_img_requires_consent(rest, monkeypatch, capsys, tmp_path):
    from engine.adapters.common import sources

    mi = importlib.import_module("matricula_img")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mi.urllib.request, "urlopen", lambda *a, **k: pytest.fail("contacted the site"))
    monkeypatch.setattr(sys, "argv", ["matricula_img.py", "https://data.matricula-online.eu/en/demo/book-1/?pg=2", *rest])
    with pytest.raises(SystemExit) as exc:
        mi.main()
    assert exc.value.code == 3
    assert sources.SOURCES["matricula"].ban_message in capsys.readouterr().err


def test_matricula_direct_scan_checks_consent_and_jpeg(monkeypatch, tmp_path):
    mi = importlib.import_module("matricula_img")
    image = "https://hosted-images.matricula-online.eu/1.jpg"
    out = tmp_path / "scan.jpg"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["matricula_img.py", image, "image", str(out)])
    monkeypatch.setattr(mi.urllib.request, "urlopen", lambda *args, **kwargs: pytest.fail("no permission"))
    with pytest.raises(SystemExit) as exc:
        mi.main()
    assert exc.value.code == 3
    monkeypatch.setattr(mi.brake, "check_banned", lambda host, url: None)
    import io
    monkeypatch.setattr(mi.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(b"blocked"))
    with pytest.raises(SystemExit):
        mi.main()
    assert not out.exists()
    jpeg = b"\xff\xd8\xffscan\xff\xd9"
    monkeypatch.setattr(mi.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(jpeg))
    mi.main()
    assert out.read_bytes() == jpeg


def test_matricula_usage_names_the_english_option():
    doc = importlib.import_module("matricula_img").__doc__
    assert "[preview]" in doc and "Czech alias" in doc


# anno_snap.py has no Czech subcommand or flag; it runs its whole job at import, so only --help is checked.
def test_anno_snap_help_still_works():
    r = subprocess.run([sys.executable, str(CZ / "anno_snap.py"), "--help"], capture_output=True, text=True)
    assert r.returncode == 1 and "Usage: anno_snap.py" in r.stderr
