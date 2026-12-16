"""Public archive references and synthetic tree data."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.__main__ import main


@pytest.fixture
def cli(tmp_path, capsys):
    def run(*args, error=False):
        code = main(["--root", str(tmp_path), *args])
        output = capsys.readouterr()
        if error:
            assert code
            return output.err
        assert code == 0, output.err
        return json.loads(output.out)
    return run


def test_coverage(cli):
    rows = cli("cz", "coverage", "Brünn", "--from", "1910", "--to", "1910")["sources"]
    assert [r["access"] for r in rows if r["kind"] == "census"] == ["reading room"]
    assert cli("cz", "coverage", "Prag")["canonical"] == "Praha"
    assert cli("at", "coverage", "Vídeň", "--kind", "death", "--from", "1921")["sources"] == []
    assert cli("it", "coverage", "Trst", "--kind", "civil", "--from", "1924")["sources"][0]["start"] == 1924
    assert cli("it", "coverage", "Condino", "--to", "1900")["sources"][0]["access"] == "gap"
    assert cli("cz", "coverage", "Fiktiv")["gaps"]
    assert "precedes" in cli("at", "sources", "--from", "1911", "--to", "1900", error=True)
    for country in ("cz", "it", "at"):
        for row in cli(country, "sources")["sources"]:
            assert row["url"].startswith("https://") and row["reference"] and row["holder"]


@pytest.mark.parametrize("country,text", [("cz", "čp. 33 inv. č. 9"), ("it", "ASFi c. 4"), ("at", "KG EZ 31")])
def test_explain(cli, country, text):
    result = cli(country, "explain", text + " ZZ")
    assert result["original"].endswith(" ZZ") and len(result["terms"]) == 2
    if country == "it":
        assert result["terms"][1]["ambiguous"]
