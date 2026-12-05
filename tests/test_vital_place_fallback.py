"""person_computed takes a vital place from a corroborating event when the chosen event has none."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.calendars import parse_date
from engine.core.db import default_db_path, sync_db
from engine.core.storage import CanonicalStore


def _vitals(tmp_path, gedcom_date, kind="birth"):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "t", "root_person_id": "I287"})
    store.upsert_sharded_dict(store.person_shard_path("I287"), {"I287": {"id": "I287", "full_name": "Étienne Giroud"}})
    events = {
        # Read on the scan: exact date, no place.
        "ev_doc": {"id": "ev_doc", "kind": kind, "status": "accepted", "date": parse_date("1781-04-02"),
                   "participants": [{"person_id": "I287", "role": "principal"}],
                   "evidence": [{"record_id": "rec_doc", "confidence": "doc"}]},
        # From an imported tree: a place, weaker evidence.
        "ev_ged": {"id": "ev_ged", "kind": kind, "status": "accepted", "date": parse_date(gedcom_date),
                   "place_id": "pl_laval",
                   "participants": [{"person_id": "I287", "role": "principal"}],
                   "evidence": [{"record_id": "rec_ged", "confidence": "mh"}]},
    }
    store.upsert_sharded_dict(str(tmp_path / "data" / "events" / "unlinked" / "0.json"), events)
    sync_db(str(tmp_path))
    con = sqlite3.connect(default_db_path(str(tmp_path)))
    con.row_factory = sqlite3.Row
    try:
        return dict(con.execute("SELECT * FROM person_computed WHERE person_id='I287'").fetchone())
    finally:
        con.close()


def test_birth_place_comes_from_a_compatible_event_and_is_marked_derived(tmp_path):
    row = _vitals(tmp_path, "1781")
    assert row["birth_date"] == "1781-04-02"
    assert row["birth_place_id"] == "pl_laval"
    assert row["birth_place_derived"] == 1


def test_no_place_from_an_event_with_another_date(tmp_path):
    row = _vitals(tmp_path, "1785-06-01")
    assert row["birth_place_id"] is None
    assert row["birth_place_derived"] == 0


def test_death_place_fallback_and_a_doc_place_is_not_derived(tmp_path):
    row = _vitals(tmp_path, "1781-04-02", kind="death")
    assert (row["death_place_id"], row["death_place_derived"]) == ("pl_laval", 1)
    assert row["birth_place_derived"] == 0


def test_no_derived_place_when_compatible_events_disagree(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "t", "root_person_id": "I1"})
    store.upsert_sharded_dict(store.person_shard_path("I1"), {"I1": {"id": "I1", "full_name": "A"}})
    events = {eid: {"id": eid, "kind": "birth", "status": "accepted", "date": parse_date(date), "place_id": place,
                    "participants": [{"person_id": "I1", "role": "principal"}],
                    "evidence": [{"record_id": "r", "confidence": conf}]}
              for eid, date, place, conf in [("a", "1781-04-02", None, "doc"), ("b", "1781", "pl_laval", "mh"),
                                             ("c", "1781", "pl_theys", "mh")]}
    for ev in events.values():
        if ev["place_id"] is None:
            del ev["place_id"]
    store.upsert_sharded_dict(str(tmp_path / "data" / "events" / "unlinked" / "0.json"), events)
    sync_db(str(tmp_path))
    con = sqlite3.connect(default_db_path(str(tmp_path)))
    try:
        assert con.execute("SELECT birth_place_id, birth_place_derived FROM person_computed").fetchone() == (None, 0)
    finally:
        con.close()
