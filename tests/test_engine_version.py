"""The CLI, installed metadata and publication credits share one engine version."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # pytest's TOML reader on older Python

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine
from engine.__main__ import build_parser
from engine.core.publication_package import package
from engine.extract import extract_engine_repo
from test_publication_package import _approved, renderer  # noqa: F401


def test_engine_version_is_a_numeric_semver_triple():
    parts = engine.__version__.split(".")
    assert len(parts) == 3
    assert all(re.fullmatch(r"0|[1-9][0-9]*", part) for part in parts)


def test_version_without_a_workspace(tmp_path):
    for options in ([], ["--root", "missing", "--db", "other.sqlite"]):
        result = subprocess.run(
            [sys.executable, "-I", "-S", str(ROOT / "cli.py"), *options, "--version"],
            cwd=tmp_path, text=True, capture_output=True,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"genealogy-engine {engine.__version__}\n"
        assert result.stderr == ""
        assert not list(tmp_path.iterdir())


def test_global_help_and_existing_abbreviations():
    parser = build_parser()
    assert "--version" in parser.format_help()
    args = parser.parse_args(["--ro", "tree", "export", "chart", "couple", "P1",
                              "--v", "wings", "-o", "chart.html"])
    assert (args.root, args.variant) == ("tree", "wings")
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["sync", "--version"])
    assert exc.value.code == 2


def test_both_distributions_read_the_version_from_their_own_source(tmp_path):
    standalone = tmp_path / "standalone"
    extract_engine_repo(str(ROOT), str(standalone))
    for root in (ROOT, standalone):
        config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        assert "version" not in config["project"]
        assert "version" in config["project"]["dynamic"]
        assert config["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "engine.__version__"}
        # The CLI imports the census calendar before parsing any options.
        assets = config["tool"]["setuptools"]["package-data"]["engine"]
        assert any(Path("ontology/census_years.json").match(pattern) for pattern in assets)

    # A standalone checkout can advance independently of the extracting interpreter.
    init = standalone / "engine" / "__init__.py"
    init.write_text(init.read_text(encoding="utf-8").replace(engine.__version__, "7.12.34"), encoding="utf-8")
    result = subprocess.run([sys.executable, "-E", "-S", "-m", "engine", "--version"],
                            cwd=standalone, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "genealogy-engine 7.12.34\n"


def test_edition_records_the_engine_version(tmp_path, renderer):
    out, _ = _approved(tmp_path)
    edition = Path(package(out, tmp_path / "editions")["path"])
    index = json.loads((edition / "manifest.json").read_text(encoding="utf-8"))
    assert index["edition"]["engine_version"] == engine.__version__
