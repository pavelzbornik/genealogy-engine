"""The site builds in isolation from the workspace and the rest of the engine."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core import deploy, invites  # noqa: E402
from engine.core.storage import CanonicalStore  # noqa: E402


@pytest.fixture
def staged(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    store = CanonicalStore(str(ws))
    store.save_project({"id": "test", "locale": "en", "site": {"auth_mode": "netlify-invites"}})
    (ws / "data").mkdir()
    invites.add(ws, "Reader", "2026-01-01")
    source = tmp_path / "engine" / "web"
    shutil.copytree(ROOT / "engine/web", source, ignore=shutil.ignore_patterns(
        "node_modules", ".astro", "dist*", "netlify", ".static-build.json", ".env*", "books"))
    shutil.copytree(ROOT / "engine/ontology", source.parent / "ontology")
    for folder in (source, source.parent, source.parent / "ontology"):
        (folder / "private.json").write_text("private", encoding="utf-8")
    stage = tmp_path / "isolated" / "web"
    stage.mkdir(parents=True)
    with monkeypatch.context() as patch:
        patch.setattr(deploy.subprocess, "run", lambda *args, **kwargs: None)
        patch.setattr(deploy, "_bundle_books", lambda *_: [])
        deploy._build_library(ws, source, stage)
    return stage


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_staged_site_loads_its_year_words_and_glossary(staged):
    result = subprocess.run(["node", "--input-type=module", "-e",
                             "import './src/lib/db.ts'; import './src/lib/glossary.ts';"],
                            cwd=staged, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def check_imports(staged):
    imports = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|(?:require|new URL)\(\s*)['"`](\.\.?/[^'"`]+)['"`]""")
    for file in staged.rglob("*"):
        if file.suffix not in (".astro", ".ts", ".js", ".mjs", ".jsx", ".tsx", ".cjs", ".mts") or ".test." in file.name:
            continue
        text = file.read_text(encoding="utf-8")
        if file.is_relative_to(staged / "src"):
            # The reader probes workspace locations only when no explicit database or media root was set.
            if file == staged / "src/lib/database/access.ts":
                text = re.sub(r"path\.resolve\(process\.cwd\(\), '[.][.]'[^)]*\)", "", text)
            assert not re.search(r"""\b(?:join|resolve|readFileSync|readFile)\([^)]*['"`]\.\.(?:/|['"`])""", text), file
        for name in imports.findall(text):
            target = (file.parent / name).resolve()
            # Pagefind generates its own modules beside the search script.
            if file.name == "pagefind-search.js" and name in {
                    "./pagefind.js.native.js", "./searchLetters.js", "./pages.js", "./spellings.js", "./words-${initial}.js"}:
                continue
            assert target.is_relative_to(staged.parent) and target.is_file(), (file.name, name)


def test_relative_imports_stay_in_the_staged_files(staged):
    check_imports(staged)


@pytest.mark.parametrize("suffix", [".tsx", ".jsx", ".cjs", ".mts", ".ts"])
def test_new_dependencies_outside_the_stage_fail_the_check(staged, suffix):
    source = "path.join(import.meta.dirname, '..', 'extra.json')" if suffix == ".ts" else "import '../../../outside.js'"
    (staged / "src" / ("extra" + suffix)).write_text(source, encoding="utf-8")
    with pytest.raises(AssertionError):
        check_imports(staged)


def test_the_ontology_cannot_be_written_into_the_shared_work_folder(tmp_path):
    stage = tmp_path / "work" / "web"
    stage.mkdir(parents=True)
    with pytest.raises(deploy.DeployError, match="isolated"):
        deploy._build_library(tmp_path, ROOT / "engine/web", stage)


def test_staging_excludes_private_files_and_published_assets(staged):
    assert not list(staged.parent.rglob("private.json"))
    assert not (staged / "dist-static").exists()
    assert not (staged / "public").exists()
    assert not (staged / "data").exists()
