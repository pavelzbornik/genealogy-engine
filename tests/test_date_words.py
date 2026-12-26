"""Uncertain dates written as text keep their uncertainty, and a word the parser doesn't know never gives a firm date."""
from __future__ import annotations

import pytest

from test_coverage_warnings import _bundle, _workspace
from engine.adapters.fr.geneanet_diff import _parse_ged_date_value
from engine.core.batch import run_manifest
from engine.core.calendars import baptism_date_from_birth_pair, date_text_error, parse_date
from engine.core.edits import show_record, update_event, update_record
from engine.core.import_gedcom import _parse_ged_date
from engine.core.storage import CanonicalStore, read_json
from engine.core.writer import ValidationError, apply_record_bundle

ABOUT = ["about", "around", "circa", "Circa", "ca", "ca.", "c.", "cca", "abt", "abt.", "approx.", "approximately",
         "environ", "env.", "vers", "vers l'an", "aux environs de", "autour de", "asi", "kolem", "kolem roku", "okolo",
         "kol.", "přibližně", "priblizne", "zhruba", "um", "etwa", "ungefähr", "ungefahr", "gegen", "zirka",
         "perhaps", "možná", "mozna", "peut-être", "vielleicht", "≈", "~", "EST", "CAL", "v roce asi"]
BEFORE = ["before", "bef", "bef.", "BEF", "před", "pred", "před rokem", "avant", "av.", "avant l'an", "vor",
          "vor dem Jahr", "until", "do", "jusqu'en", "jusqu’en", "bis", "TO"]
AFTER = ["after", "aft.", "AFT", "po", "po roce", "après", "apres", "ap.", "nach", "since", "od", "depuis", "seit", "FROM"]


@pytest.mark.parametrize("word,precision", [(w, "approx") for w in ABOUT] + [(w, "before") for w in BEFORE]
                         + [(w, "after") for w in AFTER])
def test_words_in_front_of_a_year_a_month_and_a_full_date(word, precision):
    for text, iso in (("1716", "1716"), ("duben 1716", "1716-04"), ("avril 1716", "1716-04"), ("4. 1716", "1716-04"),
                      ("5. 4. 1716", "1716-04-05"), ("5 April 1716", "1716-04-05"), ("1716-04-05", "1716-04-05")):
        date = parse_date(f"{word} {text}")
        assert (date["iso"], date["precision"]) == (iso, precision), text
        assert date["orig_text"] == f"{word} {text}"
        assert date_text_error(f"{word} {text}") is None


@pytest.mark.parametrize("text", [
    "between 1710 and 1716", "BET 1710 AND 1716", "mezi 1710 a 1716", "mezi lety 1710 a 1716", "entre 1710 et 1716",
    "zwischen 1710 und 1716", "from 1710 to 1716", "od 1710 do 1716", "de 1710 à 1716", "von 1710 bis 1716",
    "1710-1716", "1710–1716", "mezi 1710–1716", "between 5 May 1710 and about 1716"])
def test_ranges(text):
    date = parse_date(text)
    assert (date["year"], date["year_end"], date["precision"]) == (1710, 1716, "range")
    assert date_text_error(text) is None


@pytest.mark.parametrize("text,iso,precision", [
    ("asi duben 1810", "1810-04", "approx"), ("1716 circa", "1716", "approx"), ("(about 1716)", "1716", "approx"),
    ("c.1716", "1716", "approx"), ("asi před 1716", "1716", "before"), ("nach ca. 1716", "1716", "after"),
    ("vers le 1er mai 1716", "1716-05-01", "approx"), ("le 1er mai 1716", "1716-05-01", "exact"),
    ("1st of May 1716", "1716-05-01", "exact"), ("en 1716", "1716", "year"), ("v roce 1716", "1716", "year"),
    ("r. 1716", "1716", "year"), ("im Jahre 1716", "1716", "year"), ("dne 5. 4. 1716", "1716-04-05", "exact"),
    ("vers le 14 nivôse an VII", "1799-01-03", "approx"), ("9 thermidor de l'an II", "1794-07-27", "exact"),
    ("1716?", "1716", "approx"), ("11 FEB 1731/32", "1731-02-11", "exact")])
def test_other_texts(text, iso, precision):
    date = parse_date(text)
    assert (date["iso"], date["precision"]) == (iso, precision)
    assert date_text_error(text) is None


@pytest.mark.parametrize("text,word", [
    ("blabla 1716", "blabla"), ("nejspíš 1716", "nejspíš"), ("1716 nebo 1717", "nebo"), ("5. 4. 1716 ráno", "ráno"),
    ("5 April 1716 maybee", "maybee"), ("not before 1716", "not"), ("1716 before", "before"),
    ("after before 1716", "before"), ("в 1716", "в"), ("duben nebo květen 1716", "nebo"), ("before blabla 1716", "blabla")])
def test_an_unknown_word_never_gives_a_firm_date(text, word):
    date = parse_date(text)
    assert date["year"] == 1716 and date["orig_text"] == text
    assert date["precision"] not in ("exact", "month", "year")
    message = date_text_error(text)
    assert f'"{word}"' in message and all(w in message for w in ("about", "před", "après", "zwischen"))


def test_foreign_dates_are_read_with_their_text_kept():
    for read in (_parse_ged_date, _parse_ged_date_value):
        date = read("5 APR 1716 (blabla)")
        assert (date["iso"], date["precision"], date["orig_text"]) == ("1716-04-05", "approx", "5 APR 1716 (blabla)")


def test_a_baptism_after_a_birth_is_still_found_with_its_label():
    assert baptism_date_from_birth_pair("1857-02-06", "6. 2. 1857 narozen, 7. 2. 1857 pokřtěn") == "1857-02-07"


def test_write_commands_refuse_an_unknown_word(tmp_path):
    root = _workspace(tmp_path)
    bundle = _bundle()
    bundle["record"]["date"] = "blabla 1772"
    bundle["events"][0]["date"] = "2 mars 1772 tralala"
    with pytest.raises(ValidationError) as caught:
        apply_record_bundle(root, bundle)
    text = str(caught.value)
    assert '"blabla"' in text and "Record 'rec_1'" in text and '"tralala"' in text and "Event 'ev_rec_1'" in text
    apply_record_bundle(root, _bundle())
    with pytest.raises(ValueError, match='"blabla"'):
        update_record(root, "rec_1", {"date": "blabla 1772"})
    with pytest.raises(ValueError, match='"blabla"'):
        update_event(root, "ev_rec_1", {"date": "blabla 1772"})
    result = run_manifest(root, {"steps": [
        {"op": "record update", "record_id": "rec_1", "patch": {"date": "blabla 1772"}}]})
    assert not result["ok"] and '"blabla"' in result["steps"][0]["error"]
    assert show_record(root, "rec_1")["date"]["iso"] == "1772-03-02"
    update_record(root, "rec_1", {"date": "around March 1772"})
    update_event(root, "ev_rec_1", {"date": "around March 1772"})
    event = read_json(CanonicalStore(root).event_shard_path({"volume_id": "vol_x"}))["ev_rec_1"]
    for date in (show_record(root, "rec_1")["date"], event["date"]):
        assert (date["iso"], date["precision"], date["orig_text"]) == ("1772-03", "approx", "around March 1772")
