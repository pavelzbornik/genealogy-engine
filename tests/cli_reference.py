"""Render the checked-in command reference. Run explicitly after reviewing a CLI change."""
import argparse
import json

from test_cli_lifecycle import ROOT, cli, leaves


def required(action):
    # Older argparse versions mark zero-or-more positionals as required,
    # even though omitting them produces an empty list.
    return action.required and (bool(action.option_strings) or action.nargs not in ("*", argparse.REMAINDER))


def argument(action, default):
    if action.option_strings:
        name = "/".join(sorted(action.option_strings))
        if action.required:
            name = "!" + name
        if action.nargs == 0:
            if action.const is True and default is False:
                return name
            name += " sets " + json.dumps(action.const)
        else:
            name += " " + (action.type or str).__name__
        if isinstance(action, argparse._AppendAction):
            name += "…"
    else:
        name = "<" + (action.metavar or action.dest) + ">"
        if action.type:
            name += ":" + action.type.__name__
    if action.nargs:
        name += f"×{action.nargs}" if isinstance(action.nargs, int) else action.nargs
    if action.choices is not None:
        name += "{" + ",".join(sorted(map(str, action.choices))) + "}"
    if not required(action) and default is not None:
        value = "unset" if default == argparse.SUPPRESS else json.dumps(default, ensure_ascii=False)
        name += (" (default " + value + ")") if action.nargs == 0 else "=" + value
    return name


def required_args(parser):
    """Supply only mandatory arguments. No dispatch or workspace access."""
    for action in parser._actions:
        if required(action):
            yield from action.option_strings[:1]
            if action.nargs != 0:
                yield str(next(iter(action.choices))) if action.choices else "1"


def signature(parser, defaults):
    positionals, options = [], []
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        if isinstance(action, argparse._VersionAction):
            options.append("/".join(action.option_strings))
        elif action.option_strings:
            options.append(argument(action, defaults.get(action.dest, argparse.SUPPRESS)))
        else:
            positionals.append(argument(action, defaults.get(action.dest, argparse.SUPPRESS)))
    for group in parser._mutually_exclusive_groups:
        rule = "one" if group.required else "at most one"
        options.append(rule + " of " + ", ".join(sorted(a.option_strings[0] for a in group._group_actions)))
    return " ".join(f"`{item}`" for item in positionals + sorted(options))


def reference():
    from test_chart_report_contract import RESPONSES as charts
    from test_cli_contract_adapters import RESPONSES as adapters
    from test_cli_contract_edits import RESPONSES as edits
    from test_cli_contract_operations import RESPONSES as operations
    from test_cli_contract_reports import RESPONSES as reports

    responses = {}
    for family in (charts, adapters, edits, operations, reports):
        assert not responses.keys() & family.keys(), responses.keys() & family.keys()
        responses.update(family)
    parser = cli.build_parser()
    routes = dict(leaves(parser))
    assert routes.keys() == responses.keys(), routes.keys() ^ responses.keys()
    lines = [
        "# Engine command reference", "",
        "See [CLI contracts](cli-contracts.md) for notation, refusals and how to update this table.", "",
        "Put global options before the command. " + signature(parser, vars(parser.parse_args(["sync"]))), "",
        "| Command | Arguments and defaults | Output and exit codes |",
        "| --- | --- | --- |",
    ]
    for route, leaf in sorted(routes.items()):
        output = responses[route].replace("|", r"\|")
        # Two switches may share a destination. Only the parsed value reflects
        # what the caller gets when neither is supplied.
        defaults = vars(parser.parse_args([*route.split(), *required_args(leaf)]))
        lines.append(f"| `{route}` | {signature(leaf, defaults)} | {output} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    content = reference()
    with (ROOT / "docs/cli-reference.md").open("w", encoding="utf-8", newline="\n") as dest:
        dest.write(content)
