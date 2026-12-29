"""Both build definitions must name every runtime asset explicitly."""
import json
import sys
from pathlib import Path

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.extract import PYPROJECT_TOML


@pytest.mark.parametrize("config", [(ROOT / "pyproject.toml").read_text(encoding="utf-8"),
                                    PYPROJECT_TOML], ids=["checkout", "standalone"])
def test_wheel_runtime_assets(config):
    engine = ROOT / "engine"
    manifest = engine / "skills/manifest.json"
    expected = {manifest}
    for skill in json.loads(manifest.read_text(encoding="utf-8"))["skills"]:
        directory = manifest.parent / skill["name"]
        expected.add(directory / "SKILL.md")
        expected.update(p for p in directory.rglob("*") if p.is_file())
    for pattern in ("desk/*.html", "desk/*.css", "desk/*.js", "ontology/**/*.json",
                    "adapters/*/*.json", "adapters/*/*.tsv", "web/src/data/geo/*.json"):
        expected.update(engine.glob(pattern))

    settings = tomllib.loads(config)["tool"]["setuptools"]
    assert set(settings["package-data"]["engine"]) == {
        p.relative_to(engine).as_posix() for p in expected
    }
    assert settings["include-package-data"] is False
    assert "engine.web*" in settings["packages"]["find"]["exclude"]
