"""What a book prints of records that involve living people. All people, places and records are made up."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [p for p in (ROOT, os.path.join(ROOT, "tests")) if p not in sys.path]

import engine.core.export_book as book
from engine.core.book_model import SourceEntry, build_book_model
from engine.core.export_book import build_book_html, export_book
from engine.core.publication_privacy import SharedEditionBlocked, living_record_rules, record_problems
from test_export_book import _seed_book_workspace

JPEG = b"\xff\xd8\xff\xd9"
URL = "https://archive.example.org/scan/77"
SUMMARY = "The mother is a seamstress and the father drives the mill cart."
LIVING, FATHER, OTHER = "I2", "I4", "I8"  # Petr, born 1968; his dead father Jan; a dead grandfather
SCOPES = [("family", None), ("lineage", "kovar"), ("surname", "kovar"), ("branch", "kovar-dolni-lhota")]


@pytest.fixture
def ws(tmp_path):
    root, db = _seed_book_workspace(tmp_path, "en")
    con = sqlite3.connect(db)
    yield root, con
    con.close()


def add(ws, kind, *links, rid="rec_new", title="Entry in the mill register", url=URL, date="1968-03-09"):
    """A public record with a scan. A link is (person, role), (person, role, kind of event) or (person, via, role, None)."""
    root, con = ws
    (root / "crops" / f"{rid}.jpg").write_bytes(JPEG)
    con.execute("INSERT INTO records (id,title,url,volume_id,year,date_iso,kind,summary,private,source_file) "
                "VALUES (?,?,?,'V1',?,?,?,?,0,'r')", (rid, title, url, int(date[:4]), date, kind, SUMMARY))
    for n, link in enumerate(links):
        via, role = (link[1], link[2]) if len(link) == 4 else ("event", link[1])
        if len(link) == 3:
            con.execute("INSERT INTO events (id,kind,source_file) VALUES (?,?,'e')", (f"{rid}-{n}", link[2]))
            con.execute("INSERT INTO event_participants (event_id,person_id,role,source_file) VALUES (?,?,?,'e')",
                        (f"{rid}-{n}", link[0], role))
            con.execute("INSERT INTO event_evidence (event_id,record_id,source_file) VALUES (?,?,'e')", (f"{rid}-{n}", rid))
        con.execute("INSERT OR IGNORE INTO person_records (person_id,record_id,via,role) VALUES (?,?,?,?)", (link[0], rid, via, role))
    con.commit()
    return rid


def relate(ws, rid, kind, parent, child, role):
    _, con = ws
    con.execute("INSERT INTO relationships (id,kind,role,from_person_id,to_person_id,status,source_file) "
                "VALUES ('RX',?,?,?,?,'accepted','r')", (kind, role, parent, child))
    con.execute("INSERT INTO relationship_evidence (relationship_id,record_id,source_file) VALUES ('RX',?,'r')", (rid,))
    for pid in (parent, child):
        con.execute("INSERT INTO person_records (person_id,record_id,via,role) VALUES (?,?,'relationship',?)", (pid, rid, role))
    con.commit()


def choose(ws, rid, value):
    _, con = ws
    cfg = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
    cfg["book"] = {"records": {rid: {"publication": value}}}
    con.execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(cfg),))
    con.commit()


def treatment(ws, rid="rec_new"):
    rule = living_record_rules(ws[1]).get(rid)
    return rule and rule.treatment


def html_of(ws, profile="print", **kw):
    return build_book_html(build_book_model(ws[1], ws[0], **kw), profile=profile)


IN_BRANCH = ("I102", "I101")  # the branch prints František's descendants: living Lukáš and his dead mother Eliška


# --- every volume ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("profile", ["print", "mobile"])
@pytest.mark.parametrize("rendition", ["proof", "shared"])
@pytest.mark.parametrize("edition", ["general", "personal"])
@pytest.mark.parametrize("scope,target", SCOPES)
def test_a_living_persons_own_record_stays_out(ws, scope, target, edition, rendition, profile):
    living, dead = IN_BRANCH if scope == "branch" else (LIVING, FATHER)
    add(ws, "birth", (living, "principal", "birth"), (dead, "father", "birth"))
    con = ws[1]
    con.execute("UPDATE stories SET body = body || '\n\nSee [the entry](/record/rec_new) and [the page](' || ? || ').\n'", (URL,))
    html = html_of(ws, profile, scope=scope, target=target, edition=edition, rendition=rendition)
    for trace in ("Entry in the mill register", "9\u00a0Mar\u00a01968", "1968-03-09", URL, SUMMARY, "rec_new"):
        assert trace not in html


@pytest.mark.parametrize("profile", ["print", "mobile"])
@pytest.mark.parametrize("rendition", ["proof", "shared"])
@pytest.mark.parametrize("edition", ["general", "personal"])
@pytest.mark.parametrize("scope,target", SCOPES)
def test_a_record_that_only_mentions_the_living_is_a_plain_source(ws, scope, target, edition, rendition, profile):
    living, dead = IN_BRANCH if scope == "branch" else (LIVING, FATHER)
    add(ws, "death", (dead, "principal", "death"), (living, "witness", "death"))
    html = html_of(ws, profile, scope=scope, target=target, edition=edition, rendition=rendition)
    assert "Entry in the mill register" in html and "9\u00a0Mar\u00a01968" in html and "Matrika Horní Ves N I" in html
    for trace in (URL, SUMMARY, "rec_new"):
        assert trace not in html


@pytest.mark.parametrize("show", [True, False])
def test_show_on_web_changes_nothing(ws, show):
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    cfg = json.loads(ws[1].execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
    cfg["living_policy"]["show_on_web"] = show
    ws[1].execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(cfg),))
    assert "Entry in the mill register" not in html_of(ws, edition="personal")


def test_the_cover_never_shows_such_a_scan(ws):
    ws[1].execute("DELETE FROM records")
    for kind, role in (("birth", "principal"), ("death", "mentioned")):
        rid = add(ws, kind, (LIVING, role, kind), (FATHER, "father" if kind == "birth" else "principal", kind), rid="rec_" + kind)
        model = build_book_model(ws[1], ws[0])
        assert model.cover_crop is None and not model.cover_crop_caption
        assert not any(p.record_id == rid for c in model.chapters for p in c.archival_plates)


# --- who is the subject ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind,link,expected", [
    ("birth", ("principal", "birth"), "left_out"), ("baptism", ("child",), "left_out"),
    ("birth", ("father", "birth"), "reduced"), ("baptism", ("godparent", "baptism"), "reduced"),
    ("birth", ("midwife", "birth"), "reduced"),
    ("marriage", ("groom", "marriage"), "left_out"), ("marriage", ("spouse", "marriage"), "left_out"),
    ("marriage", ("witness", "marriage"), "reduced"), ("marriage", ("child",), "reduced"), ("divorce", ("spouse", "divorce"), "left_out"),
    ("death", ("mentioned", "death"), "reduced"), ("death", ("spouse", "death"), "reduced"),
    ("death", ("principal", "birth"), "reduced"),     # a death notice cited for a grandchild's birth
    ("death", ("principal", "death"), "left_out"),    # the tree contradicts itself, so nothing is certain
    ("gravestone", ("principal", "birth"), "reduced"),
    ("succession", ("heir", "succession"), "reduced"),
    ("census", ("child", "census"), "reduced"), ("census", ("resident", "census"), "reduced"),
    ("census", ("household_head", "census"), "left_out"), ("census", ("principal", "census"), "left_out"),
    ("census", ("principal", "birth"), "left_out"),   # head or child of the household? it can't tell
    ("residence", ("resident", "residence"), "reduced"), ("residence", ("principal", "residence"), "left_out"),
    ("military", ("principal", "military"), "left_out"), ("property", ("spouse", "property"), "left_out"),
    ("page_text", ("principal", "occupation"), "left_out"), ("other", ("mentioned", "other"), "reduced"),
    ("birth", ("",), "left_out"), ("death", ("",), "left_out"), ("gravestone", ("something new", "burial"), "left_out"), ("other", ("something new",), "left_out"), ("migration", ("child", "migration"), "left_out"),
    ("birth", ("officiant", "birth"), None), ("marriage", ("officiant",), None),
])
def test_the_subject_follows_from_role_and_kind(ws, kind, link, expected):
    add(ws, kind, (LIVING, *link), (FATHER, "principal", kind))
    assert treatment(ws) == expected


def test_a_clear_role_outweighs_an_event_of_another_kind(ws):
    """A father at a baptism whose trade the entry gives is no subject because he is the principal of the trade."""
    add(ws, "baptism", (LIVING, "father", "baptism"), (LIVING, "principal", "occupation"), (OTHER, "principal", "baptism"))
    assert treatment(ws) == "reduced"
    add(ws, "census", (LIVING, "resident", "census"), (LIVING, "principal", "birth"), (OTHER, "household_head", "census"), rid="r2")
    assert treatment(ws, "r2") == "reduced"


@pytest.mark.parametrize("kind,living_is,expected", [
    ("birth", "child", "left_out"), ("birth", "parent", "reduced"), ("death", "child", "reduced"),
    ("census", "child", "reduced"), ("census", "parent", "left_out"), ("military", "child", "left_out")])
def test_a_parent_link_tells_the_child_from_the_parent(ws, kind, living_is, expected):
    """Both ends of a parent link are stored with the parent's role, so the role alone would call the child a father."""
    add(ws, kind)
    relate(ws, "rec_new", "parent_child", *((FATHER, LIVING) if living_is == "child" else (LIVING, FATHER)), "father")
    assert treatment(ws) == expected


@pytest.mark.parametrize("kind,expected", [("marriage", "left_out"), ("death", "reduced"), ("baptism", "reduced")])
def test_a_couple_link(ws, kind, expected):
    add(ws, kind)
    relate(ws, "rec_new", "couple", LIVING, FATHER, "marriage")
    assert treatment(ws) == expected


def test_a_link_made_by_hand_says_nothing_about_the_role(ws):
    """Every such link is stored as `mentioned`, a person's own birth record too."""
    add(ws, "birth", (LIVING, "legacy", "mentioned", None), (FATHER, "father", "birth"))
    add(ws, "death", (LIVING, "legacy", "mentioned", None), (FATHER, "principal", "death"), rid="r2")
    add(ws, "marriage", (LIVING, "legacy", "mentioned", None), (LIVING, "witness", "marriage"), (OTHER, "groom", "marriage"), rid="r3")
    assert [treatment(ws, r) for r in ("rec_new", "r2", "r3")] == ["left_out", "reduced", "reduced"]


def test_someone_without_computed_facts_counts_as_living(ws):
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    ws[1].execute("DELETE FROM person_computed WHERE person_id=?", (LIVING,))
    assert treatment(ws) == "left_out"


# --- what is left of a reduced record ----------------------------------------------------------------------------

def test_without_a_dead_subject_the_date_and_volume_go_too(ws):
    """The mother is living and the child is not in the tree, so the date may be a living person's birthday."""
    add(ws, "birth", (LIVING, "father", "birth"), (FATHER, "witness", "birth"))
    add(ws, "birth", (LIVING, "father", "birth"), (FATHER, "witness", "birth"), rid="r2", title="Birth on 9 March 1968")
    sources = {s.record_id: s for s in build_book_model(ws[1], ws[0]).sources}
    s = sources["rec_new"]
    assert (s.title, s.date_str, s.year, s.volume, s.archive, s.url) == ("Entry in the mill register", "—", None, "", "", "")
    assert sources["r2"].title == ""


def test_a_title_that_names_the_living_person_is_blank(ws):
    add(ws, "death", (FATHER, "principal", "death"), (LIVING, "mentioned", "death"), title="Notice signed by Kovář, Petr")
    source = next(s for s in build_book_model(ws[1], ws[0]).sources if s.record_id == "rec_new")
    assert source.title == "" and source.date_str == "9\u00a0Mar\u00a01968"


def test_a_dead_namesake_keeps_the_title(ws):
    ws[1].execute("UPDATE persons SET given_name='Jan', full_name='Jan Kovář' WHERE id=?", (LIVING,))
    add(ws, "death", (FATHER, "principal", "death"), (LIVING, "mentioned", "death"), title="Death of Jan Kovář")
    assert "Death of Jan Kovář" in [s.title for s in build_book_model(ws[1], ws[0]).sources]


def test_another_record_of_the_same_page_loses_its_link_only(ws):
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    add(ws, "death", (OTHER, "principal", "death"), rid="r2", title="Death of the miller", date="1972-01-05")
    add(ws, "death", (OTHER, "principal", "death"), rid="r3", title="Burial of the miller", url=URL + "8", date="1972-01-08")
    model = build_book_model(ws[1], ws[0], rendition="shared")
    sources = {s.record_id: s for s in model.sources}
    assert sources["r2"].url == "" and sources["r2"].date_str == "5\u00a0Jan\u00a01972" and sources["r3"].url == URL + "8"
    assert any(p.record_id == "r2" for c in model.chapters for p in c.archival_plates)
    assert {"id": "r2", "treatment": "link_dropped", "reason": "same_page", "people": []} in model.living_records


def test_a_map_that_is_such_a_scan_is_not_drawn(ws):
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    maps = json.dumps([{"img": "rec_new", "popis": "Mill"}])
    ws[1].execute("UPDATE places SET maps_json=?, lat=49, lon=14", (maps,))
    assert "rec_new" not in html_of(ws)


# --- officials ---------------------------------------------------------------------------------------------------

def test_an_undated_official_changes_nothing(ws):
    root, con = ws
    editorial = {"family_sheet": {"child": "I4", "record": "rec_1780_marr"}}
    before = html_of(ws, editorial=editorial)
    con.execute("UPDATE records SET url=url || 'x' WHERE id='rec_private_living'")
    for n, rid in enumerate(("rec_1750_bapt", "rec_1780_marr")):
        con.execute("INSERT INTO persons (id,slug,full_name,source_file) VALUES (?,?,?,'p')", (f"P{n}", f"priest-{n}", f"Father Benedikt{n} Zvon"))
        con.execute("INSERT INTO person_computed (person_id,is_living) VALUES (?,1)", (f"P{n}",))
        con.execute("INSERT INTO person_records (person_id,record_id,via,role) VALUES (?,?,'event','officiant')", (f"P{n}", rid))
        con.execute("INSERT INTO person_records (person_id,record_id,via,role) VALUES (?,?,'legacy','mentioned')", (f"P{n}", rid))
    assert living_record_rules(con) == {}
    assert html_of(ws, editorial=editorial) == before and "rec_1780_marr.jpg" in before


# --- the owner's choice ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["both", "general"])
def test_the_owner_can_keep_a_record(ws, value):
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"), rid="r2", title="Death of the carter")
    choose(ws, "rec_new", value)
    assert "Entry in the mill register" in html_of(ws) and SUMMARY in html_of(ws, scope="lineage", target="kovar")
    assert "Entry in the mill register" not in html_of(ws, rendition="shared")
    if value == "general":
        assert "Entry in the mill register" not in html_of(ws, edition="personal")
    choose(ws, "r2", value)
    model = build_book_model(ws[1], ws[0], rendition="shared", scope="lineage", target="kovar")
    kept = next(p for c in model.chapters for p in c.archival_plates if p.record_id == "r2")
    assert kept.summary == SUMMARY
    assert kept.url == ""  # the living person's own entry is on the same page
    assert {"id": "r2", "treatment": "kept", "reason": "owner_choice", "overrides": "reduced", "people": [LIVING]} in model.living_records
    result = export_book(ws[1], ws[0], out_path=str(ws[0] / "b.html"), rendition="shared", scope="lineage", target="kovar")
    assert result["privacy"]["clearance"] == "passed"  # rec_new has the same summary as r2, which may be printed


@pytest.mark.parametrize("value", ["web", "private", "personal"])
def test_the_owner_can_still_leave_a_record_out(ws, value):
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"))
    choose(ws, "rec_new", value)
    model = build_book_model(ws[1], ws[0])
    assert not any(s.record_id == "rec_new" for s in model.sources) and not model.living_records


def test_a_restricted_person_still_outranks_the_choice(ws):
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"))
    ws[1].execute("UPDATE persons SET privacy='restricted' WHERE id=?", (LIVING,))
    choose(ws, "rec_new", "both")
    assert "Entry in the mill register" not in html_of(ws)


# --- the report and the check ------------------------------------------------------------------------------------

def test_the_result_lists_the_records_of_this_book(ws, tmp_path):
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"), rid="r2", url="")
    add(ws, "birth", ("I102", "principal", "birth"), ("I101", "mother", "birth"), rid="r3", url="")
    out = str(tmp_path / "b.html")
    result = export_book(ws[1], ws[0], out_path=out, rendition="shared", scope="branch", target="kovar-dolni-lhota")
    assert result["privacy"]["living_records"] == [{"id": "r3", "treatment": "left_out", "reason": "subject", "people": ["I102"]}]
    result = export_book(ws[1], ws[0], out_path=out, rendition="shared")
    assert result["privacy"]["clearance"] == "passed"
    assert {(r["id"], r["treatment"], r["reason"]) for r in result["privacy"]["living_records"]} >= {
        ("rec_new", "left_out", "subject"), ("r2", "reduced", "mentioned")}


def _source(model, record, **kw):
    fields = dict(source_no=len(model.sources) + 1, record_id=record, date_str="", year=None, title="", volume="",
                  archive="", url="", portal="")
    model.sources.append(SourceEntry(**{**fields, **kw}))


def _cover(model, root):
    model.cover_crop = str(root / "crops" / "rec_new.jpg")


@pytest.mark.parametrize("kind,leak", [
    ("birth", lambda m, root: _source(m, "rec_new")),
    ("birth", lambda m, root: _source(m, "x", url=URL)),
    ("birth", lambda m, root: _source(m, "x", title="Entry in the mill register", date_str="9\u00a0Mar\u00a01968")),
    ("birth", lambda m, root: _source(m, "x", title=SUMMARY)),
    ("birth", _cover),
    ("death", lambda m, root: _source(m, "x", url=URL)),
    ("death", lambda m, root: _source(m, "x", title=SUMMARY)),
    ("death", _cover),
])
def test_clearance_refuses_a_record_that_comes_in_another_way(ws, tmp_path, monkeypatch, kind, leak):
    add(ws, kind, (LIVING, "principal" if kind == "birth" else "witness", kind),
        (FATHER, "father" if kind == "birth" else "principal", kind))
    out = tmp_path / "b.html"
    export_book(ws[1], ws[0], out_path=str(out), rendition="shared")
    out.unlink()

    def leaky(*args, **kw):
        model = build_book_model(*args, **kw)
        leak(model, ws[0])
        return model
    monkeypatch.setattr(book, "build_book_model", leaky)
    with pytest.raises(SharedEditionBlocked) as refused:
        export_book(ws[1], ws[0], out_path=str(out), rendition="shared")
    assert "rec_new" in str(refused.value) and URL not in str(refused.value) and "mill" not in str(refused.value)
    assert not out.exists()


def test_what_a_story_says_is_left_to_the_owner(ws, tmp_path):
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"))
    ws[1].execute("UPDATE stories SET body = body || ? WHERE path='data/pribeh.md'", (f"\n\n## Mill\n\n{SUMMARY}\n",))
    result = export_book(ws[1], ws[0], out_path=str(tmp_path / "b.html"), rendition="shared")
    assert result["privacy"]["clearance"] == "passed" and "stories" in result["privacy"]["needs_owner_review"]


# --- the cover's years, the numbers, and settings that were not synced -------------------------------------------

@pytest.mark.parametrize("how", ["living", "web"])
def test_a_record_left_out_leaves_the_years_and_the_numbers(ws, how):
    if how == "living":
        add(ws, "marriage", (LIVING, "groom", "marriage"), (FATHER, "father", "marriage"), date="1641-02-03", rid="old")
    else:
        add(ws, "marriage", (FATHER, "groom", "marriage"), date="1641-02-03", rid="old")
        assert build_book_model(ws[1], ws[0]).years_span.startswith("1641–")
        choose(ws, "old", "web")
    model = build_book_model(ws[1], ws[0])
    html = build_book_html(model)
    assert "1641" not in html and f'<div class="cover-years">{model.years_span}</div>' in html
    assert [s.source_no for s in model.sources] == list(range(1, len(model.sources) + 1))
    assert {s.record_id: s.source_no for s in model.sources} == model.source_no_by_record
    first = model.source_no_by_record["rec_1750_bapt"]
    assert first == 1 and f'href="{model.sources[0].url}" target="_blank"><sup>1</sup>' in html


def test_the_year_of_a_record_without_a_dead_subject_is_not_on_the_cover(ws):
    add(ws, "birth", (LIVING, "father", "birth"), (FATHER, "witness", "birth"), date="2019-02-03")
    assert "2019" not in build_book_model(ws[1], ws[0]).years_span


def test_no_sync_refuses_settings_that_were_not_synced(ws, tmp_path, capsys):
    from engine.__main__ import main

    root, con = ws
    stored = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
    out = tmp_path / "out" / "b.html"
    command = ["--root", str(root), "--db", str(root / "work" / "engine.sqlite"), "export", "book", "--no-sync", "-o", str(out)]
    (root / "project.json").write_text(json.dumps(stored, indent=4), encoding="utf-8")
    assert main(command) == 0 and out.exists()
    out.unlink()
    stored["book"] = {"records": {"rec_1750_bapt": {"publication": "web"}}}
    (root / "project.json").write_text(json.dumps(stored), encoding="utf-8")
    capsys.readouterr()
    assert main(command) == 2 and not out.exists()
    assert "project.json" in capsys.readouterr().err


@pytest.mark.parametrize("title", ["Christening", "Birth entry", "Birth (Mill)", "Entry in the mill register, p. 4"])
def test_the_check_finds_a_title_between_punctuation(title):
    record = {"id": "r", "left_out": True, "url": "", "summary": "", "title": title, "dates": ("1968-03-09",)}
    assert record_problems(f"<td>1968-03-09</td><td>\u201c<b>{title}</b>\u201d;</td>", (), (), [record])
    assert not record_problems(f"<td>1968-03-10</td><td>{title}</td>", (), (), [record])
    assert not record_problems(f'<p class="prose-p">On 1968-03-09 the {title} says</p>', (), (), [record])


@pytest.mark.parametrize("rendition", ["proof", "shared"])
def test_a_witness_without_computed_facts_is_not_named_either(ws, tmp_path, rendition):
    """The title of a reduced record and the shared check know everyone in the tree, computed or not."""
    ws[1].execute("INSERT INTO persons (id,slug,given_name,surname,full_name,source_file) VALUES ('N1','n1','Ada','Zvonek','Ada Zvonek','p')")
    add(ws, "death", (FATHER, "principal", "death"), ("N1", "witness", "death"), title="Notice signed by Ada Zvonek")
    model = build_book_model(ws[1], ws[0], rendition=rendition)
    assert "N1" in {p["id"] for p in model.withheld_people}
    assert next(s for s in model.sources if s.record_id == "rec_new").title == ""
    assert "Zvonek" not in build_book_html(model)


STORY = ['<p class="story-lead">{}</p>', '<p class="prose-p"><span class="dropcap">x</span> {}</p>', '<div class="pull-quote">\u201c{}\u201d</div>',
         '<h4 class="story-h4">{}</h4>']


@pytest.mark.parametrize("summary", [SUMMARY, "Born 9 March 1968"])
@pytest.mark.parametrize("story", STORY)
def test_a_story_quote_hides_no_leak_elsewhere(summary, story):
    def check(html, **kw):
        return record_problems(html, (), (), [{"id": "r", "left_out": False, "url": "", "title": "", "summary": summary}], **kw)

    quoted = story.format(summary)
    assert not check(quoted) and not check(quoted * 3)
    assert check(quoted + f"<td>{summary}</td>") and check(f"<td>{summary}</td>" + quoted)


def test_a_short_summary_counts_when_it_stands_alone():
    def check(html, summary, **kw):
        return record_problems(html, (), (), [{"id": "r", "left_out": False, "url": "", "title": "", "summary": summary}], **kw)

    assert not check("<div>She was born 9 March 1968 at the mill</div>", "Born 9 March 1968")
    assert not check("<td>Death</td>", "Death")
    assert check("<b>Jan van Moss</b>", "Jan van Moss") and not check("<b>Jan van Moss</b>", "Jan van Moss", names={"Jan van Moss"})


@pytest.mark.parametrize("body", [f"The archive writes: {SUMMARY}", f"First words.\n\nThe archive writes: {SUMMARY}\n\nLast words."])
def test_a_quoting_story_passes_and_an_extra_copy_does_not(ws, tmp_path, monkeypatch, body):
    """The first story has a pull quote that is never printed, the second one prints it."""
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"))
    ws[1].execute("UPDATE stories SET body = ? WHERE path='data/pribeh.md'", (f"---\ntitle: Mill\n---\n\n{body}\n",))
    args = dict(out_path=str(tmp_path / "b.html"), rendition="shared")
    assert export_book(ws[1], ws[0], **args)["privacy"]["clearance"] == "passed"

    def leaky(*a, **kw):
        model = build_book_model(*a, **kw)
        _source(model, "x", title=SUMMARY)
        return model
    monkeypatch.setattr(book, "build_book_model", leaky)
    with pytest.raises(SharedEditionBlocked):
        export_book(ws[1], ws[0], **args)


# --- marginal notes ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind,main,note,expected", [
    # the birth act of a dead man, with his marriage to a living widow in the margin
    ("birth", [(FATHER, "principal", "birth")], [(FATHER, "groom", "marriage"), (LIVING, "bride", "marriage")], "reduced"),
    ("birth", [(FATHER, "principal", "baptism")], [(FATHER, "spouse", "divorce"), (LIVING, "spouse", "divorce")], "reduced"),
    ("baptism", [(FATHER, "principal", "birth")], [(LIVING, "groom", "marriage")], "reduced"),
    ("death", [(FATHER, "principal", "death")], [(FATHER, "groom", "marriage"), (LIVING, "bride", "marriage")], "reduced"),
    ("marriage", [(FATHER, "groom", "marriage"), (OTHER, "bride", "marriage")], [(LIVING, "principal", "legitimation")], "reduced"),
    ("marriage", [(FATHER, "groom", "marriage"), (OTHER, "bride", "marriage")], [(LIVING, "spouse", "divorce")], "reduced"),
    # the act is about the living person all the same
    ("birth", [(LIVING, "principal", "birth")], [(LIVING, "groom", "marriage"), (OTHER, "bride", "marriage")], "left_out"),
    ("marriage", [(LIVING, "groom", "marriage"), (OTHER, "bride", "marriage")], [(OTHER, "principal", "death")], "left_out"),
    ("marriage", [(OTHER, "groom", "marriage"), (LIVING, "bride", "marriage")], [], "left_out"),
    # unclear, so strict: no main event, half a couple, or a note that looks like the act itself
    ("birth", [], [(FATHER, "groom", "marriage"), (LIVING, "bride", "marriage")], "left_out"),
    ("birth", [(OTHER, "father", "birth")], [(LIVING, "bride", "marriage")], "left_out"),
    ("marriage", [(FATHER, "groom", "marriage")], [(LIVING, "spouse", "divorce")], "left_out"),
    ("marriage", [(FATHER, "groom", "marriage"), (OTHER, "bride", "marriage")], [(LIVING, "bride", "marriage")], "left_out"),
])
def test_marginal_notes_only_mention_people(ws, kind, main, note, expected):
    add(ws, kind, *main, *note)
    assert treatment(ws) == expected
    rule = living_record_rules(ws[1])["rec_new"]
    assert rule.dated == (expected == "reduced")


def test_a_disputed_main_event_is_not_clear(ws):
    add(ws, "birth", (FATHER, "principal", "birth"), (LIVING, "bride", "marriage"))
    ws[1].execute("UPDATE events SET status='disputed' WHERE id='rec_new-0'")
    assert treatment(ws) == "left_out"


def test_the_publisher_names_a_record_the_owner_restored(ws, monkeypatch, capsys):
    from engine.core import book_library

    root, con = ws
    add(ws, "birth", (LIVING, "principal", "birth"), (FATHER, "father", "birth"))
    add(ws, "death", (LIVING, "witness", "death"), (FATHER, "principal", "death"), rid="r2", url="")
    choose(ws, "rec_new", "both")
    class Press:
        """Writes no real PDF."""
        key = taken = measure = None

        def __init__(self, *_):
            pass

        def write(self, markup, pdf):
            open(pdf, "wb").write(b"%PDF-")

    monkeypatch.setattr(book_library, "_Press", Press)
    monkeypatch.setattr(book_library, "_previews", lambda dest: (0, []))
    monkeypatch.setattr(book_library, "_render_posters", lambda work: [])
    monkeypatch.setattr(book, "proof_checks", lambda *a: None)
    assert book_library.publish(str(root), root / "work" / "engine.sqlite", jobs=1)
    err = capsys.readouterr().err
    assert err.count("Printed rec_new,") == 1 and "book.records.rec_new.publication" in err and "r2" not in err
    assert "rec_new" not in json.dumps(json.loads((root / "work" / "books" / "catalog.json").read_text())["volumes"])
