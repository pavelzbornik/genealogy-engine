"""Tests for credentials.py, `engine access check-env`, and `init` .env scaffolding."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_check_env_flags_plain_values_without_leaking_them(tmp_path: Path):
    from engine.adapters.common import credentials

    env_file = tmp_path / ".env"
    secret = "super-secret-password-12345"
    env_file.write_text(
        "# workspace env\n"
        "EMPTY_KEY=\n"
        "GOOD_OP=op://Genealogy/Archive/password\n"
        'QUOTED_OP="op://Genealogy/Archive/username"\n'
        f"BAD_PLAIN={secret}\n"
        "export ALSO_BAD=plaintext\n"
        "op://PrivateVault/SecretItem/field=bad\n",
        encoding="utf-8",
    )
    bad = credentials.check_env(env_file)
    assert bad == ["BAD_PLAIN", "ALSO_BAD", "line 7 (invalid key)"]
    assert all(secret not in item and "PrivateVault" not in item and "SecretItem" not in item for item in bad)


def test_check_env_passes_when_only_op_or_empty(tmp_path: Path):
    from engine.adapters.common import credentials

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# only 1Password refs\n"
        "NETLIFY_AUTH_TOKEN=op://Private/Netlify/token\n"
        "OPTIONAL_SLOT=\n",
        encoding="utf-8",
    )
    assert credentials.check_env(env_file) == []


def test_get_refuses_undeclared_missing_and_unresolved_without_leaking(monkeypatch):
    from engine.adapters.common import credentials, sources

    # Undeclared credential for an existing source
    with pytest.raises(credentials.CredentialError, match="GENEALOGY_AD38_PASSWORD"):
        credentials.get("ad38", "password")

    # Temporarily declare a slot on a test source
    test_src = sources.Source(
        name="demo",
        hosts=("demo.example.org",),
        credentials=("GENEALOGY_DEMO_PASSWORD",),
    )
    monkeypatch.setitem(sources.SOURCES, "demo", test_src)

    # Missing
    monkeypatch.delenv("GENEALOGY_DEMO_PASSWORD", raising=False)
    with pytest.raises(credentials.CredentialError, match="GENEALOGY_DEMO_PASSWORD"):
        credentials.get("demo", "password")

    # Unresolved op:// reference -> error names var, never the ref/value
    ref = "op://PrivateVault/DemoLogin/secretfield"
    monkeypatch.setenv("GENEALOGY_DEMO_PASSWORD", ref)
    with pytest.raises(credentials.CredentialError) as exc:
        credentials.get("demo", "password")
    msg = str(exc.value)
    assert "GENEALOGY_DEMO_PASSWORD" in msg
    assert "op run --env-file .env" in msg
    assert "PrivateVault" not in msg and "DemoLogin" not in msg

    # Resolved value -> returned
    monkeypatch.setenv("GENEALOGY_DEMO_PASSWORD", "resolved-token")
    assert credentials.get("demo", "password") == "resolved-token"


def test_check_env_accepts_plain_values_only_for_plain_ok_slots(tmp_path: Path):
    from engine.adapters.common import credentials

    env_file = tmp_path / ".env"
    env_file.write_text(
        "GENEALOGY_FAMILYSEARCH_USERNAME=someone\n"
        "GENEALOGY_FAMILYSEARCH_PASSWORD=plain-pass\n"
        "NETLIFY_AUTH_TOKEN=plain-token\n",
        encoding="utf-8",
    )
    assert credentials.check_env(env_file) == ["NETLIFY_AUTH_TOKEN"]


def _fake_op(tmp_path: Path, monkeypatch, value: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "op.log"
    op = bin_dir / "op"
    op.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nprintf %s "{value}"\n', encoding="utf-8")
    op.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    return log


def test_resolve_prefers_environment_then_env_file(tmp_path: Path, monkeypatch):
    from engine.adapters.common import credentials

    env_file = tmp_path / ".env"
    env_file.write_text("GENEALOGY_FAMILYSEARCH_USERNAME='file-user'\n", encoding="utf-8")
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_USERNAME", raising=False)
    assert credentials.resolve("familysearch", "username", env_file) == "file-user"
    monkeypatch.setenv("GENEALOGY_FAMILYSEARCH_USERNAME", "env-user")
    assert credentials.resolve("familysearch", "username", env_file) == "env-user"


def test_resolve_keeps_spaces_inside_quotes_and_the_environment(tmp_path: Path, monkeypatch):
    from engine.adapters.common import credentials

    env_file = tmp_path / ".env"
    env_file.write_text('GENEALOGY_FAMILYSEARCH_PASSWORD=" pass word "\n', encoding="utf-8")
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_PASSWORD", raising=False)
    assert credentials.resolve("familysearch", "password", env_file) == " pass word "
    monkeypatch.setenv("GENEALOGY_FAMILYSEARCH_PASSWORD", " env pass ")
    assert credentials.resolve("familysearch", "password", env_file) == " env pass "


def test_env_example_notes_stay_off_the_value_lines():
    from engine.adapters.common import credentials

    lines = credentials.render_env_example().splitlines()
    for line in lines:
        if "=op://" in line:
            assert line.endswith("op://Vault/Item/field"), line
    assert any("plain value" in line for line in lines)


def test_resolve_reads_op_references_with_op_read(tmp_path: Path, monkeypatch):
    from engine.adapters.common import credentials

    log = _fake_op(tmp_path, monkeypatch, "from-op")
    env_file = tmp_path / ".env"
    env_file.write_text("GENEALOGY_FAMILYSEARCH_PASSWORD=op://Vault/Item/password\n", encoding="utf-8")
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_PASSWORD", raising=False)
    assert credentials.resolve("familysearch", "password", env_file) == "from-op"
    assert log.read_text(encoding="utf-8").split() == ["read", "--no-newline", "op://Vault/Item/password"]


def test_resolve_refuses_missing_and_failed_op_without_leaking(tmp_path: Path, monkeypatch):
    from engine.adapters.common import credentials

    env_file = tmp_path / ".env"
    env_file.write_text("GENEALOGY_FAMILYSEARCH_PASSWORD=op://SecretVault/Item/password\n", encoding="utf-8")
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_USERNAME", raising=False)
    monkeypatch.delenv("GENEALOGY_FAMILYSEARCH_PASSWORD", raising=False)
    with pytest.raises(credentials.CredentialError, match="GENEALOGY_FAMILYSEARCH_USERNAME is not set"):
        credentials.resolve("familysearch", "username", env_file)
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    with pytest.raises(credentials.CredentialError) as exc:
        credentials.resolve("familysearch", "password", env_file)
    assert "SecretVault" not in str(exc.value)
    with pytest.raises(credentials.CredentialError, match="not a declared credential slot"):
        credentials.resolve("ad38", "password", env_file)


def test_access_check_env_cli(tmp_path: Path, capsys):
    from engine.__main__ import main

    secret = "do-not-print-this-secret"
    bad_env = tmp_path / ".env"
    bad_env.write_text(f"MY_KEY={secret}\nGOOD=op://Vault/Item/field\n", encoding="utf-8")

    rc = main(["access", "check-env", str(bad_env)])
    assert rc == 2
    out = capsys.readouterr()
    assert "MY_KEY" in out.out
    assert secret not in out.out and secret not in out.err

    good_env = tmp_path / "good.env"
    good_env.write_text("GOOD=op://Vault/Item/field\nEMPTY=\n", encoding="utf-8")
    rc2 = main(["access", "check-env", str(good_env)])
    assert rc2 == 0
    assert capsys.readouterr().out.strip() == "ok"


def test_init_scaffolds_gitignore_env_and_env_example(tmp_path: Path):
    from engine.core.scaffold import init_workspace

    ws = tmp_path / "demo_ws"
    init_workspace(str(ws), project_id="demo", name="Demo", build_db=False)
    gitignore = (ws / ".gitignore").read_text(encoding="utf-8")
    assert ".env\n" in gitignore
    env_example = ws / ".env.example"
    assert env_example.is_file()
    content = env_example.read_text(encoding="utf-8")
    assert "op://" in content and "op run --env-file .env" in content
    assert not (ws / ".env").exists()
