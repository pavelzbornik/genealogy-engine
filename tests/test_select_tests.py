"""The focused checks pick tests from the files a branch changes. They never replace the gate."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import select_tests  # noqa: E402


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.org",
                    "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".gitignore").write_text("*.log\n", encoding="utf-8")
    for name in ("kept.py", "edited.py", "removed.py", "old name.py"):
        (tmp_path / name).write_text(f"NAME = {name!r}\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "switch", "-qc", "work")
    return tmp_path


def test_a_clean_branch_has_no_changes(repo):
    assert select_tests.changed_paths(repo, "main") == set()


def test_changes_include_committed_staged_unstaged_and_new_files(repo):
    (repo / "committed.py").write_text("A = 1\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "work")
    (repo / "staged.py").write_text("B = 1\n", encoding="utf-8")
    git(repo, "add", "staged.py")
    (repo / "edited.py").write_text("C = 1\n", encoding="utf-8")
    (repo / "nový soubor.py").write_text("D = 1\n", encoding="utf-8")
    (repo / "ignored.log").write_text("noise\n", encoding="utf-8")
    assert select_tests.changed_paths(repo, "main") == {"committed.py", "staged.py", "edited.py", "nový soubor.py"}


def test_a_removed_file_and_both_names_of_a_renamed_one_count(repo):
    (repo / "removed.py").unlink()
    git(repo, "mv", "old name.py", "new name.py")
    assert select_tests.changed_paths(repo, "main") == {"removed.py", "old name.py", "new name.py"}


def test_a_staged_change_undone_in_the_folder_still_counts(repo):
    """The next commit would hold it, although the file on disk matches the base."""
    before = (repo / "edited.py").read_text(encoding="utf-8")
    (repo / "edited.py").write_text("C = 1\n", encoding="utf-8")
    git(repo, "add", "edited.py")
    (repo / "edited.py").write_text(before, encoding="utf-8")
    assert select_tests.changed_paths(repo, "main") == {"edited.py"}


def test_work_that_landed_on_the_base_since_the_branch_is_not_a_change(repo):
    git(repo, "switch", "-q", "main")
    (repo / "kept.py").write_text("LATER = 1\n", encoding="utf-8")
    git(repo, "commit", "-qam", "later")
    git(repo, "switch", "-q", "work")
    assert select_tests.changed_paths(repo, "main") == set()


def test_an_unknown_base_is_an_answer_of_its_own(repo):
    """None means "cannot tell", which selects everything. An empty set would select nothing."""
    assert select_tests.changed_paths(repo, "origin/nowhere") is None


@pytest.fixture
def tree(tmp_path):
    """A small engine: leaf.py is run by test_leaf only, hub.py by everything."""
    files = {
        "engine/leaf.py": "def leaf(): return 1\n",
        "engine/hub.py": "def hub(): return 1\n",
        "engine/caller.py": "from .leaf import leaf\n",
        "engine/rules.json": "{}\n",
        "tests/conftest.py": "",
        "tests/shared_fixture.py": "FAMILY = 1\n",
        "tests/test_leaf.py": "from engine import leaf\n",
        "tests/test_shared.py": "from shared_fixture import FAMILY\n",
        "tests/test_other.py": "from engine import hub\n",
        "tests/fixtures/family.json": "{}\n",
        "engine/web/scripts/page.test.mjs": "// reads tests/fixtures/family.json\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    recorded = {name: select_tests.digest(tmp_path / name) for name in files if name.endswith(".py")}
    runs = {"engine/leaf.py": ["tests/test_leaf.py"], "engine/caller.py": ["tests/test_other.py"], "engine/hub.py": "all"}
    return tmp_path, {"recorded": recorded, "runs": runs, "web": ["engine/hub.py", "engine/caller.py"], "partial": [],
                      **select_tests.references(tmp_path)}


def pick(tree, *paths):
    return select_tests.select(tree[0], set(paths), tree[1])


def remember(tree, name, text):
    """Write a file as the recording saw it."""
    (tree[0] / name).write_text(text, encoding="utf-8")
    tree[1]["recorded"][name] = select_tests.digest(tree[0] / name)


def test_nothing_changed_selects_nothing(tree):
    choice = pick(tree)
    assert (choice.full, choice.tests, choice.web) == (False, set(), False)


def test_a_mapped_file_selects_the_tests_that_ran_it(tree):
    choice = pick(tree, "engine/leaf.py")
    assert (choice.full, choice.tests, choice.web) == (False, {"tests/test_leaf.py"}, False)
    assert choice.reasons["engine/leaf.py"]


def test_a_mapped_file_the_website_runs_adds_the_website(tree):
    assert pick(tree, "engine/caller.py").web


@pytest.mark.parametrize("path", [
    "engine/hub.py", "engine/new_module.py", "engine/rules.json", "engine/skills/new/SKILL.md", "engine/desk/desk.js",
    "tests/conftest.py", "tests/fixtures/unused.json", "pyproject.toml", "cli.py", ".gitignore", "a new file", "engine/leaf.pyi",
])
def test_anything_not_understood_selects_the_full_gate_and_the_website(tree, path):
    choice = pick(tree, path, "engine/leaf.py")
    assert choice.full and choice.web and choice.reasons[path]


def test_an_unknown_change_set_or_map_selects_everything(tree):
    assert select_tests.select(tree[0], None, tree[1]).full
    assert select_tests.select(tree[0], {"engine/leaf.py"}, None).full


def drop(name):
    return lambda recording: {key: value for key, value in recording.items() if key != name}


def put(name, value):
    return lambda recording: {**recording, name: value}


BAD_MAPS = [
    *(drop(name) for name in ("recorded", "runs", "web", "partial", "callers", "web_checks")),
    lambda recording: [], lambda recording: "all", lambda recording: 7, lambda recording: None, lambda recording: {},
    put("runs", []), put("runs", {"engine/leaf.py": None}), put("runs", {"engine/leaf.py": "tests/test_leaf.py"}),
    put("runs", {"engine/leaf.py": [1]}), put("web", "engine/leaf.py"), put("web", [None]), put("partial", {}),
    put("callers", {"engine/leaf.py": "engine/caller.py"}), put("callers", []), put("recorded", {"tests/test_leaf.py": 3}),
    put("web_checks", ["page.test.mjs"]),
    put("environment", []), put("environment", {"python": 3, "packages": {}, "converters": {}}),
    put("environment", {"python": "3.13.0", "packages": {"weasyprint": 70}, "converters": {}}),
    put("environment", {"python": "3.13.0", "packages": {}, "converters": {"magick": "yes"}}),
]


@pytest.mark.parametrize("spoil", BAD_MAPS)
def test_a_map_of_another_version_or_shape_selects_everything_and_says_why(tree, spoil, monkeypatch, capsys):
    (tree[0] / select_tests.MAP).write_text(json.dumps(spoil(tree[1])), encoding="utf-8")
    choice = select_tests.select(tree[0], {"engine/leaf.py"}, select_tests.load_map(tree[0]))
    assert choice.full and choice.web and "record" in choice.reasons[select_tests.MAP]
    monkeypatch.setattr(select_tests, "changed_paths", lambda root, base: {"engine/leaf.py"})
    monkeypatch.setattr(select_tests, "run", lambda *args: pytest.fail("explain must not run tests"))
    assert select_tests.main(["changed", "--explain"], root=tree[0]) == 0
    assert "the full gate and the website suites" in capsys.readouterr().out


def test_a_map_cut_short_selects_everything(tree):
    (tree[0] / select_tests.MAP).write_text('{"recorded": {', encoding="utf-8")
    assert select_tests.select(tree[0], {"engine/leaf.py"}, select_tests.load_map(tree[0])).full


def test_a_removed_engine_file_selects_the_full_gate(tree):
    (tree[0] / "engine/leaf.py").unlink()
    assert pick(tree, "engine/leaf.py").full


def test_changed_tests_run_and_removed_ones_do_not(tree):
    (tree[0] / "tests/test_other.py").unlink()
    choice = pick(tree, "tests/test_leaf.py", "tests/test_other.py")
    assert (choice.full, choice.tests) == (False, {"tests/test_leaf.py"})


def test_a_shared_fixture_selects_the_tests_that_name_it(tree):
    assert pick(tree, "tests/shared_fixture.py").tests == {"tests/test_shared.py"}


def test_a_changed_test_brings_the_tests_that_import_from_it(tree):
    (tree[0] / "tests/test_other.py").write_text("from test_shared import FAMILY\n", encoding="utf-8")
    (tree[0] / "tests/test_leaf.py").write_text("from test_other import FAMILY\n", encoding="utf-8")
    assert pick(tree, "tests/test_shared.py").tests == {"tests/test_shared.py", "tests/test_other.py", "tests/test_leaf.py"}


def test_a_fixture_only_the_website_names_selects_the_website(tree):
    choice = pick(tree, "tests/fixtures/family.json")
    assert (choice.full, choice.web) == (False, True)


def test_a_website_change_selects_the_website_and_the_python_tests_that_read_it(tree):
    (tree[0] / "tests/test_shared.py").write_text('SITE = ROOT / "engine" / "web"\n', encoding="utf-8")
    choice = pick(tree, "engine/web/src/lib/page.ts")
    assert (choice.full, choice.web, choice.tests) == (False, True, {"tests/test_shared.py"})


def test_python_in_the_website_folder_brings_the_tests_that_ran_it(tree):
    helper = tree[0] / "engine/web/scripts/fixtures/pedigree.py"
    helper.parent.mkdir()
    helper.write_text("def write(): return 1\n", encoding="utf-8")
    tree[1]["runs"]["engine/web/scripts/fixtures/pedigree.py"] = ["tests/test_other.py"]
    choice = pick(tree, "engine/web/scripts/fixtures/pedigree.py")
    assert choice.web and choice.tests == {"tests/test_other.py"}


@pytest.fixture
def web_module(tree):
    """A Python file of the website that no Python test ran when the map was recorded."""
    name = "engine/web/scripts/fixtures/pedigree.py"
    (tree[0] / name).parent.mkdir()
    remember(tree, name, "def sync_family(): return 1\n")
    tree[1].update(select_tests.references(tree[0]))
    return name


DOTTED = ["from engine.web.scripts.fixtures.pedigree import sync_family\n", "from engine.web.scripts.fixtures import pedigree\n",
          "def test():\n    import engine.web.scripts.fixtures.pedigree as family\n", "from engine import web\n",
          "from engine import (\n    leaf,\n    web,\n)\n", "run('python3', '-m', 'engine.web.scripts.fixtures.pedigree')\n"]


@pytest.mark.parametrize("text", DOTTED)
@pytest.mark.parametrize("state", ["new", "changed", "unchanged"])
def test_a_dotted_import_of_the_website_is_a_use(tree, web_module, state, text):
    """The recording says nothing here, so the source has to: as a dotted name there is no engine/web in it."""
    name = "tests/test_reader.py"
    if state == "unchanged":
        remember(tree, name, text)
    else:
        if state == "changed":
            remember(tree, name, "ROW = 1\n")
        (tree[0] / name).write_text(text, encoding="utf-8")
    for path in (web_module, "engine/web/src/lib/page.ts"):
        choice = pick(tree, path)
        assert (choice.full, choice.web, choice.tests) == (False, True, {name}), path


@pytest.mark.parametrize("state", ["new", "changed"])
def test_a_website_module_brings_new_and_changed_tests_that_do_not_name_it(tree, web_module, state):
    if state == "changed":
        remember(tree, "tests/test_reader.py", "ROW = 1\n")
    (tree[0] / "tests/test_reader.py").write_text("main(['site'])\n", encoding="utf-8")
    assert pick(tree, web_module).tests == {"tests/test_reader.py"}
    assert pick(tree, "engine/web/src/lib/page.ts").tests == set()   # the map never covers these, so nothing went stale


def test_a_module_the_website_names_selects_the_website(tree):
    """gate.mjs writes what deploy.py reads: no suite runs both, the source only says so."""
    (tree[0] / "engine/web/scripts/gate.mjs").write_text("// read by engine/leaf.py\n", encoding="utf-8")
    assert pick(tree, "engine/leaf.py").web


def test_documents_select_the_tests_the_gate_names_for_them(tree):
    choice = pick(tree, "docs/testing.md", "README.md")
    assert (choice.full, choice.web, choice.tests) == (False, False, set(select_tests.DOC_TESTS))


def test_a_test_written_after_the_recording_is_not_missed(tree):
    """The map cannot know it, so it runs with every engine change."""
    (tree[0] / "tests/test_new.py").write_text("import engine\n", encoding="utf-8")
    assert "tests/test_new.py" in pick(tree, "engine/leaf.py").tests


def test_code_changed_since_the_recording_brings_its_own_tests(tree):
    """caller.py may call leaf.py in a way the recording never saw."""
    (tree[0] / "engine/caller.py").write_text("from .leaf import leaf\nleaf()\n", encoding="utf-8")
    assert pick(tree, "engine/leaf.py").tests == {"tests/test_leaf.py", "tests/test_other.py"}


def test_a_word_that_happens_to_be_a_module_name_is_not_a_use(tree):
    """`caller` in a sentence or a dictionary key must not drag a partly recorded test in."""
    remember(tree, "tests/test_shared.py", "ROW = {'caller': 1}  # the caller\n")
    tree[1]["partial"] = ["tests/test_shared.py"]
    assert "tests/test_shared.py" not in pick(tree, "engine/leaf.py").tests
    (tree[0] / "engine/hub.py").write_text("# a leaf of the tree\n", encoding="utf-8")
    assert not pick(tree, "engine/leaf.py").full


@pytest.mark.parametrize("text", [
    "import engine.leaf\n", "from engine import leaf\n", "from .leaf import leaf\n", "from engine.leaf import *\n",
    "importlib.import_module('leaf')\n", "run('python', '-m', 'engine.leaf')\n", "SCRIPT = 'adapters/leaf.py'\n",
])
def test_every_way_to_load_a_module_is_a_use(tree, text):
    (tree[0] / "engine/late.py").write_text(text, encoding="utf-8")
    assert pick(tree, "engine/leaf.py").full


def test_a_new_use_in_a_widely_run_file_selects_everything(tree):
    """Any of the hub's tests may reach leaf.py now, and the recording cannot say which."""
    (tree[0] / "engine/hub.py").write_text("from .leaf import leaf\n", encoding="utf-8")
    choice = pick(tree, "engine/leaf.py")
    assert choice.full and "engine/hub.py" in choice.reasons["engine/leaf.py"]


def test_a_new_engine_file_that_uses_a_module_selects_everything_for_it(tree):
    (tree[0] / "engine/late.py").write_text("from .leaf import leaf\n", encoding="utf-8")
    assert pick(tree, "engine/leaf.py").full


def test_a_widely_run_file_that_already_used_it_does_not_widen(tree):
    (tree[0] / "engine/hub.py").write_text("from .leaf import leaf\n", encoding="utf-8")
    tree[1].update(select_tests.references(tree[0]))
    (tree[0] / "engine/hub.py").write_text("from .leaf import leaf\nX = 1\n", encoding="utf-8")
    assert not pick(tree, "engine/leaf.py").full


@pytest.mark.parametrize("name, text", [
    ("scripts/newSuite.mjs", "execFileSync('python3', ['cli.py']);"),
    ("scripts/page.test.mjs", "spawnSync('python', ['cli.py']);"),
    ("scripts/newSuite.test.mjs", "import { build } from './site.mjs'; build();"),   # the helper starts Python
    ("scripts/fixtures/family.py", "from engine import leaf"),
    ("package.json", '{"scripts": {"test": "node --test && python -m engine"}}'),
])
def test_a_website_check_changed_since_the_recording_brings_the_website(tree, name, text):
    """Only a recording knows which engine code a website check reaches, however it starts Python."""
    path = tree[0] / "engine/web" / name
    path.parent.mkdir(exist_ok=True)
    assert "website checks changed since" not in pick(tree, "engine/leaf.py").reasons["engine/leaf.py"]
    path.write_text(text + "\n", encoding="utf-8")
    choice = pick(tree, "engine/leaf.py")
    assert choice.web and (choice.full or "website checks changed since" in choice.reasons["engine/leaf.py"])


def test_a_test_whose_helper_changed_since_the_recording_counts_as_changed(tree):
    helper = tree[0] / "tests/shared_fixture.py"
    helper.write_text("from engine import caller\nFAMILY = 1\n", encoding="utf-8")
    assert "tests/test_shared.py" in pick(tree, "engine/leaf.py").tests


def test_a_new_helper_behind_a_changed_one_counts_too(tree):
    (tree[0] / "tests/deep_fixture.py").write_text("from engine import caller\n", encoding="utf-8")
    (tree[0] / "tests/shared_fixture.py").write_text("import deep_fixture\nFAMILY = 1\n", encoding="utf-8")
    assert "tests/test_shared.py" in pick(tree, "engine/leaf.py").tests


def test_a_changed_conftest_makes_every_test_that_uses_a_caller_count(tree):
    (tree[0] / "tests/test_shared.py").write_text("from engine import caller\n", encoding="utf-8")
    tree[1]["recorded"]["tests/test_shared.py"] = select_tests.digest(tree[0] / "tests/test_shared.py")
    assert "tests/test_shared.py" not in pick(tree, "engine/leaf.py").tests
    (tree[0] / "tests/conftest.py").write_text("AUTOUSE = 1\n", encoding="utf-8")
    assert "tests/test_shared.py" in pick(tree, "engine/leaf.py").tests


def test_a_test_changed_since_the_recording_counts_when_it_names_a_caller(tree):
    (tree[0] / "tests/test_shared.py").write_text("from engine import caller\n", encoding="utf-8")
    assert "tests/test_shared.py" in pick(tree, "engine/leaf.py").tests


@pytest.mark.parametrize("text", [
    "from engine.__main__ import main\nmain(['invites'])\n",       # only the command line leads to leaf.py
    "from engine import book\nbook.build()\n",                     # book.py uses caller.py, which uses leaf.py
    "from engine import registry\nregistry.load('c' + 'z')\n",     # the name is built at run time
])
def test_a_changed_test_runs_however_it_reaches_the_module(tree, text):
    """Its recording belongs to the old text, so it says nothing about what the test runs now."""
    remember(tree, "engine/book.py", "from .caller import leaf\n")
    remember(tree, "engine/registry.py", "def load(code): import_module('engine.' + code)\n")
    remember(tree, "tests/test_shared.py", "ROW = 1\n")
    tree[1].update(select_tests.references(tree[0]))
    assert pick(tree, "engine/leaf.py").tests == {"tests/test_leaf.py"}
    (tree[0] / "tests/test_shared.py").write_text(text, encoding="utf-8")
    choice = pick(tree, "engine/leaf.py")
    assert (choice.full, choice.web, choice.tests) == (False, False, {"tests/test_leaf.py", "tests/test_shared.py"})
    assert "1 new or changed since the recording" in choice.reasons["engine/leaf.py"]


@pytest.mark.parametrize("helper", ["tests/shared_fixture.py", "tests/test_other.py"])
def test_a_test_runs_when_anything_it_imports_from_the_tests_changed(tree, helper):
    remember(tree, "tests/shared_fixture.py", "FAMILY = 1\n")
    remember(tree, "tests/test_shared.py", f"from {Path(helper).stem} import FAMILY\n")
    assert "tests/test_shared.py" not in pick(tree, "engine/leaf.py").tests
    (tree[0] / helper).write_text("FAMILY = main(['invites'])\n", encoding="utf-8")
    assert "tests/test_shared.py" in pick(tree, "engine/leaf.py").tests


def test_a_test_with_skips_in_the_recording_counts_when_it_names_a_caller(tree):
    """Without its optional library the recording saw only part of it."""
    (tree[0] / "tests/test_shared.py").write_text("from engine import caller\n", encoding="utf-8")
    tree[1]["recorded"]["tests/test_shared.py"] = select_tests.digest(tree[0] / "tests/test_shared.py")
    assert "tests/test_shared.py" not in pick(tree, "engine/leaf.py").tests
    tree[1]["partial"] = ["tests/test_shared.py"]
    assert "tests/test_shared.py" in pick(tree, "engine/leaf.py").tests


def test_a_website_caller_changed_since_the_recording_brings_the_website(tree):
    assert not pick(tree, "engine/leaf.py").web
    (tree[0] / "engine/caller.py").write_text("from .leaf import leaf\nleaf()\n", encoding="utf-8")
    assert pick(tree, "engine/leaf.py").web


@pytest.mark.parametrize("code, log, outcome", [
    (0, "9 passed in 1.00s", "ok"), (0, "8 passed, 1 skipped in 1.00s", "partial"), (5, "1 skipped in 0.10s", "partial"),
    (5, "no tests ran in 0.01s", "failed"), (1, "1 failed, 1 skipped in 1.00s", "failed"),
])
def test_a_recorded_run_is_complete_partial_or_failed(code, log, outcome):
    assert select_tests.recorded_outcome(code, log) == outcome


def test_recording_environment_reports_versions_and_converters(monkeypatch):
    def fake_version(name):
        if name == "weasyprint":
            return "70.0"
        raise select_tests.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(select_tests.importlib.metadata, "version", fake_version)
    monkeypatch.setattr(select_tests.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "magick" else None)
    env = select_tests.recording_environment()
    assert env["python"] == ".".join(map(str, sys.version_info[:3]))
    assert env["packages"]["weasyprint"] == "70.0"
    assert env["packages"]["pymupdf"] is None
    assert env["converters"]["magick"] is True
    assert env["converters"]["pdftotext"] is False


def test_build_map_records_environment(tree, tmp_path, monkeypatch):
    data = tmp_path / "cov"
    (data / "test_leaf").mkdir(parents=True)
    (data / "test_leaf" / "log").write_text("1 passed in 0.01s\n", encoding="utf-8")

    class FakeCoverage:
        def __init__(self, basename):
            self.basename = basename

        def read(self):
            pass

        def measured_files(self):
            return []

        def lines(self, filename):
            return []

    monkeypatch.setitem(sys.modules, "coverage", type("M", (), {"CoverageData": FakeCoverage}))
    built = select_tests.build_map(tree[0], data)
    assert "environment" in built
    assert select_tests._is_map(built)


# The real map, on the paths that must never be narrowed by accident.

@pytest.fixture(scope="module")
def recording():
    return select_tests.load_map(ROOT)


@pytest.mark.parametrize("path", ["engine/ontology/core.json", "engine/core/db.py", "engine/core/restricted.py",
                                  "engine/__main__.py", "engine/adapters/cz/ontology.json", "engine/brand_new.py",
                                  "engine/skills/manifest.json", "engine/desk/index.html", "tests/conftest.py"])
def test_broad_inputs_select_both_suites(recording, path):
    choice = select_tests.select(ROOT, {path}, recording)
    assert choice.full and choice.web, choice.reasons


def test_the_invite_deploy_code_selects_the_website(recording):
    assert select_tests.select(ROOT, {"engine/core/deploy.py"}, recording).web


def test_the_map_is_readable_and_narrows_most_engine_files(recording):
    """Entries for files that moved do no harm: a removed or new engine file selects the full gate."""
    runs = recording["runs"].values()
    assert sum(tests != "all" for tests in runs) > len(runs) / 2


@pytest.mark.parametrize("name", ["schema", "search", "a_new_part"])
def test_a_part_of_the_database_counts_as_the_database(recording, name):
    """Callers import engine.core.db, so a part's own recording would look narrower than its use."""
    choice = select_tests.select(ROOT, {f"engine/database/{name}.py"}, recording)
    assert choice.full and choice.web and "database" in choice.reasons[f"engine/database/{name}.py"]


@pytest.mark.parametrize("path", ["src/lib/database/connection.ts", "src/lib/db.ts", "scripts/fixtureSchema.mjs"])
def test_website_queries_bring_the_python_tests_that_load_them(recording, path):
    choice = select_tests.select(ROOT, {"engine/web/" + path}, recording)
    assert choice.web and {"tests/test_restricted_search.py", "tests/test_open_data.py"} <= choice.tests


def test_the_groups_find_their_subjects():
    assert {"tests/test_organic_layout.py", "tests/test_charts_cli.py",
            "tests/test_layout_search_equivalence.py"} <= set(select_tests.group_tests(ROOT, "charts"))
    assert {"tests/test_export_book.py", "tests/test_publication.py", "tests/test_book_plates.py",
            "tests/test_book_pending_sync.py", "tests/test_privacy_contracts.py"} <= set(select_tests.group_tests(ROOT, "publishing"))


def test_explain_prints_reasons_and_runs_nothing(repo, monkeypatch, capsys):
    (repo / "surprise.txt").write_text("x\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / select_tests.MAP).write_text('{"recorded": {}, "runs": {}, "web": [], "callers": {}, "web_checks": {}, "partial": []}', encoding="utf-8")
    monkeypatch.setattr(select_tests, "run", lambda *args, **kw: pytest.fail("explain must not run tests"))
    assert select_tests.main(["changed", "--base", "main", "--explain"], root=repo) == 0
    out = capsys.readouterr().out
    assert "surprise.txt" in out and "full" in out and "gate" in out


def test_a_failed_part_fails_the_check_and_the_rest_still_runs(tree, monkeypatch):
    ran = []
    monkeypatch.setattr(select_tests, "run", lambda command, cwd, env=None: ran.append(command) or (1 if len(ran) == 1 else 0))
    monkeypatch.setattr(select_tests, "web_problem", lambda root: None)
    choice = select_tests.Choice(tests={"tests/test_leaf.py"}, web=True)
    assert select_tests.execute(tree[0], choice) == 1 and len(ran) == 3


def test_a_website_that_cannot_run_is_a_failure_not_a_skip(tree, monkeypatch, capsys):
    monkeypatch.setattr(select_tests, "web_problem", lambda root: "a reason")
    monkeypatch.setattr(select_tests, "run", lambda *args: pytest.fail("nothing can run"))
    assert select_tests.execute(tree[0], select_tests.Choice(web=True)) == 1
    assert "did not run: a reason" in capsys.readouterr().out


def test_the_website_needs_node_and_its_packages(tree, monkeypatch):
    monkeypatch.setattr(select_tests.shutil, "which", lambda name: None)
    assert "Node.js is missing" in select_tests.web_problem(tree[0])
    monkeypatch.setattr(select_tests.shutil, "which", lambda name: name)
    assert "npm ci" in select_tests.web_problem(tree[0])


def test_workers_change_a_focused_run_and_never_the_gate(tree, monkeypatch):
    ran = []
    monkeypatch.setattr(select_tests, "run", lambda command, cwd, env=None: ran.append(command) or 0)
    select_tests.execute(tree[0], select_tests.Choice(tests={"tests/test_leaf.py"}), workers=2)
    select_tests.execute(tree[0], select_tests.Choice(full=True), workers=2)
    assert ran[0][-3:] == ["-n", "2", "tests/test_leaf.py"] and ran[1] == select_tests.GATE


def test_python_runs_drop_exported_db_env_while_web_keeps_it(tree, monkeypatch):
    seen = []
    monkeypatch.setenv("GENEALOGY_ENGINE_DB", "/tmp/example/engine.sqlite")
    monkeypatch.setattr(select_tests, "web_problem", lambda root: None)
    monkeypatch.setattr(select_tests, "run", lambda command, cwd, env=None: seen.append((command[0], env)) or 0)
    assert select_tests.execute(tree[0], select_tests.Choice(tests={"tests/test_leaf.py"}, web=True)) == 0
    assert seen[0][0] == "uvx" and seen[0][1] is not None and "GENEALOGY_ENGINE_DB" not in seen[0][1]
    assert seen[1][0] == "npm" and seen[1][1] is None
    assert seen[2][0] == "npm" and seen[2][1] is None


def test_the_full_check_is_the_documented_gate():
    gate = " ".join(select_tests.GATE)
    assert f"`{gate}`" in (ROOT / "AGENTS.md").read_text(encoding="utf-8")
