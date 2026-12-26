"""A year written next to `date` instead of in it: `check` reports it, write commands move it or refuse."""
from __future__ import annotations

import json

import pytest

from test_coverage_warnings import _bundle, _workspace
from engine.__main__ import main
from engine.core.edits import show_record, update_event, update_record
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import ValidationError, apply_record_bundle, outside_date_findings

EMPTY = {"iso": None, "year": None, "month": None, "day": None, "precision": "unknown",
         "orig_calendar": "gregorian", "orig_text": ""}


def _event_path(root):
    return CanonicalStore(root).event_shard_path({"volume_id": "vol_x"})


def _event(root):
    return read_json(_event_path(root))["ev_rec_1"]


def _with(fields, date=None):
    bundle = _bundle()
    event = bundle["events"][0]
    event.pop("date")
    if date is not None:
        event["date"] = date
    event.update(fields)
    return bundle


@pytest.mark.parametrize("fields,iso,precision", [
    ({"year": 1772}, "1772", "year"),
    ({"year": 1772, "precision": "exact"}, "1772", "year"),
    ({"year": 1772, "precision": "about"}, "1772", "approx"),
    ({"year": 1772, "precision": "circa"}, "1772", "approx"),
    ({"year": 1772, "precision": "before"}, "1772", "before"),
    ({"year": 1772, "precision": "after"}, "1772", "after"),
    ({"year": 1772, "month": 3, "precision": "month"}, "1772-03", "month"),
    ({"year": 1772, "month": 3, "day": 2, "precision": "exact"}, "1772-03-02", "exact"),
    ({"year": 1772, "month": 3, "day": 2, "date_iso": "1772-03-02"}, "1772-03-02", "exact"),
    ({"year": 1772, "date_iso": "1772-03-02"}, "1772-03-02", "exact"),
    ({"date_iso": "1772-03-02"}, "1772-03-02", "exact"),
    ({"iso": "1772-03"}, "1772-03", "month"),
    ({"year": 1772, "year_end": 1775, "precision": "range"}, "1772", "range"),
])
@pytest.mark.parametrize("date", [None, EMPTY])
def test_record_apply_moves_a_clear_date(tmp_path, fields, iso, precision, date):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _with(fields, date))
    event = _event(root)
    assert (event["date"]["iso"], event["date"]["year"], event["date"]["precision"]) == (iso, 1772, precision)
    assert event["date"].get("year_end") == fields.get("year_end")
    assert not {"year", "precision", "month", "day", "year_end", "date_iso", "iso"} & event.keys()


@pytest.mark.parametrize("fields,date", [
    ({"year": 1772, "precision": "blabla"}, None),
    ({"year": "1772"}, None),
    ({"year": True}, None),
    ({"precision": "about"}, None),
    ({"year": 1772, "month": 13}, None),
    ({"year": 1772, "day": 2}, None),
    ({"year": 1772, "month": 2, "day": 30}, None),
    ({"year": 1772, "precision": "range"}, None),
    ({"year": 1772, "year_end": 1775}, None),
    ({"year": 1772, "date_iso": "1773"}, None),
    ({"year": 1773, "date_iso": "1772-03-02"}, None),
    ({"date_iso": "1772-13-02"}, None),
    ({"date_iso": "March 1772"}, None),
    ({"date_iso": "1772-03-03"}, "1772-03-02"),
    ({"year": 1773}, "1772-03-02"),
    ({"year": 1772}, {"month": 3, "day": 2, "precision": "before"}),
    ({"year": 1772}, {"precision": "approx"}),
    ({"year": 1772}, {"orig_text": "about 1772"}),
    ({"year": 1772}, "blabla"),
    ({"year": 1772}, "unknown"),
    ({"year": 1772}, "gregorian"),
    ({"year": 1772}, {"orig_text": "unknown"}),
    ({"year": 1772}, {"orig_calendar": "republican"}),
    ({"year": 1772, "precision": "about"}, "1772"),
])
def test_record_apply_refuses_an_unclear_date(tmp_path, fields, date):
    root = _workspace(tmp_path)
    with pytest.raises(ValidationError, match="Event 'ev_rec_1'.*`date`"):
        apply_record_bundle(root, _with(fields, date))


def test_an_equal_copy_next_to_the_date_is_accepted(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _with({"year": 1772, "precision": "exact"}, "1772-03-02"))
    assert _event(root)["date"]["iso"] == "1772-03-02"


def test_a_record_with_the_year_outside(tmp_path):
    root = _workspace(tmp_path)
    bundle = _bundle()
    del bundle["record"]["date"]
    bundle["record"]["year"] = 1772
    apply_record_bundle(root, bundle)
    record = show_record(root, "rec_1")
    assert record["date"]["iso"] == "1772" and "year" not in record


def test_a_record_with_a_partial_date_and_the_year_outside_is_refused(tmp_path):
    for n, date in enumerate(({"month": 3, "precision": "before"}, "blabla", "unknown")):
        bundle = _bundle()
        bundle["record"].update(date=date, year=1772)
        with pytest.raises(ValidationError, match="Record 'rec_1'.*`date`"):
            apply_record_bundle(_workspace(tmp_path / str(n)), bundle)


def test_check_reports_a_precision_alone(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    path = _event_path(root)
    events = read_json(path)
    events["ev_rec_1"].update(date={}, precision="about")
    write_json_atomic(path, events)
    finding, = outside_date_findings(CanonicalStore(root))
    assert finding["entity_ids"] == ["ev_rec_1"]


def _break(root):
    """Store the shape older bundles left behind."""
    path = _event_path(root)
    events = read_json(path)
    events["ev_rec_1"].update(date=dict(EMPTY), year=1772, precision="about")
    write_json_atomic(path, events)
    path = CanonicalStore(root).record_shard_path("vol_x")
    records = read_json(path)
    records["rec_1"].update(date=dict(EMPTY), year=1772)
    write_json_atomic(path, records)


def test_check_reports_them_and_an_edit_of_the_date_repairs_them(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    _break(root)

    def found():
        main(["--root", root, "check", "--json"])
        result = json.loads(capsys.readouterr().out)
        return [f for f in result["soft"] if f["rule_id"] == "date_outside_date_field"]

    finding, = found()
    assert finding["entity_ids"] == ["ev_rec_1", "rec_1"] and "1 event and 1 record" in finding["message"]
    assert update_event(root, "ev_rec_1", {"detail": "Later"})["changed"] == ["detail"]
    assert _event(root)["year"] == 1772   # an unrelated edit doesn't change what is known about the date
    assert update_event(root, "ev_rec_1", {"date": "about 1772"})["changed"] == ["date", "precision", "year"]
    assert update_record(root, "rec_1", {"date": "1772-03-02"})["changed"] == ["date", "year"]
    assert "year" not in _event(root) and "precision" not in _event(root)
    assert found() == []


def test_a_corrected_bundle_replaces_a_record_with_the_year_outside(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle())
    _break(root)
    apply_record_bundle(root, dict(_bundle(), new_persons=[]))
    assert "year" not in show_record(root, "rec_1") and "year" not in _event(root)
