"""Optional publication metadata shared by workspace stories and the book exporter."""
from __future__ import annotations

import re

from .story_markdown import atx_heading

ROLES = {"family_history", "branch_history", "side_story", "historical_context", "biography", "research_note"}
PUBLICATION = {"both", "web", "general", "personal", "private"}


def frontmatter(raw):
    if not raw.startswith("---\n"):
        return {}
    header, delimiter, _ = raw[4:].partition("\n---")
    if not delimiter:
        return {}
    return {k.lower(): v.strip().strip("\"'") for k, v in
            re.findall(r"^([\w-]+):[ \t]*(.*)$", header, re.M)}


def validate_stories(rows, lines, branches, places):
    """Validate the entire catalogue, including stories hidden in this edition."""
    by_path = {}
    ids = {}
    for row in rows:
        path = row["path"]
        meta = frontmatter(row["body"])
        by_path[path] = meta
        markers = {pid: atx_heading("## " + title)[1] for title, pid in re.findall(
            r"^## (.+)\n\s*<!-- map: ([\w.-]+) -->", row["body"], re.M)}
        if markers:
            if markers.keys() - set(places):
                raise ValueError(f"{path}: unknown map place")
            meta["map_headings"] = markers
        if not any(k in meta for k in ("type", "lineage", "publication", "branch", "parent_story", "id")):
            continue
        key = meta.get("id")
        if key:
            if key in ids or not re.fullmatch(r"[\w.-]+", key):
                raise ValueError(f"{path}: invalid or duplicate story id {key}")
            ids[key] = meta
        if "type" in meta and meta["type"] not in ROLES:
            raise ValueError(f"{path}: unknown story type")
        if meta.get("publication", "both") not in PUBLICATION:
            raise ValueError(f"{path}: invalid publication")
        if "lineage" in meta and meta["lineage"] not in lines:
            raise ValueError(f"{path}: unknown lineage")
        if "branch" in meta or meta.get("type") == "branch_history":
            if meta.get("branch") not in branches or branches[meta["branch"]] != meta.get("lineage"):
                raise ValueError(f"{path}: branch must belong to the story lineage")
        if meta.get("type") == "side_story" and not meta.get("parent_story"):
            raise ValueError(f"{path}: side story needs a parent_story")
        if "order" in meta and not meta["order"].isdigit():
            raise ValueError(f"{path}: order must be a non-negative integer")
        if "places" in meta:
            for place in meta["places"].split(","):
                if place.strip() not in places:
                    raise ValueError(f"{path}: unknown place {place}")
    for path, meta in by_path.items():
        if "parent_story" in meta:
            parent = ids.get(meta["parent_story"])
            if not parent or parent.get("lineage") != meta.get("lineage") or parent.get("parent_story") or parent is meta:
                raise ValueError(f"{path}: invalid parent_story")
            if meta.get("branch", parent.get("branch")) != parent.get("branch"):
                raise ValueError(f"{path}: parent_story belongs to another branch")
            if parent.get("branch"):
                meta["branch"] = parent["branch"]
    for slug, line in lines.items():
        if "main_story" in line:
            main = ids.get(line["main_story"])
            if not main or main.get("lineage") != slug or main.get("type") != "family_history":
                raise ValueError(f"{slug}: invalid main_story")
        origin = line.get("origin", {})
        if any(pid not in places for pid in origin.get("places", [])):
            raise ValueError(f"{slug}: unknown surrounding place")
        if origin.get("place_id") and origin["place_id"] not in places:
            raise ValueError(f"{slug}: unknown origin place")
        if origin.get("branch") and branches.get(origin["branch"]) != slug:
            raise ValueError(f"{slug}: unknown origin branch")
        if origin.get("story") and (origin["story"] not in ids or ids[origin["story"]].get("lineage") != slug):
            raise ValueError(f"{slug}: unknown origin story")
    return by_path


def edition_text(raw, edition, policy):
    """Choose one paragraph variant and normalize workspace routes before link parsing."""
    def select(match):
        return match[1] if edition == "personal" else match[2]

    raw = re.sub(r"<!-- web -->.*?<!-- /web -->", "", raw, flags=re.S)
    raw = re.sub(r"^<!-- personal: ((?:(?!-->).)*?) -->\n(.+?)(?=\n[ \t]*\n|\Z)", select, raw, flags=re.M | re.S)
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    for field, route in (("ancestor_prefix", "person"), ("relative_prefix", "relative"),
                         ("record_prefix", "record"), ("story_prefix", "stories")):
        prefix = policy.get(field)
        if prefix and prefix.startswith("/"):
            raw = raw.replace("](" + prefix.rstrip("/") + "/", "](/" + route + "/")
    return raw


def migrate_book(root, plan, dry_run=False):
    """Apply a reviewed set of existing story edits and lineage metadata."""
    import hashlib
    import os
    from pathlib import Path
    from tempfile import NamedTemporaryFile
    from .storage import CanonicalStore, read_json, workspace_lock

    store = CanonicalStore(root)
    with workspace_lock(root):
        if not isinstance(plan, dict) or set(plan) - {"lineages", "stories", "book"}:
            raise ValueError("Expected lineages, stories or book")
        cfg = store.load_project()
        lines = {line["slug"]: line for line in cfg.get("lineages", [])}
        for slug, patch in plan.get("lineages", {}).items():
            if slug not in lines or set(patch) - {"origin", "main_story", "mvcr_exclude"}:
                raise ValueError(f"{slug}: unknown lineage or field")
            exclude = patch.get("mvcr_exclude")
            if exclude is not None:
                if (not isinstance(exclude, dict) or set(exclude) - {"branches", "people"}
                        or any(not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids)
                               for ids in exclude.values())):
                    raise ValueError(f"{slug}: invalid mvcr_exclude lists")
                branches = read_json(store.branches_path(), {})
                for bid in exclude.get("branches", []):
                    branch = branches.get(bid, {})
                    if branch.get("line_slug") != slug or not (branch.get("extra") or {}).get("member_slugs"):
                        raise ValueError(f"{slug}: missing branch or member list for {bid}")
                for pid in exclude.get("people", []):
                    if pid not in read_json(store.person_shard_path(pid), {}):
                        raise ValueError(f"{slug}: unknown person {pid}")
            for key, value in patch.items():
                if value is None:
                    lines[slug].pop(key, None)
                else:
                    lines[slug][key] = value
        if plan.get("book"):
            book = cfg.setdefault("book", {})
            for key, value in plan["book"].items():
                if key == "primary_lineage" and value in lines:
                    book[key] = value
                elif key == "records":
                    for rid, options in value.items():
                        if options is None:
                            book.setdefault(key, {}).pop(rid, None)
                        elif options.get("publication") in PUBLICATION:
                            book.setdefault(key, {}).setdefault(rid, {}).update(options)
                        else:
                            raise ValueError(f"{rid}: invalid publication")
                else:
                    raise ValueError(f"Invalid book setting {key}")
        files = {rel: Path(src) for rel, src, kind in store.iter_canonical_files() if kind == "story"}
        if set(plan.get("stories", {})) - files.keys():
            raise ValueError("Unknown story path")
        changes = {}
        rows = []
        for rel, path in files.items():
            raw = path.read_text(encoding="utf-8-sig")
            edit = plan.get("stories", {}).get(rel)
            if edit and raw != edit["body"]:
                if hashlib.sha256(raw.encode()).hexdigest() != edit["expected_sha256"]:
                    raise ValueError(f"{rel}: story changed since plan was prepared")
                raw = changes[rel] = edit["body"]
            rows.append({"path": rel, "body": raw})
        branches = read_json(store.branches_path(), {})
        validate_stories(rows, lines, {k: b["line_slug"] for k, b in branches.items()},
                         read_json(store.places_path(), {}))
        updated = cfg != store.load_project()
        if not dry_run:
            for rel, body in changes.items():
                path = files[rel]
                with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", newline="\n", delete=False) as tmp:
                    tmp.write(body)
                try:
                    os.chmod(tmp.name, path.stat().st_mode)
                    os.replace(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
            if updated:
                store.save_project(cfg)
        return {"stories": sorted(changes), "project": updated, "dry_run": dry_run}
