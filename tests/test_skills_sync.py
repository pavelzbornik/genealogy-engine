"""Tests for portable genealogy-engine skills library and workspace skill sync."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.scaffold import init_workspace
from engine.core.skills_sync import list_available_skills, sync_skills


def test_list_available_skills_filters_by_adapters():
    fr_names = {s["name"] for s in list_available_skills(["fr", "be", "global"])}
    assert "genealogy-core" in fr_names
    assert "genealogy-fs" in fr_names
    assert "archives-fr" in fr_names
    assert "archives-cz" not in fr_names

    cz_names = {s["name"] for s in list_available_skills(["cz", "at", "global"])}
    assert "genealogy-core" in cz_names
    assert "archives-cz" in cz_names
    assert "archives-at" in cz_names
    assert "archives-fr" not in cz_names


def test_people_search_guide_ships_with_the_common_skills(tmp_path: Path):
    (tmp_path / "project.json").write_text('{"adapters": []}', encoding="utf-8")
    sync_skills(str(tmp_path))
    places = tmp_path / ".agents" / "skills" / "genealogy-places"
    skill = (places / "SKILL.md").read_text(encoding="utf-8")
    assert "living relatives" in skill.split("---")[1]
    assert "(directories.md#living-relatives)" in skill
    guide = (places / "directories.md").read_text(encoding="utf-8")
    assert "## Living relatives" in guide
    assert "(../genealogy-core/trawl.md)" in guide
    packaged = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"skills/genealogy-core/trawl.md"' in packaged
    for host in ("webmii.com", "hlidacstatu.cz", "northdata.com"):
        assert host in guide


def test_country_archive_skills_sync_from_project_adapters(tmp_path: Path):
    countries = {"cz": "Czechia", "at": "Austria", "de": "Germany", "it": "Italy", "fr": "France"}
    for country in countries:
        skills = list_available_skills([country])
        assert {s["name"] for s in skills if s["name"].startswith("archives-")} == {
            f"archives-{country}"
        }

    config = tmp_path / "project.json"
    config.write_text(json.dumps({"adapters": [*countries, "global"]}), encoding="utf-8")
    result = sync_skills(str(tmp_path))
    directory_guide = tmp_path / ".agents" / "skills" / "genealogy-places" / "directories.md"
    assert directory_guide.is_file()
    directory_sections = directory_guide.read_text(encoding="utf-8").splitlines()
    for country, name_in_directory in countries.items():
        name = f"archives-{country}"
        assert name in result["updated"]
        guide = tmp_path / ".agents" / "skills" / name / "SKILL.md"
        pointer = tmp_path / ".claude" / "skills" / name / "SKILL.md"
        assert guide.is_file()
        assert f".agents/skills/{name}/SKILL.md" in pointer.read_text(encoding="utf-8")
        assert f"(../genealogy-places/directories.md#{name_in_directory.lower()})" in guide.read_text(encoding="utf-8")
        assert f"## {name_in_directory}" in directory_sections


def test_country_guides_link_their_shared_and_detailed_source_files(tmp_path: Path):
    config = tmp_path / "project.json"
    config.write_text(json.dumps({"adapters": ["cz", "at", "de", "it", "fr"]}), encoding="utf-8")
    sync_skills(str(tmp_path))
    skills = tmp_path / ".agents" / "skills"
    assert (skills / "genealogy-core" / "war-records.md").is_file()
    for country in ("cz", "at", "de", "it", "fr"):
        assert "genealogy-core/war-records.md" in (skills / f"archives-{country}" / "SKILL.md").read_text(encoding="utf-8"), country
    for country in ("at", "de"):
        assert (skills / f"archives-{country}" / "sources.md").is_file()
        assert "(sources.md)" in (skills / f"archives-{country}" / "SKILL.md").read_text(encoding="utf-8"), country
    packaged = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for name in ("genealogy-core/war-records.md", "archives-at/sources.md", "archives-de/sources.md"):
        assert f'"skills/{name}"' in packaged, name


def test_init_workspace_installs_matching_skills_and_claude_pointers(tmp_path: Path):
    ws = tmp_path / "famille-martin"
    res = init_workspace(
        str(ws),
        project_id="famille-martin",
        name="Famille Martin",
        locale="fr",
        root_name="Jean Martin",
        root_sex="M",
        root_birth_year=1880,
        build_db=False,
    )
    assert "archives-fr" in res["skills"]
    assert "archives-cz" not in res["skills"]

    for name in res["skills"]:
        agent_md = ws / ".agents" / "skills" / name / "SKILL.md"
        claude_md = ws / ".claude" / "skills" / name / "SKILL.md"
        assert agent_md.is_file(), f"Missing {agent_md}"
        assert claude_md.is_file(), f"Missing {claude_md}"
        assert f"name: {name}" in claude_md.read_text(encoding="utf-8")
        assert f".agents/skills/{name}/SKILL.md" in claude_md.read_text(encoding="utf-8")


def test_skills_sync_is_idempotent_preserves_custom_and_prunes_managed(tmp_path: Path):
    ws = tmp_path / "custom_ws"
    init_workspace(
        str(ws),
        project_id="custom",
        name="Custom Tree",
        locale="fr",
        root_name="Marie Dupont",
        build_db=False,
    )
    # Create a custom family-only skill that must never be modified or pruned
    custom_dir = ws / ".agents" / "skills" / "family-local-rules"
    custom_dir.mkdir(parents=True, exist_ok=True)
    custom_md = custom_dir / "SKILL.md"
    custom_md.write_text("---\nname: family-local-rules\ndescription: Local\n---\nKeep me.\n", encoding="utf-8")

    # Second sync with same adapters -> 0 updates
    r2 = sync_skills(str(ws))
    assert r2["updated"] == []
    assert "archives-fr" in r2["unchanged"]
    assert custom_md.read_text(encoding="utf-8").endswith("Keep me.\n")

    # Switch adapters from fr -> cz with prune=True -> removes archives-fr, installs archives-cz, keeps custom
    r3 = sync_skills(str(ws), adapters=["cz", "global"], prune=True)
    assert "archives-fr" in r3["pruned"]
    assert "archives-cz" in r3["updated"]
    assert not (ws / ".agents" / "skills" / "archives-fr").exists()
    assert not (ws / ".claude" / "skills" / "archives-fr").exists()
    assert (ws / ".agents" / "skills" / "archives-cz" / "SKILL.md").is_file()
    assert custom_md.is_file()


def test_core_skill_sync_ships_the_ticket_note(tmp_path: Path):
    sync_skills(str(tmp_path), adapters=["fr", "global"])
    skills = tmp_path / ".agents" / "skills"
    assert (skills / "genealogy-core" / "tickets.md").is_file()
    for name in ("genealogy-core", "genealogy-fs", "archives-fr"):
        assert "`tickets.md`" in (skills / name / "SKILL.md").read_text(encoding="utf-8")


def test_core_skill_sync_ships_the_trawl_note(tmp_path: Path):
    """genealogy-core and the archive skills point at trawl.md, so it must reach the workspace."""
    sync_skills(str(tmp_path), adapters=["at", "cz", "fr", "it", "global"])
    skills = tmp_path / ".agents" / "skills"
    note = skills / "genealogy-core" / "trawl.md"
    assert note.read_bytes() == (ROOT / "engine" / "skills" / "genealogy-core" / "trawl.md").read_bytes()
    assert "`trawl.md`" in (skills / "genealogy-core" / "SKILL.md").read_text(encoding="utf-8")
    for country in ("at", "cz", "fr", "it"):
        assert "genealogy-core/trawl.md" in (skills / f"archives-{country}" / "SKILL.md").read_text(encoding="utf-8")


def test_stalled_line_guides_are_packaged_synced_and_linked(tmp_path: Path):
    packaged = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (tmp_path / "project.json").write_text(json.dumps({"adapters": ["global"]}), encoding="utf-8")
    sync_skills(str(tmp_path))
    core = tmp_path / ".agents" / "skills" / "genealogy-core"
    for name in ("stalled-lines.md", "substitute-records.md"):
        assert f'"skills/genealogy-core/{name}"' in packaged
        assert (core / name).is_file()
    assert "`stalled-lines.md`" in (core / "SKILL.md").read_text(encoding="utf-8")
    assert "`substitute-records.md`" in (core / "stalled-lines.md").read_text(encoding="utf-8")


def test_helper_brief_guide_is_packaged_synced_and_linked(tmp_path: Path):
    assert '"skills/genealogy-core/briefs.md"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (tmp_path / "project.json").write_text(json.dumps({"adapters": ["global"]}), encoding="utf-8")
    sync_skills(str(tmp_path))
    core = tmp_path / ".agents" / "skills" / "genealogy-core"
    assert (core / "briefs.md").is_file()
    assert "`briefs.md`" in (core / "coverage.md").read_text(encoding="utf-8")


def test_web_writing_guide_is_packaged_synced_and_linked(tmp_path: Path):
    assert '"skills/genealogy-web/writing.md"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (tmp_path / "project.json").write_text(json.dumps({"adapters": ["global"]}), encoding="utf-8")
    sync_skills(str(tmp_path))
    web = tmp_path / ".agents" / "skills" / "genealogy-web"
    assert (web / "writing.md").is_file()
    guide = (web / "SKILL.md").read_text(encoding="utf-8")
    assert "`writing.md`" in guide and "`living_policy.show_on_web` is not `true`, leave living people's names out" in guide


def test_scan_marks_guide_is_packaged_synced_and_linked(tmp_path: Path):
    assert '"skills/genealogy-core/scan-marks.md"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (tmp_path / "project.json").write_text(json.dumps({"adapters": ["global"]}), encoding="utf-8")
    sync_skills(str(tmp_path))
    core = tmp_path / ".agents" / "skills" / "genealogy-core"
    assert (core / "scan-marks.md").is_file()
    for name in ("SKILL.md", "briefs.md", "page-text.md"):
        assert "`scan-marks.md`" in (core / name).read_text(encoding="utf-8")
