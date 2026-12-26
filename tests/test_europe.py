"""Public archive references and synthetic tree data."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.__main__ import main


@pytest.fixture
def cli(tmp_path, capsys):
    def run(*args, error=False):
        code = main(["--root", str(tmp_path), *args])
        output = capsys.readouterr()
        if error:
            assert code
            return output.err
        assert code == 0, output.err
        return json.loads(output.out)
    return run


def test_coverage(cli):
    rows = cli("cz", "coverage", "Brünn", "--from", "1910", "--to", "1910")["sources"]
    assert [r["access"] for r in rows if r["kind"] == "census"] == ["reading room"]
    assert cli("cz", "coverage", "Prag")["canonical"] == "Praha"
    assert cli("at", "coverage", "Vídeň", "--kind", "death", "--from", "1921")["sources"] == []
    assert cli("it", "coverage", "Trst", "--kind", "civil", "--from", "1924")["sources"][0]["start"] == 1924
    assert cli("it", "coverage", "Condino", "--to", "1900")["sources"][0]["access"] == "gap"
    assert cli("cz", "coverage", "Fiktiv")["gaps"]
    assert "precedes" in cli("at", "sources", "--from", "1911", "--to", "1900", error=True)
    for country in ("cz", "it", "at"):
        for row in cli(country, "sources")["sources"]:
            assert row["url"].startswith("https://") and row["reference"] and row["holder"]


@pytest.mark.parametrize("country,text", [("cz", "čp. 33 inv. č. 9"), ("it", "ASFi c. 4"), ("at", "KG EZ 31")])
def test_explain(cli, country, text):
    result = cli(country, "explain", text + " ZZ")
    assert result["original"].endswith(" ZZ") and len(result["terms"]) == 2
    if country == "it":
        assert result["terms"][1]["ambiguous"]


@pytest.fixture
def tree(tmp_path):
    from engine.core.db import connect_db, default_db_path, SCHEMA_SQL
    db = connect_db(default_db_path(str(tmp_path)))
    db.executescript(SCHEMA_SQL)
    db.executemany("INSERT INTO persons(id,given_name,surname,sex,source_file) VALUES (?,?,'Vallombre','M','test')",
                   [("a", "Adam"), ("b", "Beno"), ("c", "Beno"), ("d", "Dino")])
    db.executemany("INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,source_file) VALUES (?, 'parent_child','a',?,'father','test')",
                   [(i, i) for i in "bcd"])
    db.commit()
    yield db
    db.close()


def test_routes(cli):
    old = cli("cz", "succession", "--place", "Prag", "--to", "1882")
    new = cli("cz", "succession", "--place", "Prag", "--from", "1884", "--district", "Josefov")
    assert old["court"] != new["court"] and "Josefov" in new["court"]
    assert cli("at", "succession", "--place", "Wien", "--from", "1921")["death_sources"] == []
    assert cli("it", "property", "--place", "Florence", "--parcel", "4")["parcel"] == "4"
    assert "153" in cli("it", "property", "--place", "Firenze")["sources"][0]["reference"]
    assert cli("cz", "emigration", "--port", "Triest", "--destination", "USA", "--from", "1913")["cross_border"]
    assert not cli("it", "emigration", "--port", "Triest", "--from", "1915")["cross_border"]


def test_heirs(cli, tree, tmp_path):
    path = tmp_path / "heirs.json"
    path.write_text(json.dumps({"heirs": [{"name": "Beno Vallombre"}, {"name": "Unknown"},
                                          {"name": "Dino Vallombre", "relationship": "parent"}]}))
    result = cli("at", "succession", "--place", "Wien", "--person", "a", "--transcription", str(path))
    assert [r["status"] for r in result["comparison"]] == ["ambiguous", "possible_new", "conflict"]


@pytest.fixture
def people(tree):
    tree.executemany("INSERT INTO places(id,name,country,source_file) VALUES (?,?,?,'test')",
                     [("p", "Praha", "CZ"), ("i", "Introd", "IT"), ("w", "Vídeň", "AT")])
    for person, kind, place, year in [
        ("a", "residence", "p", 1900), ("b", "residence", "p", 1905),
        ("a", "birth", "i", 1877), ("b", "birth", "i", 1909), ("c", "birth", "i", 1930),
        ("a", "residence", "w", 1912)]:
        eid = person + place
        tree.execute("INSERT INTO events(id,kind,place_id,year,source_file) VALUES (?,?,?,?,'test')",
                     (eid, kind, place, year))
        tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,'principal','test')",
                     (eid, person))
    tree.execute("INSERT INTO event_evidence(event_id,record_id,confidence,source_file) VALUES ('bp','rec','doc','test')")
    tree.execute("INSERT INTO search_log(id,text,source_file) VALUES ('l','Policejní přihlášky','test')")
    tree.execute("INSERT INTO search_log_persons VALUES ('l','a','searched','manual','test')")
    tree.commit()
    return tree


def test_queue(cli, people):
    rows = cli("cz", "residence", "--place", "Prag", "--tree")["people"]
    assert rows[0]["missing_evidence"] and rows[0]["prior_searches"] == ["l"]
    assert not rows[1]["missing_evidence"] and rows[1]["history"] == "unknown"
    assert not cli("cz", "residence", "--place", "Prag", "--from", "1910", "--tree")["people"]


def test_request(cli, people):
    report = cli("it", "residence", "--place", "Introd", "--tree", "--draft")
    assert [r["person"] for r in report["people"]] == ["a"]
    assert "1858" in report["draft"] and "12249624" in report["draft"]
    assert report["sources"][0]["years"] == [] and report["people"][0]["missing_evidence"]
    assert "unknown" in cli("it", "residence", "--place", "Fiktiv", "--draft", error=True)


def test_military(cli, people):
    report = cli("it", "military", "--place", "Introd")
    assert [p["class"] for p in report["people"]] == [1877, 1909]
    assert report["people"][0]["initial"] == "V"
    assert report["uncertain"][0]["person"] == "c"


def test_probable_is_not_documentary(cli, people):
    people.execute("INSERT INTO event_evidence(event_id,record_id,confidence,source_file) VALUES ('ai','r','prob','test')")
    people.execute("UPDATE events SET precision='approx' WHERE id='ai'")
    people.commit()
    assert cli("it", "residence", "--place", "Introd", "--tree")["people"][0]["missing_evidence"]
    assert cli("it", "military")["people"][0]["uncertain_class"]


def test_index(cli, people, tmp_path):
    path = tmp_path / "input.csv"
    path.write_text("source,kind,surname,given,date,address,occupation,spouse,parents\n"
                    "A,death,Vallombre,Adam,1899,,,,\n"
                    "B,burial,Vallombre,Beno,1950-06,,,,\n"
                    "C,notice,Vallombre,Dino,,,,,\n"
                    "D,death,Vallombre,,,,,,\n")
    for country in ("cz", "it", "at"):
        rows = cli(country, "index", "match", str(path))["records"]
        assert rows[0]["candidates"][0]["status"] == "conflict"
        assert rows[1]["ambiguous"] and rows[1]["precision"] == "month"
        assert rows[2]["precision"] == "unknown"
        assert not rows[3]["candidates"]
        result = cli(country, "index", "search", str(path), "--surname", "Vallombre", "--limit", "2")
        assert result["truncated"] and len(result["records"]) == 2
    path.write_text("source,kind,surname,given,date\nX,death,Vallombre,Dino,1899-02-29\n")
    assert "line 2" in cli("at", "index", "search", str(path), error=True)


def test_ocr(cli, people, tmp_path):
    path = tmp_path / "directory.txt"
    path.write_text("Vallombre Dino, Händler, West 4.\n— Adam, Tischler, Nord 1.\n"
                    "— Beno, Handel, West 4.\n\f— Adam, Other.\nVallombre Dino, 2\n\n— Adam, 3\n")
    rows = cli("at", "index", "match", str(path), "--lehmann", "1912")["records"]
    assert len(rows) == 4 and rows[1]["surname"] == "Vallombre"
    assert rows[1]["candidates"][0]["status"] == "tentative"
    assert all(p["status"] == "conflict" for p in rows[2]["candidates"])
    assert rows[1]["line"] == 2 and rows[1]["raw"].startswith("—")


def test_household(cli, tmp_path):
    path = tmp_path / "house.csv"
    path.write_text("source,kind,surname,given,date,address\n"
                    "A,residence,Vallombre,Dino,1899,West 1\nA,residence,Vallombre,Beno,1899,West 1\n"
                    "B,residence,Vallombre,Adam,1905,East 3\nB,residence,Vallombre,Beno,1905,East 3\n"
                    "B,residence,Vallombre,Beno,1905,East 3\n")
    diff = cli("it", "residence", "--place", "Trieste", "--household", str(path))["changes"][0]
    assert diff["arrivals"] == ["Adam Vallombre"] and diff["departures"] == ["Dino Vallombre"]
    assert diff["ambiguous"] == ["Beno Vallombre"] and diff["to_address"] == "East 3"


def test_directory_minor(cli, people, tmp_path):
    people.execute("UPDATE events SET year=1895 WHERE id='ai'")
    people.commit()
    path = tmp_path / "edition.txt"
    path.write_text("Vallombre Adam, Lehrer, West 13.\n")
    row = cli("at", "index", "match", str(path), "--lehmann", "1912")["records"][0]
    assert "under 18 in directory year" in row["candidates"][0]["conflicts"]


def test_record_support(cli, people, tmp_path):
    path = tmp_path / "c.csv"
    path.write_text("source,kind,surname,given,date,parents\nA,birth,Vallombre,Beno,1909,Adam Vallombre\n")
    row = cli("it", "index", "match", str(path))["records"][0]
    assert row["candidates"][0]["support"] == ["birth interval overlaps", "parents"]
    assert row["candidates"][1]["status"] == "conflict"


def test_jurisdictions(cli):
    assert not cli("at", "coverage", "Austria", "--to", "1900")["sources"]
    assert cli("at", "coverage", "Austria")["needs_place"]
    assert "marriage" in cli("at", "coverage", "Wien", "--kind", "civil", "--to", "1938")["sources"][0]["reference"]
    assert cli("it", "coverage", "Triest", "--from", "1912", "--to", "1912")["historical_names"] == ["Triest", "Trst"]
    assert not cli("cz", "succession", "--place", "Praha", "--district", "Fiktiv")["court"]
    assert cli("it", "coverage", "Introd", "--kind", "military", "--from", "1910")["sources"][0]["place"] == "Ivrea"


def test_invalid_files(cli, tmp_path):
    path = tmp_path / "input.csv"
    path.write_text("source,kind,surname,given,date\nS,death,Vallombre,Adam,1900\nX,bad,,,,\n")
    assert "line 3" in cli("cz", "index", "search", str(path), error=True)
    path.write_text("{\n?")
    assert "line 2" in cli("cz", "succession", "--place", "Prag", "--person", "a",
                           "--transcription", str(path), error=True)


def test_reports_leave_tree_and_inputs_unchanged(cli, people, tmp_path):
    import hashlib

    people.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    version = people.execute("PRAGMA data_version").fetchone()[0]
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "places.json").write_text("{}")
    heirs = tmp_path / "heirs.json"
    heirs.write_text('{"heirs": []}')
    source = tmp_path / "local.csv"
    source.write_text("source,kind,surname,given,date\nA,birth,Vallombre,Adam,1877\n")

    def hashes():
        return {p: hashlib.sha256(p.read_bytes()).digest() for p in tmp_path.rglob("*")
                if p.is_file() and not p.name.endswith("-shm")}

    before = hashes()
    cli("cz", "residence", "--place", "Praha", "--tree")
    cli("it", "military")
    cli("it", "index", "match", str(source))
    cli("at", "succession", "--place", "Wien", "--person", "a", "--transcription", str(heirs))
    assert people.execute("PRAGMA data_version").fetchone()[0] == version
    assert hashes() == before


def test_local_place_names_and_mentions(cli, people):
    people.execute("""UPDATE places SET name='Upper Brook', aliases_json='["Upper Vale"]',
        historical_names_json='[{"name":"Altbach"}]' WHERE id='p'""")
    people.execute("INSERT INTO places(id,name,country,parent_place_id,source_file) VALUES ('q','Brook I','CZ','p','test')")
    people.execute("UPDATE events SET place_id='q' WHERE id='ap'")
    people.executemany("INSERT INTO search_log_persons VALUES ('l',?,'mentioned','manual','test')", [("a",), ("b",)])
    people.commit()
    for name in ("Upper Vale", "Altbach", "Upper Brook"):
        assert len(cli("cz", "residence", "--place", name, "--tree")["people"]) == 2
    people.execute("UPDATE places SET name='Praha' WHERE id='p'")
    people.commit()
    a, b = cli("cz", "residence", "--place", "Prag", "--tree")["people"]
    assert a["mentions"] == [] and b["mentions"] == ["l"] and b["prior_searches"] == []


def test_index_checks_tail(cli, tmp_path):
    path = tmp_path / "tail.csv"
    path.write_text("source,kind,surname,given,date\n" + "A,death,Vallombre,Adam,1900\n" * 2 + "invalid\n")
    assert "line 4" in cli("it", "index", "search", str(path), "--limit", "1", error=True)


def test_district_limits(cli, people):
    people.execute("UPDATE places SET name='Trieste' WHERE id='i'")
    people.commit()
    result = cli("it", "military")
    assert not result["people"] and not result["uncertain"]
    assert "unverified" in result["gaps"][0]
    assert cli("it", "military", "--place", "Trieste")["gaps"]


def test_historical_context(cli):
    assert cli("cz", "coverage", "Bohemia")["needs_place"]
    assert cli("cz", "coverage", "Prag")["historical_names"] == ["Prag"]
    assert cli("at", "explain", "KG ZZ 3")["unknown"] == ["ZZ"]
    rows = cli("at", "property", "--place", "Wien")["sources"]
    assert any("Kataster" in row["reference"] for row in rows)
    assert any("Grundbuch" in row["reference"] for row in rows)
    assert "casella 384" in cli("it", "property", "--place", "Firenze")["sources"][0]["note"]


def test_directory_columns_and_titles(cli, people, tmp_path):
    path = tmp_path / "names.txt"
    path.write_text("Vallombre Dr. Adam, West 1\t— Adam, East 2\n— Adam, West 3\n")
    rows = cli("at", "index", "match", str(path), "--lehmann", "1912")["records"]
    assert len(rows) == 1 and rows[0]["candidates"][0]["person"] == "a"


def test_aosta_inventory(cli):
    report = cli("it", "coverage", "Introd", "--kind", "military", "--from", "1792", "--to", "1904")
    units = report["conscription"]["units"]
    assert [u["number"] for u in units] == list(range(1, 250))
    assert [u["number"] for u in units if u["start"] <= 1815 <= u["end"]] == [42, 43, 52, 224]
    assert [u["number"] for u in units if u["start"] <= 1875 <= u["end"]] == [163, 164, *range(209, 214), 231]
    assert "Schede" in units[237]["description"] and "Decisioni" in units[237]["description"]
    assert "Decisioni" not in units[240]["description"]
    assert report["conscription"]["unlisted_decisions"] == [1806, 1840, 1880, 1881, 1882]
    assert any("509020" in r["url"] for r in report["sources"])
    assert "conscription" not in cli("it", "sources", "--place", "Introd", "--kind", "census")


@pytest.mark.parametrize("town,district", [
    ("Introd", "I di Aosta"), ("Chatillon", "II di Châtillon"), ("Hône", "III di Donnaz"),
    ("Gignod", "IV di Gignod"), ("La Salle", "V di Morgex"), ("Fénis", "VI di Quart"),
    ("Verres", "VII di Verrès")])
def test_aosta_class_without_tree(cli, town, district):
    report = cli("it", "military", "--place", town, "--class", "1843")
    result = report["conscription"]
    assert result["mandamento"] == district
    assert [(u["number"], u["page"]) for u in result["units"]] == [(99, 5), (100, 5), (227, 9)]
    assert all(r["place"] != "Ivrea" for r in report["sources"])
    assert result == cli("it", "sources", "--kind", "military", "--place", town,
                         "--from", "1843", "--to", "1843")["conscription"]


def test_aosta_boundaries(cli):
    for year, office in [(1904, "Aosta"), (1905, "Ivrea"), (1917, "Ivrea"), (1918, "Torino")]:
        result = cli("it", "military", "--place", "Introd", "--class", str(year))
        assert [o["office"] for o in result["conscription"]["offices"]] == [office]
        assert bool(result["conscription"]["units"]) == (year == 1904)
        assert any(r["place"] == "Ivrea" for r in result["sources"])
    assert "--place" in cli("it", "military", "--class", "1812", error=True)
    assert "--from" in cli("it", "military", "--place", "Aosta", "--class", "1812", "--from", "1812", error=True)
    unknown = cli("it", "military", "--place", "Vallombre", "--class", "1812")
    assert unknown["gaps"] and "conscription" not in unknown


def test_aosta_queue(cli, people):
    people.execute("UPDATE events SET year=1843, precision='approx' WHERE id='ai'")
    people.execute("UPDATE places SET name='Morgex' WHERE id='i'")
    people.commit()
    early, later = cli("it", "military")["people"]
    assert early["uncertain_class"] and "lookup" not in early
    assert [u["number"] for u in early["conscription"]["units"]] == [99, 100, 227]
    assert later["lookup"].startswith("it rubrica 1909")
    assert later["conscription"]["offices"][0]["office"] == "Ivrea"


def test_aosta_overlaps_and_limits(cli, people):
    early = cli("it", "military", "--place", "Aoste", "--class", "1792")
    assert [u["number"] for u in early["conscription"]["units"]] == [1, 2, 3, 4]
    report = cli("it", "military", "--place", "Introd")
    candidate = report["people"][0]
    assert candidate["lookup"] == "it rubrica 1877 --letter V"
    assert [u["number"] for u in candidate["conscription"]["units"]] == [167, 168, *range(209, 217), 232]
    assert "conscription" not in report  # cite units per candidate only
    assert "conscription" not in cli("it", "military", "--place", "Ivrea", "--class", "1843")
    people.execute("UPDATE events SET year=1840, precision='before' WHERE id='ai'")
    people.commit()
    assert cli("it", "military", "--to", "1845")["uncertain"][0]["person"] == "a"


def test_aosta_parent_is_not_a_commune(cli, people):
    people.executemany("INSERT INTO places(id,name,country,parent_place_id,source_file) VALUES (?,?,'IT',?,'test')",
                       [("province", "Aosta", None), ("town", "Morgex", "province")])
    people.execute("UPDATE places SET name='Vallombre', parent_place_id='town' WHERE id='i'")
    people.execute("UPDATE events SET year=1843 WHERE id='ai'")
    people.commit()
    assert cli("it", "military")["people"][0]["conscription"]["mandamento"] == "V di Morgex"
    people.execute("UPDATE places SET name='Donnas', parent_place_id='province' WHERE id='i'")
    people.commit()
    assert cli("it", "military")["people"][0]["conscription"]["mandamento"] == "III di Donnaz"
    people.execute("UPDATE places SET name='Vallombre' WHERE id='i'")
    people.commit()
    assert not cli("it", "military")["people"]


def test_aosta_modern_labels_and_series_limits(cli):
    for town, old in [("Donnas", "Donnaz"), ("Valtournenche", "Val Tournanche"),
                      ("Valsavarenche", "Valsavaranche"), ("Valgrisenche", "Val Grisanche"),
                      ("La Thuile", "La Thuille"), ("Pontboset", "Pont-Bozet"), ("Roisan", "Roysand"),
                      ("Doues", "Douves"), ("Saint-Rhémy-en-Bosses", "Saint-Rémy"),
                      ("La Magdeleine", "Antey-la-Magdelaine")]:
        def district(name):
            return cli("it", "military", "--place", name, "--class", "1843")["conscription"]["mandamento"]
        assert district(town) == district(old)
    assert "Local holdings unknown" in cli("it", "sources", "--place", "Morgex")["gaps"][0]
    late = cli("it", "military", "--place", "Morgex", "--class", "1891")
    assert late["conscription"]["decision_span"] == [1799, 1890]
    assert any("1799" in gap for gap in late["gaps"])
