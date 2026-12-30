"""Offline controls for the release report. Never start the release matrix in pytest."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import verify_release as release


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "engine").mkdir()
    (root / "engine/__init__.py").write_text('__version__ = "1.2.3"\n', encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs/versioning.md").write_text(
        "The engine is in development at **1.2.3**. Both print `genealogy-engine 1.2.3`.", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
                    "commit", "-qm", "test: add fictional release"], cwd=root, check=True)
    return root


@pytest.mark.parametrize("change", ["staged", "unstaged", "untracked"])
def test_dirty_source_stops_before_install_and_reports_no_paths(checkout, change, capsys):
    target = checkout / ("private-name" if change == "untracked" else "engine/__init__.py")
    target.write_text("private-name", encoding="utf-8")
    if change == "staged":
        subprocess.run(["git", "add", "."], cwd=checkout, check=True)
    assert release.main(checkout) == 2
    out, err = capsys.readouterr()
    report = json.loads(out)
    assert report["status"] == "incomplete" and "dirty" in report["checks"]["source"]["reason"]
    assert report["commit"] == subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
    assert report["commit"] in err and "incomplete" in err
    assert "private-name" not in out + err and str(checkout) not in out + err
    assert report["checks"]["wheels"]["status"] == "incomplete"


@pytest.mark.parametrize("cli,docs", [("1.2.4", "1.2.3"), ("1.2.3", "1.2.2"), ("01.2.3", "1.2.3")])
def test_stale_version(checkout, cli, docs):
    (checkout / "docs/versioning.md").write_text(
        f"The engine is in development at **{docs}**. Both print `genealogy-engine {docs}`.", encoding="utf-8")
    with pytest.raises(release.Failure):
        release.version(checkout, f"genealogy-engine {cli}")


def test_command_isolates_workspace_and_test_options(tmp_path, monkeypatch):
    for key in ("GENEALOGY_ENGINE_DB", "PYTEST_ADDOPTS", "PYTHONOPTIMIZE", "NODE_OPTIONS", "UV_PYTHON"):
        monkeypatch.setenv(key, "private-value")
    code = "import os; print('private-value' in os.environ.values())"
    assert release.command(tmp_path, sys.executable, "-c", code) == "False"
    with pytest.raises(release.Incomplete):
        release.command(tmp_path, "absent-release-program")
    with pytest.raises(release.Incomplete, match="optional libraries"):
        release.command(tmp_path, sys.executable, "-I", "-c", "import absent_example_module",
                        setup="optional libraries")


def test_failed_child_produces_a_redacted_failure(checkout, monkeypatch, capsys):
    command = release.command

    def fail_cli(cwd, *args, **kwargs):
        if "--version" in args and "cli.py" in args:
            return command(cwd, sys.executable, "-c",
                           "import sys; print('private-output'); sys.exit('private-error')")
        return command(cwd, *args, **kwargs)

    monkeypatch.setattr(release, "command", fail_cli)
    assert release.main(checkout) == 1
    out, err = capsys.readouterr()
    result = json.loads(out)
    assert result["checks"]["version"]["exit_code"] == 1 and result["status"] == "failed"
    assert "private-" not in out + err and str(checkout) not in out + err


def test_child_scratch_stays_in_the_run_on_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    sentinel = tmp_path / "existing"
    sentinel.touch()
    created = []

    def interrupt(source, tmp, report):
        created.append(Path(release.command(tmp, sys.executable, "-c",
                                           "import tempfile; print(tempfile.mkdtemp(prefix='gate-'))")))
        assert created[0].is_dir()
        raise release.Incomplete("interrupted")

    monkeypatch.setattr(release, "verify", interrupt)
    assert release.main() == 2
    assert not created[0].exists()
    assert sentinel.is_file() and os.environ["TMPDIR"] == str(tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("event", ["TERM", "HUP"])
def test_termination_reaps_the_active_command_and_removes_scratch(tmp_path, event):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    git = tmp_path / "git"
    git.write_text(f'#!/bin/sh\necho $$ > "$0.pid"\nsleep 0.1\nkill -s {event} "$PPID"\nexec sleep 2\n',
                   encoding="utf-8")
    git.chmod(0o700)
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"], TMPDIR=str(scratch))
    result = subprocess.run([sys.executable, "-I", "-S", release.__file__], env=env,
                            text=True, capture_output=True, timeout=10)
    assert result.returncode == 2 and json.loads(result.stdout)["status"] == "incomplete"
    assert not list(scratch.iterdir())
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "git.pid").read_text()), 0)


def test_wheel_builds_need_both_installs_and_matching_versions():
    lines = [line for kind in ("checkout", "standalone") for line in (
        f"Building {kind}", "Passed on Python 3.9.25 with genealogy-engine 1.2.3",
        "Passed on Python 3.14.4 with genealogy-engine 1.2.3")]
    assert release.wheels("\n".join(lines), "1.2.3") == {
        "checkout": ["3.9.25", "3.14.4"], "standalone": ["3.9.25", "3.14.4"]}
    with pytest.raises(release.Incomplete):
        release.wheels("\n".join(lines[:-1]), "1.2.3")
    with pytest.raises(release.Failure):
        release.wheels("\n".join(lines), "1.2.4")
    with pytest.raises(release.Incomplete):
        release.wheels("\n".join(lines).replace("3.14.4", "3.9.25"), "1.2.3")


@pytest.mark.parametrize("prefix", ["#", "ℹ"])
def test_node_requires_a_complete_summary_and_zero_skips(prefix):
    output = "\n".join(f"{prefix} {row}" for row in
                       ("tests 10", "pass 10", "fail 0", "cancelled 0", "skipped 0", "todo 0"))
    assert release.node_tests(output) == 10
    for bad in ("", "test: passed", output + "\n" + output, output.replace("pass 10", "pass 0"),
                output.replace("pass 10", "pass 9").replace("skipped 0", "skipped 1"),
                output.replace("todo 0", "todo 1"), output.replace("cancelled 0", "cancelled 1")):
        with pytest.raises(release.Incomplete):
            release.node_tests(bad)


def test_every_dependency_copy_must_meet_its_floor():
    tree = {"dependencies": {"css-what": {"version": "8.1.0"}, "domutils": {"version": "4.1.2"},
                             "example": {"dependencies": {"domutils": {"version": "4.10.0"}}}}}
    assert release.selectors(tree) == {"css-what": ["8.1.0"], "domutils": ["4.1.2", "4.10.0"]}
    for bad in ("4.0.99", "4.1.0-rc.2", "unknown"):
        tree["dependencies"]["example"]["dependencies"]["domutils"]["version"] = bad
        with pytest.raises(release.Failure):
            release.selectors(tree)
    with pytest.raises(release.Failure):
        release.selectors({"dependencies": {"domutils": {"version": "4.1.0"}}})


def junit(path, passed, skipped=()):
    rows = []
    for case in [*passed, *skipped]:
        module, name = case
        skip = '<skipped message="private-reason"/>' if case in skipped else ""
        rows.append(f'<testcase classname="{module}" name="{name}">{skip}</testcase>')
    path.write_text(f'<testsuites><testsuite tests="{len(rows)}" skipped="{len(skipped)}" failures="0" errors="0">'
                    + "".join(rows) + "</testsuite></testsuites>", encoding="utf-8")
    return release.outcomes(path)


def test_skips_need_a_matching_pass_including_collection_skips(tmp_path):
    module = ("", "tests.test_book_layout")
    other = ("tests.test_gedcom_images", "test_real_decoder[2]")
    gate = junit(tmp_path / "gate", [("tests.test_cli_lifecycle", "test_routes")], [module, other])
    rendered = ("tests.test_book_layout", "test_a_real_book_is_the_same_in_parts")
    gate.require_modules(["test_cli_lifecycle"])
    assert gate.counts() == {"passed": 1, "skipped": 2}
    for cases in ([rendered], [other], [rendered, (other[0], "test_real_decoder[1]")]):
        with pytest.raises(release.Incomplete):
            gate.require_reruns(junit(tmp_path / "optional", cases))
    gate.require_reruns(junit(tmp_path / "optional", [rendered, other]))
    with pytest.raises(release.Incomplete):
        gate.require_reruns(junit(tmp_path / "optional", [rendered, other], [("tests.test_extra", "test_missing")]))
    with pytest.raises(release.Incomplete):
        gate.require_modules(["test_gedcom_images"])
    with pytest.raises(release.Incomplete):
        gate.require_modules(["test_migrate"])


@pytest.mark.parametrize("data", ["", "<testsuites/>", '<testsuites><testsuite tests="0"/></testsuites>'])
def test_empty_or_malformed_python_evidence_is_incomplete(tmp_path, data):
    path = tmp_path / "results.xml"
    path.write_text(data, encoding="utf-8")
    with pytest.raises(release.Incomplete):
        release.outcomes(path)


def test_lock_checks_root_ranges_and_floor_even_on_unreachable_copies(tmp_path):
    manifest = {"engines": {"node": ">=22.23.4"}, "dependencies": {"example": "^1.0.0"}}
    lock = {"packages": {"": manifest, "node_modules/css-what": {"version": "8.1.0"},
                         "node_modules/domutils": {"version": "4.1.2"}}}
    (tmp_path / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    path = tmp_path / "package-lock.json"
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert release.lock_versions(tmp_path) == {"css-what": ["8.1.0"], "domutils": ["4.1.2"]}
    lock["packages"]["node_modules/example/node_modules/css-what"] = {"version": "8.0.99"}
    path.write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(release.Failure):
        release.lock_versions(tmp_path)
    del lock["packages"]["node_modules/example/node_modules/css-what"]
    lock["packages"][""]["dependencies"]["example"] = "^1.0.1"
    path.write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(release.Failure):
        release.lock_versions(tmp_path)


def test_website_commands_must_include_all_privacy_suites(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "researchPrivacy.mjs").touch()
    (scripts / "livingPrivacy.mjs").touch()
    manifest = {"scripts": {"test": "node --test scripts/*.test.mjs",
                            "test:privacy": "node --test scripts/researchPrivacy.mjs"}}
    path = tmp_path / "package.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(release.Incomplete):
        release.require_web_suites(tmp_path)
    manifest["scripts"]["test:privacy"] += " scripts/livingPrivacy.mjs"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(release.Incomplete):
        release.require_web_suites(tmp_path)
    (scripts / "crossOutputPrivacy.mjs").touch()
    manifest["scripts"]["test:privacy"] += " scripts/crossOutputPrivacy.mjs"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    release.require_web_suites(tmp_path)
    (scripts / "extraPrivacy.mjs").touch()
    with pytest.raises(release.Incomplete):
        release.require_web_suites(tmp_path)


@pytest.mark.parametrize("problem,stop", [
    ("", None), ("missing libraries", "optional-install"), ("missing PDF", "renderers"),
    ("skip migration", "migration"), ("skip privacy", "minimum-privacy"),
    ("same Node", "tools"), ("changed", "final-source"), ("missing reader file", "renderers"),
    ("mismatched dependencies", "minimum-install"), ("missing privacy render", "renderers"),
    ("missing gate interpreter", "full-gate"),
])
def test_matrix_offline(checkout, monkeypatch, capsys, tmp_path, problem, stop):
    """Use real Git and report parsing. Only simulate the expensive commands."""
    web = checkout / "engine/web"
    web.mkdir()
    manifest = {"engines": {"node": ">=22.23.4"},
                "scripts": {"test": "node --test scripts/*.test.mjs",
                            "test:privacy": "node --test scripts/researchPrivacy.mjs scripts/livingPrivacy.mjs "
                                            "scripts/crossOutputPrivacy.mjs"}}
    (web / "scripts").mkdir()
    (web / "scripts/researchPrivacy.mjs").touch()
    (web / "scripts/livingPrivacy.mjs").touch()
    (web / "scripts/crossOutputPrivacy.mjs").touch()
    tree = {"css-what": {"version": "8.1.0"}, "domutils": {"version": "4.1.2"}}
    lock = {"packages": {"": manifest, **{"node_modules/" + key: item for key, item in tree.items()}}}
    (web / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    (web / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
    tests = checkout / "tests"
    tests.mkdir()
    modules = {"test_gedcom_privacy", "test_publication_package", "test_book_layout",
               "test_gedcom_images", "test_branch_chart"}
    modules.update("test_" + name for name in release.READER_TESTS if "*" not in name)
    if problem == "missing reader file":
        modules.remove("test_optional_data_readers")
    for module in modules:
        (tests / (module + ".py")).touch()
    subprocess.run(["git", "add", "."], cwd=checkout, check=True)
    subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
                    "commit", "-qm", "test: add fictional checks"], cwd=checkout, check=True)
    monkeypatch.setenv("RELEASE_NODE_MIN_BIN", str(tmp_path / "minimum"))
    original = release.command
    runs = []
    pdf = ("tests.test_gedcom_privacy", "test_real_book_pdfs_keep_restrictions_and_drop_protected_branches_when_shared")

    def simulate(cwd, *args, env=None, setup=False):
        args = tuple(map(str, args))
        if args[0] == "git":
            return original(cwd, *args)
        if "cli.py" in args:
            return "genealogy-engine 1.2.3"
        if args[0] == "magick":
            return "Version: ImageMagick 7.1.2-3 Q16"
        if args[:6] == ("uvx", "--from", "pytest", "--with", "pytest-xdist", "python"):
            assert "UV_PYTHON" not in env
            return "" if problem == "missing gate interpreter" else f"3.12.8\n{tmp_path / 'gate-python'}"
        if "--versions" in args:
            minimum = (env or {}).get("PATH", "").startswith(str(tmp_path / "minimum"))
            node = "22.23.4" if minimum or problem == "same Node" else "24.22.3"
            return json.dumps({"node": node, "npm": "11.1.2"})
        if "--junitxml" in args:
            path = Path(args[args.index("--junitxml") + 1])
            if "4" in args:
                assert args[:8] == ("uvx", "--from", "pytest", "--with", "pytest-xdist", "pytest", "-q", "-n")
                assert env["UV_PYTHON"] == str(tmp_path / "gate-python")
                passed = [("tests." + m, "test_ok") for group in release.GROUPS.values() for m in group]
                skipped = [pdf, ("", "tests.test_book_layout")]
                if problem == "skip migration":
                    skipped.append(passed.pop())
                junit(path, passed, skipped)
            else:
                assert "2" in args and "tests/test_gedcom_privacy.py" in args
                cases = [("tests.test_book_layout", "test_a_real_book_is_the_same_in_parts"),
                         ("tests.test_publication_package", "test_real_edition_contains_only_approved_artwork_stories_and_portraits"),
                         ("tests.test_publication_package", "test_reader_portraits_are_no_larger_than_1600_px")]
                cases.extend(("tests." + m, "test_ok") for m in modules)
                if problem != "missing privacy render" and "tests/test_privacy_contracts.py" in args:
                    cases.append(("tests.test_privacy_contracts", "test_approval_and_reader_files_follow_portrait_permission"))
                if problem != "missing PDF":
                    cases.append(pdf)
                junit(path, cases)
        elif "-c" in args:
            if problem == "missing libraries":
                return original(cwd, sys.executable, "-I", "-c", "import absent_example_module", setup=setup)
            return json.dumps({name: "70.0" for name in release.LIBRARIES})
        elif "tests/check_wheels.py" in args:
            return "\n".join(f"Building {kind}\nPassed on Python 3.9.4 with genealogy-engine 1.2.3\n"
                             "Passed on Python 3.14.4 with genealogy-engine 1.2.3" for kind in ("checkout", "standalone"))
        elif "engine.web.scripts.fixtures.living_family" in args:
            family = Path(args[-3])
            (family / "data").mkdir(parents=True, exist_ok=True)
            (family / "work").mkdir(exist_ok=True)
            (family / "work/engine.sqlite").touch()
        elif "ls" in args:
            if problem == "mismatched dependencies" and "--package-lock-only" not in args:
                return json.dumps({"dependencies": {**tree, "domutils": {"version": "4.1.1"}}})
            return json.dumps({"dependencies": tree})
        elif args[0] == "npm":
            assert checkout not in cwd.parents
            runs.append(args[1:])
            if args[1] == "ci":
                assert "--no-audit" in args
            if args[1] == "test":
                assert Path(env["GENEALOGY_ENGINE_DB"]).is_file()
            if "test:privacy" in args:
                assert "GENEALOGY_ENGINE_DB" not in (env or {})
                if problem == "changed":
                    (checkout / "new-untracked").touch()
                if problem == "skip privacy":
                    return "# tests 10\n# pass 9\n# fail 0\n# cancelled 0\n# todo 0\n# skipped 1"
            return "# tests 10\n# pass 10\n# fail 0\n# cancelled 0\n# todo 0\n# skipped 0"
        return ""

    monkeypatch.setattr(release, "command", simulate)
    failed = problem == "mismatched dependencies"
    assert release.main(checkout) == (1 if failed else 2 if problem else 0)
    out, err = capsys.readouterr()
    report = json.loads(out)
    assert str(tmp_path) not in out + err and "private-reason" not in out + err
    if problem:
        assert report["status"] == ("failed" if failed else "incomplete")
        assert report["checks"][stop]["status"] == report["status"]
        assert report["checks"][stop]["reason"] != "not run"
    else:
        assert report["status"] == "passed" and report["schema_version"] == 1
        assert report["checks"]["full-gate"]["skipped"] == 2
        assert report["checks"]["full-gate"]["python"] == "3.12.8"
        assert report["checks"]["gate-skips"]["covered"] == 2
        assert [row[0] for row in runs] == ["ci", "test", "run"] * 2
        assert runs.count(("run", "test:privacy")) == 2
        assert all(row["status"] == "passed" for row in report["checks"].values())
