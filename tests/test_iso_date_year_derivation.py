"""Regression tests for deriving year/month/day from date.iso during sync."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import connect_db, default_db_path, sync_db


def test_sync_derives_event_and_computed_years_from_date_iso_when_year_omitted(tmp_path: Path):
    ws = tmp_path / "ws"
    (ws / "data" / "persons").mkdir(parents=True)
    (ws / "data" / "events" / "by-volume").mkdir(parents=True)
    (ws / "data" / "records").mkdir(parents=True)
    (ws / "data" / "volumes.json").write_text(
        json.dumps({"v_deaths": {"id": "v_deaths", "title": "Death list", "portal": "data.gouv.fr"}}),
        encoding="utf-8",
    )
    (ws / "project.json").write_text(
        json.dumps({
            "name": "Test Tree",
            "locale": "fr",
            "adapters": ["fr"],
            "living_policy": {"presumed_dead_after_years": 100, "show_on_web": True},
        }),
        encoding="utf-8",
    )
    (ws / "data" / "persons" / "0.json").write_text(
        json.dumps({
            "I_DEC": {
                "id": "I_DEC",
                "slug": "jean-martin-1920",
                "given_name": "Jean",
                "surname": "Martin",
                "full_name": "Jean Martin",
                "sex": "M",
            },
            "I_PARTIAL": {
                "id": "I_PARTIAL",
                "slug": "luc-martin-1910",
                "given_name": "Luc",
                "surname": "Martin",
                "full_name": "Luc Martin",
                "sex": "M",
            },
        }),
        encoding="utf-8",
    )
    (ws / "data" / "records" / "v_deaths.json").write_text(
        json.dumps({
            "rec_1": {
                "id": "rec_1",
                "volume_id": "v_deaths",
                "kind": "death",
                "date": {"iso": "1980-06-15", "precision": "exact"},
                "title": "Death entry",
            }
        }),
        encoding="utf-8",
    )
    (ws / "data" / "events" / "by-volume" / "v_deaths.json").write_text(
        json.dumps({
            "ev_b": {
                "id": "ev_b",
                "kind": "birth",
                "status": "accepted",
                "date": {"iso": "1920-01-15", "precision": "exact"},
                "participants": [{"person_id": "I_DEC", "role": "principal"}],
                "evidence": [{"record_id": "rec_1", "confidence": "prob"}],
            },
            "ev_d": {
                "id": "ev_d",
                "kind": "death",
                "status": "accepted",
                "date": {"iso": "1980-06-15", "precision": "exact"},
                "participants": [{"person_id": "I_DEC", "role": "principal"}],
                "evidence": [{"record_id": "rec_1", "confidence": "prob"}],
            },
            "ev_zero_md": {
                "id": "ev_zero_md",
                "kind": "birth",
                "status": "accepted",
                "date": {"iso": "1910-00-00", "precision": "year"},
                "participants": [{"person_id": "I_PARTIAL", "role": "principal"}],
                "evidence": [{"record_id": "rec_1", "confidence": "prob"}],
            },
        }),
        encoding="utf-8",
    )

    sync_db(str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        ev_years = {r["id"]: (r["year"], r["month"], r["day"]) for r in con.execute("SELECT id, year, month, day FROM events")}
        assert ev_years["ev_b"] == (1920, 1, 15)
        assert ev_years["ev_d"] == (1980, 6, 15)
        assert ev_years["ev_zero_md"] == (1910, None, None)
        rec_y = con.execute("SELECT year FROM records WHERE id='rec_1'").fetchone()[0]
        assert rec_y == 1980
        pc = con.execute("SELECT birth_year, birth_date, death_year, death_date, is_living FROM person_computed WHERE person_id='I_DEC'").fetchone()
        assert (pc["birth_year"], pc["birth_date"], pc["death_year"], pc["death_date"], pc["is_living"]) == (
            1920, "1920-01-15", 1980, "1980-06-15", 0
        )
    finally:
        con.close()
