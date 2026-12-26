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
    partner = fx.person_id(con, "cs", "B") if "partner" in CHART_KINDS[kind]["options"] else None
    report = render_chart(con, out.parent, str(out), kind=kind, person=fx.person_id(con, "cs", "A"), partner=partner,
                          layout=layout, variant=variant, locale="cs")
    con.rollback()
    page = out.read_text(encoding="utf-8") if report.get("path") else ""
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
