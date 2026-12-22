"""English names for the data the cz adapters own (issue #17): data/parishes.json with English keys, while an
unmigrated workspace keeps data/fary.json with its Czech keys and N/O/Z codes."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

PORTAL = {"obec": "Vinice", "portal": "SOA Třeboň", "id_mista": 7, "nazev_portal": "Vinice",
          "skupiny": [{"nadpis": "Parish registers : Roman Catholic Church Hořice",
                       "knihy": [{"cislo": "1", "id": 11, "typ": "book", "roky": ["B 1700-1750", "D 1720-1760"]}]}]}


@pytest.fixture
def fary():
    return importlib.import_module("fary")


def use_file(fary, monkeypatch, path):
    monkeypatch.setattr(fary, "DATA_FILE", str(path))


def test_an_english_workspace_writes_data_parishes_json(fary, tmp_path):
    (tmp_path / "project.json").write_text('{"layout": "english"}', encoding="utf-8")
    assert fary.parishes_file(str(tmp_path)) == str(tmp_path / "data" / "parishes.json")


def test_a_workspace_made_before_the_english_names_keeps_data_fary_json(fary, tmp_path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")   # no data file yet: still the Czech one
    assert fary.parishes_file(str(tmp_path)) == str(tmp_path / "data" / "fary.json")


@pytest.mark.parametrize("layout_json", [None, "{}", '{"layout": "english"}'])
def test_fary_and_coverage_pick_the_same_file_when_both_exist(fary, tmp_path, layout_json):
    from engine.core import coverage
    (tmp_path / "data").mkdir()
    if layout_json is not None:
        (tmp_path / "project.json").write_text(layout_json, encoding="utf-8")
    (tmp_path / "data" / "fary.json").write_text(json.dumps({"Vinice": {"fara": "From fary"}}), encoding="utf-8")
    (tmp_path / "data" / "parishes.json").write_text(json.dumps({"Vinice": {"parish": "From parishes"}}), encoding="utf-8")
    chosen = fary.parishes_file(str(tmp_path))
    expected = "From parishes" if chosen.endswith("parishes.json") else "From fary"
    assert coverage.load_parishes(str(tmp_path))["Vinice"]["parish"] == expected


def test_parse_portal_writes_english_keys_for_parishes_json(fary, monkeypatch, tmp_path):
    use_file(fary, monkeypatch, tmp_path / "data" / "parishes.json")
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert rec == {"parish": "Hořice", "portal": "SOA Třeboň", "place_id": 7, "portal_name": "Vinice",
                   "found_on": "2026-12-05",
                   "books": [{"parish": "Hořice", "number": "1", "kinds": {"B": [1700, 1750], "D": [1720, 1760]},
                              "index": False, "id": 11, "online": True, "note": ""}]}


def test_parse_portal_keeps_the_czech_format_for_fary_json(fary, monkeypatch, tmp_path):
    use_file(fary, monkeypatch, tmp_path / "data" / "fary.json")
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert rec["fara"] == "Hořice" and rec["zjisteno"] == "2026-12-05" and rec["id_mista"] == 7
    assert rec["knihy"][0] == {"fara": "Hořice", "cislo": "1", "druhy": {"N": [1700, 1750], "Z": [1720, 1760]},
                               "rejstrik": False, "id": 11, "online": True, "pozn": ""}


@pytest.mark.parametrize("data_file", ["parishes.json", "fary.json"])
@pytest.mark.parametrize("kind", ["B", "N"])
def test_matching_books_reads_either_format_and_either_code(fary, monkeypatch, tmp_path, data_file, kind):
    use_file(fary, monkeypatch, tmp_path / "data" / data_file)
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert [b["id"] for b in fary.matching_books(rec, 1710, kind)] == [11]
    assert fary.matching_books(rec, 1755, kind) == []


@pytest.mark.parametrize("data_file", ["parishes.json", "fary.json"])
def test_the_book_line_reads_either_format(fary, monkeypatch, tmp_path, data_file):
    use_file(fary, monkeypatch, tmp_path / "data" / data_file)
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    assert fary._line(rec[fary._key("books")][0]).startswith("  Hořice 1: ")


@pytest.mark.parametrize("name,key,layout_json", [("parishes.json", "parish", '{"layout": "english"}'),
                                                  ("fary.json", "fara", "{}")])
def test_coverage_reads_the_workspaces_parish_file(tmp_path, name, key, layout_json):
    from engine.core import coverage
    (tmp_path / "project.json").write_text(layout_json, encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / name).write_text(json.dumps({"Vinice": {key: "Hořice"}}), encoding="utf-8")
    assert coverage.load_parishes(str(tmp_path))["Vinice"]["parish"] == "Hořice"


@pytest.mark.parametrize("layout_json,key", [('{"layout": "english"}', "scans"), ("{}", "snimku")])
def test_volume_scan_counts_follow_the_workspace_layout(tmp_path, layout_json, key):
    from engine.core import ref_data
    from engine.core.storage import read_json
    (tmp_path / "project.json").write_text(layout_json, encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "volumes.json").write_text("{}", encoding="utf-8")
    for n in (1, 2):   # the second write must not switch keys once the lock has made the work folder
        ref_data.upsert_volume_engine(str(tmp_path), f"v{n}", {"svazek": f"Book {n}", "snimku": 120})
    volumes = read_json(str(tmp_path / "data" / "volumes.json"), {})
    assert [sorted(v) for v in volumes.values()] == [sorted(["id", "title", key])] * 2


def write_parishes(fary, monkeypatch, tmp_path, english):
    (tmp_path / "data").mkdir(exist_ok=True)
    monkeypatch.setattr(fary, "DATA_FILE", str(tmp_path / "data" / ("parishes.json" if english else "fary.json")))
    rec = fary.parse_portal(PORTAL, found_on="2026-12-05")
    with open(fary.DATA_FILE, "w", encoding="utf-8") as f:
        json.dump({"Vinice": rec}, f, ensure_ascii=False)


@pytest.mark.parametrize("english", [True, False])
@pytest.mark.parametrize("kind", ["B", "N", "b"])
def test_cli_lists_books_with_either_code_alphabet(fary, monkeypatch, tmp_path, capsys, english, kind):
    write_parishes(fary, monkeypatch, tmp_path, english)
    assert fary.main(["Vinice", "1710", kind]) == 0
    assert "Hořice 1:" in capsys.readouterr().out


def test_cli_save_writes_english_records_into_parishes_json(fary, monkeypatch, tmp_path):
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(fary, "DATA_FILE", str(tmp_path / "data" / "parishes.json"))
    (tmp_path / "portal.json").write_text(json.dumps(PORTAL, ensure_ascii=False), encoding="utf-8")
    assert fary.main(["save", str(tmp_path / "portal.json")]) == 0
    saved = json.loads((tmp_path / "data" / "parishes.json").read_text(encoding="utf-8"))
    assert saved["Vinice"]["parish"] == "Hořice" and "fara" not in saved["Vinice"]


# The same place page as the portal shows it in either interface language (da.fary() output, made-up places).
def bilingual_portal(czech):
    def book(number, kind, codes, years, id_):
        codes = codes.translate(str.maketrans("BMD", "NOZ")) if czech else codes
        return {"cislo": number, "typ": f"[{kind} {codes}]", "roky": [f"{c} {years}" for c in codes], "id": id_, "pozn": ""}
    register = "matrika" if czech else "register"
    registers = "Matriční knihy: " if czech else "Parish registers : "
    not_scanned = ("Nedigitalizované matriční knihy vedené do roku 1949 uložené na matričním úřadu " if czech else
                   "Not digitized parish registers until 1949 stored at the Registry Office in ")
    catholic, brethren, hussite, civil = (
        ("římskokatolická církev", "českobratrská evangelická církev", "církev československá husitská", "civilní matriky")
        if czech else ("Roman Catholic Church", "Evangelical Church of Czech Brethren", "Czechoslovak Hussite Church",
                       "Churchless/Civil Registers"))
    return {"obec": "Vinice", "portal": "SOA Třeboň", "id_mista": 7, "nazev_portal": "Vinice", "skupiny": [
        {"nadpis": f"{registers}{catholic} Hořice", "knihy": [book("1", register, "BMD", "1700-1750", 11),
                                                              book("2", "index", "BMD", "1700-1750", 12)]},
        {"nadpis": f"{not_scanned}Hořice nad Potokem", "knihy": [book("3", register, "B", "1925-1949", None)]},
        {"nadpis": f"{registers}{brethren} Lhota", "knihy": [book("4", register, "M", "1850-1870", 13)]},
        {"nadpis": f"{registers}{hussite} Buková", "knihy": [book("5", register, "D", "1923-1928", 14)]},
        {"nadpis": f"{registers}{civil} Staré Město", "knihy": [book("6", register, "M", "1920-1930", 15)]}]}


@pytest.mark.parametrize("data_file", ["parishes.json", "fary.json"])
def test_the_czech_portal_gives_the_same_record_as_the_english_one(fary, monkeypatch, tmp_path, data_file):
    use_file(fary, monkeypatch, tmp_path / "data" / data_file)
    czech = fary.parse_portal(bilingual_portal(czech=True), found_on="2026-12-05")
    assert czech == fary.parse_portal(bilingual_portal(czech=False), found_on="2026-12-05")
    books = czech[fary._key("books")]
    assert czech[fary._key("parish")] == "Hořice"
    assert [b[fary._key("parish")] for b in books] == ["Hořice", "Hořice", "Hořice", "Lhota (evang.)",
                                                       "Czechoslovak Hussite Church Buková",
                                                       "Churchless/Civil Registers Staré Město"]
    assert [b[fary._key("index")] for b in books] == [False, True, False, False, False, False]
    assert [b["online"] for b in books] == [True, True, False, True, True, True]
    assert [b["id"] for b in fary.matching_books(czech, 1710, "N")] == [11, 12]


@pytest.mark.parametrize("years,warns", [("X 1700-1750", True), ("N 1700-1750", False)])
def test_cli_save_warns_when_no_year_range_was_understood(fary, monkeypatch, tmp_path, capsys, years, warns):
    (tmp_path / "data").mkdir()
    use_file(fary, monkeypatch, tmp_path / "data" / "parishes.json")
    portal = json.loads(json.dumps(PORTAL))
    portal["skupiny"][0]["knihy"][0]["roky"] = [years]
    (tmp_path / "portal.json").write_text(json.dumps(portal, ensure_ascii=False), encoding="utf-8")
    assert fary.main(["save", str(tmp_path / "portal.json")]) == 0
    assert ("no year range" in capsys.readouterr().err) is warns


# --- review round 2 -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("blocked", [False, True])
@pytest.mark.parametrize("layout_json,only", [("{}", "parishes.json"), ('{"layout": "english"}', "fary.json")])
def test_when_only_the_other_parish_file_exists_both_readers_use_it(fary, tmp_path, monkeypatch, layout_json, only, blocked):
    from engine.core import coverage
    (tmp_path / "project.json").write_text(layout_json, encoding="utf-8")
    (tmp_path / "data").mkdir()
    key = "parish" if only == "parishes.json" else "fara"
    (tmp_path / "data" / only).write_text(json.dumps({"Vinice": {key: "Hořice"}}), encoding="utf-8")
    assert coverage.load_parishes(str(tmp_path))["Vinice"]["parish"] == "Hořice"
    if blocked:   # the standalone fallback, without the engine package
        import sys as _sys
        monkeypatch.setitem(_sys.modules, "engine.core.layout", None)
    assert fary.parishes_file(str(tmp_path)) == str(tmp_path / "data" / only)


@pytest.mark.parametrize("setup,expected", [("none", "parishes.json"), ("pracovni", "fary.json"), ("project", "fary.json"),
                                            ("project_english", "parishes.json"), ("fary", "fary.json"),
                                            ("project_broken", "fary.json")])
def test_the_standalone_fallback_picks_the_same_parish_file(fary, tmp_path, monkeypatch, setup, expected):
    import sys as _sys
    if setup == "pracovni":
        (tmp_path / "pracovni").mkdir()
    elif setup.startswith("project"):
        (tmp_path / "project.json").write_text({"project_english": '{"layout": "english"}', "project_broken": "{"}.get(setup, "{}"))
    elif setup == "fary":
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "fary.json").write_text("{}")
    assert fary.parishes_file(str(tmp_path)).endswith(expected)
    monkeypatch.setitem(_sys.modules, "engine.core.layout", None)   # running without the engine package
    assert fary.parishes_file(str(tmp_path)).endswith(expected)


@pytest.mark.parametrize("kind", ["", "BM", "NOZ", "X"])
def test_cli_rejects_anything_but_one_record_type_code(fary, monkeypatch, tmp_path, capsys, kind):
    write_parishes(fary, monkeypatch, tmp_path, True)
    assert fary.main(["Vinice", "1710", kind]) == 2
    assert "B, M, D" in capsys.readouterr().err


def test_volume_scan_counts_in_a_workspace_without_project_json(tmp_path):
    from engine.core import ref_data
    from engine.core.storage import read_json
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "volumes.json").write_text("{}", encoding="utf-8")
    for n in (1, 2):
        ref_data.upsert_volume_engine(str(tmp_path), f"v{n}", {"svazek": f"Book {n}", "snimku": 120})
    assert [sorted(v) for v in read_json(str(tmp_path / "data" / "volumes.json"), {}).values()] == [["id", "scans", "title"]] * 2


def test_the_standalone_marker_list_matches_layout(fary):
    from engine.core import layout
    assert tuple(fary._CZECH_MARKERS) == tuple(layout.CZECH_MARKERS)
