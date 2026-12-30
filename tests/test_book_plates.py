"""Archival plates in the book: the marked entry and its text. All people and records are synthetic."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (ROOT, os.path.join(ROOT, "tests")) if p not in sys.path]

from engine.core.book_model import build_book_model, strings_for
from engine.core.export_book import _render_plates_gallery, build_book_html, export_book
from test_export_book import _seed_book_workspace

REC = "rec_1750_bapt"


def jpeg(path, width, height):
    """A file whose header gives this size; nothing here decodes the picture."""
    size = height.to_bytes(2, "big") + width.to_bytes(2, "big")
    path.write_bytes(b"\xff\xd8\xff\xc0\x00\x11\x08" + size + b"\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01\xff\xd9")


def workspace(tmp_path, size=(3000, 2120), locale="en", **fields):
    root, db_path = _seed_book_workspace(tmp_path, locale=locale)
    jpeg(root / "crops" / f"{REC}.jpg", *size)
    con = sqlite3.connect(str(db_path))
    if "boxes" in fields:
        fields["boxes_json"] = json.dumps(fields.pop("boxes"))
    for column, value in fields.items():
        con.execute(f"UPDATE records SET {column}=? WHERE id=?", (value, REC))
    con.commit()
    return root, con


def plate(root, con, **kw):
    model = build_book_model(con, root, scope="family", **kw)
    return model, next(p for c in model.chapters for p in c.archival_plates if p.record_id == REC)


def draw(pl, profile="print", locale="en"):
    return _render_plates_gallery([pl], strings_for(locale), None, profile)


ENTRY = [0.04, 0.4, 0.96, 0.532]


@pytest.mark.parametrize("locale,translation,transcription", [
    ("en", "Translation", "Transcription"), ("cs", "Překlad", "Přepis"), ("fr", "Traduction", "Transcription")])
def test_translation_comes_before_the_transcription(tmp_path, locale, translation, transcription):
    root, con = workspace(tmp_path, locale=locale, orig_text="Josephus <filius>\nfabri (?)", translation_text="Josef, son of a smith")
    _, pl = plate(root, con)
    html = draw(pl, locale=locale)
    assert f"<b>{translation}</b>Josef, son of a smith<" in html and "Josephus" not in html
    con.execute("UPDATE records SET translation_text='  '")
    _, pl = plate(root, con)
    assert f"<b>{transcription}</b>Josephus &lt;filius&gt;\nfabri (?)<" in draw(pl, locale=locale)


@pytest.mark.parametrize("profile", ["print", "mobile", "screen"])
def test_each_box_is_outlined(tmp_path, profile):
    root, con = workspace(tmp_path, boxes=[ENTRY, [0.1, 0.6, 0.3, 0.7]])
    html = draw(plate(root, con)[1], profile)
    assert re.findall(r'<i class="plate-mark" style="([^"]+)"', html) == [
        "left:4%;top:40%;width:92%;height:13.2%", "left:10%;top:60%;width:20%;height:10%"]


def test_a_box_that_fills_the_strip_is_not_outlined(tmp_path):
    root, con = workspace(tmp_path, size=(2800, 290), boxes=[[0.01, 0.03, 0.99, 0.97]], translation_text="Josef")
    html = draw(plate(root, con)[1])
    assert "plate-mark" not in html and "Josef" in html


def test_a_plate_without_boxes_and_text_stays_as_it_was(tmp_path):
    root, con = workspace(tmp_path)
    pl = plate(root, con)[1]
    html = draw(pl)
    assert f'<figure class="plate-fig"><img class="art-plate" src="file://{pl.crop_path}" alt="{pl.title}"/><figcaption' in html
    assert "plate-text" not in html and "plate-mark" not in html


@pytest.mark.parametrize("boxes", ["", "null", "[[1,2]]", '{"a":1}', '[["a",0,1,1]]', "[[0.5,0.5,0.4,0.9]]"])
def test_damaged_boxes_give_a_plain_plate(tmp_path, boxes):
    root, con = workspace(tmp_path, boxes_json=boxes)
    assert "plate-mark" not in draw(plate(root, con)[1])


def test_an_image_without_a_readable_size_gets_no_outline(tmp_path):
    root, con = workspace(tmp_path, boxes=[ENTRY])
    (root / "crops" / f"{REC}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    assert "plate-mark" not in draw(plate(root, con)[1])


def test_long_text_may_run_on_to_the_next_page(tmp_path):
    root, con = workspace(tmp_path, translation_text="A long entry. " * 200)
    model, pl = plate(root, con)
    html = draw(pl)
    assert html.count("A long entry.") == 200
    assert 'class="plate-fig plate-long"' in html and 'class="gallery-start plate-long"' in html
    page = build_book_html(model, theme_name="heirloom", profile="print")
    assert re.search(r"\.plate-long \{ break-inside: auto; \}", page)
    assert re.search(r"\.plate-text b \{[^}]*break-after: avoid", page)


@pytest.mark.parametrize("size,profile,dim", [
    ((2800, 290), "print", "2050x820>"), ((3000, 2120), "print", "1200x820>"), ((2800, 290), "mobile", "760x540>")])
def test_a_wide_strip_is_prepared_sharp_enough_for_print(tmp_path, monkeypatch, size, profile, dim):
    root, con = workspace(tmp_path, size=size, translation_text="Josef")
    asked = []
    monkeypatch.setattr("engine.core.export_book._prepare_image_uri", lambda path, thumbs, max_dim, quality: asked.append(max_dim) or "x")
    draw(plate(root, con)[1], profile)
    assert asked == [dim]


@pytest.mark.parametrize("edition", ["general", "personal"])
@pytest.mark.parametrize("change", [
    "UPDATE records SET translation_text='Godfather was Petr Kovář' WHERE id='rec_1750_bapt'",
    "UPDATE records SET translation_text='Godfather was PETR  KOVÁŘ' WHERE id='rec_1750_bapt'",
])
def test_text_near_a_living_person_is_left_out_and_reported(tmp_path, edition, change):
    root, con = workspace(tmp_path, boxes=[ENTRY], translation_text="Josef, son of a smith")
    con.execute(change)
    con.commit()
    model, pl = plate(root, con, edition=edition)
    html = draw(pl)
    assert "plate-text" not in html and "plate-mark" in html
    assert model.plates_without_text == [REC]
    out = export_book(con, root, out_path=str(tmp_path / "book.html"), scope="family", edition=edition)
    assert out["privacy"]["plates_without_text"] == [REC]


LINK = "INSERT INTO person_records (person_id, record_id, via, role) VALUES ('I2', 'rec_1750_bapt', 'event', ?)"


@pytest.mark.parametrize("rendition", ["proof", "shared"])
def test_a_record_that_mentions_a_living_person_has_no_plate(tmp_path, rendition):
    """Its scan stays out as a whole, so there is nothing for a text to stand under."""
    root, con = workspace(tmp_path, boxes=[ENTRY], translation_text="Josef, son of a smith")
    con.execute(LINK, ("witness",))
    con.commit()
    model = build_book_model(con, root, scope="family", rendition=rendition)
    assert not [p for c in model.chapters for p in c.archival_plates if p.record_id == REC]
    out = export_book(con, root, out_path=str(tmp_path / "book.html"), scope="family", rendition=rendition)
    assert "son of a smith" not in (tmp_path / "book.html").read_text(encoding="utf-8")
    assert {r["id"]: r["treatment"] for r in out["privacy"]["living_records"]}[REC] == "reduced"


def test_an_official_without_dates_does_not_take_the_text_but_their_name_does(tmp_path):
    root, con = workspace(tmp_path, translation_text="Josef, son of a smith")
    con.execute(LINK, ("officiant",))
    model, pl = plate(root, con)
    assert "son of a smith" in draw(pl) and model.plates_without_text == []
    con.execute("UPDATE records SET translation_text='Baptised by Petr Kovář' WHERE id=?", (REC,))
    model, pl = plate(root, con)
    assert "Petr" not in draw(pl) and model.plates_without_text == [REC]


def test_text_that_names_a_restricted_person_is_left_out(tmp_path):
    root, con = workspace(tmp_path, translation_text="Neighbour: Jakub Kovář")
    assert "Jakub" in draw(plate(root, con)[1])
    con.execute("UPDATE persons SET privacy='restricted' WHERE id='I200'")
    model, pl = plate(root, con)
    assert "Jakub" not in draw(pl) and model.plates_without_text == [REC]


@pytest.mark.parametrize("rendition", ["proof", "shared"])
def test_restricted_birth_withholds_the_entire_baptism_plate(tmp_path, rendition):
    root, con = workspace(tmp_path, title="Parish baptism entry", summary="Written in violet ink",
                          translation_text="Josef, born 3 May")
    model, pl = plate(root, con, rendition=rendition)
    assert REC in model.source_no_by_record
    details = (f"{REC}.jpg", pl.title, pl.summary, pl.date_str, pl.url, pl.text)
    before = build_book_html(model)
    for detail in details:
        assert detail and detail in before

    con.execute("UPDATE persons SET extra_json=? WHERE id='I32'", (json.dumps({"restricted_events": ["birth"]}),))
    model = build_book_model(con, root, scope="family", rendition=rendition)
    assert REC not in model.source_no_by_record
    assert not any(p.record_id == REC for chapter in model.chapters for p in chapter.archival_plates)
    after = build_book_html(model)
    for detail in details:
        assert detail not in after


def test_text_about_someone_with_a_restricted_event_is_left_out(tmp_path):
    root, con = workspace(tmp_path, translation_text="Josef, died 3 May")
    assert "died 3 May" in draw(plate(root, con)[1])
    con.execute("UPDATE persons SET extra_json=? WHERE id='I32'", (json.dumps({"restricted_events": ["death"]}),))
    model, pl = plate(root, con)
    assert "died 3 May" not in draw(pl) and model.plates_without_text == [REC]


def test_a_shared_book_with_plate_text_passes_clearance(tmp_path):
    root, con = workspace(tmp_path, translation_text="Godfather was Petr Kovář", orig_text="Petrus")
    out = export_book(con, root, out_path=str(tmp_path / "book.html"), scope="lineage", target="kovar", rendition="shared")
    assert out["privacy"]["clearance"] == "passed"
    assert "Petr Kovář" not in (tmp_path / "book.html").read_text(encoding="utf-8")
