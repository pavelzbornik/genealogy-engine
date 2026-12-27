from contextlib import closing

import pytest

from test_engine_core import _make_workspace
from engine.core.calendars import parse_date
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.reasoner import run_reasoner


@pytest.mark.parametrize("kind,paired,later", [
    ("birth", "baptism", "marriage"),
    ("death", "burial", "marriage"),
    ("marriage", "banns", "death"),
])
def test_jurisdiction_checks_each_direct_citation(tmp_path, kind, paired, later):
    store = _make_workspace(tmp_path)
    records = {
        act: {"id": act, "volume_id": "vol_other_9", "kind": act,
              "date": parse_date("1741" if act == later else "1716")}
        for act in (kind, paired, later, "other")
    }
    store.upsert_sharded_dict(store.record_shard_path("vol_other_9"), records)
    store.upsert_sharded_dict(str(tmp_path / "data/events/unlinked/0.json"), {
        "event": {"id": "event", "kind": kind, "status": "accepted",
                  "date": parse_date("ABT 1716"), "place_id": "pl_lhota",
                  "evidence": [{"record_id": rid, "confidence": "doc"} for rid in records]},
    })
    sync_db(store.root)
    with closing(connect_db(default_db_path(store.root))) as con:
        findings = run_reasoner(con, write_results=False)["soft"]
    assert {rid for f in findings if f["rule_id"] == "jurisdiction_mismatch"
            for rid in f["entity_ids"] if rid in records} == {kind, paired, "other"}
