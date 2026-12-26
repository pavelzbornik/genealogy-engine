"""Project scaffolding (`engine init`) for creating a new canonical family repository."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

from .db import default_db_path, sync_db
from .merge_driver import install_merge_drivers
from .skills_sync import sync_skills
from .storage import CanonicalStore, write_json_atomic

URL_POLICIES: Dict[str, Dict[str, str]] = {
    "cs": {
        "ancestor_prefix": "/osoba/",
        "relative_prefix": "/pribuzny/",
        "house_prefix": "/dum/",
        "place_prefix": "/obec/",
        "record_prefix": "/zdroj/",
        "line_prefix": "/rod/",
    },
    "fr": {
        "ancestor_prefix": "/personne/",
        "relative_prefix": "/parent/",
        "house_prefix": "/maison/",
        "place_prefix": "/commune/",
        "record_prefix": "/acte/",
        "line_prefix": "/lignee/",
    },
    "en": {
        "ancestor_prefix": "/person/",
        "relative_prefix": "/relative/",
        "house_prefix": "/house/",
        "place_prefix": "/place/",
        "record_prefix": "/record/",
        "line_prefix": "/lineage/",
    },
}

DEFAULT_ADAPTERS: Dict[str, List[str]] = {
    "cs": ["cz", "at", "global"],
    "fr": ["fr", "be", "global"],
    "en": ["global"],
}


def _slugify(text: str) -> str:
    ascii_s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_s).strip("-")
    return slug or "root"


def _split_name(full_name: str) -> tuple:
    parts = (full_name or "Root Person").strip().split()
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def init_workspace(
    target_dir: str,
    *,
    project_id: str,
    name: str,
    locale: str = "fr",
    root_name: str = "Probant",
    root_sex: str = "U",
    root_birth_year: Optional[int] = None,
    adapters: Optional[List[str]] = None,
    overwrite: bool = False,
    build_db: bool = True,
    merge_drivers: bool = False,
) -> Dict[str, Any]:
    """Scaffold a clean canonical genealogy-engine content repository.

    `merge_drivers` registers the Git merge drivers in the repository whose top is `target_dir`. Only `init` asks for it:
    the setting is shared by all worktrees, so a temporary workspace must never write it.
    """
    loc = locale if locale in URL_POLICIES else "en"
    root = Path(target_dir).resolve()
    proj_file = root / "project.json"
    if proj_file.exists() and not overwrite:
        raise FileExistsError(f"Workspace already initialized: {proj_file}")

    for sub in (
        "data/persons",
        "data/relationships",
        "data/events/by-volume",
        "data/events/unlinked",
        "data/records",
        "data/log",
        "data/research",
        "data/stories",
        "crops",
        "sources",
        "documents",
        "work",
    ):
        (root / sub).mkdir(parents=True, exist_ok=True)

    given, surname = _split_name(root_name)
    root_slug = _slugify(f"{root_name} {root_birth_year}" if root_birth_year else root_name)
    root_id = "I1"

    project_cfg: Dict[str, Any] = {
        "schema_version": 1,
        "layout": "english",   # engine/core/layout.py: English folder names (work/, sources/, crops/, documents/)
        "id": project_id,
        "locale": loc,
        "name": name,
        "root_person_id": root_id,
        "adapters": adapters if adapters is not None else list(DEFAULT_ADAPTERS[loc]),
        "url_policy": dict(URL_POLICIES[loc]),
        "living_policy": {
            "show_on_web": False,
            "gedcom_redact_living": True,
            "presumed_dead_after_years": 100,
            "sensitive_organizations": {
                "health": "hide",
                "religion": "hide",
                "union": "hide",
                "party": "hide",
            },
        },
        "lineages": [],
        "surname_variants": [],
        "site": {
            "url": "",
            "auth_mode": "netlify-invites",
        },
    }
    write_json_atomic(str(proj_file), project_cfg)

    store = CanonicalStore(str(root))
    root_person: Dict[str, Any] = {
        "id": root_id,
        "slug": root_slug,
        "given_name": given,
        "surname": surname,
        "sex": root_sex if root_sex in ("M", "F", "U") else "U",
        "legacy_ids": ["k:1"],
        "name_variants": [],
        "external_ids": {},
        "notes": "",
    }
    store.upsert_sharded_dict(store.person_shard_path(root_id), {root_id: root_person})

    if root_birth_year is not None:
        ev = {
            "id": f"ev_birth_{root_id}",
            "kind": "birth",
            "date": {
                "iso": str(root_birth_year),
                "year": int(root_birth_year),
                "month": None,
                "day": None,
                "precision": "year",
                "orig_calendar": "gregorian",
                "orig_text": str(root_birth_year),
            },
            "place_id": None,
            "address_id": None,
            "participants": [{"person_id": root_id, "role": "principal"}],
            "evidence": [{"record_id": None, "confidence": "fam", "note": "initial seed"}],
            "status": "accepted",
        }
        store.upsert_sharded_dict(store.event_shard_path(ev), {ev["id"]: ev})

    # Canonical empty registries
    for fname, empty_val in (
        ("data/volumes.json", {}),
        ("data/places.json", {}),
        ("data/addresses.json", {}),
        ("data/branches.json", {}),
        ("data/documents.json", {}),
        ("data/exceptions.json", []),
        ("data/legacy_record_links.json", []),
        ("data/invites.json", []),
        ("data/research/items.json", {}),
        ("data/research/sources.json", {}),
        ("data/research/requests.json", {}),
    ):
        p = root / fname
        if overwrite or not p.exists():
            write_json_atomic(str(p), empty_val)

    ev_log = root / "data/research/events.jsonl"
    if overwrite or not ev_log.exists():
        ev_log.write_text("", encoding="utf-8")

    news_md = root / "data/news.md"
    if overwrite or not news_md.exists():
        heading = "# Actualites" if loc == "fr" else ("# Novinky" if loc == "cs" else "# News")
        news_md.write_text(f"{heading}\n\n", encoding="utf-8")

    gitignore = root / ".gitignore"
    if overwrite or not gitignore.exists():
        gitignore.write_text(
            "work/\n.env\n__pycache__/\n*.pyc\n.DS_Store\nThumbs.db\n",
            encoding="utf-8",
        )

    env_example = root / ".env.example"
    if overwrite or not env_example.exists():
        from ..adapters.common.credentials import render_env_example
        env_example.write_text(render_env_example(), encoding="utf-8")

    gitattributes = root / ".gitattributes"
    if overwrite or not gitattributes.exists():
        gitattributes.write_text(
            "crops/** filter=lfs diff=lfs merge=lfs -text\n"
            "sources/** filter=lfs diff=lfs merge=lfs -text\n"
            "documents/** filter=lfs diff=lfs merge=lfs -text\n",
            encoding="utf-8",
        )
    merge_res = {"git_config": "skipped"}
    if merge_drivers:
        try:
            merge_res = install_merge_drivers(str(root))
        except RuntimeError as exc:
            merge_res = {"git_config": f"skipped: {exc}"}

    agents_md = root / "AGENTS.md"
    if overwrite or not agents_md.exists():
        agents_md.write_text(
            f"# {name}\n\n"
            f"Canonical `genealogy-engine` workspace (`locale: {loc}`, adapters: `{', '.join(project_cfg['adapters'])}`).\n\n"
            "## Core workflow\n"
            "- Sync local SQLite cache: `python -I -X utf8 -m engine sync`\n"
            "- Check graph & ontology: `python -I -X utf8 -m engine check --main-only`\n"
            "- Apply transcribed source bundle: `python -I -X utf8 -m engine record apply work/bundle.json`\n"
            "- Log every research attempt: `python -I -X utf8 -m engine log add work/attempt.json --person <ID>:searched --outcome <outcome>`\n"
            "- Export GEDCOM 5.5.1: `python -I -X utf8 -m engine export gedcom -o work/tree.ged`\n"
            "- Register the data/ merge drivers in every new clone: `python -I -X utf8 -m engine merge-driver install`\n",
            encoding="utf-8",
        )

    skills_res = sync_skills(str(root), adapters=project_cfg["adapters"], claude_pointers=True)

    sync_res = None
    if build_db:
        sync_res = sync_db(str(root), default_db_path(str(root)), force=True)

    return {
        "root": str(root),
        "project_id": project_id,
        "locale": loc,
        "root_person_id": root_id,
        "adapters": project_cfg["adapters"],
        "skills": skills_res["selected"],
        "merge_drivers": merge_res,
        "sync": sync_res,
    }
