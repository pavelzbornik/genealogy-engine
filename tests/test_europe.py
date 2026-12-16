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
