"""Tests for structured cause_of_death on death records (ported from rodokmen-skill #92)."""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import sync_db  # noqa: E402
from engine.core.edits import set_cause_of_death, upsert_registry  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402
from engine.core.writer import ValidationError, apply_record_bundle  # noqa: E402


def _make_ws(tmp_path: Path) -> str:
    ws = tmp_path / "fam"
    init_workspace(str(ws), project_id="fam", name="Fam", locale="cs", root_name="Jan Novák", root_sex="M")
    upsert_registry(str(ws), "volumes", "vol_z", {"title": "Z Horní Lhota", "portal": "ARON"})
    return str(ws)


def _death_bundle(rec_id: str, cause: dict | None = None) -> dict:
    rec = {
        "id": rec_id,
        "volume_id": "vol_z",
        "scan": "12",
        "kind": "death",
        "title": "Úmrtí Jan Novák 1880",
        "date": {"iso": "1880-05-03", "year": 1880, "precision": "exact", "orig_text": "3. 5. 1880"},
        "transcription": {"orig_lang": "de", "orig": "Altersschwäche", "translation": "stařecká slabost"},
    }
    if cause is not None:
        rec["cause_of_death"] = cause
    return {
        "record": rec,
        "new_persons": [
            {"id": "p_jan", "given_name": "Jan", "surname": "Novák", "full_name": "Jan Novák", "sex": "M"},
        ],
        "events": [
            {
                "id": f"ev_{rec_id}",
                "kind": "death",
                "status": "accepted",
                "date": {"iso": "1880-05-03", "year": 1880, "precision": "exact"},
                "participants": [{"person_id": "p_jan", "role": "principal"}],
                "evidence": [{"record_id": rec_id, "confidence": "doc"}],
            }
        ],
        "relationships": [],
    }


def test_apply_record_bundle_persists_and_syncs_cause_of_death(tmp_path: Path):
    ws = _make_ws(tmp_path)
    cause = {
        "status": "stated",
        "original": "Altersschwäche",
        "translation": "stařecká slabost",
        "confidence": "doc",
        "note": "Dobový výraz, nikoli dnešní diagnóza.",
    }
    res = apply_record_bundle(ws, _death_bundle("rec_z1", cause))
    assert res["record_id"] == "rec_z1"

    db_path = Path(ws) / "work" / "engine.sqlite"
    con = sqlite3.connect(str(db_path))
    row = con.execute("SELECT cause_of_death_json FROM records WHERE id = ?", ("rec_z1",)).fetchone()
    con.close()
    assert row is not None
    assert json.loads(row[0]) == cause


def test_apply_record_bundle_rejects_invalid_cause_of_death(tmp_path: Path):
    ws = _make_ws(tmp_path)
    with pytest.raises(ValidationError, match="cause_of_death"):
        apply_record_bundle(ws, _death_bundle("rec_bad1", {"status": "guessed"}))
    with pytest.raises(ValidationError, match="original"):
        apply_record_bundle(ws, _death_bundle("rec_bad2", {"status": "stated", "confidence": "doc"}))
    with pytest.raises(ValidationError, match="confidence"):
        apply_record_bundle(ws, _death_bundle("rec_bad3", {"status": "stated", "original": "Fieber", "confidence": "maybe"}))
    with pytest.raises(ValidationError, match="blank"):
        apply_record_bundle(ws, _death_bundle("rec_bad4", {"status": "blank", "original": "Fieber"}))


def test_set_cause_of_death_and_clear_via_cli(tmp_path: Path):
    ws = _make_ws(tmp_path)
    apply_record_bundle(ws, _death_bundle("rec_z2"))

    res = set_cause_of_death(
        ws,
        "rec_z2",
        status="illegible",
        original="Wass[…]",
        note="Faded ink",
    )
    assert res["cause_of_death"] == {"status": "illegible", "original": "Wass[…]", "note": "Faded ink"}
    # I1: sensitive cause wording must never leak into public research log files
    log_texts = "\n".join(p.read_text(encoding="utf-8") for p in (Path(ws) / "data" / "log").glob("*.jsonl"))
    assert "Wass[…]" not in log_texts
    assert "status=illegible" in log_texts

    cli = subprocess.run(
        [
            sys.executable, "-X", "utf8", "-m", "engine", "--root", ws,
            "record", "cause", "rec_z2",
            "--status", "stated",
            "--original", "Lungensucht",
            "--translation", "souchotiny",
            "--confidence", "prob",
        ],
        capture_output=True, encoding="utf-8", cwd=str(ROOT), timeout=30,
    )
    assert cli.returncode == 0, cli.stderr
    payload = json.loads(cli.stdout)
    assert payload["cause_of_death"] == {
        "status": "stated",
        "original": "Lungensucht",
        "translation": "souchotiny",
        "confidence": "prob",
    }

    clear = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", ws, "record", "cause", "rec_z2", "--clear"],
        capture_output=True, encoding="utf-8", cwd=str(ROOT), timeout=30,
    )
    assert clear.returncode == 0, clear.stderr
    assert json.loads(clear.stdout)["cause_of_death"] is None
    sync_db(ws)
    con = sqlite3.connect(str(Path(ws) / "work" / "engine.sqlite"))
    row = con.execute("SELECT cause_of_death_json FROM records WHERE id = ?", ("rec_z2",)).fetchone()
    con.close()
    assert row[0] == ""
