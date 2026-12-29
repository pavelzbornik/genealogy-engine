"""The public chart commands and the catalogue must describe the same exports."""
import json

import pytest

import couple_fixture as fx
from test_cli_lifecycle import leaves
from engine import __main__ as cli
from engine.core import charts, couple_render
from engine.core.db import default_db_path
from engine.core.publication_privacy import SharedEditionBlocked


def test_chart_commands_match_catalogue():
    routes = {route[len("export chart "):]: leaf for route, leaf in leaves(cli.build_parser())
              if route.startswith("export chart ")}
    assert routes.keys() == charts.CHART_KINDS.keys()
    assert "lineage" in routes["branch-tree"].format_usage()
    advertised = {
        "descendants": {"couple", "person"},
        "bowtie": {"rect", "curved", "wings", "time", "tree"},
        "couple": {"boxed", "wings", "time", "tree", "canopy"},
        "family-bowtie": {"boxed", "wings", "time", "tree"},
    }
    for kind, leaf in routes.items():
        option = leaf._option_string_actions["--variant"]
        assert option.choices is None
        variants = set(charts.CHART_KINDS[kind].get("variants", ()))
        assert variants == advertised.get(kind, set()), kind
        assert all(v in option.help for v in variants)


def test_chart_variants(tmp_path, capsys, monkeypatch):
    root, con, ids = fx.build_tiny_workspace(tmp_path)
    con.close()
    parser = cli.build_parser()
    monkeypatch.setattr(cli, "build_parser", lambda: parser)
    # Exercise every pairing, including variants advertised only for other kinds.
    variants = {v for spec in charts.CHART_KINDS.values() for v in spec.get("variants", ())}
    for kind, spec in charts.CHART_KINDS.items():
        accepted = set()
        for variant in sorted(variants | {"unknown"}):
            out = tmp_path / f"{kind}-{variant}.html"
            code = cli.main(["--root", str(root), "export", "chart", kind, ids["Jean"], "--no-sync",
                             "--variant", variant, "--out", str(out)])
            report = json.loads(capsys.readouterr().out)
            assert report["kind"] == kind and report["report_version"] == 1
            if code == 0:
                assert report["unsupported"] is None and out.is_file()
                accepted.add(variant)
            else:
                assert code == 2 and "variant" in report["unsupported"] and not out.exists()
        assert accepted == set(spec.get("variants", ())), kind


@pytest.mark.parametrize("args,missing", [(["couple", "ada"], "--out"), (["branch-tree", "-o", "tree.html"], "lineage")])
def test_chart_requires_target_and_output(args, missing, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        cli.main(["export", "chart", *args])
    assert exc.value.code == 2 and missing in capsys.readouterr().err


def test_no_sync_reads_the_given_database_and_reports_unknown_person(tmp_path, capsys, monkeypatch):
    from engine.core import charts_cli

    monkeypatch.setattr(charts_cli, "sync_db", lambda *a, **kw: pytest.fail("unexpected sync"))
    root, con = fx.build_workspace(tmp_path, "fr")
    con.close()
    out = tmp_path / "missing.html"
    code = cli.main(["--root", str(tmp_path), "--db", default_db_path(str(root)), "export", "chart",
                     "couple", "missing", "--no-sync", "-o", str(out)])
    assert code == 2
    assert json.loads(capsys.readouterr().out) == {"error": "Unknown person 'missing'"}
    assert not out.exists()


def test_shared_chart_rejects_withheld_name(tmp_path, monkeypatch):
    root, con = fx.build_workspace(tmp_path, "fr")
    person = fx.person_id(con, "fr", "A")
    withheld = fx.person_id(con, "fr", "B_FM")
    con.close()
    out = tmp_path / "blocked.html"
    original = couple_render.chart_html
    monkeypatch.setattr(couple_render, "chart_html", lambda *a, **kw: original(*a, **kw) + "Eugénie Morel")
    with pytest.raises(SharedEditionBlocked) as exc:
        cli.main(["--root", str(root), "export", "chart", "couple", person, "--shared", "-o", str(out)])
    assert any(withheld in p for p in exc.value.problems)
    assert not out.exists()
