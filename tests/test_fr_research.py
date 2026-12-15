"""Offline French research, using fictional families and temporary projections."""
import json
import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.__main__ import main


def cli(tmp_path, capsys, *args, error=False):
    code = main(["--root", str(tmp_path), "fr", *args])
    out = capsys.readouterr()
    if error:
        assert code != 0
        return out.err
    assert code == 0, out.err
    return json.loads(out.out)


def test_coverage(tmp_path, capsys):
    def lookup(name, *args):
        return cli(tmp_path, capsys, "coverage", name, "--kind", "census", *args)
    result = lookup("Goncelin")
    assert result["online"] == [1851, 1896, 1901, 1906]
    assert 1846 in result["unknown"] and 1911 in result["offline"]
    assert 1851 in result["prefecture_missing"]
    assert lookup("Saint-Marcellin", "--from", "1901", "--to", "1901")["online"] == [1901]
    assert lookup("Goncelin", "--dept", "99")["online"] == []
    assert lookup("La Cluze-et-Pâquier")["place"] == "Saint-Martin-de-la-Cluze"
    assert 1641 in lookup("Beaurepaire")["check_original"]


def test_sources(tmp_path, capsys):
    def sources(*args):
        return cli(tmp_path, capsys, "sources", *args)
    assert sources("--holder", "municipal", "--place", "Paris", "--from", "1850")
    assert sources("--dept", "38", "--indexed", "yes", "--holder", "society")
    assert sources("--kind", "parish", "--place", "Mens")
    assert not sources("--kind", "census", "--indexed", "yes")
    assert not sources("--kind", "succession", "--place", "Paris", "--to", "1700")


def test_explain(tmp_path, capsys):
    text = "AD38 BMS ° ZZ x † CM"
    result = cli(tmp_path, capsys, "explain", text)
    assert result["original"] == text
    assert [r["token"] for r in result["terms"]] == ["AD38", "BMS", "°", "x", "†", "CM"]
    assert any(r["ambiguous"] for r in result["terms"])


@pytest.mark.parametrize("kind,options", [
    ("property", ["--place", "Paris", "--parcel", "F12"]),
    ("succession", ["--place", "Paris", "--surname", "Vallombre"]),
    ("emigration", ["--port", "Le Havre", "--surname", "Vallombre", "--destination", "USA"]),
])
def test_routes(tmp_path, capsys, kind, options):
    result = cli(tmp_path, capsys, kind, *options, "--from", "1860")
    assert result["sources"] and result["steps"] and result["capture"]
    options[1] = "Valfictif"
    assert cli(tmp_path, capsys, kind, *options)["gaps"]


@pytest.fixture
def tree(tmp_path):
    from engine.core.db import connect_db, default_db_path, SCHEMA_SQL
    con = connect_db(default_db_path(str(tmp_path)))
    con.executescript(SCHEMA_SQL)
    con.executemany("INSERT INTO persons(id,given_name,surname,source_file) VALUES (?,?,'Vallombre','test')",
                    [("a", "Loé"), ("b", "Maël"), ("c", "Maël"), ("d", "Léane")])
    con.executemany("""INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,source_file)
                       VALUES (?,'parent_child','a',?,'father','test')""", [(p,p) for p in "bcd"])
    con.commit()
    yield con
    con.close()


def test_heirs(tmp_path, capsys, tree):
    path = tmp_path / "heirs.json"
    data = {"reference": "Q 12", "property": ["F12"], "heirs": [
        {"name": name + " Vallombre", "relationship": role, "residence": "Valfictif"}
        for name, role in [("Leane", "child"), ("Mael", "child"), ("Lise", "child"), ("Leane", "parent")]]}
    path.write_text(json.dumps(data))
    result = cli(tmp_path, capsys, "succession", "--place", "Valfictif", "--surname", "Vallombre",
                 "--person", "a", "--transcription", str(path))
    assert [r["status"] for r in result["comparison"]] == ["agreement", "ambiguous", "possible_new", "conflict"]
    assert result["transcription"] == data
    assert tree.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 4
