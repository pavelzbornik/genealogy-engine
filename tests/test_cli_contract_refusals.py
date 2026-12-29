"""User input errors must not write a partial workspace or dump a traceback."""
from pathlib import Path
import socket
import sys
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_contract import run_cli
from engine import __main__ as cli
from engine.core import import_gedcom, scaffold


@pytest.mark.parametrize("command", ["init", "import"])
def test_workspace_refusal(tmp_path, capsys, monkeypatch, command):
    root = tmp_path / "family"
    monkeypatch.setattr(scaffold, "install_merge_drivers", Mock(return_value={"git_config": "skipped"}))
    init = ["init", str(root), "--id", "fern", "--name", "Fern"]
    assert cli.main(init) == 0
    capsys.readouterr()

    def snapshot():
        return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}

    before = snapshot()
    missing = str(tmp_path / "absent.ged")
    args = init if command == "init" else ["--root", str(root), "import", "gedcom", missing, "--merge"]
    assert cli.main(args) == 2
    out, err = capsys.readouterr()
    assert not out and "Traceback" not in err
    assert ("project.json" if command == "init" else "absent.ged") in err
    assert snapshot() == before

    if command == "init":
        with pytest.raises(FileExistsError):
            scaffold.init_workspace(str(root), project_id="fern", name="Fern")
    else:
        with pytest.raises(FileNotFoundError):
            import_gedcom.import_gedcom_to_workspace(missing, str(root), replace_existing=False)


def test_unrelated_filesystem_errors_propagate(tmp_path, monkeypatch):
    monkeypatch.setattr(scaffold, "init_workspace", Mock(side_effect=FileExistsError("other file")))
    with pytest.raises(FileExistsError, match="other file"):
        cli.main(["init", str(tmp_path), "--id", "fern", "--name", "Fern"])

    source = tmp_path / "source.ged"
    source.touch()
    error = FileNotFoundError(2, "other file", "unrelated.json")
    monkeypatch.setattr(import_gedcom, "import_gedcom_to_workspace", Mock(side_effect=error))
    with pytest.raises(FileNotFoundError, match="unrelated.json"):
        cli.main(["--root", str(tmp_path), "import", "gedcom", str(source), "--merge"])


@pytest.mark.parametrize("route,writer", [("record apply", "apply_record_bundle"), ("log add", "append_search_log")])
@pytest.mark.parametrize("payload", [None, "{", "[]", "null", '"string"', "42", "false"])
def test_bad_input_never_reaches_writer(tmp_path, monkeypatch, capsys, route, writer, payload):
    root = tmp_path / "workspace"
    root.mkdir()
    path = tmp_path / "entry.json"
    write = Mock(side_effect=AssertionError("invalid input reached the writer"))
    monkeypatch.setattr(cli, writer, write)
    if payload is not None:
        path.write_text(payload, encoding="utf-8")
    assert run_cli(root, [*route.split(), str(path)], 2) == ""
    err = capsys.readouterr().err
    assert path.name in err and "Traceback" not in err
    assert not list(root.iterdir())
    write.assert_not_called()


def test_existing_export_target(tmp_path, capsys):
    (tmp_path / "engine").mkdir()
    target = tmp_path / "existing"
    target.mkdir()
    original = target / "keep"
    original.write_bytes(b"untouched")
    assert run_cli(tmp_path, ["export", "engine-package", str(target)], 2) == ""
    assert target.name in capsys.readouterr().err and original.read_bytes() == b"untouched"


def test_uninitialized_import(tmp_path, capsys):
    path = tmp_path / "family.ged"
    path.write_text("0 HEAD\n0 @I1@ INDI\n1 NAME Rose /Fern/\n0 TRLR\n", encoding="utf-8")
    assert run_cli(tmp_path, ["import", "gedcom", str(path), "--merge"], 2) == ""
    assert "project.json" in capsys.readouterr().err and list(tmp_path.iterdir()) == [path]


def test_invalid_birth_window(tmp_path, capsys):
    assert run_cli(tmp_path, ["it", "window", "--age", "20", "--on", "1900-02-31"], 2) == ""
    assert "--on" in capsys.readouterr().err


@pytest.mark.parametrize("argv,operation", [
    (["fr", "iiif", "https://example.invalid/manifest"], "engine.adapters.fr.fetch_manifest"),
    (["it", "iiif", "https://example.invalid/manifest"], "engine.adapters.fr.iiif.fetch_manifest"),
    (["it", "inventory", "https://example.invalid/list", "Fern"], "engine.adapters.it.fetch_document"),
    (["upstream", "check"], "engine.upstream._github_json"),
])
def test_io_errors_are_private(tmp_path, monkeypatch, capsys, argv, operation):
    cases = [
        (TimeoutError("private request"), 2, "timed out"),
        (socket.timeout("private request"), 2, "timed out"),
        (URLError(TimeoutError("private request")), 2, "timed out"),
        (URLError(socket.timeout("private request")), 2, "timed out"),
        (HTTPError("private request", 404, "private request", {}, None), 1, "404"),
        (OSError("private request"), 1, "OSError"),
    ]
    failure = Mock(side_effect=[error for error, _, _ in cases])
    monkeypatch.setattr(operation, failure)
    for _, code, diagnostic in cases:
        assert run_cli(tmp_path, argv, code) == ""
        err = capsys.readouterr().err
        assert diagnostic in err and "private request" not in err and "Traceback" not in err
    assert failure.call_count == len(cases)
