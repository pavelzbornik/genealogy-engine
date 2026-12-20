"""1Password-backed credential helpers for external sources.

Workspace `.env` files may hold only `op://vault/item/field` references or empty
values, except for slots of a source with `credentials_plain_ok`, which may also hold a
plain value. Commands that need credentials are launched via `op run --env-file .env -- ...`;
`resolve` also reads `.env` itself and resolves an `op://` value with `op read`.
This module never includes secret values or references in errors or output.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterator, List, Optional, Tuple, Union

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


def _slot(source: str, field: str) -> str:
    src = sources.source_for(source)
    if src is None:
        raise CredentialError(f"Unknown source: {source!r}")
    norm_source = src.name.upper().replace("-", "_")
    norm_field = field.strip().upper().replace("-", "_")
    var_name = f"GENEALOGY_{norm_source}_{norm_field}"
    if var_name not in src.credentials:
        raise CredentialError(f"{var_name} is not a declared credential slot for source {src.name}")
    return var_name


def _iter_env(path: Union[str, Path]) -> Iterator[Tuple[int, str, str]]:
    """Yield (line number, key, unquoted value) for each assignment in a `.env` file."""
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
        yield lineno, key.strip(), _strip_quotes(raw_val.strip())   # spaces inside quotes are part of the value


# Engine settings that are not tied to one source; each may hold an op:// reference or a plain value.
SETTINGS = {
    "GENEALOGY_PAGE_PROXY": "optional proxy URL for `engine page read`, such as a local VPN container's proxy",
    "GENEALOGY_PAGE_SOLVER": "optional FlareSolverr-compatible service for pages the page reader leaves on a bot check",
    "GENEALOGY_PAGE_PROXY_SOLVER": "the page proxy's address as the solver's container reaches it (default: the page proxy)",
}


def _plain_ok_slots() -> set:
    return {var for src in sources.SOURCES.values() if src.credentials_plain_ok for var in src.credentials} | set(SETTINGS)


def resolve(source: str, field: str, env_path: Optional[Union[str, Path]]) -> str:
    """Like `get`, but falls back to the `.env` file and resolves an `op://` value with `op read`."""
    return resolve_var(_slot(source, field), env_path)


def _raw_var(var_name: str, env_path: Optional[Union[str, Path]]) -> str:
    value = os.environ.get(var_name, "")
    if not value.strip() and env_path is not None and Path(env_path).is_file():
        value = next((v for _, k, v in _iter_env(env_path) if k == var_name), "")
    return value


def is_set(var_name: str, env_path: Optional[Union[str, Path]]) -> bool:
    """True when `var_name` has a value in the environment or `.env`, without resolving an `op://` reference."""
    return bool(_raw_var(var_name, env_path).strip())


def resolve_var(var_name: str, env_path: Optional[Union[str, Path]], *, required: bool = True) -> str:
    """Read `var_name` from the environment, else from the `.env` file, and resolve an `op://` value with `op read`.
    With required=False an unset variable gives an empty string instead of CredentialError."""
    value = _raw_var(var_name, env_path)
    if not value.strip():
        if not required:
            return ""
        raise CredentialError(f"{var_name} is not set in the environment or .env")
    if not value.strip().startswith("op://"):
        return value
    value = value.strip()
    op = shutil.which("op")
    if op is None:
        raise CredentialError(f"{var_name} is a 1Password reference and the op CLI is not installed")
    try:
        done = subprocess.run([op, "read", "--no-newline", value], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode != 0 or not done.stdout:
        raise CredentialError(f"op read failed for {var_name}; sign in to 1Password (op signin) and check the reference")
    return done.stdout


def get(source: str, field: str) -> str:
    """Read `GENEALOGY_<SOURCE>_<FIELD>` from the environment if declared by `source`."""
    var_name = _slot(source, field)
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
    plain_ok = _plain_ok_slots()
    for lineno, key, val in _iter_env(path):
        if not _ENV_KEY_RE.fullmatch(key):
            bad.append(f"line {lineno} (invalid key)")
            continue
        if val.strip() == "" or _is_op_reference(val.strip()) or key in plain_ok:
            continue
        bad.append(key)
    return bad


def render_env_example() -> str:
    """Render `.env.example` with commented `op://` placeholders for declared source slots."""
    lines = [
        "# Workspace secrets come from 1Password only (op://vault/item/field references).",
        "# Never put plain credentials in .env, except in slots marked optional below;",
        "# verify with: python -I -X utf8 -m engine access check-env",
        "# Run commands that need credentials with: op run --env-file .env -- python -I -X utf8 -m engine ...",
        "",
    ]
    slots = [(var, src.credentials_plain_ok) for src in sources.SOURCES.values() for var in src.credentials]
    if slots:
        for var, plain_ok in slots:
            if plain_ok:
                lines.append(f"# {var}: optional; an op:// reference or a plain value")
            lines.append(f"# {var}=op://Vault/Item/field")
    else:
        lines.append("# No source credential slots are declared yet.")
    for var, what in SETTINGS.items():
        lines.append(f"# {var}: {what}; optional, an op:// reference or a plain value")
        lines.append(f"# {var}=")
    lines.append("")
    return "\n".join(lines)
