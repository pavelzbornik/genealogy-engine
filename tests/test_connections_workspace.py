"""Follow a lead and a correction through the public workspace workflow."""

import json
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.__main__ import main
from engine.core import db
from engine.core.connections import query
from engine.core.edits import remove_event_participant, update_record, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.writer import apply_record_bundle


@pytest.mark.parametrize("adapter,country", [("cz", "CZ"), ("fr", "FR"), ("it", "IT")])
def test_full_workspace(tmp_path, monkeypatch, adapter, country, capsys):
    monkeypatch.delenv("GENEALOGY_ENGINE_DB", raising=False)
    root = str(tmp_path / "family")
    init_workspace(
        root,
        project_id="trial",
        name="Fiction",
        locale="en",
        adapters=[adapter],
        root_name="Alba Fern",
        root_sex="F",
        root_birth_year=1850,
    )
    upsert_registry(
        root, "volumes", "vol_x", {"archive": "Fernford", "portal": "iiif", "title": "Register", "url": ""}
    )
    upsert_registry(root, "places", "pl_x", {"name": "Fernford", "country": country, "jurisdictions": []})
    for i, (child, name, sex, mother, mname, day) in enumerate(
        [
            ("A", "Ada Fern", "F", "AA", "Edda Fern", "1880-06-02"),
            ("B", "Bram Pool", "M", "BB", "Cora Pool", "1883-04-04"),
        ]
    ):
        people = [
            {"id": child, "full_name": name, "sex": sex},
            {"id": mother, "full_name": mname, "sex": "F"},
        ]
        if i == 0:
            people.append({"id": "W", "full_name": "Iris Lark", "sex": "F"})
        apply_record_bundle(
            root,
            {
                "record": {
                    "id": "rec_" + child,
                    "kind": "baptism",
                    "date": day,
                    "volume_id": "vol_x",
                    "title": "Baptism",
                    "summary": f"Baptism of {name}.",
                },
                "new_persons": people,
                "events": [
                    {
                        "id": "ev_" + child,
                        "date": day,
                        "kind": "baptism",
                        "place_id": "pl_x",
                        "participants": [
                            {"person_id": child, "role": "principal"},
                            {"person_id": mother, "role": "mother"},
                            {"person_id": "W", "role": "godparent"},
                        ],
                    }
                ],
                "relationships": [
                    {
                        "id": "rel_" + child,
                        "kind": "parent_child",
                        "role": "mother",
                        "from_person_id": mother,
                        "to_person_id": child,
                    }
                ],
            },
        )
    db.sync_db(root, force=True)
    cue = {"cz": "dcera", "fr": "fille de", "it": "figlia di"}[adapter]
    update_record(root, "rec_A", {"transcription": {"orig_lang": adapter, "orig": f"Edda Fern {cue} Cora Pool"}})
    evidence = ["--root", root, "connections", "gaps", "--person", "AA", "--json"]
    capsys.readouterr()
    files = {f: f.read_bytes() for f in (Path(root) / "data").rglob("*.json")}
    assert main(evidence) == 0
    (gap,) = json.loads(capsys.readouterr().out)["groups"]
    assert gap["candidates"] == ["BB"]
    assert all(f.read_bytes() == value for f, value in files.items())
    update_record(root, "rec_A", {"transcription": {"orig": "Edda Fern"}})
    assert main(evidence) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "empty"
    assert main(evidence + ["--evidence", gap["key"]]) == 2
    assert not capsys.readouterr().out
    args = ["--root", root, "connections", "person", "AA", "--json"]
    capsys.readouterr()
    assert main(args) == 0
    lead = json.loads(capsys.readouterr().out)
    (group,) = lead["groups"]
    assert group["ids"] == ["A", "B"] and group["via"] == ["W"]
    assert [r["date_iso"] for r in group["appearances"]] == ["1880-06-02", "1883-04-04"]
    remove_event_participant(root, "ev_B", "W", "Corrected reading", role="godparent")
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "empty"
    with closing(db.connect_db(db.default_db_path(root), read_only=True)) as c, pytest.raises(ValueError):
        query(c, "person", ["AA"], evidence=group["key"])
    guide = (Path(root) / ".agents/skills/genealogy-core/stalled-lines.md").read_text(encoding="utf-8")
    assert "connections person" in guide and "connections between" in guide
