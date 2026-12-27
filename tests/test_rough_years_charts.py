"""Rough years are wider than plain ones. No chart may pay for them with a generation or smaller type, and a sheet with
signs explains them. All people are invented."""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT, ROOT / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import couple_fixture as fx
from engine.core.charts import CHART_KINDS, ORGANIC, render_chart

CHARTS = [(kind, None if variant in ("boxed", "couple", "person") else variant, layout)
          for kind, spec in CHART_KINDS.items() if kind != "branch-tree"
          for variant in dict.fromkeys(spec.get("variants") or (None,)) if variant not in ORGANIC and variant != "person"
          for layout in spec["layouts"] if layout in ("poster", "page", "spread", "a3")]


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("rough"), "cs", extended=True)
    yield con
    con.close()


def _precisions(con, rough):
    for i, (person,) in enumerate(con.execute("SELECT person_id FROM person_computed ORDER BY person_id").fetchall()):
        birth, death = (("approx", "after", "year")[i % 3], ("before", "year", "approx", "after")[i % 4]) if rough else ("year",) * 2
        con.execute("UPDATE person_computed SET birth_precision=?, death_precision=? WHERE person_id=?", (birth, death, person))


def _draw(con, out, kind, variant, layout, rough):
    _precisions(con, rough)
    partner = "I2" if "partner" in CHART_KINDS[kind]["options"] else None
    target = "I1"
    if kind == "branch-tree":
        target = "brook"
        con.execute("""UPDATE _meta SET value=json_set(value, '$.lineages',
                       json('[{"slug":"brook","anchor_person_id":"I1","forms":["Podhradská"]}]'))
                       WHERE key='project_json'""")
    report = render_chart(con, out.parent, str(out), kind=kind, person=target, partner=partner,
                          layout=layout, variant=variant, locale="cs")
    con.rollback()
    page = out.read_text(encoding="utf-8") if report.get("path") else ""
    if kind == "branch-tree":
        # The list on the following sheets supplies the years the drawing lacks.
        assert not report["unsupported"], report
        page = page.split("</section>", 1)[0]
    texts = [html.unescape(t) for t in re.findall(r">([^<]+)<", re.sub(r"<(style|script|title).*?</\1>", "", page, flags=re.S))]
    return report, page, texts


@pytest.mark.parametrize("kind,variant,layout", CHARTS)
def test_rough_years_cost_no_generation_and_no_type_size(tree, tmp_path, kind, variant, layout):
    plain, _, _ = _draw(tree, tmp_path / "plain.html", kind, variant, layout, False)
    rough, page, texts = _draw(tree, tmp_path / "rough.html", kind, variant, layout, True)
    assert plain["unsupported"] == rough["unsupported"]
    if plain["unsupported"]:
        return
    for key in ("generations", "min_pt", "names_pt"):
        assert (rough.get(key) or 0) >= (plain.get(key) or 0), key
    signs = {sign for sign in "≈<>" if any(re.search(rf"{sign}\d{{4}}", text) for text in texts)}
    legend = " ".join(text for text in texts if not re.search(r"\d{4}", text))
    for sign, word in (("≈", "asi"), ("<", "před"), (">", "po")):
        assert sign not in signs or f"{sign} {word}" in legend, "a sign without its legend"
    assert not re.search(r"<\d", page), "a sign is escaped"


@pytest.fixture(scope="module")
def unique(tmp_path_factory):
    """The tree with a name and years for each person that nobody else has, so that a sheet can be read back."""
    root, con = fx.build_workspace(tmp_path_factory.mktemp("unique"), "cs", extended=True)
    years, used = {}, set()
    for i, (person, born, died) in enumerate(con.execute(
            "SELECT person_id, birth_year, death_year FROM person_computed ORDER BY person_id").fetchall()):
        own = []
        for year in (born, died):
            while year and year in used:
                year += 1
            used.add(year)
            own.append(year)
        con.execute("UPDATE person_computed SET birth_year=?, death_year=? WHERE person_id=?", (*own, person))
        con.execute("UPDATE persons SET given_name=?, surname=?, full_name=? WHERE id=?",
                    (f"N{i:02d}", "Podhradská", f"N{i:02d} Podhradská", person))
        years[f"N{i:02d}"] = {str(year) for year in own if year}
    con.commit()
    yield con, years
    con.close()


SHEETS = [(kind, variant, layout) for kind, spec in CHART_KINDS.items()
          for variant in dict.fromkeys(None if v in ("boxed", "couple", "person") else v for v in spec.get("variants") or (None,))
          for layout in ("poster", "page") if layout in spec["layouts"]]


def _without_years(con, years, out, kind, variant, layout, rough):
    """(people whose name is on the sheet without all their years, the number the sheet admits)"""
    report, _, texts = _draw(con, out, kind, variant, layout, rough)
    if report["unsupported"]:
        return None
    text = " ".join(texts)
    printed = set(re.findall(r"(?<!\d)\d{4}(?!\d)", text))
    # What follows a "×" only mentions partners. Such a mention never has years.
    named = {name for row in texts for name in re.findall(r"\bN\d\d\b", row.split("×")[0])}
    missing = {name for name in named if not years[name] <= printed}
    told = re.search(r"Na listu chybí roky, počet lidí: (\d+)", text)
    return missing, int(told.group(1)) if told else 0


@pytest.mark.parametrize("rough", [False, True])
@pytest.mark.parametrize("kind,variant,layout", SHEETS)
def test_a_sheet_that_leaves_out_a_year_says_so(unique, tmp_path, kind, variant, layout, rough):
    found = _without_years(*unique, tmp_path / "sheet.html", kind, variant, layout, rough)
    if found:
        missing, told = found
        assert len(missing) == told, ' '.join(sorted(missing))


def test_the_check_finds_sheets_that_leave_years_out(unique, tmp_path):
    counts = [found[1] for kind, variant, layout in SHEETS if variant in ("canopy", "wings", None)
              if (found := _without_years(*unique, tmp_path / "sheet.html", kind, variant, layout, True))]
    assert any(counts)

