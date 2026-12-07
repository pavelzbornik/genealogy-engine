"""Tests for the offline Mémoire des hommes name-database search (`fr mdh`). All names are synthetic."""
from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.fr import mdh
from engine.core.history import validate_coverage

BLOC_HEADER = ";".join([
    "bloc_etat_civil.liaison_liste_conflit:titre", "bloc_etat_civil.nom", "bloc_etat_civil.prenom",
    "bloc_etat_civil.nom_autre", "bloc_etat_civil.liaison_liste_mention:titre", "bloc_date.date_naissance:anneeDebut", "bloc_date.date_naissance:moisDebut",
    "bloc_date.date_naissance:jourDebut", "bloc_lieu.liaison_liste_lieu_naissance:titre",
    "bloc_lieu.liaison_liste_departement_naissance:titre", "bloc_date.date_deces_1:anneeDebut",
    "bloc_date.date_deces_1:moisDebut", "bloc_date.date_deces_1:jourDebut",
    "bloc_deces.liaison_liste_lieu_deces:titre", "bloc_recrutement.classe",
    "bloc_recrutement.matricule_recrutement", "bloc_recrutement.liaison_liste_recrutement_bureau:titre",
    "bloc_unite.liaison_liste_unite:titre"])
BLOC_ROWS = [
    "Guerre 1914-1918;EXEMPLAR;Jean Marie;;Mort pour la France;1890;3;12;Villeneuve-sur-Test;Rhône (69);1915;5;9;Arras;1910;1234;Lyon;99e RI",
    "Guerre 1914-1918;Exemplâr-Dupré;Paul;;;1895;;;Saint-Fictif;Isère (38);1916;;;Verdun;1915;77;Grenoble;",
    "Guerre 1914-1918;AUTRENOM;Louis;EXEMPLAR;;1880;1;1;Ailleurs;Ain (01);1914;9;1;Marne;1900;5;Bourg;",
    "Guerre 1914-1918;;Sans Nom;;;1890;1;1;Nulle-part;Ain (01);1914;1;1;;1910;;;",
]
FLAT_HEADER = ("nom;prenom;id_conflit_intitule;naissance_jour_mois_annee;id_naissance_lieu_intitule;"
               "id_naissance_departement_intitule;deces_jour_mois_annee;id_deces_lieu_intitule;classe;"
               "recrutement_matricule;id_recrutement_bureau_intitule;id_unite_intitule;lien_ark_fiche")
FLAT_ROWS = [
    "EXEMPLAR;Pierre;Guerre 1939-1945;04/07/1911;Villeneuve-sur-Test;Rhône;10/06/1940;Sedan;1931;88;Lyon;;ark:/1/x",
    "OTHER;Anne;Guerre 1939-1945;;Ailleurs;Ain;;;;;;;",
]


def _write(path: Path, header: str, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("﻿" + "\n".join([header, *rows]) + "\n", encoding="utf-8")


def _done(folder: Path, n: int):
    (folder / f".{n}.done").write_text("url\n2026-12-07\n", encoding="utf-8")


@pytest.fixture
def cache(tmp_path):
    d = tmp_path / "mdh"
    _write(d / "mpf-14-18" / "1.csv", BLOC_HEADER, BLOC_ROWS)
    _write(d / "militaires-39-45" / "1.csv", FLAT_HEADER, FLAT_ROWS)
    for n in range(1, len(mdh.BASES["mpf-14-18"][1]) + 1):
        _done(d / "mpf-14-18", n)
    _done(d / "militaires-39-45", 1)
    return d


def test_partly_downloaded_base_is_not_searched(cache):
    (cache / "mpf-14-18" / ".4.done").unlink()
    res = mdh.search(str(cache), ["exemplar"])
    assert res["searched"] == ["militaires-39-45"] and res["incomplete"] == ["mpf-14-18"]
    assert "mpf-14-18" in mdh.format_search(res)


def test_normalize_name_folds_accents_case_hyphens_and_spaces():
    assert mdh.normalize_name("Exemplâr-Dupré") == "EXEMPLARDUPRE"
    assert mdh.normalize_name(" d'Exemple ") == "DEXEMPLE"
    assert mdh.normalize_name(" - ") == ""


def test_search_reads_both_header_formats(cache):
    res = mdh.search(str(cache), ["exemplar"])
    hits = res["hits"]
    assert [(h["base"], h["surname"], h["given"]) for h in hits] == [
        ("militaires-39-45", "EXEMPLAR", "Pierre"),
        ("mpf-14-18", "EXEMPLAR", "Jean Marie"),
        ("mpf-14-18", "AUTRENOM", "Louis"),   # matched on nom_autre
    ]
    flat, bloc = hits[0], hits[1]
    assert flat["birth_year"] == "1911" and flat["birth_date"] == "04/07/1911" and flat["class"] == "1931"
    assert flat["link"] == "ark:/1/x"
    assert bloc["birth_date"] == "1890-03-12" and bloc["birth_place"] == "Villeneuve-sur-Test"
    assert bloc["death_date"] == "1915-05-09" and bloc["number"] == "1234" and bloc["bureau"] == "Lyon"
    assert bloc["mention"] == "Mort pour la France" and bloc["link"] == ""
    assert res["searched"] == ["militaires-39-45", "mpf-14-18"]


def test_annotation_files_with_fiche_nom_header_are_searched(cache):
    # mpf-14-18 ships "annotation" CSVs with a third header format (fiche_nom;fiche_prenom;...)
    _write(cache / "mpf-14-18" / "3-0-annotation_x.csv",
           "fiche_nom;fiche_prenom;naissance_jour_mois_annee;id_naissance_lieu_intitule;lien_ark_fiche;classe",
           ["EXEMPLAR;Victor;1880-01-18;Villeneuve-sur-Test;ark:/2/y;1900",
            "EXEMPLAR;Victor;1880-01-18;Villeneuve-sur-Test;ark:/2/y;1900"])   # annotation rows repeat a person
    hits = [h for h in mdh.search(str(cache), ["exemplar"])["hits"] if h["given"] == "Victor"]
    assert len(hits) == 1 and hits[0]["birth_year"] == "1880" and hits[0]["link"] == "ark:/2/y"
    assert hits[0]["class"] == "1900"


def test_rows_of_one_person_merge_by_link(cache):
    # the main file and the annotation rows of one fiche share its link, each with part of the fields
    _write(cache / "militaires-39-45" / "2.csv", "fiche_nom;fiche_prenom;naissance_jour_mois_annee;deces_jour_mois_annee;"
           "id_unite_intitule;classe;lien_ark_fiche",
           ["EXEMPLAR;Pierre;04/07/1911;0000-00-00;;1932;ark:/1/x",
            "EXEMPLAR;Pierre;04/07/1911;;5e RI;;ark:/1/x"])
    hits = [h for h in mdh.search(str(cache), ["exemplar"])["hits"] if h["base"] == "militaires-39-45"]
    assert len(hits) == 1
    h = hits[0]
    assert h["death_date"] == "10/06/1940" and h["unit"] == "5e RI" and h["birth_place"] == "Villeneuve-sur-Test"
    assert h["class"] == "1931 | 1932"   # rows that disagree keep both values


def test_empty_normalized_names_never_match_every_row(cache):
    assert mdh.search(str(cache), ["", " - ", "'"])["hits"] == []
    assert mdh.search(str(cache), ["", "OTHER"])["hits"][0]["given"] == "Anne"


def test_hyphenated_surname_matches_folded_form(cache):
    hits = mdh.search(str(cache), ["EXEMPLAR DUPRE"])["hits"]
    assert [h["given"] for h in hits] == ["Paul"]


def test_birthplace_and_year_filters(cache):
    hits = mdh.search(str(cache), ["exemplar"], place="villeneuve sur test")["hits"]
    assert [h["given"] for h in hits] == ["Pierre", "Jean Marie"]
    hits = mdh.search(str(cache), ["exemplar"], born_from=1885, born_to=1900)["hits"]
    assert [h["given"] for h in hits] == ["Jean Marie"]
    # the department name counts as a birthplace too
    assert [h["given"] for h in mdh.search(str(cache), ["exemplar"], place="Ain")["hits"]] == ["Louis"]
    # whole words only: "Ain" is not "Saint-Fictif"
    assert mdh.search(str(cache), ["exemplar dupre"], place="ain")["hits"] == []


def test_search_limits_to_named_bases(cache):
    res = mdh.search(str(cache), ["exemplar"], bases=["militaires-39-45"])
    assert {h["base"] for h in res["hits"]} == {"militaires-39-45"} and res["searched"] == ["militaires-39-45"]


def test_coverage_entries_validate_and_name_each_base(cache):
    res = mdh.search(str(cache), ["exemplar", "dupre"])
    cov = res["coverage"]
    assert [c["collection"] for c in cov] == [mdh.BASES["militaires-39-45"][0], mdh.BASES["mpf-14-18"][0]]
    assert all(c["checked"] == "index" and c["access"] == "script" for c in cov)
    assert "EXEMPLAR" in cov[0]["note"] and "DUPRE" in cov[0]["note"]
    validate_coverage({"outcome": "not_found", "coverage": cov})


def test_format_tsv_has_header_hits_and_coverage(cache):
    out = mdh.format_search(mdh.search(str(cache), ["exemplar"]))
    lines = out.splitlines()
    assert lines[0].split("\t")[:4] == ["base", "surname", "given", "birth_date"]
    assert lines[1].startswith("militaires-39-45\tEXEMPLAR\tPierre\t04/07/1911")
    assert "coverage (for `log add`):" in out


def _zip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_fetch_extracts_zip_csvs_once_and_keeps_bare_csv(tmp_path):
    calls = []
    payloads = {
        "https://a.example/1": _zip({"base/A.csv": FLAT_HEADER + "\n", "__MACOSX/base/._A.csv": "junk",
                                     "base/._B.csv": "junk", "../../evil.csv": FLAT_HEADER + "\n", "base/readme.txt": "x"}),
        "https://a.example/2": (FLAT_HEADER + "\n").encode(),
    }

    def fetch(url, dest):
        calls.append(url)
        Path(dest).write_bytes(payloads[url])

    bases = {"demo": ("Demo base", ["https://a.example/1", "https://a.example/2"])}
    res = mdh.fetch_bases(str(tmp_path), ["demo"], bases=bases, fetch=fetch)
    files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file() and not p.name.startswith("."))
    assert files == ["demo/1-0-A.csv", "demo/1-3-evil.csv", "demo/2.csv"]
    assert res[0]["key"] == "demo" and res[0]["downloaded"] == 2
    mdh.fetch_bases(str(tmp_path), ["demo"], bases=bases, fetch=fetch)
    assert calls == ["https://a.example/1", "https://a.example/2"]   # cached: nothing fetched again


def test_fetch_keeps_zip_members_that_share_a_name(tmp_path):
    payload = _zip({"1914/liste.csv": FLAT_HEADER + "\nA;x\n", "1915/liste.csv": FLAT_HEADER + "\nB;y\n"})
    mdh.fetch_bases(str(tmp_path), ["demo"], bases={"demo": ("Demo", ["u"])},
                    fetch=lambda u, d: Path(d).write_bytes(payload))
    assert sorted(p.name for p in (tmp_path / "demo").glob("*.csv")) == ["1-0-liste.csv", "1-1-liste.csv"]


@pytest.mark.parametrize("payload", [
    b"PK\x03\x04truncated zip",                         # cut off before the central directory
    b"<!DOCTYPE html><html>maintenance</html>",           # an error page served with status 200
    _zip({"x/readme.txt": "no csv"}),                      # a zip without CSV
    _zip({"x/a.csv": "foo;bar\n1;2\n"}),                  # a CSV without a name column
])
def test_fetch_refuses_a_payload_that_is_not_a_name_database(tmp_path, payload):
    with pytest.raises(ValueError, match="not a Mémoire des hommes"):
        mdh.fetch_bases(str(tmp_path), ["demo"], bases={"demo": ("Demo", ["u"])},
                        fetch=lambda u, d: Path(d).write_bytes(payload))
    assert not list((tmp_path / "demo").glob(".*done")) and not list((tmp_path / "demo").glob("*.csv"))
    assert not list((tmp_path / "demo").glob(".*part*"))


def test_copy_checks_content_length():
    out = io.BytesIO()
    assert mdh._copy_checked(io.BytesIO(b"abcd"), out, 4) == 4
    with pytest.raises(OSError, match="3 of 10"):
        mdh._copy_checked(io.BytesIO(b"abc"), io.BytesIO(), 10)
    assert mdh._copy_checked(io.BytesIO(b"abc"), io.BytesIO(), None) == 3


def test_fetch_removes_stale_part_files(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / ".1.part.99999").write_bytes(b"old")
    mdh.fetch_bases(str(tmp_path), ["demo"], bases={"demo": ("Demo", ["u"])},
                    fetch=lambda u, d: Path(d).write_bytes((FLAT_HEADER + "\n").encode()))
    assert not (folder / ".1.part.99999").exists()


def test_unreadable_csv_in_a_finished_base_is_not_claimed_as_searched(cache):
    (cache / "militaires-39-45" / "2.csv").write_text("foo;bar\n", encoding="utf-8")
    res = mdh.search(str(cache), ["exemplar"])
    assert res["searched"] == ["mpf-14-18"] and res["unreadable"] == ["militaires-39-45"]
    assert [c["collection"] for c in res["coverage"]] == [mdh.BASES["mpf-14-18"][0]]


def test_no_usable_surname_gives_no_coverage(cache):
    res = mdh.search(str(cache), ["-", ""])
    assert res["hits"] == [] and res["coverage"] == []


def test_cli_refuses_empty_surnames_unknown_base_and_reversed_years(cache, capsys):
    from engine.__main__ import main
    assert main(["fr", "mdh", "search", "--surname", "-", "--cache", str(cache)]) == 2
    assert "surname" in capsys.readouterr().err
    assert main(["fr", "mdh", "search", "--surname", "x", "--base", "mpf-1418", "--cache", str(cache)]) == 2
    assert "mpf-1418" in capsys.readouterr().err
    assert main(["fr", "mdh", "search", "--surname", "x", "--born-from", "1900", "--born-to", "1890",
                 "--cache", str(cache)]) == 2


def test_cli_fetch_reports_network_error(tmp_path, monkeypatch, capsys):
    import urllib.error
    from engine.__main__ import main

    def fail(url, dest):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(mdh, "_http_fetch", fail)
    assert main(["fr", "mdh", "fetch", "mont-valerien", "--cache", str(tmp_path)]) == 1
    assert "404" in capsys.readouterr().err


def test_cli_fetch_reports_a_chunked_body_cut_off(tmp_path, monkeypatch, capsys):
    import http.client
    from engine.__main__ import main

    def fail(url, dest):
        raise http.client.IncompleteRead(b"abc")

    monkeypatch.setattr(mdh, "_http_fetch", fail)
    assert main(["fr", "mdh", "fetch", "mont-valerien", "--cache", str(tmp_path)]) == 1
    assert "fr mdh fetch stopped" in capsys.readouterr().err


def test_fetch_rejects_unknown_base(tmp_path):
    with pytest.raises(ValueError, match="unknown"):
        mdh.fetch_bases(str(tmp_path), ["nope"], fetch=lambda u, d: None)


def test_catalog_uses_new_host_only():
    for title, urls in mdh.BASES.values():
        assert title and urls
        for u in urls:
            assert u.startswith("https://www.memoiredeshommes.defense.gouv.fr/_recherche-images/download/")


def test_brake_spaces_requests_to_mdh():
    sys.path.insert(0, str(ROOT / "engine" / "adapters" / "common"))
    import brake
    assert brake._site_group("www.memoiredeshommes.defense.gouv.fr")[1][0] >= 3.0


def test_family_surnames_from_main_component(tmp_path):
    from engine.core.scaffold import init_workspace
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Exemplar",
                   root_sex="M", root_birth_year=1890)
    assert mdh.family_surnames(str(ws / "work" / "engine.sqlite")) == ["Exemplar"]


def test_cli_search_prints_tsv(cache, capsys):
    from engine.__main__ import main
    assert main(["fr", "mdh", "search", "--surname", "exemplar", "--cache", str(cache),
                 "--born-from", "1900"]) == 0
    out = capsys.readouterr().out
    assert "\tPierre\t" in out and "Jean Marie" not in out


def test_cli_search_without_cache_says_to_fetch(tmp_path, capsys):
    from engine.__main__ import main
    assert main(["fr", "mdh", "search", "--surname", "exemplar", "--cache", str(tmp_path / "none")]) == 2
    assert "fr mdh fetch" in capsys.readouterr().err


def test_cli_list_shows_catalog(cache, capsys):
    from engine.__main__ import main
    assert main(["fr", "mdh", "list", "--cache", str(cache)]) == 0
    out = capsys.readouterr().out
    assert "Morts pour la France de la Première Guerre mondiale" in out
    assert "mpf-14-18\tcached" in out and "fafl\t-" in out
