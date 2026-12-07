"""engine record coverage <bundle.json | record_id> [--json]."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.writer import apply_record_bundle

from test_coverage_warnings import _bundle, _workspace


def _write(tmp_path, bundle):
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_bundle_with_gaps_exits_1_and_lists_them(tmp_path, capsys):
    root = _workspace(tmp_path)
    bundle = _bundle(father={"occupation": "cultivateur"})
    bundle["events"][0]["participants"].pop()  # the godfather
    bundle["new_persons"].pop()
    assert main(["--root", root, "record", "coverage", _write(tmp_path, bundle)]) == 1
    out = capsys.readouterr().out
    assert "'âgé de trente ans'" in out and "30 year" in out
    assert "'tisserand'" in out
    assert "'Claude Morel'" in out


def test_json_output_gives_offsets(tmp_path, capsys):
    root = _workspace(tmp_path)
    bundle = _bundle(father={"occupation": "cultivateur", "age_text": "30"})
    assert main(["--root", root, "record", "coverage", _write(tmp_path, bundle), "--json"]) == 1
    rows = json.loads(capsys.readouterr().out)
    orig = bundle["record"]["transcription"]["orig"]
    assert [(r["check"], r["value"]) for r in rows] == [("occupation", "tisserand")]
    assert orig[rows[0]["start"]:rows[0]["end"]] == "tisserand" and rows[0]["field"] == "orig"


def test_complete_bundle_exits_0(tmp_path, capsys):
    root = _workspace(tmp_path)
    bundle = _bundle(father={"occupation": "cultivateur", "age_text": "30"}, godfather={"occupation": "tisserand"})
    assert main(["--root", root, "record", "coverage", _write(tmp_path, bundle)]) == 0
    assert "nothing" in capsys.readouterr().out.lower()


def test_stored_record_by_id(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(father={"occupation": "cultivateur", "age_text": "30"}))
    assert main(["--root", root, "record", "coverage", "rec_1", "--json"]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert [(r["check"], r["value"]) for r in rows] == [("occupation", "tisserand")]


def test_bad_input_exits_2(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "record", "coverage", "no_such_record"]) == 2
    assert "Unknown record: no_such_record" in capsys.readouterr().err
    path = tmp_path / "not_a_bundle.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert main(["--root", root, "record", "coverage", str(path)]) == 2
    assert "not a record bundle" in capsys.readouterr().err.lower()
