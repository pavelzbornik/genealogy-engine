"""Old bundles stored "about" and "circa" for what the engine calls "approx". The sync reads them as "approx"."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from test_coverage_warnings import _bundle, _workspace
from engine.__main__ import main
from engine.core.calendars import PRECISIONS, parse_date, read_precision
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import merge_events, show_record, update_event
from engine.core.export_gedcom import export_gedcom
from engine.core.open_data import _build_date_dict
from engine.core.org_link import _parse_date_obj
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import ValidationError, apply_record_bundle


def _path(root):
    return CanonicalStore(root).event_shard_path({"volume_id": "vol_x"})


def _event(root):
    return read_json(_path(root))["ev_rec_1"]


def _store_precision(root, word):
    events = read_json(_path(root))
    events["ev_rec_1"]["date"] = {"iso": "1772", "year": 1772, "month": None, "day": None, "orig_text": "1772",
                                  "orig_calendar": "gregorian", **({"precision": word} if word else {})}
    write_json_atomic(_path(root), events)
    sync_db(root)


def _db_precision(root):
    con = sqlite3.connect(default_db_path(root))
    try:
        return con.execute("SELECT precision FROM events WHERE id = 'ev_rec_1'").fetchone()[0]
    finally:
        con.close()


@pytest.mark.parametrize("stored,read", [("about", "approx"), ("circa", "approx"), ("approx", "approx"),
                                         ("before", "before"), (None, "unknown"), ("roughly", "roughly")])
def test_the_sync_reads_old_words_and_leaves_the_file_alone(tmp_path, stored, read):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    _store_precision(root, stored)
    before = Path(_path(root)).read_bytes()
    assert _db_precision(root) == read == read_precision(stored)
    assert Path(_path(root)).read_bytes() == before


def test_a_database_of_an_older_engine_is_rebuilt(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    _store_precision(root, "about")
    con = sqlite3.connect(default_db_path(root))
    with con:
        con.execute("UPDATE _meta SET value = '1.3.34' WHERE key = 'schema_version'")
        con.execute("UPDATE events SET precision = 'about' WHERE id = 'ev_rec_1'")
    con.close()
    sync_db(root)
    assert _db_precision(root) == "approx"


def test_the_gedcom_export_says_about(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    _store_precision(root, "about")
    con = connect_db(default_db_path(root), read_only=True)
    text = export_gedcom(con, only_main_component=False)
    con.close()
    assert "2 DATE ABT 1772" in text


@pytest.mark.parametrize("word", ["about", "circa"])
def test_write_commands_store_approx(tmp_path, word):
    root = _workspace(tmp_path)
    date = {"iso": "1772", "year": 1772, "precision": word, "orig_text": "vers 1772"}
    bundle = _bundle()
    bundle["record"]["date"] = bundle["events"][0]["date"] = date
    apply_record_bundle(root, bundle)
    for stored in (show_record(root, "rec_1")["date"], _event(root)["date"]):
        assert (stored["precision"], stored["orig_text"]) == ("approx", "vers 1772")
    update_event(root, "ev_rec_1", {"date": dict(date, year=1773, iso="1773")}, person_id="P1")
    assert _event(root)["date"]["precision"] == "approx"


def test_write_commands_refuse_an_unknown_word(tmp_path):
    root = _workspace(tmp_path)
    date = {"iso": "1772", "year": 1772, "precision": "roughly"}
    bundle = _bundle()
    bundle["events"][0]["date"] = date
    with pytest.raises(ValidationError, match="precision 'roughly'.*event 'ev_rec_1'.*approx"):
        apply_record_bundle(root, bundle)
    apply_record_bundle(root, _bundle())
    with pytest.raises(ValueError, match="roughly"):
        update_event(root, "ev_rec_1", {"date": date}, person_id="P1")


def test_check_has_one_line_for_each_kind(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    _store_precision(root, "about")
    path = CanonicalStore(root).record_shard_path("vol_x")
    records = read_json(path)
    records["rec_1"]["date"]["precision"] = "roughly"
    write_json_atomic(path, records)
    capsys.readouterr()
    main(["--root", root, "check", "--json"])
    found = {f["rule_id"]: f for f in json.loads(capsys.readouterr().out)["soft"] if "precision" in f["rule_id"]}
    assert found["unknown_precision"]["entity_ids"] == ["rec_1"] and "roughly" in found["unknown_precision"]["message"]
    assert found["old_precision_word"]["entity_ids"] == ["ev_rec_1"] and "about: 1" in found["old_precision_word"]["message"]


def test_the_engine_writes_only_words_from_the_list():
    texts = ["1772", "1772-03", "1772-03-02", "about 1772", "before 1772", "after 1772", "between 1770 and 1772", "", "?"]
    assert {parse_date(text)["precision"] for text in texts} <= set(PRECISIONS)
    assert _build_date_dict("1772", approx=True)["precision"] == "approx"


@pytest.mark.parametrize("word", ["about", "circa"])
def test_a_merged_event_takes_the_date_as_approx(tmp_path, word):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    events = read_json(_path(root))
    drop = json.loads(json.dumps(dict(events["ev_rec_1"], id="ev_drop")))
    drop["date"] = {"iso": "1772", "year": 1772, "precision": word}
    events["ev_rec_1"].pop("date")
    write_json_atomic(_path(root), dict(events, ev_drop=drop))
    sync_db(root)
    merge_events(root, "ev_rec_1", "ev_drop", "Same", allow_soft=True)
    assert _event(root)["date"]["precision"] == "approx"


def test_other_writers_do_not_copy_an_unknown_word():
    assert _parse_date_obj(None, None, {"year": 1772, "precision": "circa"})["precision"] == "approx"
    assert _parse_date_obj(None, None, {"year": 1772, "precision": "roughly"}) is None
    for date in ({"year": 1772}, {"year": 1772, "precision": ""}):
        assert _parse_date_obj(None, None, date) == date
