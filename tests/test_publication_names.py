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

from engine.core import publication, publication_names  # noqa: E402
from engine.core.publication import build_proof  # noqa: E402
from engine.core.publication_approval import answer  # noqa: E402
from engine.core.publication_names import NamePosterRefused, name_choices, set_name_poster  # noqa: E402
from engine.core.publication_privacy import SharedEditionBlocked  # noqa: E402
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
    One of them, Cora, is living, and Dan is private with a child, Eve."""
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
        person("B3", "Cora /Stoan/", 2001, famc="F4", sex="F"),
        person("B4", "Dan /Stoan/", 1899, 1952, famc="F4", fams=["F5"], resn=True),
        person("DW", "Una /Marsh/", 1900, 1953, fams=["F5"], sex="F"),
        person("B5", "Eve /Stoan/", 1925, 1980, famc="F5", sex="F"),
        person("R", "Hugh /Reed/", 1868, 1935, fams=["F6"]),
        person("RW", "Lil /Fenn/", 1870, 1936, fams=["F6"], sex="F"),
        family("F1", "T", "A", ["C1"]), family("F2", "P", "PW", ["T"]), family("F3", "G", "GW", ["P", "B"]),
        family("F4", "B", "BW", ["B1", "B2", "B3", "B4"]), family("F5", "B4", "DW", ["B5"]),
        family("F6", "R", "RW", ["A"]), *extra]) + "\n0 TRLR\n"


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
    assert spellings["Stone"] == 4 and spellings["Stoan"] == 6 and "STOAN" not in spellings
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


def test_a_package_is_read_like_the_plain_file(ged, tmp_path):
    package = tmp_path / "t.zip"
    with zipfile.ZipFile(package, "w") as z:
        z.write(ged, "tree.ged")
    assert name_choices(package, COUPLE) == name_choices(ged, COUPLE)


def test_a_person_and_an_unknown_focus(ged):
    assert [n["name"] for n in name_choices(ged, {"person": "@B5@"})["names"]][:2] == ["Stoan", "Marsh"]
    assert name_choices(ged, {"family": "@F99@"})["names"] == []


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


def _fake_renderer(monkeypatch):
    """Fake PDFs, and the text each was made from by file name."""
    import engine.core.export_book as eb

    seen = {}

    def render(html_path, pdf_path):
        markup = Path(html_path).read_text(encoding="utf-8")
        seen[Path(pdf_path).name] = " ".join(html.unescape(re.sub(
            r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", markup, flags=re.S))).split())
        Path(pdf_path).write_bytes(_fake_pdf(30) + hashlib.sha256(markup.encode()).digest())
    monkeypatch.setattr(eb, "render_pdf_from_html", render)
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
        assert not {"Cora", "Dan", "Eve"} & set(re.findall(r"\w+", rendered[name]))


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
    with pytest.raises(NamePosterRefused) as refused:
        set_name_poster(ged, proof, choice(size="a1"))
    assert refused.value.reason == reason and _hashes(proof) == before


def test_a_person_or_a_file_the_proof_does_not_know_is_refused(ged, proof, tmp_path):
    before = _hashes(proof)
    for pid in ("NOBODY", "B4"):       # B4 is private
        with pytest.raises(NamePosterRefused) as refused:
            set_name_poster(ged, proof, choice(person=pid))
        assert refused.value.reason == "unknown_person"
    other = tmp_path / "other.ged"
    other.write_text(tree([person("Z", "Zoe /Stone/", 1900)]), encoding="utf-8")
    with pytest.raises(NamePosterRefused) as refused:
        set_name_poster(other, proof, choice())
    assert refused.value.reason == "another_input" and _hashes(proof) == before


@pytest.mark.parametrize("wrong", [{"size": "a9"}, {"forms": []}, {"forms": ["Stoan"]}, {"name": " "}])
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
    assert set_name_poster(None, proof, None) == report        # nothing to remove is no error


def test_the_same_choice_gives_the_same_bytes_and_drops_an_approval(ged, proof):
    first = set_name_poster(ged, proof, choice())["files"]
    (proof / "approval.json").write_text("{}", encoding="utf-8")
    assert set_name_poster(ged, proof, choice())["files"] == first
    assert not (proof / "approval.json").exists()
