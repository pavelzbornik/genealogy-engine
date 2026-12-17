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
    assert not sources("--kind", "census", "--dept", "38", "--indexed", "yes")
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


def death(act="000123", birth="19300507", code="99001", given="MAEL"):
    return (f"{'VALLOMBRE*'+given+'/':80}1{birth}{code}{'':30}{'FICTIVIE':30}"
            f"2001050899999{act:9}\n")


def test_index(tmp_path, capsys):
    def index(*args, **kw):
        return cli(tmp_path, capsys, "insee", *args, **kw)
    f = tmp_path / "deces-2001.txt"
    f.write_text(death()+death("000124", "19300000"))
    assert index("import", str(f))["count"] == 2
    assert index("import", str(f))["count"] == 2
    rows = index("search", "Vallombre", "--birth", "1930")
    assert len(rows) == 2 and rows[0]["country"] == "FICTIVIE"
    assert {r["act"] for r in rows} == {"000123", "000124"}
    bad = tmp_path / "bad.txt"
    bad.write_text(death()+"broken\n")
    assert "line 2" in index("import", str(bad), "--replace", error=True)
    assert index("status")["count"] == 2
    assert "confirm" in index("clear", error=True)
    assert index("clear", "--confirm")["cleared"] and f.exists()
    assert not index("status")["exists"]


def test_match(tmp_path, capsys, tree):
    f = tmp_path / "deces-2001.txt"
    f.write_text(death()+death("000124")+death("000125", code="99111"))
    cli(tmp_path, capsys, "insee", "import", str(f))
    tree.execute("INSERT INTO places(id,name,admin_code,source_file) VALUES ('p','Valfictif','99001','t')")
    for event, kind, person in [("b1", "birth", "b"), ("c1", "birth", "c"), ("c2", "death", "c")]:
        tree.execute("""INSERT INTO events(id,kind,date_iso,year,place_id,source_file)
                        VALUES (?,?,'1930-05-07',1930,'p','t')""", (event,kind))
        tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,'principal','t')",
                     (event,person))
    tree.commit()
    result = cli(tmp_path, capsys, "insee", "match", "--tree")
    assert [r["person"] for r in result] == ["b"]
    assert [r["assessment"] for r in result[0]["candidates"]] == ["strong", "strong", "conflict"]
    assert result[0]["ambiguous"]
    assert tree.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3


def test_cache_safety(tmp_path, capsys):
    work = tmp_path / "work"
    work.mkdir()
    other = work / "insee.sqlite"
    other.write_bytes(b"unrelated file")
    cli(tmp_path, capsys, "insee", "clear", "--confirm", error=True)
    assert other.read_bytes() == b"unrelated file"


def test_competing_clear(tmp_path, capsys, monkeypatch):
    from engine.adapters.fr import insee
    f = tmp_path / "deces-2001.txt"
    f.write_text(death())
    cli(tmp_path, capsys, "insee", "import", str(f))
    ingest = insee.ingest

    def clear_during_build(*args):
        ingest(*args)
        (tmp_path / "work" / "insee.sqlite").unlink()

    monkeypatch.setattr(insee, "ingest", clear_during_build)
    assert "changed" in cli(tmp_path, capsys, "insee", "import", str(f), error=True)


def test_matching_names_and_places(tmp_path, capsys, tree):
    f = tmp_path / "deces-2001.txt"
    f.write_text(death(given="MAELLE")+death("000124", given="MAEL JEAN"))
    cli(tmp_path, capsys, "insee", "import", str(f))
    result = cli(tmp_path, capsys, "insee", "match", "--tree")
    assert [r["act"] for r in result[0]["candidates"]] == ["000124"]


def test_cli(tmp_path, capsys):
    assert "precedes" in cli(tmp_path, capsys, "sources", "--from", "1910", "--to", "1900", error=True)
    assert "import" in cli(tmp_path, capsys, "insee", "search", "Vallombre", error=True)
    assert "owner" in cli(tmp_path, capsys, "property", "--place", "Valfictif", error=True)
    guide = (Path(__file__).resolve().parents[1] / "engine/skills/archives-fr/SKILL.md").read_text(encoding="utf8")
    for command in ("coverage", "sources", "explain", "property", "emigration", "succession", "insee match"):
        assert "fr " + command in guide


def test_overlap_and_rebuild(tmp_path, capsys):
    f = tmp_path / "deces-2001.txt"
    g = tmp_path / "deces-2001-06.txt"
    f.write_text(death())
    g.write_text(death()+death("001234"))
    (tmp_path / "pracovni").mkdir()
    result = cli(tmp_path, capsys, "insee", "import", str(f), str(g))
    assert result["count"] == 2 and len(result["files"]) == 2
    assert (tmp_path / "pracovni/insee.sqlite").is_file()
    assert cli(tmp_path, capsys, "insee", "import", str(f), "--replace")["count"] == 1


def test_padded_monthly_file(tmp_path, capsys):
    f = tmp_path / "deces-2026-m11.txt"
    f.write_text(death().rstrip("\n") + " " * 22 + "\n")
    result = cli(tmp_path, capsys, "insee", "import", str(f))
    assert result["files"][0]["registration"] == "2026-11"
    assert cli(tmp_path, capsys, "insee", "search", "Vallombre")[0]["act"] == "000123"
    f.write_text(death().rstrip("\n") + "unexpected\n")
    assert "line 1" in cli(tmp_path, capsys, "insee", "import", str(f), error=True)


def test_multiple_births_and_undated_limit(tmp_path, capsys, tree):
    f = tmp_path / "deces-2001.txt"
    f.write_text("".join(death(str(n)) for n in range(110)))
    cli(tmp_path, capsys, "insee", "import", str(f))
    for event in ("first", "second"):
        tree.execute("INSERT INTO events(id,kind,year,source_file) VALUES (?,'birth',1930,'t')", (event,))
        tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,'b','principal','t')",
                     (event,))
    tree.commit()
    result = cli(tmp_path, capsys, "insee", "match", "--tree")
    assert [r["person"] for r in result] == ["b", "c"]
    assert len(result[0]["candidates"]) == 110
    assert len(result[1]["candidates"]) == 100 and result[1]["truncated"]


def test_national_sources(tmp_path, capsys):
    for option in ("--place", "--dept"):
        rows = cli(tmp_path, capsys, "sources", option, "Valfictif" if option == "--place" else "38")
        assert any(row["holder"] == "national" for row in rows)


def test_naturalisation_register_source(tmp_path, capsys):
    def lookup(*args):
        return cli(tmp_path, capsys, "sources", "--kind", "naturalisation", *args)

    row, = lookup("--dept", "38", "--holder", "national", "--from", "1928", "--to", "1928")
    assert row["reference"] == "BB/34/462"
    assert row["finding_aid"] == "FRAN_IR_057671"
    assert row["date_start"] == "1928-01-05"
    assert row["date_end"] == "1928-03-27"
    assert row["images"] == row["indexed"] == "partial"
    assert "BB/11" in row["note"]
    assert lookup("--place", "Valfictif") == [row]
    assert not lookup("--to", "1927")
    assert not lookup("--from", "1929")


def test_legacy_suffix_and_invalid_leap_day(tmp_path, capsys):
    def index(*args, **kw):
        return cli(tmp_path, capsys, "insee", *args, **kw)

    f = tmp_path / "deces-1994.txt"
    suffix = "N" + " " * 13 + "00000000"
    f.write_text(death().rstrip("\n") + suffix + "\n" +
                 death(birth="19310229").rstrip("\n") + suffix + "\n" + death("000124"))
    result = index("import", str(f))
    assert result == index("status") == index("import", str(f))
    assert result["count"] == 2 and result["files"][0]["rows"] == 3
    assert result["skipped"] == [{"source": f.name, "line": 2, "field": "birth",
                                  "reason": "invalid leap day"}]
    assert [r["act"] for r in index("search", "Vallombre")] == ["000123", "000124"]
    for bad in [death().rstrip("\n") + "X" + suffix[1:] + "\n", death(birth="19310230"),
                death(birth="19310229").replace("20010508", "2001abcd")]:
        f.write_text(death() + bad)
        assert "line 2" in index("import", str(f), "--replace", error=True)
        assert index("status") == result


@pytest.mark.parametrize("kind,role,precision,year,end,status,expected", [
    ("baptism", "principal", "year", 1839, None, "accepted", []),
    ("marriage", "groom", "year", 1929, None, "accepted", ["1920"]),
    ("divorce", "spouse", "year", 1929, None, "accepted", ["1920"]),
    ("census", "resident", "range", 1919, 1922, "accepted", ["1920"]),
    ("residence", "principal", "year", 2002, None, "accepted", []),
    ("marriage", "father", "year", 2002, None, "accepted", ["1920", "1930"]),
    ("birth", "father", "year", 1925, None, "accepted", ["1920"]),
    ("baptism", "mother", "range", 1922, 1927, "accepted", ["1920"]),
    ("marriage", "father", "before", 1929, None, "accepted", ["1920"]),
    ("birth", "mother", "year", 1925, None, "disputed", ["1920", "1930"]),
    ("birth", "father", "after", 2002, None, "accepted", ["1920", "1930"]),
    ("marriage", "bride", "year", 1919, None, "disputed", ["1920", "1930"]),
    ("baptism", "principal", "after", 1919, None, "accepted", ["1920", "1930"]),
    ("birth", "principal", "approx", 1925, None, "accepted", ["1920", "1930"]),
    ("birth", "principal", "range", 1918, 1921, "accepted", ["1920"]),
])
def test_match_life_bounds(tmp_path, capsys, tree, kind, role, precision, year, end, status, expected):
    f = tmp_path / "deces-2001.txt"
    f.write_text(death(birth="19200000") + death())
    cli(tmp_path, capsys, "insee", "import", str(f))
    tree.execute("""INSERT INTO events(id,kind,precision,year,year_end,status,source_file)
                    VALUES ('e',?,?,?,?,?,'t')""", (kind, precision, year, end, status))
    tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('e','b',?,'t')",
                 (role,))
    tree.commit()
    result = cli(tmp_path, capsys, "insee", "match", "--tree")
    assert [r["birth"][:4] for p in result if p["person"] == "b" for r in p["candidates"]] == expected


def test_match_uncertain_alternative_and_exact_life_date(tmp_path, capsys, tree):
    f = tmp_path / "deces-2001.txt"
    f.write_text(death(birth="19300400") + death() + death(birth="19200000"))
    cli(tmp_path, capsys, "insee", "import", str(f))
    for eid, kind, iso, precision in [
        ("life", "baptism", "1930-05-01", "exact"),
        ("one", "birth", "1920", "year"),
        ("two", "birth", "1928", "after"),
    ]:
        tree.execute("""INSERT INTO events(id,kind,date_iso,year,precision,source_file)
                        VALUES (?,?,?,?,?,'t')""", (eid, kind, iso, int(iso[:4]), precision))
        tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,'b','principal','t')",
                     (eid,))
    tree.commit()
    result = cli(tmp_path, capsys, "insee", "match", "--tree")[0]
    assert result["ambiguous"]
    assert [r["birth"] for r in result["candidates"]] == ["19200000", "19300400"]


def test_match_partial_date_overlaps_birth_bound(tmp_path, capsys, tree):
    f = tmp_path / "deces-2001.txt"
    f.write_text(death(birth="19300500") + death(birth="19300400"))
    cli(tmp_path, capsys, "insee", "import", str(f))
    tree.execute("""INSERT INTO events(id,kind,date_iso,year,precision,source_file)
                    VALUES ('e','birth','1930-05-01',1930,'after','t')""")
    tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('e','b','principal','t')")
    tree.commit()
    result = cli(tmp_path, capsys, "insee", "match", "--tree")
    assert [r["birth"] for p in result if p["person"] == "b" for r in p["candidates"]] == ["19300500"]


def test_match_birth_accounts_before_cutoff(tmp_path, capsys, tree):
    f = tmp_path / "deces-2001.txt"
    f.write_text(death(birth="00000000") + death(birth="18300000") + death())
    cli(tmp_path, capsys, "insee", "import", str(f))
    for eid, pid, precision, year in [("early", "b", "before", 1835),
                                      ("one", "c", "year", 1830),
                                      ("two", "c", "after", 1920)]:
        tree.execute("INSERT INTO events(id,kind,year,precision,source_file) VALUES (?,'birth',?,?,'t')",
                     (eid, year, precision))
        tree.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,'principal','t')",
                     (eid, pid))
    tree.commit()
    result = cli(tmp_path, capsys, "insee", "match", "--tree")
    assert [p["person"] for p in result] == ["c"]
    assert [r["birth"] for r in result[0]["candidates"]] == ["00000000", "19300507"]


def test_append_to_previous_cache(tmp_path, capsys):
    import sqlite3
    from contextlib import closing
    from engine.adapters.fr import insee

    cache = tmp_path / "work" / "insee.sqlite"
    cache.parent.mkdir()
    f = tmp_path / "deces-2001.txt"
    f.write_text(death())
    with closing(sqlite3.connect(cache)) as db:
        db.executescript(insee.SCHEMA)
        db.execute(f"PRAGMA application_id={insee.APPLICATION_ID}")
        insee.ingest(db, f, None)
        db.commit()
    assert cli(tmp_path, capsys, "insee", "status")["skipped"] == []
    g = tmp_path / "deces-2002.txt"
    g.write_text(death("000124") + death(birth="19310229"))
    result = cli(tmp_path, capsys, "insee", "import", str(g))
    assert result["count"] == 2
    assert result["skipped"][0]["source"] == g.name


def test_savoie_census_evidence(tmp_path, capsys):
    def lookup(place, *args):
        return cli(tmp_path, capsys, "coverage", place, *args)

    result = lookup("Hauteluce")
    assert result["dept"] == "73"
    assert result["online"] == [1876, 1881, 1886, 1891, 1896, 1901, 1906, 1911, 1921, 1926, 1931, 1936]
    assert 1946 in result["unknown"] and 1946 in result["listed"]
    assert result["offline"] == [1954, 1968, 1975]
    assert 1866 not in result["unknown"] and 1866 in lookup("Chambéry")["online"]
    assert any("Hauteluce" in url for url in result["sources"])
    assert "--dept 38 or 73" in cli(tmp_path, capsys, "coverage", "Beaufort", error=True)
    assert lookup("Beaufort", "--dept", "38")["online"] == [1896, 1906]
    assert lookup("Beaufort-sur-Doron", "--from", "1946", "--to", "1946")["online"] == [1946]
    other = lookup("Aiguebelle")
    assert not other["online"] and 1901 in other["unknown"]
    assert "Val-d" in other["sources"][0]


def test_rhone_census_evidence(tmp_path, capsys):
    result = cli(tmp_path, capsys, "coverage", "Haute Rivoire", "--dept", "69")
    assert 1836 in result["online"] and 1936 in result["online"]
    assert 1851 in result["unknown"] and 1946 in result["unknown"]
    assert result["listed"] == [1851, 1954]
    assert not result["prefecture_missing"] and not result["offline"]
    assert any("HAUTE-RIVOIRE" in url for url in result["sources"])
    assert all("rhone.fr" in url for url in result["sources"])
    result = cli(tmp_path, capsys, "coverage", "Affoux", "--from", "1954", "--to", "1954")
    assert result["listed"] == [1954] and result["unknown"] == [1954]
    assert not cli(tmp_path, capsys, "coverage", "Hauteluce", "--dept", "69")["online"]


@pytest.mark.parametrize("place,dept,year,office,cote,ark", [
    ("Hauteluce", "73", "1873", "Beaufort", "3Q23 2", "ql9hsr3b56md"),
    ("Haute-Rivoire", "69", "1850", "Saint-Laurent-de-Chamousset", "3Q45/650", "lr3840zb76cx"),
])
def test_local_succession(tmp_path, capsys, place, dept, year, office, cote, ark):
    def guide(when):
        return cli(tmp_path, capsys, "succession", "--place", place, "--surname", "Vallombre",
                   "--from", when, "--to", when)
    result = guide(year)
    table, = [s for s in result["sources"] if s.get("reference") == cote]
    assert table["dept"] == dept and table["url"].endswith(ark)
    assert table["office"] == office and table["images"] == "yes" and table["indexed"] == "unknown"
    assert office in result["terms"]
    assert all(cote != row.get("reference") for row in guide("1900")["sources"])
    assert not guide("1600")["sources"]


def test_departmental_finding_aids(tmp_path, capsys):
    def sources(*args):
        return cli(tmp_path, capsys, "sources", *args)

    for dept, place in [("69", "Haute-Rivoire"), ("73", "Hauteluce")]:
        rows = sources("--dept", dept)
        assert {"parish", "vital", "property", "succession", "census"} <= {r["kind"] for r in rows}
        result = cli(tmp_path, capsys, "property", "--place", place, "--owner", "Vallombre")
        assert any("cadastre" in s["name"].lower() for s in result["sources"])
        assert any("hypothèques" in s["name"].lower() for s in result["sources"])
        assert all(s["dept"] == dept for s in result["sources"])
    assert all("archives-lyon.fr" in r["url"] for r in sources("--place", "Lyon", "--kind", "vital"))
    assert sources("--place", "Lyon", "--kind", "vital")
    assert not sources("--place", "Hauteluce", "--kind", "succession", "--from", "1820", "--to", "1830")
    assert sources("--place", "Hauteluce", "--kind", "vital", "--from", "1930", "--images", "no")
    assert sources("--dept", "69", "--kind", "census", "--indexed", "yes", "--images", "no")
    assert not sources("--place", "Valfictif", "--kind", "property")


def test_local_property_records(tmp_path, capsys):
    for place, year, reference, images in [
        ("Haute-Rivoire", "1827", "3P112/3", "unknown"),
        ("Haute-Rivoire", "1826", "3P738", "yes"),
        ("Hauteluce", "1732", "C 3000", "yes"),
        ("Hauteluce", "1934", "3P 7442", "yes"),
    ]:
        result = cli(tmp_path, capsys, "property", "--place", place, "--owner", "Vallombre",
                     "--from", year, "--to", year)
        row, = [s for s in result["sources"] if s.get("reference") == reference]
        assert row["images"] == images and "/ark:/" in row["url"]


def test_source_scope_and_access(tmp_path, capsys):
    def lookup(*args):
        return cli(tmp_path, capsys, "sources", *args)

    assert "--dept" in cli(tmp_path, capsys, "sources", "--place", "Montagny", error=True)
    assert lookup("--place", "Lyon", "--kind", "parish", "--images", "yes")
    assert not lookup("--place", "Hauteluce", "--dept", "69", "--kind", "property")
    assert not any(s.get("reference") == "3Q45/650" for s in lookup("--place", "Affoux"))
    assert any(s.get("office") == "Tarare" for s in lookup("--place", "Affoux", "--kind", "succession"))
    assert not any(s.get("office") for s in lookup("--place", "Affoux", "--from", "1970"))
    assert not lookup("--place", "Hauteluce", "--kind", "census", "--to", "1872")


def test_office_period_warning(tmp_path, capsys):
    def guide(*period):
        return cli(tmp_path, capsys, "succession", "--place", "Haute-Rivoire", "--surname", "Vallombre",
                   *period)

    assert not guide("--from", "1960", "--to", "1969")["gaps"]
    for period in [("--from", "1960", "--to", "1975"), ("--from", "1960"), ("--to", "1850")]:
        result = guide(*period)
        assert any("1969" in warning for warning in result["gaps"])
        assert "Saint-Laurent-de-Chamousset" in result["terms"]
    assert "Saint-Laurent-de-Chamousset" not in guide("--from", "1970")["terms"]


def test_savoie_local_returns(tmp_path, capsys):
    def lookup(place, *args):
        return cli(tmp_path, capsys, "coverage", place, *args)

    years = [1876, 1881, 1886, 1891, 1896, 1901, 1906, 1911, 1921, 1926, 1931, 1936, 1946]
    petit = lookup("Petit-Coeur")
    assert petit == lookup("PETIT-CŒUR")
    assert petit["place"] == "Petit-Cœur" and petit["online"] == years
    assert petit["unknown"] == [1954, 1962]
    assert lookup("Petit-Cur")["dept"] is None
    assert cli(tmp_path, capsys, "sources", "--place", "Petit-Coeur", "--kind", "vital")
    assert lookup("Bourget-en-Huile")["online"] == [1872, *years]
    assert lookup("Bourget-en-Huile", "--to", "1872")["online"] == [1872]
    row, = cli(tmp_path, capsys, "sources", "--place", "Bourget-en-Huile", "--kind", "census", "--to", "1872")
    assert row["reference"] == "6M 654" and row["url"].endswith("/d58q3hktm72s")


def test_insee_stored_key_unchanged():
    from engine.adapters.fr import insee

    assert insee.key("CŒUR") == "cur"


def test_chatillon_form_labels(tmp_path, capsys):
    result = cli(tmp_path, capsys, "coverage", "Châtillon", "--dept", "69")
    assert result["place"] == "CHATILLON-D'AZERGUES"
    for kind in ("census", "vital"):
        rows = cli(tmp_path, capsys, "sources", "--place", "Châtillon", "--dept", "69", "--kind", kind)
        assert any("CHATILLON-D%27AZERGUES" in r.get("search_url", "") for r in rows)
        assert all(not r["places"] for r in rows)


def test_decines_collection_jurisdiction(tmp_path, capsys):
    def lookup(kind, *args):
        return cli(tmp_path, capsys, "sources", "--place", "Décines-Charpieu", "--dept", "69",
                   "--kind", kind, *args)

    for kind, field in (("vital", "Geographic"), ("property", "Corporate")):
        rows = lookup(kind)
        assert rows and all(r["dept"] == "69" and r["images"] == "unknown" for r in rows)
        assert f"0-controlledAccess{field}Name=DECINES-CHARPIEU" in rows[0]["search_url"]
        assert not lookup(kind, "--images", "yes")
    assert not lookup("succession")
    result = cli(tmp_path, capsys, "coverage", "Décines-Charpieu", "--dept", "69")
    assert result["online"] == [1896, 1901, 1906] and "Isère" in result["note"]
    assert {r["dept"] for r in lookup("census")} == {"38"}
    unfiltered = cli(tmp_path, capsys, "sources", "--place", "Décines-Charpieu")
    assert {r["dept"] for r in unfiltered if r["kind"] == "vital"} == {"38", "69"}
    assert any(r["kind"] == "succession" and r["dept"] == "38" for r in unfiltered)
