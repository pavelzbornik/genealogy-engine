"""The render report has one shape for every chart kind (report_version 1): a downstream consumer reads it."""
from __future__ import annotations

import html
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402

TRIM = {"poster": [700, 500], "page": [297, 210], "spread": [210, 297]}
# Kinds with an ancestor and a descendant depth report both, drawn and asked for.
TWO_DEPTHS = {("couple", True), ("hourglass", False), ("family-bowtie", False)}
RENDERS = [("couple", "poster", {}), ("couple", "spread", {}), ("couple", "page", {"descendants": 2}),
           ("descendants", "page", {}), ("descendant-fan", "page", {}), ("fan", "poster", {}),
           ("lifelines", "page", {}), ("hourglass", "page", {}), ("bowtie", "page", {}),
           ("bowtie", "page", {"variant": "curved"}), ("family-bowtie", "page", {}), ("pedigree", "page", {}),
           ("pedigree", "poster", {})]


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("contract"), "fr", extended=True)
    yield root, con
    con.close()


def test_every_kind_is_covered():
    # branch-tree takes a lineage instead of a person: test_branch_chart.py checks its report.
    assert {kind for kind, _, _ in RENDERS} | {"branch-tree"} == set(CHART_KINDS)


@pytest.mark.parametrize("kind,layout,extra", RENDERS)
def test_report_contract(fr, kind, layout, extra):
    root, con = fr
    out = root / f"{kind}-{layout}-{'-'.join(map(str, extra.values()))}.html"
    report = render_chart(con, root, str(out), kind=kind, person=fx.person_id(con, "fr", "A"), layout=layout,
                          audience="shared", **extra)
    assert report["unsupported"] is None
    assert report["report_version"] == 1 and report["kind"] == kind
    page = out.read_text(encoding="utf-8")
    assert report["print"]["trim_mm"] == TRIM[layout]
    assert report["print"]["bleed_mm"] == 3
    assert report["print"]["pages"] == page.count('<section class="sheet-page')
    # Depths: what is drawn, and what was asked for (or the kind's default).
    assert isinstance(report["generations"], int) and isinstance(report["requested_generations"], int)
    assert report["generations"] <= report["requested_generations"]
    if (kind, "descendants" in extra) in TWO_DEPTHS:
        assert isinstance(report["descendant_generations"], int)
        assert isinstance(report["requested_descendant_generations"], int)
        assert report["descendant_generations"] <= report["requested_descendant_generations"]
    # Fit decisions are sentences in `warnings`, never printed on the sheet.
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    assert all(isinstance(w, str) and w.strip() and w not in text for w in report["warnings"])
    for item in report.get("continued") or []:
        assert any(item["name"] in w for w in report["warnings"]), (item, report["warnings"])


def test_pedigree_page_says_when_it_uses_compact_cards(fr):
    root, con = fr
    report = render_chart(con, root, str(root / "compact.html"), kind="pedigree", person=fx.person_id(con, "fr", "A"),
                          layout="page", audience="shared")
    assert any("compact cards" in w for w in report["warnings"]), report["warnings"]


RESPONSES = {
    "export chart " + kind:
        "0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file"
    for kind in {kind for kind, _, _ in RENDERS} | {"branch-tree"}
}


def test_default_exports_and_refusals(fr, tmp_path):
    import json
    from cli_contract import json_cli

    root, con = fr
    person = fx.person_id(con, "fr", "A")
    lineage = json.loads((root / "project.json").read_text(encoding="utf-8"))["lineages"][0]["slug"]
    for route in sorted(RESPONSES):
        kind = route.split()[-1]
        out = tmp_path / f"{kind}.html"
        args = [*route.split(), lineage if kind == "branch-tree" else person, "--no-sync", "-o", str(out)]
        refusal = json_cli(root, args + ["--variant", "unknown"], 2)
        assert refusal["report_version"] == 1 and refusal["kind"] == kind
        assert refusal["unsupported"] and refusal["path"] is None and not out.exists()
        report = json_cli(root, args)
        assert report["report_version"] == 1 and report["kind"] == kind and report["unsupported"] is None
        assert report["layout"] == "poster" and report["print"]["trim_mm"] == [700, 500]
        assert report["path"] == str(out) and out.is_file()
