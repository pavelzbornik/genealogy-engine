"""Offline controls for the release report. Never start the release matrix in pytest."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import verify_release as release

ROOT = Path(__file__).resolve().parents[1]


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
    for key in ("GENEALOGY_ENGINE_DB", "PYTEST_ADDOPTS", "PYTHONOPTIMIZE", "NODE_OPTIONS",
                "UV_PYTHON", "SLUSNE_STAV", "SLUSNE_CURL"):
        monkeypatch.setenv(key, "private-value")
    code = "import os; print('private-value' in os.environ.values())"
    assert release.command(tmp_path, sys.executable, "-c", code) == "False"
    with pytest.raises(release.Incomplete):
        release.command(tmp_path, "absent-release-program")
    with pytest.raises(release.Incomplete, match="optional libraries"):
        release.command(tmp_path, sys.executable, "-I", "-c", "import absent_example_module",
                        setup="optional libraries")


def test_offline_mode_respects_flag_and_uv_offline_env(tmp_path, monkeypatch):
    monkeypatch.delenv("UV_OFFLINE", raising=False)
    assert release.is_offline(False) is False
    assert release.is_offline(True) is True
    for falsy in ("", "0", "false", "no", "off"):
        monkeypatch.setenv("UV_OFFLINE", falsy)
        assert release.is_offline(False) is False
    for truthy in ("1", "true", "YES", "on"):
        monkeypatch.setenv("UV_OFFLINE", truthy)
        assert release.is_offline(False) is True
    monkeypatch.delenv("UV_OFFLINE", raising=False)
    code = "import json, os; print(json.dumps([os.environ.get('UV_OFFLINE'), os.environ.get('npm_config_offline')]))"
    assert json.loads(release.command(tmp_path, sys.executable, "-c", code, offline=True)) == ["1", "true"]
    assert json.loads(release.command(tmp_path, sys.executable, "-c", code, offline=False)) == [None, None]
    monkeypatch.setenv("UV_OFFLINE", "1")
    assert json.loads(release.command(tmp_path, sys.executable, "-c", code)) == ["1", "true"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX PATH shims")
def test_no_magick_path_hides_only_magick(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("magick", "keep-tool"):
        tool = bin_dir / name
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o700)
    filtered = release.no_magick_path(tmp_path, path_env=str(bin_dir))
    assert shutil.which("magick", path=filtered) is None
    assert shutil.which("keep-tool", path=filtered) is not None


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

    def interrupt(source, tmp, report, offline=False):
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


@pytest.mark.parametrize("style", ["tap", "spec"])
def test_node_tests_verifies_required_regression_cases(style):
    summary = "\n".join(f"{'#' if style == 'tap' else 'ℹ'} {row}" for row in
                        ("tests 3", "pass 3", "fail 0", "cancelled 0", "skipped 0", "todo 0"))
    if style == "tap":
        cases = "\n".join(f"ok {i} - {name}" for i, name in enumerate(release.WEB_REGRESSIONS, 1))
    else:
        cases = "\n".join(f"  ✔ {name} (1.2ms)" for name in release.WEB_REGRESSIONS)
    assert release.node_tests(f"{cases}\n{summary}", required=release.WEB_REGRESSIONS) == 3
    missing = "\n".join(cases.splitlines()[:-1]) + "\n" + summary
    with pytest.raises(release.Incomplete, match="regression"):
        release.node_tests(missing, required=release.WEB_REGRESSIONS)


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


def test_require_cases_matches_exact_and_parametrized_families(tmp_path):
    res = junit(
        tmp_path / "cases.xml",
        [("tests.test_book_reuse", "test_reusable_works_without_zip_strict_keyword"),
         ("tests.test_engine_gedcom", "test_private_uncertain_death_cutoff[about-1995]")],
        [("tests.test_engine_gedcom", "test_private_death_range_uses_latest_accepted_end[1995]")],
    )
    res.require_cases([
        ("tests.test_book_reuse", "test_reusable_works_without_zip_strict_keyword"),
        ("tests.test_engine_gedcom", "test_private_uncertain_death_cutoff[*]"),
    ])
    with pytest.raises(release.Incomplete):
        res.require_cases([("tests.test_book_reuse", "test_absent")])
    with pytest.raises(release.Incomplete):
        res.require_cases([("tests.test_engine_gedcom", "test_private_death_range_uses_latest_accepted_end[*]")])


def test_require_wheel_desk_checks_verifies_assets_and_check_wheels(tmp_path):
    desk = tmp_path / "engine/desk"
    desk.mkdir(parents=True)
    for name in release.DESK_ASSETS:
        (desk / name).write_text("ok", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    script = tests / "check_wheels.py"
    assets_tuple = repr(release.DESK_ASSETS)
    script.write_text(
        f"def check_desk(d):\n    for name in {assets_tuple}:\n        pass\n"
        "def check_install(v, p):\n    check_desk(None)\n",
        encoding="utf-8",
    )
    release.require_wheel_desk_checks(tmp_path)
    script.write_text(
        f"def check_desk(d):\n    for name in {repr(release.DESK_ASSETS[:-1])}:\n        pass\n"
        "def check_install(v, p):\n    check_desk(None)\n",
        encoding="utf-8",
    )
    with pytest.raises(release.Incomplete, match="Desk"):
        release.require_wheel_desk_checks(tmp_path)
    script.write_text(
        f"def check_desk(d):\n    for name in {assets_tuple}:\n        pass\n"
        "def check_install(v, p):\n    pass\n",
        encoding="utf-8",
    )
    with pytest.raises(release.Incomplete, match="Desk"):
        release.require_wheel_desk_checks(tmp_path)


def test_justfile_exposes_equivalent_release_recipes_and_preserves_selection(tmp_path):
    justfile_text = (ROOT / "justfile").read_text(encoding="utf-8")
    for recipe in ("test-changed", "test-charts", "test-publishing", "test-web",
                   "test-full", "record-test-map", "verify-release", "test-release"):
        assert f"{recipe} *args:" in justfile_text
    testing_doc = (ROOT / "docs/testing.md").read_text(encoding="utf-8")
    assert "release-verification.md" in testing_doc
    assert "just verify-release" in testing_doc and "just test-release" in testing_doc

    if not shutil.which("just"):
        return

    listed = subprocess.run(["just", "--justfile", str(ROOT / "justfile"), "--list"],
                            capture_output=True, text=True, check=True)
    for recipe in ("test-changed", "test-charts", "test-publishing", "test-web",
                   "test-full", "record-test-map", "verify-release", "test-release"):
        assert recipe in listed.stdout

    help_verify = subprocess.run(["just", "--justfile", str(ROOT / "justfile"), "--working-directory", str(ROOT),
                                  "verify-release", "--help"], capture_output=True, text=True)
    help_test = subprocess.run(["just", "--justfile", str(ROOT / "justfile"), "--working-directory", str(ROOT),
                                "test-release", "--help"], capture_output=True, text=True)
    assert help_verify.returncode == 0 and help_test.returncode == 0
    assert help_verify.stdout == help_test.stdout and help_verify.stderr == help_test.stderr
    assert "--offline" in help_verify.stdout

    # Exercise command equivalence and exit-code propagation (0, 1, 2) through the real justfile.
    sandbox = tmp_path / "just-sandbox"
    (sandbox / "tests").mkdir(parents=True)
    (sandbox / "justfile").write_text(justfile_text, encoding="utf-8")
    (sandbox / "tests/verify_release.py").write_text(
        "import json, os, sys\n"
        "print('summary line', file=sys.stderr)\n"
        "print(json.dumps({'args': sys.argv[1:], 'code': int(os.environ['STUB_EXIT'])}))\n"
        "sys.exit(int(os.environ['STUB_EXIT']))\n",
        encoding="utf-8",
    )
    for code in (0, 1, 2):
        env = dict(os.environ, STUB_EXIT=str(code))
        out_verify = subprocess.run(
            ["just", "--justfile", str(sandbox / "justfile"), "--working-directory", str(sandbox),
             "verify-release", "--offline"],
            env=env, capture_output=True, text=True,
        )
        out_test = subprocess.run(
            ["just", "--justfile", str(sandbox / "justfile"), "--working-directory", str(sandbox),
             "test-release", "--offline"],
            env=env, capture_output=True, text=True,
        )
        assert out_verify.returncode == code and out_test.returncode == code
        assert json.loads(out_verify.stdout) == {"args": ["--offline"], "code": code}
        assert out_verify.stdout == out_test.stdout
        assert "summary line" in out_verify.stderr and "summary line" in out_test.stderr


def test_website_commands_must_include_all_privacy_suites(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "researchPrivacy.mjs").touch()
    (scripts / "livingPrivacy.mjs").touch()
    (scripts / "unnamedPeople.test.mjs").touch()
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
    (scripts / "unnamedPeople.test.mjs").unlink()
    with pytest.raises(release.Incomplete):
        release.require_web_suites(tmp_path)
    (scripts / "unnamedPeople.test.mjs").touch()
    (scripts / "extraPrivacy.mjs").touch()
    with pytest.raises(release.Incomplete):
        release.require_web_suites(tmp_path)


def _expand_cases(specs):
    expanded = []
    for mod, name in specs:
        expanded.append((mod, name[:-3] + "[case]" if name.endswith("[*]") else name))
    return expanded


def _prepare_synthetic_checkout(checkout, *, drop_reader=False, drop_desk_check=False):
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
    (web / "scripts/unnamedPeople.test.mjs").touch()
    tree = {"css-what": {"version": "8.1.0"}, "domutils": {"version": "4.1.2"}}
    lock = {"packages": {"": manifest, **{"node_modules/" + key: item for key, item in tree.items()}}}
    (web / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    (web / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
    desk = checkout / "engine/desk"
    desk.mkdir(parents=True)
    for asset in release.DESK_ASSETS:
        (desk / asset).write_text("ok", encoding="utf-8")
    tests = checkout / "tests"
    tests.mkdir()
    checked_assets = release.DESK_ASSETS[:-1] if drop_desk_check else release.DESK_ASSETS
    (tests / "check_wheels.py").write_text(
        f"def check_desk(d):\n    for name in {repr(checked_assets)}:\n        pass\n"
        "def check_install(v, p):\n    check_desk(None)\n",
        encoding="utf-8",
    )
    modules = {"test_gedcom_privacy", "test_publication_package", "test_book_layout",
               "test_gedcom_images", "test_branch_chart", "test_book_image_metadata"}
    modules.update("test_" + name for name in release.READER_TESTS if "*" not in name)
    modules.update(release.PY39_TESTS)
    if drop_reader:
        modules.remove("test_optional_data_readers")
    for module in modules:
        (tests / (module + ".py")).touch()
    subprocess.run(["git", "add", "."], cwd=checkout, check=True)
    subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
                    "commit", "-qm", "test: add fictional checks"], cwd=checkout, check=True)
    return tree, modules


@pytest.mark.parametrize("problem,stop", [
    ("", None), ("missing libraries", "optional-install"), ("missing PDF", "renderers"),
    ("skip migration", "migration"), ("skip privacy", "minimum-privacy"),
    ("same Node", "tools"), ("changed", "final-source"), ("missing reader file", "renderers"),
    ("mismatched dependencies", "minimum-install"), ("missing privacy render", "renderers"),
    ("missing gate interpreter", "full-gate"), ("missing regression", "regressions"),
    ("no-magick failure", "publication-no-magick"), ("no-magick skip", "publication-no-magick"),
    ("missing py39", "python39"), ("unexpected py39 skip", "python39"),
    ("missing py39 reuse case", "python39"), ("missing py39 fixture output", "python39-fixture"),
    ("missing desk wheel check", "wheels"), ("missing e30 web test", "minimum-web"),
])
def test_matrix_offline(checkout, monkeypatch, capsys, tmp_path, problem, stop):
    """Use real Git and report parsing. Only simulate the expensive commands."""
    monkeypatch.delenv("UV_OFFLINE", raising=False)
    tree, modules = _prepare_synthetic_checkout(
        checkout,
        drop_reader=(problem == "missing reader file"),
        drop_desk_check=(problem == "missing desk wheel check"),
    )
    monkeypatch.setenv("RELEASE_NODE_MIN_BIN", str(tmp_path / "minimum"))
    original = release.command
    runs = []
    fixture_pythons = []
    pdf = ("tests.test_gedcom_privacy", "test_real_book_pdfs_keep_restrictions_and_drop_protected_branches_when_shared")

    def simulate(cwd, *args, env=None, setup=None, offline=False):
        args = tuple(map(str, args))
        if args[0] == "git":
            return original(cwd, *args)
        if "cli.py" in args:
            return "genealogy-engine 1.2.3"
        if args[0] == "magick":
            return "Version: ImageMagick 7.1.2-3 Q16"
        if args[:3] == ("uv", "python", "find"):
            return str(tmp_path / f"python-{args[3]}")
        if args[:6] == ("uvx", "--from", "pytest", "--with", "pytest-xdist", "python"):
            assert "UV_PYTHON" not in env
            return "" if problem == "missing gate interpreter" else f"3.12.8\n{tmp_path / 'gate-python'}"
        if args[:8] == ("uvx", "--python", "3.9", "--from", "pytest", "--with", "pytest-xdist", "python"):
            if problem == "missing py39":
                raise release.Incomplete("Python 3.9, pytest or pytest-xdist unavailable", 1)
            return f"3.9.25\n{tmp_path / 'py39-python'}"
        if "--versions" in args:
            minimum = (env or {}).get("PATH", "").startswith(str(tmp_path / "minimum"))
            node = "22.23.4" if minimum or problem == "same Node" else "24.22.3"
            return json.dumps({"node": node, "npm": "11.1.2"})
        if "--junitxml" in args:
            path = Path(args[args.index("--junitxml") + 1])
            if "-n" in args and args[args.index("-n") + 1] == "4":
                assert args[:8] == ("uvx", "--from", "pytest", "--with", "pytest-xdist", "pytest", "-q", "-n")
                assert env["UV_PYTHON"] == str(tmp_path / "gate-python")
                passed = [("tests." + m, "test_ok") for group in release.GROUPS.values() for m in group]
                passed.extend(_expand_cases(release.REGRESSION_CASES))
                if problem == "missing regression":
                    passed = [c for c in passed if c[1] != "test_withdraw_and_restore_volume"]
                skipped = [pdf, ("", "tests.test_book_layout")]
                if problem == "skip migration":
                    passed = [c for c in passed if c != ("tests.test_incremental_sync", "test_ok")]
                    skipped.append(("tests.test_incremental_sync", "test_ok"))
                junit(path, list(dict.fromkeys(passed)), skipped)
            elif "--python" in args and "3.9" in args:
                assert env["UV_PYTHON"] == str(tmp_path / "py39-python")
                passed = [("tests." + m, "test_ok") for m in release.PY39_TESTS]
                passed.extend(_expand_cases(release.PY39_REQUIRED))
                if problem == "missing py39 reuse case":
                    passed = [c for c in passed if c[1] != "test_reusable_rejects_both_maps_on_length_mismatch[books_shorter]"]
                skipped = list(release.PY39_OPTIONAL_SKIPS)
                if problem == "unexpected py39 skip":
                    skipped.append(("tests.test_book_reuse", "test_unexpected_skip"))
                junit(path, passed, skipped)
            elif "tests/test_privacy_contracts.py::test_approval_and_reader_files_follow_portrait_permission" in args:
                assert shutil.which("magick", path=(env or {}).get("PATH", "")) is None
                if problem == "no-magick failure":
                    raise release.Failure("command failed", 1)
                cases = _expand_cases(release.NO_MAGICK_CASES)
                skipped = [("tests.test_book_image_metadata", "test_skipped")] if problem == "no-magick skip" else []
                junit(path, cases, skipped)
            else:
                assert "2" in args and "tests/test_gedcom_privacy.py" in args
                cases = [("tests.test_book_layout", "test_a_real_book_is_the_same_in_parts"),
                         ("tests.test_publication_package", "test_real_edition_contains_only_approved_artwork_stories_and_portraits"),
                         ("tests.test_publication_package", "test_reader_portraits_are_no_larger_than_1600_px")]
                cases.extend(("tests." + m, "test_ok") for m in modules)
                cases.extend(release.PY39_OPTIONAL_SKIPS)
                if problem != "missing privacy render" and "tests/test_privacy_contracts.py" in args:
                    cases.append(("tests.test_privacy_contracts", "test_approval_and_reader_files_follow_portrait_permission"))
                else:
                    cases = [c for c in cases if c != ("tests.test_privacy_contracts", "test_approval_and_reader_files_follow_portrait_permission")]
                if problem != "missing PDF":
                    cases.append(pdf)
                else:
                    cases = [c for c in cases if c != pdf]
                junit(path, list(dict.fromkeys(cases)))
        elif "-c" in args:
            if problem == "missing libraries":
                return original(cwd, sys.executable, "-I", "-c", "import absent_example_module", setup=setup)
            return json.dumps({name: "70.0" for name in release.LIBRARIES})
        elif "tests/check_wheels.py" in args:
            return "\n".join(f"Building {kind}\nPassed on Python 3.9.4 with genealogy-engine 1.2.3\n"
                             "Passed on Python 3.14.4 with genealogy-engine 1.2.3" for kind in ("checkout", "standalone"))
        elif "engine.web.scripts.fixtures.living_family" in args:
            fixture_pythons.append(args[0])
            assert args[0] != "python3"
            family = Path(args[-3])
            (family / "data/stories").mkdir(parents=True, exist_ok=True)
            (family / "work").mkdir(exist_ok=True)
            if not (problem == "missing py39 fixture output" and args[0] == str(tmp_path / "py39-python")):
                (family / "data/stories/vale.md").write_text("# The mill\n", encoding="utf-8")
                (family / "data/news.md").write_text("# News\n", encoding="utf-8")
                (family / "work/engine.sqlite").touch()
        elif "ls" in args:
            if problem == "mismatched dependencies" and "--package-lock-only" not in args:
                return json.dumps({"dependencies": {**tree, "domutils": {"version": "4.1.1"}}})
            return json.dumps({"dependencies": tree})
        elif args[0] == "npm":
            assert checkout not in cwd.parents
            runs.append(args[1:])
            if args[1] == "ci":
                assert "--no-audit" in args and "--offline" not in args
            if args[1] == "test":
                assert Path(env["GENEALOGY_ENGINE_DB"]).is_file()
                is_min = (env or {}).get("PATH", "").startswith(str(tmp_path / "minimum"))
                names = release.WEB_REGRESSIONS[:-1] if (problem == "missing e30 web test" and is_min) else release.WEB_REGRESSIONS
                if is_min:
                    lines = [f"ok {i} - {n}" for i, n in enumerate(names, 1)]
                    lines.extend(["# tests 10", "# pass 10", "# fail 0", "# cancelled 0", "# todo 0", "# skipped 0"])
                else:
                    lines = [f"  ✔ {n} (1.0ms)" for n in names]
                    lines.extend(["ℹ tests 10", "ℹ pass 10", "ℹ fail 0", "ℹ cancelled 0", "ℹ todo 0", "ℹ skipped 0"])
                return "\n".join(lines)
            if "test:privacy" in args:
                assert "GENEALOGY_ENGINE_DB" not in (env or {})
                if problem == "changed":
                    (checkout / "new-untracked").touch()
                if problem == "skip privacy":
                    return "# tests 10\n# pass 9\n# fail 0\n# cancelled 0\n# todo 0\n# skipped 1"
            return "# tests 10\n# pass 10\n# fail 0\n# cancelled 0\n# todo 0\n# skipped 0"
        return ""

    monkeypatch.setattr(release, "command", simulate)
    failed = problem in {"mismatched dependencies", "no-magick failure"}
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
        assert report["checks"]["tools"]["offline"] is False
        assert report["checks"]["full-gate"]["skipped"] == 2
        assert report["checks"]["full-gate"]["python"] == "3.12.8"
        assert report["checks"]["gate-skips"]["covered"] == 2
        assert report["checks"]["publication-no-magick"]["passed"] == len(release.NO_MAGICK_CASES)
        assert report["checks"]["python39"]["python"] == "3.9.25"
        assert report["checks"]["python39"]["skipped"] == len(release.PY39_OPTIONAL_SKIPS)
        assert report["checks"]["python39-fixture"]["python"] == "3.9.25"
        assert report["checks"]["wheels"]["desk_assets"] == list(release.DESK_ASSETS)
        assert report["checks"]["web-fixture"]["python"] == "3.12.8"
        assert fixture_pythons == [str(tmp_path / "py39-python")] * 2 + [str(tmp_path / "gate-python")] * 2
        assert [row[0] for row in runs] == ["ci", "test", "run"] * 2
        assert runs.count(("run", "test:privacy")) == 2
        assert all(row["status"] == "passed" for row in report["checks"].values())


@pytest.mark.parametrize("trigger", ["flag", "env"])
@pytest.mark.parametrize("missing", ["", "wheel-backend", "npm-cache", "chromium"])
def test_explicit_offline_mode_matrix_and_missing_prerequisites(checkout, monkeypatch, capsys, tmp_path, trigger, missing):
    monkeypatch.delenv("UV_OFFLINE", raising=False)
    tree, modules = _prepare_synthetic_checkout(checkout)
    monkeypatch.setenv("RELEASE_NODE_MIN_BIN", str(tmp_path / "minimum"))
    if trigger == "env":
        monkeypatch.setenv("UV_OFFLINE", "1")
    original = release.command
    seen_commands = []

    def simulate(cwd, *args, env=None, setup=None, offline=False):
        args = tuple(map(str, args))
        if args[0] == "git":
            return original(cwd, *args)
        assert offline is True
        seen_commands.append(args)
        if "cli.py" in args:
            return "genealogy-engine 1.2.3"
        if args[0] == "magick":
            return "Version: ImageMagick 7.1.2-3 Q16"
        if args[:3] == ("uv", "python", "find"):
            return str(tmp_path / f"python-{args[3]}")
        if args[:6] == ("uvx", "--from", "pytest", "--with", "pytest-xdist", "python"):
            return f"3.12.8\n{tmp_path / 'gate-python'}"
        if args[:8] == ("uvx", "--python", "3.9", "--from", "pytest", "--with", "pytest-xdist", "python"):
            return f"3.9.25\n{tmp_path / 'py39-python'}"
        if "--versions" in args:
            minimum = (env or {}).get("PATH", "").startswith(str(tmp_path / "minimum"))
            return json.dumps({"node": "22.23.4" if minimum else "24.22.3", "npm": "11.1.2"})
        if "--with" in args and "setuptools>=61.0" in args:
            if missing == "wheel-backend":
                raise release.Incomplete(f"{setup} unavailable", 1)
            return ""
        if "--junitxml" in args:
            path = Path(args[args.index("--junitxml") + 1])
            if "-n" in args and args[args.index("-n") + 1] == "4":
                passed = [("tests." + m, "test_ok") for group in release.GROUPS.values() for m in group]
                passed.extend(_expand_cases(release.REGRESSION_CASES))
                junit(path, passed, [])
            elif "--python" in args and "3.9" in args:
                passed = [("tests." + m, "test_ok") for m in release.PY39_TESTS]
                passed.extend(_expand_cases(release.PY39_REQUIRED))
                junit(path, passed, list(release.PY39_OPTIONAL_SKIPS))
            elif "tests/test_privacy_contracts.py::test_approval_and_reader_files_follow_portrait_permission" in args:
                junit(path, _expand_cases(release.NO_MAGICK_CASES))
            else:
                cases = [("tests." + m, "test_ok") for m in modules] + list(release.REAL_RENDERERS) + list(release.PY39_OPTIONAL_SKIPS)
                junit(path, list(dict.fromkeys(cases)))
        elif "-c" in args:
            return json.dumps({name: "70.0" for name in release.LIBRARIES})
        elif "tests/check_wheels.py" in args:
            return "\n".join(f"Building {kind}\nPassed on Python 3.9.4 with genealogy-engine 1.2.3\n"
                             "Passed on Python 3.14.4 with genealogy-engine 1.2.3" for kind in ("checkout", "standalone"))
        elif "engine.web.scripts.fixtures.living_family" in args:
            family = Path(args[-3])
            (family / "data/stories").mkdir(parents=True, exist_ok=True)
            (family / "work").mkdir(exist_ok=True)
            (family / "data/stories/vale.md").write_text("# The mill\n", encoding="utf-8")
            (family / "data/news.md").write_text("# News\n", encoding="utf-8")
            (family / "work/engine.sqlite").touch()
        elif "ls" in args:
            return json.dumps({"dependencies": tree})
        elif args[0] == "npm" and args[1] == "ci":
            assert "--offline" in args
            if missing == "npm-cache":
                raise release.Incomplete(f"{setup} unavailable", 1)
        elif args[0] == "npx":
            pytest.fail("offline mode must not run npx playwright install")
        elif args[0] == "node" and "--input-type=module" in args:
            if missing == "chromium":
                raise release.Incomplete(f"{setup} unavailable", 1)
        elif args[0] == "npm":
            lines = [f"ok {i} - {n}" for i, n in enumerate(release.WEB_REGRESSIONS, 1)]
            lines.extend(["# tests 10", "# pass 10", "# fail 0", "# cancelled 0", "# todo 0", "# skipped 0"])
            return "\n".join(lines)
        return ""

    monkeypatch.setattr(release, "command", simulate)
    rc = release.main(checkout, ["--offline"] if trigger == "flag" else [])
    report = json.loads(capsys.readouterr().out)
    if missing:
        expected_check = {"wheel-backend": "wheels", "npm-cache": "minimum-install", "chromium": "minimum-install"}[missing]
        assert rc == 2 and report["status"] == "incomplete"
        assert report["checks"][expected_check]["status"] == "incomplete"
    else:
        assert rc == 0 and report["status"] == "passed"
        assert report["checks"]["tools"]["offline"] is True
        assert any(cmd[:2] == ("node", "--input-type=module") for cmd in seen_commands)
