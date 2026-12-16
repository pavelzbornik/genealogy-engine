"""Surname section: data/surnames.json, the `surname` CLI, sync, audit and the two importers.

Everything here is invented: the Fontanel and Rybníček families, their places and figures."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main as cli
from engine.core import surnames as sn
from engine.core.audit import run_audit
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json, write_json_atomic


def _workspace(tmp_path, locale="fr"):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale=locale, root_name="Jean Fontanel",
                   root_sex="M", root_birth_year=1890)
    proj_path = ws / "project.json"
    proj = read_json(str(proj_path), {})
    proj["lineages"] = [
        {"slug": "fontanel", "name": "Fontanel", "forms": ["Fontanel", "Fontanelle"]},
        {"slug": "brunet", "name": "Brunet"},
    ]
    write_json_atomic(str(proj_path), proj)
    return str(ws)


def _file(root):
    return read_json(os.path.join(root, "data", "surnames.json"), {})


STATS = {"provider": "fr-insee", "edition": "2018", "unit": "births", "period": [1891, 2000], "total": 40,
         "by_name": {"FONTANEL": 40}, "regions": {"69": 30}, "pooled": 10, "decades": {"1891": 40}}


# ---- names ----

def test_lookup_names_default_to_upper_case_forms_then_name(tmp_path):
    root = _workspace(tmp_path)
    assert sn.lookup_names(root, "fontanel") == ["FONTANEL", "FONTANELLE"]
    assert sn.lookup_names(root, "brunet") == ["BRUNET"]


def test_set_names_stores_upper_case_and_clear_resets(tmp_path):
    root = _workspace(tmp_path)
    res = sn.set_names(root, "fontanel", ["Fontanel", "fontanell"])
    assert res["changed"] == ["names"]
    assert _file(root) == {"fontanel": {"names": ["FONTANEL", "FONTANELL"]}}
    assert sn.lookup_names(root, "fontanel") == ["FONTANEL", "FONTANELL"]
    sn.set_names(root, "fontanel", [], clear=True)
    assert _file(root) == {}
    assert sn.lookup_names(root, "fontanel") == ["FONTANEL", "FONTANELLE"]


def test_unknown_lineage_is_refused(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown lineage: nope"):
        sn.set_names(root, "nope", ["X"])


def test_dry_run_writes_nothing(tmp_path):
    root = _workspace(tmp_path)
    res = sn.set_names(root, "fontanel", ["X"], dry_run=True)
    assert res["dry_run"] is True
    assert not os.path.exists(os.path.join(root, "data", "surnames.json"))


# ---- origin ----

def test_origin_needs_text_and_a_source(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="source"):
        sn.set_origin(root, "fontanel", "A spring.", [])
    sn.set_origin(root, "fontanel", "From *fontaine*, a spring.", ["A. Author, *Names* (1951)"])
    assert _file(root)["fontanel"]["origin"] == {"text": "From *fontaine*, a spring.",
                                                 "sources": ["A. Author, *Names* (1951)"]}
    sn.set_origin(root, "fontanel", clear=True)
    assert _file(root) == {}


# ---- stats ----

def test_write_stats_adds_date_and_checksum_and_clear_stats_keeps_the_rest(tmp_path):
    root = _workspace(tmp_path)
    sn.set_origin(root, "fontanel", "Text.", ["Src"])
    sn.write_stats(root, {"fontanel": dict(STATS)})
    stats = _file(root)["fontanel"]["stats"]
    assert stats["imported_at"]
    assert stats["checksum"] == sn.stats_checksum(stats)
    sn.clear_stats(root, "fontanel")
    assert _file(root) == {"fontanel": {"origin": {"text": "Text.", "sources": ["Src"]}}}


def test_clear_stats_and_remove_need_an_entry(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="No surname entry"):
        sn.clear_stats(root, "fontanel")
    with pytest.raises(ValueError, match="No surname entry"):
        sn.remove_entry(root, "fontanel")


def test_remove_drops_an_orphan_entry(tmp_path):
    root = _workspace(tmp_path)
    write_json_atomic(os.path.join(root, "data", "surnames.json"), {"gone": {"names": ["GONE"]}})
    sn.remove_entry(root, "gone")
    assert _file(root) == {}


def test_show_lists_every_lineage(tmp_path):
    root = _workspace(tmp_path)
    sn.write_stats(root, {"fontanel": dict(STATS)})
    rows = sn.show(root)
    assert rows == [
        {"line": "fontanel", "names": ["FONTANEL", "FONTANELLE"], "provider": "fr-insee", "total": 40, "origin": False},
        {"line": "brunet", "names": ["BRUNET"], "provider": None, "total": None, "origin": False},
    ]
    assert sn.show(root, "fontanel")["stats"]["total"] == 40


# ---- sync and audit ----

def test_sync_fills_the_surnames_table(tmp_path):
    root = _workspace(tmp_path)
    sn.set_origin(root, "fontanel", "Text.", ["Src"])
    con = sqlite3.connect(default_db_path(root))
    rows = con.execute("SELECT line_slug, data_json, source_file FROM surnames").fetchall()
    con.close()
    assert [(s, json.loads(d), f) for s, d, f in rows] == [
        ("fontanel", {"origin": {"text": "Text.", "sources": ["Src"]}}, "data/surnames.json")]


def _audit_codes(root, section):
    sync_db(root)
    con = connect_db(default_db_path(root))
    try:
        return {f["code"] for f in run_audit(con, root, sections=[section])["findings"]}
    finally:
        con.close()


def test_audit_reports_unknown_lineage_and_hand_edited_stats(tmp_path):
    root = _workspace(tmp_path)
    sn.write_stats(root, {"fontanel": dict(STATS)})
    assert "surname_stats_edited" not in _audit_codes(root, "references")
    data = _file(root)
    data["fontanel"]["stats"]["total"] = 41
    data["gone"] = {"names": ["GONE"]}
    write_json_atomic(os.path.join(root, "data", "surnames.json"), data)
    assert "surname_stats_edited" in _audit_codes(root, "references")
    assert "surname_unknown_lineage" in _audit_codes(root, "content")


# ---- CLI ----

def _cli(root, *args):
    return cli(["--root", root, "surname", *args])


def test_cli_commands(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert _cli(root, "names", "fontanel", "Fontanel", "--dry-run") == 0
    assert not os.path.exists(os.path.join(root, "data", "surnames.json"))
    assert _cli(root, "names", "fontanel", "Fontanel") == 0
    assert _cli(root, "origin", "fontanel", "--text", "T.", "--source", "S1", "--source", "S2") == 0
    assert _file(root)["fontanel"] == {"names": ["FONTANEL"], "origin": {"text": "T.", "sources": ["S1", "S2"]}}
    assert _cli(root, "origin", "fontanel", "--clear") == 0
    assert _cli(root, "names", "fontanel", "--clear") == 0
    assert _file(root) == {}
    sn.write_stats(root, {"fontanel": dict(STATS)})
    assert _cli(root, "clear-stats", "fontanel", "--dry-run") == 0
    assert "stats" in _file(root)["fontanel"]
    assert _cli(root, "clear-stats", "fontanel") == 0
    assert _file(root) == {}
    sn.set_names(root, "fontanel", ["X"])
    assert _cli(root, "remove", "fontanel") == 0
    assert _file(root) == {}
    capsys.readouterr()
    assert _cli(root, "show") == 0
    assert '"line": "brunet"' in capsys.readouterr().out
    assert _cli(root, "remove", "fontanel") == 2
    assert "No surname entry" in capsys.readouterr().err


def test_cli_origin_without_text_or_clear_fails(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert _cli(root, "origin", "fontanel") == 2
    assert "--text" in capsys.readouterr().err


def test_cli_help_lists_the_commands(capsys):
    with pytest.raises(SystemExit):
        cli(["surname", "--help"])
    out = capsys.readouterr().out
    for command in ("show", "names", "origin", "import", "clear-stats", "remove"):
        assert command in out


# ---- fr-insee ----

_DECADES = "\t".join(f"_{y}_{y + 9}" for y in range(1891, 2000, 10))


def _insee_files(tmp_path):
    dep = tmp_path / "dep.txt"
    nat = tmp_path / "nat.txt"
    dep_rows = [
        "NOM\tDEP\t" + _DECADES,
        "FONTANEL\t69\t" + "\t".join(["10"] * 11),     # 110
        "FONTANEL\t2A\t" + "\t".join(["3"] * 11),      # 33
        "FONTANEL\tXX\t" + "\t".join(["1"] * 11),      # 11 pooled
        "FONTANELLE\t42\t" + "\t".join(["4"] * 11),    # 44
        "FONTANELLE\tXX\t" + "\t".join(["0"] * 11),
    ]
    nat_rows = [
        "NOM\t" + _DECADES,
        "FONTANEL\t" + "\t".join(["14"] * 11),          # 154
        "FONTANELLE\t" + "\t".join(["4"] * 11),         # 44
        "FONTANELLI\t" + "\t".join(["3"] * 11),         # 33, no départemental row: all pooled
        "BRUNÉ\t" + "\t".join(["0"] * 10 + ["5"]),
    ]
    dep.write_bytes("\r\n".join(dep_rows).encode("latin-1") + b"\r\n")
    nat.write_bytes("\n".join(nat_rows).encode("latin-1") + b"\n")
    return str(dep), str(nat)


def test_fr_insee_sums_names_pools_xx_and_national_only(tmp_path):
    from engine.adapters.fr.insee_noms import compute_fr
    dep, nat = _insee_files(tmp_path)
    stats = compute_fr(dep, nat, ["FONTANEL", "FONTANELLE", "FONTANELLI", "FONTANELLU"])
    assert stats["provider"] == "fr-insee" and stats["unit"] == "births" and stats["period"] == [1891, 2000]
    assert stats["by_name"] == {"FONTANEL": 154, "FONTANELLE": 44, "FONTANELLI": 33, "FONTANELLU": 0}
    assert stats["total"] == 231
    assert stats["regions"] == {"69": 110, "42": 44, "2A": 33}
    assert stats["pooled"] == 11 + 33
    assert stats["decades"]["1891"] == 21 and stats["decades"]["1991"] == 21
    assert list(stats["decades"]) == [str(y) for y in range(1891, 2000, 10)]


def test_fr_insee_rare_name_and_accents(tmp_path):
    from engine.adapters.fr.insee_noms import compute_fr
    dep, nat = _insee_files(tmp_path)
    rare = compute_fr(dep, nat, ["ZZZ"])
    assert rare["total"] == 0 and rare["regions"] == {} and rare["decades"] == {} and rare["pooled"] == 0
    assert compute_fr(dep, nat, ["Bruné"])["total"] == 5


def test_fr_insee_repeated_name_counts_once(tmp_path):
    from engine.adapters.fr.insee_noms import compute_fr
    dep, nat = _insee_files(tmp_path)
    stats = compute_fr(dep, nat, ["Fontanel", "FONTANEL"])
    assert stats["by_name"] == {"Fontanel": 154} and stats["total"] == 154


def test_fr_insee_provider_reads_each_file_once(tmp_path, monkeypatch):
    from engine.adapters.fr import insee_noms
    dep, nat = _insee_files(tmp_path)
    expected_b = insee_noms.compute_fr(dep, nat, ["FONTANELLE", "FONTANEL"])
    reads = []
    real = insee_noms._rows
    monkeypatch.setattr(insee_noms, "_rows", lambda path, wanted: (reads.append(path), real(path, wanted))[1])
    out = insee_noms.provider(dep, nat)({"a": ["FONTANEL"], "b": ["FONTANELLE", "FONTANEL"], "c": ["ZZZ"]})
    assert sorted(reads) == sorted([dep, nat])
    assert out["a"]["total"] == 154 and out["b"]["total"] == 198 and out["c"]["total"] == 0
    assert out["b"] == expected_b

def test_cli_import_fr_insee(tmp_path, capsys):
    root = _workspace(tmp_path)
    dep, nat = _insee_files(tmp_path)
    assert _cli(root, "import", "fr-insee", "--dep", dep, "--nat", nat, "--line", "fontanel", "--dry-run") == 0
    assert not os.path.exists(os.path.join(root, "data", "surnames.json"))
    assert _cli(root, "import", "fr-insee", "--dep", dep, "--nat", nat) == 0
    out = capsys.readouterr().out
    assert "fontanel: FONTANEL 154, FONTANELLE 44; total 198" in out
    data = _file(root)
    assert data["fontanel"]["stats"]["total"] == 198
    assert data["brunet"]["stats"]["total"] == 0
    assert "surname_stats_edited" not in _audit_codes(root, "references")


# ---- cz-mvcr ----

ORP_MAP = {"3101": "19", "3122": "19", "3201": "27", "3202": "28"}


def _obec_sheets():
    header = ["PŘÍJMENÍ", 3101.0, 3122.0, 14.0, 3201.0, 3202.0, 0.0, 3000.0]
    return [
        [header, ["RYBNÍČEK", 2.0, 3.0, 5.0, 7.0, 0.0, 1.0, 13.0], ["NOVOTNÝ", 9.0, 9.0, 18.0, 9.0, 9.0, 0.0, 36.0]],
        [header, ["RYBNÍČKOVÁ", 1.0, 0.0, 1.0, 4.0, 2.0, 0.0, 7.0]],
    ]


def _dnar_sheets():
    header = ["PŘÍJMENÍ", 0.0, 1899.0, 1900.0, 1955.0, 2017.0, 3000.0]
    return [
        [header, ["RYBNÍČEK", 1.0, 1.0, 0.0, 10.0, 1.0, 13.0]],
        [header, ["RYBNÍČKOVÁ", 0.0, 0.0, 2.0, 5.0, 0.0, 7.0]],
    ]


def test_cz_mvcr_sums_prague_pools_column_zero_and_folds_early_births():
    from engine.adapters.cz.mvcr_names import compute_cz
    out = compute_cz(_obec_sheets(), _dnar_sheets(),
                     {"rybnicek": ["RYBNÍČEK", "Rybníčková"], "nobody": ["ZZZ"]}, ORP_MAP)
    stats = out["rybnicek"]
    assert stats["provider"] == "cz-mvcr" and stats["unit"] == "residents" and stats["period"] == [2017, 2017]
    assert stats["by_name"] == {"RYBNÍČEK": 13, "RYBNÍČKOVÁ": 7}
    assert stats["total"] == 20
    assert stats["regions"] == {"27": 11, "19": 6, "28": 2}
    assert stats["pooled"] == 1
    assert stats["decades"] == {"1890": 2, "1900": 2, "1950": 15, "2010": 1} | {
        str(d): 0 for d in range(1910, 2010, 10) if d != 1950}
    assert list(stats["decades"]) == [str(d) for d in range(1890, 2020, 10)]
    rare = out["nobody"]
    assert rare["total"] == 0 and rare["regions"] == {} and rare["decades"] == {} and rare["by_name"] == {"ZZZ": 0}


def test_cz_mvcr_without_xlrd_says_how_to_run(monkeypatch, tmp_path):
    import builtins

    from engine.adapters.cz import mvcr_names
    real_import = builtins.__import__

    def no_xlrd(name, *args, **kwargs):
        if name == "xlrd":
            raise ImportError("no xlrd")
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", no_xlrd)
    for p in ("o.xls", "d.xls"):
        (tmp_path / p).write_bytes(b"")
    with pytest.raises(ValueError, match="run with: uv run --with xlrd"):
        mvcr_names.provider(str(tmp_path / "o.xls"), str(tmp_path / "d.xls"))


def test_import_stats_hands_every_lineage_to_the_provider_once(tmp_path):
    root = _workspace(tmp_path)
    calls = []

    def compute(names_by_line):
        calls.append(names_by_line)
        return {line: dict(STATS, by_name={n: 1 for n in names}) for line, names in names_by_line.items()}
    res = sn.import_stats(root, compute)
    assert calls == [{"fontanel": ["FONTANEL", "FONTANELLE"], "brunet": ["BRUNET"]}]
    assert res["summary"][0] == "fontanel: FONTANEL 1, FONTANELLE 1; total 40"


def test_cz_mvcr_repeated_name_counts_once():
    from engine.adapters.cz.mvcr_names import compute_cz
    out = compute_cz(_obec_sheets(), _dnar_sheets(), {"rybnicek": ["Rybníček", "RYBNÍČEK"]}, ORP_MAP)
    assert out["rybnicek"]["total"] == 13 and out["rybnicek"]["by_name"] == {"RYBNÍČEK": 13}


# ---- batch ----

def test_surname_edits_run_in_a_batch(tmp_path):
    from engine.core.batch import check_manifest, run_manifest
    root = _workspace(tmp_path)
    sn.write_stats(root, {"brunet": dict(STATS, by_name={"BRUNET": 40})})
    steps = [
        {"op": "surname names", "line": "fontanel", "names": ["Fontanel", "Fontanell"]},
        {"op": "surname origin", "line": "fontanel", "text": "From *fontana*.", "sources": ["Dauzat 1951"]},
        {"op": "surname clear-stats", "line": "brunet"},
    ]
    result = run_manifest(root, steps)
    assert result["ok"], result
    assert _file(root) == {"fontanel": {"names": ["FONTANEL", "FONTANELL"],
                                        "origin": {"text": "From *fontana*.", "sources": ["Dauzat 1951"]}}}
    result = run_manifest(root, [{"op": "surname origin", "line": "fontanel", "clear": True},
                                 {"op": "surname names", "line": "fontanel", "clear": True}])
    assert result["ok"], result
    assert _file(root) == {}
    sn.set_names(root, "brunet", ["Brunet"])
    assert run_manifest(root, [{"op": "surname remove", "line": "brunet"}])["ok"]
    assert _file(root) == {}
    from engine.core.batch import ManifestError
    for bad, message in (({"line": "brunet", "clear": "yes"}, "clear must be a boolean"),
                         ({"line": "brunet", "text": "x", "sources": "Dauzat"}, "sources must be a list"),
                         ({"line": ""}, "nonempty line")):
        with pytest.raises(ManifestError, match=message):
            check_manifest(root, [dict(bad, op="surname origin")])


def test_surname_batch_matches_cli(tmp_path):
    from engine.core.batch import run_manifest

    root = _workspace(tmp_path)
    other = _workspace(tmp_path / "interactive")
    dep, nat = _insee_files(Path(root))
    steps = [
        {"op": "surname names", "line": "fontanel", "names": ["Fontanelle"]},
        {"op": "surname origin", "line": "fontanel", "text": "A spring.", "sources": ["Book", "Index"]},
        {"op": "surname import fr-insee", "dep": "dep.txt", "nat": "nat.txt", "lines": ["fontanel"]},
    ]
    preview = run_manifest(root, steps, dry_run=True)
    assert preview["ok"] and preview["steps"][2]["result"]["summary"] == ["fontanel: FONTANELLE 44; total 44"]
    assert not Path(root, sn.FILE).exists()
    assert run_manifest(root, steps)["ok"]
    assert _cli(other, "names", "fontanel", "Fontanelle") == 0
    assert _cli(other, "origin", "fontanel", "--text", "A spring.", "--source", "Book", "--source", "Index") == 0
    assert _cli(other, "import", "fr-insee", "--dep", dep, "--nat", nat, "--line", "fontanel") == 0
    assert _file(root) == _file(other)
    for action in ("names", "origin", "clear-stats"):
        step = {"op": "surname " + action, "line": "fontanel"}
        if action != "clear-stats":
            step["clear"] = True
        assert run_manifest(root, [step])["ok"]
        flags = ["--clear"] if step.get("clear") else []
        assert _cli(other, action, "fontanel", *flags) == 0
        assert _file(root) == _file(other)
    assert run_manifest(root, [steps[0], {"op": "surname remove", "line": "fontanel"}])["ok"]
    assert _file(root) == {}


def test_surname_batch_czech_import(tmp_path, monkeypatch):
    from engine.adapters.cz import mvcr_names
    from engine.core.batch import run_manifest

    root = _workspace(tmp_path)

    def provider(obec, dnar):
        assert (obec, dnar) == (os.path.join(root, "o.xls"), os.path.join(root, "d.xls"))
        return lambda names: mvcr_names.compute_cz(_obec_sheets(), _dnar_sheets(), names, ORP_MAP)

    monkeypatch.setattr(mvcr_names, "provider", provider)
    result = run_manifest(root, [
        {"op": "surname names", "line": "fontanel", "names": ["Rybníček"]},
        {"op": "surname import cz-mvcr", "obec": "o.xls", "dnar": "d.xls"},
    ])
    assert result["ok"], result
    assert _file(root)["fontanel"]["stats"]["total"] == 13
    assert _file(root)["brunet"]["stats"]["total"] == 0


@pytest.mark.parametrize("bad, error", [
    ({"op": "surname origin", "line": "fontanel", "text": "A spring."}, "source"),
    ({"op": "surname clear-stats", "line": "fontanel"}, "No figures"),
    ({"op": "surname import fr-insee", "dep": "missing.txt", "nat": "missing.txt"}, "missing.txt"),
])
def test_failed_surname_rehearsal_preserves_entry(tmp_path, bad, error):
    from engine.core.batch import run_manifest

    root = _workspace(tmp_path)
    sn.set_names(root, "fontanel", ["Fontanel"])
    before = Path(root, sn.FILE).read_bytes()
    result = run_manifest(root, [{"op": "surname names", "line": "fontanel", "names": ["New"]}, bad])
    assert not result["ok"] and error in result["steps"][1]["error"]
    assert Path(root, sn.FILE).read_bytes() == before


def _book(path, gloss="u vody"):
    from engine.adapters.cz import kotik
    pages = [[] for _ in range(299)]
    pages[139] = [f"Modrik ({gloss}); unrelated."]
    pages[189] = ["Modřík 135.", "Modřík 137.", "Lístek 138."]
    kotik.build(path, pages, {135: ["Modřík (u řeky); unrelated."], 138: ["Lístek, další."]})


def test_book_refresh(tmp_path):
    root, book = _workspace(tmp_path), tmp_path / "dict.sqlite"
    _book(book)
    sn.set_names(root, "fontanel", ["MODRIK", "MODŘÍK"])
    sn.write_stats(root, {"fontanel": STATS})
    args = ["--root", root, "surname", "import", "kotik", "--line", "fontanel", "--book", str(book)]
    assert cli(args + ["--dry-run"]) == 0
    assert "book" not in sn.show(root, "fontanel")
    assert cli(args) == 0
    entry = sn.show(root, "fontanel")
    rows = entry["book"]["matches"]
    assert len(rows) == 2 and rows[1]["status"] == "index_only"
    assert set(rows[0]["excerpts"]) == {"Modrik (u vody)", "Modřík (u řeky)"}
    assert "scan" not in str(rows) and "unrelated" not in str(rows)
    assert cli(args) == 0 and entry == sn.show(root, "fontanel")
    sn.set_origin(root, "fontanel", "Reviewed.", ["Book"], meaning="By water", status="reviewed")
    old = sn.show(root, "fontanel")
    _book(book, "u lesa")
    assert cli(args) == 0
    changed = sn.show(root, "fontanel")
    assert changed["book"]["review_needed"] and changed["origin"] == old["origin"]
    assert cli(args) == 0 and sn.show(root, "fontanel") == changed
    book.unlink()
    assert cli(args) == 2 and sn.show(root, "fontanel") == changed
    sn.set_names(root, "fontanel", ["New"])
    after = sn.show(root, "fontanel")
    assert "book" not in after and after["stats"] == entry["stats"] and after["origin"] == old["origin"]
    assert cli(args) == 2
    assert sn.show(root, "fontanel")["book"]["unavailable"]


def test_book_batch(tmp_path):
    from engine.core.batch import run_manifest
    root, book = _workspace(tmp_path), tmp_path / "book.sqlite"
    _book(book)
    sn.set_names(root, "fontanel", ["Lístek"])
    steps = [{"op": "surname import kotik", "book": str(book), "lines": ["fontanel", "brunet"]},
             {"op": "surname origin", "line": "fontanel", "text": "From a tree.", "sources": ["Book"],
              "meaning": "Leaf", "category": "Plants", "status": "possible"}]
    result = run_manifest(root, steps)
    assert result["ok"], result
    assert sn.show(root, "brunet")["book"]["matches"] == []
    assert sn.show(root, "fontanel")["book"]["matches"][0]["status"] == "passage"
    assert run_manifest(root, [{"op": "surname clear-book", "line": "fontanel"}])["ok"]
    assert sn.show(root, "fontanel")["origin"]["meaning"] == "Leaf"
    assert "book" not in sn.show(root, "fontanel")
    with pytest.raises(ValueError):
        sn.set_origin(root, "brunet", "Test", [], meaning="Thing", status="reviewed")


def test_book_excerpts_keep_context_and_skip_truncated_copy(tmp_path):
    from engine.adapters.cz import kotik
    path = tmp_path / "book.sqlite"
    pages = [[] for _ in range(299)]
    pages[139] = ["Třešnovský (Třešnov.i; Lísek, Lísteček; Černík, černý."]
    pages[189] = ["Třešnovský 135.", "Lísteček 135."]
    kotik.build(path, pages, {135: ["Třešnovský (Třešnov); Lísek, Listecek;"]})
    rows = kotik.card_matches(path, ["Třešnovský", "Lísteček"])
    assert rows[0]["excerpts"] == ["Třešnovský (Třešnov)"]
    assert rows[1]["excerpts"] == ["Lísek, Lísteček"]


def test_preserve_editorial_fields_on_wording_edit(tmp_path):
    root = _workspace(tmp_path)
    sn.set_origin(root, "brunet", "A.", ["Source"], meaning="Brown", category="Colour", status="reviewed")
    sn.set_origin(root, "brunet", "B.", ["Source"])
    assert sn.show(root, "brunet")["origin"] == {
        "meaning": "Brown", "category": "Colour", "status": "reviewed", "text": "B.", "sources": ["Source"]}
    sn.set_origin(root, "brunet", "B.", ["Source"], category="Description")
    assert sn.show(root, "brunet")["origin"]["status"] == "reviewed"


def test_unreadable_copy_is_not_used_as_excerpt(tmp_path):
    from engine.adapters.cz import kotik
    path = tmp_path / "book.sqlite"
    pages = [[] for _ in range(299)]
    pages[139] = ["Třešnovský (unreadable; other words"]
    pages[189] = ["Třešnovský 135."]
    kotik.build(path, pages, {})
    assert kotik.card_matches(path, ["Třešnovský"])[0]["excerpts"] == []
