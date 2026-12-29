"""Check command spelling in shipped instructions without running the examples."""
import argparse
import re
import shlex

import pytest

from test_cli_lifecycle import ROOT, cli


def engine_args(words):
    if words[:2] == ["uv", "run"]:
        words = words[2:]
        while words and words[0] in ("--no-project", "--with"):
            words = words[2:] if words[0] == "--with" else words[1:]
    if words and words[0] in ("engine", "genealogy-engine"):
        return words[1:]
    if words and words[0] in ("python", "python3"):
        words = words[1:]
        while words and words[0] in ("-I", "-X"):
            words = words[2:] if words[0] == "-X" else words[1:]
        if words[:2] == ["-m", "engine"]:
            return words[2:]
    if words and words[0].split("/")[-1] == "cli.py":
        return words[1:]
    return []


def examples(text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fence = line.strip()[3:] if fence is None else None
            continue
        if fence is None:
            snippets = re.findall(r"`([^`]+)`", line)
        else:
            snippets = [line] if fence in ("", "sh", "bash", "shell") else []
        for snippet in snippets:
            if "engine" not in snippet and "cli.py" not in snippet:
                continue
            # Keep pipes inside placeholders and quoted values out of the shell syntax.
            words = shlex.split(re.sub(r"<[^<>]+>", "VALUE", snippet), comments=True)
            start = 0
            for i, word in enumerate(words + [";"]):
                if word in ("&&", "||", "|", ";"):
                    args = engine_args(words[start:i])
                    if args:
                        yield number, [w.strip("[]") for w in args]
                    start = i + 1


def check(parser, args, where, route=""):
    # Many examples omit required values. Walk only command names and exact option spellings.
    children = next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), {})
    options = parser._option_string_actions
    for i, arg in enumerate(args):
        if arg == "--":
            break
        if arg.startswith("-") and arg != "-":
            flag = arg.partition("=")[0]
            assert flag in options or (route == "brake stop" and flag == "--layer"), (where, route, flag)
        elif children:
            if i and args[i - 1] in options and options[args[i - 1]].nargs != 0:
                continue
            for name in arg.split("|"):
                assert name in children, (where, route, name)
                yield from check(children[name], args[i + 1:], where, (route + " " + name).strip())
            return
        elif route == "brake":
            # The engine exposes only a subset of the standalone brake commands.
            from engine.adapters.common import brake
            assert arg in brake._USAGE and arg != "bash", (where, route, arg)
            route += " " + arg
            if arg == "curl":
                break  # The remaining flags belong to curl.
    yield route


@pytest.fixture(scope="module")
def parser():
    return cli.build_parser()


def test_shipped_commands(parser):
    seen = set()
    for path in sorted((ROOT / "engine/skills").rglob("*.md")):
        for line, args in examples(path.read_text(encoding="utf-8")):
            seen.update(check(parser, args, f"{path.relative_to(ROOT)}:{line}"))
    assert {"report uncertain", "surname import cz-mvcr", "publish", "fr insee search", "hook install"} <= seen


def test_command_forms(parser):
    text = """
    No engine missing here. Ignore `record shorthand` and `python3 -I vendor/engine/cli.py`.
    `engine report person|volume` and `genealogy-engine sync && engine check`.
    `uv run --no-project --with xlrd python -I -X utf8 vendor/engine/cli.py surname import fr-insee|cz-mvcr`
    ```bash
    python3 -m engine --root <workspace> publish <a | b> [--no-browser] | head --lines 2
    python -I -X utf8 -m engine page read <url> [--route direct|vpn] # --comment
    engine export chart couple <id> -o out.html --layout=poster
    ```
    """
    assert [route for line, args in examples(text) for route in check(parser, args, line)] == [
        "report person", "report volume", "sync", "check", "surname import fr-insee", "surname import cz-mvcr",
        "publish", "page read", "export chart couple",
    ]


@pytest.mark.parametrize("bad", [
    "engine report person|typo",
    "genealogy-engine fr insee typo",
    "python3 -I vendor/engine/cli.py page read <url> [--typo]",
    "engine sync && engine hook typo",
    "engine brake typo",
    "engine brake status --typo",
    "python -m engine export chart couple <id> --typo=x",
    "engine search <term> | engine report person --typo",
])
def test_detects_drift(parser, bad):
    with pytest.raises(AssertionError, match="typo"):
        for line, args in examples(f"`{bad}`"):
            list(check(parser, args, line))
