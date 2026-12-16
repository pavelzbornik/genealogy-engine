"""Synthetic lines matching the layout of the 1897 surname index."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.adapters.cz.kotik_index import parse_index


def test_index_boundaries_references_and_raw_evidence():
    pages = [[] for _ in range(279)]
    pages[188] = ["Předek 37."]
    pages[189] = ["— 185 —", "^H Čápík 7*, 126. ^B", "Veselů 135, d."]
    pages[277] = ["Jarník 23. 32.", "Kroupík 143", "18"]
    pages[278] = ["Vesnice 12."]
    assert list(parse_index(pages)) == [
        ("Čápík", 7, 189, "^H Čápík 7*, 126. ^B"),
        ("Čápík", 126, 189, "^H Čápík 7*, 126. ^B"),
        ("Veselů", 135, 189, "Veselů 135, d."),
        ("Jarník", 23, 277, "Jarník 23. 32."),
        ("Jarník", 32, 277, "Jarník 23. 32."),
        ("Kroupík", 143, 277, "Kroupík 143"),
    ]


def test_no_truncated_or_out_of_range_numbers():
    pages = [[] for _ in range(190)]
    pages[189] = [
        "Mráčkík 02.",
        "Lísteček 311.",
        "Jarník 185.",
        "Smutný 1.57.",
        "Rybička 10(i.",
        "Suchánek 17i.",
        "1 26.",
        "Léto 20, 20.",
        "Říček 1.",
        "Prv.ní. 46.",
        "Přeru šený 12, 42.",
        "Malík 46, iil.",
        "Novík ii4, 168.",
    ]
    assert list(parse_index(pages)) == [
        ("Léto", 20, 189, "Léto 20, 20."),
        ("Malík", 46, 189, "Malík 46, iil."),
        ("Novík", 168, 189, "Novík ii4, 168."),
    ]


def test_repairs_require_independent_body_evidence():
    pages = [[] for _ in range(190)]
    pages[54] = ["Jarník, Slepička."]  # second scan of printed p. 8
    pages[132] = ["Horelik, Tvarožník; Vrabčík."]  # printed p. 128
    pages[189] = [
        "Jar ník 8.",
        "Slune čko 8.",
        "Hořelík I28.",
        "Slavík I28.",
        "Vrabčík128.",
        "Tvarožník 1 28.",
        "Slepička 8-",
    ]
    assert list(parse_index(pages)) == [
        ("Jarník", 8, 189, "Jar ník 8."),
        ("Hořelík", 128, 189, "Hořelík I28."),
        ("Vrabčík", 128, 189, "Vrabčík128."),
        ("Tvarožník", 128, 189, "Tvarožník 1 28."),
        ("Slepička", 8, 189, "Slepička 8-"),
    ]


def test_surname_suffix_repair_needs_a_matching_word_on_that_page():
    pages = [[] for _ in range(348)]
    pages[347] = ["Třešňovský, Pelískový."]
    pages[189] = ["TřešňovskJ 48.", "KaprovskJ 48."]
    assert list(parse_index(pages)) == [
        ("Třešňovský", 48, 189, "TřešňovskJ 48."),
        ("KaprovskJ", 48, 189, "KaprovskJ 48."),
    ]


def test_columns_run_together_in_second_ocr():
    pages = [[] for _ in range(485)]
    raw = "Lískáček 10, 124. Vrchový 133. Lesík 163."
    pages[484] = [raw, "Studnička 10 Stříbrník 118. Skřivánek 53."]
    assert list(parse_index(pages))[:4] == [
        ("Lískáček", 10, 484, raw),
        ("Lískáček", 124, 484, raw),
        ("Vrchový", 133, 484, raw),
        ("Lesík", 163, 484, raw),
    ]
    assert [r[:2] for r in parse_index(pages)][4:] == [
        ("Studnička", 10),
        ("Stříbrník", 118),
        ("Skřivánek", 53),
    ]
