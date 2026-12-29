"""GEDCOM RESN privacy restrictions survive import, rebuild and book export.

All people and places here are invented.
"""
from __future__ import annotations

import json
import re
import sys
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.export_book import export_book
from engine.core.import_gedcom import import_gedcom_to_workspace
from engine.core.scaffold import init_workspace

# I2 comes masked, undated and marked dead, the way exporters hand over a protected person. The reasoner can still estimate
# a birth window for him from his dated parents and son. I7 is protected but dated and long dead, so the
# restriction must hold whatever the living rule says. Hedda's birth carries its own event-level restriction.
FIXTURE = """0 HEAD
1 SOUR FictionTree
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Tomas /Lindqvar/
1 SEX M
1 BIRT
2 DATE 12 MAR 1958
2 PLAC Brookhollow
1 DEAT
2 DATE 4 JUN 2019
1 FAMC @F1@
0 @I2@ INDI
1 NAME Private /Lindqvar/
1 SEX M
1 DEAT Y
1 RESN privacy
1 FAMC @F2@
1 FAMS @F1@
0 @I3@ INDI
1 NAME Marta /Selvane/
1 SEX F
1 BIRT
2 DATE 1934
2 PLAC Eastmere
1 DEAT
2 DATE 2001
1 FAMC @F3@
1 FAMS @F1@
0 @I4@ INDI
1 NAME Oskar /Lindqvar/
1 SEX M
1 RESN locked
1 BIRT
2 DATE 5 JAN 1901
2 PLAC Brookhollow
1 DEAT
2 DATE 1970
1 FAMS @F2@
0 @I5@ INDI
1 NAME Hedda /Pirelle/
1 SEX F
1 BIRT
2 DATE 1904
2 PLAC Coldwater
2 RESN confidential
1 DEAT
2 DATE 1980
1 FAMS @F2@
0 @I6@ INDI
1 NAME Anton /Selvane/
1 SEX M
1 BIRT
2 DATE 1902
2 PLAC Eastmere
1 DEAT
2 DATE 1975
1 FAMS @F3@
0 @I7@ INDI
1 NAME Ilse /Varnow/
1 SEX F
1 RESN confidential
1 BIRT
2 DATE 1907
2 PLAC Harrowgate
1 DEAT
2 DATE 1991
2 PLAC Harrowgate
1 OCCU Weaver
1 FAMS @F3@
0 @F1@ FAM
1 HUSB @I2@
1 WIFE @I3@
1 CHIL @I1@
1 MARR
2 DATE 1956
2 PLAC Eastmere
0 @F2@ FAM
1 HUSB @I4@
1 WIFE @I5@
1 CHIL @I2@
0 @F3@ FAM
1 HUSB @I6@
1 WIFE @I7@
1 CHIL @I3@
0 TRLR
"""


def _import(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    ged = tmp_path / "fixture.ged"
    ged.write_text(FIXTURE, encoding="utf-8")
    return ws, import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")


def _persons(ws: Path):
    out = {}
    for shard in (ws / "data" / "persons").glob("*.json"):
        out.update(json.loads(shard.read_text(encoding="utf-8")))
    return out


def _text(html: str) -> str:
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def test_import_keeps_individual_restrictions_apart_from_living(tmp_path):
    ws, res = _import(tmp_path)
    persons = _persons(ws)
    assert persons["I2"]["privacy"] == "restricted"
    assert persons["I7"]["privacy"] == "restricted"
    # An edit lock is not a privacy restriction.
    assert persons["I4"].get("privacy", "default") == "default"
    assert res["counts"]["restricted"] == 2
    assert res["counts"]["living"] == 0

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rows = {r["id"]: r for r in con.execute(
            "SELECT p.id, p.privacy, pc.is_living FROM persons p JOIN person_computed pc ON pc.person_id = p.id")}
    finally:
        con.close()
    # Restricted, yet neither is classed as living: the two flags stay independent.
    assert rows["I2"]["privacy"] == "restricted" and rows["I2"]["is_living"] == 0
    assert rows["I7"]["privacy"] == "restricted" and rows["I7"]["is_living"] == 0

    # A rebuild from the canonical files keeps the restriction.
    sync_db(str(ws), db_path=default_db_path(str(ws)), force=True)
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        assert con.execute("SELECT privacy FROM persons WHERE id='I2'").fetchone()[0] == "restricted"
    finally:
        con.close()


def test_the_page_name_of_an_import_holds_no_restricted_birth_year(tmp_path):
    ws, _ = _import(tmp_path)
    slugs = {pid: p["slug"] for pid, p in _persons(ws).items()}
    assert slugs["I5"] == "hedda-pirelle"      # her birth in 1904 is confidential
    assert slugs["I6"] == "anton-selvane-1902"


def test_import_reports_restrictions_without_disclosing_hidden_facts(tmp_path):
    ws, res = _import(tmp_path)
    warnings = res["privacy_warnings"]
    joined = " ".join(warnings)
    assert any("I2" in w for w in warnings) and any("I7" in w for w in warnings)
    # The event-level restriction is not supported, so the event is left out and the author is told.
    assert any("I5" in w and "BIRT" in w for w in warnings)
    assert any("I4" in w and "locked" in w for w in warnings)
    for hidden in ("Varnow", "Ilse", "1907", "1991", "Harrowgate", "Weaver", "1904", "Coldwater"):
        assert hidden not in joined
    events = []
    for shard in (ws / "data" / "events").rglob("*.json"):
        events.extend(json.loads(shard.read_text(encoding="utf-8")).values())
    hedda_births = [e for e in events if e["kind"] == "birth"
                    and any(p["person_id"] == "I5" for p in e["participants"])]
    assert hedda_births == []


def test_book_withholds_restricted_people_and_keeps_permitted_relatives(tmp_path):
    ws, _ = _import(tmp_path)
    out = tmp_path / "book.html"
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        res = export_book(con, str(ws), out_path=str(out), scope="family")
    finally:
        con.close()
    html = out.read_text(encoding="utf-8")
    text = _text(html)

    # No estimated or recorded dates, names, places or anchors for restricted people.
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        windows = con.execute("SELECT est_birth_min, est_birth_max FROM person_computed WHERE person_id='I2'").fetchone()
    finally:
        con.close()
    assert windows[0], "the fixture must give the reasoner something to infer"
    for year in windows:
        assert f"~{year}" not in text
        assert f"G3 · {year}" not in text
    assert "Private Lindqvar" not in text and "Lindqvar, Private" not in text
    for hidden in ("Varnow", "Ilse", "1907", "1991", "Harrowgate", "Weaver"):
        assert hidden not in text, hidden
    # Lineages seeded at import must not be named after a restricted person either.
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    assert all(line["anchor_person_id"] not in ("I2", "I7") for line in project["lineages"])
    assert 'id="p-I2"' not in html and 'id="p-I7"' not in html
    assert 'href="#p-I2"' not in html and 'href="#p-I7"' not in html
    # The couple's marriage belongs to the restricted husband too.
    assert "1956" not in text
    # The withheld event stays out as well.
    assert "Coldwater" not in text

    # Permitted relatives keep their details.
    assert "1958–2019" in text
    assert "1901–1970" in text
    assert "Marta Selvane" in text and "1934–2001" in text
    assert "Anton Selvane" in text and "1902–1975" in text

    # Restricted people are not described as living, and the author learns how many were withheld.
    assert "Living person" not in text
    assert res["restricted"] == 2
    assert any("2" in w and "restrict" in w for w in res["privacy_warnings"])
    assert "privacy restriction" in text


def test_withheld_rule_keeps_restriction_and_living_apart():
    from engine.core.publication_privacy import is_restricted, is_withheld

    assert not is_withheld({"is_living": 0, "privacy": "default"})
    assert is_withheld({"is_living": 1, "privacy": "default"}) and not is_restricted({"is_living": 1})
    assert is_withheld({"is_living": 0, "privacy": "restricted"})
    assert is_restricted({"privacy": "something-new"})
    assert not is_restricted({"privacy": None})


def _book_text(ws: Path, tmp_path: Path, **kwargs):
    out = tmp_path / ("book-%s.html" % kwargs.get("scope", "family"))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        res = export_book(con, str(ws), out_path=str(out), **kwargs)
    finally:
        con.close()
    html = out.read_text(encoding="utf-8")
    return res, html, _text(html)


def test_record_shared_with_a_restricted_person_stays_out(tmp_path):
    ws, _ = _import(tmp_path)
    con = connect_db(default_db_path(str(ws)), read_only=False)
    try:
        con.execute("INSERT INTO records (id, kind, year, title, url, private, source_file) VALUES "
                    "('rec_marr', 'marriage', 1956, 'Marriage register Eastmere', 'https://example.org/scan/77', 0, 't')")
        con.executemany("INSERT INTO person_records (person_id, record_id, via, role) VALUES (?, 'rec_marr', 'test', ?)",
                        [("I2", "groom"), ("I3", "bride")])
        con.commit()
    finally:
        con.close()
    _, html, text = _book_text(ws, tmp_path, scope="family")
    assert "example.org/scan/77" not in html
    assert "Marriage register" not in text


def test_reimport_drops_a_lineage_named_after_a_newly_restricted_anchor(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    open_ged = tmp_path / "open.ged"
    open_ged.write_text(FIXTURE.replace("1 NAME Ilse /Varnow/\n1 SEX F\n1 RESN confidential\n",
                                        "1 NAME Ilse /Varnow/\n1 SEX F\n"), encoding="utf-8")
    import_gedcom_to_workspace(str(open_ged), str(ws), root_person="Tomas Lindqvar")
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    assert any(line["anchor_person_id"] == "I7" for line in project["lineages"])

    ged = tmp_path / "fixture.ged"
    ged.write_text(FIXTURE, encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")
    res, _, text = _book_text(ws, tmp_path, scope="family")
    assert "Varnow" not in text
    assert any("lineage" in w for w in res["privacy_warnings"])


def test_branch_description_naming_a_restricted_founder_is_dropped(tmp_path):
    ws, _ = _import(tmp_path)
    con = connect_db(default_db_path(str(ws)), read_only=False)
    try:
        line = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0]
        slug = json.loads(line)["lineages"][0]["slug"]
        con.execute("INSERT INTO branches (id, line_slug, slug, name, founder_ids_json, relation_type, description, "
                    "source_file) VALUES ('br_mill', ?, 'mill', 'The mill branch', '[\"I3\"]', 'direct', "
                    "'Descendants of Ilse Varnow', 't')", (slug,))
        con.commit()
    finally:
        con.close()
    _, _, text = _book_text(ws, tmp_path, scope="branch", target="br_mill")
    assert "Varnow" not in text and "Ilse" not in text


def _deep_line_gedcom() -> str:
    """Root, a paternal Brask line of nine generations and a maternal Holm line of six, all dated and dead."""
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    people, fams = [], []
    restricted = {"B5": "Edvin", "H4": "Rurik"}

    def person(pid, given, surname, sex, born, famc=None, fams_id=None):
        rows = [f"0 @{pid}@ INDI", f"1 NAME {given} /{surname}/", f"1 SEX {sex}"]
        if pid in restricted:
            rows.append("1 RESN privacy")
        rows += ["1 BIRT", f"2 DATE {born}", "1 DEAT", f"2 DATE {born + 60}"]
        if famc:
            rows.append(f"1 FAMC @{famc}@")
        if fams_id:
            rows.append(f"1 FAMS @{fams_id}@")
        people.extend(rows)

    person("R", "Tomas", "Brask", "M", 1950, famc="FR")
    fams.extend(["0 @FR@ FAM", "1 HUSB @B1@", "1 WIFE @M1@", "1 CHIL @R@"])
    for n in range(1, 10):  # B1 is the father, B9 the oldest
        person(f"B{n}", restricted.get(f"B{n}", f"Arn{n}"), "Brask", "M", 1950 - 30 * n,
               famc=f"FB{n}" if n < 9 else None, fams_id="FR" if n == 1 else f"FB{n - 1}")
        if n < 9:
            fams.extend([f"0 @FB{n}@ FAM", f"1 HUSB @B{n + 1}@", f"1 CHIL @B{n}@"])
    person("M1", "Marta", "Holm", "F", 1952, famc="FM1", fams_id="FR")
    for n in range(1, 6):  # H1 is Marta's father
        person(f"H{n}", restricted.get(f"H{n}", f"Ole{n}"), "Holm", "M", 1922 - 30 * (n - 1),
               famc=f"FH{n}" if n < 5 else None, fams_id="FM1" if n == 1 else f"FH{n - 1}")
        if n < 5:
            fams.extend([f"0 @FH{n}@ FAM", f"1 HUSB @H{n + 1}@", f"1 CHIL @H{n}@"])
    fams.extend(["0 @FM1@ FAM", "1 HUSB @H1@", "1 CHIL @M1@"])
    return "\n".join(lines + people + fams + ["0 TRLR", ""])


def test_deep_continuation_headings_use_the_protected_label(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="brask", name="Brask Family", locale="en", root_name="Tomas Brask",
                   build_db=False)
    ged = tmp_path / "deep.ged"
    ged.write_text(_deep_line_gedcom(), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Brask")
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        from engine.core.book_model import build_book_model
        model = build_book_model(con, str(ws), scope="family")
    finally:
        con.close()
    assert model.deep_plates and model.deep_tails, "the fixture must reach both continuation paths"
    headings = [p.title for p in model.deep_plates] + [d.root_name for d in model.deep_tails]
    assert "Protected person" in " ".join(headings)
    _, _, text = _book_text(ws, tmp_path, scope="family")
    assert "Edvin" not in text and "Rurik" not in text
    assert "Arn6" in text and "Ole5" in text  # permitted ancestors above them stay


def test_only_a_published_ancestor_with_the_printed_name_keeps_a_restricted_line(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    open_ged = tmp_path / "open.ged"
    open_ged.write_text(FIXTURE.replace("1 NAME Ilse /Varnow/\n1 SEX F\n1 RESN confidential\n",
                                        "1 NAME Ilse /Varnow/\n1 SEX F\n"), encoding="utf-8")
    import_gedcom_to_workspace(str(open_ged), str(ws), root_person="Tomas Lindqvar")
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    line = next(line for line in project["lineages"] if line["anchor_person_id"] == "I7")
    line["forms"] = ["Varnow", "Selvane"]  # Selvane is a published ancestor's surname, but not the printed name.
    (ws / "project.json").write_text(json.dumps(project), encoding="utf-8")

    # A permitted Varnow outside the ancestry must not vouch for the name either.
    ged = tmp_path / "fixture.ged"
    ged.write_text(FIXTURE.replace("0 TRLR", "0 @I9@ INDI\n1 NAME Greta /Varnow/\n1 SEX F\n1 BIRT\n2 DATE 1930\n"
                                   "1 DEAT\n2 DATE 1999\n0 TRLR"), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")
    con = connect_db(default_db_path(str(ws)), read_only=False)
    try:
        con.execute("INSERT INTO stories (path, title, body, source_file) VALUES ('data/stories/varnow.md', "
                    "'Loom', ?, 't')", ("---\nid: loom\ntype: family_history\nlineage: %s\npublication: private\n"
                                        "---\n\nThe loom stood by the window.\n" % line["slug"],))
        con.execute("INSERT INTO stories (path, title, body, source_file) VALUES ('data/stories/varnow2.md', "
                    "'Weir', ?, 't')", ("---\nid: weir\ntype: family_history\nlineage: %s\n"
                                        "---\n\nThe weir house had a red door.\n" % line["slug"],))
        con.commit()
    finally:
        con.close()
    res, _, text = _book_text(ws, tmp_path, scope="family")
    assert "Varnow" not in text
    assert "red door" not in text
    assert any("lineage" in w for w in res["privacy_warnings"])
    assert "Selvane" in text  # the permitted lines stay


def test_restricted_event_leaves_a_marker_and_no_substitute_estimate(tmp_path):
    ws, _ = _import(tmp_path)
    assert _persons(ws)["I5"]["restricted_events"] == ["birth"]
    from engine.core.publication_privacy import restricted_events
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        row = dict(con.execute("SELECT extra_json FROM persons WHERE id='I5'").fetchone())
        est = con.execute("SELECT est_birth_min FROM person_computed WHERE person_id='I5'").fetchone()[0]
    finally:
        con.close()
    assert restricted_events(row) == frozenset({"birth"})
    assert est, "the fixture must give the reasoner an estimate to suppress"
    for rendition in ("proof", "shared"):
        _, _, text = _book_text(ws, tmp_path, scope="family", rendition=rendition)
        assert f"~{est}" not in text and f"· {est}" not in text and f"{est}–" not in text, rendition
        assert "Hedda Pirelle" in text or rendition == "shared"
        assert "1980" in text or rendition == "shared"  # her unrestricted death stays


def test_family_event_restriction_marks_both_spouses(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    ged = tmp_path / "fam.ged"
    ged.write_text(FIXTURE.replace("1 MARR\n2 DATE 1956\n2 PLAC Eastmere\n",
                                   "1 MARR\n2 DATE 1956\n2 PLAC Eastmere\n2 RESN privacy\n"), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")
    persons = _persons(ws)
    assert persons["I2"]["restricted_events"] == ["marriage"]
    assert persons["I3"]["restricted_events"] == ["marriage"]


def test_shared_rendition_has_no_protected_slots_counts_or_ancestors_above_them(tmp_path):
    ws, _ = _import(tmp_path)
    proof, proof_html, proof_text = _book_text(ws, tmp_path, scope="family", rendition="proof")
    assert proof["privacy"]["version"] == 1 and proof["privacy"]["rendition"] == "proof"
    assert proof["privacy"]["left_out_ancestors"] == 2  # Oskar and Hedda sit above the restricted father
    assert "Protected person" in proof_text and "privacy restriction" in proof_text

    res, html, text = _book_text(ws, tmp_path, scope="family", rendition="shared")
    assert res["privacy"]["rendition"] == "shared" and res["privacy"]["clearance"] == "passed"
    for clue in ("Protected person", "Living person", "privacy restriction", "protected descendants",
                 "Oskar", "Hedda", "Pirelle", "Varnow", "Private Lindqvar"):
        assert clue not in text, clue
    assert ">private<" not in html
    assert 'id="p-I4"' not in html and 'id="p-I5"' not in html
    # Permitted relatives who stay keep their details.
    for kept in ("Tomas Lindqvar", "1958–2019", "Marta Selvane", "1934–2001", "Anton Selvane", "1902–1975"):
        assert kept in text, kept


def test_real_book_pdfs_keep_restrictions_and_drop_protected_branches_when_shared(tmp_path):
    import pytest

    pytest.importorskip("weasyprint")
    pymupdf = pytest.importorskip("pymupdf")
    ws, _ = _import(tmp_path)
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        for rendition in ("proof", "shared"):
            path = tmp_path / f"{rendition}.pdf"
            report = export_book(con, str(ws), out_path=str(path), scope="family", rendition=rendition)
            assert report["restricted"] == 2
            with pymupdf.open(path) as pdf:
                text = " ".join(" ".join(page.get_text().split()) for page in pdf)
                names = pdf.resolve_names().keys()
                details = str((pdf.get_toc(), pdf.metadata["title"], names))
                assert not {"p-I2", "p-I7"} & names
            for hidden in ("Ilse", "Varnow", "Harrowgate", "Weaver", "1907", "1991",
                           "Coldwater", "1904", "1956", "Private Lindqvar"):
                assert hidden not in text and hidden not in details, hidden
            assert "Marta Selvane" in text and "Anton Selvane" in text
            if rendition == "proof":
                assert "Protected person" in text and "Hedda Pirelle" in text
            else:
                assert report["privacy"]["clearance"] == "passed"
                for hidden in ("Protected person", "Oskar", "Hedda", "Pirelle"):
                    assert hidden not in text and hidden not in details, hidden
    finally:
        con.close()


def test_shared_export_is_blocked_when_clearance_fails_and_writes_nothing(tmp_path):
    ws, _ = _import(tmp_path)
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    project["name"] = "Ilse Varnow and her kin"
    (ws / "project.json").write_text(json.dumps(project), encoding="utf-8")
    sync_db(str(ws), db_path=default_db_path(str(ws)))
    from engine.core.publication_privacy import SharedEditionBlocked
    out = tmp_path / "shared.html"
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        import pytest
        with pytest.raises(SharedEditionBlocked) as err:
            export_book(con, str(ws), out_path=str(out), scope="family", rendition="shared")
    finally:
        con.close()
    assert not out.exists()
    assert any("I7" in p for p in err.value.problems)
    assert not any("Varnow" in p or "Ilse" in p for p in err.value.problems)


def test_clearance_problems_flags_labels_anchors_and_unshared_names():
    from engine.core.publication_privacy import clearance_problems

    withheld = [{"id": "I7", "full_name": "Ilse Varnow"}, {"id": "I9", "full_name": "Anna Selvane"}]
    html = '<p>Ilse Varnow</p><a href="#p-I9">x</a><span>Protected person</span><p>Anna Selvane</p>'
    problems = clearance_problems(html, withheld, published_names={"Anna Selvane"}, labels=["Protected person"])
    assert any(p.startswith("I7:") for p in problems)
    assert any(p.startswith("I9:") and "anchor" in p for p in problems)
    assert any("label" in p for p in problems)
    assert not any("I9" in p and "name" in p for p in problems)  # a name a published person shares is not a clue
    assert clearance_problems("<p>Tomas</p>", withheld, set(), ["Protected person"]) == []


def test_cli_shared_export_reports_a_block_and_exits_2(tmp_path):
    import subprocess
    ws, _ = _import(tmp_path)
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    project["name"] = "Ilse Varnow and her kin"
    (ws / "project.json").write_text(json.dumps(project), encoding="utf-8")
    out = tmp_path / "shared.html"
    run = subprocess.run([sys.executable, "-m", "engine", "--root", str(ws), "export", "book", "--rendition", "shared",
                          "-o", str(out)], cwd=str(ROOT), capture_output=True, text=True)
    assert run.returncode == 2, run.stderr
    assert json.loads(run.stdout)["clearance"] == "blocked"
    assert "Varnow" not in run.stdout and not out.exists()


def _shared_blocked(ws, tmp_path):
    from engine.core.publication_privacy import SharedEditionBlocked
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        export_book(con, str(ws), out_path=str(tmp_path / "s.html"), scope="family", rendition="shared")
        return None
    except SharedEditionBlocked as exc:
        return exc.problems
    finally:
        con.close()


def test_s1_a_left_out_ancestor_name_in_a_shared_file_is_blocked(tmp_path):
    ws, _ = _import(tmp_path)
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    project["name"] = "Oskar Lindqvar remembered"
    (ws / "project.json").write_text(json.dumps(project), encoding="utf-8")
    sync_db(str(ws), db_path=default_db_path(str(ws)))
    problems = _shared_blocked(ws, tmp_path)
    assert problems and any(p.startswith("I4:") for p in problems)


def test_s2_an_undated_restricted_event_still_leaves_a_marker_and_no_estimate(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    ged = tmp_path / "masked.ged"
    ged.write_text(FIXTURE.replace("1 BIRT\n2 DATE 1904\n2 PLAC Coldwater\n2 RESN confidential\n",
                                   "1 BIRT\n2 RESN confidential\n"), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")
    assert _persons(ws)["I5"]["restricted_events"] == ["birth"]
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        est = con.execute("SELECT est_birth_min FROM person_computed WHERE person_id='I5'").fetchone()[0]
    finally:
        con.close()
    _, _, text = _book_text(ws, tmp_path, scope="family", rendition="proof")
    assert est and f"~{est}" not in text


def test_s3_single_word_names_are_checked_without_flagging_parts_of_published_names():
    from engine.core.publication_privacy import clearance_problems

    withheld = [{"id": "I8", "full_name": "Varnow"}, {"id": "I9", "full_name": "Marta"}]
    published = {"Marta Selvane"}
    assert any(p.startswith("I8:") for p in clearance_problems("<h1>Varnow</h1>", withheld, published, []))
    assert clearance_problems("<h1>Varnowski</h1><p>Marta Selvane</p>", withheld, published, []) == []


def test_s4_shared_surname_coverage_leaves_out_restricted_and_left_out_people():
    from engine.core.book_model import coverage_cohort

    people = [
        {"id": "I1", "withheld": False},
        {"id": "I2", "withheld": True, "restricted": True},
        {"id": "I4", "withheld": True, "left_out": True},
        {"id": "I9", "withheld": True, "is_living": 1},
    ]
    # A shared count holds only people the book prints, so it reveals no one it withholds.
    assert {p["id"] for p in coverage_cohort(people, shared=True)} == {"I1"}
    assert len(coverage_cohort(people, shared=False)) == 4


def test_i2_clearance_ignores_case_and_spacing():
    from engine.core.publication_privacy import clearance_problems

    withheld = [{"id": "I7", "full_name": "Ilse  Varnow"}]
    assert clearance_problems("<h1>ILSE\nVARNOW and her kin</h1>", withheld, set(), [])
    assert clearance_problems("<h1>Ilse Varnow</h1>", withheld, {"ilse varnow"}, []) == []


def test_i4_shared_horizon_stops_at_the_last_published_generation(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="brask", name="Brask Family", locale="en", root_name="Tomas Brask",
                   build_db=False)
    ged = tmp_path / "deep.ged"
    ged.write_text(_deep_line_gedcom(), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Brask")
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        from engine.core.book_model import build_book_model
        proof = build_book_model(con, str(ws), scope="family", rendition="proof")
        shared = build_book_model(con, str(ws), scope="family", rendition="shared")
    finally:
        con.close()
    assert max(r.gen for r in proof.horizon_rows) == 10
    assert max(r.gen for r in shared.horizon_rows) == 5  # B4 and H3 are the deepest published ancestors
    assert all(r.known for r in shared.horizon_rows)


def test_m1_privacy_block_counts_restricted_event_markers(tmp_path):
    ws, _ = _import(tmp_path)
    res, _, _ = _book_text(ws, tmp_path, scope="family", rendition="proof")
    assert res["privacy"]["restricted_events"] == 1


def test_p1_stories_tied_to_a_hidden_lineage_by_path_stay_out(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    open_ged = tmp_path / "open.ged"
    open_ged.write_text(FIXTURE.replace("1 NAME Ilse /Varnow/\n1 SEX F\n1 RESN confidential\n",
                                        "1 NAME Ilse /Varnow/\n1 SEX F\n"), encoding="utf-8")
    import_gedcom_to_workspace(str(open_ged), str(ws), root_person="Tomas Lindqvar")
    ged = tmp_path / "fixture.ged"
    ged.write_text(FIXTURE, encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")
    project = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    hidden = next(line["slug"] for line in project["lineages"] if line["anchor_person_id"] == "I7")
    kept = next(line["slug"] for line in project["lineages"] if line["anchor_person_id"] == "I6")

    con = connect_db(default_db_path(str(ws)), read_only=False)
    try:
        con.executemany("INSERT INTO branches (id, line_slug, slug, name, founder_ids_json, relation_type, "
                        "source_file) VALUES (?, ?, ?, ?, ?, 'direct', 't')",
                        [("br_mill", hidden, "mill", "The mill branch", '["I3"]'),
                         ("br_weir", kept, "weir", "The weir branch", '["I3"]')])
        stories = [  # untagged: tied to a lineage or branch by path alone
            (f"data/stories/{hidden}/mill.md", "Mill", "The loom house had a red door."),
            (f"data/stories/{hidden}.md", "Line", "The weaving shed stood by the ford."),
            (f"data/stories/{kept}/weir.md", "Weir", "The weir keeper rang a bell at dusk."),
            # A side story under a kept path goes with its parent's hidden line.
            (f"data/stories/{hidden}/history.md", "History", "---\nid: loomhist\n---\n\nThe looms came first."),
            (f"data/stories/{kept}/mill.md", "Child", "---\nid: loomchild\ntype: side_story\nparent_story: loomhist\n"
                                                     "---\n\nThe dye vats stood behind the loom house."),
        ]
        con.executemany("INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, 't')", stories)
        con.commit()
    finally:
        con.close()

    for scope, target in (("family", None), ("branch", "br_weir")):
        res, _, text = _book_text(ws, tmp_path, scope=scope, target=target, rendition="proof")
        for clue in ("red door", "weaving shed", "looms came first", "dye vats"):
            assert clue not in text, (scope, clue)
    # An unrelated story in a published lineage stays.
    _, _, text = _book_text(ws, tmp_path, scope="branch", target="br_weir", rendition="proof")
    assert "bell at dusk" in text
    # A branch of the hidden lineage is not offered as a book of its own.
    import pytest
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        with pytest.raises(ValueError, match="Branch not found"):
            export_book(con, str(ws), out_path=str(tmp_path / "mill.html"), scope="branch", target="br_mill")
    finally:
        con.close()


def test_privacy_warnings_read_naturally_for_one_and_many(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="lindqvar", name="Lindqvar Family", locale="en",
                   root_name="Tomas Lindqvar", build_db=False)
    ged = tmp_path / "one.ged"
    ged.write_text(FIXTURE.replace("1 NAME Ilse /Varnow/\n1 SEX F\n1 RESN confidential\n",
                                   "1 NAME Ilse /Varnow/\n1 SEX F\n"), encoding="utf-8")
    import_gedcom_to_workspace(str(ged), str(ws), root_person="Tomas Lindqvar")
    one, _, _ = _book_text(ws, tmp_path, scope="family", rendition="shared")
    assert "Withheld 1 person whose record carries a privacy restriction." in one["privacy_warnings"]
    assert "Left out 2 ancestors of restricted people." in one["privacy_warnings"]

    ws2, _ = _import(tmp_path / "many")
    many, _, _ = _book_text(ws2, tmp_path, scope="family", rendition="proof")
    assert "Withheld 2 people whose records carry a privacy restriction." in many["privacy_warnings"]
    for warning in one["privacy_warnings"] + many["privacy_warnings"]:
        assert "(s)" not in warning


def test_gedcom_exports_respect_individual_and_event_restrictions(tmp_path):
    from engine.core.export_gedcom import export_gedcom

    ws, _ = _import(tmp_path)
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        for profile in ("web", "private", "full"):
            text = export_gedcom(con, privacy=profile)
            assert "Varnow" not in text and "Harrowgate" not in text
            assert "Coldwater" not in text and "1904" not in text
            assert "Hedda /Pirelle/" in text and "1980" in text
    finally:
        con.close()


def test_full_gedcom_keeps_unmarked_xrefs_when_another_person_hides_a_year(tmp_path):
    from engine.core.export_gedcom import export_gedcom

    ws, _ = _import(tmp_path)
    con = connect_db(default_db_path(str(ws)))
    try:
        con.execute("UPDATE persons SET privacy='default', extra_json='{}'")
        for pid in ("I4567", "brook_jon_1947", "brook_jon_1947-son", "reed_alice_1932"):
            con.execute("INSERT INTO persons(id,full_name,source_file) VALUES (?, 'Example', 'sample')", (pid,))
            con.execute("INSERT INTO person_computed(person_id,in_main_component) VALUES (?,1)", (pid,))
        unmarked = export_gedcom(con, privacy="full")
        con.execute("UPDATE persons SET extra_json=? WHERE id='brook_jon_1947'", (json.dumps({"restricted_events": ["birth"]}),))
        marked = export_gedcom(con, privacy="full")
        for xref in ("@I4567@", "@Ireed_alice_1932@"):
            assert xref in unmarked and xref in marked
        assert "@Ibrook_jon_1947@" in unmarked and "1947" not in marked
    finally:
        con.close()


def test_gedcom_dated_ids_respect_digits_and_unicode_letter_boundaries(tmp_path):
    from engine.core.export_gedcom import export_gedcom

    ws, _ = _import(tmp_path)
    con = connect_db(default_db_path(str(ws)))
    try:
        marks = ("I1947", "柯1947", "Été1947")
        relatives = ("I1947-son", "child_I1947", "子-柯1947", "Été1947-fille")
        kept = ("I19470", "I194700", "ÉI1947", "李I1947", "é柯1947", "ØÉté1947")
        for pid in (*marks, *relatives, *kept):
            extra = json.dumps({"restricted_events": ["birth"]}) if pid in marks else "{}"
            con.execute("INSERT INTO persons(id,full_name,source_file,extra_json) VALUES (?,?, 'test',?)",
                        (pid, "Example", extra))
            con.execute("INSERT INTO person_computed(person_id,in_main_component) VALUES (?,1)", (pid,))
        for pid in (*marks, *relatives, *kept):
            output = export_gedcom(con, privacy="full", root_person_id=pid)
            assert ("1947" in output) == (pid in kept), pid
    finally:
        con.close()
