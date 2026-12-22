"""Czech chart labels read correctly with names in the base form: the engine never declines a name."""
from __future__ import annotations

import importlib
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

MODULES = ("ancestor_fan", "couple_chart", "descendant_fan", "descendant_layout", "hourglass", "lifelines",
           "wing_layout")
NAME_SLOT = r"\{(?:given|name|names|partner|surname|a|b)\}"
# A name right after one of these words would need the genitive or the instrumental.
GOVERNED = re.compile(r"\b(?:osoby|osobou|páru|s|od|sňatek)\s+" + NAME_SLOT, re.I)
# "v 4 generacích" needs "ve", and "v 3 generace" needs another case, so counts do not follow a preposition.
COUNT = re.compile(r"\bve?\s+\{(?:n|gens)\}", re.I)


def czech_labels():
    for module in MODULES:
        mod = importlib.import_module(f"engine.core.{module}")
        for table in vars(mod).values():
            if isinstance(table, dict) and isinstance(table.get("cs"), dict):
                for key, text in table["cs"].items():
                    if isinstance(text, str):
                        yield module, key, text


def test_every_chart_module_is_covered():
    assert {module for module, _, _ in czech_labels()} == set(MODULES)


@pytest.mark.parametrize("module,key,text", list(czech_labels()))
def test_labels_never_govern_a_name_or_a_count(module, key, text):
    assert not GOVERNED.search(text), f"{module}.{key}: {text}"
    assert not COUNT.search(text), f"{module}.{key}: {text}"
