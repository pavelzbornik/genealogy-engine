"""1Password-backed credential helpers for external sources.

Workspace `.env` files may hold only `op://vault/item/field` references or empty
values. Commands that need credentials are launched via `op run --env-file .env -- ...`.
This module never runs `op` itself and never includes secret values in errors or output.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Union

from . import sources

_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class CredentialError(ValueError):
    """Raised when a required source credential is undeclared, missing, or unresolved."""


def _is_op_reference(value: str) -> bool:
    if not value.startswith("op://"):
        return False
    parts = value[5:].split("/")
    return len(parts) >= 3 and all(p.strip() for p in parts[:3])


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def get(source: str, field: str) -> str:
    """Read `GENEALOGY_<SOURCE>_<FIELD>` from the environment if declared by `source`."""
    src = sources.source_for(source)
    if src is None:
        raise CredentialError(f"Unknown source: {source!r}")
    norm_source = src.name.upper().replace("-", "_")
    norm_field = field.strip().upper().replace("-", "_")
    var_name = f"GENEALOGY_{norm_source}_{norm_field}"
    if var_name not in src.credentials:
        raise CredentialError(f"{var_name} is not a declared credential slot for source {src.name}")
    value = os.environ.get(var_name)
    if not value:
        raise CredentialError(f"{var_name} is not set; configure it in .env and run the command under op run --env-file .env")
    if value.strip().startswith("op://"):
        raise CredentialError(f"{var_name} is an unresolved 1Password reference; run the command under op run --env-file .env")
    return value


def check_env(path: Union[str, Path]) -> List[str]:
    """Return key names in `path` whose value is neither empty nor an `op://` reference.

    Never exports values and never returns any value text.
    """
    bad: List[str] = []
    text = Path(path).read_text(encoding="utf-8")
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        if not _ENV_KEY_RE.fullmatch(key):
            bad.append(f"line {lineno} (invalid key)")
            continue
        val = _strip_quotes(raw_val.strip()).strip()
        if val == "" or _is_op_reference(val):
            continue
        bad.append(key)
    return bad


def render_env_example() -> str:
    """Render `.env.example` with commented `op://` placeholders for declared source slots."""
    lines = [
        "# Workspace secrets come from 1Password only (op://vault/item/field references).",
        "# Never put plain credentials in .env; verify with: python -I -X utf8 -m engine access check-env",
        "# Run commands that need credentials with: op run --env-file .env -- python -I -X utf8 -m engine ...",
        "",
    ]
    slots = [var for src in sources.SOURCES.values() for var in src.credentials]
    if slots:
        for var in slots:
            lines.append(f"# {var}=op://Vault/Item/field")
    else:
        lines.append("# No source credential slots are declared yet.")
    lines.append("")
    return "\n".join(lines)
