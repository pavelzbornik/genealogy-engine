"""English names in the common/ modules besides brake, with the Czech names kept as deprecated aliases."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.common  # noqa: E402,F401  (puts common/ on sys.path)

RENAMED = {
    "cache": {
        "KOREN": "ROOT_DIR", "PRIPONY": "EXTENSIONS", "cesta": "cache_path", "pripona": "extension_of",
        "cely": "is_complete", "cely_soubor": "is_complete_file", "klic_url": "url_key", "najdi_url": "find_url",
        "uloz_url": "save_url", "uklid": "cleanup", "uloz": "save", "odvod": "derive",
        "klic_ebadatelna": "ebadatelna_key", "z_prohlizece": "from_viewer", "dlazdice_z_prohlizece": "viewer_tiles",
        "urovne": "zoom_levels", "sloz_z_prohlizece": "assemble_from_viewer", "NAHLED_PX": "PREVIEW_PX",
    },
    "json_lock": {
        "CEKAT_S": "STALE_LOCK_S", "zamceno": "locked", "zapis_text": "write_text", "vychozi": "default_dumps",
        "uprav_json": "update_json", "prenes_zmeny": "carry_changes",
    },
    "crop": {"KONTRAST": "CONTRAST_ARGS"},
    "network_guard": {
        "ARCHIVY": "ARCHIVE_SITES", "RADA": "ADVICE", "RADA_WEBFETCH": "ADVICE_WEBFETCH", "VOLNE": "UNBRAKED",
        "archiv": "is_archive", "posoudit": "judge", "bez_textu": "without_quoted_text",
    },
    "command_guard": {"duvod": "reason"},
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


@pytest.fixture
def cache_root(tmp_path, monkeypatch):
    cache = importlib.import_module("cache")
    monkeypatch.setattr(cache, "ROOT_DIR", str(tmp_path))
    return cache


@pytest.mark.parametrize("cmd", ["status", "stav"])
def test_cache_status_and_czech_alias(cmd, cache_root, capsys):
    cache_root.main([cmd])
    assert " 0 files, 0 MB of " in capsys.readouterr().out


@pytest.mark.parametrize("cmd", ["find", "najdi"])
def test_cache_find_and_czech_alias_exit_1_when_missing(cmd, cache_root):
    with pytest.raises(SystemExit) as exc:
        cache_root.main([cmd, "https://ebadatelna.soapraha.cz/d/123/4"])
    assert exc.value.code == 1


@pytest.mark.parametrize("flag", ["--preview", "--nahled"])
def test_cache_preview_flag_and_czech_alias_need_a_file(flag, cache_root):
    with pytest.raises(SystemExit) as exc:
        cache_root.main(["find", "https://ebadatelna.soapraha.cz/d/123/4", flag])
    assert str(exc.value).startswith(f"{flag} needs a file")


@pytest.mark.parametrize("cmd", ["from-chrome", "z-chromu"])
def test_cache_from_chrome_and_czech_alias_check_their_arguments(cmd, cache_root):
    with pytest.raises(SystemExit) as exc:
        cache_root.main([cmd, "https://example.org/not-a-viewer", "x", "100x100"])
    assert str(exc.value).startswith("usage: cache.py from-chrome")


def test_cache_help_names_the_english_subcommands(cache_root):
    with pytest.raises(SystemExit) as exc:
        cache_root.main(["--help"])
    text = str(exc.value)
    for name in ("cache.py status", "cache.py save", "cache.py find", "cache.py from-chrome", "--preview", "--full"):
        assert name in text
    assert "Czech aliases" in text


def test_network_guard_still_denies_curl_to_an_archive():
    hs = importlib.import_module("network_guard")
    assert hs.judge("Bash", "curl https://www.mza.cz/x", ".") == "curl straight to the web"
    assert hs.judge("Bash", "python3 -I tools/brake.py curl https://www.mza.cz/x", ".") is None


def test_windows_guard_still_denies_a_python_heredoc():
    hp = importlib.import_module("command_guard")
    assert "heredoc" in hp.reason("Bash", "python - <<'EOF'\nprint(1)\nEOF")


def test_update_json_still_accepts_the_czech_serializuj_keyword(tmp_path):
    json_lock = importlib.import_module("json_lock")
    target = tmp_path / "x.json"
    with pytest.warns(DeprecationWarning, match="json_lock.update_json.serializuj=. is deprecated, use serialize="):
        json_lock.update_json(str(target), lambda d: d.update({"a": 1}), serializuj=lambda d: "custom\n")
    assert target.read_text(encoding="utf-8") == "custom\n"


def test_fary_save_writes_through_zamek(tmp_path, monkeypatch):
    import engine.adapters.cz  # noqa: F401  (puts cz/ on sys.path)
    parishes = importlib.import_module("parishes")
    monkeypatch.setattr(parishes, "DATA_FILE", str(tmp_path / "fary.json"))
    parishes.save_parishes({"Vinice": {"fara": "Hořice"}})
    assert '"fara": "Hořice"' in (tmp_path / "fary.json").read_text(encoding="utf-8")


SLUSNE_OLD_KWARGS = [
    ("brake", "wait_turn", {"url_nebo_host": "localhost", "obrazek": False}),
    ("brake", "stop_site", {"host": "localhost", "duvod": "x"}),
    ("brake", "check_response", {"host": "localhost", "status": 200, "obrazek": False, "telo": None, "cesta": "/"}),
    ("brake", "count_image", {"host": "localhost", "velikost": 1, "z_disku": True}),
    ("cache", "cache_path", {"klic": "a/b"}),
    ("cache", "is_complete", {"data": b"x", "delka": 1}),
    ("cache", "save_url", {"url": "https://example.org/a.jpg", "data": b"x", "delka": 1}),
    ("cache", "ebadatelna_key", {"druh": "d", "xid": "1", "n": 2}),
    ("cache", "from_viewer", {"adresa": "https://example.org/"}),
    ("json_lock", "carry_changes", {"puvodni": {}, "nove": {}}),
]


@pytest.mark.parametrize("mod,func,kwargs", SLUSNE_OLD_KWARGS, ids=[f"{m}.{f}" for m, f, _ in SLUSNE_OLD_KWARGS])
def test_public_functions_still_accept_the_czech_keyword_names(mod, func, kwargs):
    import engine.adapters.common.brake  # noqa: F401  (same module object as "brake" below)
    fn = getattr(importlib.import_module(mod), func)
    with pytest.warns(DeprecationWarning, match=rf"{mod}\.{func}\(\w+=\) is deprecated, use \w+="):
        fn(**kwargs)


def test_old_and_new_keyword_together_is_an_error():
    cache = importlib.import_module("cache")
    with pytest.raises(TypeError), pytest.warns(DeprecationWarning):
        cache.cache_path(klic="a", key="b")


@pytest.mark.parametrize("mod,old,new", [("brake", "_slozka", "_state_dir"), ("cache", "KOREN", "ROOT_DIR"),
                                         ("json_lock", "CEKAT_S", "STALE_LOCK_S"), ("crop", "KONTRAST", "CONTRAST_ARGS"),
                                         ("network_guard", "RADA", "ADVICE"), ("command_guard", "duvod", "reason")])
def test_monkeypatching_a_czech_name_patches_the_english_one(mod, old, new):
    m = importlib.import_module(mod)
    original = getattr(m, new)
    sentinel = object()
    with pytest.MonkeyPatch.context() as mp:   # its own undo, not the autouse fixtures' patches
        with pytest.warns(DeprecationWarning):
            mp.setattr(m, old, sentinel)
        assert getattr(m, new) is sentinel and old not in vars(m)
        with pytest.warns(DeprecationWarning):
            mp.undo()
    assert getattr(m, new) is original


COMMON = ["brake", "cache", "json_lock", "crop", "network_guard", "command_guard"]
ALL_DEPRECATED = [(mod, old, new) for mod in COMMON
                  for old, new in sorted(importlib.import_module(mod)._DEPRECATED.items())]


@pytest.mark.parametrize("mod,old,new", ALL_DEPRECATED)
def test_every_deprecated_entry_resolves_to_its_english_name(mod, old, new):
    m = importlib.import_module(mod)
    assert new in vars(m) and old not in vars(m)
    with pytest.warns(DeprecationWarning):
        assert getattr(m, old) is vars(m)[new]


@pytest.mark.parametrize("args", [["--nahled", "p.jpg", "najdi"], ["najdi", "--preview", "p.jpg"]])
def test_cache_flags_may_come_before_or_after_a_czech_subcommand(args, cache_root):
    with pytest.raises(SystemExit) as exc:
        cache_root.main([*args, "https://ebadatelna.soapraha.cz/d/123/4"])
    assert exc.value.code == 1   # reached "find" and found nothing, instead of printing the usage


def test_update_json_still_accepts_the_czech_zmena_keyword(tmp_path):
    json_lock = importlib.import_module("json_lock")
    with pytest.warns(DeprecationWarning, match=r"json_lock\.update_json\(zmena=\) is deprecated, use change="):
        json_lock.update_json(str(tmp_path / "x.json"), zmena=lambda d: d.update({"a": 1}))
    assert '"a": 1' in (tmp_path / "x.json").read_text(encoding="utf-8")
