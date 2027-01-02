"""Czech graves, war dead and death notices: parsing, limits and the registry, without network access. All people are made up."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)
from engine.adapters.common import brake, sources  # noqa: E402

ds = importlib.import_module("death_sources")

WAR_ID = "00000000-0000-4000-8000-00000000000"   # plus the number of the person


def _war_item(number=1, entity=2, **item):
    base = {"FullName": "Jan  Vzorný", "DateOfBirth": "3.4.1890", "BirthLocation": " Horní Lhota",
            "DateOfDeath": "5.6.1915", "DeathLocation": "Halič", "CauseOfDeath": "Padl v boji"}
    return {"EntityType": entity, "Id": f"{WAR_ID}{number}", "Item": {**base, **item}, "LastGraveIndex": 0,
            "LastForeignGraveIndex": 0, "LastPersonIndex": number, "LastForeignPersonIndex": 0}


def _network(monkeypatch, *responses):
    calls = []

    def fetch(url, data=None):
        calls.append((url, data))
        assert len(calls) <= len(responses), "Unexpected extra network request"
        if isinstance(responses[len(calls) - 1], Exception):
            raise responses[len(calls) - 1]
        return responses[len(calls) - 1]

    monkeypatch.setattr(ds, "_fetch", fetch)
    return calls


def test_war_dead_rows_have_dates_places_and_a_permanent_link(monkeypatch):
    calls = _network(monkeypatch, json.dumps({"Data": [_war_item(), _war_item(entity=3)], "Total": 2}))
    found = ds.war_dead("Vzorný")
    assert found["total"] == 2 and found["complete"] is True
    first, abroad = found["results"]
    assert first == {"name": "Jan Vzorný", "born": "3.4.1890", "birth_place": "Horní Lhota", "died": "5.6.1915",
                     "death_place": "Halič", "cause": "Padl v boji",
                     "url": f"https://evidencevh.mo.gov.cz/Evidence/People/Detail/{WAR_ID}1"}
    assert abroad["url"] == f"https://evidencevh.mo.gov.cz/Evidence/ForeignPeople/Detail/{WAR_ID}1"
    sent = parse_qs(calls[0][1], keep_blank_values=True)
    assert sent["Query"] == ["Vzorný"] and sent["People"] == ["true"] and sent["Graves"] == ["false"]


def test_war_dead_goes_on_from_the_last_index_and_says_when_it_stopped_early(monkeypatch):
    calls = _network(monkeypatch, json.dumps({"Data": [_war_item(7)], "Total": 4}),
                     json.dumps({"Data": [_war_item(7), _war_item(8)], "Total": 4}))
    found = ds.war_dead("Vzorný", pages=2)
    assert len(found["results"]) == 2, "the person repeated on page 2 is listed once"
    assert found["complete"] is False
    assert "LastPersonIndex" not in parse_qs(calls[0][1])
    second = parse_qs(calls[1][1])
    assert second["page"] == ["2"] and second["LastPersonIndex"] == ["7"]


def test_people_repeated_across_pages_do_not_make_the_answer_complete(monkeypatch):
    _network(monkeypatch, json.dumps({"Data": [_war_item(7)], "Total": 3}),
             json.dumps({"Data": [_war_item(7), _war_item(8)], "Total": 3}), json.dumps({"Data": [_war_item(9)], "Total": 3}))
    found = ds.war_dead("Vzorný", pages=3)
    assert len(found["results"]) == 3 and found["complete"] is True


@pytest.mark.parametrize("row", [{**_war_item(), "EntityType": 9}, {**_war_item(), "Item": None}, {**_war_item(), "Item": "text"}, {"EntityType": 2}])
def test_war_dead_rejects_rows_it_cannot_read(monkeypatch, row):
    _network(monkeypatch, json.dumps({"Data": [row], "Total": 1}))
    with pytest.raises(ValueError, match="evidencevh"):
        ds.war_dead("Vzorný")


def test_war_dead_rejects_an_answer_without_results(monkeypatch):
    _network(monkeypatch, json.dumps({"message": "maintenance"}))
    with pytest.raises(ValueError, match="evidencevh"):
        ds.war_dead("Vzorný")


def _grave_hit(n):
    return {"label": f"Vzorná Jana, Hrobové místo, číslo: {n}, Dolní Lhota, Obecní", "value": f"{n}; Vzorná; Jana",
            "id_zesnuli": n, "id_grave": 100 + n}


def test_graves_list_the_place_and_a_link_to_the_grave(monkeypatch):
    calls = _network(monkeypatch, json.dumps([_grave_hit(1)]))
    found = ds.graves("Vzorná")
    assert found["complete"] is True
    assert found["results"] == [{"name": "Vzorná Jana", "place": "Hrobové místo, číslo: 1, Dolní Lhota, Obecní",
                                 "grave_id": 101,
                                 "url": "https://www.ceskehrbitovy.cz/scripts/grave_detail_modal.php?grave_id=101"}]
    assert parse_qs(urlsplit(calls[0][0]).query)["term"] == ["Vzorná"]


def test_a_grave_without_a_page_has_no_link(monkeypatch):
    _network(monkeypatch, json.dumps([{**_grave_hit(1), "id_grave": 0}]))
    assert ds.graves("Vzorná")["results"][0]["url"] == ""


def test_a_full_page_of_graves_is_not_a_complete_answer(monkeypatch):
    _network(monkeypatch, json.dumps([_grave_hit(n) for n in range(15)]))
    assert ds.graves("Vzorná")["complete"] is False


@pytest.mark.parametrize("answer", ["<html>error</html>", '{"error": "x"}', '[{"name": "x"}]'])
def test_graves_reject_an_answer_that_is_not_a_list(monkeypatch, answer):
    _network(monkeypatch, answer)
    with pytest.raises(ValueError, match="ceskehrbitovy"):
        ds.graves("Vzorná")


GRAVE = """<div class="grave-detail"><h3>číslo 39</h3><div class="grave-detail-subtitle"> Nový </div>
<article class="grave-detail-person"><div class="grave-detail-person-name"> Vzorná Jana </div>
<div class="grave-detail-person-dates"><div><span>Narození</span> <strong>13.1.1924</strong></div>
<div><span>Úmrtí</span> <strong>1980</strong></div></div></article>
<article class="grave-detail-person"><div class="grave-detail-person-name">Vzorný Karel</div>
<div class="grave-detail-person-dates"><div><span>Narození</span> <strong>nezadáno</strong></div>
<div><span>Úmrtí</span> <strong>nezadáno</strong></div></div></article></div>"""


def test_a_grave_lists_everyone_in_it_and_leaves_unknown_dates_empty(monkeypatch):
    _network(monkeypatch, GRAVE)
    found = ds.grave(101)
    assert found["grave"] == "číslo 39, Nový"
    assert found["people"] == [{"name": "Vzorná Jana", "born": "13.1.1924", "died": "1980"},
                               {"name": "Vzorný Karel", "born": "", "died": ""}]


def test_a_page_without_a_grave_is_an_error(monkeypatch):
    _network(monkeypatch, "Hrob nebyl nalezen.")
    with pytest.raises(ValueError, match="101"):
        ds.grave(101)


NOTICES = """<h2 id="parte-list-heading">Výsledky pro „Vzorn“: 2 parte</h2><ul class="parte-cards">
<li><a href="/parte/oznameni/jana-vzorna-11/" class="provider-card parte-card">
<h3 class="parte-card-name"><span>Jana</span> <span>Vzorná</span></h3>
<p class="parte-card-line"><span class="parte-card-wide">Zemřela </span><time datetime="2026-12-22">22. 12. 2026</time>
<span class="parte-card-wide"> ve věku 65 let</span></p><p>Obřad: <time datetime="2026-12-29T10:45:00+01:00">29. 12.</time></p>
<p class="parte-card-line parte-card-soft parte-card-city">Dolní Lhota</p></a></li>
<li><a href="/parte/oznameni/karel-vzorny-12/" class="provider-card parte-card">
<h3 class="parte-card-name"><span>Karel</span> <span>Vzorný</span></h3><p>Obřad: <time datetime="2026-12-30T10:00:00+01:00">30. 12.</time></p></a></li>
</ul><h2>Nejnovější parte</h2><a href="/parte/oznameni/cizi-clovek-13/" class="parte-card"><h3 class="parte-card-name">Cizí Člověk</h3></a>"""


def test_notices_read_only_the_results_and_never_take_the_funeral_for_the_death(monkeypatch):
    calls = _network(monkeypatch, NOTICES)
    found = ds.notices("Vzorn")
    assert found["total"] == 2 and found["complete"] is True
    assert found["results"] == [
        {"name": "Jana Vzorná", "died": "2026-12-22", "age": "65", "place": "Dolní Lhota",
         "url": "https://pohrebniradce.cz/parte/oznameni/jana-vzorna-11/"},
        {"name": "Karel Vzorný", "died": "", "age": "", "place": "",
         "url": "https://pohrebniradce.cz/parte/oznameni/karel-vzorny-12/"}]
    assert urlsplit(calls[0][0]).path == "/parte/hledat/"


def test_no_notice_found_ignores_the_newest_ones_shown_instead(monkeypatch):
    _network(monkeypatch, "<h1>Pro „Vzorn“ nebylo nalezeno žádné parte.</h1>" + NOTICES.split("</ul>")[1])
    assert ds.notices("Vzorn") == {"total": 0, "complete": True, "results": []}


def test_notices_reject_cards_they_cannot_read(monkeypatch):
    _network(monkeypatch, NOTICES.replace("/parte/oznameni/", "/oznameni/"))
    with pytest.raises(ValueError, match="pohrebniradce"):
        ds.notices("Vzorn")


def test_more_than_a_thousand_notices_are_not_a_complete_answer(monkeypatch):
    _network(monkeypatch, NOTICES.replace(": 2 parte", ": 1\u00a0234 parte"))
    found = ds.notices("Vzorn")
    assert found["total"] == 1234 and found["complete"] is False


def test_notices_reject_an_unknown_page(monkeypatch):
    _network(monkeypatch, "<html>Údržba</html>")
    with pytest.raises(ValueError, match="pohrebniradce"):
        ds.notices("Vzorn")


@pytest.mark.parametrize("search", [ds.war_dead, ds.graves, ds.notices])
def test_a_short_name_sends_nothing(monkeypatch, search):
    _network(monkeypatch)
    with pytest.raises(ValueError, match="at least 3"):
        search(" V ")


def test_cli_prints_the_warning_and_json(monkeypatch, capsys):
    _network(monkeypatch, *[json.dumps([_grave_hit(n) for n in range(15)])] * 2)
    assert ds.main(["graves", "Vzorná"]) == 0
    out = capsys.readouterr()
    assert "grave_id=101" in out.out and "may be missing" in out.err
    assert ds.main(["graves", "Vzorná", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["complete"] is False


def test_cli_tells_a_birth_from_a_death(monkeypatch, capsys):
    _network(monkeypatch, json.dumps({"Data": [_war_item(DateOfBirth="")], "Total": 1}))
    assert ds.main(["war-dead", "Vzorný"]) == 0
    out = capsys.readouterr().out
    assert "† 5.6.1915" in out and "* 5.6.1915" not in out


def _map(*items, message=""):
    """An answer of the Prague map: JSON in brackets, with a message instead of items when it lists nothing."""
    body = {"status": "OK", **({"msg": "##" + message} if message else {"items": list(items)})}
    return "(" + json.dumps(body, ensure_ascii=False) + ");"


def _entry(kind="l", date="02.03.1980", grave="10000001", name="Vzorná Božena    "):
    return {"jmeno": name, "datum": date, "typdatum": kind, "id": grave}


CONTROL = _map(_entry(name=" ".join(ds.PRAGUE_CONTROL) + "    ", grave="10000000"))
NOTHING = _map(message="Nenalezen žádný odpovídající záznam")
TOO_MANY = _map(message="Nalezeno příliš mnoho záznamů, upřesněte kritéria")
GRAVE_PAGE = "https://mapy.hrbitovy.cz/basproxy/sph/mpo_sph/sphm.do?id_hrobu="


def _query(call):
    return {key: values[0] for key, values in parse_qs(urlsplit(call[0]).query).items()}


def test_prague_checks_a_known_grave_and_then_searches_without_diacritics(monkeypatch):
    calls = _network(monkeypatch, CONTROL, NOTHING)
    assert ds.prague("  Vzorná ", "Božena") == {"total": 0, "complete": True, "results": []}
    assert urlsplit(calls[0][0]).path == "/MACRO/MPOEHS"
    surname, given = ds.PRAGUE_CONTROL
    assert _query(calls[0]) == {"OP": "400", "prijmeni": surname, "jmeno": given, "hrb": "*"}
    assert _query(calls[1]) == {"OP": "400", "prijmeni": "Vzorna", "jmeno": "Bozena", "hrb": "*"}


def test_only_a_burial_date_proves_a_death_and_a_person_can_stand_at_two_graves(monkeypatch):
    _network(monkeypatch, CONTROL, _map(_entry(), _entry("n", "13.01.1950", "10000002"), _entry("l", "", "10000003"),
                                        _entry("l", "00.00.0000", "10000004"), _entry("x", "05.06.1990", "10000005"),
                                        _entry("l", "31.02.1980", "10000006"), _entry("l", "00.00.1980", "10000007")))
    found = ds.prague("Vzorná", "Božena")
    assert found["total"] == 7 and found["complete"] is True
    assert found["results"][:2] == [
        {"name": "Vzorná Božena", "born": "", "buried": "02.03.1980", "grave_id": "10000001", "url": GRAVE_PAGE + "10000001"},
        {"name": "Vzorná Božena", "born": "13.01.1950", "buried": "", "grave_id": "10000002",
         "url": GRAVE_PAGE + "10000002"}]
    assert [r["buried"] for r in found["results"][2:]] == [""] * 5, "no date, an impossible one or another kind of date"


def test_prague_cli_says_which_entries_prove_no_death(monkeypatch, capsys):
    _network(monkeypatch, CONTROL, _map(_entry(), _entry("n", "13.01.1950", "10000002")))
    assert ds.main(["prague", "Vzorná", "Božena"]) == 0
    head, buried, born = capsys.readouterr().out.splitlines()
    assert head == "Found 2 entries."
    assert "buried 02.03.1980" in buried and "no proof of death" not in buried
    assert "born 13.01.1950" in born and "no proof of death, may be living" in born and born.endswith("=10000002")


LONGER_NAME = _map(_entry(name=" ".join(ds.PRAGUE_CONTROL) + "a"))   # the map also matches longer given names


@pytest.mark.parametrize("control", [NOTHING, TOO_MANY, LONGER_NAME, _map(), _map(_entry()), "<html>Údržba</html>",
                                     '({"status": "ERROR"});', OSError("HTTP Error 500")])
def test_a_failed_control_search_is_not_a_miss_and_the_name_is_not_sent(monkeypatch, capsys, control):
    calls = _network(monkeypatch, control)
    assert ds.main(["prague", "Vzorná", "Božena"]) == 2
    out = capsys.readouterr()
    assert "search does not work" in out.err and "Found" not in out.out and len(calls) == 1


@pytest.mark.parametrize("answer, message", [
    (TOO_MANY, "too many"), (_map(message="Something else"), "mapy.hrbitovy.cz"), ("[]", "mapy.hrbitovy.cz"),
    (_map({"jmeno": "Vzorná Božena"}), "mapy.hrbitovy.cz"), (_map(_entry(grave="1&x=2")), "mapy.hrbitovy.cz"),
    ('({"status": "OK", "items": {}});', "mapy.hrbitovy.cz"), ('({"status": "OK", "items": ""});', "mapy.hrbitovy.cz"),
    ('({"status": "OK", "items": [], "msg": "##Chyba"});', "mapy.hrbitovy.cz"),
    (_map(message="Nenalezen server"), "mapy.hrbitovy.cz"),
    ('({"status": "OK", "items": [], "msg": "##Nenalezen žádný odpovídající záznam"});', "mapy.hrbitovy.cz")])
def test_prague_never_reports_an_unreadable_answer_as_a_miss(monkeypatch, answer, message):
    _network(monkeypatch, CONTROL, answer)
    with pytest.raises(ValueError, match=message):
        ds.prague("Vzorná", "Božena")


@pytest.mark.parametrize("surname, given", [
    ("V", "Božena"), ("Vzorná", "Bo"), ("Vzorná", ""), ("%", "Božena"), ("Vz*", "Božena"), ("Вз", "Božena")])
def test_prague_sends_nothing_for_less_than_one_full_name(monkeypatch, surname, given):
    _network(monkeypatch)
    with pytest.raises(ValueError, match="surname|given name"):
        ds.prague(surname, given)


@pytest.mark.parametrize("name, plain", [("Žluťoučký", "Zlutoucky"), ("Łukasz", "Lukasz"), ("Groß", "Gross"),
                                         ("de la Vzorná-Ďulíková", "de la Vzorna-Dulikova")])
def test_prague_removes_diacritics(monkeypatch, name, plain):
    calls = _network(monkeypatch, CONTROL, NOTHING)
    ds.prague(name, "Jana")
    assert _query(calls[1])["prijmeni"] == plain


def test_the_smoke_check_prints_nobodys_entry_when_the_made_up_name_is_found(monkeypatch, capsys):
    smoke = importlib.import_module("smoke_test")
    _, command, expected, optional = next(t for t in smoke.TESTS if t[0] == "prague")
    _network(monkeypatch, CONTROL, NOTHING, CONTROL, _map(_entry("n", "13.01.1950")))
    for status in ("OK", "ERROR"):
        code = ds.main(command[1:])
        out = capsys.readouterr()
        found, detail = smoke.evaluate(code, out.out, out.err, expected, optional)
        assert found == status
        assert "Vzorn" not in detail and "13.01.1950" not in detail and "10000001" not in detail


def test_the_prague_map_is_asked_once_in_four_seconds():
    assert sources.source_for("https://mapy.hrbitovy.cz/MACRO/MPOEHS").name == "prazskehrbitovy"
    assert brake.LIMITS["mapy.hrbitovy.cz"] == (4.0, 4.0)


def test_scripts_are_paced_and_kept_off_disallowed_paths():
    for name, host, gap in (("cevh", "evidencevh.mo.gov.cz", 5.0), ("ceskehrbitovy", "ceskehrbitovy.cz", 5.0),
                            ("pohrebniradce", "pohrebniradce.cz", 10.0)):
        assert sources.source_for("https://www." + host if host.startswith("ceske") else host).name == name
        assert brake.LIMITS[host] == (gap, gap)
        assert sources.access_policy(sources.SOURCES[name])[0] == "scripts_allowed"
    allowed = brake.BANNED["ceskehrbitovy.cz"][0]
    assert allowed.match("/scripts/search.php") and allowed.match("/hrbitov/1")
    assert not any(allowed.match(p) for p in ("/admin/x", "/obce/x", "/village/map.php", "/nahledhm/x"))


def test_tichavzpominka_needs_the_users_yes():
    src = sources.source_for("https://www.tichavzpominka.cz/parte/jana-vzorna-1")
    assert src.name == "tichavzpominka" and sources.access_policy(src) == ("consent_per_tool", "each tool needs the user's yes")


def test_no_layer_reads_tichavzpominka_without_a_yes(tmp_path):
    from engine.adapters.common import page_reader

    (tmp_path / "project.json").write_text('{"optional_tools": ["camoufox"], "layer_consent": "ask"}', encoding="utf-8")
    rungs = page_reader._ladder(str(tmp_path), "tichavzpominka.cz", str(tmp_path))
    assert {r["layer"] for r in rungs if r["applies"] and not r["needs_consent"]} <= {"user"}
