"""Public help order and command families usable without the entry point."""
import argparse
import ast
from importlib import import_module
from importlib.util import resolve_name
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_top_level_help_order():
    from engine.__main__ import build_parser

    parser = build_parser()
    commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert list(commands.choices) == """
        desk sync check audit consistency web-check search record extraction log batch case research
        relationship book registry organization open-data surname mark exception person event ontology
        date upstream export import coverage ideas invites deploy brake access downloads fs-local signin
        page browser publish init migrate merge merge-driver hook fr it cz at backfill backfill-ages
        backfill-page-text skills connections report sql nearby-parishes spatial
    """.split()


@pytest.mark.parametrize("family, argv, code, message", [
    ("records", ["record", "boxes", "R1"], 2, "Give boxes or use --clear"),
    ("records", ["log", "add", "missing.json"], 2, "File not found: missing.json"),
    ("research", ["research", "mailto", "missing.txt"], 2, "Cannot read the draft"),
    ("reports", ["sql", "--no-sync", "SELECT 1"], 2, "unable to open database file"),
    ("publishing", ["publish", "mcp"], 2, "publish mcp needs --host"),
    ("archives", ["it", "window", "--age", "27"], 2, "--age needs --on"),
    ("access", ["brake"], 2, "brake: give status"),
    ("desk", ["desk", "assess", "{"], 2, "The inline JSON argument is not valid JSON"),
])
def test_family_alone(family, argv, code, message, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    module = import_module("engine.cli." + family)
    parser = argparse.ArgumentParser(prog="python -m engine")
    module.register(parser.add_subparsers(dest="cmd", required=True))
    args = parser.parse_args(argv)
    try:
        result = module.run(args, str(tmp_path), str(tmp_path / "test.sqlite"), parser)
    except SystemExit as exc:
        result = exc.code
    assert result == code
    out, err = capsys.readouterr()
    assert message in err
    assert out == ""


def test_import_direction():
    # A fresh interpreter keeps the result independent of pytest collection order.
    subprocess.run([sys.executable, "-I", "-c", """
import sys
sys.path.insert(0, sys.argv[1])
from engine.cli import access, archives, desk, publishing, records, reports, research
assert 'engine.__main__' not in sys.modules
""", str(ROOT)], check=True)


def test_operations_and_families_do_not_import_the_dispatcher():
    # Include deferred imports inside handlers, even when their routes need a live service.
    for folder in ("core", "adapters", "cli"):
        for path in (ROOT / "engine" / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if "__main__" not in source and "cli" not in source:
                continue
            package = ".".join(path.parent.relative_to(ROOT).parts)
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = resolve_name("." * node.level + (node.module or ""), package)
                    names = [base + "." + alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    assert not name.startswith("engine.__main__"), (path, node.lineno)
                    if folder != "cli":
                        assert name.split(".")[:2] != ["engine", "cli"], (path, node.lineno)


def test_global_paths_and_status_reach_family(tmp_path, monkeypatch):
    from engine import __main__ as cli
    from engine.cli import desk

    def run(args, root, db_path, parser):
        assert args.action == "state"
        assert root == str(tmp_path / "workspace")
        assert db_path == "custom.sqlite"
        return 7

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(desk, "run", run)
    assert cli.main(["--root", "workspace", "--db", "custom.sqlite", "desk", "state"]) == 7


def test_deploy_uses_engine_web_directory(tmp_path, monkeypatch):
    from engine.cli import publishing
    from engine.core import deploy

    calls = []

    def upload(root, web, **kwargs):
        calls.append((root, Path(web), kwargs))
        return 7

    monkeypatch.setattr(deploy, "deploy_netlify", upload)
    parser = argparse.ArgumentParser()
    publishing.register_site(parser.add_subparsers(dest="cmd", required=True))
    args = parser.parse_args(["deploy", "netlify", "--draft"])
    assert publishing.run(args, str(tmp_path), "unused", parser) == 7
    assert calls == [(str(tmp_path), ROOT / "engine" / "web", {"prod": False, "message": None})]
