"""Tests for the scanned rubrica reader (`it rubrica`)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.it import rubrica

# Text layers in the shape of an Ivrea volume: a cover, a main run, a second run, unlabelled pages.
LABELS = ["*1*01*(-+-)*", "*2*00*(-A-)*", "*2*01*(-A-B-)*", "*3*00*", "*3*01*(-B-)*", "*4*00*(-G-)*", "*4*01*",
          "*5*00*(-I-J-)*", "*5*01*(-S-T-)*", "*6*00*(-T-U-)*", "*6*01*(-Z-)*", "*7*00*", "*7*01*(-+-)*",
          "*8*00*(-A-)*", "*8*01*(-S-T-)*", "*9*00*(-Z-)*", ""]


def test_parse_label():
    assert rubrica.parse_label("*16*00*(-T-)*") == ["T"]
    assert rubrica.parse_label("*42*00*(-S-T-)*") == ["S", "T"]
    assert rubrica.parse_label("*1*01*(-+-)*") == ["+"]
    assert rubrica.parse_label("*4*02*") == []
    assert rubrica.parse_label("") == []


def test_letter_pages_finds_labelled_pages_in_each_run():
    hits = rubrica.letter_pages(LABELS, "t")
    assert [(h["page"], h["run"], h["inferred"]) for h in hits] == [(9, 1, False), (10, 1, False), (15, 2, False)]


def test_unlabelled_page_takes_letters_between_its_neighbours():
    assert [(h["page"], h["inferred"]) for h in rubrica.letter_pages(LABELS, "B")] == [
        (3, False), (4, True), (5, False)]
    # between G and I-J lies H, which has no labelled page
    assert [(h["page"], h["inferred"]) for h in rubrica.letter_pages(LABELS, "H")] == [(7, True)]
    # after the last letter of a run, before the next run's cover
    assert [h["page"] for h in rubrica.letter_pages(LABELS, "Z")] == [11, 12, 16, 17]


def test_repeated_letter_pair_stays_in_one_run_and_restart_without_cover_starts_one():
    labels = ["*1*00*(-+-)*", "*1*01*(-E-F-)*", "*2*00*", "*2*01*(-E-F-)*", "*3*00*(-Z-)*", "*3*01*(-A-)*"]
    assert [(h["page"], h["run"]) for h in rubrica.letter_pages(labels, "E")] == [(2, 1), (3, 1), (4, 1)]
    assert [(h["page"], h["run"]) for h in rubrica.letter_pages(labels, "A")] == [(6, 2)]
    assert rubrica.count_runs(labels) == 2
    assert rubrica.count_runs(LABELS) == 2


def test_multi_letter_tokens_are_ignored():
    assert rubrica.parse_label("*5*00*(-A-bis-)*") == ["A"]
    labels = ["*1*00*(-A-bis-)*", "*1*01*", "*2*00*(-C-)*"]
    assert [h["page"] for h in rubrica.letter_pages(labels, "B")] == [2]


def test_page_images_are_named_by_volume_and_zoom():
    assert rubrica.image_dir("/x/out", "https://h/upload/Distretto_Ivrea_1890_Rubrica.pdf", 2.0) == \
        str(Path("/x/out") / "Distretto_Ivrea_1890_Rubrica" / "z2")
    assert rubrica.image_dir("/x/out", "/c/abc.pdf", 1.5) == str(Path("/x/out") / "abc" / "z1.5")


def test_cached_file_that_is_not_a_pdf_is_refused_and_removed(tmp_path, monkeypatch):
    from engine.adapters.it import inventory
    bad = tmp_path / "cached.pdf"
    bad.write_bytes(b"<html>not found</html>")
    monkeypatch.setattr(inventory, "fetch_document", lambda url: str(bad))
    with pytest.raises(ValueError, match="not a PDF"):
        rubrica.find("https://h/upload/Distretto_Ivrea_1890_Rubrica.pdf", "T")
    assert not bad.exists()


def test_letter_must_be_a_single_letter():
    with pytest.raises(ValueError):
        rubrica.letter_pages(LABELS, "TA")


@pytest.fixture
def no_catalogue_requests(monkeypatch):
    from engine.adapters.it import inventory
    calls = []

    def fetch(url):
        calls.append(url)
        pytest.fail("year resolution must not request HTML or PDFs")

    monkeypatch.setattr(inventory, "fetch_document", fetch)
    return calls


def test_url_for_class_year(no_catalogue_requests):
    assert rubrica.source_url("1848") == (
        "https://archiviodistatotorino.beniculturali.it/upload/"
        "Distretto%20militare%20di%20Ivrea%20-%20Rubrica%20classe%201848.pdf")
    assert rubrica.source_url("1890") == (
        "https://archiviodistatotorino.beniculturali.it/upload/Distretto_Ivrea_1890_Rubrica.pdf")
    assert no_catalogue_requests == []


def test_explicit_sources_and_invalid_year_do_not_fetch_catalogue(no_catalogue_requests):
    assert rubrica.source_url("https://example.org/x.pdf") == "https://example.org/x.pdf"
    assert rubrica.source_url("/tmp/local.pdf") == "/tmp/local.pdf"
    with pytest.raises(ValueError, match="1846"):
        rubrica.source_url("1830")
    assert no_catalogue_requests == []


def test_other_supported_years_preserve_legacy_template_without_a_cutoff(no_catalogue_requests):
    assert rubrica.source_url("1849").endswith("/Distretto_Ivrea_1849_Rubrica.pdf")
    assert rubrica.source_url("1926").endswith("/Distretto_Ivrea_1926_Rubrica.pdf")


@pytest.mark.parametrize("year", [1848, 1851, 1856, 1860])
def test_individually_verified_pdf_links(no_catalogue_requests, year):
    assert rubrica.source_url(str(year)) == (
        "https://archiviodistatotorino.beniculturali.it/upload/"
        f"Distretto%20militare%20di%20Ivrea%20-%20Rubrica%20classe%20{year}.pdf")


@pytest.mark.parametrize("year,catalogue", [("1851", "inventari/?id=4908"), ("1849", "inventari/")])
def test_download_failure_gives_manual_catalogue_path(monkeypatch, year, catalogue):
    import urllib.error
    from engine.adapters.it import inventory
    calls = []

    def fail(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(inventory, "fetch_document", fail)
    with pytest.raises(RuntimeError, match="404") as error:
        rubrica.find(year, "T")
    assert catalogue in str(error.value)
    assert "explicit PDF URL or a downloaded local path" in str(error.value)
    assert calls == [rubrica.source_url(year)]


@pytest.mark.parametrize("labels,status,label_status", [
    (["", "", ""], "manual_review", "unavailable"),
    (["*(-+-)*", "", ""], "manual_review", "unavailable"),
    (["*(-A-)*", "", "*(-C-)*"], "manual_review", "partial"),
    (["*(-A-)*", "*(-C-)*"], "no_label_match", "available"),
    (["*(-T-)*", "*(-U-)*"], "candidates", "available"),
    (["*(-T-)*", "", "*(-U-)*"], "candidates", "partial"),
])
def test_find_distinguishes_unavailable_labels_from_empty_label_search(
        tmp_path, monkeypatch, labels, status, label_status):
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(rubrica, "page_labels", lambda path: labels)
    monkeypatch.setattr(rubrica, "render_pages", lambda *a, **k: pytest.fail("must not bulk render"))
    result = rubrica.find(str(pdf), "T", render=False)
    assert result["status"] == status
    assert result["label_status"] == label_status
    assert result["warnings"]
    assert "PDF page" in result["manual_guidance"]
    assert "This tool does not read names" in result["manual_guidance"]
    assert "following PDF page" in result["manual_guidance"]
    if status == "manual_review":
        assert result["pages"] == []
        assert "start at PDF page 1" in result["manual_guidance"]


def test_cli_warns_when_no_labels_are_available(tmp_path, monkeypatch, capsys):
    from engine.__main__ import main
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(rubrica, "page_labels", lambda path: ["", ""])
    assert main(["it", "rubrica", str(pdf), "--letter", "T", "--no-render"]) == 0
    out = capsys.readouterr().out
    assert "manual_review" in out and "unavailable" in out
    assert "start at PDF page 1" in out


def test_unlabelled_pdf_is_not_rendered_in_full_by_default(tmp_path, monkeypatch):
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(rubrica, "page_labels", lambda path: ["", ""])
    monkeypatch.setattr(rubrica, "render_pages", lambda *a, **k: pytest.fail("must not bulk render"))
    result = rubrica.find(str(pdf), "T")
    assert result["images"] == [] and result["status"] == "manual_review"


def test_cli_lists_and_renders_pages(monkeypatch, tmp_path, capsys):
    from engine.__main__ import main
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(rubrica, "page_labels", lambda path: LABELS)
    rendered = []

    def fake_render(path, pages, out_dir, zoom=2.0):
        rendered.append((pages, out_dir, zoom))
        return [str(Path(out_dir) / f"p{p:04d}.png") for p in pages]

    monkeypatch.setattr(rubrica, "render_pages", fake_render)
    assert main(["it", "rubrica", str(pdf), "--letter", " t", "--out", str(tmp_path / "png"), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [h["page"] for h in out["pages"]] == [9, 10, 15] and out["letter"] == "T"
    assert out["images"][0].endswith("p0009.png")
    assert rendered == [([9, 10, 15], str(tmp_path / "png" / "r" / "z2"), 2.0)]


def test_cli_reports_download_errors(monkeypatch, capsys):
    import urllib.error
    from engine.__main__ import main
    from engine.adapters.it import inventory

    def fail(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(inventory, "fetch_document", fail)
    assert main(["it", "rubrica", "1890", "--letter", "T"]) == 1
    assert "404" in capsys.readouterr().err


def test_render_pages_writes_png(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    for label in ("*1*00*(-A-)*", "*1*01*(-B-)*"):
        doc.new_page(width=200, height=200).insert_text((20, 20), label)
    path = tmp_path / "r.pdf"
    doc.save(str(path))
    assert rubrica.page_labels(str(path)) == ["*1*00*(-A-)*", "*1*01*(-B-)*"]
    files = rubrica.render_pages(str(path), [2], str(tmp_path / "out"), zoom=1.0)
    assert [Path(f).name for f in files] == ["p0002.png"]
    assert Path(files[0]).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_brake_spaces_requests_to_as_torino():
    sys.path.insert(0, str(ROOT / "engine" / "adapters" / "common"))
    import brake
    for host in ("archiviodistatotorino.beniculturali.it", "archiviodistatotorino.cultura.gov.it"):
        assert brake._site_group(host)[1][0] >= 3.0


def test_bad_letter_is_refused_before_any_download(monkeypatch):
    from engine.adapters.it import inventory
    called = []
    monkeypatch.setattr(inventory, "fetch_document", lambda url: called.append(url))
    with pytest.raises(ValueError):
        rubrica.find("1890", "TA")
    assert called == []


def test_pymupdf_errors_become_runtime_errors(tmp_path, monkeypatch):
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    class Broken(Exception):
        pass

    def boom(path):
        raise Broken("bad content stream")

    monkeypatch.setattr(rubrica, "page_labels", boom)
    with pytest.raises(RuntimeError, match="bad content stream"):
        rubrica.find(str(pdf), "T")
