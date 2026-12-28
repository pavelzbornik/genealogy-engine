"""A redacting GEDCOM export stops when a text it writes names someone the profile withholds.

All people and places here are invented.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from engine.core.db import connect_db  # noqa: E402
from engine.core.export_gedcom import export_gedcom, export_gedcom_bundle  # noqa: E402
from engine.core.publication_privacy import SharedEditionBlocked, WithheldNames  # noqa: E402
from test_engine_bridges import CLI, _seed_family  # noqa: E402

# _seed_family: I1 Pavel Novák, born 1987 and living, with dead parents I2 Jan Novák and I3 Anna Nová.
# Jan's baptism ev_jan_b cites rec_bapt_jan in volume v1, at place pl_lhota and address addr_lhota_81.
REDACTING = ("web", "private")


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    return _seed_family(tmp_path_factory.mktemp("seed"))[1]


@pytest.fixture
def con(seeded, tmp_path):
    con = connect_db(shutil.copy(seeded, tmp_path / "engine.sqlite"), read_only=False)
    # The date of a letter does not date its title, so tests/test_gedcom_review.py alone deals with dates.
    con.execute("UPDATE records SET kind='correspondence'")
    yield con
    con.close()


def _project(con, **values):
    proj = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
    proj.update(values)
    con.execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(proj),))


def _problems(con, privacy="web", **kwargs):
    with pytest.raises(SharedEditionBlocked) as err:
        export_gedcom(con, privacy=privacy, today_year=2026, **kwargs)
    return err.value.problems


def _codes(problems):
    return [re.search(r"review code ([0-9a-f]{12})", p).group(1) for p in problems]


@pytest.mark.parametrize("privacy", REDACTING)
@pytest.mark.parametrize("note", [
    "His grandson Pavel Novák, born 1987, has the farm today.",
    "Grandson PAVEL  NOVAK has the farm.",
    "Grandson Novák, Pavel has the farm.",
    "Grandson Pavel (nar. 1987) has the farm.",
    "In 1987 his grandson Pavel was born.",
    "Letters from Pavel Karel Novák.",
    "Letter from Novák, Ing. Pavel",
    "See https://example.org/people/pavel-nov%C3%A1k",
    "Grandson <b>Pavel</b> Nov&aacute;k",
    "Mail to pavelnovak@example.org",
    "Foto s Pavlem Novákem",
    "Dopis Pavlovi Novákovi",
])
def test_a_note_that_names_a_living_person_stops_the_export(con, privacy, note):
    con.execute("UPDATE persons SET notes=? WHERE id='I2'", (note,))
    problems = _problems(con, privacy)
    assert len(problems) == 1 and problems[0].startswith("person I2, notes: names I1 ")
    assert "Pavel" not in problems[0] and "Nov" not in problems[0] and "1987" not in problems[0]
    assert note.split("\n")[0] in export_gedcom(con, privacy="full")


@pytest.mark.parametrize("note", [
    "The Novák family kept the farm until 1987.",
    "Pavel the miller was his neighbour.",
    "Karel Novák and Pavel Dvořák were the witnesses.",
    "Pavla Nováková was his aunt.",
    "Pavel was the miller here for many years, long before the great flood came and the mill closed in 1987.",
])
def test_a_text_without_a_withheld_name_passes(con, note):
    con.execute("UPDATE persons SET notes=? WHERE id='I2'", (note,))
    assert note[:60] in export_gedcom(con, privacy="web")


def test_maiden_name_and_variants_count(con):
    con.execute("UPDATE persons SET maiden_surname='Stará', name_variants_json=? WHERE id='I1'",
                (json.dumps(["Pablo", {"name": "Paul Newman"}]),))
    for text in ("Pavel Stará", "Pablo Novák", "Paul Newman", "Pablo, 1987"):
        con.execute("UPDATE persons SET notes=? WHERE id='I2'", (text,))
        assert _problems(con)[0].startswith("person I2, notes"), text


# Each place the exporter takes text from, and how the report calls it.
@pytest.mark.parametrize("privacy", REDACTING)
@pytest.mark.parametrize("sql,where", [
    ("UPDATE persons SET given_name='Jan (father of {})' WHERE id='I2'", "person I2, name"),
    ("UPDATE persons SET familysearch_id='{}' WHERE id='I2'", "person I2, FamilySearch id"),
    ("UPDATE places SET name='{} farm' WHERE id='pl_lhota'", "place pl_lhota, name"),
    ("UPDATE addresses SET label='{}' WHERE id='addr_lhota_81'", "address addr_lhota_81, label"),
    ("UPDATE events SET date_iso='x-{0}', orig_date='when {0} came' WHERE id='ev_jan_b'", "event ev_jan_b, date"),
    ("UPDATE records SET title='Letter to {}' WHERE id='rec_bapt_jan'", "record rec_bapt_jan, title"),
    ("UPDATE records SET date_text='{}' WHERE id='rec_bapt_jan'", "record rec_bapt_jan, date text"),
    ("UPDATE records SET scan='{}' WHERE id='rec_bapt_jan'", "record rec_bapt_jan, scan"),
    ("UPDATE records SET translation_text='{}' WHERE id='rec_bapt_jan'", "record rec_bapt_jan, translation"),
    ("UPDATE records SET summary='{}' WHERE id='rec_bapt_jan'", "record rec_bapt_jan, summary"),
    ("UPDATE records SET url='https://example.org/{}' WHERE id='rec_bapt_jan'", "record rec_bapt_jan, url"),
    ("UPDATE volumes SET title='Album of {}' WHERE id='v1'", "volume v1, title"),
    ("UPDATE volumes SET archive='{}' WHERE id='v1'", "volume v1, archive"),
])
def test_every_text_the_export_writes_is_checked(con, privacy, sql, where):
    con.execute(sql.format("Pavel Novák"))
    assert "Pavel Novák" in export_gedcom(con, privacy="full")
    problems = _problems(con, privacy)
    assert [p.split(": names I1 ")[0] for p in problems] == [where]


@pytest.mark.parametrize("sql,where", [
    ("UPDATE events SET organization_role='{}' WHERE id='ev_org'", "event ev_org, role"),
    ("UPDATE organizations SET name='{}' WHERE id='org_mill'", "organization org_mill, name"),
    ("UPDATE organizations SET url='https://example.org/{}' WHERE id='org_mill'", "organization org_mill, url"),
    ("UPDATE organizations SET identifiers_json='{{\"reg\": \"{}\"}}' WHERE id='org_mill'",
     "organization org_mill, identifiers"),
])
@pytest.mark.parametrize("kind", ["occupation", "membership"])
def test_organization_texts_are_checked(con, sql, where, kind):
    con.execute("INSERT INTO organizations(id, slug, name, source_file) VALUES ('org_mill', 'mill', 'Mill Society', 't')")
    con.execute("INSERT INTO events(id, kind, organization_id, source_file) VALUES ('ev_org', ?, 'org_mill', 't')", (kind,))
    con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) VALUES ('ev_org', 'I2', 'principal', 't')")
    assert "Mill Society" in export_gedcom(con, privacy="web")
    con.execute(sql.format("Pavel Novák"))
    assert [p.split(": names I1 ")[0] for p in _problems(con)] == [where]


def test_candidacy_texts_are_checked(con):
    party = {"election_party": {"list_name": "Friends of Pavel Novák", "affiliation": "independent_list"}}
    con.execute("UPDATE records SET extra_json=? WHERE id='rec_bapt_jan'", (json.dumps(party),))
    con.execute("INSERT INTO events(id, kind, detail, source_file) VALUES ('ev_run', 'membership', 'Ran with Pavel Novák', 't')")
    con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) VALUES ('ev_run', 'I2', 'principal', 't')")
    con.execute("INSERT INTO event_evidence(event_id, record_id, source_file) VALUES ('ev_run', 'rec_bapt_jan', 't')")
    assert "Ran with Pavel Novák" in export_gedcom(con, privacy="full")
    assert [p.split(": names I1 ")[0] for p in _problems(con)] == [
        "event ev_run, detail", "record rec_bapt_jan, election party"]


@pytest.mark.parametrize("privacy", REDACTING)
def test_ids_of_records_and_files_that_hold_a_name_are_replaced(tmp_path, privacy):
    root, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=False)
    folder = Path(root) / "vyrezy"
    folder.mkdir(exist_ok=True)
    try:
        for table, column in (("records", "id"), ("event_evidence", "record_id"), ("person_records", "record_id")):
            con.execute(f"UPDATE {table} SET {column}='rec_novak_pavel_1987' WHERE {column}='rec_bapt_jan'")
        con.execute("UPDATE records SET title='' WHERE id='rec_novak_pavel_1987'")
        con.execute("INSERT INTO documents(id, source_file) VALUES ('photo_PavelNovak', 't')")
        con.execute("INSERT INTO document_persons(document_id, person_id, source_file) VALUES ('photo_PavelNovak', 'I2', 't')")
        con.commit()
        for name in ("rec_novak_pavel_1987", "photo_PavelNovak"):
            (folder / f"{name}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        out = tmp_path / "bundle"
        export_gedcom_bundle(con, out, root, bundle_mode="dir", privacy=privacy, today_year=2026)
        text = (out / "rodokmen.ged").read_text(encoding="utf-8")
        files = sorted(p.name for p in (out / "media").iterdir())
        assert "pavel" not in (text + " ".join(files)).lower()
        assert len(files) == 2 and all(f"2 FILE media/{name}\n" in text for name in files)
        assert "@S_rec_novak_pavel_1987@" in export_gedcom(con, privacy="full")
    finally:
        con.close()


def test_the_id_of_a_published_person_that_names_a_withheld_one_is_replaced(con):
    for table, column in (("persons", "id"), ("person_computed", "person_id"), ("event_participants", "person_id"),
                          ("relationships", "from_person_id"), ("person_records", "person_id")):
        con.execute(f"UPDATE {table} SET {column}='father_of_pavel_novak' WHERE {column}='I2'")
    assert "pavel" not in export_gedcom(con, privacy="web").lower()
    assert "@Ifather_of_pavel_novak@" in export_gedcom(con, privacy="full")


def test_a_refused_export_writes_nothing(con, tmp_path):
    con.execute("UPDATE persons SET notes='Pavel Novák' WHERE id='I2'")
    for mode in ("zip", "dir"):
        with pytest.raises(SharedEditionBlocked):
            export_gedcom_bundle(con, tmp_path / mode, tmp_path, bundle_mode=mode, privacy="web")
        assert not (tmp_path / mode).exists()


def test_the_private_profile_also_finds_the_recently_deceased(con):
    con.execute("UPDATE person_computed SET death_year=2020 WHERE person_id='I3'")
    con.execute("UPDATE persons SET notes='Married Anna Nová.' WHERE id='I2'")
    con.execute("UPDATE person_computed SET death_year=1960 WHERE person_id='I2'")
    assert "Married Anna Nová." in export_gedcom(con, privacy="web", today_year=2026)
    assert _problems(con, "private")[0].startswith("person I2, notes: names I3 ")


def test_a_restricted_person_counts_and_so_does_one_outside_the_export(con):
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, privacy, source_file) "
                "VALUES ('X9', 'Ilse', 'Varnow', 'Ilse Varnow', 'restricted', 't')")
    con.execute("UPDATE persons SET notes='Lodged with Ilse Varnow.' WHERE id='I2'")
    assert _problems(con)[0].startswith("person I2, notes: names X9 ")
    assert _problems(con, root_person_id="I2")[0].startswith("person I2, notes: names X9 ")


def test_only_texts_that_are_written_are_reported(con):
    con.execute("UPDATE persons SET notes='I am Pavel Novák' WHERE id='I1'")
    con.execute("UPDATE records SET orig_text='Pavel Novák' WHERE id='rec_bapt_jan'")
    con.execute("UPDATE persons SET notes='Pavel Novák' WHERE id='I3'")
    assert "Pavel" not in export_gedcom(con, privacy="web", root_person_id="I2")


def test_a_reviewed_namesake_passes_until_the_text_changes(con):
    # Jan's own father was a Pavel Novák too, so the name in the note is not the living one.
    con.execute("UPDATE persons SET notes='Son of Pavel Novák the elder.' WHERE id='I2'")
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) "
                "VALUES ('I8', 'Pavel', 'Novák', 'Pavel Novák', 't')")
    con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, death_year) VALUES ('I8', 1, 0, 1930)")
    problems = _problems(con)
    assert len(problems) == 1 and "same name as I8" in problems[0]

    _project(con, gedcom_reviewed_texts=_codes(problems))
    for privacy in REDACTING:
        assert "Son of Pavel Novák the elder." in export_gedcom(con, privacy=privacy)

    con.execute("UPDATE persons SET notes='Son of Pavel Novák the elder. Grandson: Pavel Novák.' WHERE id='I2'")
    assert _codes(_problems(con)) != _codes(problems)
    _project(con, gedcom_reviewed_texts="all")
    assert _problems(con)


@pytest.mark.parametrize("title,date_text", [
    ("Letter from Pavel Novák the elder to his grandson Pavel", "born 1987"),
    ("Pavel Novák, miller until 1987, to his grandson Pavel", "born 1987"),
])
def test_a_reviewed_title_is_asked_about_again_when_the_date_beside_it_says_more(con, title, date_text):
    con.execute("UPDATE records SET title=?, date_iso='' WHERE id='rec_bapt_jan'", (title,))
    _project(con, gedcom_reviewed_texts=_codes(_problems(con)))
    assert title in export_gedcom(con, privacy="web")
    con.execute("UPDATE records SET date_text=? WHERE id='rec_bapt_jan'", (date_text,))
    problems = _problems(con)
    assert len(problems) == 1 and problems[0].startswith("record rec_bapt_jan, title + record rec_bapt_jan, date text: names I1 ")
    _project(con, gedcom_reviewed_texts=_codes(problems))
    assert _problems(con)  # the title on its own still needs its code


@pytest.mark.parametrize("title,list_name", [
    ("Friends of Pavel Novák", "Friends of Pavel Novák"),
    ("Friends of Pavel Novák, poster", "Friends of Pavel Novák"),
])
def test_a_text_in_two_fields_that_is_written_once_counts_once(con, title, list_name):
    party = {"election_party": {"list_name": list_name, "affiliation": "independent_list"}}
    con.execute("UPDATE records SET title=?, date_iso='', date_text='', extra_json=? WHERE id='rec_bapt_jan'",
                (title, json.dumps(party)))
    _project(con, gedcom_reviewed_texts=_codes(_problems(con)))
    assert title in export_gedcom(con, privacy="web")
    con.execute("UPDATE records SET date_text='born 1987' WHERE id='rec_bapt_jan'")
    assert len(_problems(con)) == 1


def test_an_unreadable_record_date_is_named_as_the_field(con):
    con.execute("UPDATE records SET date_text='', date_iso='Pavel Novák' WHERE id='rec_bapt_jan'")
    assert [p.split(": names I1 ")[0] for p in _problems(con)] == ["record rec_bapt_jan, date"]


def test_a_name_of_a_published_person_is_not_a_finding(con):
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) "
                "VALUES ('novak_pavel_1870', 'Pavel (st.)', 'Novák', 'Pavel Novák', 't')")
    con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, death_year) "
                "VALUES ('novak_pavel_1870', 1, 0, 1930)")
    text = export_gedcom(con, privacy="web")
    assert "0 @Inovak_pavel_1870@ INDI\n1 NAME Pavel /Novák/\n" in text and "1 NOTE Pavel (st.) Novák" in text


def test_a_one_word_name_counts_unless_a_published_name_has_the_word(con):
    con.execute("UPDATE persons SET given_name='', full_name='Novák' WHERE id='I1'")
    con.execute("UPDATE persons SET notes='The Novák mill' WHERE id='I2'")
    assert "The Novák mill" in export_gedcom(con, privacy="web")
    con.execute("UPDATE persons SET surname='Zubrowski', full_name='Zubrowski' WHERE id='I1'")
    con.execute("UPDATE persons SET notes='The Zubrowski mill' WHERE id='I2'")
    assert _problems(con)


def test_placeholders_are_not_names(con):
    con.execute("UPDATE persons SET given_name='', surname='', full_name='Žijící osoba' WHERE id='I1'")
    con.execute("UPDATE persons SET notes='Žijící osoba, N. N.' WHERE id='I2'")
    assert "Žijící osoba, N. N." in export_gedcom(con, privacy="web")


@pytest.mark.parametrize("text,found", [
    ("Podle rodokmenu z roku 1987 byl otcem Pavel Dvořák", False),
    ("Dvořák Pavel byl svědkem, opis 1987", False),
    ("Pohřeb Pavla Dvořáka, sn. 1987", False),
    ("Pohřeb: Rozálie a Pavel Dvořák, sn. 1987", False),
    # A married or changed name may be unknown to the tree, so a year that can be a birth year still counts.
    ("Pavel Dvořák *1987", True),
    ("Pavel Dvořák (1987)", True),
    ("Pavel Dvořák, narozen v Lhotě 1987", True),
    ("Pavel Dvořák, 12. května 1987", True),
    ("Pavel Dvořák, b. 1987", True),
    ("Křest Pavla Dvořáka, sn. 1987", True),
    ("Pavel Dvořák, birth register 1987", True),
    ("Pavel Dvořák, scan *1987", True),
    ("Pavel Dvořák, né, registre 1987", True),
    ("nar. scan 1987 Pavel Dvořák", True),
    ("*   Pavel Dvořák, scan 1987", True),
    ("Pavel Dvořák, scan 1987 (  * )", True),
    ("Scan 1987: Pavel Dvořák * v Lhotě", True),
    ("Pavel Dvořák, né en 1987", True),
    ("Pavel Dvořák přišel na svět 1987", True),
    ("Podle opisu matriky, nar. 1987, Pavel Dvořák", True),
    ("Podle rodokmenu z roku 1987 byl otcem Pavel", True),
    ("Podle rodokmenu z roku 1987 byl otcem Pavel Neznal", True),  # no such person in the tree
    ("V roce 1987 byl otcem Pavel Dvořák a bratrem Pavel", True),
])
def test_a_given_name_inside_a_published_name_is_that_person(con, text, found):
    con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) "
                "VALUES ('D2', 'Pavel', 'Dvořák', 'Pavel Dvořák', 't')")
    con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, death_year) VALUES ('D2', 1, 0, 1930)")
    con.execute("UPDATE persons SET notes=? WHERE id='I2'", (text,))
    if found:
        assert _problems(con)
    else:
        assert text in export_gedcom(con, privacy="web")


def _compound(con, published="Jean Dupontel", **columns):
    values = {"given_name": "Jean-Claude", "surname": "Dupontel", "full_name": "Jean-Claude Dupontel", **columns}
    for column, value in values.items():
        con.execute(f"UPDATE persons SET {column}=? WHERE id='I1'", (value,))
    if published:
        con.execute("INSERT INTO persons(id, given_name, surname, full_name, source_file) VALUES ('D3', ?, 'Dupontel', ?, 't')",
                    (published.split()[0], published))
        con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, death_year) VALUES ('D3', 1, 0, 1800)")


@pytest.mark.parametrize("given", ["Jean-Claude", "Jean Claude"])
@pytest.mark.parametrize("text,found", [
    ("Jean-Claude Dupontel", True),
    ("Jean Claude Dupontel", True),
    ("JEAN-CLAUDE DUPONTEL", True),
    ("Dupontel Jean-Claude", True),
    ("Dupontel, Dr Jean-Claude", True),
    ("Jean-Claude Henri Dupontel", True),
    ("J.-C. Dupontel", True),
    ("J. C. Dupontel", True),
    ("J.C. Dupontel", True),
    ("JC Dupontel", False),                    # initials have dots or spaces between them
    ("Jean-C. Dupontel", True),
    ("Dupontel J.-C.", True),
    ("Jean Dupontel, né en 1987", True),       # the birth year makes the first part enough
    ("Jean Dupontel", False),
    ("Dupontel Jean", False),
    ("Jean Marc Dupontel", False),
    ("Jean Baptiste Dupontel", False),
    ("J. Dupontel", False),
])
def test_a_compound_given_name_counts_in_full_or_by_its_initials(con, given, text, found):
    _compound(con, given_name=given, full_name=f"{given} Dupontel")
    con.execute("UPDATE persons SET notes=? WHERE id='I2'", (text,))
    if found:
        assert _problems(con)[0].startswith("person I2, notes: names I1 ")
    else:
        assert text in export_gedcom(con, privacy="web")


def test_the_first_part_counts_when_no_published_person_explains_it(con):
    _compound(con, published=None)
    con.execute("UPDATE persons SET notes='Jean Dupontel has the farm' WHERE id='I2'")
    assert _problems(con)
    _compound(con, published="Jean Baptiste Dupontel")
    assert "Jean Dupontel" in export_gedcom(con, privacy="web")
    con.execute("UPDATE persons SET name_variants_json='[\"Jean Dupontel\"]' WHERE id='I1'")
    assert _problems(con)


def _finds(text, given, surname, sex="", published=(), czech=False, **more):
    person = {"id": "P", "given_name": given, "surname": surname, "full_name": f"{given} {surname}", "sex": sex, **more}
    others = ["Jean Petit", "Pierre Roux", "Jean-Claude Roux", "Karel Dvořák", "Marie Tichá", *published]
    return bool(WithheldNames([person], others, czech=czech).find(text))


@pytest.mark.parametrize("given,surname,sex,text,found", [
    ("Jana", "Nováková", "F", "Dcera Jana Nováka", False),
    ("Jana", "Nováková", "F", "Dcera Jana Nováková", True),
    ("Jana", "Nováková", "F", "u Jany Novákové s Janou Novákovou", True),
    ("Jana", "Nováková", "F", "Karel a Jana Novákovi", True),
    ("Jana", "Novák", "F", "Dcera Jana Nováka", False),        # recorded without the ending
    ("Jana", "Novák", "F", "Jana Nováková", True),
    ("Jana", "Novák", "F", "Jana Novák", True),
    ("Jana", "Dlouhá", "F", "syn Jana Dlouhého", False),
    ("Jana", "Dlouhá", "F", "s Janem Dlouhým", False),
    ("Jana", "Dlouhá", "F", "dcera Jany Dlouhé", True),
    ("Jan", "Dlouhý", "M", "Jana Dlouhá", False),
    ("Jan", "Dlouhý", "M", "syn Jana Dlouhého", True),
    ("Jan", "Dlouhý", "M", "s Janem Dlouhým", True),
    ("Jan", "Novák", "M", "Jana Nováková", False),
    ("Jan", "Novák", "M", "dcera Jana Nováka", True),
    ("Jan", "Svoboda", "M", "Jana Svobodová", False),
    ("Jan", "Svoboda", "M", "s Janem Svobodou, u Jana Svobody", True),
    ("Josefa", "Nováková", "F", "syn Josefa Nováka", False),
    ("Josefa", "Nováková", "F", "dcera Josefy Novákové", True),
    ("Františka", "Nováková", "F", "syn Františka Nováka", False),
    ("Václava", "Nováková", "F", "syn Václava Nováka", False),
    ("Antonína", "Marková", "F", "syn Antonína Marka", False),
    ("Antonín", "Marek", "M", "syn Antonína Marka", True),
    ("Alois", "Novák", "M", "syn Aloise Nováka", True),
    ("Alois", "Novák", "M", "Aloisie Nováková", False),
    ("Jana", "Nováková", "", "syn Jana Nováka", False),        # the ending tells without a recorded sex
])
def test_a_czech_surname_agrees_with_the_person(given, surname, sex, text, found):
    assert _finds(text, given, surname, sex, czech=True) == found


@pytest.mark.parametrize("given,surname,text,found", [
    # Initials
    ("Christian Émile", "Dupont", "Françoise Dupont ce vingt sixième octobre", False),
    ("Christian Émile", "Dupont", "FRANÇOISE DUPONT CE VINGT SIXIÈME OCTOBRE", False),
    ("Christian Émile", "Dupont", "Dupont c. é. vingt", False),
    ("Christian Émile", "Dupont", "vu C. É. Dupont", True),
    ("Christian Émile", "Dupont", "vu C.-É. Dupont, Dupont C.É.", True),
    # Parts of two people
    ("Jean-Jacques", "Petit", "veuve de Jacques Petit, avec Jean-Claude Roux", False),
    ("Jean-Jacques", "Petit", "veuve de Jacques Petit", False),
    ("Jean-Jacques", "Petit", "Petit, Jean Roux", False),
    ("Jean-Jacques", "Petit", "veuve de Jean-Jacques Petit, avec Jean-Claude Roux", True),
    ("Jean-Jacques", "Petit", "Petit Jean-Jacques, avec Jean-Claude Roux", True),
    # A comma between two people
    ("Claude René", "Petit", "Témoins : Jean Petit, Claude et Jean-Aymé Durand", False),
    ("Claude", "Petit", "Témoins : Jean Petit, Claude et Jean-Aymé Durand", False),
    ("Claude", "Petit", "Témoins : Claude, Jean Petit", False),
    ("Claude", "Petit", "Témoins : Petit, Claude et Durand, Jean-Aymé", True),
    ("Claude", "Petit", "Témoins : Jean Roux, Petit Claude", True),
    ("Claude", "Petit", "Témoins : Jean Petit, Claude Petit", True),
    # Longer names of others
    ("Louis", "Dupont", "Pierre Louis Dupont", False),
    ("Louis", "Dupont", "Pierre-Louis Dupont", False),
    ("Louis", "Dupont", "Zéphyrin-Louis Dupont", False),
    ("Louis", "Dupont", "avec Louis Dupont", True),
    ("Louis", "Dupont", "Baptême Louis Dupont", True),
    ("Louis", "Dupont", "Pierre, Louis Dupont", True),
    ("Louis", "Dupont", "Pierre Roux. Louis Dupont", True),
    ("Pierre Louis", "Dupont", "Pierre Louis Dupont", True),
])
def test_a_name_ends_where_the_next_person_begins(given, surname, text, found):
    assert _finds(text, given, surname) == found


def test_a_month_in_a_date_is_not_a_given_name(con):
    con.execute("UPDATE persons SET given_name='Jan', full_name='Jan Starý', surname='Starý' WHERE id='I1'")
    con.execute("UPDATE person_computed SET birth_year=1955 WHERE person_id='I1'")
    con.execute("UPDATE events SET date_iso='1955-01-05' WHERE id='ev_jan_b'")
    con.execute("UPDATE records SET title='Baptism', date_iso='' WHERE id='rec_bapt_jan'")
    assert "2 DATE 5 JAN 1955" in export_gedcom(con, privacy="web")


def test_other_scripts_and_letters_without_a_plain_form(con):
    for given, surname, text in (("Иван", "Орлов", "внук Иван Орлов"), ("Łucja", "Øster", "Lucja Oster"),
                                 ("Zoë", "Strauß", "Zoe\u0308 STRAUSS")):
        con.execute("UPDATE persons SET given_name=?, surname=?, full_name=? WHERE id='I1'",
                    (given, surname, f"{given} {surname}"))
        con.execute("UPDATE persons SET notes=? WHERE id='I2'", (text,))
        assert _problems(con), text


def test_case_endings_are_a_czech_rule(con):
    con.execute("UPDATE persons SET notes='Pavla Nováka' WHERE id='I2'")
    assert _problems(con)
    _project(con, locale="en")
    assert "Pavla Nováka" in export_gedcom(con, privacy="web")


def test_cli_refuses_with_status_2_and_writes_no_file(tmp_path):
    root, _ = _seed_family(tmp_path)
    shard = next(p for p in (Path(root) / "data" / "persons").rglob("*.json") if '"I2"' in p.read_text(encoding="utf-8"))
    people = json.loads(shard.read_text(encoding="utf-8"))
    people["I2"]["notes"] = "Grandson Pavel Novák"
    shard.write_text(json.dumps(people), encoding="utf-8")
    out = tmp_path / "tree.ged"
    command = CLI + ["--root", root, "export", "gedcom"]
    run = subprocess.run(command + ["-o", str(out)], capture_output=True, text=True, encoding="utf-8")
    report = json.loads(run.stdout)
    assert run.returncode == 2 and not out.exists()
    assert report["clearance"] == "blocked" and report["problems"][0].startswith("person I2, notes: names I1 ")
    assert "--findings" in report["next"]
    # Without --out the GEDCOM goes to stdout, so the report must not end up in the redirected file.
    run = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 2 and run.stdout == "" and json.loads(run.stderr)["clearance"] == "blocked"


def test_the_connector_refuses_such_a_workspace(tmp_path, monkeypatch):
    from engine.core import export_gedcom as module
    from engine.core.publication_selection import open_source
    from test_publication import _workspace

    def blocked(con, **kwargs):
        raise SharedEditionBlocked(["person I2, notes: names I1"])
    monkeypatch.setattr(module, "export_gedcom", blocked)
    source = open_source(_workspace(tmp_path), tmp_path / "work")
    assert source == {"refused": ["withheld_name_in_text"], "kind": "workspace"}


def test_a_text_full_of_one_name_keeps_little_around_it():
    finder = WithheldNames([{"id": "P", "given_name": "Ann", "surname": "Moss", "full_name": "Ann Moss"}])
    around = finder.around("Ann Moss. " * 2000, "P")
    assert len(around) == 2000 and sum(len(before) + len(after) for before, after, _ in around) < 1_000_000


def test_a_large_tree_is_checked_fast():
    people = [{"id": f"L{n}", "given_name": f"Given{chr(97 + n % 26)}", "surname": f"Sur{chr(97 + n % 26)}{chr(97 + n // 26 % 26)}x",
               "birth_year": 1950 + n % 60} for n in range(5000)]
    finder = WithheldNames(people, czech=True)
    texts = [f"Entry {n} about the mill, the river and Karel Dvořák in {1800 + n % 200}." for n in range(20000)]
    start = time.perf_counter()
    assert not any(finder.find(text) for text in texts)
    assert time.perf_counter() - start < 10
