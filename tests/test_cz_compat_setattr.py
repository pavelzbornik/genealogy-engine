"""Setting an old Czech name on a cz adapter (e.g. monkeypatch.setattr in a test) sets the English one."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

MODULES = ["ebadatelna", "portafontium", "aron_img", "kramerius7", "folio", "parishes"]


def load(mod, monkeypatch):
    monkeypatch.setattr(sys, "argv", [f"{mod}.py", "info"])   # portafontium exits at import on a short argv
    return importlib.import_module(mod)


@pytest.mark.parametrize("mod", MODULES)
def test_monkeypatching_a_czech_name_patches_the_english_one(mod, monkeypatch):
    m = load(mod, monkeypatch)
    old, new = sorted(m._DEPRECATED.items())[0]
    original = vars(m)[new]
    sentinel = object()
    with pytest.MonkeyPatch.context() as mp:   # its own undo, not the autouse fixtures' patches
        with pytest.warns(DeprecationWarning):
            mp.setattr(m, old, sentinel)
        assert vars(m)[new] is sentinel and old not in vars(m)
        with pytest.warns(DeprecationWarning):
            mp.undo()
    assert vars(m)[new] is original


def test_patching_fary_by_its_old_name_keeps_writes_in_the_temp_dir(tmp_path, monkeypatch):
    parishes = load("parishes", monkeypatch)
    with pytest.warns(DeprecationWarning):
        monkeypatch.setattr(parishes, "SOUBOR", str(tmp_path / "fary.json"))
    parishes.save_parishes({"Vinice": {"fara": "Hořice"}})
    assert (tmp_path / "fary.json").exists()
