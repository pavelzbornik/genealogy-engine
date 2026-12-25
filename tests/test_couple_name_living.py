"""`--name-living` on the couple chart: living people by name for the family, protected people never."""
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
from engine.core.charts import render_chart  # noqa: E402

SENTENCE = "Cette feuille nomme des personnes vivantes. Elle est réservée à la famille."
STYLES = [{}, {"descendants": 2}, *({"variant": v, "descendants": 2} for v in ("wings", "time", "tree"))]


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con
    con.close()


def draw(fr, tmp_path, key="A", **kw):
    root, con = fr
    out = tmp_path / "c.html"
    report = render_chart(con, root, str(out), kind="couple", person=fx.person_id(con, "fr", key), **kw)
    markup = out.read_text(encoding="utf-8") if out.exists() else ""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<style.*?</style>|<[^>]+>", " ", markup, flags=re.S)))
    return report, text


@pytest.mark.parametrize("style", STYLES, ids=str)
def test_living_people_are_named_only_when_asked_and_protected_people_never(fr, tmp_path, style):
    plain, text = draw(fr, tmp_path, **style)
    assert "Gérard" not in text and SENTENCE not in text and "living_named" not in plain
    report, text = draw(fr, tmp_path, name_living=True, **style)
    assert "Gérard" in text and SENTENCE in text                 # the couple's living child
    assert "Odette" not in text and "Pascal" not in text         # protected; Pascal is living as well
    assert "Les personnes protégées figurent sans nom ni date." in text
    assert report["living_named"] >= 1 and any("with the family only" in w for w in report["warnings"])
    assert report["privacy"]["living"] == 0 and report["privacy"]["restricted"] >= 1


def test_a_living_partner_is_named_in_the_title(fr, tmp_path):
    _, text = draw(fr, tmp_path, key="G1M", variant="wings", name_living=True)
    assert "Sylvie Rochas" in text and "Thierry" in text


@pytest.mark.parametrize("style", [{}, {"variant": "wings"}], ids=str)
def test_a_living_spouse_of_another_marriage_counts(fr, tmp_path, style):
    """René's children with Colette and René's own line are dead or protected; Sylvie, his other wife, is living."""
    root, con = fr
    report, text = draw(fr, tmp_path, key="C1", partner=fx.person_id(con, "fr", "D1W"), name_living=True, **style)
    assert "Sylvie Rochas" in text and SENTENCE in text and report["living_named"] == 1


def test_no_sentence_when_nobody_named_is_living(tmp_path):
    root, con, ids = fx.build_tiny_workspace(tmp_path)          # everyone in it has a death
    report = render_chart(con, root, str(tmp_path / "t.html"), kind="couple", person=ids["Paul"], name_living=True)
    con.close()
    assert report["living_named"] == 0 and not any("family only" in w for w in report["warnings"])
    assert SENTENCE not in (tmp_path / "t.html").read_text(encoding="utf-8")


def test_a_shared_chart_refuses_it(fr, tmp_path):
    report, text = draw(fr, tmp_path, name_living=True, audience="shared")
    assert "--name-living" in report["unsupported"] and not text
    from engine.core.organic_chart import layout_organic
    with pytest.raises(ValueError, match="never names living"):
        layout_organic(fr[1], "bowtie", fx.person_id(fr[1], "fr", "A"), "wings", audience="shared", name_living=True)
