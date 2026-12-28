"""The redacted GEDCOM export on large trees: texts older than a withheld person, a grouped report and its review.

All people and places here are invented.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import large_tree  # noqa: E402
from engine.core.db import connect_db  # noqa: E402
from engine.core.export_gedcom import export_gedcom  # noqa: E402
from engine.core.gedcom_review import mark_reviewed, reviewed_codes, write_findings  # noqa: E402
from engine.core.publication_privacy import SharedEditionBlocked  # noqa: E402
from test_engine_bridges import CLI, _seed_family  # noqa: E402


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    return _seed_family(tmp_path_factory.mktemp("seed"))[1]


@pytest.fixture
def con(seeded, tmp_path):
    """I1 Pavel Novák, born 1987, lives. I2 Jan Novák is dead, and his baptism of 1955 cites rec_bapt_jan. For these
    tests the record is a parish entry of 1850 about D1, an older Pavel Novák."""
    con = connect_db(shutil.copy(seeded, tmp_path / "engine.sqlite"), read_only=False)
    con.execute("UPDATE records SET date_iso='1850-05-03', year=1850, date_text='3. 5. 1850', title='Baptism', kind='baptism' "
                "WHERE id='rec_bapt_jan'")
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) VALUES ('D1', 'Pavel', 'Novák', 'Pavel Novák', 't')")
    con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, birth_year) VALUES ('D1', 1, 0, 1850)")
    yield con
    con.close()


def _link(con, pid="D1", rid="rec_bapt_jan"):
    con.execute("INSERT INTO person_records(person_id, record_id, via, confidence) VALUES (?, ?, 'test', 'doc')", (pid, rid))


def _review(con, **kwargs):
    """The report of a refused export, or None when it went through."""
    try:
        export_gedcom(con, privacy=kwargs.pop("privacy", "web"), today_year=2026, **kwargs)
    except SharedEditionBlocked as exc:
        return exc.review
    return None


def _entries(review):
    return sorted({entry for person in review["people"] for case in person["cases"] for entry in case["entries"]})


def _record(con, **values):
    for column, value in values.items():
        con.execute(f"UPDATE records SET {column}=? WHERE id='rec_bapt_jan'", (value,))


@pytest.mark.parametrize("values", [
    {"title": "Baptism of Pavel Novák"},
    {"translation_text": "Baptised: Pavel Novák, son of a miller."},
    {"summary": "Baptism of Pavel Novák", "orig_text": "pokřtěn Pavel Novák"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850-57"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850?"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850 a 1857"},
    {"title": "Baptism of Pavel Novák", "date_text": "entre 1850 et 1857"},
    {"title": "Baptism of Pavel Novák", "date_text": "12 mai 1810, acte 5"},
    {"title": "Baptism of Pavel Novák", "date_text": "an X"},
    {"title": "Baptism of Pavel Novák", "date_text": "17 brumaire an X"},
    {"title": "Baptism of Pavel Novák", "date_text": "an X-an XII (1801-1804)"},
    {"title": "Baptism of Pavel Novák", "date_text": "mil huit cent vingt et le vingt quatre octobre", "date_iso": "1820-10-24"},
    {"title": "Baptism of Pavel Novák", "date_text": "ce troisième février mil sept cent soixante neuf", "date_iso": "1769-02-03"},
    {"title": "Baptism of Pavel Novák", "date_text": "vingt huit floréal l'an 9me de la République française", "date_iso": "1801-05-18"},
    {"title": "Baptism of Pavel Novák", "date_text": "Ce Jourd'huy 9e 9bre 1749", "date_iso": "1749-11-09"},
    {"title": "Baptism of Pavel Novák", "date_text": "mil huit cent vingt", "date_iso": "1820"},
    {"title": "Baptism of Pavel Novák", "date_text": "", "date_iso": "1850"},  # a year alone may be a rough one
    {"title": "Baptism of Pavel Novák", "date_text": "about 1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850-1880"},
    {"title": "Baptism of Pavel Novák", "date_text": "v roce 1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "en l'an 1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "on 5 May 1850"},
])
def test_an_old_register_entry_cannot_mean_someone_born_later(con, values):
    _record(con, **values)
    assert _review(con) is None


@pytest.mark.parametrize("values", [
    # The entry may be too young, or its date does not say how young it is.
    {"title": "Baptism of Pavel Novák", "date_text": "1850-1990"},
    {"title": "Baptism of Pavel Novák", "date_text": "register 1850-1990"},
    {"title": "Baptism of Pavel Novák", "date_text": "after 1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850 onwards"},
    {"title": "Baptism of Pavel Novák", "date_text": "about 1850 onwards"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850-"},
    {"title": "Baptism of Pavel Novák", "date_text": "od 1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "1850 позже", "date_iso": "1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "1950-87"},
    {"title": "Baptism of Pavel Novák", "date_text": "20. století", "date_iso": "1901"},
    {"title": "Baptism of Pavel Novák", "date_text": "1857, od 1850"},
    {"title": "Baptism of Pavel Novák", "date_text": "after an X", "date_iso": "1801"},
    {"title": "Baptism of Pavel Novák", "date_text": "après an X", "date_iso": "1801"},
    {"title": "Baptism of Pavel Novák", "date_text": "depuis l'an X", "date_iso": "1801"},
    {"title": "Baptism of Pavel Novák", "date_text": "1979-15", "date_iso": "1979"},
    {"title": "Baptism of Pavel Novák", "date_text": "1979/05", "date_iso": "1979"},
    {"title": "Baptism of Pavel Novák", "date_text": "an X et suivants", "date_iso": "1801"},
    {"title": "Baptism of Pavel Novák", "date_text": "mil neuf cent quatre vingt sept", "date_iso": "1987-02-03"},
    {"title": "Baptism of Pavel Novák", "date_text": "mil neuf cent quatre vingt", "date_iso": "1980"},
    {"title": "Baptism of Pavel Novák", "date_text": "mil sept cent, copie de 1990", "date_iso": "1700-01-01"},
    {"title": "Baptism of Pavel Novák", "date_text": "nicht vor mil huit cent", "date_iso": ""},
    {"title": "Baptism of Pavel Novák", "date_text": "", "date_iso": "1980"},
    {"title": "Baptism of Pavel Novák", "date_text": "", "date_iso": ""},
    {"title": "Baptism of Pavel Novák", "date_text": "3. 5. 1987", "date_iso": "1987-05-03"},
    # A later year in the text: a marginal note, or a remark of today.
    {"translation_text": "Baptised: Jan. In the margin: 1999 extract for Pavel Novák."},
    {"translation_text": "Baptised: Jan. Pavel Novák will photograph the book in 2099."},
    {"title": "Baptism, photographed in 2020 by Pavel Novák"},
    {"summary": "Baptism of Pavel Novák, read in 2020"},
    # The date of these is not the date of what is written.
    {"title": "Portrait from the album of Pavel Novák", "kind": "family_document"},
    {"title": "Memories of Pavel Novák", "kind": "interview"},
    {"title": "Tree of Pavel Novák", "extraction_state": "cited"},
    {"url": "https://example.org/album/Pavel-Novák"},
    {"scan": "copy of Pavel Novák"},
    # The second mention is one too many for the one namesake in the record.
    {"summary": "Baptism of Pavel Novák, copied by Pavel Novák"},
    {"summary": "Pavel Novák, Pavel Novák"},
])
def test_in_doubt_the_finding_stays(con, values):
    _record(con, **values)
    review = _review(con)
    assert review and [p["id"] for p in review["people"]] == ["I1"]


def test_a_summary_needs_the_name_in_the_record_itself(con):
    field = "summary"
    _record(con, **{field: "Baptism, copied by Pavel Novák"})
    assert _entries(_review(con)) == [f"record rec_bapt_jan, {field}"]
    _record(con, **{field: "Baptism of Pavel Novák"}, orig_text="baptizatus est Paulus")
    assert _review(con)
    _record(con, orig_text="pokřtěn Pavel Novák")
    assert _review(con) is None
    _record(con, orig_text="pokřtěn Jan; 1999 výpis pro: Pavel Novák")
    assert _review(con)


def test_a_mention_counts_once_however_many_forms_of_the_name_fit(con):
    con.execute("UPDATE persons SET given_name='Pavel Karel', full_name='Pavel Karel Novák' WHERE id='I1'")
    _record(con, orig_text="Pokřtěn Pavel Karel Novák.", title="Entry of Pavel Karel Novák")
    assert _review(con) is None
    _record(con, title="Baptism of Pavel Karel Novák, copied by Pavel K. Novák")
    assert _review(con)


def test_a_damaged_store_stops_only_an_export_that_needs_it(con, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "gedcom-review.json").write_text("{", encoding="utf-8")
    _same_note(con, "I2")
    assert "elder" in export_gedcom(con, privacy="full", reviewed=lambda: reviewed_codes(tmp_path))
    with pytest.raises(ValueError, match="gedcom-review.json"):
        export_gedcom(con, privacy="web", reviewed=lambda: reviewed_codes(tmp_path))


ABOUT_D1 = [
    ("Pavel Novák sells a field", True),
    ("Roku 1931 prodal Pavel Novák pole", True),
    ("Pavel Novák sells a field to Matěj Dvořák", True),
    ("Pavel Novák, died in 1935", True),                      # D1's own year of death, after the record
    ("Pavel Novák and Pavel Novák the younger", False),
    ("Pavel Novák, seen again in 1999", False),
    ("Sold in 1930. Extract of 1999 for Pavel Novák", False),
    ("The grandson Pavel Novák keeps the paper", False),
    ("Fotografii má pravnuk Pavel Novák", False),
    ("Pavel Novák has the farm today", False),
    ("Copied by Pavel Novák", False),
    ("Pavel Novák of Zelená Lhota", False),                   # where only I1 lived
    ("Pavel Novák, son of Karel Moss", False),                # I1's father
]


def _lifetime(con):
    """A family paper of 1931. I1 is undated and could have been alive. D1 died in 1935."""
    con.execute("DELETE FROM events WHERE id='ev_pavel_b'")
    con.execute("UPDATE person_computed SET birth_year=NULL, est_birth_min=1901 WHERE person_id='I1'")
    con.execute("UPDATE person_computed SET death_year=1935 WHERE person_id='D1'")
    con.execute("INSERT INTO places(id, name, source_file) VALUES ('pl_z', 'Zelená Lhota', 't')")
    con.execute("INSERT INTO events(id, kind, place_id, source_file) VALUES ('ev_z', 'residence', 'pl_z', 't')")
    con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) VALUES ('ev_z', 'I1', 'resident', 't')")
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) VALUES ('K1', 'Karel', 'Moss', 'Karel Moss', 't')")
    con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, death_year) VALUES ('K1', 1, 0, 1950)")
    con.execute("INSERT INTO relationships(id, kind, from_person_id, to_person_id, role, source_file) "
                "VALUES ('r_k', 'parent_child', 'K1', 'I1', 'father', 't')")
    _record(con, kind="family_document", date_iso="1931", year=1931, date_text="1931")


def test_a_given_name_with_the_birth_year_is_a_mention_of_its_own(con):
    _lifetime(con)
    con.execute("UPDATE person_computed SET birth_year=1987, est_birth_min=1987 WHERE person_id='I1'")
    _link(con)
    filler = "The mill had a wheel. " * 8
    _record(con, summary=f"Pavel Novák worked at the mill. {filler}")
    assert _review(con) is None
    for later in ("Pavel born 1987 lives here.", "Pavel, 1987", "In 1987 came Pavel"):
        _record(con, summary=f"Pavel Novák worked at the mill. {filler}{later}")
        assert _review(con), later
        con.execute("UPDATE persons SET notes=? WHERE id='D1'", (f"Pavel Novák, miller. {filler}{later}",))
        assert "person D1, notes" in _entries(_review(con)), later


@pytest.mark.parametrize("field", ["title", "summary", "translation_text"])
@pytest.mark.parametrize("text,clear", ABOUT_D1)
def test_a_linked_namesake_explains_the_name_whatever_the_date(con, field, text, clear):
    _lifetime(con)
    _record(con, **{field: text})
    assert _review(con)  # nobody is linked yet
    _link(con)
    assert (_review(con) is None) == clear


def test_two_linked_namesakes_explain_two_mentions(con):
    _lifetime(con)
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) VALUES ('D4', 'Pavel', 'Novák', 'Pavel Novák', 't')")
    con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living) VALUES ('D4', 1, 0)")
    _record(con, summary="Pavel Novák and Pavel Novák the younger")
    _link(con)
    assert _review(con)
    _link(con, "D4")
    assert _review(con) is None


def test_a_relative_or_place_that_both_have_is_no_hint(con):
    _lifetime(con)
    _link(con)
    _record(con, summary="Pavel Novák of Zelená Lhota, son of Karel Moss")
    con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) VALUES ('ev_z', 'D1', 'resident', 't')")
    con.execute("INSERT INTO relationships(id, kind, from_person_id, to_person_id, role, source_file) "
                "VALUES ('r_k2', 'parent_child', 'K1', 'D1', 'father', 't')")
    assert _review(con) is None


@pytest.mark.parametrize("note,clear", [
    ("Pavel Novák, miller, died in 1935.", True),
    ("Pavel Novák moved to the mill.", True),
    ("Pavel Novák and his son Pavel Novák.", False),
    ("Father of Pavel Novák.", False),
    ("Syn Pavel Novák převzal mlýn.", False),
    ("Pavel Novák, photographed in 1960.", False),
    ("Pavel Novák lives at the mill today.", False),
    ("Pavel Novák, son of Karel Moss", False),
])
def test_a_note_may_repeat_the_name_of_its_own_person(con, note, clear):
    _lifetime(con)
    con.execute("UPDATE persons SET notes=? WHERE id='D1'", (note,))
    assert (_review(con) is None) == clear
    con.execute("UPDATE persons SET notes=? WHERE id='I2'", (note,))
    assert _entries(_review(con))[-1] == "person I2, notes"


def test_a_private_family_volume_dates_nothing(con):
    _record(con, title="Baptism of Pavel Novák")
    con.execute("UPDATE volumes SET extra_json='{\"kind\": \"family_document\"}'")
    assert _review(con)


@pytest.mark.parametrize("sql", [
    "UPDATE person_computed SET est_birth_min=NULL WHERE person_id='I1'",                        # impossible or no window
    "INSERT INTO events(id, kind, status, year, precision, source_file) VALUES ('ev_b2', 'birth', 'disputed', 1840, 'year', 't')",
    "INSERT INTO events(id, kind, status, year, precision, source_file) VALUES ('ev_b2', 'birth', 'disputed', 1990, 'before', 't')",
    "INSERT INTO events(id, kind, status, year, precision, source_file) VALUES ('ev_b2', 'residence', 'accepted', 1845, 'year', 't')",
])
def test_without_a_firm_earliest_birth_nobody_is_ruled_out(con, sql):
    _record(con, title="Baptism of Pavel Novák")
    assert _review(con) is None
    con.execute(sql)
    con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) "
                "SELECT id, 'I1', 'principal', 't' FROM events WHERE id='ev_b2'")
    assert _review(con)


def test_a_person_without_a_birth_goes_by_the_estimate(con):
    con.execute("DELETE FROM event_participants WHERE event_id='ev_pavel_b'")
    con.execute("UPDATE person_computed SET birth_year=NULL, est_birth_min=1901 WHERE person_id='I1'")
    _record(con, title="Baptism of Pavel Novák")
    assert _review(con) is None
    _record(con, date_text="3. 5. 1902", date_iso="1902-05-03")
    assert _review(con)


def test_a_birth_event_without_a_year_leaves_the_estimate_alone(con):
    con.execute("UPDATE events SET year=NULL, date_iso=NULL, precision='unknown' WHERE id='ev_pavel_b'")
    con.execute("UPDATE person_computed SET birth_year=NULL, est_birth_min=1852 WHERE person_id='I1'")
    _record(con, title="Baptism of Pavel Novák")
    assert _review(con) is None
    # An age counted in whole years can be one year out.
    con.execute("UPDATE person_computed SET est_birth_min=1851 WHERE person_id='I1'")
    assert _review(con)


@pytest.mark.parametrize("title,clear", [
    ("Baptism of Pavel Novák", True),
    ("Křest Pavla Nováka, otec Jan Novák", True),
    ("Baptême de Pavel Novák, fils de Jan Novák et de Anna Nová", True),
    ("Marriage: Pavel Novák x Anna Nová, Horní Lhota 1850", True),
    ("† Pavel Novák, 3. 5. 1850", True),
    ("Baptism, copied by Pavel Novák", False),
    ("Baptism, by Pavel Novák", False),
    ("Baptism (Pavel Novák)", False),
    ("Opsal Pavel Novák", False),
    ("Křest, foto Pavel Novák", False),
    ("Baptism of Jan Novák for Pavel Novák", False),
    ("Baptism of Jan Novák, 2020 Pavel Novák", False),
    ("Pavel Novák", False),
])
def test_a_title_of_act_words_and_names_alone_is_about_the_act(con, title, clear):
    _record(con, title=title)
    assert (_review(con) is None) == clear


def test_the_report_says_why_a_dated_text_was_kept(con):
    _record(con, title="Baptism, copied by Pavel Novák", summary="Pavel Novák, Pavel Novák", date_text="1850 onwards")
    assert _review(con)["kept"] == {"the date of the record is not understood": 2}
    _record(con, date_text="1850")
    assert _review(con)["kept"] == {"the entry does not have the name as often": 2}
    con.execute("UPDATE person_computed SET est_birth_min=NULL WHERE person_id='I1'")
    assert _review(con)["kept"] == {"the person has no earliest birth": 2}


def test_notes_and_events_are_not_dated_by_their_person(con):
    con.execute("UPDATE persons SET notes='Pavel Novák has the farm today' WHERE id='D1'")
    assert _entries(_review(con)) == ["person D1, notes"]


def _same_note(con, *people):
    for pid in people:
        con.execute("UPDATE persons SET notes='Son of Pavel Novák the elder.' WHERE id=?", (pid,))


def test_the_report_groups_equal_texts_under_the_person(con):
    _same_note(con, "I2", "I3")
    con.execute("UPDATE places SET name='Pavel Novák farm' WHERE id='pl_lhota'")
    _record(con, title="Baptism of Pavel Novák")
    review = _review(con)
    assert review["summary"] == {"findings": 3, "texts": 2, "withheld_people": 1, "older_than_the_person": 1, "about_a_published_namesake": 0, "reviewed": 0,
                                 "only_given_name_and_birth_year": 0}
    assert review["fields"] == {"person notes": 2, "place name": 1}
    [person] = review["people"]
    assert (person["id"], person["name"], person["findings"], person["same_name_as"]) == ("I1", "Pavel Novák", 3, ["D1"])
    assert [(c["text"], c["entries"]) for c in person["cases"]] == [
        ("Son of Pavel Novák the elder.", ["person I2, notes", "person I3, notes"]),
        ("Pavel Novák farm", ["place pl_lhota, name"])]


def test_one_decision_covers_the_texts_it_showed_and_no_later_one(con, tmp_path):
    _same_note(con, "I2", "I3")
    path = tmp_path / "findings.json"
    write_findings(path, _review(con))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert mark_reviewed(tmp_path, path) == 0  # nothing is marked yet
    report["people"][0]["reviewed"] = True
    path.write_text(json.dumps(report), encoding="utf-8")
    assert mark_reviewed(tmp_path, path) == 2
    codes = reviewed_codes(tmp_path)
    assert _review(con, reviewed=lambda: codes) is None
    stored = (tmp_path / "data" / "gedcom-review.json").read_text(encoding="utf-8")
    assert "Pavel" not in stored and "I1" not in stored

    # An edit, the same words about another person, and a new text are each asked about.
    con.execute("UPDATE persons SET notes='Son of Pavel Novák the elder. Pavel Novák has the farm.' WHERE id='I2'")
    _same_note(con, "D1")
    review = _review(con, reviewed=lambda: codes)
    assert _entries(review) == ["person D1, notes", "person I2, notes"] and review["summary"]["reviewed"] == 1


def test_a_single_text_can_be_marked(con, tmp_path):
    _same_note(con, "I2")
    con.execute("UPDATE persons SET notes='Pavel Novák has the farm' WHERE id='I3'")
    path = tmp_path / "findings.json"
    write_findings(path, _review(con))
    report = json.loads(path.read_text(encoding="utf-8"))
    next(c for c in report["people"][0]["cases"] if "elder" in c["text"])["reviewed"] = True
    path.write_text(json.dumps(report), encoding="utf-8")
    assert mark_reviewed(tmp_path, path) == 1
    assert _entries(_review(con, reviewed=lambda: reviewed_codes(tmp_path))) == ["person I3, notes"]


@pytest.mark.parametrize("content", ["no json", "[]", '{"people": [{"reviewed": "yes", "cases": []}]}',
                                     '{"people": [{"cases": [{"reviewed": true, "codes": ["x"]}]}]}'])
def test_a_file_that_is_no_report_is_refused(tmp_path, content):
    path = tmp_path / "findings.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        mark_reviewed(tmp_path, path)
    assert not (tmp_path / "data").exists()


def test_a_large_tree_gets_a_short_answer_and_keeps_every_real_mention(seeded, tmp_path):
    con = connect_db(shutil.copy(seeded, tmp_path / "engine.sqlite"), read_only=False)
    try:
        large_tree.build(con)
        review = _review(con)
    finally:
        con.close()
    left = {(entry, person["id"]) for person in review["people"] for case in person["cases"] for entry in case["entries"]}
    assert set(large_tree.PLANTED) <= left
    summary = review["summary"]
    in_records = sum(entry.startswith("record") for entry, _ in left)
    assert summary["older_than_the_person"] > 10 * in_records > 0
    # Before texts were dated, and other people's names set aside, this tree had 12,909 findings about 260 people.
    assert summary["findings"] < 1_500 and summary["withheld_people"] < 60
    # Only people without an earliest birth keep findings in the plain old records.
    planted = {entry for entry, _ in large_tree.PLANTED}
    assert {pid for entry, pid in left if entry.startswith("record") and entry not in planted} \
        <= {f"L{n}" for n in range(0, large_tree.LIVING, 12)}


def test_one_ancestor_does_not_stand_for_everybody_with_a_compound_name(con):
    large_tree.add_compound(con)
    review = _review(con)
    # Before, this branch had 40,080 findings: each of its 40 undated people in all of its 501 texts.
    left = {(entry, person["id"]) for person in review["people"] for case in person["cases"] for entry in case["entries"]}
    assert set(large_tree.PLANTED_COMPOUND) <= left
    assert {entry for entry, _ in left} == {entry for entry, _ in large_tree.PLANTED_COMPOUND} and len(left) < 25


def test_records_of_dead_namesakes_do_not_stand_for_undated_people(con):
    large_tree.add_namesakes(con)
    review = _review(con)
    left = {(entry, person["id"]) for person in review["people"] for case in person["cases"] for entry in case["entries"]}
    assert left == set(large_tree.PLANTED_NAMESAKES)  # 1,624 findings before


def test_cli_answers_in_short_and_takes_the_review(tmp_path):
    root, _ = _seed_family(tmp_path)
    names = [("Pavel", "Novák")] + [(f"Given{c}", "Moss") for c in "abcdefghijklmnopqrstuvwxyz"]
    people = {f"X{n}": {"id": f"X{n}", "given_name": g, "surname": s, "full_name": f"{g} {s}", "sex": "M", "living_override": True}
              for n, (g, s) in enumerate(names) if n}
    shard = next(p for p in (Path(root) / "data" / "persons").rglob("*.json") if '"I2"' in p.read_text(encoding="utf-8"))
    data = json.loads(shard.read_text(encoding="utf-8"))
    data["I2"]["notes"] = ", ".join(f"{g} {s}" for g, s in names)
    shard.write_text(json.dumps({**data, **people}), encoding="utf-8")
    out, findings = tmp_path / "tree.ged", tmp_path / "findings.json"

    def run(*args):
        return subprocess.run(CLI + ["--root", root, "export", "gedcom", *args], capture_output=True, text=True, encoding="utf-8")

    first = run("-o", str(out), "--findings", str(findings))
    answer = json.loads(first.stdout)
    assert first.returncode == 2 and not out.exists()
    assert answer["summary"]["withheld_people"] == 27 and len(answer["people"]) == 10 and answer["more_people"] == 17
    assert "Moss" not in first.stdout and "problems" not in answer and len(first.stdout.splitlines()) < 120
    report = json.loads(findings.read_text(encoding="utf-8"))
    assert len(report["people"]) == 27

    again = run("-o", str(out), "--findings", str(findings))  # it may hold marks already
    assert again.returncode == 2 and "exists" in again.stderr and not out.exists()
    for person in report["people"]:
        person["reviewed"] = True
    findings.write_text(json.dumps(report), encoding="utf-8")
    marked = run("--mark-reviewed", str(findings))
    assert marked.returncode == 0 and "27" in marked.stdout
    assert run("-o", str(out)).returncode == 0 and "Moss" in out.read_text(encoding="utf-8")
    # The connector takes the same decisions.
    from engine.core.publication_selection import open_source
    assert "refused" not in open_source(root, tmp_path / "work")
