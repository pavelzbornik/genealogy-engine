"""Personal invite links to the family website (project.json site.auth_mode "netlify-invites").

Each relative gets a link https://<site>/?k=<key>. data/invites.json keeps only the SHA-256 hash of each key; the key
is printed once and stored nowhere. `npm run build:static` turns the hashes into the Netlify Edge gate
(engine/web/scripts/gate.mjs), so a change takes effect on the next deploy. Czech workspaces may still keep the list in
data/pozvanky.json (keys jmeno, otisk, vytvoreno); it is read and written in its own keys.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from typing import Dict, List, Tuple

from .storage import read_json

FIELDS = ("name", "hash", "created")
LEGACY = ("pozvanky.json", ("jmeno", "otisk", "vytvoreno"))


def _file(root) -> Tuple[str, Tuple[str, str, str]]:
    """The list in use. Same rule as readInvites() in engine/web/scripts/gate.mjs: pozvanky.json when invites.json is
    missing or empty (the scaffold creates an empty one); both filled is an error."""
    current = os.path.join(str(root), "data", "invites.json")
    legacy = os.path.join(str(root), "data", LEGACY[0])
    if not os.path.exists(legacy):
        return current, FIELDS
    if read_json(current, []):
        raise ValueError("both data/invites.json and data/pozvanky.json list invites; merge them into one file")
    return legacy, LEGACY[1]


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def digest(hashes) -> str:
    """Fingerprint of an invite list; build-static.mjs stamps it so a deploy can tell a stale gate."""
    return hashlib.sha256("\n".join(sorted(hashes)).encode()).hexdigest()


def load(root) -> List[Dict[str, str]]:
    path, keys = _file(root)
    return [{"id": i["id"], **{f: i.get(k) for f, k in zip(FIELDS, keys)}} for i in read_json(path, [])]


def save(root, entries: List[Dict[str, str]]) -> None:
    path, keys = _file(root)
    rows = [{"id": e["id"], **{k: e[f] for f, k in zip(FIELDS, keys)}} for e in entries]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def _find(entries, invite_id):
    entry = next((e for e in entries if e["id"] == invite_id), None)
    if entry is None:
        raise ValueError(f"no invite {invite_id} (see `invites list`)")
    return entry


def _name(name: str) -> str:
    if not name or not name.strip():
        raise ValueError("empty name")
    return name.strip()


def add(root, name: str, today: str) -> Tuple[Dict[str, str], str]:
    entries = load(root)
    key = secrets.token_urlsafe(16)
    number = max((int(e["id"][1:]) for e in entries if e["id"][1:].isdigit()), default=0) + 1
    entry = {"id": f"p{number}", "name": _name(name), "hash": key_hash(key), "created": today}
    save(root, entries + [entry])
    return entry, key


def rename(root, invite_id: str, name: str) -> Dict[str, str]:
    entries = load(root)
    entry = _find(entries, invite_id)
    entry["name"] = _name(name)
    save(root, entries)
    return entry


def renew(root, invite_id: str, today: str) -> Tuple[Dict[str, str], str]:
    """New key for a lost link; the old one stops working on the next deploy."""
    entries = load(root)
    entry = _find(entries, invite_id)
    key = secrets.token_urlsafe(16)
    entry.update(hash=key_hash(key), created=today)
    save(root, entries)
    return entry, key


def revoke(root, invite_id: str) -> Dict[str, str]:
    entries = load(root)
    entry = _find(entries, invite_id)
    save(root, [e for e in entries if e is not entry])
    return entry


def site_url(root) -> str:
    project = read_json(os.path.join(str(root), "project.json"), {})
    return ((project.get("site") or {}).get("url") or "").rstrip("/")
