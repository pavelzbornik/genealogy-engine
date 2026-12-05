"""Standalone engine extraction and the privacy leak guard."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.extract import audit_privacy, extract_engine_repo


def test_engine_directory_has_zero_private_family_leaks():
    leaks = audit_privacy(str(ROOT / "engine"))
    assert leaks == [], f"Private family strings leaked into engine/: {leaks}"


def test_audit_privacy_reports_a_planted_leak(tmp_path):
    pkg = tmp_path / "engine"
    pkg.mkdir()
    (pkg / "leak.py").write_text("SURNAME = 'Secretname'\n", encoding="utf-8")
    assert audit_privacy(str(pkg), patterns=[r"\bsecretname"])
    assert audit_privacy(str(pkg), patterns=[r"\bothername"]) == []


def test_extract_standalone_engine_repo_is_self_contained(tmp_path: Path):
    pkg_dir = tmp_path / "genealogy-engine"
    res = extract_engine_repo(str(ROOT), str(pkg_dir), overwrite=True)
    assert res["privacy_leaks"] == 0
    assert res["copied_engine_files"] > 50
    assert (pkg_dir / "pyproject.toml").is_file()
    assert (pkg_dir / "README.md").is_file()
    assert (pkg_dir / "LICENSE").is_file()
    assert (pkg_dir / "engine" / "web" / "package.json").is_file()

    # The extracted engine initializes a fresh French workspace on its own.
    fr_ws = tmp_path / "famille-test"
    proc = subprocess.run(
        [
            sys.executable, "-I", "-X", "utf8", str(pkg_dir / "cli.py"), "init", str(fr_ws),
            "--id", "famille-test", "--name", "Famille Test", "--locale", "fr",
            "--root-name", "Marie Martin", "--root-sex", "F", "--root-birth-year", "1885",
        ],
        cwd=str(pkg_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"init failed: {proc.stderr}\n{proc.stdout}"
    assert (fr_ws / "project.json").is_file()
    assert (fr_ws / "pracovni" / "engine.sqlite").is_file()
