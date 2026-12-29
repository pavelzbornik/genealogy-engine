"""Known answers and negative controls for the offline research evaluation."""

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accuracy import evaluate


def test_known_answers():
    report = evaluate.run()
    assert set(report["metrics"]) == {
        "parent", "identity", "contradiction", "calendar", "name", "recommendation", "confidence",
    }
    assert "identity-death-year-conflict" in report["results"]
    failures = {k: v["actual"] for k, v in report["results"].items() if not v["correct"]}
    assert failures == {}
    assert report["overall"]["serious_false_links"] == 0
    assert report["metrics"]["parent"]["expected"] >= 4
    assert report["results"]["contradiction-homonyms"]["actual"] == ["different_parents"]
    assert report["results"]["contradiction-same-father"]["actual"] == []
    assert report["metrics"]["identity"]["abstentions"] == 1
    assert report["claim_truth"]["prob"] == {"true": 1, "total": 2}


def test_saved_report_repeats_offline(tmp_path):
    saved = tmp_path / "run.json"
    command = [sys.executable, "-I", "-S", evaluate.__file__]
    subprocess.run([*command, "--save", saved], cwd=ROOT, check=True)
    again = subprocess.run([*command, "--baseline", saved], cwd=ROOT, check=True, capture_output=True)
    assert json.loads(again.stdout)["results"] == json.loads(saved.read_bytes())["results"]


def test_regressions_cannot_cancel_improvements(tmp_path, monkeypatch, capsys):
    baseline = tmp_path / "base.json"
    original = evaluate.predict

    def controlled(task, data):
        if task == "name":
            return []
        return original(task, data)

    with monkeypatch.context() as patch:
        patch.setattr(evaluate, "predict", controlled)
        assert evaluate.main(["--save", str(baseline)]) == 0
    capsys.readouterr()

    def degraded(task, data):
        if task == "parent":
            return ["child:wrong"]
        if task == "identity":
            return None
        return original(task, data)

    monkeypatch.setattr(evaluate, "predict", degraded)
    assert evaluate.main(["--baseline", str(baseline)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert "name-latin" in report["improvements"]
    assert {"parent-it", "identity-birth"} <= set(report["regressions"])
    row = report["results"]["parent-it"]
    assert row["fp"] == ["child:wrong"] and row["fn"] == ["child:anne", "child:paul"]
    assert report["metrics"]["parent"]["serious_false_links"] > 0
    assert report["results"]["identity-birth"]["fn"] == ["lea"]
    assert report["metrics"]["identity"]["predicted"] == 0
    assert report["metrics"]["identity"]["precision"] is None
    assert report["metrics"]["identity"]["recall"] == 0


@pytest.mark.parametrize("damage", ["suite", "missing", "label", "malformed"])
def test_incompatible_baseline_is_an_error(tmp_path, damage):
    report = evaluate.run()
    if damage == "suite":
        report["suite"] = "different"
    elif damage == "missing":
        report["results"].pop("parent-it")
    elif damage == "label":
        report["results"]["parent-it"]["expected"] = []
    else:
        report["results"]["parent-it"]["actual"] = "ab"
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        evaluate.main(["--baseline", str(path)])
    assert error.value.code == 2


def test_more_correct_french_answers_cannot_hide_a_lost_latin_parent(tmp_path, monkeypatch, capsys):
    baseline = tmp_path / "old.json"
    original = evaluate.predict

    def worse_french(task, data):
        if task == "identity":
            return []
        return original(task, data)

    with monkeypatch.context() as patch:
        patch.setattr(evaluate, "predict", worse_french)
        assert evaluate.main(["--save", str(baseline)]) == 0
    before = json.loads(capsys.readouterr().out)

    def worse_latin(task, data):
        if task == "parent" and data["lang"] == "la":
            return None
        return original(task, data)

    monkeypatch.setattr(evaluate, "predict", worse_latin)
    assert evaluate.main(["--baseline", str(baseline)]) == 1
    after = json.loads(capsys.readouterr().out)
    assert after["overall"]["correct"] > before["overall"]["correct"]
    assert after["languages"]["la"]["fn"] == 1
    assert after["languages"]["fr"]["cases"] > after["languages"]["la"]["cases"]
    assert "parent-la" in after["regressions"]


def test_one_false_link_alone_fails(tmp_path, monkeypatch, capsys):
    baseline = tmp_path / "old.json"
    assert evaluate.main(["--save", str(baseline)]) == 0
    before = json.loads(capsys.readouterr().out)
    original = evaluate.predict

    def overconfident(task, data):
        if task == "identity" and data.get("municipality"):
            return ["lea"]
        return original(task, data)

    monkeypatch.setattr(evaluate, "predict", overconfident)
    assert evaluate.main(["--baseline", str(baseline)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["regressions"] == ["identity-undated"]
    assert report["serious_false_link_ids"] == before["serious_false_link_ids"] + ["identity-undated"]


def test_withdrawing_a_wrong_parent_is_safer_than_repeating_it():
    def report(prediction):
        row = evaluate.score("parent", "la", ["child:anne"], prediction)
        return {"suite": "control", "results": {"parent-la": row}}

    current = report(None)
    evaluate.compare(current, report(["child:paul"]))
    assert current["regressions"] == []
    assert current["improvements"] == ["parent-la"]
    assert current["results"]["parent-la"]["fn"] == ["child:anne"]


def test_saved_baseline_cannot_be_overwritten(tmp_path):
    saved = tmp_path / "run.json"
    saved.write_bytes(b"keep")
    with pytest.raises(SystemExit) as error:
        evaluate.main(["--save", str(saved)])
    assert error.value.code == 2
    assert saved.read_bytes() == b"keep"


def test_identity_uses_firm_death_evidence():
    api = evaluate.open_data
    with patch.object(api, "_match_existing_person", wraps=api._match_existing_person) as match:
        evaluate.predict("identity", {"given_name": "Léa", "surname": "Brume"})
    person, = match.call_args.args[1]
    assert person["firm_death_years"] == {1899}
    assert person["firm_death_dates"] == {"1899-01-03"}


def test_similar_names_alone_do_not_match():
    assert evaluate.predict("name", ["Marek", "Marcel"]) == []
    assert evaluate.predict("identity", {"given_name": "Rose", "surname": "Brume", "birth_date": "1841-02-04"}) == []
