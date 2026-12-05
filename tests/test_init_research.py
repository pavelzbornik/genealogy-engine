"""A freshly initialised workspace can record research items and events."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.research import add_item, status, write_event
from engine.core.scaffold import init_workspace


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890, build_db=False)
    return ws


def test_init_scaffolds_research_registries_as_objects(tmp_path):
    ws = _workspace(tmp_path)
    for name in ("items.json", "sources.json", "requests.json"):
        assert json.loads((ws / "data" / "research" / name).read_text(encoding="utf-8")) == {}


def test_research_item_and_event_work_in_a_new_workspace(tmp_path):
    ws = _workspace(tmp_path)
    add_item(str(ws), {"id": "q1", "title": "Baptism of Jean", "person_ids": ["I1"]})
    write_event(str(ws), {"kind": "dalsi_krok", "item_ids": ["q1"], "next_step": "Read the 1890 register."})
    assert status(str(ws))


def test_workspace_created_with_list_registries_still_works(tmp_path):
    ws = _workspace(tmp_path)
    for name in ("items.json", "sources.json", "requests.json"):
        (ws / "data" / "research" / name).write_text("[]\n", encoding="utf-8")
    add_item(str(ws), {"id": "q1", "title": "Baptism of Jean", "person_ids": ["I1"]})
    write_event(str(ws), {"kind": "dalsi_krok", "item_ids": ["q1"], "next_step": "Read the 1890 register."})
    items = json.loads((ws / "data" / "research" / "items.json").read_text(encoding="utf-8"))
    assert isinstance(items, dict) and "q1" in items


def test_non_empty_legacy_list_is_kept(tmp_path):
    ws = _workspace(tmp_path)
    path = ws / "data" / "research" / "items.json"
    path.write_text(json.dumps([{"id": "q0", "title": "Old question"}]), encoding="utf-8")
    add_item(str(ws), {"id": "q1", "title": "New question"})
    assert set(json.loads(path.read_text(encoding="utf-8"))) == {"q0", "q1"}


def test_legacy_list_with_missing_or_duplicate_ids_is_refused_untouched(tmp_path):
    import pytest
    ws = _workspace(tmp_path)
    path = ws / "data" / "research" / "items.json"
    for rows, needle in (([{"title": "No id"}, {"id": "q0", "title": "x"}], "without an id"),
                         ([{"id": " ", "title": "blank"}], "without an id"),
                         ([{"id": "q0", "title": "a"}, {"id": "q0", "title": "b"}], "q0 appears twice")):
        text = json.dumps(rows)
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=needle):
            add_item(str(ws), {"id": "q1", "title": "New question"})
        assert path.read_text(encoding="utf-8") == text


def test_bad_legacy_list_also_stops_event_and_status(tmp_path):
    import pytest
    ws = _workspace(tmp_path)
    (ws / "data" / "research" / "items.json").write_text(json.dumps([{"title": "No id"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="without an id"):
        write_event(str(ws), {"kind": "dalsi_krok", "item_ids": ["q1"], "next_step": "x"})
    with pytest.raises(ValueError, match="without an id"):
        status(str(ws))
