"""The family-name poster of a finished proof: the names a file offers, and drawing one beside the book.

All people and places are invented.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from engine.core import publication, publication_posters  # noqa: E402
from engine.core.publication import build_proof  # noqa: E402
from engine.core.publication_approval import answer, approve, shared_files  # noqa: E402
from engine.core.publication_package import package  # noqa: E402
from engine.core.publication_posters import (PosterRefused, name_choices, set_couple_poster_size,  # noqa: E402
                                                 set_name_poster)
from engine.core.publication_privacy import SharedEditionBlocked  # noqa: E402
from measure_once import measured_once  # noqa: E402,F401
from test_publication import _fake_pdf  # noqa: E402

COUPLE = {"family": "@F1@"}


def person(pid, name, year, death=None, famc=None, fams=(), sex="M", resn=False):
    lines = [f"0 @{pid}@ INDI", f"1 NAME {name}", f"1 SEX {sex}", "1 BIRT", f"2 DATE {year}"]
    lines += ["1 DEAT", f"2 DATE {death}"] if death else []
    lines += ["1 RESN privacy"] if resn else []
    lines += [f"1 FAMC @{famc}@"] if famc else []
    return "\n".join(lines + [f"1 FAMS @{f}@" for f in fams])


def family(fid, husb, wife, children):
    return "\n".join([f"0 @{fid}@ FAM", f"1 HUSB @{husb}@", f"1 WIFE @{wife}@"] + [f"1 CHIL @{c}@" for c in children])


def tree(extra=()):
    """Tom Stone and Ann Reed (F1). Tom's grandfather Abel had a second son, Ben Stoan, with four children of his own.
    One of them, Cora, is living, with a child, Max, who died. Dan is private with a child, Eve."""
    return "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n" + "\n".join([
        person("C1", "Kit /Stone/", 1925, 1990, famc="F1"),
        person("T", "Tom /Stone/", 1895, 1960, famc="F2", fams=["F1"]),
        person("A", "Ann /Reed/", 1898, 1970, famc="F6", fams=["F1"], sex="F"),
        person("P", "Paul /Stone/", 1865, 1930, famc="F3", fams=["F2"]),
        person("PW", "Rose /Moor/", 1868, 1931, fams=["F2"], sex="F"),
        person("G", "Abel /Stone/", 1835, 1900, fams=["F3"]),
        person("GW", "Bess /Hill/", 1838, 1901, fams=["F3"], sex="F"),
        person("B", "Ben /Stoan/", 1867, 1940, famc="F3", fams=["F4"]),
        person("BW", "Ida /Lake/", 1870, 1941, fams=["F4"], sex="F"),
        person("B1", "Alf /Stoan/", 1895, 1950, famc="F4"),
        person("B2", "Amy /STOAN/", 1897, 1951, famc="F4", sex="F"),
        person("B3", "Cora /Stoan/", 2001, famc="F4", fams=["F7"], sex="F"),
        person("B6", "Max /Stoan/", 2003, 2004, famc="F7"),
        person("B4", "Dan /Stoan/", 1899, 1952, famc="F4", fams=["F5"], resn=True),
        person("DW", "Una /Marsh/", 1900, 1953, fams=["F5"], sex="F"),
        person("B5", "Eve /Stoan/", 1926, 1981, famc="F5", sex="F"),
        person("R", "Hugh /Reed/", 1868, 1935, fams=["F6"]),
        person("RW", "Lil /Fenn/", 1870, 1936, fams=["F6"], sex="F"),
        family("F1", "T", "A", ["C1"]), family("F2", "P", "PW", ["T"]), family("F3", "G", "GW", ["P", "B"]),
        family("F4", "B", "BW", ["B1", "B2", "B3", "B4"]), family("F5", "B4", "DW", ["B5"]),
        family("F6", "R", "RW", ["A"]), family("F7", "NOBODY", "B3", ["B6"]), *extra]) + "\n0 TRLR\n"


@pytest.fixture
def ged(tmp_path):
    path = tmp_path / "tree.ged"
    path.write_text(tree(), encoding="utf-8")
    return path


# --- the names a file offers --------------------------------------------------------------------------------------

def test_names_come_from_the_subjects_own_line_nearest_first(ged):
    names = name_choices(ged, COUPLE)["names"]
    assert names[0] == {"person": "T", "name": "Stone", "label": "Tom Stone", "year": 1895, "line": 4}
    assert [n["name"] for n in names] == ["Stone", "Reed", "Moor", "Fenn", "Hill"]


def test_the_line_is_counted_so_a_host_can_tell_a_name_without_branches(ged):
    found = name_choices(ged, COUPLE)
    reed = next(n for n in found["names"] if n["name"] == "Reed")
    assert reed["line"] == found["spellings"]["Reed"] == 2      # Ann and her father, and nobody else


def test_a_parentage_cycle_offers_nothing_and_ends(tmp_path):
    path = tmp_path / "t.ged"
    path.write_text(tree([family("F9", "C1", "GW", ["G"])]), encoding="utf-8")
    assert name_choices(path, COUPLE)["names"] == []


def test_every_spelling_is_counted_once_per_person_born_with_it(ged):
    spellings = name_choices(ged, COUPLE)["spellings"]
    assert spellings["Stone"] == 4 and spellings["Stoan"] == 7 and "STOAN" not in spellings
    assert spellings["Reed"] == 2


def test_people_without_a_known_surname_are_no_spelling(tmp_path):
    path = tmp_path / "t.ged"
    path.write_text(tree([person("X", "Nan //", 1800), person("Y", "Ned /?/", 1801)]), encoding="utf-8")
    assert not {"", "?"} & set(name_choices(path, COUPLE)["spellings"])


def test_a_private_ancestor_never_stands_for_the_name(tmp_path):
    path = tmp_path / "t.ged"
    path.write_text(tree().replace("1 NAME Tom /Stone/", "1 NAME Tom /Stone/\n1 RESN privacy"), encoding="utf-8")
    stone = next(n for n in name_choices(path, COUPLE)["names"] if n["name"] == "Stone")
    assert (stone["person"], stone["label"]) == ("P", "Paul Stone")


def test_a_protected_birth_year_is_not_shown(tmp_path):
    path = tmp_path / "t.ged"
    path.write_text(tree().replace("2 DATE 1895\n1 DEAT\n2 DATE 1960", "2 DATE 1895\n2 RESN privacy\n1 DEAT\n2 DATE 1960"),
                    encoding="utf-8")
    assert name_choices(path, COUPLE)["names"][0]["year"] is None


def test_a_package_is_read_like_the_plain_file(ged, tmp_path):
    package = tmp_path / "t.zip"
    with zipfile.ZipFile(package, "w") as z:
        z.write(ged, "tree.ged")
    assert name_choices(package, COUPLE) == name_choices(ged, COUPLE)


def test_a_person_and_an_unknown_focus(ged):
    assert [n["name"] for n in name_choices(ged, {"person": "@B5@"})["names"]][:2] == ["Stoan", "Marsh"]
    assert name_choices(ged, {"family": "@F99@"})["names"] == []


def test_repeated_child_links_do_not_multiply(tmp_path):
    names = "ABCDE"
    lines = [person(pid, f"X /N{pid}/", 1900 - 30 * n) for n, pid in enumerate(names)]
    lines += [family(f"F{child}", parent, "NOBODY", [child] * 300) for child, parent in zip(names, names[1:])]
    path = tmp_path / "t.ged"
    path.write_text("0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n" + "\n".join(lines) + "\n0 TRLR\n", encoding="utf-8")
    # 300 ** 3 entries would not end in any reasonable time or memory.
    assert [n["person"] for n in name_choices(path, {"person": "@A@"})["names"]] == ["A", "B", "C", "D"]


# --- the poster in a finished proof -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The proof of the book, built once: its input, its folder and the text its PDFs were made from."""
    root = tmp_path_factory.mktemp("names")
    path = root / "tree.ged"
    path.write_text(tree(), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        seen = _fake_renderer(patch)
        build_proof(path, root / "book", {"focus": COUPLE, "generations": 10})
    return root / "book", seen


def _fake_renderer(monkeypatch, couple=False):
    """Fake PDFs, and the text each was made from by file name."""
    import engine.core.export_book as eb

    seen = {}

    def render(html_path, pdf_path):
        markup = Path(html_path).read_text(encoding="utf-8")
        seen[Path(pdf_path).name] = " ".join(html.unescape(re.sub(
            r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", markup, flags=re.S))).split())
        Path(pdf_path).write_bytes(_fake_pdf(30) + hashlib.sha256(markup.encode()).digest())
    monkeypatch.setattr(eb, "render_pdf_from_html", render)
    if not couple:
        monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    return seen


@pytest.fixture
def rendered(built, monkeypatch):
    seen = _fake_renderer(monkeypatch)
    seen.update(built[1])
    return seen


@pytest.fixture
def proof(built, tmp_path, rendered):
    return Path(shutil.copytree(built[0], tmp_path / "book"))


def choice(**kw):
    return {"person": "T", "name": "Stone", "forms": ["Stone", "Stoan"], "size": "50x70", **kw}


def _report(out):
    return json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))


def _decision(out, wanted):
    return next((d for d in _report(out)["decisions"] if d["id"] == wanted), None)


def _hashes(out):
    return {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(out.rglob("*")) if p.is_file()}


def test_the_poster_holds_people_the_book_left_out(ged, proof, rendered):
    assert "Alf" not in rendered["book-interior.pdf"]
    report = set_name_poster(ged, proof, choice())
    assert "Alf" in rendered["name-poster.pdf"] and "Alf" in rendered["who-is-who.pdf"]
    layout = next(x for x in report["layouts"] if x["id"] == "name-poster")
    # C1, T, P, G, Ben, Alf and Amy: Cora is living, Dan private and Eve his child.
    assert (layout["product"], layout["name"], layout["size"], layout["people"]) == ("poster", "Stone", "50x70", 7)
    assert layout["trim_mm"] == [700, 500] and layout["bleed_mm"] == 3 and layout["list_pages"] == 1
    assert layout["named"] <= 7
    assert {f["role"]: f["path"] for f in report["files"] if f["role"].startswith("name_")} == {
        "name_poster": "proof/name-poster.pdf", "name_list": "proof/who-is-who.pdf"}
    assert report["privacy"]["items"]["name-poster"]["shared_clear"] is True
    assert _decision(proof, "review:name-poster")["blocking"] is True
    assert report == _report(proof)


def test_living_and_private_people_and_their_descendants_are_absent(ged, proof, rendered):
    set_name_poster(ged, proof, choice())
    for name in ("name-poster.pdf", "who-is-who.pdf"):
        assert "Alf" in rendered[name]
        assert not {"Cora", "2001", "Max", "2003", "2004", "Dan", "1899", "Eve", "1926", "1981"} & set(
            re.findall(r"\w+", rendered[name]))


def test_only_the_chosen_spellings_are_drawn(ged, proof, rendered):
    report = set_name_poster(ged, proof, choice(forms=["Stone"]))
    assert "Alf" not in rendered["name-poster.pdf"]
    assert next(x for x in report["layouts"] if x["id"] == "name-poster")["people"] == 4


def test_nothing_else_in_the_proof_changes(ged, proof):
    before, report = _hashes(proof), _report(proof)
    after_report = set_name_poster(ged, proof, choice())
    after = _hashes(proof)
    changed = {"proof/report.json", "publish.json"}
    assert {k: v for k, v in after.items() if k in before and k not in changed} == {
        k: v for k, v in before.items() if k not in changed}
    assert set(after) - set(before) == {"proof/name-poster.pdf", "proof/who-is-who.pdf"}
    assert after_report["decisions"][:len(report["decisions"])] == report["decisions"]
    assert after_report["settings"] == report["settings"]


@pytest.mark.parametrize("size, trim", [("a3", [420, 297]), ("a2", [594, 420]), ("a1", [841, 594]), ("a0", [1189, 841])])
def test_every_size_is_drawn(ged, proof, size, trim):
    report = set_name_poster(ged, proof, choice(size=size))
    assert next(x for x in report["layouts"] if x["id"] == "name-poster")["trim_mm"] == trim


def _refuse(monkeypatch, reason):
    from engine.core import branch_chart

    def render(*a, **k):
        if reason == "blocked":
            raise SharedEditionBlocked([])
        return {"reason": reason, "unsupported": "No."}
    monkeypatch.setattr(branch_chart, "render_branch_tree", render)


@pytest.mark.parametrize("reason", ["does_not_fit", "nothing_to_draw", "blocked"])
def test_a_refusal_leaves_the_folder_as_it_was(ged, proof, monkeypatch, reason):
    set_name_poster(ged, proof, choice())
    before = _hashes(proof)
    _refuse(monkeypatch, reason)
    with pytest.raises(PosterRefused) as refused:
        set_name_poster(ged, proof, choice(size="a1"))
    assert refused.value.reason == reason and _hashes(proof) == before


def test_a_person_or_a_file_the_proof_does_not_know_is_refused(ged, proof, tmp_path):
    before = _hashes(proof)
    for pid in ("NOBODY", "B4"):       # B4 is private
        with pytest.raises(PosterRefused) as refused:
            set_name_poster(ged, proof, choice(person=pid))
        assert refused.value.reason == "unknown_person"
    other = tmp_path / "other.ged"
    other.write_text(tree([person("Z", "Zoe /Stone/", 1900)]), encoding="utf-8")
    with pytest.raises(PosterRefused) as refused:
        set_name_poster(other, proof, choice())
    assert refused.value.reason == "another_input" and _hashes(proof) == before


def test_a_family_or_a_name_beyond_any_poster_is_refused_before_it_is_laid_out(ged, proof, monkeypatch):
    from engine.core import branch_chart

    monkeypatch.setattr(branch_chart, "render_branch_tree", lambda *a, **k: pytest.fail("was laid out"))
    before = _hashes(proof)
    for limit, most in (("MAX_PEOPLE", 9), ("MAX_TEXT", 8)):       # 11 people; "Paul Stone" has 9 letters
        with monkeypatch.context() as patch, pytest.raises(PosterRefused) as refused:
            patch.setattr(publication_posters, limit, most)
            set_name_poster(ged, proof, choice())
        assert refused.value.reason == "does_not_fit" and _hashes(proof) == before


def test_an_endless_birthplace_is_refused_before_it_is_laid_out(tmp_path, monkeypatch):
    from engine.core import branch_chart

    monkeypatch.setattr(branch_chart, "render_branch_tree", lambda *a, **k: pytest.fail("was laid out"))
    path = tmp_path / "t.ged"
    path.write_text(tree().replace("2 DATE 1867", "2 DATE 1867\n2 PLAC " + "Long" * 80), encoding="utf-8")
    with pytest.raises(PosterRefused) as refused:
        publication_posters._draw(path, tmp_path, {"language": "en", "anchor": "C1"}, choice())
    assert refused.value.reason == "does_not_fit"


@pytest.mark.parametrize("wrong", [{"size": "a9"}, {"forms": []}, {"forms": ["Stoan"]}, {"name": " "},
                                   {"name": "S" * 101, "forms": ["S" * 101]}, {"forms": ["Stone"] * 51}])
def test_a_choice_that_makes_no_sense_is_an_error(ged, proof, wrong):
    with pytest.raises(ValueError):
        set_name_poster(ged, proof, choice(**wrong))


def test_replacing_the_poster_reopens_its_check_only(ged, proof):
    set_name_poster(ged, proof, choice())
    answer(proof, "review:name-poster", "reviewed")
    others = [d for d in _report(proof)["decisions"] if "name-poster" not in d["id"]]
    report = set_name_poster(ged, proof, choice(size="a1"))
    assert others and [d for d in report["decisions"] if "name-poster" not in d["id"]] == others
    assert [d["blocking"] for d in report["decisions"] if d["id"] == "review:name-poster"] == [True]
    assert "review:name-poster" not in json.loads((proof / "publish.json").read_text(encoding="utf-8"))["answers"]
    assert [x["size"] for x in report["layouts"] if x["id"] == "name-poster"] == ["a1"]
    assert len([f for f in report["files"] if f["role"].startswith("name_")]) == 2


def test_removing_the_poster_needs_no_file_and_restores_the_proof(ged, proof):
    before, report = _hashes(proof), _report(proof)
    set_name_poster(ged, proof, choice())
    ged.unlink()
    assert set_name_poster(None, proof, None) == report
    assert _hashes(proof) == before
    # Nothing to remove is no error, and no reason to approve again.
    (proof / "approval.json").write_text("{}", encoding="utf-8")
    assert set_name_poster(None, proof, None) == report and (proof / "approval.json").exists()


def test_the_same_choice_gives_the_same_bytes_and_drops_an_approval(ged, proof):
    first = set_name_poster(ged, proof, choice())["files"]
    (proof / "approval.json").write_text("{}", encoding="utf-8")
    assert set_name_poster(ged, proof, choice())["files"] == first
    assert not (proof / "approval.json").exists()


# --- the couple poster in another size ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def couple_built(tmp_path_factory):
    """A proof with the real couple chart: its input, its folder and the text its PDFs were made from."""
    root = tmp_path_factory.mktemp("couple")
    path = root / "tree.ged"
    path.write_text(tree(), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        seen = _fake_renderer(patch, couple=True)
        build_proof(path, root / "book", {"focus": COUPLE, "generations": 10})
    return root / "book", seen


@pytest.fixture
def couple_proof(couple_built, tmp_path, monkeypatch):
    seen = _fake_renderer(monkeypatch, couple=True)
    seen.update(couple_built[1])
    return Path(shutil.copytree(couple_built[0], tmp_path / "book")), seen


def _poster(report):
    return next(x for x in report["layouts"] if x["id"] == "poster")


def test_the_couple_poster_is_50x70_until_another_size_is_chosen(couple_proof):
    out, _ = couple_proof
    report = _report(out)
    assert _poster(report)["size"] == "50x70" and _poster(report)["trim_mm"] == [700, 500]
    assert report["settings"]["poster_size"] == "50x70"


def test_only_the_couple_poster_changes(ged, couple_proof):
    out, _ = couple_proof
    before, was = _hashes(out), _report(out)
    report = set_couple_poster_size(ged, out, "a1")
    after = _hashes(out)
    assert {k for k in after if after[k] != before.get(k)} == {"proof/poster.pdf", "proof/report.json", "publish.json"}
    assert set(after) == set(before)
    assert _poster(report)["size"] == "a1" and _poster(report)["trim_mm"] == [841, 594]
    own = lambda d: d["id"] == "poster" or d["id"].startswith("poster:")  # noqa: E731
    assert [d for d in report["decisions"] if not own(d)] == [d for d in was["decisions"] if not own(d)]
    assert [x["id"] for x in report["layouts"]] == [x["id"] for x in was["layouts"]]
    assert report["privacy"] == was["privacy"] and report == _report(out)


def test_the_first_size_again_gives_the_first_file(ged, couple_proof):
    out, _ = couple_proof
    before, was = _hashes(out), _report(out)
    set_couple_poster_size(ged, out, "a0")
    assert set_couple_poster_size(ged, out, "50x70") == was
    assert _hashes(out)["proof/poster.pdf"] == before["proof/poster.pdf"]


@pytest.mark.parametrize("zipped", [False, True])
def test_a_resized_poster_shows_nobody_outside_the_book(ged, tmp_path, monkeypatch, zipped):
    seen, path = _fake_renderer(monkeypatch, couple=True), ged
    if zipped:
        path = tmp_path / "t.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.write(ged, "tree.ged")
    out = tmp_path / "short"
    build_proof(path, out, {"focus": COUPLE, "generations": 2})     # the couple and their parents
    set_couple_poster_size(path, out, "a0")
    assert "Paul Stone" in seen["poster.pdf"]
    for name in ("Abel Stone", "Bess Hill", "Ben Stoan"):
        assert name not in seen["poster.pdf"], name


def test_the_couple_poster_takes_another_style_and_goes_back(ged, couple_proof):
    out, seen = couple_proof
    before, was, cards = _hashes(out), _report(out), seen["poster.pdf"]
    assert _poster(was)["style"] == was["settings"]["poster_style"] == "cards"
    report = set_couple_poster_size(ged, out, "a1", style="tree")
    assert (_poster(report)["style"], _poster(report)["trim_mm"]) == ("tree", [841, 594])
    assert "Thicker branches" in seen["poster.pdf"] and "Thicker branches" not in cards
    after = _hashes(out)
    assert {k for k in after if after[k] != before.get(k)} == {"proof/poster.pdf", "proof/report.json", "publish.json"}
    assert report["privacy"] == was["privacy"] and report == _report(out)
    # Without a style, another size keeps the one it has.
    assert _poster(set_couple_poster_size(ged, out, "a3"))["style"] == "tree"
    assert set_couple_poster_size(ged, out, "50x70", style="cards") == was
    assert _hashes(out)["proof/poster.pdf"] == before["proof/poster.pdf"]


def test_a_proof_can_start_with_a_style(ged, tmp_path, monkeypatch):
    seen = _fake_renderer(monkeypatch, couple=True)
    report = build_proof(ged, tmp_path / "book", {"focus": COUPLE, "poster_style": "wings", "poster_size": "a2"})
    assert (_poster(report)["style"], _poster(report)["trim_mm"]) == ("wings", [594, 420])
    assert report["privacy"]["items"]["poster"]["shared_clear"] and "Each step outwards" in seen["poster.pdf"]
    # People outside the book are left out, as on the cards.
    for name in ("Ben Stoan", "Cora", "Alf"):
        assert name not in seen["poster.pdf"], name


def test_a_proof_from_before_styles_has_cards(ged, couple_proof):
    out, _ = couple_proof
    report = _report(out)
    del report["settings"]["poster_style"], _poster(report)["style"]
    (out / "proof" / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert _poster(set_couple_poster_size(ged, out, "a2"))["style"] == "cards"


def test_an_unknown_style_is_a_mistake(ged, couple_proof, tmp_path):
    out, _ = couple_proof
    before = _hashes(out)
    with pytest.raises(ValueError, match="cards, wings, tree"):
        set_couple_poster_size(ged, out, "a1", style="time")
    with pytest.raises(ValueError, match="cards, wings, tree"):
        set_couple_poster_size(ged, out, "a1", style="")
    with pytest.raises(ValueError, match="cards, wings, tree"):
        build_proof(ged, tmp_path / "x", {"poster_style": "boxed"})
    assert _hashes(out) == before


@pytest.mark.parametrize("change", ["add", "replace", "remove", "resize"])
def test_trouble_while_saving_leaves_the_folder_as_it_was(ged, couple_proof, monkeypatch, change):
    out, _ = couple_proof
    if change != "add":
        set_name_poster(ged, out, choice())
    (out / "approval.json").write_text("{}", encoding="utf-8")
    before = _hashes(out)

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(publication_posters, "_stage", full)
    with pytest.raises(OSError):
        if change == "resize":
            set_couple_poster_size(ged, out, "a1")
        else:
            set_name_poster(ged, out, None if change == "remove" else choice(size="a1"))
    assert _hashes(out) == before and not list(out.glob(".poster-*"))


def test_an_approval_goes_before_anything_it_covers_changes(ged, couple_proof, monkeypatch):
    out, _ = couple_proof
    (out / "approval.json").write_text("{}", encoding="utf-8")
    replaced, move = [], publication_posters.os.replace

    def replace(src, dst):
        if Path(dst).parent != out / "proof":
            return move(src, dst)               # the import writes its own files the same way
        assert not (out / "approval.json").exists()
        replaced.append(Path(dst).name)
        raise OSError(5, "I/O error")
    monkeypatch.setattr(publication_posters.os, "replace", replace)
    with pytest.raises(OSError):
        set_couple_poster_size(ged, out, "a1")
    assert replaced == ["poster.pdf"]


def test_a_proof_made_from_a_folder_is_refused_and_not_a_crash(tmp_path, couple_proof):
    out, _ = couple_proof
    for call in (lambda: set_couple_poster_size(tmp_path, out, "a1"), lambda: set_name_poster(tmp_path, out, choice())):
        with pytest.raises(PosterRefused) as refused:
            call()
        assert refused.value.reason == "another_input"


def test_size_and_style_stay_when_the_engine_builds_again(ged, couple_proof, tmp_path):
    out, _ = couple_proof
    set_couple_poster_size(ged, out, "a2", style="tree")
    saved = json.loads((out / "publish.json").read_text(encoding="utf-8"))
    again = _poster(build_proof(ged, tmp_path / "again", saved["settings"]))
    assert (again["size"], again["style"]) == ("a2", "tree")


def test_both_posters_can_change_without_touching_each_other(ged, couple_proof):
    out, _ = couple_proof
    set_name_poster(ged, out, choice())
    before = _hashes(out)
    set_couple_poster_size(ged, out, "a3")
    after = _hashes(out)
    assert after["proof/name-poster.pdf"] == before["proof/name-poster.pdf"]
    assert _decision(out, "review:name-poster")["blocking"] is True
    set_name_poster(None, out, None)
    assert _hashes(out)["proof/poster.pdf"] == after["proof/poster.pdf"]


def test_a_couple_poster_that_cannot_be_drawn_leaves_the_folder_as_it_was(ged, couple_proof, monkeypatch, tmp_path):
    from engine.core import couple_chart

    out, _ = couple_proof
    before = _hashes(out)
    for error, reason in ((couple_chart.ChartDoesNotFit("No."), "does_not_fit"), (SharedEditionBlocked([]), "blocked")):
        def fail(*a, error=error, **k):
            raise error
        monkeypatch.setattr(couple_chart, "render_couple_chart", fail)
        with pytest.raises(PosterRefused) as refused:
            set_couple_poster_size(ged, out, "a3")
        assert refused.value.reason == reason and _hashes(out) == before
    other = tmp_path / "other.ged"
    other.write_text(tree([person("Z", "Zoe /Stone/", 1900)]), encoding="utf-8")
    with pytest.raises(PosterRefused) as refused:
        set_couple_poster_size(other, out, "a3")
    assert refused.value.reason == "another_input"
    with pytest.raises(ValueError):
        set_couple_poster_size(ged, out, "a9")
    with pytest.raises(ValueError):
        build_proof(ged, tmp_path / "x", {"poster_size": "a9"})
    assert _hashes(out) == before


def test_a_book_about_one_person_has_no_couple_poster_to_resize(ged, proof):
    with pytest.raises(PosterRefused) as refused:
        set_couple_poster_size(ged, proof, "a1")       # this proof was built without the couple chart
    assert refused.value.reason == "no_poster"


# --- approving and packaging both ---------------------------------------------------------------------------------

def _settle(out):
    from engine.core.publication import CHOICES

    for decision in _report(out)["decisions"]:
        if decision["blocking"]:
            answer(out, decision["id"], CHOICES[decision["kind"]][0])


def _edition(out, dest):
    approved = approve(out, shared_files(_report(out)))
    assert approved["approved"], approved
    made = package(out, dest)
    assert made["packaged"], made
    folder = Path(made["path"])
    manifests = {part: json.loads((folder / part / "manifest.json").read_text(encoding="utf-8"))
                 for part in ("print", "reader")}
    return folder, manifests, made


def _good_trims(monkeypatch):
    """The fake PDFs are A4, so let every file state the trim its chart reports."""
    from engine.core import pdf_facts, publication_posters

    facts = pdf_facts.pdf_facts
    monkeypatch.setattr(publication_posters, "pdf_facts", lambda data: dict(facts(data) or {}, trim_mm=None))


def test_the_poster_waits_for_its_own_check_before_approval(ged, proof, monkeypatch):
    _good_trims(monkeypatch)
    set_name_poster(ged, proof, choice())
    for decision in _report(proof)["decisions"]:
        if decision["blocking"] and decision["id"] != "review:name-poster":
            _settle_one(proof, decision)
    assert approve(proof, shared_files(_report(proof))) == {"approved": False, "reason": "decisions_open"}
    answer(proof, "review:name-poster", "reviewed")
    assert approve(proof, shared_files(_report(proof)))["approved"]


def _settle_one(out, decision):
    from engine.core.publication import CHOICES

    answer(out, decision["id"], CHOICES[decision["kind"]][0])


def test_the_name_poster_is_a_print_item_and_its_list_only_for_readers(ged, proof, tmp_path, monkeypatch):
    _good_trims(monkeypatch)
    set_name_poster(ged, proof, choice(size="a1"))
    _settle(proof)
    folder, manifests, made = _edition(proof, tmp_path / "editions")
    assert made["print_items"] == ["book", "name-poster"]
    item = manifests["print"]["items"][1]
    assert item["id"] == "name-poster" and item["product"] == "poster"
    assert item["quote"] == {"trim_mm": [841, 594], "bleed_mm": 3, "pages": 1, "color": "4/0", "paper_hint": None,
                             "binding_hint": "none"}
    assert [(a["path"], a["role"]) for a in item["artwork"]] == [("name-poster.pdf", "poster")]
    assert not (folder / "print" / "who-is-who.pdf").exists()
    named = {f["role"]: f["path"] for f in manifests["reader"]["files"] if f["role"].startswith("name_")}
    assert named == {"name_poster": "name-poster.pdf", "name_list": "who-is-who.pdf"}
    for part, name in (("print", "name-poster.pdf"), ("reader", "name-poster.pdf"), ("reader", "who-is-who.pdf")):
        assert (folder / part / name).read_bytes() == (proof / "proof" / name).read_bytes()


def test_an_edition_holds_the_couple_poster_and_the_name_poster(ged, couple_proof, tmp_path, monkeypatch):
    out, _ = couple_proof
    _good_trims(monkeypatch)
    report = _report(out)
    # The fake couple PDF is A4 too; its trim question is not what this test is about.
    report["decisions"] = [d for d in report["decisions"] if d["kind"] != "trim_box_mismatch"]
    (out / "proof" / "report.json").write_text(json.dumps(report), encoding="utf-8")
    set_name_poster(ged, out, choice())
    _settle(out)
    _, manifests, made = _edition(out, tmp_path / "editions")
    assert made["print_items"] == ["book", "poster", "name-poster"]
    assert {f["role"] for f in manifests["reader"]["files"]} >= {"book", "poster", "name_poster", "name_list"}


def test_a_name_poster_that_is_not_cleared_or_has_the_wrong_trim_stays_out(ged, proof):
    report = set_name_poster(ged, proof, choice())       # the fake PDF is A4: a trim mismatch
    assert not any("name-poster" in path or "who-is-who" in path for path in shared_files(report))
    report["decisions"] = [d for d in report["decisions"] if d["kind"] != "trim_box_mismatch"]
    assert {"proof/name-poster.pdf", "proof/who-is-who.pdf"} <= set(shared_files(report))
    report["privacy"]["items"]["name-poster"] = {"shared_clear": False, "reason": "renderer_unverified"}
    assert not any("name-poster" in path or "who-is-who" in path for path in shared_files(report))
