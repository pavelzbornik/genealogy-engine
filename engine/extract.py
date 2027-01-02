"""Standalone package extractor and privacy gate for `genealogy-engine`."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SKIP_DIRS = {"node_modules", "dist", "dist-static", ".astro", "__pycache__", ".git", ".pytest_cache"}
TEXT_EXTS = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".astro", ".json", ".md", ".toml", ".css", ".html", ".txt"}

# Patterns that must never leak into the public genealogy-engine repository. They name family places
# and hosts, so they live in a private file outside the repo: the path in GENEALOGY_PRIVATE_PATTERNS,
# or ~/.config/genealogy-engine/private-patterns.txt. One regex per line; blank lines and # comments
# are skipped. Without the file the scan finds nothing.
PRIVATE_PATTERNS_ENV = "GENEALOGY_PRIVATE_PATTERNS"
DEFAULT_PRIVATE_PATTERNS_FILE = Path.home() / ".config" / "genealogy-engine" / "private-patterns.txt"


def private_patterns() -> List[str]:
    """The blocklist regexes from the private patterns file, or none when it does not exist.

    Any other read error propagates, so a misconfigured path never passes as a clean scan."""
    path = Path(os.environ.get(PRIVATE_PATTERNS_ENV) or DEFAULT_PRIVATE_PATTERNS_FILE)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]


# Allowed exceptions: the public owner name in package URLs and the license
ALLOWED_LINE_PATTERNS = [
    r"github\.com/pavelzbornik/genealogy-engine",
    r"^\s*Copyright \(c\) \d{4} Pavel Zborn[ií]k\s*$",
]

STANDALONE_TEST_FILES = [
    "tests/test_engine_core.py",
    "tests/test_engine_backfill.py",
    "tests/test_fr_adapters.py",
    "tests/test_import_gedcom.py",
    "tests/test_skills_sync.py",
]

PYPROJECT_TOML = """[build-system]
requires = ["setuptools>=61.0"]
build-backend = "setuptools.build_meta"

[project]
name = "genealogy-engine"
dynamic = ["version"]
description = "Git-friendly genealogy data engine with a reasoner and regional archive adapters. The Astro website is available separately."
readme = "README.md"
license = {text = "MIT"}
requires-python = ">=3.9"
dependencies = []

[project.scripts]
genealogy-engine = "engine.__main__:main"

[tool.setuptools]
include-package-data = false

[tool.setuptools.dynamic]
version = {attr = "engine.__version__"}

[tool.setuptools.packages.find]
include = ["engine*"]
exclude = ["engine.web*"]

[tool.setuptools.package-data]
engine = [
    "adapters/cz/mvcr_orp_map.json", "adapters/cz/ontology.json",
    "adapters/fr/ad38.tsv", "adapters/fr/ad69-73.tsv", "adapters/fr/ontology.json",
    "adapters/global/ontology.json", "adapters/it/ontology.json",
    "desk/desk.css", "desk/desk.js", "desk/index.html", "desk/labels.js", "desk/tree.js", "desk/evidence.js", "desk/profile.js",
    "ontology/census_years.json", "ontology/core.json", "ontology/glossary.json",
    "ontology/coverage/cs.json", "ontology/coverage/de.json", "ontology/coverage/en.json",
    "ontology/coverage/fr.json", "ontology/coverage/it.json", "ontology/coverage/la.json",
    "ontology/mobility.json", "ontology/year_spans.json", "ontology/year_words.json",
    "skills/manifest.json",
    "skills/archives-at/SKILL.md", "skills/archives-at/sources.md",
    "skills/archives-cz/SKILL.md", "skills/archives-cz/indexes.md",
    "skills/archives-cz/deaths.md",
    "skills/archives-de/SKILL.md", "skills/archives-de/sources.md",
    "skills/archives-fr/SKILL.md", "skills/archives-fr/javascript-check.md",
    "skills/archives-it/SKILL.md",
    "skills/genealogy-core/SKILL.md", "skills/genealogy-core/briefs.md",
    "skills/genealogy-core/coverage.md", "skills/genealogy-core/graves-and-notices.md",
    "skills/genealogy-core/identity.md", "skills/genealogy-core/page-text.md",
    "skills/genealogy-core/scan-marks.md", "skills/genealogy-core/signin.md",
    "skills/genealogy-core/stalled-lines.md", "skills/genealogy-core/substitute-records.md",
    "skills/genealogy-core/tickets.md", "skills/genealogy-core/trawl.md",
    "skills/genealogy-core/war-records.md", "skills/genealogy-fs/SKILL.md",
    "skills/genealogy-fs/fs-status-check.js", "skills/genealogy-fs/status-check.md",
    "skills/genealogy-places/SKILL.md", "skills/genealogy-places/directories.md",
    "skills/genealogy-publish/SKILL.md", "skills/genealogy-requests/SKILL.md",
    "skills/genealogy-web/SKILL.md", "skills/genealogy-web/writing.md",
    "web/src/data/geo/cz-orp.json", "web/src/data/geo/fr-departements.json",
]
"""

MIT_LICENSE = """MIT License

Copyright (c) 2026 Pavel Zbornik

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

ENGINE_README = """# genealogy-engine

Canonical Git-friendly genealogy data engine with:
- **Sharded JSON/JSONL canonical data model** (`persons`, `relationships`, `events`, `records`, `volumes`, `places`, `addresses`, `research`, `log`) safe for concurrent edits and Git history.
- **Incremental SQLite + FTS5 projection** (`work/engine.sqlite`) with zero external Python runtime dependencies (Python 3.9–3.14).
- **Declarative 3-layer ontological reasoner** (`engine/ontology/core.json` + regional adapter rules) with CSP lifespan interval propagation, biological/role validation, and `exceptions.json`.
- **Optional Astro website** in the source tree (`engine/web/`), separate from the Python wheel. The site requires Node.js 22.23.4 or later and uses the built-in `node:sqlite` module.
  - **SSR mode (`npm run build:ssr`)** for instant local preview (< 1 s sync after edits).
  - **Static SSG mode (`npm run build:static`)** with Pagefind search and Netlify Edge gate support.
  - Multi-locale i18n (`cs`, `fr`, `en`) + French Republican calendar (1792–1805).
- **Pluggable regional adapters (`engine/adapters/{cz,fr}/`)**:
  - Czech archives ontology & tools.
  - French adapters: IIIF Presentation 2.0/3.0 downloader (*Archives départementales*), *tables décennales* & 5-year census windows, *FranceArchives* / *Mémoire des hommes* + military conscription classes, *mairie* civil registry letter generator (*Code du patrimoine* art. L213-2), and safe offline Geneanet GEDCOM diff (zero scraping).

## Quick start

```bash
# Scaffold a new family content repository (fr / cs / en) — automatically installs matching agent skills
python -I -X utf8 -m engine init ./my-family-tree --id famille-dupont --name "Famille Dupont" --locale fr --root-name "Jean Dupont" --root-sex M --root-birth-year 1890

# Sync or refresh portable agent skills (.agents/skills/ + .claude/skills/) according to project.json -> adapters
python -I -X utf8 -m engine --root ./my-family-tree skills sync

# Sync canonical files to local SQLite
python -I -X utf8 -m engine --root ./my-family-tree sync

# Run ontological reasoner & link audit
python -I -X utf8 -m engine --root ./my-family-tree check --main-only
python -I -X utf8 -m engine --root ./my-family-tree audit --section links

# Export GEDCOM 5.5.1 (with living-person redaction)
python -I -X utf8 -m engine --root ./my-family-tree export gedcom -o tree.ged
```
"""

ENGINE_GITIGNORE = """__pycache__/
*.pyc
.pytest_cache/
pracovni/
work/
dist/
build/
*.egg-info/
engine/web/node_modules/
engine/web/dist/
engine/web/dist-static/
engine/web/.astro/
engine/web/netlify/edge-functions/
.DS_Store
Thumbs.db
"""


ENGINE_CLI_PY = """#!/usr/bin/env python3
\"\"\"Standalone CLI wrapper (works with `python -I -X utf8 cli.py ...`).\"\"\"
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
"""


def audit_privacy(
    target_dir: str,
    *,
    patterns: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Scan all source files in target_dir and report any accidental private family leaks."""
    root = Path(target_dir).resolve()
    pats = [re.compile(p, re.I) for p in (patterns if patterns is not None else private_patterns())]
    allow = [re.compile(p, re.I) for p in ALLOWED_LINE_PATTERNS]
    findings: List[Dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            fp = Path(dirpath) / fn
            if fp.suffix.lower() not in TEXT_EXTS:
                continue
            try:
                lines = fp.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for idx, line in enumerate(lines, start=1):
                if any(a.search(line) for a in allow):
                    continue
                for pat in pats:
                    if pat.search(line):
                        findings.append({
                            "file": str(fp.relative_to(root)).replace("\\", "/"),
                            "line": idx,
                            "pattern": pat.pattern,
                            "snippet": line.strip()[:140],
                        })
                        break
    return findings


def _copy_clean_tree(src: Path, dst: Path) -> int:
    count = 0
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel_dir = Path(dirpath).relative_to(src)
        out_dir = dst / rel_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        for fn in filenames:
            if fn.endswith((".pyc", ".pyo")):
                continue
            shutil.copy2(Path(dirpath) / fn, out_dir / fn)
            count += 1
    return count


def extract_engine_repo(
    repo_root: str,
    target_dir: str,
    *,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Export a clean, privacy-verified standalone `genealogy-engine` repository."""
    src_root = Path(repo_root).resolve()
    src_engine = src_root / "engine"
    if not src_engine.is_dir():
        raise FileNotFoundError(f"Engine directory not found: {src_engine}")

    dst = Path(target_dir).resolve()
    if dst.exists():
        if not overwrite:
            raise FileExistsError(f"Target directory already exists: {dst}")
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)

    copied_engine = _copy_clean_tree(src_engine, dst / "engine")

    copied_tests = 0
    (dst / "tests").mkdir(parents=True, exist_ok=True)
    for rel_test in STANDALONE_TEST_FILES:
        tp = src_root / rel_test
        if tp.is_file():
            shutil.copy2(tp, dst / rel_test)
            copied_tests += 1

    for fname, content in (
        ("pyproject.toml", PYPROJECT_TOML),
        ("README.md", ENGINE_README),
        ("LICENSE", MIT_LICENSE),
        (".gitignore", ENGINE_GITIGNORE),
        ("cli.py", ENGINE_CLI_PY),
    ):
        with open(dst / fname, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)

    leaks = audit_privacy(str(dst))
    if leaks:
        raise ValueError(f"Privacy audit failed with {len(leaks)} leak(s): {leaks[:3]}")

    return {
        "target_dir": str(dst),
        "copied_engine_files": copied_engine,
        "copied_test_files": copied_tests,
        "privacy_leaks": 0,
    }
